from aiogram.types import InlineKeyboardMarkup

from tgbot.keyboards.builders import inline_button
from tgbot.keyboards.callbacks import OrderAction
from tgbot.utils import emoji

COPY_TEXT_LIMIT = 256


def order_keyboard(
    order_id: int, link: str | None, with_feedback: bool = True, with_reply: bool = False
) -> InlineKeyboardMarkup:
    rows = []
    if link:
        rows.append([inline_button("Перейти к сообщению", url=link, emoji=emoji.LINK, style="primary")])
    if with_reply:
        rows.append([inline_button("Сгенерировать ответ", OrderAction(action="reply", order_id=order_id),
                                   emoji=emoji.WRITE, style="success")])
    if with_feedback:
        rows.append([inline_button("Не релевантно", OrderAction(action="irrelevant", order_id=order_id),
                                   emoji=emoji.CROSS)])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def ai_reply_keyboard(order_id: int, reply: str, link: str | None) -> InlineKeyboardMarkup:
    rows = []
    if len(reply) <= COPY_TEXT_LIMIT:
        rows.append([inline_button("Скопировать", copy_text=reply, emoji=emoji.CLIP, style="success")])
    rows.append([inline_button("Перегенерировать", OrderAction(action="reply", order_id=order_id), emoji=emoji.LOADING)])
    if link:
        rows.append([inline_button("Перейти к сообщению", url=link, emoji=emoji.LINK)])
    return InlineKeyboardMarkup(inline_keyboard=rows)
