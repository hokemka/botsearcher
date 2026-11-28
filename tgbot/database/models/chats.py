from datetime import datetime
from enum import StrEnum

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from tgbot.database.models.base import Base, CreatedAtMixin


class ChatKind(StrEnum):
    CHAT = "chat"
    FOLDER = "folder"


class ChatStatus(StrEnum):
    PENDING = "pending"
    ACTIVE = "active"
    REQUESTED = "requested"
    EXPANDED = "expanded"
    FAILED = "failed"


class AccountChatStatus(StrEnum):
    QUEUED = "queued"
    JOINED = "joined"
    REQUESTED = "requested"
    FAILED = "failed"


class Chat(CreatedAtMixin, Base):
    __tablename__ = "chats"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), default=ChatKind.CHAT.value, server_default=ChatKind.CHAT.value)
    tg_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    username: Mapped[str | None] = mapped_column(String(64), index=True)
    invite_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    folder_slug: Mapped[str | None] = mapped_column(String(64), index=True)
    title: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default=ChatStatus.PENDING.value, server_default=ChatStatus.PENDING.value)
    status_error: Mapped[str | None] = mapped_column(Text)
    messages_count: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    orders_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    spam_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    last_message_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def display_name(self) -> str:
        if self.title:
            return self.title
        if self.username:
            return f"@{self.username}"
        if self.kind == ChatKind.FOLDER:
            return f"папка {self.folder_slug}"
        if self.invite_hash:
            return f"инвайт {self.invite_hash[:10]}…"
        return f"чат #{self.id}"

    @property
    def link(self) -> str | None:
        if self.username:
            return f"https://t.me/{self.username}"
        if self.kind == ChatKind.FOLDER and self.folder_slug:
            return f"https://t.me/addlist/{self.folder_slug}"
        if self.invite_hash:
            return f"https://t.me/+{self.invite_hash}"
        return None


class AccountChat(Base):
    __tablename__ = "account_chats"

    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), primary_key=True, index=True)
    status: Mapped[str] = mapped_column(
        String(16), default=AccountChatStatus.QUEUED.value, server_default=AccountChatStatus.QUEUED.value
    )
    error: Mapped[str | None] = mapped_column(Text)
    queued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    joined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
