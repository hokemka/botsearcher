from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import AiUsage


@dataclass(frozen=True, slots=True)
class AiSpend:
    calls: int
    tokens: int
    cost_usd: Decimal


class AiUsageRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, usage: AiUsage) -> None:
        self.session.add(usage)

    async def spend(self, since: datetime, kind: str | None = None) -> AiSpend:
        stmt = select(
            func.count(),
            func.coalesce(func.sum(AiUsage.prompt_tokens + AiUsage.completion_tokens), 0),
            func.coalesce(func.sum(AiUsage.cost_usd), 0),
        ).where(AiUsage.at >= since)
        if kind is not None:
            stmt = stmt.where(AiUsage.kind == kind)
        calls, tokens, cost = (await self.session.execute(stmt)).one()
        return AiSpend(calls=calls, tokens=int(tokens), cost_usd=Decimal(cost))

    async def count_for_user(self, user_id: int, kind: str, since: datetime) -> int:
        stmt = (
            select(func.count())
            .select_from(AiUsage)
            .where(AiUsage.user_id == user_id, AiUsage.kind == kind, AiUsage.at >= since)
        )
        return await self.session.scalar(stmt) or 0
