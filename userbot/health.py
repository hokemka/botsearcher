import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from aiogram import Bot
from python_socks import ProxyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telethon import errors
from telethon.tl.types import User as TelethonUser

from config import Config
from tgbot.database.models import Account, AccountStatus
from tgbot.database.repositories import RequestRepo
from tgbot.services.accounts import FATAL_STATUSES
from tgbot.services.notifications import notify_admins
from tgbot.utils import emoji
from tgbot.utils.formatting import format_duration, format_time, mask_phone
from tgbot.utils.statuses import ACCOUNT_STATUS_REASONS
from userbot.auth import normalize_phone

logger = logging.getLogger(__name__)

HEALTH_CHECK_INTERVAL = 300
RECOVERABLE_STATUSES = frozenset({AccountStatus.FLOOD, AccountStatus.OFFLINE, AccountStatus.ERROR})
QUIET_STATUSES = frozenset({AccountStatus.NEW, AccountStatus.DISABLED})

BANNED_ERRORS = (errors.UserDeactivatedBanError, errors.UserDeactivatedError, errors.PhoneNumberBannedError)
REVOKED_ERRORS = (
    errors.AuthKeyUnregisteredError,
    errors.SessionRevokedError,
    errors.SessionExpiredError,
    errors.UnauthorizedError,
)
NETWORK_ERRORS = (ConnectionError, OSError, TimeoutError, ProxyError)


@dataclass(frozen=True, slots=True)
class StatusChange:
    status: AccountStatus
    error: str | None = None
    details: str | None = None
    until: datetime | None = None


ACTIVE = StatusChange(AccountStatus.ACTIVE)


def describe_error(error: BaseException) -> str:
    message = str(error).strip()
    return f"{type(error).__name__}: {message}"[:500] if message else type(error).__name__


def classify_error(error: BaseException) -> StatusChange:
    name = type(error).__name__
    if isinstance(error, errors.FloodWaitError):
        until = datetime.now(UTC) + timedelta(seconds=error.seconds)
        return StatusChange(AccountStatus.FLOOD, name, f"{error.seconds} сек", until)
    if isinstance(error, errors.FrozenMethodInvalidError):
        return StatusChange(AccountStatus.FROZEN, name)
    if isinstance(error, BANNED_ERRORS):
        return StatusChange(AccountStatus.BANNED, name)
    if isinstance(error, errors.AuthKeyDuplicatedError):
        return StatusChange(AccountStatus.DUPLICATED, name)
    if isinstance(error, REVOKED_ERRORS):
        return StatusChange(AccountStatus.REVOKED, name)
    if isinstance(error, NETWORK_ERRORS):
        return StatusChange(AccountStatus.OFFLINE, name, describe_error(error))
    return StatusChange(AccountStatus.ERROR, name, describe_error(error))


def not_authorized_change() -> StatusChange:
    return StatusChange(AccountStatus.REVOKED, "NotAuthorized", "сессия не авторизована")


class StatusRecorder:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], bot: Bot, config: Config) -> None:
        self.sessionmaker = sessionmaker
        self.bot = bot
        self.config = config

    async def record(self, account_id: int, change: StatusChange) -> None:
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            account = await repo.accounts.get_for_update(account_id)
            if account is None:
                return
            now = datetime.now(UTC)
            old_status = account.status
            uptime = now - account.started_at if old_status == AccountStatus.ACTIVE and account.started_at else None

            account.last_check_at = now
            account.status_error = change.details or change.error
            account.status_until = change.until
            if old_status != change.status:
                if change.status == AccountStatus.ACTIVE:
                    account.started_at = now
                account.status = change.status
                await repo.accounts.add_event(account_id, old_status, change.status, change.error, change.details)
            await session.commit()
            alert = self.build_alert(account, old_status, change, uptime) if old_status != change.status else None

        if alert:
            await notify_admins(self.bot, self.config.bot.admin_ids, alert)

    async def update_identity(self, account_id: int, me: TelethonUser) -> int | None:
        async with self.sessionmaker() as session:
            repo = RequestRepo(session)
            duplicate = await repo.accounts.get_by_tg_id(me.id)
            if duplicate is not None and duplicate.id != account_id:
                return duplicate.id
            account = await repo.accounts.get_for_update(account_id)
            if account is None:
                return None
            phone = normalize_phone(me.phone)
            if phone and phone != account.phone:
                owner = await repo.accounts.get_by_phone(phone)
                if owner is None or owner.id == account_id:
                    account.phone = phone
            account.tg_id = me.id
            account.username = me.username
            account.first_name = me.first_name
            await session.commit()
        return None

    async def disable_duplicate(self, account_id: int, original_id: int) -> None:
        async with self.sessionmaker() as session:
            account = await RequestRepo(session).accounts.get_for_update(account_id)
            if account is not None:
                account.is_enabled = False
                await session.commit()
        await self.record(account_id, StatusChange(
            AccountStatus.ERROR,
            "DuplicateAccount",
            f"этот же аккаунт уже добавлен под #{original_id}, копия выключена",
        ))

    async def alert(self, text: str) -> None:
        await notify_admins(self.bot, self.config.bot.admin_ids, text)

    def build_alert(
        self,
        account: Account,
        old_status: str,
        change: StatusChange,
        uptime: timedelta | None,
    ) -> str | None:
        title = f"<b>{mask_phone(account.phone) if account.phone else account.title}</b>"
        timezone = self.config.bot.timezone
        reason = self.describe_reason(change)
        new_status = change.status

        if new_status == AccountStatus.DISABLED:
            return None
        if new_status == AccountStatus.ACTIVE:
            if old_status == AccountStatus.NEW:
                return f"{emoji.CHECK} Аккаунт {title} подключён и работает."
            if old_status in RECOVERABLE_STATUSES or old_status in FATAL_STATUSES:
                return f"{emoji.CHECK} Аккаунт {title} снова в строю."
            return None
        if old_status == AccountStatus.NEW:
            return f"{emoji.CROSS} Аккаунт {title} не подключился: {reason}."
        if old_status == AccountStatus.ACTIVE:
            happened_at = format_time(datetime.now(UTC), timezone)
            worked = f" Проработал {format_duration(uptime)}" if uptime else ""
            orders = f", нашёл {account.orders_found} заказов" if worked else ""
            return f"{emoji.BELL} Аккаунт {title} вылетел в {happened_at}: {reason}.{worked}{orders}."
        if old_status in RECOVERABLE_STATUSES and new_status in FATAL_STATUSES:
            return f"{emoji.CROSS} Аккаунт {title}: {reason}."
        return None

    def describe_reason(self, change: StatusChange) -> str:
        if change.status == AccountStatus.FLOOD and change.until:
            return f"флудвейт до {format_time(change.until, self.config.bot.timezone)}"
        reason = ACCOUNT_STATUS_REASONS.get(change.status, change.status)
        if change.status == AccountStatus.ERROR and change.details:
            return f"{reason} ({change.details})"
        return reason
