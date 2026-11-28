import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tgbot.database.repositories import RequestRepo
from tgbot.utils import emoji

logger = logging.getLogger(__name__)

BATCH_SIZE = 25
BATCH_INTERVAL = 1.0
PROGRESS_INTERVAL = 3.0
ALBUM_BUTTONS_TEXT = f"{emoji.LINK} Ссылки:"
MAX_BUTTONS = 20


@dataclass(frozen=True, slots=True)
class BroadcastContent:
    from_chat_id: int
    message_ids: tuple[int, ...]
    buttons: tuple[tuple[str, str], ...]

    @property
    def is_album(self) -> bool:
        return len(self.message_ids) > 1


@dataclass(slots=True)
class BroadcastStats:
    total: int = 0
    delivered: int = 0
    blocked: int = 0
    failed: int = 0
    started_at: float = field(default_factory=time.monotonic)

    @property
    def processed(self) -> int:
        return self.delivered + self.blocked + self.failed

    @property
    def elapsed(self) -> int:
        return round(time.monotonic() - self.started_at)


ProgressCallback = Callable[[BroadcastStats], Awaitable[None]]


def build_markup(buttons: tuple[tuple[str, str], ...]) -> InlineKeyboardMarkup | None:
    if not buttons:
        return None
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, url=url)] for text, url in buttons])


async def send_content(bot: Bot, chat_id: int, content: BroadcastContent) -> None:
    markup = build_markup(content.buttons)
    if not content.is_album:
        await bot.copy_message(chat_id, content.from_chat_id, content.message_ids[0], reply_markup=markup)
        return
    await bot.copy_messages(chat_id, content.from_chat_id, list(content.message_ids))
    if markup is not None:
        await bot.send_message(chat_id, ALBUM_BUTTONS_TEXT, reply_markup=markup)


async def deliver_one(bot: Bot, user_id: int, content: BroadcastContent, stats: BroadcastStats, blocked: list[int]) -> None:
    for attempt in range(2):
        try:
            await send_content(bot, user_id, content)
            stats.delivered += 1
            return
        except TelegramRetryAfter as error:
            if attempt:
                break
            await asyncio.sleep(error.retry_after + 1)
        except TelegramForbiddenError:
            stats.blocked += 1
            blocked.append(user_id)
            return
        except TelegramAPIError as error:
            logger.debug("Broadcast to %s failed: %s", user_id, error)
            break
    stats.failed += 1


async def run_broadcast(
    bot: Bot,
    sessionmaker: async_sessionmaker[AsyncSession],
    content: BroadcastContent,
    on_progress: ProgressCallback,
) -> BroadcastStats:
    async with sessionmaker() as session:
        user_ids = await RequestRepo(session).users.broadcast_ids()
    stats = BroadcastStats(total=len(user_ids))
    blocked: list[int] = []
    last_progress = time.monotonic()
    for start in range(0, len(user_ids), BATCH_SIZE):
        batch_started = time.monotonic()
        batch = user_ids[start:start + BATCH_SIZE]
        await asyncio.gather(*(deliver_one(bot, user_id, content, stats, blocked) for user_id in batch))
        if time.monotonic() - last_progress >= PROGRESS_INTERVAL:
            last_progress = time.monotonic()
            await on_progress(stats)
        await asyncio.sleep(max(0.0, BATCH_INTERVAL - (time.monotonic() - batch_started)))

    async with sessionmaker() as session:
        await RequestRepo(session).users.mark_blocked(blocked)
        await session.commit()
    return stats
