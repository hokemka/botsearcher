from collections.abc import Iterable, Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import Account, Proxy, ProxyStatus


class ProxyRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, proxy_id: int) -> Proxy | None:
        return await self.session.get(Proxy, proxy_id)

    async def all(self) -> Sequence[Proxy]:
        return (await self.session.scalars(select(Proxy).order_by(Proxy.id))).all()

    async def by_ids(self, proxy_ids: Iterable[int]) -> Sequence[Proxy]:
        ids = list(proxy_ids)
        if not ids:
            return []
        return (await self.session.scalars(select(Proxy).where(Proxy.id.in_(ids)).order_by(Proxy.id))).all()

    async def page(self, offset: int, limit: int) -> Sequence[Proxy]:
        stmt = select(Proxy).order_by(Proxy.id).offset(offset).limit(limit)
        return (await self.session.scalars(stmt)).all()

    async def count(self) -> int:
        return await self.session.scalar(select(func.count()).select_from(Proxy)) or 0

    async def count_by_status(self) -> dict[str, int]:
        rows = await self.session.execute(select(Proxy.status, func.count()).group_by(Proxy.status))
        return {status: count for status, count in rows.all()}

    async def count_free(self, accounts_per_proxy: int) -> int:
        load = self.accounts_load_subquery()
        stmt = (
            select(func.count())
            .select_from(Proxy)
            .outerjoin(load, load.c.proxy_id == Proxy.id)
            .where(Proxy.status == ProxyStatus.ALIVE, func.coalesce(load.c.accounts, 0) < accounts_per_proxy)
        )
        return await self.session.scalar(stmt) or 0

    async def existing_keys(self) -> set[tuple[str, int, str]]:
        rows = await self.session.execute(select(Proxy.host, Proxy.port, Proxy.username))
        return {(host.lower(), port, username or "") for host, port, username in rows.all()}

    async def add_many(self, proxies: Iterable[Proxy]) -> list[Proxy]:
        items = list(proxies)
        self.session.add_all(items)
        await self.session.flush()
        return items

    async def delete(self, proxy_ids: Iterable[int]) -> None:
        ids = list(proxy_ids)
        if ids:
            await self.session.execute(delete(Proxy).where(Proxy.id.in_(ids)))

    async def dead_ids(self) -> list[int]:
        return list((await self.session.scalars(select(Proxy.id).where(Proxy.status == ProxyStatus.DEAD))).all())

    async def accounts_count(self, proxy_ids: Iterable[int]) -> dict[int, int]:
        ids = list(proxy_ids)
        if not ids:
            return {}
        stmt = (
            select(Account.proxy_id, func.count())
            .where(Account.proxy_id.in_(ids))
            .group_by(Account.proxy_id)
        )
        rows = await self.session.execute(stmt)
        return {proxy_id: count for proxy_id, count in rows.all()}

    async def least_loaded(self, accounts_per_proxy: int, exclude_ids: Iterable[int] = ()) -> Proxy | None:
        load = self.accounts_load_subquery()
        accounts = func.coalesce(load.c.accounts, 0)
        stmt = (
            select(Proxy)
            .outerjoin(load, load.c.proxy_id == Proxy.id)
            .where(Proxy.status == ProxyStatus.ALIVE, accounts < accounts_per_proxy)
            .order_by(accounts, Proxy.ping_ms.asc().nulls_last(), Proxy.id)
            .limit(1)
            .with_for_update(of=Proxy, skip_locked=True)
        )
        excluded = list(exclude_ids)
        if excluded:
            stmt = stmt.where(Proxy.id.not_in(excluded))
        return await self.session.scalar(stmt)

    @staticmethod
    def accounts_load_subquery():
        return (
            select(Account.proxy_id, func.count().label("accounts"))
            .where(Account.proxy_id.is_not(None))
            .group_by(Account.proxy_id)
            .subquery()
        )
