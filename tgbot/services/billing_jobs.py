import asyncio
import logging
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config import Config
from tgbot.database.models import PaymentProvider
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.builders import inline_button
from tgbot.keyboards.callbacks import SubscriptionAction
from tgbot.services.cryptopay import INVOICE_TTL, CryptoPayClient, CryptoPayError, sync_crypto_payments
from tgbot.utils import emoji
from tgbot.utils.formatting import format_datetime

logger = logging.getLogger(__name__)

CRYPTO_POLL_INTERVAL = 45
REMINDER_INTERVAL = 1800
REMIND_BEFORE = timedelta(days=1)
INVOICE_GRACE = timedelta(minutes=10)


async def poll_crypto_payments(
    bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], client: CryptoPayClient, config: Config
) -> int:
    if not client.is_configured:
        return 0
    cutoff = datetime.now(UTC) - INVOICE_TTL - INVOICE_GRACE
    async with sessionmaker() as session:
        repo = RequestRepo(session)
        await repo.payments.expire_pending(PaymentProvider.CRYPTOBOT, before=cutoff)
        pending = list(await repo.payments.pending(PaymentProvider.CRYPTOBOT, since=cutoff))
        activated = await sync_crypto_payments(repo, client, pending) if pending else []
        await session.commit()
    for payment, expires_at in activated:
        try:
            await bot.send_message(
                payment.user_id,
                f"{emoji.PARTY} <b>Оплата получена, Pro активен</b> до {format_datetime(expires_at, config.bot.timezone)}.",
            )
        except TelegramAPIError as error:
            logger.warning("Cannot notify %s about crypto payment: %s", payment.user_id, error)
    return len(activated)


async def send_expiry_reminders(bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], config: Config) -> int:
    now = datetime.now(UTC)
    sent = 0
    async with sessionmaker() as session:
        repo = RequestRepo(session)
        for subscription in await repo.subscriptions.due_reminders(now, now + REMIND_BEFORE):
            subscription.reminded_at = now
            if subscription.is_recurring and not subscription.is_canceled:
                continue
            try:
                await bot.send_message(
                    subscription.user_id,
                    f"{emoji.BELL} <b>Pro заканчивается</b> {format_datetime(subscription.expires_at, config.bot.timezone)}.\n\n"
                    "Дальше заказы пойдут с задержкой и лимитом. Продлить можно в разделе «Подписка».",
                    reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                        inline_button("Продлить Pro", SubscriptionAction(action="show"), emoji=emoji.GIFT, style="success"),
                    ]]),
                )
                sent += 1
            except TelegramAPIError as error:
                logger.debug("Cannot remind %s: %s", subscription.user_id, error)
        await session.commit()
    return sent


async def run_billing_jobs(
    bot: Bot, sessionmaker: async_sessionmaker[AsyncSession], client: CryptoPayClient, config: Config
) -> None:
    last_reminder = datetime.min.replace(tzinfo=UTC)
    while True:
        try:
            await poll_crypto_payments(bot, sessionmaker, client, config)
        except CryptoPayError as error:
            logger.warning("CryptoBot polling failed: %s", error)
        except Exception:
            logger.exception("CryptoBot polling crashed")
        if datetime.now(UTC) - last_reminder >= timedelta(seconds=REMINDER_INTERVAL):
            last_reminder = datetime.now(UTC)
            try:
                await send_expiry_reminders(bot, sessionmaker, config)
            except Exception:
                logger.exception("Subscription reminders failed")
        await asyncio.sleep(CRYPTO_POLL_INTERVAL)
