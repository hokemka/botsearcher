import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telethon import TelegramClient, errors, utils
from telethon.tl.functions.channels import JoinChannelRequest
from telethon.tl.functions.chatlists import CheckChatlistInviteRequest, JoinChatlistInviteRequest
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import Channel, ChatInviteAlready
from telethon.tl.types import Chat as TelethonChat

from tgbot.database.models import AccountChat, AccountChatStatus, Chat, ChatKind, ChatStatus
from tgbot.database.repositories import RequestRepo
from userbot.health import classify_error
from userbot.listener import MessageListener
from userbot.pool import AccountPool

logger = logging.getLogger(__name__)

JOIN_DELAY_SECONDS = (60, 180)
DAILY_JOIN_LIMIT = 25
CHATS_PER_ACCOUNT = 400
JOIN_TICK = 15
MAINTENANCE_INTERVAL = 60
ASSIGN_BATCH = 500
ACCOUNT_FULL_PAUSE = timedelta(hours=6)
DAILY_LIMIT_PAUSE = timedelta(hours=1)

CHAT_GONE_ERRORS = (
    errors.InviteHashExpiredError,
    errors.InviteHashInvalidError,
    errors.InviteHashEmptyError,
    errors.ChannelPrivateError,
    errors.ChannelInvalidError,
    errors.UsernameNotOccupiedError,
    errors.UsernameInvalidError,
)

JoinableEntity = Channel | TelethonChat


@dataclass(slots=True)
class JoinResult:
    status: AccountChatStatus
    entities: list[JoinableEntity] = field(default_factory=list)
    chat_failed: bool = False
    error: str | None = None
    pause_until: datetime | None = None
    folder_title: str | None = None


def entity_title(value) -> str | None:
    return getattr(value, "text", value) or None


def folder_title(invite) -> str | None:
    return entity_title(getattr(invite, "title", None))


