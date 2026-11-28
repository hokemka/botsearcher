from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import Account, AccountEvent


class AccountRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, account_id: int) -> Account | None:
        return await self.session.get(Account, account_id)

    async def get_for_update(self, account_id: int) -> Account | None:
        stmt = select(Account).where(Account.id == account_id).with_for_update(of=Account)
        return await self.session.scalar(stmt)

    async def get_by_phone(self, phone: str) -> Account | None:
        return await self.session.scalar(select(Account).where(Account.phone == phone))

    async def get_by_tg_id(self, tg_id: int) -> Account | None:
        return await self.session.scalar(select(Account).where(Account.tg_id == tg_id))

    async def session_file_exists(self, session_file: str) -> bool:
        stmt = select(func.count()).select_from(Account).where(Account.session_file == session_file)
        return bool(await self.session.scalar(stmt))

    async def page(self, offset: int, limit: int) -> Sequence[Account]:
        stmt = select(Account).order_by(Account.id).offset(offset).limit(limit)
        return (await self.session.scalars(stmt)).all()

    async def count(self) -> int:
        return await self.session.scalar(select(func.count()).select_from(Account)) or 0

    async def count_by_status(self) -> dict[str, int]:
        rows = await self.session.execute(select(Account.status, func.count()).group_by(Account.status))
        return {status: count for status, count in rows.all()}

    async def enabled_ids(self) -> list[int]:
        stmt = select(Account.id).where(Account.is_enabled).order_by(Account.id)
        return list((await self.session.scalars(stmt)).all())

    async def by_proxy(self, proxy_id: int) -> Sequence[Account]:
        stmt = select(Account).where(Account.proxy_id == proxy_id).order_by(Account.id)
        return (await self.session.scalars(stmt)).all()

    async def ids_by_proxies(self, proxy_ids: Sequence[int]) -> list[int]:
        if not proxy_ids:
            return []
        stmt = select(Account.id).where(Account.proxy_id.in_(proxy_ids))
        return list((await self.session.scalars(stmt)).all())

    async def add(self, account: Account) -> Account:
        self.session.add(account)
        await self.session.flush()
        return account

    async def delete(self, account: Account) -> None:
        await self.session.delete(account)

    async def add_event(
        self,
        account_id: int,
        old_status: str,
        new_status: str,
        error: str | None = None,
        details: str | None = None,
    ) -> None:
        self.session.add(AccountEvent(
            account_id=account_id,
            old_status=old_status,
            new_status=new_status,
            error=error[:128] if error else None,
            details=details,
        ))

    async def events(self, account_id: int, limit: int) -> Sequence[AccountEvent]:
        stmt = (
            select(AccountEvent)
            .where(AccountEvent.account_id == account_id)
            .order_by(AccountEvent.at.desc(), AccountEvent.id.desc())
            .limit(limit)
        )
        return (await self.session.scalars(stmt)).all()

    async def failures_count(self, account_id: int, statuses: Sequence[str]) -> int:
        stmt = (
            select(func.count())
            .select_from(AccountEvent)
            .where(AccountEvent.account_id == account_id, AccountEvent.new_status.in_(list(statuses)))
        )
        return await self.session.scalar(stmt) or 0
