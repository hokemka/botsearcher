from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column

from tgbot.database.models.base import Base, CreatedAtMixin


class Order(CreatedAtMixin, Base):
    __tablename__ = "orders"
    __table_args__ = (UniqueConstraint("chat_tg_id", "msg_id", name="uq_orders_message"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    chat_id: Mapped[int | None] = mapped_column(ForeignKey("chats.id", ondelete="SET NULL"), index=True)
    chat_tg_id: Mapped[int] = mapped_column(BigInteger)
    msg_id: Mapped[int] = mapped_column(BigInteger)
    account_id: Mapped[int | None] = mapped_column(ForeignKey("accounts.id", ondelete="SET NULL"))
    author_id: Mapped[int | None] = mapped_column(BigInteger)
    author_username: Mapped[str | None] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    text_hash: Mapped[str] = mapped_column(String(40), index=True)
    contacts: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")
    category_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list, server_default="{}")
    budget: Mapped[str | None] = mapped_column(String(64))
    link: Mapped[str | None] = mapped_column(String(255))
    recipients: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    ai_is_order: Mapped[bool | None] = mapped_column(Boolean)
    ai_summary: Mapped[str | None] = mapped_column(Text)


class Delivery(Base):
    __tablename__ = "deliveries"

    order_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    feedback: Mapped[str | None] = mapped_column(String(16))
