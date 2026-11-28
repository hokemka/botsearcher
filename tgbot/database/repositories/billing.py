from collections.abc import Iterable, Sequence
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import Payment, PaymentProvider, PaymentStatus, Subscription, Tariff


class TariffRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, tariff_id: int) -> Tariff | None:
        return await self.session.get(Tariff, tariff_id)

    async def all(self) -> Sequence[Tariff]:
        return (await self.session.scalars(select(Tariff).order_by(Tariff.sort, Tariff.id))).all()

    async def active(self) -> Sequence[Tariff]:
        stmt = select(Tariff).where(Tariff.is_active).order_by(Tariff.sort, Tariff.id)
        return (await self.session.scalars(stmt)).all()


class SubscriptionRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, subscription: Subscription) -> Subscription:
        self.session.add(subscription)
        await self.session.flush()
        return subscription

    async def expires_at(self, user_id: int) -> datetime | None:
        stmt = select(func.max(Subscription.expires_at)).where(Subscription.user_id == user_id)
        return await self.session.scalar(stmt)

    async def latest(self, user_id: int) -> Subscription | None:
        stmt = (
            select(Subscription)
            .where(Subscription.user_id == user_id)
            .order_by(Subscription.expires_at.desc())
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def recurring(self, user_id: int, now: datetime) -> Subscription | None:
        stmt = (
            select(Subscription)
            .where(
                Subscription.user_id == user_id,
                Subscription.is_recurring,
                Subscription.stars_charge_id.is_not(None),
                Subscription.expires_at > now,
            )
            .order_by(Subscription.expires_at.desc())
            .limit(1)
        )
        return await self.session.scalar(stmt)

    async def pro_user_ids(self, user_ids: Iterable[int], now: datetime) -> set[int]:
        ids = list(user_ids)
        if not ids:
            return set()
        stmt = select(Subscription.user_id).where(Subscription.user_id.in_(ids), Subscription.expires_at > now).distinct()
        return set((await self.session.scalars(stmt)).all())

    async def count_active(self, now: datetime) -> int:
        stmt = select(func.count(func.distinct(Subscription.user_id))).where(Subscription.expires_at > now)
        return await self.session.scalar(stmt) or 0

    async def due_reminders(self, now: datetime, until: datetime) -> Sequence[Subscription]:
        latest = (
            select(Subscription.user_id, func.max(Subscription.expires_at).label("expires_at"))
            .group_by(Subscription.user_id)
            .subquery()
        )
        stmt = (
            select(Subscription)
            .join(latest, (latest.c.user_id == Subscription.user_id) & (latest.c.expires_at == Subscription.expires_at))
            .where(
                Subscription.expires_at > now,
                Subscription.expires_at <= until,
                Subscription.reminded_at.is_(None),
            )
        )
        return (await self.session.scalars(stmt)).all()

    async def by_payment(self, payment_id: int) -> Subscription | None:
        return await self.session.scalar(select(Subscription).where(Subscription.payment_id == payment_id))


class PaymentRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, payment_id: int) -> Payment | None:
        return await self.session.get(Payment, payment_id)

    async def create_paid(
        self,
        user_id: int,
        tariff_id: int | None,
        provider: PaymentProvider,
        external_id: str,
        amount: Decimal,
        currency: str,
        payload: str | None,
        paid_at: datetime,
    ) -> int | None:
        stmt = (
            insert(Payment)
            .values(
                user_id=user_id, tariff_id=tariff_id, provider=provider.value, external_id=external_id,
                amount=amount, currency=currency, status=PaymentStatus.PAID.value, payload=payload, paid_at=paid_at,
            )
            .on_conflict_do_nothing(constraint="uq_payments_external")
            .returning(Payment.id)
        )
        return await self.session.scalar(stmt)

    async def add(self, payment: Payment) -> Payment:
        self.session.add(payment)
        await self.session.flush()
        return payment

    async def mark_paid_if_pending(self, payment_id: int, paid_at: datetime) -> bool:
        result = await self.session.execute(
            update(Payment)
            .where(Payment.id == payment_id, Payment.status == PaymentStatus.PENDING)
            .values(status=PaymentStatus.PAID, paid_at=paid_at)
        )
        return bool(result.rowcount)

    async def pending(self, provider: PaymentProvider, since: datetime) -> Sequence[Payment]:
        stmt = select(Payment).where(
            Payment.provider == provider,
            Payment.status == PaymentStatus.PENDING,
            Payment.created_at >= since,
        )
        return (await self.session.scalars(stmt)).all()

    async def expire_pending(self, provider: PaymentProvider, before: datetime) -> None:
        await self.session.execute(
            update(Payment)
            .where(Payment.provider == provider, Payment.status == PaymentStatus.PENDING, Payment.created_at < before)
            .values(status=PaymentStatus.EXPIRED)
        )

    async def by_user(self, user_id: int, provider: PaymentProvider | None = None, limit: int = 10) -> Sequence[Payment]:
        stmt = select(Payment).where(Payment.user_id == user_id, Payment.status != PaymentStatus.PENDING)
        if provider is not None:
            stmt = stmt.where(Payment.provider == provider)
        return (await self.session.scalars(stmt.order_by(Payment.created_at.desc()).limit(limit))).all()

    async def revenue(self, provider: PaymentProvider, since: datetime | None = None) -> tuple[int, Decimal]:
        stmt = select(func.count(), func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.provider == provider, Payment.status == PaymentStatus.PAID
        )
        if since is not None:
            stmt = stmt.where(Payment.paid_at >= since)
        count, total = (await self.session.execute(stmt)).one()
        return count, Decimal(total)
