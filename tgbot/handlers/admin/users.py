from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardMarkup, Message

from config import Config
from tgbot.database.models import SubscriptionSource, User
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import AdminUsers
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction, UserAdminAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.export import build_users_export, format_balance
from tgbot.services.subscriptions import extend_subscription, get_pro_until
from tgbot.utils import emoji
from tgbot.utils.formatting import format_datetime
from tgbot.utils.messages import edit_or_send

router = Router(name="admin_users")

MAX_BALANCE = Decimal("9999999999.99")
MAX_GRANT_DAYS = 3650


def users_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Поиск", UserAdminAction(action="search"), emoji=emoji.EYE, style="primary"),
            inline_button("Экспорт", UserAdminAction(action="export"), emoji=emoji.DOWNLOAD),
        ],
        [back_button(AdminAction(section="home"))],
    ])


def user_card_keyboard(user: User) -> InlineKeyboardMarkup:
    ban_button = (
        inline_button("Разблокировать", UserAdminAction(action="unban", user_id=user.id), emoji=emoji.UNLOCK, style="success")
        if user.is_banned
        else inline_button("Забанить", UserAdminAction(action="ban", user_id=user.id), emoji=emoji.LOCK, style="danger")
    )
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Изменить баланс", UserAdminAction(action="balance", user_id=user.id), emoji=emoji.WALLET), ban_button],
        [inline_button("Выдать Pro", UserAdminAction(action="grant", user_id=user.id), emoji=emoji.GIFT, style="success")],
        [inline_button("Найти другого", UserAdminAction(action="search"), emoji=emoji.EYE)],
        [back_button(UserAdminAction(action="menu"))],
    ])


def users_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Отмена", UserAdminAction(action="menu"), emoji=emoji.CROSS)],
    ])


async def build_user_card(repo: RequestRepo, user: User, config: Config) -> str:
    timezone = config.bot.timezone
    orders = await repo.orders.count_delivered_to(user.id)
    categories = await repo.categories.selected_titles(user.id)
    pro_until = await get_pro_until(repo, user.id)
    subscription = f"Pro до {format_datetime(pro_until, timezone)}" if pro_until else "Free"
    if user.is_banned:
        status = f"{emoji.LOCK} забанен"
    elif user.blocked_bot:
        status = f"{emoji.USER_CROSS} заблокировал бота"
    else:
        status = f"{emoji.USER_CHECK} активен"
    return (
        f"<b>{emoji.PROFILE} Пользователь</b>\n\n"
        f"ID: <code>{user.id}</code>\n"
        f"Username: {'@' + escape(user.username) if user.username else '—'}\n"
        f"Имя: {escape(user.first_name)}\n"
        f"{emoji.CALENDAR} Регистрация: {format_datetime(user.created_at, timezone)}\n"
        f"{emoji.CLOCK} Последняя активность: {format_datetime(user.last_seen_at, timezone)}\n\n"
        f"{emoji.BOX} Заказов получено: <b>{orders}</b>\n"
        f"{emoji.WALLET} Баланс: <b>{format_balance(user.balance)}</b>\n"
        f"{emoji.TAG} Направлений: <b>{len(categories)}</b>\n"
        f"{emoji.GIFT} Подписка: <b>{subscription}</b>\n\n"
        f"Статус: {status}"
    )


