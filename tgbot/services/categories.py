from dataclasses import dataclass

from tgbot.database.models import Category
from tgbot.database.repositories import RequestRepo


@dataclass(frozen=True, slots=True)
class CategoryOption:
    category: Category
    selected_count: int = 0
    is_selected: bool = False


async def get_root_options(repo: RequestRepo, user_id: int) -> list[CategoryOption]:
    roots = await repo.categories.roots()
    counts = await repo.categories.selected_count_by_root(user_id)
    return [CategoryOption(category=root, selected_count=counts.get(root.id, 0)) for root in roots]


async def get_child_options(repo: RequestRepo, user_id: int, parent_id: int) -> list[CategoryOption]:
    children = await repo.categories.children(parent_id)
    selected = await repo.categories.selected_ids(user_id)
    return [CategoryOption(category=child, is_selected=child.id in selected) for child in children]


async def toggle_user_category(repo: RequestRepo, user_id: int, category_id: int) -> Category | None:
    category = await repo.categories.get(category_id)
    if category is None or category.parent_id is None:
        return None
    if category_id in await repo.categories.selected_ids(user_id):
        await repo.categories.detach(user_id, [category_id])
    else:
        await repo.categories.attach(user_id, [category_id])
    return category


async def set_all_children(repo: RequestRepo, user_id: int, parent_id: int, selected: bool) -> None:
    child_ids = [child.id for child in await repo.categories.children(parent_id)]
    if selected:
        await repo.categories.attach(user_id, child_ids)
    else:
        await repo.categories.detach(user_id, child_ids)
