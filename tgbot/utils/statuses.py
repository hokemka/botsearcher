from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from tgbot.database.models import Account, AccountChatStatus, AccountStatus, ChatStatus, ProxyStatus
from tgbot.utils import emoji
from tgbot.utils.emoji import PremiumEmoji
from tgbot.utils.formatting import format_time

ACCOUNT_STATUS_VIEW: dict[str, tuple[PremiumEmoji, str]] = {
    AccountStatus.NEW: (emoji.LOADING, "подключается"),
    AccountStatus.ACTIVE: (emoji.CHECK, "работает"),
    AccountStatus.FLOOD: (emoji.CLOCK, "флудвейт"),
    AccountStatus.BANNED: (emoji.CROSS, "бан"),
    AccountStatus.REVOKED: (emoji.USER_CROSS, "сессия слетела"),
    AccountStatus.DUPLICATED: (emoji.USER_CROSS, "сессия в двух местах"),
    AccountStatus.FROZEN: (emoji.LOCK, "заморожен"),
    AccountStatus.OFFLINE: (emoji.LINK, "нет связи"),
    AccountStatus.DISABLED: (emoji.HIDDEN, "выключен"),
    AccountStatus.ERROR: (emoji.INFO, "ошибка"),
}

PROXY_STATUS_VIEW: dict[str, tuple[PremiumEmoji, str]] = {
    ProxyStatus.UNCHECKED: (emoji.LOADING, "не проверен"),
    ProxyStatus.ALIVE: (emoji.CHECK, "работает"),
    ProxyStatus.DEAD: (emoji.CROSS, "не отвечает"),
}

ACCOUNT_STATUS_REASONS: dict[str, str] = {
    AccountStatus.BANNED: "аккаунт заблокирован Telegram",
    AccountStatus.REVOKED: "сессия завершена с другого устройства или удалена",
    AccountStatus.DUPLICATED: "сессию запустили в двух местах одновременно, Telegram её сбросил",
    AccountStatus.FROZEN: "Telegram заморозил аккаунт, он только читает",
    AccountStatus.OFFLINE: "нет связи с Telegram (прокси или сеть)",
    AccountStatus.ERROR: "непредвиденная ошибка",
    AccountStatus.FLOOD: "флудвейт",
}


def account_status_emoji(status: str) -> PremiumEmoji:
    return ACCOUNT_STATUS_VIEW.get(status, (emoji.INFO, status))[0]


def account_status_label(account: Account, timezone: ZoneInfo) -> str:
    title = ACCOUNT_STATUS_VIEW.get(account.status, (emoji.INFO, account.status))[1]
    if account.status == AccountStatus.FLOOD and account.status_until and account.status_until > datetime.now(UTC):
        return f"{title} до {format_time(account.status_until, timezone)}"
    return title


def proxy_status_emoji(status: str) -> PremiumEmoji:
    return PROXY_STATUS_VIEW.get(status, (emoji.INFO, status))[0]


def proxy_status_label(status: str) -> str:
    return PROXY_STATUS_VIEW.get(status, (emoji.INFO, status))[1]


def account_status_title(status: str) -> str:
    return ACCOUNT_STATUS_VIEW.get(status, (emoji.INFO, status))[1]


CHAT_STATUS_VIEW: dict[str, tuple[PremiumEmoji, str]] = {
    ChatStatus.PENDING: (emoji.LOADING, "ждёт вступления"),
    ChatStatus.ACTIVE: (emoji.CHECK, "слушаем"),
    ChatStatus.REQUESTED: (emoji.CLOCK, "заявка отправлена"),
    ChatStatus.EXPANDED: (emoji.FILE, "папка разобрана"),
    ChatStatus.FAILED: (emoji.CROSS, "не удалось вступить"),
}

ACCOUNT_CHAT_STATUS_TITLES: dict[str, str] = {
    AccountChatStatus.QUEUED: "в очереди",
    AccountChatStatus.JOINED: "вступил",
    AccountChatStatus.REQUESTED: "ждёт одобрения",
    AccountChatStatus.FAILED: "не вышло",
}


def chat_status_emoji(status: str) -> PremiumEmoji:
    return CHAT_STATUS_VIEW.get(status, (emoji.INFO, status))[0]


def chat_status_label(status: str) -> str:
    return CHAT_STATUS_VIEW.get(status, (emoji.INFO, status))[1]
