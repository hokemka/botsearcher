import asyncio
import json
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from aiogram import Bot
from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config import Config
from tgbot.database.models import AiUsage
from tgbot.database.repositories import RequestRepo
from tgbot.services.ai import (
    AI_ENABLED_KEY,
    AiCallUsage,
    AiError,
    AiSettings,
    DeepSeekClient,
    OrderVerdict,
    build_classify_prompt,
    load_ai_settings,
)
from tgbot.services.filters import FilterVerdict, OrderFilters, load_filters
from tgbot.services.matching import CategoryMatcher, Recipient, find_recipients, load_category_matcher
from tgbot.services.order_notifications import OrderCard, build_message_link, deliver_order
from tgbot.services.notifications import notify_admins
from tgbot.services.subscriptions import FREE_DELAY, get_free_daily_orders
from tgbot.services.text import extract_budget, extract_contacts, text_hash
from tgbot.utils import emoji
from userbot.listener import RAW_STREAM

logger = logging.getLogger(__name__)

CONSUMER_GROUP = "processor"
CONSUMER_NAME = "worker"
READ_COUNT = 50
READ_BLOCK_MS = 5000
MESSAGE_DEDUP_TTL = 2 * 24 * 3600
TEXT_DEDUP_TTL = 24 * 3600
RULES_TTL = 300
COUNTERS_FLUSH_INTERVAL = 30
AI_VERDICT_TTL = 7 * 24 * 3600
AI_KIND_CLASSIFY = "classify"
DELAYED_DELIVERIES_KEY = "deliveries:delayed"
DELAYED_POLL_INTERVAL = 20
DELAYED_BATCH = 100
FREE_QUOTA_TTL = 2 * 24 * 3600
FREE_FOOTER = (
    f"{emoji.CLOCK} <i>На Free заказы приходят через {int(FREE_DELAY.total_seconds() // 60)} минут. "
    "Pro — сразу и без лимита: /subscription</i>"
)


@dataclass(slots=True)
class ChatCounters:
    messages: int = 0
    orders: int = 0
    spam: int = 0
    last_message_at: datetime | None = None


@dataclass(slots=True)
class DeliveryJob:
    card: OrderCard
    recipients: list[Recipient]
    category_titles: dict[int, str]


