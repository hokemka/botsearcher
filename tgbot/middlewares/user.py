from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject
from aiogram.types import User as TelegramUser

from tgbot.database.repositories import RequestRepo
from tgbot.services.users import sync_user


class UserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        telegram_user: TelegramUser | None = data.get("event_from_user")
        if telegram_user is None or telegram_user.is_bot:
            return await handler(event, data)

        repo: RequestRepo = data["repo"]
        user, is_new = await sync_user(repo, telegram_user)
        data["user"] = user
        data["is_new_user"] = is_new
        return await handler(event, data)
