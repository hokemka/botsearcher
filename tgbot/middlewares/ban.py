from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from config import Config
from tgbot.database.models import User
from tgbot.utils import emoji

BANNED_TEXT = f"{emoji.LOCK} <b>Доступ к боту ограничен.</b>"
BANNED_ALERT = "Доступ к боту ограничен"


class BanMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("user")
        config: Config = data["config"]
        if user is None or not user.is_banned or user.id in config.bot.admin_ids:
            return await handler(event, data)

        if isinstance(event, CallbackQuery):
            await event.answer(BANNED_ALERT, show_alert=True)
        elif isinstance(event, Message) and event.chat.type == "private":
            await event.answer(BANNED_TEXT)
        return None
