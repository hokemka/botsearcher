from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


def format_duration(duration: timedelta) -> str:
    total_minutes = int(duration.total_seconds() // 60)
    if total_minutes < 1:
        return "меньше минуты"
    days, rest = divmod(total_minutes, 24 * 60)
    hours, minutes = divmod(rest, 60)
    if days:
        return f"{days}д {hours}ч"
    if hours:
        return f"{hours}ч {minutes}м"
    return f"{minutes}м"


def format_datetime(value: datetime, timezone: ZoneInfo) -> str:
    return value.astimezone(timezone).strftime("%d.%m.%Y %H:%M")


def format_time(value: datetime, timezone: ZoneInfo) -> str:
    local = value.astimezone(timezone)
    if local.date() == datetime.now(timezone).date():
        return local.strftime("%H:%M")
    return local.strftime("%d.%m %H:%M")


def mask_phone(phone: str | None) -> str:
    if not phone:
        return "без номера"
    if len(phone) < 7:
        return f"+{phone}"
    return f"+{phone[:4]}***{phone[-2:]}"


def plural(count: int, one: str, few: str, many: str) -> str:
    tail = count % 100
    if 11 <= tail <= 14:
        return many
    last = count % 10
    if last == 1:
        return one
    if 2 <= last <= 4:
        return few
    return many
