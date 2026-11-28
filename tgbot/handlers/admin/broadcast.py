import asyncio
import logging
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import Broadcast
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction, BroadcastAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.broadcast import MAX_BUTTONS, BroadcastContent, BroadcastStats, run_broadcast, send_content
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send
from tgbot.utils.tasks import spawn

logger = logging.getLogger(__name__)

router = Router(name="admin_broadcast")

ALBUM_COLLECT_DELAY = 1.5
BUTTON_TEXT_MAX = 64
URL_PREFIXES = ("https://", "http://", "tg://")

album_buffers: dict[tuple[int, str], list[int]] = {}

ASK_MESSAGE = (
    f"<b>{emoji.MEGAPHONE} Рассылка</b>\n\n"
    "Отправьте сообщение, которое хотите разослать всем пользователям. "
    "Подойдёт что угодно: текст с форматированием, фото, видео, файлы, голосовые, альбом."
)


def cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Отмена", BroadcastAction(action="cancel"), emoji=emoji.CROSS)],
    ])


def buttons_menu_keyboard(has_buttons: bool, can_add: bool) -> InlineKeyboardMarkup:
    rows = []
    if can_add:
        rows.append([inline_button("Добавить кнопку", BroadcastAction(action="add_button"), emoji=emoji.ADD_TEXT)])
    rows.append([
        inline_button(
            "Продолжить" if has_buttons else "Нет, продолжить",
            BroadcastAction(action="preview"),
            emoji=emoji.SEND,
            style="success",
        ),
    ])
    if has_buttons:
        rows.append([inline_button("Убрать кнопки", BroadcastAction(action="clear_buttons"), emoji=emoji.TRASH)])
    rows.append([inline_button("Отмена", BroadcastAction(action="cancel"), emoji=emoji.CROSS)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Разослать", BroadcastAction(action="send"), emoji=emoji.MEGAPHONE, style="success"),
            inline_button("Отмена", BroadcastAction(action="cancel"), emoji=emoji.CROSS, style="danger"),
        ],
    ])


def done_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[back_button(AdminAction(section="home"))]])


def buttons_menu_text(buttons: list[list[str]], is_album: bool) -> str:
    lines = [f"<b>{emoji.ADD_TEXT} Хотите добавить кнопки?</b>\n"]
    if buttons:
        lines.append("Кнопки:")
        lines += [f"{index}. {escape(text)} → {escape(url)}" for index, (text, url) in enumerate(buttons, start=1)]
    else:
        lines.append("Кнопки-ссылки появятся под сообщением.")
    if is_album:
        lines.append(f"\n{emoji.INFO} К альбому Telegram не даёт прикрепить кнопки — пришлю их отдельным сообщением сразу после него.")
    return "\n".join(lines)


