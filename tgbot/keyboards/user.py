from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup

from tgbot.keyboards.builders import back_button, inline_button, reply_button
from tgbot.keyboards.callbacks import AdminAction, CategoryAction, HelpAction, ProfileAction
from tgbot.services.categories import CategoryOption
from tgbot.utils import emoji

MENU_PROFILE = "Профиль"
MENU_CATEGORIES = "Направления"
MENU_HELP = "Помощь"
MENU_ADMIN = "Админка"
MENU_SUBSCRIPTION = "Подписка"
MENU_TEXTS = frozenset({MENU_PROFILE, MENU_CATEGORIES, MENU_HELP, MENU_ADMIN, MENU_SUBSCRIPTION})


def main_menu_keyboard(is_admin: bool) -> ReplyKeyboardMarkup:
    rows = [
        [reply_button(MENU_PROFILE, emoji.PROFILE), reply_button(MENU_CATEGORIES, emoji.TAG)],
        [reply_button(MENU_SUBSCRIPTION, emoji.WALLET), reply_button(MENU_HELP, emoji.INFO)],
    ]
    if is_admin:
        rows.append([reply_button(MENU_ADMIN, emoji.SETTINGS)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, is_persistent=True)


def start_categories_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Выбрать направления", CategoryAction(action="root"), emoji=emoji.TAG, style="primary")],
    ])


def profile_keyboard(notify: bool) -> InlineKeyboardMarkup:
    notify_text = "Уведомления: вкл" if notify else "Уведомления: выкл"
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Направления", CategoryAction(action="root"), emoji=emoji.TAG),
            inline_button("О себе", ProfileAction(action="about"), emoji=emoji.PENCIL),
        ],
        [
            inline_button("Ключевые слова", ProfileAction(action="keywords"), emoji=emoji.ADD_TEXT),
            inline_button("Минус-слова", ProfileAction(action="minus_words"), emoji=emoji.CROSS),
        ],
        [
            inline_button(
                notify_text,
                ProfileAction(action="notify"),
                emoji=emoji.BELL,
                style="success" if notify else "danger",
            ),
        ],
    ])


def cancel_keyboard(callback_data: ProfileAction | AdminAction) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Отмена", callback_data, emoji=emoji.CROSS)],
    ])


def category_roots_keyboard(options: list[CategoryOption]) -> InlineKeyboardMarkup:
    rows = []
    for option in options:
        title = option.category.title
        text = f"{title} · {option.selected_count}" if option.selected_count else title
        rows.append([
            inline_button(
                text,
                CategoryAction(action="open", category_id=option.category.id),
                emoji=emoji.CHECK if option.selected_count else None,
                style="success" if option.selected_count else None,
            ),
        ])
    rows.append([back_button(ProfileAction(action="show"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def category_children_keyboard(parent_id: int, options: list[CategoryOption]) -> InlineKeyboardMarkup:
    buttons = [
        inline_button(
            option.category.title,
            CategoryAction(action="toggle", category_id=option.category.id),
            emoji=emoji.CHECK if option.is_selected else None,
            style="success" if option.is_selected else None,
        )
        for option in options
    ]
    rows = [buttons[index:index + 2] for index in range(0, len(buttons), 2)]
    rows.append([
        inline_button("Выбрать все", CategoryAction(action="all", category_id=parent_id), emoji=emoji.CHECK),
        inline_button("Снять все", CategoryAction(action="none", category_id=parent_id), emoji=emoji.CROSS),
    ])
    rows.append([back_button(CategoryAction(action="root"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def help_keyboard(support_username: str) -> InlineKeyboardMarkup:
    rows = []
    if support_username:
        rows.append([inline_button("Поддержка", url=f"https://t.me/{support_username}", emoji=emoji.BOT)])
    rows.append([inline_button("Условия использования", HelpAction(action="terms"), emoji=emoji.FILE)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def terms_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[back_button(HelpAction(action="show"))]])
