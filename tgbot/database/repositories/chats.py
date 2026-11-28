from collections.abc import Iterable, Sequence
from datetime import datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from tgbot.database.models import Account, AccountChat, AccountChatStatus, AccountStatus, Chat, ChatKind, ChatStatus

LIVE_LINK_STATUSES = (AccountChatStatus.QUEUED, AccountChatStatus.JOINED, AccountChatStatus.REQUESTED)
FATAL_ACCOUNT_STATUSES = (
    AccountStatus.BANNED,
    AccountStatus.REVOKED,
    AccountStatus.DUPLICATED,
    AccountStatus.FROZEN,
)
ASSIGNABLE_CHAT_STATUSES = (ChatStatus.PENDING, ChatStatus.ACTIVE, ChatStatus.REQUESTED)


class ChatRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, chat_id: int) -> Chat | None:
        return await self.session.get(Chat, chat_id)

    async def get_by_tg_id(self, tg_id: int) -> Chat | None:
        return await self.session.scalar(select(Chat).where(Chat.tg_id == tg_id))

    async def existing_keys(self) -> set[str]:
        rows = await self.session.execute(select(Chat.username, Chat.invite_hash, Chat.folder_slug, Chat.kind))
        keys: set[str] = set()
        for username, invite_hash, folder_slug, kind in rows.all():
            if kind == ChatKind.FOLDER and folder_slug:
                keys.add(f"folder:{folder_slug}")
            elif invite_hash:
                keys.add(f"invite:{invite_hash}")
            elif username:
                keys.add(f"username:{username.lower()}")
        return keys

    async def add_many(self, chats: Iterable[Chat]) -> list[Chat]:
        items = list(chats)
        self.session.add_all(items)
        await self.session.flush()
        return items

    async def page(self, offset: int, limit: int) -> Sequence[Chat]:
        stmt = select(Chat).order_by(Chat.id).offset(offset).limit(limit)
        return (await self.session.scalars(stmt)).all()

    async def count(self) -> int:
        return await self.session.scalar(select(func.count()).select_from(Chat)) or 0

    async def count_by_status(self) -> dict[str, int]:
        rows = await self.session.execute(select(Chat.status, func.count()).group_by(Chat.status))
        return {status: count for status, count in rows.all()}

    async def top(self, limit: int) -> Sequence[Chat]:
        stmt = (
            select(Chat)
            .where(Chat.kind == ChatKind.CHAT, Chat.orders_count > 0)
            .order_by(Chat.orders_count.desc(), Chat.id)
            .limit(limit)
        )
        return (await self.session.scalars(stmt)).all()

    async def totals(self) -> tuple[int, int, int]:
        stmt = select(
            func.coalesce(func.sum(Chat.messages_count), 0),
            func.coalesce(func.sum(Chat.orders_count), 0),
            func.coalesce(func.sum(Chat.spam_count), 0),
        )
        messages, orders, spam = (await self.session.execute(stmt)).one()
        return int(messages), int(orders), int(spam)

    async def active_tg_ids(self) -> set[int]:
        stmt = select(Chat.tg_id).where(Chat.status == ChatStatus.ACTIVE, Chat.tg_id.is_not(None))
        return set((await self.session.scalars(stmt)).all())

    async def delete(self, chat_ids: Iterable[int]) -> None:
        for chat in await self.by_ids(chat_ids):
            await self.session.delete(chat)

    async def by_ids(self, chat_ids: Iterable[int]) -> Sequence[Chat]:
        ids = list(chat_ids)
        if not ids:
            return []
        return (await self.session.scalars(select(Chat).where(Chat.id.in_(ids)))).all()

    async def dead(self, silent_since: datetime) -> Sequence[Chat]:
        stmt = (
            select(Chat)
            .where(
                Chat.kind == ChatKind.CHAT,
                or_(
                    Chat.status == ChatStatus.FAILED,
                    and_(
                        Chat.status == ChatStatus.ACTIVE,
                        func.coalesce(Chat.last_message_at, Chat.created_at) < silent_since,
                    ),
                ),
            )
            .order_by(Chat.id)
        )
        return (await self.session.scalars(stmt)).all()

    def live_links_subquery(self):
        return (
            select(AccountChat.chat_id)
            .join(Account, Account.id == AccountChat.account_id)
            .where(
                AccountChat.status.in_(list(LIVE_LINK_STATUSES)),
                Account.is_enabled,
                Account.status.not_in(list(FATAL_ACCOUNT_STATUSES)),
            )
        )

    async def unassigned(self, limit: int) -> Sequence[Chat]:
        stmt = (
            select(Chat)
            .where(Chat.status.in_(list(ASSIGNABLE_CHAT_STATUSES)), Chat.id.not_in(self.live_links_subquery()))
            .order_by(Chat.id)
            .limit(limit)
        )
        return (await self.session.scalars(stmt)).all()

    async def drop_dead_links(self) -> None:
        dead_accounts = select(Account.id).where(
            or_(~Account.is_enabled, Account.status.in_(list(FATAL_ACCOUNT_STATUSES)))
        )
        await self.session.execute(
            update(AccountChat)
            .where(AccountChat.account_id.in_(dead_accounts), AccountChat.status != AccountChatStatus.FAILED)
            .values(status=AccountChatStatus.FAILED, error="аккаунт выбыл")
        )

    async def account_loads(self, account_ids: Iterable[int]) -> dict[int, int]:
        ids = list(account_ids)
        if not ids:
            return {}
        stmt = (
            select(AccountChat.account_id, func.count())
            .where(AccountChat.account_id.in_(ids), AccountChat.status.in_(list(LIVE_LINK_STATUSES)))
            .group_by(AccountChat.account_id)
        )
        rows = await self.session.execute(stmt)
        return {account_id: count for account_id, count in rows.all()}

    async def link(self, account_id: int, chat_id: int) -> None:
        existing = await self.session.get(AccountChat, (account_id, chat_id))
        if existing is None:
            self.session.add(AccountChat(account_id=account_id, chat_id=chat_id, status=AccountChatStatus.QUEUED))
            return
        existing.status = AccountChatStatus.QUEUED
        existing.error = None
        existing.queued_at = func.now()

    async def next_queued(self, account_id: int) -> AccountChat | None:
        stmt = (
            select(AccountChat)
            .where(AccountChat.account_id == account_id, AccountChat.status == AccountChatStatus.QUEUED)
            .order_by(AccountChat.queued_at, AccountChat.chat_id)
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def queued_folder_links(self, account_id: int, folder_slug: str) -> Sequence[tuple[AccountChat, Chat]]:
        stmt = (
            select(AccountChat, Chat)
            .join(Chat, Chat.id == AccountChat.chat_id)
            .where(
                AccountChat.account_id == account_id,
                AccountChat.status == AccountChatStatus.QUEUED,
                Chat.folder_slug == folder_slug,
                Chat.kind == ChatKind.CHAT,
                Chat.tg_id.is_not(None),
            )
        )
        return [(link, chat) for link, chat in (await self.session.execute(stmt)).all()]

    async def joins_since(self, account_id: int, since: datetime) -> int:
        stmt = (
            select(func.count())
            .select_from(AccountChat)
            .where(AccountChat.account_id == account_id, AccountChat.joined_at >= since)
        )
        return await self.session.scalar(stmt) or 0

    async def listeners(self, chat_id: int) -> Sequence[AccountChat]:
        stmt = (
            select(AccountChat)
            .where(AccountChat.chat_id == chat_id)
            .order_by(AccountChat.queued_at.desc())
        )
        return (await self.session.scalars(stmt)).all()

    async def joined_links(self, chat_id: int) -> Sequence[AccountChat]:
        stmt = select(AccountChat).where(
            AccountChat.chat_id == chat_id, AccountChat.status == AccountChatStatus.JOINED
        )
        return (await self.session.scalars(stmt)).all()

    async def count_for_account(self, account_id: int) -> int:
        stmt = (
            select(func.count())
            .select_from(AccountChat)
            .where(AccountChat.account_id == account_id, AccountChat.status == AccountChatStatus.JOINED)
        )
        return await self.session.scalar(stmt) or 0

    async def add_counters(
        self, tg_id: int, messages: int, orders: int, spam: int, last_message_at: datetime
    ) -> None:
        await self.session.execute(
            update(Chat)
            .where(Chat.tg_id == tg_id)
            .values(
                messages_count=Chat.messages_count + messages,
                orders_count=Chat.orders_count + orders,
                spam_count=Chat.spam_count + spam,
                last_message_at=func.greatest(func.coalesce(Chat.last_message_at, last_message_at), last_message_at),
            )
        )

    async def get_with_accounts(self, chat_id: int) -> tuple[Chat | None, list[tuple[AccountChat, Account]]]:
        chat = await self.get(chat_id)
        if chat is None:
            return None, []
        stmt = (
            select(AccountChat, Account)
            .join(Account, Account.id == AccountChat.account_id)
            .where(AccountChat.chat_id == chat_id)
            .options(joinedload(Account.proxy))
            .order_by(AccountChat.queued_at.desc())
        )
        return chat, [(link, account) for link, account in (await self.session.execute(stmt)).all()]
