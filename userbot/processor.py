import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime

from aiogram import Bot
from redis.asyncio import Redis
from redis.exceptions import RedisError, ResponseError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tgbot.database.repositories import RequestRepo
from tgbot.services.filters import FilterVerdict, OrderFilters, load_filters
from tgbot.services.matching import CategoryMatcher, Recipient, find_recipients, load_category_matcher
from tgbot.services.order_notifications import OrderCard, build_message_link, deliver_order
from tgbot.services.text import extract_budget, extract_contacts, text_hash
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
    filters: OrderFilters | None = None
    matcher: CategoryMatcher | None = None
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
            self.rules_loaded_at = now
        return self.filters, self.matcher

    async def process(self, fields: dict[str, str]) -> None:
        chat_tg_id = int(fields["chat_id"])
        msg_id = int(fields["msg_id"])
        text = fields.get("text", "")
        counters = self.chat_counters[chat_tg_id]
        counters.messages += 1
        counters.last_message_at = datetime.now(UTC)

        if not await self.redis.set(f"msg:{chat_tg_id}:{msg_id}", 1, nx=True, ex=MESSAGE_DEDUP_TTL):
            return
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
        author_username = fields.get("sender_username") or None
        account_id = int(fields["account_id"]) if fields.get("account_id") else None
        sender_id = int(fields["sender_id"]) if fields.get("sender_id", "").lstrip("-").isdigit() else None
        contacts = extract_contacts(text)
        budget = extract_budget(text)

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
        card = OrderCard(
            order_id=order_id,
            text=text,
            chat_title=chat_title,
            author_username=author_username,
            contacts=contacts,
            budget=budget,
            link=link,
        )
        titles = {category_id: matcher.title(category_id) or "заказ" for category_id in category_ids}
        await self.deliveries.put(DeliveryJob(card=card, recipients=recipients, category_titles=titles))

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
