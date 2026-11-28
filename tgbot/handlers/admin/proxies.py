import logging
from html import escape
from math import ceil

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Document, InlineKeyboardMarkup, Message
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from config import Config
from tgbot.database.models import ProxyStatus
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import AddProxies
from tgbot.keyboards.admin import (
    proxies_cancel_keyboard,
    proxies_delete_dead_keyboard,
    proxies_list_keyboard,
    proxies_menu_keyboard,
    proxies_report_keyboard,
    proxy_card_keyboard,
)
from tgbot.keyboards.callbacks import AdminAction, ProxyAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.accounts import reload_accounts
from tgbot.services.proxies import (
    ACCOUNTS_PER_PROXY_KEY,
    ALLOW_DIRECT_KEY,
    MAX_ACCOUNTS_PER_PROXY,
    ProxyAddReport,
    ProxyCheckReport,
    add_and_check_proxies,
    check_stored_proxies,
    delete_proxies,
    get_accounts_per_proxy,
    is_direct_connection_allowed,
    resolve_default_type,
)
from tgbot.utils import emoji
from tgbot.utils.formatting import format_datetime, mask_phone
from tgbot.utils.messages import edit_or_send
from tgbot.utils.proxy_parser import parse_proxy_list
from tgbot.utils.statuses import proxy_status_emoji, proxy_status_label
from tgbot.utils.tasks import spawn

logger = logging.getLogger(__name__)

router = Router(name="admin_proxies")

PAGE_SIZE = 10
MAX_PROXY_FILE_SIZE = 2 * 1024 * 1024
INVALID_LINES_PREVIEW = 5

ADD_PROMPT = (
    f"<b>{emoji.SEND} Добавление прокси</b>\n\n"
    "Отправьте прокси текстом (по одному на строку) или .txt файлом. Подходит любой формат:\n\n"
    "<code>socks5://user:pass@1.2.3.4:1080</code>\n"
    "<code>user:pass@1.2.3.4:1080</code>\n"
    "<code>1.2.3.4:1080@user:pass</code>\n"
    "<code>1.2.3.4:1080:user:pass</code>\n"
    "<code>user:pass:1.2.3.4:1080</code>\n"
    "<code>1.2.3.4 1080 user pass</code>\n"
    "<code>tg://proxy?server=…&amp;port=…&amp;secret=…</code>\n\n"
    "Если тип не указан, определю сам: сначала SOCKS5, потом HTTP."
)


async def build_menu(repo: RequestRepo) -> tuple[str, InlineKeyboardMarkup]:
    counts = await repo.proxies.count_by_status()
    accounts_per_proxy = await get_accounts_per_proxy(repo)
    free = await repo.proxies.count_free(accounts_per_proxy)
    direct_allowed = await is_direct_connection_allowed(repo)
    dead = counts.get(ProxyStatus.DEAD, 0)
    text = (
        f"<b>{emoji.LINK} Прокси</b>\n\n"
        f"Всего: <b>{sum(counts.values())}</b>\n"
        f"{emoji.CHECK} Работают: <b>{counts.get(ProxyStatus.ALIVE, 0)}</b>\n"
        f"{emoji.CROSS} Не отвечают: <b>{dead}</b>\n"
        f"{emoji.LOADING} Не проверены: <b>{counts.get(ProxyStatus.UNCHECKED, 0)}</b>\n"
        f"{emoji.BOX} Свободных: <b>{free}</b>\n\n"
        f"Аккаунтов на один прокси: <b>{accounts_per_proxy}</b>\n"
        f"Подключение без прокси: <b>{'разрешено' if direct_allowed else 'запрещено'}</b>"
    )
    return text, proxies_menu_keyboard(direct_allowed, accounts_per_proxy, has_dead=dead > 0)


