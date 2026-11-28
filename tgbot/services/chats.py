from collections.abc import Sequence
from dataclasses import dataclass, field

from redis.asyncio import Redis

from tgbot.database.models import AccountChatStatus, Chat, ChatStatus
from tgbot.database.repositories import RequestRepo
from tgbot.services.worker_commands import WorkerAction, send_worker_command
from tgbot.utils.chat_links import ParsedChatLinks


@dataclass(slots=True)
class ChatAddReport:
    added: int = 0
    folders: int = 0
    duplicates: int = 0
    invalid_lines: list[str] = field(default_factory=list)


async def add_chats(repo: RequestRepo, parsed: ParsedChatLinks) -> ChatAddReport:
    report = ChatAddReport(duplicates=parsed.duplicates, invalid_lines=parsed.invalid_lines)
    existing = await repo.chats.existing_keys()
    chats = []
    for link in parsed.links:
        if link.key in existing:
            report.duplicates += 1
            continue
        existing.add(link.key)
        chats.append(Chat(
            kind=link.kind.value,
            username=link.username,
            invite_hash=link.invite_hash,
            folder_slug=link.folder_slug,
            status=ChatStatus.PENDING,
        ))
        if link.folder_slug:
            report.folders += 1
        else:
            report.added += 1
    await repo.chats.add_many(chats)
    return report


async def delete_chats(repo: RequestRepo, redis: Redis, chats: Sequence[Chat]) -> int:
    leave: list[tuple[int, int]] = []
    for chat in chats:
        if chat.tg_id is None:
            continue
        for link in await repo.chats.listeners(chat.id):
            if link.status == AccountChatStatus.JOINED:
                leave.append((link.account_id, chat.tg_id))
    await repo.chats.delete(chat.id for chat in chats)
    await repo.session.commit()
    for account_id, chat_tg_id in leave:
        await send_worker_command(redis, WorkerAction.LEAVE_CHAT, account_id, chat_tg_id)
    return len(chats)
