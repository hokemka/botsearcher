from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from tgbot.database.models import User


def format_balance(value: Decimal) -> str:
    return f"{value:.2f}"


def build_users_export(rows: list[tuple[User, int]], timezone: ZoneInfo, generated_at: datetime) -> bytes:
    lines = [
        f"Пользователи BotSearcher · выгрузка {generated_at.astimezone(timezone):%d.%m.%Y %H:%M}",
        f"Всего: {len(rows)}",
        "",
        "ID | Username | Имя | Регистрация | Заказов получено | Баланс | Статус",
    ]
    for user, orders in rows:
        status = "бан" if user.is_banned else "заблокировал бота" if user.blocked_bot else "активен"
        lines.append(" | ".join([
            str(user.id),
            f"@{user.username}" if user.username else "-",
            user.first_name.replace("|", "/"),
            user.created_at.astimezone(timezone).strftime("%d.%m.%Y %H:%M"),
            str(orders),
            format_balance(user.balance),
            status,
        ]))
    return "\n".join(lines).encode("utf-8")
