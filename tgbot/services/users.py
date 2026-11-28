from datetime import UTC, datetime, timedelta

from aiogram.types import User as TelegramUser

from tgbot.database.models import User
from tgbot.database.repositories import RequestRepo
from tgbot.services.subscriptions import grant_trial

LAST_SEEN_UPDATE_INTERVAL = timedelta(minutes=10)


async def sync_user(repo: RequestRepo, telegram_user: TelegramUser) -> tuple[User, bool]:
    user = await repo.users.get(telegram_user.id)
    if user is None:
        user = await repo.users.create(telegram_user.id, telegram_user.username, telegram_user.first_name)
        await grant_trial(repo, user)
        return user, True

    now = datetime.now(UTC)
    if user.username != telegram_user.username:
        user.username = telegram_user.username
    if user.first_name != telegram_user.first_name:
        user.first_name = telegram_user.first_name
    if user.blocked_bot:
        user.blocked_bot = False
    if now - user.last_seen_at > LAST_SEEN_UPDATE_INTERVAL:
        user.last_seen_at = now
    return user, False
