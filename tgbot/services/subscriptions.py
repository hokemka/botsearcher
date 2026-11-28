from datetime import UTC, datetime, timedelta

from tgbot.database.models import Subscription, SubscriptionSource, User
from tgbot.database.repositories import RequestRepo

TRIAL_DAYS = 3
FREE_DELAY = timedelta(minutes=15)
FREE_DAILY_ORDERS_KEY = "free_daily_orders"
DEFAULT_FREE_DAILY_ORDERS = 10
FREE_CATEGORIES_LIMIT = 1
CRYPTOBOT_ENABLED_KEY = "cryptobot_enabled"
STARS_SUBSCRIPTION_PERIOD = 2592000


async def get_pro_until(repo: RequestRepo, user_id: int) -> datetime | None:
    expires_at = await repo.subscriptions.expires_at(user_id)
    return expires_at if expires_at and expires_at > datetime.now(UTC) else None


async def is_pro(repo: RequestRepo, user_id: int) -> bool:
    return await get_pro_until(repo, user_id) is not None


async def get_free_daily_orders(repo: RequestRepo) -> int:
    value = await repo.settings.get(FREE_DAILY_ORDERS_KEY, DEFAULT_FREE_DAILY_ORDERS)
    return int(value) if str(value).isdigit() else DEFAULT_FREE_DAILY_ORDERS


async def extend_subscription(
    repo: RequestRepo,
    user_id: int,
    days: int,
    source: SubscriptionSource,
    tariff_id: int | None = None,
    payment_id: int | None = None,
    stars_charge_id: str | None = None,
    is_recurring: bool = False,
    expires_at: datetime | None = None,
) -> datetime:
    now = datetime.now(UTC)
    current = await repo.subscriptions.expires_at(user_id)
    starts_at = max(now, current) if current else now
    new_expires = expires_at if expires_at and expires_at > starts_at else starts_at + timedelta(days=days)
    await repo.subscriptions.add(Subscription(
        user_id=user_id,
        tariff_id=tariff_id,
        payment_id=payment_id,
        source=source.value,
        starts_at=starts_at,
        expires_at=new_expires,
        stars_charge_id=stars_charge_id,
        is_recurring=is_recurring,
    ))
    return new_expires


async def grant_trial(repo: RequestRepo, user: User) -> datetime | None:
    if user.trial_used:
        return None
    user.trial_used = True
    return await extend_subscription(repo, user.id, TRIAL_DAYS, SubscriptionSource.TRIAL)
