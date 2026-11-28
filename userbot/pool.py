import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telethon import TelegramClient
from telethon.tl.types import User as TelethonUser

from config import Config
from tgbot.database.models import Account, AccountStatus, Proxy, ProxyStatus
from tgbot.database.repositories import RequestRepo
from tgbot.services.accounts import FATAL_STATUSES
from tgbot.services.proxies import apply_check_result, is_direct_connection_allowed, pick_free_proxy
from tgbot.services.worker_commands import WorkerAction, WorkerCommand
from tgbot.utils import emoji
from tgbot.utils.formatting import mask_phone
from tgbot.utils.proxy_parser import ParsedProxy
from userbot.connection import build_client, safe_disconnect
from userbot.devices import DeviceInfo
from userbot.health import ACTIVE, StatusChange, StatusRecorder, classify_error, not_authorized_change
from userbot.listener import MessageListener
from userbot.proxy_check import check_proxy, parsed_from_model

logger = logging.getLogger(__name__)

START_TIMEOUT = 60
HEALTH_TIMEOUT = 30
RECONNECT_DELAY = 10
START_CONCURRENCY = 5
PROXY_ATTEMPTS = 2


@dataclass(slots=True)
class LaunchPlan:
    account_id: int
    title: str
    session_path: Path
    api_id: int
    api_hash: str
    device: DeviceInfo
    proxy_id: int | None
    proxy: ParsedProxy | None
    replaced_proxy: str | None = None
    blocked_reason: str | None = None


@dataclass(slots=True)
class AccountRunner:
    account_id: int
    client: TelegramClient
    watcher: asyncio.Task | None = None
    stopping: bool = False


