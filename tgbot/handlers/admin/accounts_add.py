import logging
import re
import shutil
import zipfile
from html import escape
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from redis.asyncio import Redis

from config import Config
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.admin import ImportAccounts, LoginAccount
from tgbot.keyboards.admin import (
    accounts_add_keyboard,
    accounts_back_keyboard,
    accounts_import_keyboard,
    login_cancel_keyboard,
)
from tgbot.keyboards.callbacks import AccountAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.accounts import (
    ImportReport,
    NoFreeProxyError,
    import_sessions,
    register_logged_in_account,
    reserve_login_proxy,
)
from tgbot.services.worker_commands import WorkerAction, is_worker_alive, send_worker_command, send_worker_commands
from tgbot.utils import emoji
from tgbot.utils.formatting import mask_phone
from tgbot.utils.messages import edit_or_send
from userbot.auth import (
    IMPORT_SUFFIXES,
    ZIP_SUFFIX,
    LoginError,
    LoginManager,
    LoginResult,
    SessionImportError,
    collect_session_candidates,
    extract_zip,
    normalize_phone,
    safe_file_name,
    unique_path,
)
from userbot.proxy_check import parsed_from_model

logger = logging.getLogger(__name__)

router = Router(name="admin_accounts_add")

MAX_UPLOAD_SIZE = 20 * 1024 * 1024
REPORT_PREVIEW = 10
CODE_LENGTHS = range(5, 7)

ADD_TEXT = (
    f"<b>{emoji.SEND} Добавление аккаунтов</b>\n\n"
    f"{emoji.CLIP} <b>Файлы</b> — .session + .json от продавца (можно пачкой или одним .zip). "
    "Сессии Pyrogram конвертирую сам.\n"
    f"{emoji.WRITE} <b>По номеру</b> — вход через код из Telegram и пароль 2FA."
)

FILES_PROMPT = (
    f"<b>{emoji.CLIP} Импорт сессий</b>\n\n"
    "Отправьте файлы документами: <code>.session</code> и <code>.json</code> с одинаковыми именами, "
    "или один <code>.zip</code> со всеми парами.\n\n"
    "Без .json аккаунт тоже добавлю, но возьму api_id и устройство из settings.ini — "
    "для купленных аккаунтов это риск бана.\n\n"
    "Когда загрузите всё, нажмите «Готово»."
)

PHONE_PROMPT = (
    f"<b>{emoji.WRITE} Вход по номеру</b>\n\n"
    "Отправьте номер в международном формате, например <code>+79991234567</code>."
)

CODE_PROMPT = (
    f"<b>{emoji.WRITE} Код отправлен</b>\n\n"
    "Telegram прислал код на {phone} (в приложение или по SMS).\n\n"
    "<b>Введите его через дефисы:</b> <code>1-2-3-4-5</code>\n"
    "Если отправить код целиком, Telegram заметит пересылку и заблокирует вход."
)

PASSWORD_PROMPT = (
    f"<b>{emoji.LOCK} Пароль 2FA</b>\n\n"
    "На аккаунте включена двухэтапная проверка. Отправьте пароль — сообщение с ним я сразу удалю."
)


def staging_dir(config: Config, admin_id: int) -> Path:
    return config.telethon.sessions_dir / ".import" / str(admin_id)


def reset_staging_dir(config: Config, admin_id: int) -> Path:
    path = staging_dir(config, admin_id)
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    return path


