from aiogram.types import InlineKeyboardMarkup

from tgbot.keyboards.builders import inline_button
from tgbot.keyboards.callbacks import OrderAction
from tgbot.utils import emoji


def order_keyboard(order_id: int, link: str | None, with_feedback: bool = True) -> InlineKeyboardMarkup:
    rows = []
    if link:
        rows.append([inline_button("Перейти к сообщению", url=link, emoji=emoji.LINK, style="primary")])
    if with_feedback:
        rows.append([inline_button("Не релевантно", OrderAction(action="irrelevant", order_id=order_id),
                                   emoji=emoji.CROSS)])
    return InlineKeyboardMarkup(inline_keyboard=rows)
