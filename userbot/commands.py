import asyncio
import json
import logging
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tgbot.services.worker_commands import (
    WORKER_CHANNEL,
    WORKER_HEARTBEAT_KEY,
    WORKER_HEARTBEAT_TTL,
    WorkerAction,
    WorkerCommand,
)
from tgbot.utils.tasks import spawn
from userbot.chats import ChatManager
from userbot.pool import AccountPool
from userbot.processor import OrderProcessor

logger = logging.getLogger(__name__)

RESUBSCRIBE_DELAY = 5
HEARTBEAT_INTERVAL = 30


async def dispatch_command(
    command: WorkerCommand, pool: AccountPool, chats: ChatManager, processor: OrderProcessor
) -> None:
    if command.action is WorkerAction.RELOAD_RULES:
        processor.rules_loaded_at = None
    elif command.action is WorkerAction.REFRESH_CHATS:
        await chats.maintenance()
    elif command.action is WorkerAction.LEAVE_CHAT:
        await chats.leave(command.account_id, command.chat_tg_id)
    else:
        await pool.handle_command(command)


async def listen_commands(redis: Redis, pool: AccountPool, chats: ChatManager, processor: OrderProcessor) -> None:
    while True:
        pubsub = redis.pubsub(ignore_subscribe_messages=True)
        try:
            await pubsub.subscribe(WORKER_CHANNEL)
            logger.info("Listening worker commands on %s", WORKER_CHANNEL)
            async for message in pubsub.listen():
                command = WorkerCommand.loads(message["data"])
                if command is not None:
                    logger.info("Worker command: %s %s", command.action, command.account_id or "")
                    spawn(dispatch_command(command, pool, chats, processor), name=f"command-{command.action}")
        except RedisError as error:
            logger.warning("Redis pub/sub dropped: %s", error)
        finally:
            try:
                await pubsub.aclose()
            except RedisError:
                pass
        await asyncio.sleep(RESUBSCRIBE_DELAY)


async def send_heartbeats(redis: Redis, pool: AccountPool) -> None:
    while True:
        payload = json.dumps({"accounts": len(pool.runners), "at": datetime.now(UTC).isoformat()})
        try:
            await redis.set(WORKER_HEARTBEAT_KEY, payload, ex=WORKER_HEARTBEAT_TTL)
        except RedisError as error:
            logger.warning("Cannot write heartbeat: %s", error)
        await asyncio.sleep(HEARTBEAT_INTERVAL)
