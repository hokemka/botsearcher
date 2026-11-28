from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.repositories.categories import CategoryRepo
from tgbot.database.repositories.settings import SettingRepo
from tgbot.database.repositories.users import ProfileRepo, UserRepo


@dataclass(slots=True)
class RequestRepo:
    session: AsyncSession
    users: UserRepo = field(init=False)
    profiles: ProfileRepo = field(init=False)
    categories: CategoryRepo = field(init=False)
    settings: SettingRepo = field(init=False)

    def __post_init__(self) -> None:
        self.users = UserRepo(self.session)
        self.profiles = ProfileRepo(self.session)
        self.categories = CategoryRepo(self.session)
        self.settings = SettingRepo(self.session)


__all__ = ("CategoryRepo", "ProfileRepo", "RequestRepo", "SettingRepo", "UserRepo")
