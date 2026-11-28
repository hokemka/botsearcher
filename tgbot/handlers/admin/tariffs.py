import logging
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from config import Config
from tgbot.database.models import PaymentProvider, PaymentStatus, Tariff
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import EditTariffs
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction, TariffAdminAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.cryptopay import CryptoPayClient
from tgbot.services.payments_stars import refund_stars_payment
from tgbot.services.subscriptions import (
    CRYPTOBOT_ENABLED_KEY,
    FREE_DAILY_ORDERS_KEY,
    get_free_daily_orders,
)
from tgbot.utils import emoji
from tgbot.utils.formatting import format_datetime, plural
from tgbot.utils.messages import edit_or_send

logger = logging.getLogger(__name__)

router = Router(name="admin_tariffs")

FREE_ORDERS_CHOICES = (3, 5, 10, 20, 30)
MAX_STARS_PRICE = 10000


def orders_word(count: int) -> str:
    return plural(count, "заказ", "заказа", "заказов")


async def get_stars_balance(bot: Bot) -> int | None:
    try:
        return (await bot.get_my_star_balance()).amount
    except TelegramAPIError as error:
        logger.debug("Cannot load Stars balance: %s", error)
        return None


async def build_menu(repo: RequestRepo, bot: Bot, cryptopay: CryptoPayClient) -> tuple[str, InlineKeyboardMarkup]:
    now = datetime.now(UTC)
    month_ago = now - timedelta(days=30)
    tariffs = list(await repo.tariffs.all())
    stars_count, stars_total = await repo.payments.revenue(PaymentProvider.STARS)
    stars_month_count, stars_month = await repo.payments.revenue(PaymentProvider.STARS, month_ago)
    crypto_count, crypto_total = await repo.payments.revenue(PaymentProvider.CRYPTOBOT)
    crypto_month_count, crypto_month = await repo.payments.revenue(PaymentProvider.CRYPTOBOT, month_ago)
    balance = await get_stars_balance(bot)
    crypto_enabled = bool(await repo.settings.get(CRYPTOBOT_ENABLED_KEY, False))
    free_orders = await get_free_daily_orders(repo)
    crypto_state = (
        "не настроен (нет [cryptobot] token)" if not cryptopay.is_configured
        else "включён" if crypto_enabled else "выключен"
    )
    lines = [
        f"<b>{emoji.MONEY} Тарифы и оплаты</b>\n",
        f"{emoji.PEOPLE} Pro сейчас: <b>{await repo.subscriptions.count_active(now)}</b>",
        f"{emoji.RECEIVE_MONEY} Баланс Stars: <b>{balance if balance is not None else '—'}</b>",
        f"Stars: <b>{stars_count}</b> опл. · <b>{stars_total:.0f}</b> (30 дней: {stars_month_count} · {stars_month:.0f})",
        f"CryptoBot: <b>{crypto_count}</b> опл. · <b>{crypto_total:.0f}</b> (30 дней: {crypto_month_count} · {crypto_month:.0f})",
        f"\n{emoji.CRYPTOBOT} CryptoBot: <b>{crypto_state}</b>",
        f"{emoji.CLOCK} Free: до <b>{free_orders}</b> {orders_word(free_orders)} в день",
        "\n<b>Тарифы</b>",
    ]
    for tariff in tariffs:
        fiat = f" · {tariff.price_fiat:.0f} {tariff.fiat}" if tariff.price_fiat else ""
        hidden = " · скрыт" if not tariff.is_active else ""
        renew = " · автопродление" if tariff.is_recurring else ""
        lines.append(f"• {escape(tariff.title)}: {tariff.price_stars} Stars{fiat}, {tariff.days} дн.{renew}{hidden}")
    lines.append(f"\n{emoji.INFO} Выдать Pro вручную — в карточке пользователя (раздел «Пользователи»).")

    rows = [
        [inline_button(tariff.title, TariffAdminAction(action="open", tariff_id=tariff.id),
                       emoji=emoji.GIFT if tariff.is_active else emoji.HIDDEN)]
        for tariff in tariffs
    ]
    if cryptopay.is_configured:
        rows.append([inline_button(
            "CryptoBot: выключить" if crypto_enabled else "CryptoBot: включить",
            TariffAdminAction(action="toggle_crypto"),
            emoji=emoji.CRYPTOBOT,
            style="danger" if crypto_enabled else "success",
        )])
    rows.append([inline_button(f"Free: {free_orders} {orders_word(free_orders)} в день", TariffAdminAction(action="free_limit"),
                               emoji=emoji.CLOCK)])
    rows.append([inline_button("Возврат Stars", TariffAdminAction(action="refund_start"), emoji=emoji.SEND_MONEY)])
    rows.append([back_button(AdminAction(section="home"))])
    return "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows)


