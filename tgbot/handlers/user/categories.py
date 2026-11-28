from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from tgbot.database.models import User
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.callbacks import CategoryAction
from tgbot.keyboards.user import MENU_CATEGORIES, category_children_keyboard, category_roots_keyboard
from tgbot.services.categories import (
    CategoryLimitError,
    get_child_options,
    get_root_options,
    set_all_children,
    toggle_user_category,
)
from tgbot.services.subscriptions import FREE_CATEGORIES_LIMIT, is_pro
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="user_categories")

FREE_LIMIT_ALERT = (
    f"На Free доступно {FREE_CATEGORIES_LIMIT} направление. Снимите текущее или оформите Pro в разделе «Подписка»."
)


async def categories_limit(repo: RequestRepo, user_id: int) -> int | None:
    return None if await is_pro(repo, user_id) else FREE_CATEGORIES_LIMIT

ROOTS_TEXT = (
    f"<b>{emoji.TAG} Направления</b>\n\n"
    "Отметьте, какие заказы вам присылать.\n"
    "Выбрано: {count}"
)

CHILDREN_TEXT = (
    f"<b>{emoji.TAG} {{title}}</b>\n\n"
    "Нажмите на направление, чтобы включить или выключить его."
)


async def render_roots(repo: RequestRepo, user_id: int) -> tuple[str, list]:
    options = await get_root_options(repo, user_id)
    total = sum(option.selected_count for option in options)
    return ROOTS_TEXT.format(count=total), options


@router.message(F.text == MENU_CATEGORIES)
async def show_categories(message: Message, user: User, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    text, options = await render_roots(repo, user.id)
    await message.answer(text, reply_markup=category_roots_keyboard(options))


@router.callback_query(CategoryAction.filter(F.action == "root"))
async def callback_category_roots(callback: CallbackQuery, user: User, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    text, options = await render_roots(repo, user.id)
    await edit_or_send(callback, text, category_roots_keyboard(options))
    await callback.answer()


async def render_children(callback: CallbackQuery, repo: RequestRepo, user_id: int, parent_id: int) -> bool:
    parent = await repo.categories.get(parent_id)
    if parent is None or parent.parent_id is not None:
        return False
    options = await get_child_options(repo, user_id, parent_id)
    await edit_or_send(
        callback,
        CHILDREN_TEXT.format(title=parent.title),
        category_children_keyboard(parent_id, options),
    )
    return True


@router.callback_query(CategoryAction.filter(F.action == "open"))
async def callback_open_category(
    callback: CallbackQuery, callback_data: CategoryAction, user: User, repo: RequestRepo
) -> None:
    if not await render_children(callback, repo, user.id, callback_data.category_id):
        await callback.answer("Направление не найдено", show_alert=True)
        return
    await callback.answer()


@router.callback_query(CategoryAction.filter(F.action == "toggle"))
async def callback_toggle_category(
    callback: CallbackQuery, callback_data: CategoryAction, user: User, repo: RequestRepo
) -> None:
    try:
        category = await toggle_user_category(
            repo, user.id, callback_data.category_id, await categories_limit(repo, user.id)
        )
    except CategoryLimitError:
        await callback.answer(FREE_LIMIT_ALERT, show_alert=True)
        return
    if category is None or category.parent_id is None:
        await callback.answer("Направление не найдено", show_alert=True)
        return
    await render_children(callback, repo, user.id, category.parent_id)
    await callback.answer()


@router.callback_query(CategoryAction.filter(F.action.in_({"all", "none"})))
async def callback_set_all_categories(
    callback: CallbackQuery, callback_data: CategoryAction, user: User, repo: RequestRepo
) -> None:
    try:
        await set_all_children(
            repo, user.id, callback_data.category_id, selected=callback_data.action == "all",
            limit=await categories_limit(repo, user.id),
        )
    except CategoryLimitError:
        await callback.answer(FREE_LIMIT_ALERT, show_alert=True)
        return
    await render_children(callback, repo, user.id, callback_data.category_id)
    await callback.answer()
