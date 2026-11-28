from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from tgbot.database.repositories.accounts import AccountRepo
from tgbot.database.repositories.ai import AiUsageRepo
from tgbot.database.repositories.billing import PaymentRepo, SubscriptionRepo, TariffRepo
from tgbot.database.repositories.categories import CategoryRepo
from tgbot.database.repositories.chats import ChatRepo
from tgbot.database.repositories.orders import OrderRepo
from tgbot.database.repositories.proxies import ProxyRepo
from tgbot.database.repositories.settings import SettingRepo
from tgbot.database.repositories.users import ProfileRepo, UserRepo


@dataclass(slots=True)
class RequestRepo:
    session: AsyncSession
    users: UserRepo = field(init=False)
    profiles: ProfileRepo = field(init=False)
    categories: CategoryRepo = field(init=False)
    settings: SettingRepo = field(init=False)
    proxies: ProxyRepo = field(init=False)
    accounts: AccountRepo = field(init=False)
    chats: ChatRepo = field(init=False)
    orders: OrderRepo = field(init=False)
    ai_usage: AiUsageRepo = field(init=False)
    tariffs: TariffRepo = field(init=False)
    subscriptions: SubscriptionRepo = field(init=False)
    payments: PaymentRepo = field(init=False)

    def __post_init__(self) -> None:
        self.users = UserRepo(self.session)
        self.profiles = ProfileRepo(self.session)
        self.categories = CategoryRepo(self.session)
        self.settings = SettingRepo(self.session)
        self.proxies = ProxyRepo(self.session)
        self.accounts = AccountRepo(self.session)
        self.chats = ChatRepo(self.session)
        self.orders = OrderRepo(self.session)
        self.ai_usage = AiUsageRepo(self.session)
        self.tariffs = TariffRepo(self.session)
        self.subscriptions = SubscriptionRepo(self.session)
        self.payments = PaymentRepo(self.session)


__all__ = (
    "AccountRepo",
    "AiUsageRepo",
    "CategoryRepo",
    "ChatRepo",
    "OrderRepo",
    "PaymentRepo",
    "ProfileRepo",
    "ProxyRepo",
    "RequestRepo",
    "SettingRepo",
    "SubscriptionRepo",
    "TariffRepo",
    "UserRepo",
)
