from datetime import UTC, datetime, timedelta
from html import escape
from math import ceil

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis

from config import Config
from tgbot.database.models import ChatKind, ChatStatus
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import AddChats
from tgbot.keyboards.admin import (
    chat_card_keyboard,
    chats_back_keyboard,
    chats_cancel_keyboard,
    chats_dead_keyboard,
    chats_list_keyboard,
    chats_menu_keyboard,
)
from tgbot.keyboards.callbacks import AdminAction, ChatAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.chats import ChatAddReport, add_chats, delete_chats
from tgbot.services.worker_commands import WorkerAction, is_worker_alive, send_worker_command
from tgbot.utils import emoji
from tgbot.utils.chat_links import parse_chat_links
from tgbot.utils.formatting import format_datetime, mask_phone
from tgbot.utils.messages import edit_or_send
from tgbot.utils.statuses import ACCOUNT_CHAT_STATUS_TITLES, chat_status_emoji, chat_status_label

router = Router(name="admin_chats")

PAGE_SIZE = 10
DEAD_AFTER = timedelta(days=7)
MAX_CHATS_FILE_SIZE = 1024 * 1024
INVALID_PREVIEW = 5

ADD_PROMPT = (
    f"<b>{emoji.SEND} Добавление чатов</b>\n\n"
    "Отправьте ссылки текстом или .txt файлом, через пробел, запятую или с новой строки:\n\n"
    "<code>@freelance_chat</code>\n"
    "<code>https://t.me/freelance_chat</code>\n"
    "<code>https://t.me/+AbCdEf123456</code> — приватный инвайт\n"
    "<code>https://t.me/addlist/slug</code> — папка, разберу на чаты\n\n"
    "Аккаунты вступают по очереди: пауза 1–3 минуты, не больше 25 вступлений в сутки на аккаунт."
)


async def build_menu(repo: RequestRepo, redis: Redis) -> tuple[str, bool]:
    counts = await repo.chats.count_by_status()
    dead = await repo.chats.dead(datetime.now(UTC) - DEAD_AFTER)
    worker_text = "" if await is_worker_alive(redis) else (
        f"\n\n{emoji.CROSS} Воркер не запущен — вступать в чаты и слушать их некому."
    )
    text = (
        f"<b>{emoji.PEOPLE} Чаты</b>\n\n"
        f"Всего: <b>{sum(counts.values())}</b>\n"
        f"{emoji.CHECK} Слушаем: <b>{counts.get(ChatStatus.ACTIVE, 0)}</b>\n"
        f"{emoji.LOADING} Ждут вступления: <b>{counts.get(ChatStatus.PENDING, 0)}</b>\n"
        f"{emoji.CLOCK} Заявка отправлена: <b>{counts.get(ChatStatus.REQUESTED, 0)}</b>\n"
        f"{emoji.CROSS} Не удалось вступить: <b>{counts.get(ChatStatus.FAILED, 0)}</b>\n"
        f"{emoji.FILE} Папок разобрано: <b>{counts.get(ChatStatus.EXPANDED, 0)}</b>\n"
        f"{emoji.TRASH} Мёртвых (тишина 7 дней или ошибка): <b>{len(dead)}</b>"
        f"{worker_text}"
    )
    return text, bool(dead)


@router.callback_query(AdminAction.filter(F.section == "chats"))
@router.callback_query(ChatAction.filter(F.action == "menu"))
async def callback_chats_menu(callback: CallbackQuery, repo: RequestRepo, redis: Redis, state: FSMContext) -> None:
    await state.clear()
    text, has_dead = await build_menu(repo, redis)
    await edit_or_send(callback, text, chats_menu_keyboard(has_dead))
    await callback.answer()


