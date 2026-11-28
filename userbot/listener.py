import asyncio
import logging
from collections import Counter

from redis.asyncio import Redis
from redis.exceptions import RedisError
from telethon import TelegramClient, events

RAW_STREAM = "raw_messages"
STREAM_MAXLEN = 100_000
MIN_TEXT_LENGTH = 30
SENDER_TIMEOUT = 5

logger = logging.getLogger(__name__)


class MessageListener:
    def __init__(self, redis: Redis) -> None:
        self.redis = redis
        self.chat_ids: set[int] = set()
        self.read_counters: Counter[int] = Counter()

    def attach(self, client: TelegramClient, account_id: int) -> None:
        async def on_message(event: events.NewMessage.Event) -> None:
            await self.handle(event, account_id)

        client.add_event_handler(on_message, events.NewMessage(incoming=True))

    async def handle(self, event: events.NewMessage.Event, account_id: int) -> None:
        if event.chat_id not in self.chat_ids:
            return
        self.read_counters[account_id] += 1
        text = event.raw_text or ""
        if len(text.strip()) < MIN_TEXT_LENGTH:
            return

        sender_username = ""
        sender = event.sender
        if sender is None and event.sender_id:
            try:
                async with asyncio.timeout(SENDER_TIMEOUT):
                    sender = await event.get_sender()
            except Exception as error:
                logger.debug("Cannot load sender of %s/%s: %r", event.chat_id, event.id, error)
        if sender is not None:
            sender_username = getattr(sender, "username", None) or ""

        chat = event.chat
        fields = {
            "chat_id": str(event.chat_id),
            "msg_id": str(event.id),
            "account_id": str(account_id),
            "text": text,
            "sender_id": str(event.sender_id or ""),
            "sender_username": sender_username,
            "chat_title": getattr(chat, "title", None) or "",
            "chat_username": getattr(chat, "username", None) or "",
        }
        try:
            await self.redis.xadd(RAW_STREAM, fields, maxlen=STREAM_MAXLEN, approximate=True)
        except RedisError as error:
            logger.warning("Cannot push message to stream: %s", error)
