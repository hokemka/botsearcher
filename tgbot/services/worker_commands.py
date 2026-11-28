import json
import logging
from dataclasses import dataclass
from enum import StrEnum

from redis.asyncio import Redis

logger = logging.getLogger(__name__)

WORKER_CHANNEL = "worker:commands"
WORKER_HEARTBEAT_KEY = "worker:heartbeat"
WORKER_HEARTBEAT_TTL = 90


class WorkerAction(StrEnum):
    START = "start"
    STOP = "stop"
    RELOAD = "reload"
    CHECK = "check"
    REFRESH_CHATS = "refresh_chats"
    LEAVE_CHAT = "leave_chat"
    RELOAD_RULES = "reload_rules"


@dataclass(frozen=True, slots=True)
class WorkerCommand:
    action: WorkerAction
    account_id: int | None = None
    chat_tg_id: int | None = None

    def dumps(self) -> str:
        return json.dumps({"action": self.action.value, "account_id": self.account_id, "chat_tg_id": self.chat_tg_id})

    @classmethod
    def loads(cls, raw: bytes | str) -> "WorkerCommand | None":
        try:
            data = json.loads(raw)
            account_id = data.get("account_id")
            chat_tg_id = data.get("chat_tg_id")
            return cls(
                action=WorkerAction(data["action"]),
                account_id=int(account_id) if account_id else None,
                chat_tg_id=int(chat_tg_id) if chat_tg_id else None,
            )
        except (ValueError, KeyError, TypeError) as error:
            logger.warning("Bad worker command %r: %s", raw, error)
            return None


async def send_worker_command(
    redis: Redis,
    action: WorkerAction,
    account_id: int | None = None,
    chat_tg_id: int | None = None,
) -> None:
    await redis.publish(WORKER_CHANNEL, WorkerCommand(action, account_id, chat_tg_id).dumps())


async def send_worker_commands(redis: Redis, action: WorkerAction, account_ids: list[int]) -> None:
    for account_id in account_ids:
        await send_worker_command(redis, action, account_id)


async def is_worker_alive(redis: Redis) -> bool:
    return bool(await redis.exists(WORKER_HEARTBEAT_KEY))