@router.callback_query(AccountAction.filter(F.action == "add"))
async def callback_add_account(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await edit_or_send(callback, ADD_TEXT, accounts_add_keyboard())
    await callback.answer()


@router.callback_query(AccountAction.filter(F.action == "add_files"))
async def callback_import_files(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    reset_staging_dir(config, callback.from_user.id)
    await state.set_state(ImportAccounts.waiting_for_files)
    await edit_or_send(callback, FILES_PROMPT, accounts_import_keyboard())
    await callback.answer()


@router.message(ImportAccounts.waiting_for_files, F.document)
async def process_import_file(message: Message, bot: Bot, config: Config) -> None:
    document = message.document
    name = safe_file_name(document.file_name or "file")
    suffix = Path(name).suffix.lower()
    if suffix not in IMPORT_SUFFIXES:
        await message.reply(f"{emoji.CROSS} {escape(name)}: нужен .session, .json или .zip.")
        return
    if document.file_size and document.file_size > MAX_UPLOAD_SIZE:
        await message.reply(f"{emoji.CROSS} {escape(name)}: Telegram не даёт боту скачать файл больше 20 МБ.")
        return

    target_dir = staging_dir(config, message.from_user.id)
    target_dir.mkdir(parents=True, exist_ok=True)
    target = unique_path(target_dir / name)
    try:
        await bot.download(document, destination=target)
    except TelegramBadRequest as error:
        await message.reply(f"{emoji.CROSS} {escape(name)}: не скачался ({escape(error.message)}).")
        return

    if suffix != ZIP_SUFFIX:
        await message.reply(f"{emoji.CHECK} {escape(name)} принят. Ещё файлы или «Готово».",
                            reply_markup=accounts_import_keyboard())
        return

    try:
        extracted = extract_zip(target, target_dir)
    except (SessionImportError, zipfile.BadZipFile) as error:
        await message.reply(f"{emoji.CROSS} {escape(name)}: {escape(str(error) or 'битый архив')}.")
        return
    finally:
        target.unlink(missing_ok=True)
    sessions = sum(1 for item in extracted if item.lower().endswith(".session"))
    await message.reply(
        f"{emoji.CHECK} Из архива достал файлов: <b>{len(extracted)}</b>, из них сессий: <b>{sessions}</b>. "
        "Ещё файлы или «Готово».",
        reply_markup=accounts_import_keyboard(),
    )


@router.message(ImportAccounts.waiting_for_files, ~F.document, ~F.text.in_(MENU_TEXTS))
async def process_import_invalid(message: Message) -> None:
    await message.answer(f"{emoji.INFO} Жду файлы документами.", reply_markup=accounts_import_keyboard())


def preview(items: list[str]) -> str:
    shown = "\n".join(f"• {escape(item)}" for item in items[:REPORT_PREVIEW])
    rest = len(items) - REPORT_PREVIEW
    return f"{shown}\n…и ещё {rest}" if rest > 0 else shown


def format_import_report(report: ImportReport, collect_errors: list[str], worker_alive: bool) -> str:
    lines = [f"<b>{emoji.CLIP} Импорт завершён</b>\n", f"{emoji.CHECK} Добавлено: <b>{len(report.imported)}</b>"]
    if report.converted:
        lines.append(f"{emoji.LOADING} Сконвертировано из Pyrogram: <b>{len(report.converted)}</b>")
    if report.without_json:
        lines.append(f"\n{emoji.INFO} Без .json, взяты параметры из settings.ini:\n{preview(report.without_json)}")
    if report.skipped:
        lines.append(f"\n{emoji.FILE} Пропущено:\n{preview(report.skipped)}")
    errors = collect_errors + report.errors
    if errors:
        lines.append(f"\n{emoji.CROSS} Ошибки:\n{preview(errors)}")
    if report.imported:
        lines.append(
            "\nВоркер подключит аккаунты, о каждом придёт уведомление."
            if worker_alive else f"\n{emoji.CROSS} Воркер не запущен — аккаунты подключатся после его старта."
        )
    return "\n".join(lines)


@router.callback_query(ImportAccounts.waiting_for_files, AccountAction.filter(F.action == "import_done"))
async def callback_import_done(
    callback: CallbackQuery, state: FSMContext, repo: RequestRepo, redis: Redis, config: Config
) -> None:
    source_dir = staging_dir(config, callback.from_user.id)
    if not source_dir.exists() or not any(source_dir.iterdir()):
        await callback.answer("Сначала отправьте файлы", show_alert=True)
        return

    await callback.answer("Импортирую…")
    collected = collect_session_candidates(source_dir, config.telethon)
    report = await import_sessions(repo, collected.candidates, config.telethon.sessions_dir)
    await repo.session.commit()
    await send_worker_commands(redis, WorkerAction.START, report.account_ids)
    shutil.rmtree(source_dir, ignore_errors=True)
    await state.clear()
    await edit_or_send(
        callback,
        format_import_report(report, collected.errors, await is_worker_alive(redis)),
        accounts_back_keyboard(),
    )


@router.callback_query(AccountAction.filter(F.action == "import_cancel"))
async def callback_import_cancel(callback: CallbackQuery, state: FSMContext, config: Config) -> None:
    shutil.rmtree(staging_dir(config, callback.from_user.id), ignore_errors=True)
    await state.clear()
    await edit_or_send(callback, ADD_TEXT, accounts_add_keyboard())
    await callback.answer("Импорт отменён")


@router.callback_query(AccountAction.filter(F.action == "add_phone"))
async def callback_login_by_phone(callback: CallbackQuery, state: FSMContext, login_manager: LoginManager) -> None:
    if not login_manager.is_configured:
        await callback.answer("Для входа по номеру заполните api_id и api_hash в settings.ini, раздел [telethon]",
                              show_alert=True)
        return
    await state.set_state(LoginAccount.waiting_for_phone)
    await edit_or_send(callback, PHONE_PROMPT, login_cancel_keyboard())
    await callback.answer()


TEXT_INPUT = (F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))


@router.message(LoginAccount.waiting_for_phone, *TEXT_INPUT)
async def process_login_phone(
    message: Message, state: FSMContext, repo: RequestRepo, login_manager: LoginManager
) -> None:
    phone = normalize_phone(message.text)
    if phone is None:
        await message.answer(f"{emoji.CROSS} Не похоже на номер. Пример: <code>+79991234567</code>",
                             reply_markup=login_cancel_keyboard())
        return
    if await repo.accounts.get_by_phone(phone):
        await message.answer(f"{emoji.INFO} Аккаунт +{phone} уже добавлен.", reply_markup=accounts_back_keyboard())
        await state.clear()
        return

    try:
        proxy = await reserve_login_proxy(repo)
    except NoFreeProxyError:
        await state.clear()
        await message.answer(
            f"{emoji.CROSS} Нет свободных живых прокси, а вход без прокси запрещён. "
            "Добавьте прокси или разрешите подключение без них в разделе «Прокси».",
            reply_markup=accounts_back_keyboard(),
        )
        return

    progress = await message.answer(f"{emoji.LOADING} Подключаюсь и запрашиваю код…")
    try:
        await login_manager.start(
            message.from_user.id,
            phone,
            parsed_from_model(proxy) if proxy else None,
            proxy.id if proxy else None,
        )
    except LoginError as error:
        if not error.can_retry:
            await state.clear()
        await progress.edit_text(f"{emoji.CROSS} {escape(error.message)}",
                                 reply_markup=login_cancel_keyboard() if error.can_retry else accounts_back_keyboard())
        return

    await state.set_state(LoginAccount.waiting_for_code)
    await progress.edit_text(CODE_PROMPT.format(phone=mask_phone(phone)), reply_markup=login_cancel_keyboard())


@router.message(LoginAccount.waiting_for_code, *TEXT_INPUT)
async def process_login_code(
    message: Message,
    state: FSMContext,
    repo: RequestRepo,
    redis: Redis,
    config: Config,
    login_manager: LoginManager,
) -> None:
    code = re.sub(r"\D", "", message.text)
    if len(code) not in CODE_LENGTHS:
        await message.answer(f"{emoji.INFO} Код — это 5–6 цифр. Введите через дефисы: <code>1-2-3-4-5</code>",
                             reply_markup=login_cancel_keyboard())
        return
    try:
        result = await login_manager.submit_code(message.from_user.id, code)
    except LoginError as error:
        await handle_login_error(message, state, error)
        return
    if result is None:
        await state.set_state(LoginAccount.waiting_for_password)
        await message.answer(PASSWORD_PROMPT, reply_markup=login_cancel_keyboard())
        return
    await complete_login(message, state, repo, redis, config, result)


@router.message(LoginAccount.waiting_for_password, F.text)
async def process_login_password(
    message: Message,
    state: FSMContext,
    repo: RequestRepo,
    redis: Redis,
    config: Config,
    login_manager: LoginManager,
) -> None:
    password = message.text
    try:
        await message.delete()
    except TelegramBadRequest as error:
        logger.debug("Cannot delete password message: %s", error.message)
    try:
        result = await login_manager.submit_password(message.from_user.id, password)
    except LoginError as error:
        await handle_login_error(message, state, error)
        return
    await complete_login(message, state, repo, redis, config, result)


async def handle_login_error(message: Message, state: FSMContext, error: LoginError) -> None:
    if not error.can_retry:
        await state.clear()
    await message.answer(
        f"{emoji.CROSS} {escape(error.message)}",
        reply_markup=login_cancel_keyboard() if error.can_retry else accounts_back_keyboard(),
    )


async def complete_login(
    message: Message, state: FSMContext, repo: RequestRepo, redis: Redis, config: Config, result: LoginResult
) -> None:
    await state.clear()
    existing = await repo.accounts.get_by_tg_id(result.tg_id)
    if existing is not None:
        (config.telethon.sessions_dir / result.session_file).unlink(missing_ok=True)
        await message.answer(f"{emoji.INFO} Этот аккаунт уже добавлен под #{existing.id}.",
                             reply_markup=accounts_back_keyboard())
        return
    account = await register_logged_in_account(repo, result)
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.START, account.id)
    username = f" · @{escape(result.username)}" if result.username else ""
    await message.answer(
        f"{emoji.PARTY} <b>Аккаунт добавлен</b>\n\n"
        f"+{result.phone}{username}\n"
        "Воркер подключит его через пару секунд, придёт уведомление.",
        reply_markup=accounts_back_keyboard(),
    )


@router.callback_query(AccountAction.filter(F.action == "login_cancel"))
async def callback_login_cancel(callback: CallbackQuery, state: FSMContext, login_manager: LoginManager) -> None:
    await login_manager.cancel(callback.from_user.id)
    await state.clear()
    await edit_or_send(callback, ADD_TEXT, accounts_add_keyboard())
    await callback.answer("Вход отменён")