@dataclass(slots=True)
class AccountPool:
    config: Config
    sessionmaker: async_sessionmaker[AsyncSession]
    recorder: StatusRecorder
    listener: MessageListener | None = None
    runners: dict[int, AccountRunner] = field(default_factory=dict)
    locks: defaultdict[int, asyncio.Lock] = field(default_factory=lambda: defaultdict(asyncio.Lock))

    @property
    def sessions_dir(self) -> Path:
        return self.config.telethon.sessions_dir

    async def handle_command(self, command: WorkerCommand) -> None:
        if command.action in {WorkerAction.REFRESH_CHATS, WorkerAction.LEAVE_CHAT, WorkerAction.RELOAD_RULES}:
            return
        if command.action is WorkerAction.CHECK:
            await self.check_all()
            return
        if command.account_id is None:
            return
        if command.action is WorkerAction.START:
            await self.start(command.account_id)
        elif command.action is WorkerAction.STOP:
            await self.stop(command.account_id, record_disabled=True)
        elif command.action is WorkerAction.RELOAD:
            await self.stop(command.account_id)
            await self.start(command.account_id)

    async def start_all(self) -> None:
        semaphore = asyncio.Semaphore(START_CONCURRENCY)

        async def start_limited(account_id: int) -> None:
            async with semaphore:
                await self.start(account_id)

        account_ids = await self.startable_ids()
        logger.info("Starting %d accounts", len(account_ids))
        await asyncio.gather(*(start_limited(account_id) for account_id in account_ids))

    async def startable_ids(self) -> list[int]:
        now = datetime.now(UTC)
        stmt = (
            select(Account.id, Account.status, Account.status_until)
            .where(Account.is_enabled, Account.status.not_in(list(FATAL_STATUSES)))
            .order_by(Account.id)
        )
        async with self.sessionmaker() as session:
            rows = (await session.execute(stmt)).all()
        return [
            account_id
            for account_id, status, until in rows
            if account_id not in self.runners and not (status == AccountStatus.FLOOD and until and until > now)
        ]

    async def start(self, account_id: int) -> None:
        async with self.locks[account_id]:
            if account_id in self.runners:
                return
            for attempt in range(PROXY_ATTEMPTS):
                plan = await self.prepare(account_id)
                if plan is None:
                    return
                if plan.replaced_proxy:
                    await self.recorder.alert(
                        f"{emoji.LINK} Прокси <code>{plan.replaced_proxy}</code> не отвечает, "
                        f"аккаунту <b>{plan.title}</b> выдан другой."
                    )
                if plan.blocked_reason:
                    await self.recorder.record(account_id, StatusChange(
                        AccountStatus.OFFLINE, "NoProxy", plan.blocked_reason,
                    ))
                    return

                change = await self.launch(plan)
                if change is None:
                    return
                is_last_attempt = attempt == PROXY_ATTEMPTS - 1
                if change.status != AccountStatus.OFFLINE or plan.proxy is None or is_last_attempt:
                    await self.recorder.record(account_id, change)
                    return
                if await self.proxy_is_alive(plan):
                    await self.recorder.record(account_id, change)
                    return

    async def prepare(self, account_id: int) -> LaunchPlan | None:
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            account = await repo.accounts.get_for_update(account_id)
            if account is None or not account.is_enabled:
                return None

            proxy: Proxy | None = account.proxy
            replaced_proxy: str | None = None
            blocked_reason: str | None = None
            if proxy is None or proxy.status == ProxyStatus.DEAD:
                replacement = await pick_free_proxy(repo, [proxy.id] if proxy else [])
                if replacement is not None:
                    replaced_proxy = proxy.address if proxy else None
                    account.proxy = replacement
                    proxy = replacement
                elif proxy is None and not await is_direct_connection_allowed(repo):
                    blocked_reason = "нет свободных прокси, а подключение без прокси запрещено"

            plan = LaunchPlan(
                account_id=account.id,
                title=mask_phone(account.phone) if account.phone else account.title,
                session_path=self.sessions_dir / account.session_file,
                api_id=account.api_id,
                api_hash=account.api_hash,
                device=DeviceInfo.from_dict(account.device, DeviceInfo.from_config(self.config.telethon.device)),
                proxy_id=proxy.id if proxy else None,
                proxy=parsed_from_model(proxy) if proxy else None,
                replaced_proxy=replaced_proxy,
                blocked_reason=blocked_reason,
            )
            await session.commit()
        return plan

    async def launch(self, plan: LaunchPlan) -> StatusChange | None:
        if not plan.session_path.exists():
            return StatusChange(AccountStatus.ERROR, "SessionFileMissing", f"нет файла {plan.session_path.name}")

        client = build_client(plan.session_path, plan.api_id, plan.api_hash, plan.device, plan.proxy)
        try:
            async with asyncio.timeout(START_TIMEOUT):
                await client.connect()
                if not await client.is_user_authorized():
                    await safe_disconnect(client)
                    return not_authorized_change()
                me: TelethonUser = await client.get_me()
        except Exception as error:
            await safe_disconnect(client)
            logger.info("Account %s failed to start: %r", plan.account_id, error)
            return classify_error(error)

        duplicate_of = await self.recorder.update_identity(plan.account_id, me)
        if duplicate_of is not None:
            await safe_disconnect(client)
            await self.recorder.disable_duplicate(plan.account_id, duplicate_of)
            return None

        if self.listener is not None:
            self.listener.attach(client, plan.account_id)
        runner = AccountRunner(account_id=plan.account_id, client=client)
        runner.watcher = asyncio.create_task(self.watch(runner), name=f"watch-account-{plan.account_id}")
        self.runners[plan.account_id] = runner
        logger.info("Account %s started as %s", plan.account_id, me.id)
        return ACTIVE

    async def proxy_is_alive(self, plan: LaunchPlan) -> bool:
        if plan.proxy is None or plan.proxy_id is None:
            return True
        result = await check_proxy(plan.proxy)
        async with self.sessionmaker() as session:
            proxy = await RequestRepo(session).proxies.get(plan.proxy_id)
            if proxy is not None:
                apply_check_result(proxy, result)
                await session.commit()
        return result.is_alive

    async def stop(self, account_id: int, record_disabled: bool = False) -> None:
        async with self.locks[account_id]:
            runner = self.runners.pop(account_id, None)
            if runner is not None:
                runner.stopping = True
                await safe_disconnect(runner.client)
                if runner.watcher is not None:
                    runner.watcher.cancel()
        if record_disabled:
            await self.recorder.record(account_id, StatusChange(AccountStatus.DISABLED))

    async def watch(self, runner: AccountRunner) -> None:
        error: BaseException | None = None
        try:
            await runner.client.disconnected
        except asyncio.CancelledError:
            raise
        except Exception as disconnect_error:
            error = disconnect_error

        if runner.stopping or self.runners.get(runner.account_id) is not runner:
            return
        self.runners.pop(runner.account_id, None)
        logger.warning("Account %s disconnected: %r", runner.account_id, error)

        if error is not None:
            change = classify_error(error)
            if change.status in FATAL_STATUSES:
                await self.recorder.record(runner.account_id, change)
                return
        await asyncio.sleep(RECONNECT_DELAY)
        await self.start(runner.account_id)

    async def check_all(self) -> None:
        for account_id, runner in list(self.runners.items()):
            await self.check_runner(account_id, runner)
        for account_id in await self.startable_ids():
            await self.start(account_id)

    async def check_runner(self, account_id: int, runner: AccountRunner) -> None:
        try:
            async with asyncio.timeout(HEALTH_TIMEOUT):
                me = await runner.client.get_me()
        except Exception as error:
            change = classify_error(error)
        else:
            change = ACTIVE if me is not None else not_authorized_change()

        if change.status in {AccountStatus.ACTIVE, AccountStatus.FLOOD}:
            await self.recorder.record(account_id, change)
            return
        await self.stop(account_id)
        await self.recorder.record(account_id, change)

    async def run_health_loop(self, interval: int) -> None:
        while True:
            await asyncio.sleep(interval)
            try:
                await self.check_all()
            except Exception:
                logger.exception("Health check failed")

    async def shutdown(self) -> None:
        for account_id in list(self.runners):
            await self.stop(account_id)