@router.callback_query(AdminAction.filter(F.section == "tariffs"))
@router.callback_query(TariffAdminAction.filter(F.action == "menu"))
async def callback_tariffs_menu(
    callback: CallbackQuery, repo: RequestRepo, bot: Bot, cryptopay: CryptoPayClient, state: FSMContext
) -> None:
    await state.clear()
    await callback.answer()
    text, keyboard = await build_menu(repo, bot, cryptopay)
    await edit_or_send(callback, text, keyboard)


def tariff_keyboard(tariff: Tariff) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Цена в Stars", TariffAdminAction(action="price_stars", tariff_id=tariff.id), emoji=emoji.MONEY),
            inline_button("Цена в валюте", TariffAdminAction(action="price_fiat", tariff_id=tariff.id), emoji=emoji.WALLET),
        ],
        [inline_button(
            "Скрыть" if tariff.is_active else "Показать",
            TariffAdminAction(action="toggle", tariff_id=tariff.id),
            emoji=emoji.HIDDEN if tariff.is_active else emoji.EYE,
        )],
        [back_button(TariffAdminAction(action="menu"))],
    ])


def tariff_text(tariff: Tariff) -> str:
    fiat = f"{tariff.price_fiat:.2f} {tariff.fiat}" if tariff.price_fiat else "не задана"
    return (
        f"<b>{emoji.GIFT} {escape(tariff.title)}</b>\n\n"
        f"Срок: <b>{tariff.days} дн.</b>\n"
        f"Stars: <b>{tariff.price_stars}</b>\n"
        f"Валюта (CryptoBot): <b>{fiat}</b>\n"
        f"Автопродление Stars: <b>{'да, каждые 30 дней' if tariff.is_recurring else 'нет'}</b>\n"
        f"Статус: <b>{'продаётся' if tariff.is_active else 'скрыт'}</b>"
    )


