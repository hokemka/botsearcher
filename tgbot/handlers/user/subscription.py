import logging
from datetime import UTC, datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, PreCheckoutQuery

from config import Config
from tgbot import texts
from tgbot.database.models import PaymentProvider, Tariff, User
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import HelpAction, SubscriptionAction
from tgbot.keyboards.user import MENU_SUBSCRIPTION
from tgbot.services.ai import load_ai_settings
from tgbot.services.cryptopay import CryptoPayClient, CryptoPayError, create_crypto_payment, sync_crypto_payments
from tgbot.services.payments_stars import (
    process_successful_payment,
    send_stars_invoice,
    set_auto_renewal,
    validate_pre_checkout,
)
from tgbot.services.subscriptions import (
    CRYPTOBOT_ENABLED_KEY,
    FREE_CATEGORIES_LIMIT,
    FREE_DELAY,
    get_free_daily_orders,
    get_pro_until,
)
from tgbot.utils import emoji
from tgbot.utils.formatting import format_datetime
from tgbot.utils.messages import edit_or_send

logger = logging.getLogger(__name__)

router = Router(name="user_subscription")


def tariff_button_text(tariff: Tariff) -> str:
    suffix = " · автопродление" if tariff.is_recurring else ""
    return f"{tariff.title} · {tariff.price_stars} Stars{suffix}"


async def build_subscription_screen(repo: RequestRepo, user: User, config: Config) -> tuple[str, InlineKeyboardMarkup]:
    now = datetime.now(UTC)
    pro_until = await get_pro_until(repo, user.id)
    recurring = await repo.subscriptions.recurring(user.id, now)
    free_orders = await get_free_daily_orders(repo)
    ai_limit = (await load_ai_settings(repo, config.deepseek)).reply_daily_limit
    if pro_until:
        renew = ""
        if recurring is not None:
            renew = " · автопродление выключено" if recurring.is_canceled else " · продлится автоматически"
        status = f"{emoji.CHECK} <b>Pro</b> до {format_datetime(pro_until, config.bot.timezone)}{renew}"
    else:
        status = f"{emoji.CLOCK} <b>Free</b>"
    text = (
        f"<b>{emoji.WALLET} Подписка</b>\n\n"
        f"Сейчас: {status}\n\n"
        f"{emoji.CHECK} <b>Pro</b> — заказы сразу и без лимита, все направления, ИИ-отклики до {ai_limit} в день.\n"
        f"{emoji.CLOCK} <b>Free</b> — заказы с задержкой {int(FREE_DELAY.total_seconds() // 60)} минут, "
        f"до {free_orders} в день, {FREE_CATEGORIES_LIMIT} направление, без ИИ.\n\n"
        "Pro продлевается с даты окончания текущего срока, дни не сгорают."
    )
    rows = [
        [inline_button(tariff_button_text(tariff), SubscriptionAction(action="tariff", tariff_id=tariff.id),
                       emoji=emoji.GIFT)]
        for tariff in await repo.tariffs.active()
    ]
    if recurring is not None:
        rows.append([inline_button(
            "Включить автопродление" if recurring.is_canceled else "Отключить автопродление",
            SubscriptionAction(action="renew_on" if recurring.is_canceled else "renew_off"),
            emoji=emoji.LOADING,
        )])
    rows.append([inline_button("Условия", HelpAction(action="terms"), emoji=emoji.FILE)])
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


async def is_crypto_available(repo: RequestRepo, cryptopay: CryptoPayClient) -> bool:
    return cryptopay.is_configured and bool(await repo.settings.get(CRYPTOBOT_ENABLED_KEY, False))


@router.message(F.text == MENU_SUBSCRIPTION)
@router.message(Command("subscription"))
async def show_subscription(message: Message, user: User, repo: RequestRepo, config: Config, state: FSMContext) -> None:
    await state.clear()
    text, keyboard = await build_subscription_screen(repo, user, config)
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(SubscriptionAction.filter(F.action == "show"))
async def callback_show_subscription(callback: CallbackQuery, user: User, repo: RequestRepo, config: Config) -> None:
    text, keyboard = await build_subscription_screen(repo, user, config)
    await edit_or_send(callback, text, keyboard)
    await callback.answer()


