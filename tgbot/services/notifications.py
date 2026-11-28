import asyncio
import logging
from collections.abc import Iterable

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup

logger = logging.getLogger(__name__)


async def notify_admins(
    bot: Bot,
    admin_ids: Iterable[int],
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> None:
    for admin_id in admin_ids:
        for _ in range(2):
            try:
                await bot.send_message(admin_id, text, reply_markup=reply_markup)
                break
            except TelegramRetryAfter as error:
                await asyncio.sleep(error.retry_after)
            except TelegramAPIError as error:
                logger.warning("Cannot notify admin %s: %s", admin_id, error)
                break
