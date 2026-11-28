import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from tgbot.database.models import Proxy, ProxyStatus, ProxyType
from tgbot.database.repositories import RequestRepo
from tgbot.utils.proxy_parser import ParsedProxy, ParsedProxyList
from userbot.proxy_check import ProxyCheckResult, check_many, parsed_from_model

logger = logging.getLogger(__name__)

ACCOUNTS_PER_PROXY_KEY = "accounts_per_proxy"
DEFAULT_ACCOUNTS_PER_PROXY = 1
MAX_ACCOUNTS_PER_PROXY = 3
ALLOW_DIRECT_KEY = "allow_direct_connection"


@dataclass(slots=True)
class ProxyAddReport:
    added: int = 0
    alive: int = 0
    dead: int = 0
    duplicates: int = 0
    invalid_lines: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ProxyCheckReport:
    total: int = 0
    alive: int = 0
    dead: int = 0
    died: int = 0
    revived: int = 0


async def get_accounts_per_proxy(repo: RequestRepo) -> int:
    value = await repo.settings.get(ACCOUNTS_PER_PROXY_KEY, DEFAULT_ACCOUNTS_PER_PROXY)
    try:
        return min(max(int(value), 1), MAX_ACCOUNTS_PER_PROXY)
    except (TypeError, ValueError):
        return DEFAULT_ACCOUNTS_PER_PROXY


async def is_direct_connection_allowed(repo: RequestRepo) -> bool:
    return bool(await repo.settings.get(ALLOW_DIRECT_KEY, False))


async def pick_free_proxy(repo: RequestRepo, exclude_ids: Sequence[int] = ()) -> Proxy | None:
    return await repo.proxies.least_loaded(await get_accounts_per_proxy(repo), exclude_ids)


def apply_check_result(proxy: Proxy, result: ProxyCheckResult) -> None:
    proxy.last_check_at = datetime.now(UTC)
    if result.is_alive:
        proxy.status = ProxyStatus.ALIVE
        proxy.ping_ms = result.ping_ms
        proxy.exit_ip = result.exit_ip or proxy.exit_ip
        proxy.fails = 0
        if result.type is not None:
            proxy.type = result.type
        return
    proxy.status = ProxyStatus.DEAD
    proxy.ping_ms = None
    proxy.fails = min(proxy.fails + 1, 32767)


def build_proxy(parsed: ParsedProxy, default_type: ProxyType) -> Proxy:
    return Proxy(
        type=(parsed.type or default_type).value,
        host=parsed.host,
        port=parsed.port,
        username=parsed.username,
        password=parsed.password,
        secret=parsed.secret,
        fails=0,
    )


def resolve_default_type(raw: str) -> ProxyType:
    try:
        return ProxyType(raw.lower())
    except ValueError:
        return ProxyType.SOCKS5


async def add_and_check_proxies(
    sessionmaker: async_sessionmaker[AsyncSession],
    parsed: ParsedProxyList,
    default_type: ProxyType,
) -> ProxyAddReport:
    report = ProxyAddReport(duplicates=parsed.duplicates, invalid_lines=parsed.invalid_lines)
    async with sessionmaker() as session:
        existing = await RequestRepo(session).proxies.existing_keys()
    fresh = [proxy for proxy in parsed.proxies if proxy.key not in existing]
    report.duplicates += len(parsed.proxies) - len(fresh)
    if not fresh:
        return report

    results = await check_many(fresh)
    async with sessionmaker() as session:
        repo = RequestRepo(session)
        existing = await repo.proxies.existing_keys()
        models: list[Proxy] = []
        for parsed_proxy, result in zip(fresh, results, strict=True):
            if parsed_proxy.key in existing:
                report.duplicates += 1
                continue
            existing.add(parsed_proxy.key)
            proxy = build_proxy(parsed_proxy, default_type)
            apply_check_result(proxy, result)
            models.append(proxy)
            if result.is_alive:
                report.alive += 1
            else:
                report.dead += 1
        await repo.proxies.add_many(models)
        await session.commit()
    report.added = len(models)
    return report


async def check_stored_proxies(
    sessionmaker: async_sessionmaker[AsyncSession],
    proxy_ids: Sequence[int] | None = None,
) -> ProxyCheckReport:
    async with sessionmaker() as session:
        repo = RequestRepo(session)
        proxies = await (repo.proxies.by_ids(proxy_ids) if proxy_ids is not None else repo.proxies.all())
        targets = [(proxy.id, proxy.status, parsed_from_model(proxy)) for proxy in proxies]

    report = ProxyCheckReport(total=len(targets))
    if not targets:
        return report

    results = await check_many([parsed for _, _, parsed in targets])
    async with sessionmaker() as session:
        repo = RequestRepo(session)
        stored = {proxy.id: proxy for proxy in await repo.proxies.by_ids([proxy_id for proxy_id, _, _ in targets])}
        for (proxy_id, old_status, _), result in zip(targets, results, strict=True):
            proxy = stored.get(proxy_id)
            if proxy is None:
                continue
            apply_check_result(proxy, result)
            if result.is_alive:
                report.alive += 1
                report.revived += old_status == ProxyStatus.DEAD
            else:
                report.dead += 1
                report.died += old_status == ProxyStatus.ALIVE
        await session.commit()
    return report


async def delete_proxies(repo: RequestRepo, proxy_ids: Sequence[int]) -> list[int]:
    affected_accounts = await repo.accounts.ids_by_proxies(proxy_ids)
    await repo.proxies.delete(proxy_ids)
    return affected_accounts