@router.callback_query(SubscriptionAction.filter(F.action == "tariff"))
async def callback_tariff(
    callback: CallbackQuery, callback_data: SubscriptionAction, repo: RequestRepo, cryptopay: CryptoPayClient
) -> None:
    tariff = await repo.tariffs.get(callback_data.tariff_id)
    if tariff is None or not tariff.is_active:
        await callback.answer("Тариф больше не продаётся", show_alert=True)
        return
    renew = "\nКаждые 30 дней спишется автоматически, отключить можно в любой момент." if tariff.is_recurring else ""
    fiat = f" или {tariff.price_fiat:.0f} {tariff.fiat} криптой" if tariff.price_fiat else ""
    text = (
        f"<b>{emoji.GIFT} {escape(tariff.title)}</b>\n\n"
        f"Срок: <b>{tariff.days} дней</b>\n"
        f"Цена: <b>{tariff.price_stars} Stars</b>{fiat}{renew}\n\n"
        f"<i>Оплачивая, вы соглашаетесь с условиями использования (/terms).</i>"
    )
    rows = [[inline_button(f"Оплатить {tariff.price_stars} Stars",
                           SubscriptionAction(action="pay_stars", tariff_id=tariff.id), emoji=emoji.SEND_MONEY,
                           style="success")]]
    if tariff.price_fiat and await is_crypto_available(repo, cryptopay):
        rows.append([inline_button(f"Криптой · {tariff.price_fiat:.0f} {tariff.fiat}",
                                   SubscriptionAction(action="pay_crypto", tariff_id=tariff.id), emoji=emoji.CRYPTOBOT)])
    rows.append([back_button(SubscriptionAction(action="show"))])
    await edit_or_send(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))
    await callback.answer()


@router.callback_query(SubscriptionAction.filter(F.action == "pay_stars"))
async def callback_pay_stars(
    callback: CallbackQuery, callback_data: SubscriptionAction, repo: RequestRepo, bot: Bot, user: User
) -> None:
    tariff = await repo.tariffs.get(callback_data.tariff_id)
    if tariff is None or not tariff.is_active:
        await callback.answer("Тариф больше не продаётся", show_alert=True)
        return
    try:
        link = await send_stars_invoice(bot, user.id, tariff)
    except TelegramAPIError as error:
        logger.exception("Cannot create Stars invoice")
        await callback.answer(f"Не получилось выставить счёт: {error.message}", show_alert=True)
        return
    await callback.answer()
    if link:
        await bot.send_message(
            user.id,
            f"{emoji.GIFT} <b>{escape(tariff.title)}</b> — {tariff.price_stars} Stars каждые 30 дней.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
                inline_button(f"Оплатить {tariff.price_stars} Stars", url=link, emoji=emoji.SEND_MONEY, style="success"),
            ]]),
        )