@router.callback_query(TariffAdminAction.filter(F.action == "open"))
async def callback_tariff(callback: CallbackQuery, callback_data: TariffAdminAction, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    tariff = await repo.tariffs.get(callback_data.tariff_id)
    if tariff is None:
        await callback.answer("Тариф не найден", show_alert=True)
        return
    await edit_or_send(callback, tariff_text(tariff), tariff_keyboard(tariff))
    await callback.answer()


@router.callback_query(TariffAdminAction.filter(F.action == "toggle"))
async def callback_toggle_tariff(callback: CallbackQuery, callback_data: TariffAdminAction, repo: RequestRepo) -> None:
    tariff = await repo.tariffs.get(callback_data.tariff_id)
    if tariff is None:
        await callback.answer("Тариф не найден", show_alert=True)
        return
    tariff.is_active = not tariff.is_active
    await edit_or_send(callback, tariff_text(tariff), tariff_keyboard(tariff))
    await callback.answer("Тариф снова продаётся" if tariff.is_active else "Тариф скрыт")


@router.callback_query(TariffAdminAction.filter(F.action.in_({"price_stars", "price_fiat"})))
async def callback_ask_price(callback: CallbackQuery, callback_data: TariffAdminAction, state: FSMContext) -> None:
    await state.set_state(EditTariffs.waiting_for_price)
    await state.update_data(tariff_id=callback_data.tariff_id, price_kind=callback_data.action)
    hint = f"целое число от 1 до {MAX_STARS_PRICE}" if callback_data.action == "price_stars" else "например 549 или 549.90"
    await edit_or_send(
        callback,
        f"{emoji.MONEY} Отправьте новую цену: {hint}.",
        InlineKeyboardMarkup(inline_keyboard=[[
            inline_button("Отмена", TariffAdminAction(action="open", tariff_id=callback_data.tariff_id), emoji=emoji.CROSS),
        ]]),
    )
    await callback.answer()


@router.message(EditTariffs.waiting_for_price, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_price(message: Message, state: FSMContext, repo: RequestRepo) -> None:
    data = await state.get_data()
    tariff = await repo.tariffs.get(int(data.get("tariff_id", 0)))
    if tariff is None:
        await state.clear()
        await message.answer(f"{emoji.CROSS} Тариф не найден.")
        return
    raw = message.text.strip().replace(",", ".").replace(" ", "")
    if data.get("price_kind") == "price_stars":
        if not raw.isdigit() or not 1 <= int(raw) <= MAX_STARS_PRICE:
            await message.answer(f"{emoji.CROSS} Нужно целое число от 1 до {MAX_STARS_PRICE}.")
            return
        tariff.price_stars = int(raw)
    else:
        try:
            price = Decimal(raw)
        except InvalidOperation:
            price = Decimal(-1)
        if price <= 0 or price > Decimal("1000000"):
            await message.answer(f"{emoji.CROSS} Не понял цену. Пример: 549 или 549.90")
            return
        tariff.price_fiat = price.quantize(Decimal("0.01"))
    await state.clear()
    await message.answer(f"{emoji.CHECK} Цена сохранена.")
    await message.answer(tariff_text(tariff), reply_markup=tariff_keyboard(tariff))


@router.callback_query(TariffAdminAction.filter(F.action == "toggle_crypto"))
async def callback_toggle_crypto(callback: CallbackQuery, repo: RequestRepo, bot: Bot, cryptopay: CryptoPayClient) -> None:
    enabled = not bool(await repo.settings.get(CRYPTOBOT_ENABLED_KEY, False))
    await repo.settings.set(CRYPTOBOT_ENABLED_KEY, enabled)
    await callback.answer(
        "CryptoBot включён. Помните: правила Telegram требуют продавать цифровые товары за Stars." if enabled
        else "CryptoBot выключен, остаются только Stars",
        show_alert=enabled,
    )
    text, keyboard = await build_menu(repo, bot, cryptopay)
    await edit_or_send(callback, text, keyboard)


@router.callback_query(TariffAdminAction.filter(F.action == "free_limit"))
async def callback_cycle_free_limit(callback: CallbackQuery, repo: RequestRepo, bot: Bot, cryptopay: CryptoPayClient) -> None:
    current = await get_free_daily_orders(repo)
    following = next((choice for choice in FREE_ORDERS_CHOICES if choice > current), FREE_ORDERS_CHOICES[0])
    await repo.settings.set(FREE_DAILY_ORDERS_KEY, following)
    await callback.answer(f"Free: {following} {orders_word(following)} в день")
    text, keyboard = await build_menu(repo, bot, cryptopay)
    await edit_or_send(callback, text, keyboard)


@router.callback_query(TariffAdminAction.filter(F.action == "refund_start"))
async def callback_refund_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(EditTariffs.waiting_for_refund_user)
    await edit_or_send(
        callback,
        f"{emoji.SEND_MONEY} <b>Возврат Stars</b>\n\nОтправьте ID или @username пользователя — покажу его оплаты.",
        InlineKeyboardMarkup(inline_keyboard=[[inline_button("Отмена", TariffAdminAction(action="menu"), emoji=emoji.CROSS)]]),
    )
    await callback.answer()


@router.message(EditTariffs.waiting_for_refund_user, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_refund_user(message: Message, state: FSMContext, repo: RequestRepo, config: Config) -> None:
    user = await repo.users.find(message.text)
    if user is None:
        await message.answer(f"{emoji.CROSS} Пользователь не найден.")
        return
    payments = [payment for payment in await repo.payments.by_user(user.id, PaymentProvider.STARS)]
    await state.clear()
    if not payments:
        await message.answer(
            f"{emoji.INFO} У пользователя нет оплат Stars.",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[[back_button(TariffAdminAction(action="menu"))]]),
        )
        return
    rows = []
    for payment in payments:
        label = f"{format_datetime(payment.created_at, config.bot.timezone)} · {payment.amount:.0f} Stars"
        if payment.status == PaymentStatus.REFUNDED:
            label += " · возвращён"
        rows.append([inline_button(label, TariffAdminAction(action="refund_ask", payment_id=payment.id),
                                   emoji=emoji.CROSS if payment.status == PaymentStatus.REFUNDED else emoji.MONEY)])
    rows.append([back_button(TariffAdminAction(action="menu"))])
    await message.answer(
        f"{emoji.SEND_MONEY} Оплаты Stars пользователя <code>{user.id}</code>. Выберите, какую вернуть:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(TariffAdminAction.filter(F.action == "refund_ask"))
async def callback_refund_ask(callback: CallbackQuery, callback_data: TariffAdminAction, repo: RequestRepo) -> None:
    payment = await repo.payments.get(callback_data.payment_id)
    if payment is None or payment.status != PaymentStatus.PAID:
        await callback.answer("Эту оплату вернуть нельзя: уже возвращена или не найдена", show_alert=True)
        return
    await edit_or_send(
        callback,
        f"{emoji.SEND_MONEY} Вернуть <b>{payment.amount:.0f} Stars</b> пользователю <code>{payment.user_id}</code>? "
        "Pro по этой оплате сразу закончится.",
        InlineKeyboardMarkup(inline_keyboard=[[
            inline_button("Да, вернуть", TariffAdminAction(action="refund", payment_id=payment.id), emoji=emoji.CHECK,
                          style="danger"),
            inline_button("Отмена", TariffAdminAction(action="menu"), emoji=emoji.CROSS),
        ]]),
    )
    await callback.answer()


@router.callback_query(TariffAdminAction.filter(F.action == "refund"))
async def callback_refund(
    callback: CallbackQuery, callback_data: TariffAdminAction, repo: RequestRepo, bot: Bot, cryptopay: CryptoPayClient
) -> None:
    try:
        refunded = await refund_stars_payment(bot, repo, callback_data.payment_id)
    except TelegramAPIError as error:
        await callback.answer(f"Telegram отказал в возврате: {error.message}", show_alert=True)
        return
    if not refunded:
        await callback.answer("Эту оплату вернуть нельзя", show_alert=True)
        return
    await callback.answer("Stars возвращены", show_alert=True)
    text, keyboard = await build_menu(repo, bot, cryptopay)
    await edit_or_send(callback, text, keyboard)
