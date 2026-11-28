from datetime import UTC, datetime
from html import escape
from math import ceil

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery
from redis.asyncio import Redis

from config import Config
from tgbot.database.models import Account, AccountStatus
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.admin import (
    account_card_keyboard,
    account_delete_keyboard,
    account_events_keyboard,
    accounts_list_keyboard,
    accounts_menu_keyboard,
)
from tgbot.keyboards.callbacks import AccountAction, AdminAction
from tgbot.services.accounts import PROBLEM_STATUSES, delete_account, reassign_proxy, set_account_enabled
from tgbot.services.worker_commands import WorkerAction, is_worker_alive, send_worker_command
from tgbot.utils import emoji
from tgbot.utils.formatting import format_datetime, format_duration, format_time
from tgbot.utils.messages import edit_or_send
from tgbot.utils.statuses import (
    account_status_emoji,
    account_status_label,
    account_status_title,
    proxy_status_emoji,
)

router = Router(name="admin_accounts")

PAGE_SIZE = 10
EVENTS_LIMIT = 15


async def build_menu_text(repo: RequestRepo, redis: Redis) -> str:
    counts = await repo.accounts.count_by_status()
    total = sum(counts.values())
    problems = sum(count for status, count in counts.items() if status in PROBLEM_STATUSES)
    worker_text = (
        f"{emoji.CHECK} воркер работает" if await is_worker_alive(redis)
        else f"{emoji.CROSS} воркер не запущен — аккаунты не подключатся, пока не запустите <code>worker.py</code>"
    )
    return (
        f"<b>{emoji.BOT} Аккаунты</b>\n\n"
        f"Всего: <b>{total}</b>\n"
        f"{emoji.CHECK} Работают: <b>{counts.get(AccountStatus.ACTIVE, 0)}</b>\n"
        f"{emoji.LOADING} Подключаются: <b>{counts.get(AccountStatus.NEW, 0)}</b>\n"
        f"{emoji.CROSS} С проблемами: <b>{problems}</b>\n"
        f"{emoji.HIDDEN} Выключены: <b>{counts.get(AccountStatus.DISABLED, 0)}</b>\n\n"
        f"{worker_text}"
    )


@router.callback_query(AdminAction.filter(F.section == "accounts"))
@router.callback_query(AccountAction.filter(F.action == "menu"))
async def callback_accounts_menu(callback: CallbackQuery, repo: RequestRepo, redis: Redis, state: FSMContext) -> None:
    await state.clear()
    await edit_or_send(callback, await build_menu_text(repo, redis), accounts_menu_keyboard())
    await callback.answer()


async def render_accounts_list(callback: CallbackQuery, repo: RequestRepo, page: int) -> bool:
    total = await repo.accounts.count()
    if total == 0:
        return False
    pages = ceil(total / PAGE_SIZE)
    page = min(page, pages - 1)
    accounts = await repo.accounts.page(page * PAGE_SIZE, PAGE_SIZE)
    text = f"<b>{emoji.BOT} Аккаунты</b> · {total}\n\nНажмите на аккаунт, чтобы открыть карточку."
    await edit_or_send(callback, text, accounts_list_keyboard(accounts, page, pages))
    return True


@router.callback_query(AccountAction.filter(F.action == "list"))
async def callback_accounts_list(callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo) -> None:
    if not await render_accounts_list(callback, repo, callback_data.page):
        await callback.answer("Аккаунтов пока нет", show_alert=True)
        return
    await callback.answer()


def build_account_card(account: Account, config: Config) -> str:
    timezone = config.bot.timezone
    identity = [f"<code>{account.tg_id}</code>"] if account.tg_id else []
    if account.username:
        identity.append(f"@{escape(account.username)}")
    if account.first_name:
        identity.append(escape(account.first_name))

    if account.proxy is not None:
        proxy = account.proxy
        ping = f" · {proxy.ping_ms} мс" if proxy.ping_ms is not None else ""
        proxy_text = f"{proxy_status_emoji(proxy.status)} {proxy.type} <code>{escape(proxy.address)}</code>{ping}"
    else:
        proxy_text = "без прокси"

    lines = [
        f"<b>{emoji.BOT} Аккаунт #{account.id}</b>\n",
        f"Номер: <code>+{account.phone}</code>" if account.phone else "Номер: неизвестен",
        f"Telegram: {' · '.join(identity) if identity else 'ещё не подключался'}",
        f"\n{account_status_emoji(account.status)} Статус: <b>{account_status_label(account, timezone)}</b>",
    ]
    if account.status_error and account.status != AccountStatus.ACTIVE:
        lines.append(f"Причина: <i>{escape(account.status_error[:300])}</i>")
    if account.status == AccountStatus.ACTIVE and account.started_at:
        lines.append(f"Аптайм: {format_duration(datetime.now(UTC) - account.started_at)}")
    if not account.is_enabled:
        lines.append(f"{emoji.HIDDEN} Выключен вручную")
    lines += [
        f"\n{emoji.LINK} Прокси: {proxy_text}",
        f"{emoji.EYE} Прочитано сообщений: <b>{account.msgs_read}</b>",
        f"{emoji.BOX} Найдено заказов: <b>{account.orders_found}</b>",
        f"\n{emoji.SETTINGS} Устройство: {escape(account.device.get('device_model', '—'))} · "
        f"{escape(account.device.get('system_version', '—'))} · {escape(account.device.get('app_version', '—'))}",
        f"API ID: <code>{account.api_id}</code>",
        f"{emoji.CLOCK} Последняя проверка: "
        f"{format_time(account.last_check_at, timezone) if account.last_check_at else 'не было'}",
        f"{emoji.CALENDAR} Добавлен: {format_datetime(account.created_at, timezone)}",
    ]
    return "\n".join(lines)