@router.callback_query(SubscriptionAction.filter(F.action == "pay_crypto"))
async def callback_pay_crypto(
    callback: CallbackQuery,
    callback_data: SubscriptionAction,
    repo: RequestRepo,
    bot: Bot,
    user: User,
    cryptopay: CryptoPayClient,
) -> None:
    tariff = await repo.tariffs.get(callback_data.tariff_id)
    if tariff is None or not tariff.is_active or not await is_crypto_available(repo, cryptopay):
        await callback.answer("Оплата криптой сейчас недоступна", show_alert=True)
        return
    me = await bot.me()
    try:
        payment = await create_crypto_payment(repo, cryptopay, user.id, tariff, me.username)
    except CryptoPayError as error:
        logger.warning("Cannot create crypto invoice: %s", error)
        await callback.answer("CryptoBot сейчас не отвечает, попробуйте позже или оплатите Stars", show_alert=True)
        return
    await callback.answer()
    rows = []
    if payment.invoice_url:
        rows.append([inline_button("Оплатить", url=payment.invoice_url, emoji=emoji.CRYPTOBOT, style="success")])
    rows.append([inline_button("Проверить оплату", SubscriptionAction(action="check_crypto", payment_id=payment.id),
                               emoji=emoji.LOADING)])
    await bot.send_message(
        user.id,
        f"{emoji.CRYPTOBOT} <b>Счёт в CryptoBot</b>\n\n"
        f"{escape(tariff.title)} — <b>{tariff.price_fiat:.0f} {tariff.fiat}</b> в USDT, TON, BTC и других монетах.\n"
        "Счёт действует час. После оплаты Pro включится сам в течение минуты, или нажмите «Проверить оплату».",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(SubscriptionAction.filter(F.action == "check_crypto"))
async def callback_check_crypto(
    callback: CallbackQuery,
    callback_data: SubscriptionAction,
    repo: RequestRepo,
    user: User,
    config: Config,
    cryptopay: CryptoPayClient,
) -> None:
    payment = await repo.payments.get(callback_data.payment_id)
    if payment is None or payment.user_id != user.id or payment.provider != PaymentProvider.CRYPTOBOT:
        await callback.answer("Счёт не найден", show_alert=True)
        return
    if payment.status == "paid":
        await callback.answer("Этот счёт уже оплачен, Pro активен", show_alert=True)
        return
    try:
        activated = await sync_crypto_payments(repo, cryptopay, [payment])
    except CryptoPayError:
        await callback.answer("CryptoBot не отвечает, попробуйте через минуту", show_alert=True)
        return
    if not activated:
        await callback.answer("Оплата пока не пришла. Если уже оплатили — подождите минуту.", show_alert=True)
        return
    await callback.answer("Оплата получена!")
    await repo.session.commit()
    await callback.bot.send_message(
        user.id, f"{emoji.PARTY} <b>Pro активен</b> до {format_datetime(activated[0][1], config.bot.timezone)}."
    )


@router.callback_query(SubscriptionAction.filter(F.action.in_({"renew_on", "renew_off"})))
async def callback_toggle_renewal(
    callback: CallbackQuery, callback_data: SubscriptionAction, repo: RequestRepo, bot: Bot, user: User, config: Config
) -> None:
    enabled = callback_data.action == "renew_on"
    try:
        changed = await set_auto_renewal(bot, repo, user.id, enabled)
    except TelegramAPIError as error:
        await callback.answer(f"Telegram не дал изменить подписку: {error.message}", show_alert=True)
        return
    if not changed:
        await callback.answer("Активной подписки с автопродлением нет", show_alert=True)
        return
    text, keyboard = await build_subscription_screen(repo, user, config)
    await edit_or_send(callback, text, keyboard)
    await callback.answer("Автопродление включено" if enabled else "Автопродление отключено, Pro работает до конца срока")


@router.pre_checkout_query()
async def process_pre_checkout(query: PreCheckoutQuery, repo: RequestRepo) -> None:
    error = await validate_pre_checkout(repo, query)
    if error is None:
        await query.answer(ok=True)
        return
    await query.answer(ok=False, error_message=error)


@router.message(F.successful_payment)
async def process_payment(message: Message, user: User, repo: RequestRepo, config: Config) -> None:
    expires_at = await process_successful_payment(repo, user.id, message.successful_payment)
    if expires_at is None:
        return
    renewal = "продлён" if message.successful_payment.is_recurring and not message.successful_payment.is_first_recurring else "активен"
    await message.answer(
        f"{emoji.PARTY} <b>Pro {renewal}</b> до {format_datetime(expires_at, config.bot.timezone)}.\n\n"
        "Заказы теперь приходят сразу, без лимита, доступны все направления и ИИ-отклики."
    )


@router.message(Command("paysupport"))
async def cmd_pay_support(message: Message, config: Config) -> None:
    if config.bot.support_username:
        await message.answer(texts.PAY_SUPPORT.format(username=config.bot.support_username))
        return
    await message.answer(texts.PAY_SUPPORT_NOT_SET)
