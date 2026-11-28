from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import Delivery, Profile, Subscription, User, UserCategory


@dataclass(frozen=True, slots=True)
class NotificationCandidate:
    user_id: int
    keywords: list[str]
    minus_words: list[str]
    matched_category_ids: frozenset[int]


class UserRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: int) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_username(self, username: str) -> User | None:
        stmt = select(User).where(func.lower(User.username) == username.lstrip("@").lower())
        return await self.session.scalar(stmt)

    async def create(self, user_id: int, username: str | None, first_name: str) -> User:
        user = User(id=user_id, username=username, first_name=first_name)
        self.session.add(user)
        await self.session.flush()
        self.session.add(Profile(user_id=user_id))
        await self.session.flush()
        return user

    async def count(self, since: datetime | None = None) -> int:
        stmt = select(func.count()).select_from(User)
        if since is not None:
            stmt = stmt.where(User.created_at >= since)
        return await self.session.scalar(stmt) or 0


    async def count_active(self, since: datetime) -> int:
        stmt = select(func.count()).select_from(User).where(User.last_seen_at >= since)
        return await self.session.scalar(stmt) or 0

    async def count_blocked(self) -> int:
        return await self.session.scalar(select(func.count()).select_from(User).where(User.blocked_bot)) or 0

    async def count_banned(self) -> int:
        return await self.session.scalar(select(func.count()).select_from(User).where(User.is_banned)) or 0

    async def find(self, query: str) -> User | None:
        cleaned = query.strip()
        if cleaned.lstrip("-").isdigit():
            return await self.get(int(cleaned))
        username = cleaned.removeprefix("https://t.me/").removeprefix("t.me/").lstrip("@")
        return await self.get_by_username(username) if username else None

    async def broadcast_ids(self) -> list[int]:
        stmt = select(User.id).where(~User.is_banned).order_by(User.id)
        return list((await self.session.scalars(stmt)).all())

    async def export_rows(self) -> list[tuple[User, int, datetime | None]]:
        deliveries = (
            select(Delivery.user_id, func.count().label("orders"))
            .group_by(Delivery.user_id)
            .subquery()
        )
        subscriptions = (
            select(Subscription.user_id, func.max(Subscription.expires_at).label("expires_at"))
            .group_by(Subscription.user_id)
            .subquery()
        )
        stmt = (
            select(User, func.coalesce(deliveries.c.orders, 0), subscriptions.c.expires_at)
            .outerjoin(deliveries, deliveries.c.user_id == User.id)
            .outerjoin(subscriptions, subscriptions.c.user_id == User.id)
            .order_by(User.created_at)
        )
        return [(user, orders, expires) for user, orders, expires in (await self.session.execute(stmt)).all()]

    async def notification_candidates(self, category_ids: list[int]) -> list[NotificationCandidate]:
        matched = func.array_remove(func.array_agg(UserCategory.category_id), None)
        stmt = (
            select(User.id, Profile.keywords, Profile.minus_words, matched)
            .join(Profile, Profile.user_id == User.id)
            .outerjoin(
                UserCategory,
                and_(UserCategory.user_id == User.id, UserCategory.category_id.in_(category_ids or [-1])),
            )
            .where(~User.is_banned, ~User.blocked_bot, Profile.notify)
            .group_by(User.id, Profile.keywords, Profile.minus_words)
            .having(or_(func.count(UserCategory.category_id) > 0, func.cardinality(Profile.keywords) > 0))
        )
        rows = await self.session.execute(stmt)
        return [
            NotificationCandidate(
                user_id=user_id,
                keywords=list(keywords or []),
                minus_words=list(minus_words or []),
                matched_category_ids=frozenset(categories or []),
            )
            for user_id, keywords, minus_words, categories in rows.all()
        ]

    async def mark_blocked(self, user_ids: Iterable[int]) -> None:
        ids = list(user_ids)
        if ids:
            await self.session.execute(update(User).where(User.id.in_(ids)).values(blocked_bot=True))


class ProfileRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, user_id: int) -> Profile:
        profile = await self.session.get(Profile, user_id)
        if profile is None:
            profile = Profile(user_id=user_id)
            self.session.add(profile)
            await self.session.flush()
        return profile
