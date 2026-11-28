from aiogram.types import InlineKeyboardMarkup

from tgbot.keyboards.builders import inline_button
from tgbot.keyboards.callbacks import AdminAction
from tgbot.utils import emoji


def admin_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Обновить", AdminAction(section="home"), emoji=emoji.LOADING)],
    ])
