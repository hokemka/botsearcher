import asyncio
import json
import logging
from datetime import UTC, datetime

from redis.asyncio import Redis
from redis.exceptions import RedisError

from tgbot.services.worker_commands import WORKER_CHANNEL, WORKER_HEARTBEAT_KEY, WORKER_HEARTBEAT_TTL, WorkerCommand
from tgbot.utils.tasks import spawn
from userbot.pool import AccountPool

logger = logging.getLogger(__name__)

RESUBSCRIBE_DELAY = 5
HEARTBEAT_INTERVAL = 30


async def listen_commands(redis: Redis, pool: AccountPool) -> None:
    while True:
        pubsub = redis.pubsub(ignore_subscribe_messages=True)
        try:
            await pubsub.subscribe(WORKER_CHANNEL)
            logger.info("Listening worker commands on %s", WORKER_CHANNEL)
            async for message in pubsub.listen():
                command = WorkerCommand.loads(message["data"])
                if command is not None:
                    logger.info("Worker command: %s %s", command.action, command.account_id or "")
                    spawn(pool.handle_command(command), name=f"command-{command.action}")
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
