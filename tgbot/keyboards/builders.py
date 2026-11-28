from typing import Literal

from aiogram.filters.callback_data import CallbackData
from aiogram.types import CopyTextButton, InlineKeyboardButton, KeyboardButton

from tgbot.utils.emoji import BACK_TEXT, PremiumEmoji

ButtonStyle = Literal["success", "danger", "primary"]


def inline_button(
    text: str,
    callback_data: CallbackData | str | None = None,
    *,
    url: str | None = None,
    copy_text: str | None = None,
    emoji: PremiumEmoji | None = None,
    style: ButtonStyle | None = None,
) -> InlineKeyboardButton:
    packed = callback_data.pack() if isinstance(callback_data, CallbackData) else callback_data
    return InlineKeyboardButton(
        text=text,
        callback_data=packed,
        url=url,
        copy_text=CopyTextButton(text=copy_text) if copy_text is not None else None,
        icon_custom_emoji_id=emoji.id if emoji else None,
        style=style,
    )


def back_button(callback_data: CallbackData | str) -> InlineKeyboardButton:
    return inline_button(BACK_TEXT, callback_data)


def reply_button(text: str, emoji: PremiumEmoji | None = None) -> KeyboardButton:
    return KeyboardButton(text=text, icon_custom_emoji_id=emoji.id if emoji else None)