@router.callback_query(AdminAction.filter(F.section == "users"))
@router.callback_query(UserAdminAction.filter(F.action == "menu"))
async def callback_users_menu(callback: CallbackQuery, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    text = (
        f"<b>{emoji.PEOPLE} Пользователи</b>\n\n"
        f"Всего: <b>{await repo.users.count()}</b>\n\n"
        "Найдите пользователя по ID или @username, или выгрузите всех в txt."
    )
    await edit_or_send(callback, text, users_menu_keyboard())
    await callback.answer()


@router.callback_query(UserAdminAction.filter(F.action == "search"))
async def callback_search_user(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AdminUsers.waiting_for_query)
    await edit_or_send(
        callback,
        f"{emoji.EYE} Отправьте ID пользователя или его @username.",
        users_cancel_keyboard(),
    )
    await callback.answer()


@router.message(AdminUsers.waiting_for_query, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_user_query(message: Message, state: FSMContext, repo: RequestRepo, config: Config) -> None:
    user = await repo.users.find(message.text)
    if user is None:
        await message.answer(
            f"{emoji.CROSS} Не нашёл такого пользователя. Он должен хотя бы раз запустить бота.",
            reply_markup=users_cancel_keyboard(),
        )
        return
    await state.clear()
    await message.answer(await build_user_card(repo, user, config), reply_markup=user_card_keyboard(user))


@router.callback_query(UserAdminAction.filter(F.action.in_({"ban", "unban"})))
async def callback_toggle_ban(
    callback: CallbackQuery, callback_data: UserAdminAction, repo: RequestRepo, config: Config
) -> None:
    user = await repo.users.get(callback_data.user_id)
    if user is None:
        await callback.answer("Пользователь не найден", show_alert=True)
        return
    if user.id in config.bot.admin_ids and callback_data.action == "ban":
        await callback.answer("Админа забанить нельзя", show_alert=True)
        return
    user.is_banned = callback_data.action == "ban"
    await edit_or_send(callback, await build_user_card(repo, user, config), user_card_keyboard(user))
    await callback.answer("Забанен" if user.is_banned else "Разблокирован")


@router.callback_query(UserAdminAction.filter(F.action == "balance"))
async def callback_change_balance(callback: CallbackQuery, callback_data: UserAdminAction, state: FSMContext) -> None:
    await state.set_state(AdminUsers.waiting_for_balance)
    await state.update_data(user_id=callback_data.user_id)
    await edit_or_send(
        callback,
        f"{emoji.WALLET} <b>Изменение баланса</b>\n\n"
        "Отправьте новое значение (<code>500</code>) или изменение (<code>+100</code>, <code>-50</code>).",
        users_cancel_keyboard(),
    )
    await callback.answer()


def apply_balance_input(current: Decimal, raw: str) -> Decimal | None:
    value = raw.strip().replace(",", ".").replace(" ", "")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return None
    result = current + amount if value[:1] in {"+", "-"} else amount
    if result < 0 or result > MAX_BALANCE:
        return None
    return result.quantize(Decimal("0.01"))


@router.message(AdminUsers.waiting_for_balance, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_balance_input(message: Message, state: FSMContext, repo: RequestRepo, config: Config) -> None:
    data = await state.get_data()
    user = await repo.users.get(int(data.get("user_id", 0)))
    if user is None:
        await state.clear()
        await message.answer(f"{emoji.CROSS} Пользователь не найден.", reply_markup=users_menu_keyboard())
        return
    balance = apply_balance_input(user.balance, message.text)
    if balance is None:
        await message.answer(
            f"{emoji.CROSS} Не понял сумму или баланс уходит в минус. Пример: <code>500</code> или <code>+100</code>",
            reply_markup=users_cancel_keyboard(),
        )
        return
    old_balance = user.balance
    user.balance = balance
    await state.clear()
    await message.answer(f"{emoji.CHECK} Баланс: {format_balance(old_balance)} → <b>{format_balance(balance)}</b>")
    await message.answer(await build_user_card(repo, user, config), reply_markup=user_card_keyboard(user))


@router.callback_query(UserAdminAction.filter(F.action == "grant"))
async def callback_grant_pro(callback: CallbackQuery, callback_data: UserAdminAction, state: FSMContext) -> None:
    await state.set_state(AdminUsers.waiting_for_grant_days)
    await state.update_data(user_id=callback_data.user_id)
    await edit_or_send(
        callback,
        f"{emoji.GIFT} На сколько дней выдать Pro? Отправьте число, например <code>30</code>. "
        "Дни добавятся к текущему сроку.",
        users_cancel_keyboard(),
    )
    await callback.answer()


@router.message(AdminUsers.waiting_for_grant_days, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_grant_days(message: Message, state: FSMContext, repo: RequestRepo, config: Config) -> None:
    raw = message.text.strip()
    if not raw.isdigit() or not 1 <= int(raw) <= MAX_GRANT_DAYS:
        await message.answer(f"{emoji.CROSS} Нужно число дней от 1 до {MAX_GRANT_DAYS}.", reply_markup=users_cancel_keyboard())
        return
    data = await state.get_data()
    user = await repo.users.get(int(data.get("user_id", 0)))
    await state.clear()
    if user is None:
        await message.answer(f"{emoji.CROSS} Пользователь не найден.", reply_markup=users_menu_keyboard())
        return
    expires_at = await extend_subscription(repo, user.id, int(raw), SubscriptionSource.ADMIN)
    await message.answer(f"{emoji.CHECK} Pro выдан до <b>{format_datetime(expires_at, config.bot.timezone)}</b>.")
    try:
        await message.bot.send_message(
            user.id, f"{emoji.GIFT} <b>Вам выдан Pro</b> до {format_datetime(expires_at, config.bot.timezone)}."
        )
    except Exception:
        pass
    await message.answer(await build_user_card(repo, user, config), reply_markup=user_card_keyboard(user))


@router.callback_query(UserAdminAction.filter(F.action == "export"))
async def callback_export_users(callback: CallbackQuery, repo: RequestRepo, config: Config) -> None:
    await callback.answer("Собираю выгрузку…")
    now = datetime.now(UTC)
    rows = await repo.users.export_rows()
    document = BufferedInputFile(
        build_users_export(rows, config.bot.timezone, now),
        filename=f"users_{now.astimezone(config.bot.timezone):%Y%m%d_%H%M}.txt",
    )
    await callback.bot.send_document(
        callback.from_user.id,
        document,
        caption=f"{emoji.DOWNLOAD} Пользователей в выгрузке: <b>{len(rows)}</b>",
    )
