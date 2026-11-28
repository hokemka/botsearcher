from collections.abc import Iterable, Sequence

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from tgbot.database.models import Category, UserCategory


class CategoryRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, category_id: int) -> Category | None:
        return await self.session.get(Category, category_id)

    async def roots(self) -> Sequence[Category]:
        stmt = (
            select(Category)
            .where(Category.parent_id.is_(None), Category.is_active)
            .order_by(Category.sort, Category.id)
        )
        return (await self.session.scalars(stmt)).all()

    async def children(self, parent_id: int) -> Sequence[Category]:
        stmt = (
            select(Category)
            .where(Category.parent_id == parent_id, Category.is_active)
            .order_by(Category.sort, Category.id)
        )
        return (await self.session.scalars(stmt)).all()

    async def active_children(self) -> Sequence[Category]:
        stmt = (
            select(Category)
            .where(Category.parent_id.is_not(None), Category.is_active)
            .order_by(Category.parent_id, Category.sort, Category.id)
        )
        return (await self.session.scalars(stmt)).all()

    async def with_keywords(self) -> Sequence[Category]:
        stmt = (
            select(Category)
            .where(Category.parent_id.is_not(None), Category.is_active, func.cardinality(Category.keywords) > 0)
            .order_by(Category.parent_id, Category.sort, Category.id)
        )
        return (await self.session.scalars(stmt)).all()

    async def all_roots(self) -> Sequence[Category]:
        stmt = select(Category).where(Category.parent_id.is_(None)).order_by(Category.sort, Category.id)
        return (await self.session.scalars(stmt)).all()

    async def all_children(self, parent_id: int) -> Sequence[Category]:
        stmt = select(Category).where(Category.parent_id == parent_id).order_by(Category.sort, Category.id)
        return (await self.session.scalars(stmt)).all()

    async def add(self, category: Category) -> Category:
        self.session.add(category)
        await self.session.flush()
        return category

    async def next_sort(self, parent_id: int | None) -> int:
        condition = Category.parent_id.is_(None) if parent_id is None else Category.parent_id == parent_id
        return (await self.session.scalar(select(func.coalesce(func.max(Category.sort), -1)).where(condition))) + 1

    async def users_count(self, category_id: int) -> int:
        stmt = select(func.count()).select_from(UserCategory).where(UserCategory.category_id == category_id)
        return await self.session.scalar(stmt) or 0

    async def delete(self, category: Category) -> None:
        await self.session.delete(category)

    async def selected_ids(self, user_id: int) -> set[int]:
        stmt = select(UserCategory.category_id).where(UserCategory.user_id == user_id)
        return set((await self.session.scalars(stmt)).all())

    async def selected_titles(self, user_id: int) -> list[str]:
        stmt = (
            select(Category.title)
            .join(UserCategory, UserCategory.category_id == Category.id)
            .where(UserCategory.user_id == user_id)
            .order_by(Category.parent_id, Category.sort)
        )
        return list((await self.session.scalars(stmt)).all())

    async def selected_count_by_root(self, user_id: int) -> dict[int, int]:
        child = aliased(Category)
        stmt = (
            select(child.parent_id, func.count())
            .join(UserCategory, UserCategory.category_id == child.id)
            .where(UserCategory.user_id == user_id, child.parent_id.is_not(None))
            .group_by(child.parent_id)
        )
        rows = await self.session.execute(stmt)
        return {parent_id: count for parent_id, count in rows.all()}

    async def attach(self, user_id: int, category_ids: Iterable[int]) -> None:
        values = [{"user_id": user_id, "category_id": category_id} for category_id in category_ids]
        if not values:
            return
        await self.session.execute(insert(UserCategory).values(values).on_conflict_do_nothing())

    async def detach(self, user_id: int, category_ids: Iterable[int]) -> None:
        ids = list(category_ids)
        if not ids:
            return
        await self.session.execute(
            delete(UserCategory).where(UserCategory.user_id == user_id, UserCategory.category_id.in_(ids))
        )