def format_add_report(report: ProxyAddReport) -> str:
    lines = [
        f"<b>{emoji.CHECK} Прокси добавлены</b>\n",
        f"Добавлено: <b>{report.added}</b>",
        f"{emoji.CHECK} Работают: <b>{report.alive}</b>",
        f"{emoji.CROSS} Не отвечают: <b>{report.dead}</b>",
        f"{emoji.FILE} Дубли: <b>{report.duplicates}</b>",
    ]
    if report.invalid_lines:
        preview = "\n".join(escape(line[:80]) for line in report.invalid_lines[:INVALID_LINES_PREVIEW])
        more = len(report.invalid_lines) - INVALID_LINES_PREVIEW
        tail = f"\n…и ещё {more}" if more > 0 else ""
        lines.append(f"{emoji.INFO} Не распознано: <b>{len(report.invalid_lines)}</b>\n<code>{preview}</code>{tail}")
    return "\n".join(lines)


def format_check_report(report: ProxyCheckReport) -> str:
    return (
        f"<b>{emoji.LOADING} Проверка завершена</b>\n\n"
        f"Проверено: <b>{report.total}</b>\n"
        f"{emoji.CHECK} Работают: <b>{report.alive}</b>\n"
        f"{emoji.CROSS} Не отвечают: <b>{report.dead}</b>\n"
        f"Умерли с прошлой проверки: <b>{report.died}</b>\n"
        f"Ожили: <b>{report.revived}</b>"
    )