@dataclass(slots=True)
class ChatManager:
    pool: AccountPool
    sessionmaker: async_sessionmaker[AsyncSession]
    listener: MessageListener
    next_join_at: dict[int, datetime] = field(default_factory=dict)

    async def run(self) -> None:
        last_maintenance = datetime.min.replace(tzinfo=UTC)
        while True:
            now = datetime.now(UTC)
            if now - last_maintenance >= timedelta(seconds=MAINTENANCE_INTERVAL):
                await self.safe(self.maintenance())
                last_maintenance = now
            await self.safe(self.join_tick())
            await asyncio.sleep(JOIN_TICK)

    @staticmethod
    async def safe(coro) -> None:
        try:
            await coro
        except Exception:
            logger.exception("Chat manager step failed")

    async def maintenance(self) -> None:
        await self.assign_unassigned()
        await self.refresh_listened()
        await self.flush_read_counters()

    async def refresh_listened(self) -> None:
        async with self.sessionmaker() as session:
            chat_ids = await RequestRepo(session).chats.active_tg_ids()
        self.listener.chat_ids.clear()
        self.listener.chat_ids.update(chat_ids)

    async def flush_read_counters(self) -> None:
        counters = dict(self.listener.read_counters)
        self.listener.read_counters.clear()
        if not counters:
            return
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            for account_id, messages in counters.items():
                await repo.orders.add_account_counters(account_id, messages=messages, orders=0)
            await session.commit()

    async def assign_unassigned(self) -> None:
        account_ids = list(self.pool.runners)
        if not account_ids:
            return
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            await repo.chats.drop_dead_links()
            chats = await repo.chats.unassigned(ASSIGN_BATCH)
            if not chats:
                await session.commit()
                return
            loads = await repo.chats.account_loads(account_ids)
            assigned = 0
            for chat in chats:
                account_id = min(account_ids, key=lambda candidate: loads.get(candidate, 0))
                if loads.get(account_id, 0) >= CHATS_PER_ACCOUNT:
                    break
                await repo.chats.link(account_id, chat.id)
                loads[account_id] = loads.get(account_id, 0) + 1
                assigned += 1
            await session.commit()
        if assigned:
            logger.info("Assigned %d chats to accounts", assigned)

    async def join_tick(self) -> None:
        now = datetime.now(UTC)
        for account_id, runner in list(self.pool.runners.items()):
            if self.next_join_at.get(account_id, now) > now:
                continue
            delay = await self.join_next(account_id, runner.client)
            if delay is not None:
                self.next_join_at[account_id] = delay

    async def join_next(self, account_id: int, client: TelegramClient) -> datetime | None:
        now = datetime.now(UTC)
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            if await repo.chats.joins_since(account_id, now - timedelta(days=1)) >= DAILY_JOIN_LIMIT:
                return now + DAILY_LIMIT_PAUSE
            link = await repo.chats.next_queued(account_id)
            if link is None:
                return None
            chat = await repo.chats.get(link.chat_id)
            if chat is None:
                return None
            target = (chat.id, chat.kind, chat.username, chat.invite_hash, chat.folder_slug, chat.tg_id)

        chat_id, kind, username, invite_hash, folder_slug, tg_id = target
        if kind == ChatKind.FOLDER:
            result = await self.expand_folder(client, folder_slug)
            await self.store_folder(account_id, chat_id, folder_slug, result)
        elif folder_slug and tg_id and not username and not invite_hash:
            await self.join_folder_chats(account_id, client, folder_slug)
            result = None
        else:
            result = await self.join_chat(client, username, invite_hash)
            await self.store_join(account_id, chat_id, result)

        if result is not None and result.pause_until:
            return result.pause_until
        return datetime.now(UTC) + timedelta(seconds=random.randint(*JOIN_DELAY_SECONDS))

    async def join_chat(self, client: TelegramClient, username: str | None, invite_hash: str | None) -> JoinResult:
        try:
            if invite_hash:
                try:
                    updates = await client(ImportChatInviteRequest(invite_hash))
                    return JoinResult(AccountChatStatus.JOINED, entities=list(updates.chats[:1]))
                except errors.UserAlreadyParticipantError:
                    invite = await client(CheckChatInviteRequest(invite_hash))
                    if isinstance(invite, ChatInviteAlready):
                        return JoinResult(AccountChatStatus.JOINED, entities=[invite.chat])
                    raise
            entity = await client.get_entity(username)
            if not isinstance(entity, Channel):
                return JoinResult(AccountChatStatus.FAILED, chat_failed=True, error="это не группа и не канал")
            await client(JoinChannelRequest(entity))
            return JoinResult(AccountChatStatus.JOINED, entities=[entity])
        except Exception as error:
            return self.join_error(error)

    def join_error(self, error: Exception) -> JoinResult:
        if isinstance(error, errors.InviteRequestSentError):
            return JoinResult(AccountChatStatus.REQUESTED, error="заявка на вступление отправлена")
        if isinstance(error, errors.FloodWaitError):
            return JoinResult(
                AccountChatStatus.QUEUED,
                error=f"флудвейт {error.seconds} сек",
                pause_until=datetime.now(UTC) + timedelta(seconds=error.seconds + 5),
            )
        if isinstance(error, errors.ChannelsTooMuchError):
            return JoinResult(
                AccountChatStatus.FAILED,
                error="у аккаунта лимит чатов",
                pause_until=datetime.now(UTC) + ACCOUNT_FULL_PAUSE,
            )
        if isinstance(error, CHAT_GONE_ERRORS) or isinstance(error, ValueError):
            return JoinResult(AccountChatStatus.FAILED, chat_failed=True, error=type(error).__name__)
        if isinstance(error, errors.RPCError) and "SLUG" in (error.message or ""):
            return JoinResult(AccountChatStatus.FAILED, chat_failed=True, error=error.message)
        change = classify_error(error)
        logger.warning("Join failed with account-level error: %r", error)
        return JoinResult(
            AccountChatStatus.QUEUED,
            error=change.details or change.error,
            pause_until=datetime.now(UTC) + timedelta(minutes=30),
        )

    async def store_join(self, account_id: int, chat_id: int, result: JoinResult) -> None:
        now = datetime.now(UTC)
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            link = await session.get(AccountChat, (account_id, chat_id))
            chat = await repo.chats.get(chat_id)
            if link is None or chat is None:
                return
            link.status = result.status
            link.error = result.error
            if result.status == AccountChatStatus.JOINED and result.entities:
                link.joined_at = now
                entity = result.entities[0]
                chat = await self.attach_entity(repo, chat, entity, account_id)
                if chat is not None:
                    self.listener.chat_ids.add(chat.tg_id)
            elif result.status == AccountChatStatus.REQUESTED:
                chat.status = ChatStatus.REQUESTED
                chat.status_error = result.error
            elif result.chat_failed:
                chat.status = ChatStatus.FAILED
                chat.status_error = result.error
            await session.commit()

    async def attach_entity(self, repo: RequestRepo, chat: Chat, entity: JoinableEntity, account_id: int) -> Chat | None:
        tg_id = utils.get_peer_id(entity)
        duplicate = await repo.chats.get_by_tg_id(tg_id)
        if duplicate is not None and duplicate.id != chat.id:
            await repo.chats.link(account_id, duplicate.id)
            link = await repo.session.get(AccountChat, (account_id, duplicate.id))
            if link is not None:
                link.status = AccountChatStatus.JOINED
                link.joined_at = datetime.now(UTC)
            duplicate.status = ChatStatus.ACTIVE
            await repo.session.delete(chat)
            return duplicate
        chat.tg_id = tg_id
        chat.title = entity_title(getattr(entity, "title", None)) or chat.title
        chat.username = getattr(entity, "username", None) or chat.username
        chat.status = ChatStatus.ACTIVE
        chat.status_error = None
        return chat

    async def expand_folder(self, client: TelegramClient, slug: str) -> JoinResult:
        try:
            invite = await client(CheckChatlistInviteRequest(slug=slug))
        except Exception as error:
            return self.join_error(error)
        entities = [chat for chat in invite.chats if isinstance(chat, Channel | TelethonChat)]
        return JoinResult(AccountChatStatus.JOINED, entities=entities, folder_title=folder_title(invite))

    async def store_folder(self, account_id: int, folder_id: int, slug: str, result: JoinResult) -> None:
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            folder = await repo.chats.get(folder_id)
            link = await session.get(AccountChat, (account_id, folder_id))
            if folder is None:
                return
            if result.status != AccountChatStatus.JOINED:
                if link is not None:
                    link.status = result.status
                    link.error = result.error
                if result.chat_failed:
                    folder.status = ChatStatus.FAILED
                    folder.status_error = result.error
                await session.commit()
                return

            known = set((await session.scalars(select(Chat.tg_id).where(Chat.tg_id.is_not(None)))).all())
            created = []
            for entity in result.entities:
                tg_id = utils.get_peer_id(entity)
                if tg_id in known:
                    continue
                known.add(tg_id)
                created.append(Chat(
                    kind=ChatKind.CHAT,
                    tg_id=tg_id,
                    title=entity_title(getattr(entity, "title", None)),
                    username=getattr(entity, "username", None),
                    folder_slug=slug,
                    status=ChatStatus.PENDING,
                ))
            await repo.chats.add_many(created)
            folder.status = ChatStatus.EXPANDED
            folder.title = result.folder_title or folder.title
            folder.status_error = f"чатов в папке: {len(result.entities)}, новых: {len(created)}"
            if link is not None:
                await session.delete(link)
            await session.commit()
        logger.info("Folder %s expanded into %d new chats", slug, len(created))

    async def join_folder_chats(self, account_id: int, client: TelegramClient, slug: str) -> None:
        async with self.sessionmaker() as session:
            pairs = await RequestRepo(session).chats.queued_folder_links(account_id, slug)
            wanted = {chat.tg_id: chat.id for _, chat in pairs}
        if not wanted:
            return

        try:
            invite = await client(CheckChatlistInviteRequest(slug=slug))
            already = {utils.get_peer_id(peer) for peer in getattr(invite, "already_peers", [])}
            entities = {utils.get_peer_id(chat): chat for chat in invite.chats}
            to_join = [entities[tg_id] for tg_id in wanted if tg_id in entities and tg_id not in already]
            if to_join:
                peers = [utils.get_input_peer(entity) for entity in to_join]
                await client(JoinChatlistInviteRequest(slug=slug, peers=peers))
            result = JoinResult(AccountChatStatus.JOINED)
            joined = {tg_id: entities[tg_id] for tg_id in wanted if tg_id in entities}
        except Exception as error:
            result = self.join_error(error)
            joined = {}

        for tg_id, chat_id in wanted.items():
            entity = joined.get(tg_id)
            if entity is not None:
                await self.store_join(account_id, chat_id, JoinResult(AccountChatStatus.JOINED, entities=[entity]))
            else:
                missing = JoinResult(
                    result.status if result.status != AccountChatStatus.JOINED else AccountChatStatus.FAILED,
                    chat_failed=result.chat_failed or result.status == AccountChatStatus.JOINED,
                    error=result.error or "чата больше нет в папке",
                )
                await self.store_join(account_id, chat_id, missing)

    async def leave(self, account_id: int | None, chat_tg_id: int | None) -> None:
        if account_id is None or chat_tg_id is None:
            return
        runner = self.pool.runners.get(account_id)
        self.listener.chat_ids.discard(chat_tg_id)
        if runner is None:
            return
        try:
            await runner.client.delete_dialog(chat_tg_id)
        except Exception as error:
            logger.warning("Account %s cannot leave chat %s: %r", account_id, chat_tg_id, error)
