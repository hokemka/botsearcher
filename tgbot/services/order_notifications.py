import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from html import escape

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter

from tgbot.keyboards.orders import order_keyboard
from tgbot.services.matching import Recipient
from tgbot.utils import emoji

logger = logging.getLogger(__name__)

ORDER_PREVIEW_LENGTH = 1500
SEND_INTERVAL = 0.04
CHANNEL_ID_OFFSET = 1_000_000_000_000


@dataclass(frozen=True, slots=True)
class OrderCard:
    order_id: int
    text: str
    chat_title: str
    author_username: str | None
    contacts: list[str]
    budget: str | None
    link: str | None
    summary: str | None = None
    with_ai_reply: bool = False
    footer: str | None = None


@dataclass(slots=True)
class DeliveryStats:
    delivered: list[int] = field(default_factory=list)
    blocked: list[int] = field(default_factory=list)
    failed: int = 0


def build_message_link(chat_tg_id: int, chat_username: str | None, msg_id: int) -> str | None:
    if chat_username:
        return f"https://t.me/{chat_username}/{msg_id}"
    if chat_tg_id < -CHANNEL_ID_OFFSET:
        return f"https://t.me/c/{-chat_tg_id - CHANNEL_ID_OFFSET}/{msg_id}"
    return None


def build_order_text(card: OrderCard, header: str) -> str:
    body = card.text if len(card.text) <= ORDER_PREVIEW_LENGTH else f"{card.text[:ORDER_PREVIEW_LENGTH]}…"
    author = f"@{escape(card.author_username)}" if card.author_username else "профиль скрыт, пишите через сообщение"
    lines = [f"<b>{emoji.BELL} Новый заказ · {escape(header)}</b>\n"]
    if card.summary:
        lines.append(f"{emoji.BOT} <i>{escape(card.summary)}</i>\n")
    lines.append(f"<blockquote expandable>{escape(body)}</blockquote>\n")
    if card.budget:
        lines.append(f"{emoji.MONEY} Бюджет: <b>{escape(card.budget)}</b>")
    lines.append(f"{emoji.PEOPLE} Чат: {escape(card.chat_title)}")
    lines.append(f"{emoji.PROFILE} Заказчик: {author}")
    extra = [contact for contact in card.contacts if contact.lstrip("@").lower() != (card.author_username or "").lower()]
    if extra:
        lines.append(f"{emoji.LINK} Контакты в тексте: {escape(', '.join(extra))}")
    if card.footer:
        lines.append(f"\n{card.footer}")
    return "\n".join(lines)


def recipient_header(recipient: Recipient, category_titles: dict[int, str]) -> str:
    if recipient.category_id is not None:
        return category_titles.get(recipient.category_id, "заказ")
    return f"по слову «{recipient.keyword}»"


async def send_order(bot: Bot, user_id: int, text: str, card: OrderCard) -> bool | None:
    for _ in range(3):
        try:
            await bot.send_message(
                user_id, text, reply_markup=order_keyboard(card.order_id, card.link, with_reply=card.with_ai_reply)
            )
            return True
        except TelegramRetryAfter as error:
            await asyncio.sleep(error.retry_after + 1)
        except TelegramForbiddenError:
            return None
        except TelegramAPIError as error:
            logger.warning("Cannot deliver order %s to %s: %s", card.order_id, user_id, error)
            return False
    return False


async def deliver_order(
    bot: Bot,
    card: OrderCard,
    recipients: Sequence[Recipient],
    category_titles: dict[int, str],
) -> DeliveryStats:
    stats = DeliveryStats()
    for recipient in recipients:
        result = await send_order(bot, recipient.user_id, build_order_text(card, recipient_header(recipient, category_titles)), card)
        if result is True:
            stats.delivered.append(recipient.user_id)
        elif result is None:
            stats.blocked.append(recipient.user_id)
        else:
            stats.failed += 1
        await asyncio.sleep(SEND_INTERVAL)
    return stats
