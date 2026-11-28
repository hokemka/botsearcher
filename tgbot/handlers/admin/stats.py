from datetime import UTC, datetime, timedelta
from html import escape

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

from tgbot.database.models import AccountStatus, ChatStatus
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction
from tgbot.services.accounts import PROBLEM_STATUSES
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="admin_stats")

TOP_CHATS = 10


def stats_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Обновить", AdminAction(section="stats"), emoji=emoji.LOADING)],
        [back_button(AdminAction(section="home"))],
    ])


async def build_stats_text(repo: RequestRepo) -> str:
    now = datetime.now(UTC)
    day_ago, week_ago = now - timedelta(days=1), now - timedelta(days=7)
    accounts = await repo.accounts.count_by_status()
    chats = await repo.chats.count_by_status()
    messages, orders_in_chats, spam = await repo.chats.totals()
    top = await repo.chats.top(TOP_CHATS)

    lines = [
        f"<b>{emoji.STATS} Статистика</b>\n",
        f"<b>{emoji.PEOPLE} Пользователи</b>",
        f"Всего: <b>{await repo.users.count()}</b>",
        f"Новых за сутки / неделю: <b>{await repo.users.count(since=day_ago)}</b> / "
        f"<b>{await repo.users.count(since=week_ago)}</b>",
        f"Активных за сутки: <b>{await repo.users.count_active(day_ago)}</b>",
        f"Заблокировали бота: <b>{await repo.users.count_blocked()}</b> · забанены: <b>{await repo.users.count_banned()}</b>",
        f"\n<b>{emoji.BOX} Заказы</b>",
        f"Сообщений прочитано: <b>{messages}</b> · спама отсеяно: <b>{spam}</b>",
        f"Заказов найдено: <b>{await repo.orders.count()}</b> "
        f"(сутки: <b>{await repo.orders.count(since=day_ago)}</b>, неделя: <b>{await repo.orders.count(since=week_ago)}</b>)",
        f"Доставлено уведомлений: <b>{await repo.orders.count_deliveries()}</b> "
        f"(сутки: <b>{await repo.orders.count_deliveries(since=day_ago)}</b>)",
        f"Отмечено «не релевантно»: <b>{await repo.orders.count_irrelevant()}</b>",
        f"\n<b>{emoji.BOT} Аккаунты</b>",
        f"Работают: <b>{accounts.get(AccountStatus.ACTIVE, 0)}</b> · "
        f"с проблемами: <b>{sum(count for status, count in accounts.items() if status in PROBLEM_STATUSES)}</b> · "
        f"выключены: <b>{accounts.get(AccountStatus.DISABLED, 0)}</b>",
        f"\n<b>{emoji.FILE} Чаты</b>",
        f"Слушаем: <b>{chats.get(ChatStatus.ACTIVE, 0)}</b> · ждут вступления: <b>{chats.get(ChatStatus.PENDING, 0)}</b> · "
        f"ошибки: <b>{chats.get(ChatStatus.FAILED, 0)}</b>",
    ]
    if top:
        lines.append(f"\n<b>{emoji.GROWTH} Топ чатов по заказам</b>")
        for position, chat in enumerate(top, start=1):
            share = f", спам {round(chat.spam_count * 100 / chat.messages_count)}%" if chat.messages_count else ""
            lines.append(f"{position}. {escape(chat.display_name[:40])} — <b>{chat.orders_count}</b>{share}")
    if orders_in_chats == 0 and messages == 0:
        lines.append(f"\n{emoji.INFO} Данных пока нет: добавьте аккаунты и чаты.")
    return "\n".join(lines)


@router.callback_query(AdminAction.filter(F.section == "stats"))
async def callback_stats(callback: CallbackQuery, repo: RequestRepo) -> None:
    await edit_or_send(callback, await build_stats_text(repo), stats_keyboard())
    await callback.answer()
