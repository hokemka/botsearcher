import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal

from aiogram import Bot
from aiogram.types import LabeledPrice, PreCheckoutQuery, SuccessfulPayment

from tgbot.database.models import PaymentProvider, PaymentStatus, SubscriptionSource, Tariff
from tgbot.database.repositories import RequestRepo
from tgbot.services.subscriptions import STARS_SUBSCRIPTION_PERIOD, extend_subscription

logger = logging.getLogger(__name__)

STARS_CURRENCY = "XTR"
PAYLOAD_PREFIX = "t"


@dataclass(frozen=True, slots=True)
class InvoicePayload:
    tariff_id: int
    user_id: int

    def dumps(self) -> str:
        return f"{PAYLOAD_PREFIX}:{self.tariff_id}:{self.user_id}"

    @classmethod
    def loads(cls, raw: str) -> "InvoicePayload | None":
        parts = raw.split(":")
        if len(parts) != 3 or parts[0] != PAYLOAD_PREFIX or not parts[1].isdigit() or not parts[2].isdigit():
            return None
        return cls(tariff_id=int(parts[1]), user_id=int(parts[2]))


def invoice_description(tariff: Tariff) -> str:
    renew = " Продлевается автоматически каждые 30 дней, отключить можно в разделе «Подписка»." if tariff.is_recurring else ""
    return f"Заказы мгновенно и без лимита, все направления и ИИ-отклики на {tariff.days} дн.{renew}"


async def send_stars_invoice(bot: Bot, user_id: int, tariff: Tariff) -> str | None:
    payload = InvoicePayload(tariff.id, user_id).dumps()
    prices = [LabeledPrice(label=tariff.title, amount=tariff.price_stars)]
    if tariff.is_recurring:
        return await bot.create_invoice_link(
            title=tariff.title,
            description=invoice_description(tariff),
            payload=payload,
            currency=STARS_CURRENCY,
            prices=prices,
            subscription_period=STARS_SUBSCRIPTION_PERIOD,
        )
    await bot.send_invoice(
        chat_id=user_id,
        title=tariff.title,
        description=invoice_description(tariff),
        payload=payload,
        currency=STARS_CURRENCY,
        prices=prices,
    )
    return None


async def validate_pre_checkout(repo: RequestRepo, query: PreCheckoutQuery) -> str | None:
    payload = InvoicePayload.loads(query.invoice_payload)
    if payload is None or payload.user_id != query.from_user.id:
        return "Счёт устарел, откройте раздел «Подписка» и оплатите заново."
    if query.currency != STARS_CURRENCY:
        return "Неверная валюта счёта."
    tariff = await repo.tariffs.get(payload.tariff_id)
    if tariff is None or not tariff.is_active:
        return "Этот тариф больше не продаётся."
    if query.total_amount != tariff.price_stars:
        return "Цена тарифа изменилась, откройте раздел «Подписка» заново."
    user = await repo.users.get(query.from_user.id)
    if user is not None and user.is_banned:
        return "Доступ к боту ограничен."
    return None


async def process_successful_payment(repo: RequestRepo, user_id: int, payment: SuccessfulPayment) -> datetime | None:
    payload = InvoicePayload.loads(payment.invoice_payload)
    tariff = await repo.tariffs.get(payload.tariff_id) if payload else None
    now = datetime.now(UTC)
    payment_id = await repo.payments.create_paid(
        user_id=user_id,
        tariff_id=tariff.id if tariff else None,
        provider=PaymentProvider.STARS,
        external_id=payment.telegram_payment_charge_id,
        amount=Decimal(payment.total_amount),
        currency=payment.currency,
        payload=payment.invoice_payload[:128],
        paid_at=now,
    )
    if payment_id is None:
        logger.info("Duplicate Stars payment %s ignored", payment.telegram_payment_charge_id)
        return None
    expires_at = (
        datetime.fromtimestamp(payment.subscription_expiration_date, UTC)
        if payment.subscription_expiration_date else None
    )
    return await extend_subscription(
        repo,
        user_id,
        days=tariff.days if tariff else 30,
        source=SubscriptionSource.STARS,
        tariff_id=tariff.id if tariff else None,
        payment_id=payment_id,
        stars_charge_id=payment.telegram_payment_charge_id if payment.is_recurring else None,
        is_recurring=bool(payment.is_recurring),
        expires_at=expires_at,
    )


async def refund_stars_payment(bot: Bot, repo: RequestRepo, payment_id: int) -> bool:
    payment = await repo.payments.get(payment_id)
    if payment is None or payment.provider != PaymentProvider.STARS or payment.status != PaymentStatus.PAID:
        return False
    await bot.refund_star_payment(user_id=payment.user_id, telegram_payment_charge_id=payment.external_id)
    payment.status = PaymentStatus.REFUNDED
    subscription = await repo.subscriptions.by_payment(payment.id)
    if subscription is not None:
        subscription.expires_at = datetime.now(UTC)
        subscription.is_canceled = True
    return True


async def set_auto_renewal(bot: Bot, repo: RequestRepo, user_id: int, enabled: bool) -> bool:
    subscription = await repo.subscriptions.recurring(user_id, datetime.now(UTC))
    if subscription is None or subscription.stars_charge_id is None:
        return False
    await bot.edit_user_star_subscription(
        user_id=user_id,
        telegram_payment_charge_id=subscription.stars_charge_id,
        is_canceled=not enabled,
    )
    subscription.is_canceled = not enabled
    return True
