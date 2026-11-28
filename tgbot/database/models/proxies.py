from datetime import datetime
from enum import StrEnum

from sqlalchemy import DateTime, Integer, SmallInteger, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from tgbot.database.models.base import Base, CreatedAtMixin


class ProxyType(StrEnum):
    SOCKS5 = "socks5"
    SOCKS4 = "socks4"
    HTTP = "http"
    MTPROTO = "mtproto"


class ProxyStatus(StrEnum):
    UNCHECKED = "unchecked"
    ALIVE = "alive"
    DEAD = "dead"


class Proxy(CreatedAtMixin, Base):
    __tablename__ = "proxies"
    __table_args__ = (
        UniqueConstraint("host", "port", "username", name="uq_proxies_address", postgresql_nulls_not_distinct=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(16))
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int] = mapped_column(Integer)
    username: Mapped[str | None] = mapped_column(String(255))
    password: Mapped[str | None] = mapped_column(String(255))
    secret: Mapped[str | None] = mapped_column(String(512))
    status: Mapped[str] = mapped_column(
        String(16), default=ProxyStatus.UNCHECKED.value, server_default=ProxyStatus.UNCHECKED.value
    )
    ping_ms: Mapped[int | None] = mapped_column(Integer)
    exit_ip: Mapped[str | None] = mapped_column(String(64))
    last_check_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    fails: Mapped[int] = mapped_column(SmallInteger, default=0, server_default="0")

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"
