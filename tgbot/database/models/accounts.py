from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func, true
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from tgbot.database.models.base import Base, CreatedAtMixin
from tgbot.database.models.proxies import Proxy


class AccountStatus(StrEnum):
    NEW = "new"
    ACTIVE = "active"
    FLOOD = "flood"
    BANNED = "banned"
    REVOKED = "revoked"
    DUPLICATED = "duplicated"
    FROZEN = "frozen"
    OFFLINE = "offline"
    DISABLED = "disabled"
    ERROR = "error"


class Account(CreatedAtMixin, Base):
    __tablename__ = "accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    phone: Mapped[str | None] = mapped_column(String(20), unique=True)
    tg_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    username: Mapped[str | None] = mapped_column(String(32))
    first_name: Mapped[str | None] = mapped_column(String(128))
    session_file: Mapped[str] = mapped_column(String(255), unique=True)
    api_id: Mapped[int] = mapped_column(Integer)
    api_hash: Mapped[str] = mapped_column(String(64))
    device: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    two_fa: Mapped[str | None] = mapped_column(String(255))
    proxy_id: Mapped[int | None] = mapped_column(ForeignKey("proxies.id", ondelete="SET NULL"), index=True)
    is_enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    status: Mapped[str] = mapped_column(String(16), default=AccountStatus.NEW.value, server_default=AccountStatus.NEW.value)
    status_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status_error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    msgs_read: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    orders_found: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

    proxy: Mapped[Proxy | None] = relationship(lazy="joined")

    @property
    def title(self) -> str:
        if self.phone:
            return f"+{self.phone}"
        if self.username:
            return f"@{self.username}"
        return f"#{self.id}"


class AccountEvent(Base):
    __tablename__ = "account_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("accounts.id", ondelete="CASCADE"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    old_status: Mapped[str] = mapped_column(String(16))
    new_status: Mapped[str] = mapped_column(String(16))
    error: Mapped[str | None] = mapped_column(String(128))
    details: Mapped[str | None] = mapped_column(Text)
