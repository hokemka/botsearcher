from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from tgbot.database.models import User


def format_balance(value: Decimal) -> str:
    return f"{value:.2f}"


def build_users_export(
    rows: list[tuple[User, int, datetime | None]], timezone: ZoneInfo, generated_at: datetime
) -> bytes:
    lines = [
        f"Пользователи BotSearcher · выгрузка {generated_at.astimezone(timezone):%d.%m.%Y %H:%M}",
        f"Всего: {len(rows)}",
        "",
        "ID | Username | Имя | Регистрация | Заказов получено | Баланс | Подписка | Статус",
    ]
    for user, orders, pro_until in rows:
        subscription = f"Pro до {pro_until.astimezone(timezone):%d.%m.%Y}" if pro_until and pro_until > generated_at else "Free"
        status = "бан" if user.is_banned else "заблокировал бота" if user.blocked_bot else "активен"
        lines.append(" | ".join([
            str(user.id),
            f"@{user.username}" if user.username else "-",
            user.first_name.replace("|", "/"),
            user.created_at.astimezone(timezone).strftime("%d.%m.%Y %H:%M"),
            str(orders),
            format_balance(user.balance),
            subscription,
            status,
        ]))
    return "\n".join(lines).encode("utf-8")