async def show_buttons_menu(target: Message | CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    buttons = data.get("buttons", [])
    text = buttons_menu_text(buttons, len(data.get("message_ids", [])) > 1)
    keyboard = buttons_menu_keyboard(bool(buttons), len(buttons) < MAX_BUTTONS)
    await state.set_state(Broadcast.choosing_buttons)
    if isinstance(target, CallbackQuery):
        await edit_or_send(target, text, keyboard)
    else:
        await target.answer(text, reply_markup=keyboard)


@router.callback_query(AdminAction.filter(F.section == "broadcast"))
async def callback_start_broadcast(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await state.set_state(Broadcast.waiting_for_message)
    await edit_or_send(callback, ASK_MESSAGE, cancel_keyboard())
    await callback.answer()


async def finish_album(message: Message, state: FSMContext, key: tuple[int, str]) -> None:
    await asyncio.sleep(ALBUM_COLLECT_DELAY)
    message_ids = sorted(album_buffers.pop(key, []))
    if not message_ids:
        return
    await state.update_data(from_chat_id=message.chat.id, message_ids=message_ids, buttons=[])
    await show_buttons_menu(message, state)


@router.message(Broadcast.waiting_for_message, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_broadcast_message(message: Message, state: FSMContext) -> None:
    if message.media_group_id:
        key = (message.chat.id, message.media_group_id)
        is_first = key not in album_buffers
        album_buffers.setdefault(key, []).append(message.message_id)
        if is_first:
            spawn(finish_album(message, state, key), name="broadcast-album")
        return
    await state.update_data(from_chat_id=message.chat.id, message_ids=[message.message_id], buttons=[])
    await show_buttons_menu(message, state)


@router.callback_query(Broadcast.choosing_buttons, BroadcastAction.filter(F.action == "add_button"))
async def callback_add_button(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(Broadcast.waiting_for_button_text)
    await edit_or_send(callback, f"{emoji.WRITE} Напишите название кнопки.", cancel_keyboard())
    await callback.answer()


@router.message(Broadcast.waiting_for_button_text, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_button_text(message: Message, state: FSMContext) -> None:
    text = message.text.strip()
    if len(text) > BUTTON_TEXT_MAX:
        await message.answer(f"{emoji.CROSS} Слишком длинно, до {BUTTON_TEXT_MAX} символов.", reply_markup=cancel_keyboard())
        return
    await state.update_data(pending_button_text=text)
    await state.set_state(Broadcast.waiting_for_button_url)
    await message.answer(
        f"{emoji.LINK} Теперь ссылку, куда будет вести кнопка «{escape(text)}».\n"
        "Например: <code>https://t.me/channel</code>",
        reply_markup=cancel_keyboard(),
    )


@router.message(Broadcast.waiting_for_button_url, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_button_url(message: Message, state: FSMContext) -> None:
    url = message.text.strip()
    if url.startswith(("t.me/", "telegram.me/")):
        url = f"https://{url}"
    if not url.startswith(URL_PREFIXES) or " " in url:
        await message.answer(
            f"{emoji.CROSS} Нужна ссылка, которая начинается с https:// или t.me/",
            reply_markup=cancel_keyboard(),
        )
        return
    data = await state.get_data()
    buttons = [*data.get("buttons", []), [data.get("pending_button_text", "Ссылка"), url]]
    await state.update_data(buttons=buttons, pending_button_text=None)
    await show_buttons_menu(message, state)


@router.callback_query(Broadcast.choosing_buttons, BroadcastAction.filter(F.action == "clear_buttons"))
async def callback_clear_buttons(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(buttons=[])
    await show_buttons_menu(callback, state)
    await callback.answer("Кнопки убраны")


def content_from_data(data: dict) -> BroadcastContent:
    return BroadcastContent(
        from_chat_id=int(data["from_chat_id"]),
        message_ids=tuple(int(message_id) for message_id in data["message_ids"]),
        buttons=tuple((text, url) for text, url in data.get("buttons", [])),
    )


@router.callback_query(Broadcast.choosing_buttons, BroadcastAction.filter(F.action == "preview"))
async def callback_preview(callback: CallbackQuery, state: FSMContext, bot: Bot, repo: RequestRepo) -> None:
    content = content_from_data(await state.get_data())
    await callback.answer()
    try:
        await send_content(bot, callback.from_user.id, content)
    except TelegramBadRequest as error:
        await edit_or_send(
            callback,
            f"{emoji.CROSS} Не получилось собрать превью: {escape(error.message)}. Проверьте ссылки в кнопках.",
            buttons_menu_keyboard(bool(content.buttons), len(content.buttons) < MAX_BUTTONS),
        )
        return
    await state.set_state(Broadcast.confirming)
    recipients = len(await repo.users.broadcast_ids())
    await bot.send_message(
        callback.from_user.id,
        f"{emoji.EYE} Выше — так сообщение увидят пользователи.\n\n"
        f"Разослать его <b>{recipients}</b> пользователям?",
        reply_markup=confirm_keyboard(),
    )


def progress_text(stats: BroadcastStats, finished: bool) -> str:
    title = f"{emoji.PARTY} Рассылка завершена" if finished else f"{emoji.LOADING} Рассылка идёт"
    return (
        f"<b>{title}</b>\n\n"
        f"Обработано: <b>{stats.processed}</b> из <b>{stats.total}</b>\n"
        f"{emoji.CHECK} Доставлено: <b>{stats.delivered}</b>\n"
        f"{emoji.USER_CROSS} Заблокировали бота: <b>{stats.blocked}</b>\n"
        f"{emoji.CROSS} Ошибки: <b>{stats.failed}</b>\n"
        f"{emoji.CLOCK} Время: <b>{stats.elapsed} с</b>"
    )


async def run_broadcast_task(
    bot: Bot,
    sessionmaker: async_sessionmaker[AsyncSession],
    content: BroadcastContent,
    progress: Message,
) -> None:
    async def update_progress(stats: BroadcastStats) -> None:
        try:
            await progress.edit_text(progress_text(stats, finished=False))
        except TelegramAPIError as error:
            logger.debug("Cannot update broadcast progress: %s", error)

    stats = await run_broadcast(bot, sessionmaker, content, update_progress)
    try:
        await progress.edit_text(progress_text(stats, finished=True), reply_markup=done_keyboard())
    except TelegramAPIError:
        await progress.answer(progress_text(stats, finished=True), reply_markup=done_keyboard())


@router.callback_query(Broadcast.confirming, BroadcastAction.filter(F.action == "send"))
async def callback_send_broadcast(
    callback: CallbackQuery, state: FSMContext, bot: Bot, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    content = content_from_data(await state.get_data())
    await state.clear()
    await callback.answer("Поехали")
    progress = await bot.send_message(callback.from_user.id, f"{emoji.LOADING} Запускаю рассылку…")
    spawn(run_broadcast_task(bot, sessionmaker, content, progress), name="broadcast")


@router.callback_query(BroadcastAction.filter(F.action == "cancel"))
async def callback_cancel_broadcast(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_or_send(callback, f"{emoji.CROSS} Рассылка отменена.", done_keyboard())
    await callback.answer()
