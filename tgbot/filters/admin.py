from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject
from aiogram.types import User as TelegramUser

from config import Config


class IsAdmin(BaseFilter):
    async def __call__(
        self,
        event: TelegramObject,
        config: Config,
        event_from_user: TelegramUser | None = None,
    ) -> bool:
        return event_from_user is not None and event_from_user.id in config.bot.admin_ids
