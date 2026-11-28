from aiogram import Dispatcher
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tgbot.middlewares.ban import BanMiddleware
from tgbot.middlewares.db import DbSessionMiddleware
from tgbot.middlewares.user import UserMiddleware


def register_middlewares(dp: Dispatcher, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    dp.update.outer_middleware(DbSessionMiddleware(sessionmaker))
    dp.update.outer_middleware(UserMiddleware())
    dp.message.outer_middleware(BanMiddleware())
    dp.callback_query.outer_middleware(BanMiddleware())
