from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.models import Profile, User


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
