from collections.abc import Iterable
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import Account, Delivery, Order


class OrderRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, order_id: int) -> Order | None:
        return await self.session.get(Order, order_id)

    async def create(self, values: dict[str, Any]) -> int | None:
        stmt = (
            insert(Order)
            .values(**values)
            .on_conflict_do_nothing(constraint="uq_orders_message")
            .returning(Order.id)
        )
        return await self.session.scalar(stmt)

    async def add_deliveries(self, order_id: int, user_ids: Iterable[int]) -> None:
        values = [{"order_id": order_id, "user_id": user_id} for user_id in user_ids]
        if values:
            await self.session.execute(insert(Delivery).values(values).on_conflict_do_nothing())
            await self.session.execute(
                update(Order).where(Order.id == order_id).values(recipients=Order.recipients + len(values))
            )

    async def set_feedback(self, order_id: int, user_id: int, feedback: str) -> bool:
        result = await self.session.execute(
            update(Delivery)
            .where(Delivery.order_id == order_id, Delivery.user_id == user_id)
            .values(feedback=feedback)
        )
        return bool(result.rowcount)

    async def count(self, since: datetime | None = None) -> int:
        stmt = select(func.count()).select_from(Order)
        if since is not None:
            stmt = stmt.where(Order.created_at >= since)
        return await self.session.scalar(stmt) or 0

    async def count_deliveries(self, since: datetime | None = None) -> int:
        stmt = select(func.count()).select_from(Delivery)
        if since is not None:
            stmt = stmt.where(Delivery.sent_at >= since)
        return await self.session.scalar(stmt) or 0

    async def count_irrelevant(self, since: datetime | None = None) -> int:
        stmt = select(func.count()).select_from(Delivery).where(Delivery.feedback.is_not(None))
        if since is not None:
            stmt = stmt.where(Delivery.sent_at >= since)
        return await self.session.scalar(stmt) or 0

    async def count_delivered_to(self, user_id: int) -> int:
        stmt = select(func.count()).select_from(Delivery).where(Delivery.user_id == user_id)
        return await self.session.scalar(stmt) or 0

    async def add_account_counters(self, account_id: int, messages: int, orders: int) -> None:
        await self.session.execute(
            update(Account)
            .where(Account.id == account_id)
            .values(msgs_read=Account.msgs_read + messages, orders_found=Account.orders_found + orders)
        )