async def show_account_card(callback: CallbackQuery, repo: RequestRepo, config: Config, account_id: int, page: int) -> bool:
    account = await repo.accounts.get(account_id)
    if account is None:
        return False
    await edit_or_send(callback, build_account_card(account, config), account_card_keyboard(account, page))
    return True


@router.callback_query(AccountAction.filter(F.action == "open"))
async def callback_account_card(
    callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo, config: Config
) -> None:
    if not await show_account_card(callback, repo, config, callback_data.account_id, callback_data.page):
        await callback.answer("Аккаунт уже удалён", show_alert=True)
        return
    await callback.answer()


@router.callback_query(AccountAction.filter(F.action == "toggle"))
async def callback_toggle_account(
    callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo, redis: Redis, config: Config
) -> None:
    account = await repo.accounts.get(callback_data.account_id)
    if account is None:
        await callback.answer("Аккаунт уже удалён", show_alert=True)
        return
    enabled = not account.is_enabled
    await set_account_enabled(repo, redis, account, enabled)
    await show_account_card(callback, repo, config, account.id, callback_data.page)
    await callback.answer("Включаю, воркер подключит через пару секунд" if enabled else "Аккаунт выключен")


@router.callback_query(AccountAction.filter(F.action == "reproxy"))
async def callback_reassign_proxy(
    callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo, redis: Redis, config: Config
) -> None:
    account = await repo.accounts.get(callback_data.account_id)
    if account is None:
        await callback.answer("Аккаунт уже удалён", show_alert=True)
        return
    if not await reassign_proxy(repo, redis, account):
        await callback.answer("Свободных живых прокси нет. Добавьте новые в разделе «Прокси».", show_alert=True)
        return
    await show_account_card(callback, repo, config, account.id, callback_data.page)
    await callback.answer("Прокси заменён, аккаунт переподключится")


@router.callback_query(AccountAction.filter(F.action == "events"))
async def callback_account_events(
    callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo, config: Config
) -> None:
    account = await repo.accounts.get(callback_data.account_id)
    if account is None:
        await callback.answer("Аккаунт уже удалён", show_alert=True)
        return
    events = await repo.accounts.events(account.id, EVENTS_LIMIT)
    lines = [f"<b>{emoji.FILE} Журнал аккаунта #{account.id}</b>\n"]
    for event in events:
        moment = format_datetime(event.at, config.bot.timezone)
        if event.old_status == event.new_status:
            lines.append(f"{emoji.SEND} {moment} · добавлен")
        else:
            lines.append(
                f"{account_status_emoji(event.new_status)} {moment} · "
                f"{account_status_title(event.old_status)} → <b>{account_status_title(event.new_status)}</b>"
            )
        note = event.details or event.error
        if note:
            lines.append(f"<i>{escape(note[:200])}</i>")
    if not events:
        lines.append("Событий пока нет.")
    await edit_or_send(callback, "\n".join(lines), account_events_keyboard(account.id, callback_data.page))
    await callback.answer()


@router.callback_query(AccountAction.filter(F.action == "delete"))
async def callback_delete_account(callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo) -> None:
    account = await repo.accounts.get(callback_data.account_id)
    if account is None:
        await callback.answer("Аккаунт уже удалён", show_alert=True)
        return
    await edit_or_send(
        callback,
        f"{emoji.TRASH} Удалить аккаунт <b>{escape(account.title)}</b>?\n\n"
        "Файл сессии тоже удалится, вернуть его можно будет только повторным импортом.",
        account_delete_keyboard(account.id, callback_data.page),
    )
    await callback.answer()


@router.callback_query(AccountAction.filter(F.action == "delete_confirm"))
async def callback_delete_account_confirm(
    callback: CallbackQuery, callback_data: AccountAction, repo: RequestRepo, redis: Redis, config: Config
) -> None:
    account = await repo.accounts.get(callback_data.account_id)
    if account is not None:
        await delete_account(repo, redis, account, config.telethon.sessions_dir)
    if not await render_accounts_list(callback, repo, callback_data.page):
        await edit_or_send(callback, await build_menu_text(repo, redis), accounts_menu_keyboard())
    await callback.answer("Аккаунт удалён")


@router.callback_query(AccountAction.filter(F.action == "check_all"))
async def callback_check_all_accounts(callback: CallbackQuery, redis: Redis) -> None:
    if not await is_worker_alive(redis):
        await callback.answer("Воркер не запущен", show_alert=True)
        return
    await send_worker_command(redis, WorkerAction.CHECK)
    await callback.answer("Запустил проверку. Если что-то упало — придёт алерт.", show_alert=True)
