import logging
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from redis.asyncio import Redis

from tgbot.database.models import Account, AccountStatus, Proxy
from tgbot.database.repositories import RequestRepo
from tgbot.services.proxies import is_direct_connection_allowed, pick_free_proxy
from tgbot.services.worker_commands import WorkerAction, send_worker_command, send_worker_commands
from userbot.auth import SESSION_SUFFIX, LoginResult, SessionCandidate, SessionFormat

logger = logging.getLogger(__name__)

FATAL_STATUSES = frozenset({
    AccountStatus.BANNED,
    AccountStatus.REVOKED,
    AccountStatus.DUPLICATED,
    AccountStatus.FROZEN,
})
PROBLEM_STATUSES = frozenset({*FATAL_STATUSES, AccountStatus.OFFLINE, AccountStatus.ERROR, AccountStatus.FLOOD})


@dataclass(slots=True)
class ImportReport:
    imported: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    without_json: list[str] = field(default_factory=list)
    converted: list[str] = field(default_factory=list)
    account_ids: list[int] = field(default_factory=list)


class NoFreeProxyError(Exception):
    pass


def session_file_path(sessions_dir: Path, session_file: str) -> Path:
    return sessions_dir / session_file


async def choose_session_file(repo: RequestRepo, sessions_dir: Path, phone: str | None) -> str:
    base = phone or f"acc_{uuid.uuid4().hex[:12]}"
    name = f"{base}{SESSION_SUFFIX}"
    index = 1
    while (sessions_dir / name).exists() or await repo.accounts.session_file_exists(name):
        name = f"{base}_{index}{SESSION_SUFFIX}"
        index += 1
    return name


async def change_status(repo: RequestRepo, account: Account, status: AccountStatus, details: str | None = None) -> None:
    if account.status == status:
        return
    await repo.accounts.add_event(account.id, account.status, status, details=details)
    account.status = status
    account.status_error = None
    account.status_until = None


async def import_sessions(repo: RequestRepo, candidates: list[SessionCandidate], sessions_dir: Path) -> ImportReport:
    report = ImportReport()
    sessions_dir.mkdir(parents=True, exist_ok=True)
    for candidate in candidates:
        if candidate.phone and await repo.accounts.get_by_phone(candidate.phone):
            report.skipped.append(f"{candidate.name}: аккаунт +{candidate.phone} уже добавлен")
            continue

        session_file = await choose_session_file(repo, sessions_dir, candidate.phone)
        target = sessions_dir / session_file
        try:
            shutil.move(candidate.session_path, target)
        except OSError as error:
            logger.exception("Cannot move session %s", candidate.session_path)
            report.errors.append(f"{candidate.name}: не удалось сохранить файл ({error.strerror})")
            continue

        account = await repo.accounts.add(Account(
            phone=candidate.phone,
            session_file=session_file,
            api_id=candidate.api_id,
            api_hash=candidate.api_hash,
            device=candidate.device.to_dict(),
            two_fa=candidate.two_fa,
            status=AccountStatus.NEW,
        ))
        await repo.accounts.add_event(account.id, AccountStatus.NEW, AccountStatus.NEW, details="импорт из файла")
        report.account_ids.append(account.id)
        report.imported.append(candidate.name)
        if not candidate.has_json:
            report.without_json.append(candidate.name)
        if candidate.source_format is SessionFormat.PYROGRAM:
            report.converted.append(candidate.name)
    return report


async def reserve_login_proxy(repo: RequestRepo) -> Proxy | None:
    proxy = await pick_free_proxy(repo)
    if proxy is None and not await is_direct_connection_allowed(repo):
        raise NoFreeProxyError
    return proxy


async def register_logged_in_account(repo: RequestRepo, result: LoginResult) -> Account:
    proxy = await repo.proxies.get(result.proxy_id) if result.proxy_id else None
    account = await repo.accounts.add(Account(
        phone=result.phone,
        tg_id=result.tg_id,
        username=result.username,
        first_name=result.first_name,
        session_file=result.session_file,
        api_id=result.api_id,
        api_hash=result.api_hash,
        device=result.device.to_dict(),
        two_fa=result.two_fa,
        proxy=proxy,
        status=AccountStatus.NEW,
    ))
    await repo.accounts.add_event(account.id, AccountStatus.NEW, AccountStatus.NEW, details="вход по номеру")
    return account


async def set_account_enabled(repo: RequestRepo, redis: Redis, account: Account, enabled: bool) -> None:
    account.is_enabled = enabled
    await change_status(repo, account, AccountStatus.NEW if enabled else AccountStatus.DISABLED, details="вручную")
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.START if enabled else WorkerAction.STOP, account.id)


async def delete_account(repo: RequestRepo, redis: Redis, account: Account, sessions_dir: Path) -> None:
    account_id, session_file = account.id, account.session_file
    await repo.accounts.delete(account)
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.STOP, account_id)
    path = session_file_path(sessions_dir, session_file)
    for target in (path, path.with_name(f"{path.name}-journal")):
        target.unlink(missing_ok=True)


async def reassign_proxy(repo: RequestRepo, redis: Redis, account: Account) -> bool:
    exclude = [account.proxy_id] if account.proxy_id else []
    proxy = await pick_free_proxy(repo, exclude)
    if proxy is None:
        return False
    account.proxy = proxy
    await repo.session.commit()
    if account.is_enabled:
        await send_worker_command(redis, WorkerAction.RELOAD, account.id)
    return True


async def reload_accounts(redis: Redis, account_ids: list[int]) -> None:
    await send_worker_commands(redis, WorkerAction.RELOAD, account_ids)