@router.callback_query(ChatAction.filter(F.action == "add"))
async def callback_add_chats(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(AddChats.waiting_for_chats)
    await edit_or_send(callback, ADD_PROMPT, chats_cancel_keyboard())
    await callback.answer()


def format_add_report(report: ChatAddReport, worker_alive: bool) -> str:
    lines = [
        f"<b>{emoji.CHECK} Чаты добавлены</b>\n",
        f"Чатов: <b>{report.added}</b>",
        f"Папок: <b>{report.folders}</b>",
        f"Дубли: <b>{report.duplicates}</b>",
    ]
    if report.invalid_lines:
        preview = "\n".join(escape(line[:80]) for line in report.invalid_lines[:INVALID_PREVIEW])
        lines.append(f"{emoji.INFO} Не распознано: <b>{len(report.invalid_lines)}</b>\n<code>{preview}</code>")
    if report.added or report.folders:
        lines.append(
            "\nАккаунты начнут вступать в течение минуты."
            if worker_alive else f"\n{emoji.CROSS} Воркер не запущен — вступление начнётся после его старта."
        )
    return "\n".join(lines)


@router.message(AddChats.waiting_for_chats, F.document)
@router.message(AddChats.waiting_for_chats, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_chats_input(message: Message, bot: Bot, state: FSMContext, repo: RequestRepo, redis: Redis) -> None:
    text = message.text or ""
    if message.document is not None:
        if message.document.file_size and message.document.file_size > MAX_CHATS_FILE_SIZE:
            await message.answer(f"{emoji.CROSS} Файл больше 1 МБ.", reply_markup=chats_cancel_keyboard())
            return
        buffer = await bot.download(message.document)
        text = buffer.read().decode("utf-8", errors="ignore") if buffer else ""

    parsed = parse_chat_links(text)
    if not parsed.links:
        await message.answer(
            f"{emoji.CROSS} Не нашёл ни одной ссылки на чат. Проверьте формат и отправьте ещё раз.",
            reply_markup=chats_cancel_keyboard(),
        )
        return

    report = await add_chats(repo, parsed)
    await repo.session.commit()
    await state.clear()
    await send_worker_command(redis, WorkerAction.REFRESH_CHATS)
    await message.answer(format_add_report(report, await is_worker_alive(redis)), reply_markup=chats_back_keyboard())


@router.message(AddChats.waiting_for_chats, ~F.text, ~F.document)
async def process_chats_invalid(message: Message) -> None:
    await message.answer(f"{emoji.INFO} Нужен текст или .txt файл.", reply_markup=chats_cancel_keyboard())


async def render_chats_list(callback: CallbackQuery, repo: RequestRepo, page: int) -> bool:
    total = await repo.chats.count()
    if total == 0:
        return False
    pages = ceil(total / PAGE_SIZE)
    page = min(page, pages - 1)
    chats = await repo.chats.page(page * PAGE_SIZE, PAGE_SIZE)
    text = f"<b>{emoji.PEOPLE} Чаты</b> · {total}\n\nНажмите на чат, чтобы открыть карточку."
    await edit_or_send(callback, text, chats_list_keyboard(chats, page, pages))
    return True


@router.callback_query(ChatAction.filter(F.action == "list"))
async def callback_chats_list(callback: CallbackQuery, callback_data: ChatAction, repo: RequestRepo) -> None:
    if not await render_chats_list(callback, repo, callback_data.page):
        await callback.answer("Чатов пока нет", show_alert=True)
        return
    await callback.answer()


@router.callback_query(ChatAction.filter(F.action == "open"))
async def callback_chat_card(callback: CallbackQuery, callback_data: ChatAction, repo: RequestRepo, config: Config) -> None:
    chat, links = await repo.chats.get_with_accounts(callback_data.chat_id)
    if chat is None:
        await callback.answer("Чат уже удалён", show_alert=True)
        return
    timezone = config.bot.timezone
    spam_share = f"{round(chat.spam_count * 100 / chat.messages_count)}%" if chat.messages_count else "—"
    lines = [
        f"<b>{emoji.PEOPLE} {escape(chat.display_name)}</b>\n",
        f"Тип: {'папка' if chat.kind == ChatKind.FOLDER else 'чат'}",
    ]
    if chat.link:
        lines.append(f"Ссылка: {escape(chat.link)}")
    if chat.tg_id:
        lines.append(f"ID: <code>{chat.tg_id}</code>")
    lines.append(f"{chat_status_emoji(chat.status)} Статус: <b>{chat_status_label(chat.status)}</b>")
    if chat.status_error:
        lines.append(f"<i>{escape(chat.status_error[:300])}</i>")
    if chat.kind == ChatKind.CHAT:
        last = format_datetime(chat.last_message_at, timezone) if chat.last_message_at else "не было"
        lines += [
            f"\n{emoji.EYE} Сообщений: <b>{chat.messages_count}</b>",
            f"{emoji.BOX} Заказов: <b>{chat.orders_count}</b>",
            f"{emoji.CROSS} Спама: <b>{chat.spam_count}</b> ({spam_share})",
            f"{emoji.CLOCK} Последнее сообщение: {last}",
        ]
    if links:
        accounts = [
            f"• {mask_phone(account.phone) if account.phone else escape(account.title)} — "
            f"{ACCOUNT_CHAT_STATUS_TITLES.get(link.status, link.status)}"
            + (f" ({escape(link.error[:80])})" if link.error else "")
            for link, account in links[:5]
        ]
        lines.append(f"\n{emoji.BOT} Аккаунты:\n" + "\n".join(accounts))
    lines.append(f"\n{emoji.CALENDAR} Добавлен: {format_datetime(chat.created_at, timezone)}")
    await edit_or_send(callback, "\n".join(lines), chat_card_keyboard(chat, callback_data.page))
    await callback.answer()


@router.callback_query(ChatAction.filter(F.action == "delete"))
async def callback_delete_chat(
    callback: CallbackQuery, callback_data: ChatAction, repo: RequestRepo, redis: Redis
) -> None:
    chat = await repo.chats.get(callback_data.chat_id)
    if chat is not None:
        await delete_chats(repo, redis, [chat])
    if not await render_chats_list(callback, repo, callback_data.page):
        text, has_dead = await build_menu(repo, redis)
        await edit_or_send(callback, text, chats_menu_keyboard(has_dead))
    await callback.answer("Чат удалён, аккаунт из него выйдет")


@router.callback_query(ChatAction.filter(F.action == "dead"))
async def callback_dead_chats(callback: CallbackQuery, repo: RequestRepo) -> None:
    dead = await repo.chats.dead(datetime.now(UTC) - DEAD_AFTER)
    if not dead:
        await callback.answer("Мёртвых чатов нет", show_alert=True)
        return
    preview = "\n".join(f"• {escape(chat.display_name[:50])}" for chat in dead[:15])
    more = f"\n…и ещё {len(dead) - 15}" if len(dead) > 15 else ""
    await edit_or_send(
        callback,
        f"{emoji.TRASH} <b>Мёртвые чаты: {len(dead)}</b>\n\n"
        f"Молчат больше 7 дней или в них не удалось вступить:\n{preview}{more}\n\n"
        "Удалить их? Аккаунты выйдут из этих чатов.",
        chats_dead_keyboard(),
    )
    await callback.answer()


@router.callback_query(ChatAction.filter(F.action == "dead_confirm"))
async def callback_dead_chats_confirm(callback: CallbackQuery, repo: RequestRepo, redis: Redis) -> None:
    deleted = await delete_chats(repo, redis, await repo.chats.dead(datetime.now(UTC) - DEAD_AFTER))
    text, has_dead = await build_menu(repo, redis)
    await edit_or_send(callback, f"{emoji.CHECK} Удалено чатов: <b>{deleted}</b>\n\n{text}", chats_menu_keyboard(has_dead))
    await callback.answer()