@dataclass(slots=True)
class OrderProcessor:
    redis: Redis
    sessionmaker: async_sessionmaker[AsyncSession]
    bot: Bot
    config: Config
    ai: DeepSeekClient
    filters: OrderFilters | None = None
    matcher: CategoryMatcher | None = None
    ai_settings: AiSettings | None = None
    ai_prompt: str = ""
    category_slugs: dict[str, int] = field(default_factory=dict)
    rules_loaded_at: datetime | None = None
    chat_counters: defaultdict[int, ChatCounters] = field(default_factory=lambda: defaultdict(ChatCounters))
    account_orders: defaultdict[int, int] = field(default_factory=lambda: defaultdict(int))
    deliveries: asyncio.Queue[DeliveryJob] = field(default_factory=asyncio.Queue)

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(RAW_STREAM, CONSUMER_GROUP, id="$", mkstream=True)
        except ResponseError as error:
            if "BUSYGROUP" not in str(error):
                raise

    async def run(self) -> None:
        await self.ensure_group()
        while True:
            try:
                batches = await self.redis.xreadgroup(
                    CONSUMER_GROUP, CONSUMER_NAME, {RAW_STREAM: ">"}, count=READ_COUNT, block=READ_BLOCK_MS
                )
            except RedisError as error:
                logger.warning("Cannot read stream: %s", error)
                await asyncio.sleep(5)
                continue
            for _, messages in batches or []:
                for message_id, fields in messages:
                    try:
                        await self.process(decode_fields(fields))
                    except Exception:
                        logger.exception("Cannot process message %s", message_id)
                    await self.redis.xack(RAW_STREAM, CONSUMER_GROUP, message_id)

    async def run_counters_flush(self) -> None:
        while True:
            await asyncio.sleep(COUNTERS_FLUSH_INTERVAL)
            try:
                await self.flush_counters()
            except Exception:
                logger.exception("Cannot flush counters")

    async def run_deliveries(self) -> None:
        while True:
            job = await self.deliveries.get()
            try:
                await self.deliver(job)
            except Exception:
                logger.exception("Delivery of order %s failed", job.card.order_id)

    async def load_rules(self) -> tuple[OrderFilters, CategoryMatcher]:
        now = datetime.now(UTC)
        if (
            self.filters is None
            or self.matcher is None
            or self.rules_loaded_at is None
            or (now - self.rules_loaded_at).total_seconds() > RULES_TTL
        ):
            async with self.sessionmaker() as session:
                repo = RequestRepo(session)
                self.filters = await load_filters(repo)
                self.matcher = await load_category_matcher(repo)
                self.ai_settings = await load_ai_settings(repo, self.config.deepseek)
                categories = await repo.categories.active_children()
            self.category_slugs = {category.slug: category.id for category in categories}
            self.ai_prompt = build_classify_prompt(
                self.ai_settings.classify_prompt, [(category.slug, category.title) for category in categories]
            )
            self.rules_loaded_at = now
        return self.filters, self.matcher

    @property
    def ai_enabled(self) -> bool:
        return bool(self.ai_settings and self.ai_settings.enabled and self.ai.is_configured)

    async def classify(self, text: str, digest: str) -> OrderVerdict | None:
        cache_key = f"ai:{digest}"
        cached = await self.redis.get(cache_key)
        if cached:
            try:
                return OrderVerdict.from_data(json.loads(cached))
            except ValueError:
                pass
        try:
            verdict, usages = await self.ai.classify(self.ai_settings.model, self.ai_prompt, text)
        except AiError as error:
            await self.handle_ai_error(error)
            return None
        await self.save_usages(usages, kind=AI_KIND_CLASSIFY)
        await self.redis.set(cache_key, verdict.to_json(), ex=AI_VERDICT_TTL)
        return verdict

    async def save_usages(self, usages: list[AiCallUsage], kind: str) -> None:
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            for usage in usages:
                await repo.ai_usage.add(AiUsage(
                    kind=kind,
                    model=usage.model,
                    prompt_tokens=usage.prompt_tokens,
                    cache_hit_tokens=usage.cache_hit_tokens,
                    completion_tokens=usage.completion_tokens,
                    cost_usd=usage.cost_usd,
                ))
            await session.commit()

    async def handle_ai_error(self, error: AiError) -> None:
        logger.warning("AI classification failed: %s", error.message)
        if not error.disables_ai:
            return
        async with self.sessionmaker() as session:
            await RequestRepo(session).settings.set(AI_ENABLED_KEY, False)
            await session.commit()
        self.rules_loaded_at = None
        await notify_admins(
            self.bot,
            self.config.bot.admin_ids,
            f"{emoji.BELL} <b>ИИ выключен:</b> {error.message}. Заказы пока фильтруются по ключевым словам. "
            "Включить обратно можно в админке, раздел «ИИ».",
        )

    async def process(self, fields: dict[str, str]) -> None:
        chat_tg_id = int(fields["chat_id"])
        msg_id = int(fields["msg_id"])
        text = fields.get("text", "")
        if not await self.redis.set(f"msg:{chat_tg_id}:{msg_id}", 1, nx=True, ex=MESSAGE_DEDUP_TTL):
            return
        counters = self.chat_counters[chat_tg_id]
        counters.messages += 1
        counters.last_message_at = datetime.now(UTC)
        filters, matcher = await self.load_rules()
        verdict = filters.check(text)
        if verdict is FilterVerdict.SPAM:
            counters.spam += 1
            return
        if verdict is not FilterVerdict.OK:
            return
        digest = text_hash(text)
        if not await self.redis.set(f"txt:{digest}", 1, nx=True, ex=TEXT_DEDUP_TTL):
            return

        category_ids = matcher.match(text)
        verdict = await self.classify(text, digest) if self.ai_enabled else None
        if verdict is not None:
            if not verdict.accepted:
                counters.spam += 1
                return
            ai_categories = [self.category_slugs[slug] for slug in verdict.categories if slug in self.category_slugs]
            category_ids = list(dict.fromkeys([*ai_categories, *category_ids]))
        author_username = fields.get("sender_username") or None
        account_id = int(fields["account_id"]) if fields.get("account_id") else None
        sender_id = int(fields["sender_id"]) if fields.get("sender_id", "").lstrip("-").isdigit() else None
        contacts = extract_contacts(text)
        budget = extract_budget(text) or (verdict.budget if verdict else None)

        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            chat = await repo.chats.get_by_tg_id(chat_tg_id)
            chat_username = (chat.username if chat else None) or fields.get("chat_username") or None
            chat_title = (chat.title if chat else None) or fields.get("chat_title") or "чат"
            link = build_message_link(chat_tg_id, chat_username, msg_id)
            order_id = await repo.orders.create({
                "chat_id": chat.id if chat else None,
                "chat_tg_id": chat_tg_id,
                "msg_id": msg_id,
                "account_id": account_id,
                "author_id": sender_id,
                "author_username": author_username,
                "text": text,
                "text_hash": digest,
                "contacts": contacts,
                "category_ids": category_ids,
                "budget": budget,
                "link": link,
                "ai_is_order": verdict.is_order if verdict else None,
                "ai_summary": verdict.summary if verdict else None,
            })
            if order_id is None:
                await session.commit()
                return
            recipients = await find_recipients(repo, text, category_ids)
            await session.commit()

        counters.orders += 1
        if account_id is not None:
            self.account_orders[account_id] += 1
        logger.info("Order %s from %s: categories=%s recipients=%d", order_id, chat_tg_id, category_ids, len(recipients))
        if not recipients:
            return
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            pro_ids = await repo.subscriptions.pro_user_ids([item.user_id for item in recipients], datetime.now(UTC))
            free_limit = await get_free_daily_orders(repo)
        pro_recipients = [item for item in recipients if item.user_id in pro_ids]
        for item in recipients:
            if item.user_id not in pro_ids:
                await self.schedule_free_delivery(order_id, item, free_limit)
        if not pro_recipients:
            return
        card = OrderCard(
            order_id=order_id,
            text=text,
            chat_title=chat_title,
            author_username=author_username,
            contacts=contacts,
            budget=budget,
            link=link,
            summary=verdict.summary if verdict else None,
            with_ai_reply=self.ai_enabled,
        )
        titles = {category_id: matcher.title(category_id) or "заказ" for category_id in category_ids}
        await self.deliveries.put(DeliveryJob(card=card, recipients=pro_recipients, category_titles=titles))

    async def schedule_free_delivery(self, order_id: int, recipient: Recipient, daily_limit: int) -> None:
        today = datetime.now(self.config.bot.timezone).strftime("%Y%m%d")
        quota_key = f"free_quota:{recipient.user_id}:{today}"
        used = await self.redis.incr(quota_key)
        if used == 1:
            await self.redis.expire(quota_key, FREE_QUOTA_TTL)
        if used > daily_limit:
            return
        member = json.dumps({
            "order_id": order_id,
            "user_id": recipient.user_id,
            "category_id": recipient.category_id,
            "keyword": recipient.keyword,
        })
        due = datetime.now(UTC) + FREE_DELAY
        await self.redis.zadd(DELAYED_DELIVERIES_KEY, {member: due.timestamp()})

    async def run_delayed_deliveries(self) -> None:
        while True:
            try:
                await self.send_due_deliveries()
            except Exception:
                logger.exception("Delayed deliveries failed")
            await asyncio.sleep(DELAYED_POLL_INTERVAL)

    async def send_due_deliveries(self) -> int:
        now = datetime.now(UTC).timestamp()
        members = await self.redis.zrangebyscore(DELAYED_DELIVERIES_KEY, 0, now, start=0, num=DELAYED_BATCH)
        sent = 0
        _, matcher = await self.load_rules()
        for member in members:
            if not await self.redis.zrem(DELAYED_DELIVERIES_KEY, member):
                continue
            data = json.loads(member)
            card = await self.load_card(int(data["order_id"]))
            if card is None:
                continue
            recipient = Recipient(user_id=int(data["user_id"]), category_id=data.get("category_id"),
                                  keyword=data.get("keyword"))
            titles = {recipient.category_id: matcher.title(recipient.category_id) or "заказ"} if recipient.category_id else {}
            await self.deliver(DeliveryJob(card=card, recipients=[recipient], category_titles=titles))
            sent += 1
        return sent

    async def load_card(self, order_id: int) -> OrderCard | None:
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            order = await repo.orders.get(order_id)
            if order is None:
                return None
            chat = await repo.chats.get(order.chat_id) if order.chat_id else None
        return OrderCard(
            order_id=order.id,
            text=order.text,
            chat_title=(chat.title if chat else None) or "чат",
            author_username=order.author_username,
            contacts=list(order.contacts or []),
            budget=order.budget,
            link=order.link,
            summary=order.ai_summary,
            with_ai_reply=False,
            footer=FREE_FOOTER,
        )

    async def deliver(self, job: DeliveryJob) -> None:
        stats = await deliver_order(self.bot, job.card, job.recipients, job.category_titles)
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            await repo.orders.add_deliveries(job.card.order_id, stats.delivered)
            await repo.users.mark_blocked(stats.blocked)
            await session.commit()

    async def flush_counters(self) -> None:
        chat_counters = dict(self.chat_counters)
        account_orders = dict(self.account_orders)
        self.chat_counters.clear()
        self.account_orders.clear()
        if not chat_counters and not account_orders:
            return
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            for tg_id, counters in chat_counters.items():
                await repo.chats.add_counters(
                    tg_id, counters.messages, counters.orders, counters.spam,
                    counters.last_message_at or datetime.now(UTC),
                )
            for account_id, orders in account_orders.items():
                await repo.orders.add_account_counters(account_id, messages=0, orders=orders)
            await session.commit()


def decode_fields(fields: dict) -> dict[str, str]:
    return {
        (key.decode() if isinstance(key, bytes) else key): (value.decode() if isinstance(value, bytes) else value)
        for key, value in fields.items()
    }