async def safe_edit(message: Message, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    try:
        await message.edit_text(text, reply_markup=reply_markup)
    except TelegramBadRequest as error:
        logger.debug("Cannot edit progress message: %s", error.message)
        await message.answer(text, reply_markup=reply_markup)


@router.callback_query(AdminAction.filter(F.section == "proxies"))
@router.callback_query(ProxyAction.filter(F.action == "menu"))
async def callback_proxies_menu(callback: CallbackQuery, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    text, keyboard = await build_menu(repo)
    await edit_or_send(callback, text, keyboard)
    await callback.answer()


@router.callback_query(ProxyAction.filter(F.action == "add"))
async def callback_add_proxies(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AddProxies.waiting_for_proxies)
    await edit_or_send(callback, ADD_PROMPT, proxies_cancel_keyboard())
    await callback.answer()


async def read_proxy_document(bot: Bot, document: Document) -> str | None:
    if document.file_size and document.file_size > MAX_PROXY_FILE_SIZE:
        return None
    buffer = await bot.download(document)
    if buffer is None:
        return None
    return buffer.read().decode("utf-8", errors="ignore")


async def run_add_proxies(
    sessionmaker: async_sessionmaker[AsyncSession],
    progress: Message,
    text: str,
    default_type_raw: str,
) -> None:
    parsed = parse_proxy_list(text)
    try:
        report = await add_and_check_proxies(sessionmaker, parsed, resolve_default_type(default_type_raw))
    except Exception:
        logger.exception("Adding proxies failed")
        await safe_edit(progress, f"{emoji.CROSS} Не получилось добавить прокси, подробности в логах.",
                        proxies_report_keyboard(has_dead=False))
        return
    await safe_edit(progress, format_add_report(report), proxies_report_keyboard(has_dead=report.dead > 0))


@router.message(AddProxies.waiting_for_proxies, F.document)
@router.message(AddProxies.waiting_for_proxies, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_proxies_input(
    message: Message,
    bot: Bot,
    state: FSMContext,
    config: Config,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    text = message.text
    if message.document is not None:
        text = await read_proxy_document(bot, message.document)
        if text is None:
            await message.answer(f"{emoji.CROSS} Файл больше 2 МБ, разбейте на части.", reply_markup=proxies_cancel_keyboard())
            return

    parsed = parse_proxy_list(text or "")
    if not parsed.proxies:
        await message.answer(
            f"{emoji.CROSS} Не нашёл ни одного прокси. Проверьте формат и отправьте ещё раз.",
            reply_markup=proxies_cancel_keyboard(),
        )
        return

    await state.clear()
    progress = await message.answer(
        f"{emoji.LOADING} Распознал <b>{len(parsed.proxies)}</b> прокси, проверяю. Это займёт до минуты."
    )
    spawn(
        run_add_proxies(sessionmaker, progress, text or "", config.telethon.default_proxy_type),
        name="add-proxies",
    )


@router.message(AddProxies.waiting_for_proxies, ~F.text, ~F.document)
async def process_proxies_invalid(message: Message) -> None:
    await message.answer(f"{emoji.INFO} Нужен текст или .txt файл.", reply_markup=proxies_cancel_keyboard())


async def render_proxies_list(callback: CallbackQuery, repo: RequestRepo, page: int) -> bool:
    total = await repo.proxies.count()
    if total == 0:
        return False
    pages = ceil(total / PAGE_SIZE)
    page = min(page, pages - 1)
    proxies = await repo.proxies.page(page * PAGE_SIZE, PAGE_SIZE)
    loads = await repo.proxies.accounts_count([proxy.id for proxy in proxies])
    text = f"<b>{emoji.LINK} Прокси</b> · {total}\n\nНажмите на прокси, чтобы открыть карточку."
    await edit_or_send(callback, text, proxies_list_keyboard(proxies, loads, page, pages))
    return True


@router.callback_query(ProxyAction.filter(F.action == "list"))
async def callback_proxies_list(callback: CallbackQuery, callback_data: ProxyAction, repo: RequestRepo) -> None:
    if not await render_proxies_list(callback, repo, callback_data.page):
        await callback.answer("Прокси пока нет", show_alert=True)
        return
    await callback.answer()


async def build_proxy_card(repo: RequestRepo, proxy_id: int, config: Config) -> str | None:
    proxy = await repo.proxies.get(proxy_id)
    if proxy is None:
        return None
    accounts = await repo.accounts.by_proxy(proxy.id)
    auth = f"<code>{escape(proxy.username)}</code>" if proxy.username else "нет"
    ping = f"{proxy.ping_ms} мс" if proxy.ping_ms is not None else "—"
    checked = format_datetime(proxy.last_check_at, config.bot.timezone) if proxy.last_check_at else "не проверялся"
    accounts_text = ", ".join(mask_phone(account.phone) if account.phone else account.title for account in accounts)
    lines = [
        f"<b>{emoji.LINK} Прокси #{proxy.id}</b>\n",
        f"Тип: <b>{proxy.type}</b>",
        f"Адрес: <code>{escape(proxy.address)}</code>",
        f"Авторизация: {auth}",
        f"{proxy_status_emoji(proxy.status)} Статус: <b>{proxy_status_label(proxy.status)}</b>",
        f"Пинг до Telegram: <b>{ping}</b>",
        f"Внешний IP: <code>{escape(proxy.exit_ip)}</code>" if proxy.exit_ip else "Внешний IP: —",
        f"Последняя проверка: {checked}",
        f"Неудачных проверок подряд: {proxy.fails}",
        f"\n{emoji.BOT} Аккаунты: {accounts_text or 'не привязаны'}",
    ]
    return "\n".join(lines)


@router.callback_query(ProxyAction.filter(F.action == "open"))
async def callback_proxy_card(
    callback: CallbackQuery, callback_data: ProxyAction, repo: RequestRepo, config: Config
) -> None:
    text = await build_proxy_card(repo, callback_data.proxy_id, config)
    if text is None:
        await callback.answer("Прокси уже удалён", show_alert=True)
        return
    await edit_or_send(callback, text, proxy_card_keyboard(callback_data.proxy_id, callback_data.page))
    await callback.answer()


@router.callback_query(ProxyAction.filter(F.action == "check"))
async def callback_check_proxy(
    callback: CallbackQuery,
    callback_data: ProxyAction,
    repo: RequestRepo,
    config: Config,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    await callback.answer("Проверяю…")
    report = await check_stored_proxies(sessionmaker, [callback_data.proxy_id])
    if report.total == 0:
        await edit_or_send(callback, f"{emoji.CROSS} Прокси уже удалён.", proxies_report_keyboard(has_dead=False))
        return
    repo.session.expire_all()
    text = await build_proxy_card(repo, callback_data.proxy_id, config)
    await edit_or_send(callback, text or "", proxy_card_keyboard(callback_data.proxy_id, callback_data.page))


@router.callback_query(ProxyAction.filter(F.action == "delete"))
async def callback_delete_proxy(
    callback: CallbackQuery, callback_data: ProxyAction, repo: RequestRepo, redis: Redis
) -> None:
    affected = await delete_proxies(repo, [callback_data.proxy_id])
    await repo.session.commit()
    await reload_accounts(redis, affected)
    if not await render_proxies_list(callback, repo, callback_data.page):
        text, keyboard = await build_menu(repo)
        await edit_or_send(callback, text, keyboard)
    note = f" Аккаунтов на нём было: {len(affected)}, им выдам другие." if affected else ""
    await callback.answer(f"Прокси удалён.{note}", show_alert=bool(affected))


@router.callback_query(ProxyAction.filter(F.action == "check_all"))
async def callback_check_all_proxies(
    callback: CallbackQuery, repo: RequestRepo, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    total = await repo.proxies.count()
    if total == 0:
        await callback.answer("Прокси пока нет", show_alert=True)
        return
    await callback.answer()
    await edit_or_send(callback, f"{emoji.LOADING} Проверяю <b>{total}</b> прокси…")
    if isinstance(callback.message, Message):
        spawn(run_check_all(sessionmaker, callback.message), name="check-proxies")


async def run_check_all(sessionmaker: async_sessionmaker[AsyncSession], progress: Message) -> None:
    try:
        report = await check_stored_proxies(sessionmaker)
    except Exception:
        logger.exception("Checking proxies failed")
        await safe_edit(progress, f"{emoji.CROSS} Проверка упала, подробности в логах.",
                        proxies_report_keyboard(has_dead=False))
        return
    await safe_edit(progress, format_check_report(report), proxies_report_keyboard(has_dead=report.dead > 0))


@router.callback_query(ProxyAction.filter(F.action == "delete_dead"))
async def callback_delete_dead(callback: CallbackQuery, repo: RequestRepo) -> None:
    dead_ids = await repo.proxies.dead_ids()
    if not dead_ids:
        await callback.answer("Битых прокси нет", show_alert=True)
        return
    await edit_or_send(
        callback,
        f"{emoji.TRASH} Удалить <b>{len(dead_ids)}</b> неотвечающих прокси? "
        "Аккаунтам на них выдам свободные.",
        proxies_delete_dead_keyboard(),
    )
    await callback.answer()


@router.callback_query(ProxyAction.filter(F.action == "delete_dead_confirm"))
async def callback_delete_dead_confirm(callback: CallbackQuery, repo: RequestRepo, redis: Redis) -> None:
    dead_ids = await repo.proxies.dead_ids()
    affected = await delete_proxies(repo, dead_ids)
    await repo.session.commit()
    await reload_accounts(redis, affected)
    text, keyboard = await build_menu(repo)
    await edit_or_send(callback, f"{emoji.CHECK} Удалено прокси: <b>{len(dead_ids)}</b>\n\n{text}", keyboard)
    await callback.answer()


@router.callback_query(ProxyAction.filter(F.action == "toggle_direct"))
async def callback_toggle_direct(callback: CallbackQuery, repo: RequestRepo) -> None:
    allowed = not await is_direct_connection_allowed(repo)
    await repo.settings.set(ALLOW_DIRECT_KEY, allowed)
    text, keyboard = await build_menu(repo)
    await edit_or_send(callback, text, keyboard)
    await callback.answer(
        "Аккаунты без свободного прокси будут подключаться напрямую" if allowed
        else "Без прокси аккаунты подключаться не будут"
    )


@router.callback_query(ProxyAction.filter(F.action == "per_proxy"))
async def callback_cycle_accounts_per_proxy(callback: CallbackQuery, repo: RequestRepo) -> None:
    current = await get_accounts_per_proxy(repo)
    await repo.settings.set(ACCOUNTS_PER_PROXY_KEY, current % MAX_ACCOUNTS_PER_PROXY + 1)
    text, keyboard = await build_menu(repo)
    await edit_or_send(callback, text, keyboard)
    await callback.answer()
