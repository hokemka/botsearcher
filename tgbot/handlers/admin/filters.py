from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from redis.asyncio import Redis

from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import EditFilters
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction, FilterAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.filters import DEFAULT_STOP_WORDS, DEFAULT_TRIGGER_WORDS, STOP_WORDS_KEY, TRIGGER_WORDS_KEY
from tgbot.services.worker_commands import WorkerAction, send_worker_command
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="admin_filters")

FILTER_KINDS = {
    "stop": (STOP_WORDS_KEY, DEFAULT_STOP_WORDS, "Стоп-слова", "Сообщение с любым из них считается спамом или рекламой."),
    "trigger": (
        TRIGGER_WORDS_KEY, DEFAULT_TRIGGER_WORDS, "Триггеры",
        "Заказом считается только сообщение, где есть хотя бы один триггер.",
    ),
}
PREVIEW_LIMIT = 3500


def split_words(raw: str) -> list[str]:
    words = [word.strip().lower() for word in raw.replace("\n", ",").replace(";", ",").split(",")]
    return [word for word in words if word]


async def load_words(repo: RequestRepo, kind: str) -> list[str]:
    key, defaults, _, _ = FILTER_KINDS[kind]
    return list(await repo.settings.get(key, list(defaults)))


def filters_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Стоп-слова", FilterAction(action="open", kind="stop"), emoji=emoji.CROSS),
            inline_button("Триггеры", FilterAction(action="open", kind="trigger"), emoji=emoji.CHECK),
        ],
        [back_button(AdminAction(section="home"))],
    ])


def filter_list_keyboard(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Добавить", FilterAction(action="add", kind=kind), emoji=emoji.SEND, style="success"),
            inline_button("Удалить", FilterAction(action="remove", kind=kind), emoji=emoji.TRASH, style="danger"),
        ],
        [inline_button("Вернуть стандартные", FilterAction(action="reset", kind=kind), emoji=emoji.LOADING)],
        [back_button(FilterAction(action="menu"))],
    ])


def filter_cancel_keyboard(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Отмена", FilterAction(action="open", kind=kind), emoji=emoji.CROSS)],
    ])


async def build_list_text(repo: RequestRepo, kind: str) -> str:
    _, _, title, description = FILTER_KINDS[kind]
    words = await load_words(repo, kind)
    listing = escape(", ".join(words)) or "пусто"
    if len(listing) > PREVIEW_LIMIT:
        listing = f"{listing[:PREVIEW_LIMIT]}…"
    return f"<b>{emoji.FONT} {title}</b> · {len(words)}\n\n{description}\n\n<blockquote expandable>{listing}</blockquote>"


@router.callback_query(AdminAction.filter(F.section == "filters"))
@router.callback_query(FilterAction.filter(F.action == "menu"))
async def callback_filters_menu(callback: CallbackQuery, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    text = (
        f"<b>{emoji.FONT} Фильтры</b>\n\n"
        f"{emoji.CROSS} Стоп-слов: <b>{len(await load_words(repo, 'stop'))}</b>\n"
        f"{emoji.CHECK} Триггеров: <b>{len(await load_words(repo, 'trigger'))}</b>\n\n"
        "Слова ищутся по началу: «парс» найдёт «парсер» и «парсинг». Фразы тоже можно."
    )
    await edit_or_send(callback, text, filters_menu_keyboard())
    await callback.answer()


@router.callback_query(FilterAction.filter(F.action == "open"))
async def callback_filter_list(callback: CallbackQuery, callback_data: FilterAction, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    await edit_or_send(callback, await build_list_text(repo, callback_data.kind), filter_list_keyboard(callback_data.kind))
    await callback.answer()


@router.callback_query(FilterAction.filter(F.action.in_({"add", "remove"})))
async def callback_edit_filter(callback: CallbackQuery, callback_data: FilterAction, state: FSMContext) -> None:
    adding = callback_data.action == "add"
    await state.set_state(EditFilters.waiting_for_add if adding else EditFilters.waiting_for_remove)
    await state.update_data(filter_kind=callback_data.kind)
    await edit_or_send(
        callback,
        f"{emoji.WRITE} Отправьте слова через запятую, которые нужно {'добавить' if adding else 'удалить'}.",
        filter_cancel_keyboard(callback_data.kind),
    )
    await callback.answer()


@router.message(
    EditFilters.waiting_for_add, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"),
)
@router.message(
    EditFilters.waiting_for_remove, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"),
)
async def process_filter_words(message: Message, state: FSMContext, repo: RequestRepo, redis: Redis) -> None:
    data = await state.get_data()
    kind = data.get("filter_kind", "stop")
    words = split_words(message.text)
    current = await load_words(repo, kind)
    if await state.get_state() == EditFilters.waiting_for_add.state:
        updated = list(dict.fromkeys([*current, *words]))
    else:
        removed = set(words)
        updated = [word for word in current if word not in removed]
    await repo.settings.set(FILTER_KINDS[kind][0], updated)
    await repo.session.commit()
    await state.clear()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await message.answer(f"{emoji.CHECK} Было {len(current)}, стало {len(updated)}.")
    await message.answer(await build_list_text(repo, kind), reply_markup=filter_list_keyboard(kind))


@router.callback_query(FilterAction.filter(F.action == "reset"))
async def callback_reset_filter(callback: CallbackQuery, callback_data: FilterAction, repo: RequestRepo, redis: Redis) -> None:
    key, defaults, _, _ = FILTER_KINDS[callback_data.kind]
    await repo.settings.set(key, list(defaults))
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await edit_or_send(callback, await build_list_text(repo, callback_data.kind), filter_list_keyboard(callback_data.kind))
    await callback.answer("Вернул стандартный список")
