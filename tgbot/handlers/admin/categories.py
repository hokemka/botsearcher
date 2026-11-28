import uuid
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from redis.asyncio import Redis

from tgbot.database.models import Category
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import EditCategories
from tgbot.handlers.admin.filters import split_words
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction, CategoryAdminAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.worker_commands import WorkerAction, send_worker_command
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="admin_categories")

TITLE_MAX = 64
KEYWORDS_LIMIT = 100


def roots_keyboard(roots: list[Category]) -> InlineKeyboardMarkup:
    rows = [
        [inline_button(
            root.title if root.is_active else f"{root.title} (скрыт)",
            CategoryAdminAction(action="open", category_id=root.id),
            emoji=emoji.TAG if root.is_active else emoji.HIDDEN,
        )]
        for root in roots
    ]
    rows.append([inline_button("Добавить раздел", CategoryAdminAction(action="add"), emoji=emoji.SEND, style="success")])
    rows.append([back_button(AdminAction(section="home"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def root_keyboard(root: Category, children: list[Category]) -> InlineKeyboardMarkup:
    buttons = [
        inline_button(
            child.title,
            CategoryAdminAction(action="open", category_id=child.id),
            emoji=emoji.CHECK if child.keywords else emoji.INFO if child.is_active else emoji.HIDDEN,
        )
        for child in children
    ]
    rows = [buttons[index:index + 2] for index in range(0, len(buttons), 2)]
    rows.append([
        inline_button("Добавить направление", CategoryAdminAction(action="add", category_id=root.id), emoji=emoji.SEND,
                      style="success"),
    ])
    rows += management_rows(root)
    rows.append([back_button(CategoryAdminAction(action="menu"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def management_rows(category: Category) -> list:
    return [
        [
            inline_button("Переименовать", CategoryAdminAction(action="rename", category_id=category.id), emoji=emoji.PENCIL),
            inline_button(
                "Скрыть" if category.is_active else "Показать",
                CategoryAdminAction(action="toggle", category_id=category.id),
                emoji=emoji.HIDDEN if category.is_active else emoji.EYE,
            ),
        ],
        [inline_button("Удалить", CategoryAdminAction(action="delete", category_id=category.id), emoji=emoji.TRASH,
                       style="danger")],
    ]


def child_keyboard(child: Category) -> InlineKeyboardMarkup:
    rows = [[inline_button("Ключевые слова", CategoryAdminAction(action="keywords", category_id=child.id),
                           emoji=emoji.ADD_TEXT, style="primary")]]
    rows += management_rows(child)
    rows.append([back_button(CategoryAdminAction(action="open", category_id=child.parent_id or 0))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def delete_keyboard(category: Category) -> InlineKeyboardMarkup:
    back = CategoryAdminAction(action="open", category_id=category.id)
    return InlineKeyboardMarkup(inline_keyboard=[[
        inline_button("Да, удалить", CategoryAdminAction(action="delete_confirm", category_id=category.id),
                      emoji=emoji.TRASH, style="danger"),
        inline_button("Отмена", back, emoji=emoji.CROSS),
    ]])


def cancel_keyboard(category_id: int) -> InlineKeyboardMarkup:
    target = CategoryAdminAction(action="open", category_id=category_id) if category_id else CategoryAdminAction(action="menu")
    return InlineKeyboardMarkup(inline_keyboard=[[inline_button("Отмена", target, emoji=emoji.CROSS)]])


async def render_category(callback: CallbackQuery, repo: RequestRepo, category: Category) -> None:
    users = await repo.categories.users_count(category.id)
    if category.parent_id is None:
        children = list(await repo.categories.all_children(category.id))
        text = (
            f"<b>{emoji.TAG} {escape(category.title)}</b>{'' if category.is_active else ' · скрыт'}\n\n"
            f"Направлений: <b>{len(children)}</b>\n"
            f"{emoji.CHECK} — есть ключевые слова, {emoji.INFO} — слов нет, заказы туда не попадут."
        )
        await edit_or_send(callback, text, root_keyboard(category, children))
        return
    keywords = escape(", ".join(category.keywords)) if category.keywords else "<i>нет — заказы сюда не попадут</i>"
    text = (
        f"<b>{emoji.TAG} {escape(category.title)}</b>{'' if category.is_active else ' · скрыто'}\n\n"
        f"Код: <code>{category.slug}</code>\n"
        f"{emoji.PEOPLE} Выбрали пользователей: <b>{users}</b>\n\n"
        f"<b>{emoji.ADD_TEXT} Ключевые слова ({len(category.keywords)}):</b>\n<blockquote expandable>{keywords}</blockquote>"
    )
    await edit_or_send(callback, text, child_keyboard(category))


@router.callback_query(AdminAction.filter(F.section == "categories"))
@router.callback_query(CategoryAdminAction.filter(F.action == "menu"))
async def callback_categories_menu(callback: CallbackQuery, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    roots = list(await repo.categories.all_roots())
    await edit_or_send(
        callback,
        f"<b>{emoji.TAG} Категории</b>\n\nРазделы и направления, которые пользователи выбирают в профиле.",
        roots_keyboard(roots),
    )
    await callback.answer()


@router.callback_query(CategoryAdminAction.filter(F.action == "open"))
async def callback_open_category(
    callback: CallbackQuery, callback_data: CategoryAdminAction, repo: RequestRepo, state: FSMContext
) -> None:
    await state.clear()
    category = await repo.categories.get(callback_data.category_id)
    if category is None:
        await callback_categories_menu(callback, repo, state)
        return
    await render_category(callback, repo, category)
    await callback.answer()


@router.callback_query(CategoryAdminAction.filter(F.action.in_({"add", "rename"})))
async def callback_ask_title(callback: CallbackQuery, callback_data: CategoryAdminAction, state: FSMContext) -> None:
    await state.set_state(EditCategories.waiting_for_title)
    await state.update_data(category_action=callback_data.action, category_id=callback_data.category_id)
    if callback_data.action == "rename":
        prompt = "Отправьте новое название."
    elif callback_data.category_id:
        prompt = "Отправьте название нового направления."
    else:
        prompt = "Отправьте название нового раздела."
    await edit_or_send(callback, f"{emoji.WRITE} {prompt}", cancel_keyboard(callback_data.category_id))
    await callback.answer()


@router.message(EditCategories.waiting_for_title, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_category_title(message: Message, state: FSMContext, repo: RequestRepo, redis: Redis) -> None:
    title = message.text.strip()
    data = await state.get_data()
    category_id = int(data.get("category_id") or 0)
    if not title or len(title) > TITLE_MAX:
        await message.answer(f"{emoji.CROSS} Название от 1 до {TITLE_MAX} символов.", reply_markup=cancel_keyboard(category_id))
        return

    if data.get("category_action") == "rename":
        category = await repo.categories.get(category_id)
        if category is not None:
            category.title = title
    else:
        parent_id = category_id or None
        category = await repo.categories.add(Category(
            parent_id=parent_id,
            slug=f"custom_{uuid.uuid4().hex[:10]}",
            title=title,
            keywords=[],
            sort=await repo.categories.next_sort(parent_id),
        ))
    await repo.session.commit()
    await state.clear()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    needs_keywords = category is not None and category.parent_id is not None and not category.keywords
    hint = " Добавьте ему ключевые слова, иначе заказы туда не попадут." if needs_keywords else ""
    await message.answer(
        f"{emoji.CHECK} Сохранено.{hint}",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            inline_button("Открыть", CategoryAdminAction(action="open", category_id=category.id if category else 0),
                          emoji=emoji.TAG),
        ]]),
    )


@router.callback_query(CategoryAdminAction.filter(F.action == "keywords"))
async def callback_ask_keywords(callback: CallbackQuery, callback_data: CategoryAdminAction, state: FSMContext) -> None:
    await state.set_state(EditCategories.waiting_for_keywords)
    await state.update_data(category_id=callback_data.category_id)
    await edit_or_send(
        callback,
        f"{emoji.ADD_TEXT} Отправьте ключевые слова через запятую — они заменят текущий список.\n"
        "Достаточно начала слова: <code>парс, скрипт, автоматизац</code>. Чтобы очистить, отправьте <code>-</code>",
        cancel_keyboard(callback_data.category_id),
    )
    await callback.answer()


@router.message(EditCategories.waiting_for_keywords, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_category_keywords(message: Message, state: FSMContext, repo: RequestRepo, redis: Redis) -> None:
    data = await state.get_data()
    category = await repo.categories.get(int(data.get("category_id") or 0))
    if category is None:
        await state.clear()
        await message.answer(f"{emoji.CROSS} Направление уже удалено.")
        return
    words = [] if message.text.strip() == "-" else list(dict.fromkeys(split_words(message.text)))
    if len(words) > KEYWORDS_LIMIT:
        await message.answer(f"{emoji.CROSS} Не больше {KEYWORDS_LIMIT} слов.", reply_markup=cancel_keyboard(category.id))
        return
    category.keywords = words
    await repo.session.commit()
    await state.clear()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await message.answer(
        f"{emoji.CHECK} Ключевых слов: <b>{len(words)}</b>.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[
            inline_button("Открыть", CategoryAdminAction(action="open", category_id=category.id), emoji=emoji.TAG),
        ]]),
    )


@router.callback_query(CategoryAdminAction.filter(F.action == "toggle"))
async def callback_toggle_category(
    callback: CallbackQuery, callback_data: CategoryAdminAction, repo: RequestRepo, redis: Redis
) -> None:
    category = await repo.categories.get(callback_data.category_id)
    if category is None:
        await callback.answer("Уже удалено", show_alert=True)
        return
    category.is_active = not category.is_active
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await render_category(callback, repo, category)
    await callback.answer("Показано пользователям" if category.is_active else "Скрыто от пользователей")


@router.callback_query(CategoryAdminAction.filter(F.action == "delete"))
async def callback_delete_category(callback: CallbackQuery, callback_data: CategoryAdminAction, repo: RequestRepo) -> None:
    category = await repo.categories.get(callback_data.category_id)
    if category is None:
        await callback.answer("Уже удалено", show_alert=True)
        return
    scope = "раздел вместе со всеми направлениями" if category.parent_id is None else "направление"
    await edit_or_send(
        callback,
        f"{emoji.TRASH} Удалить {scope} «{escape(category.title)}»? У пользователей оно пропадёт из профиля.",
        delete_keyboard(category),
    )
    await callback.answer()


@router.callback_query(CategoryAdminAction.filter(F.action == "delete_confirm"))
async def callback_delete_category_confirm(
    callback: CallbackQuery, callback_data: CategoryAdminAction, repo: RequestRepo, redis: Redis, state: FSMContext
) -> None:
    category = await repo.categories.get(callback_data.category_id)
    parent_id = category.parent_id if category else None
    if category is not None:
        await repo.categories.delete(category)
        await repo.session.commit()
        await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    parent = await repo.categories.get(parent_id) if parent_id else None
    if parent is not None:
        await render_category(callback, repo, parent)
        await callback.answer("Удалено")
        return
    await callback_categories_menu(callback, repo, state)
