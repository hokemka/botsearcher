import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BotCommand, BotCommandScopeChat, BotCommandScopeDefault

from config import Config

logger = logging.getLogger(__name__)

USER_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="profile", description="Профиль"),
    BotCommand(command="subscription", description="Подписка"),
    BotCommand(command="help", description="Как это работает"),
    BotCommand(command="support", description="Поддержка"),
    BotCommand(command="terms", description="Условия использования"),
    BotCommand(command="paysupport", description="Вопросы по оплате"),
]

ADMIN_COMMANDS = [
    *USER_COMMANDS,
    BotCommand(command="admin", description="Админ-панель"),
]


async def set_bot_commands(bot: Bot, config: Config) -> None:
    await bot.set_my_commands(USER_COMMANDS, scope=BotCommandScopeDefault())
    for admin_id in config.bot.admin_ids:
        try:
            await bot.set_my_commands(ADMIN_COMMANDS, scope=BotCommandScopeChat(chat_id=admin_id))
        except TelegramBadRequest as error:
            logger.warning("Cannot set admin commands for %s: %s", admin_id, error.message)
