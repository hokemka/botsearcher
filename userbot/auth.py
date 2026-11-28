import asyncio
import json
import logging
import re
import shutil
import sqlite3
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from typing import Any

from telethon import TelegramClient, errors
from telethon.crypto import AuthKey
from telethon.sessions import SQLiteSession
from telethon.tl.types import User as TelethonUser

from config import TelethonConfig
from tgbot.utils.proxy_parser import ParsedProxy
from userbot.connection import build_client, safe_disconnect
from userbot.devices import DeviceInfo, device_from_seller_json

logger = logging.getLogger(__name__)

SESSION_SUFFIX = ".session"
JSON_SUFFIX = ".json"
ZIP_SUFFIX = ".zip"
IMPORT_SUFFIXES = frozenset({SESSION_SUFFIX, JSON_SUFFIX, ZIP_SUFFIX})
MAX_ZIP_MEMBERS = 500
MAX_ZIP_MEMBER_SIZE = 5 * 1024 * 1024
MAX_ZIP_TOTAL_SIZE = 100 * 1024 * 1024
LOGIN_TTL = timedelta(minutes=10)
LOGIN_CONNECT_TIMEOUT = 40

TELEGRAM_DC_ADDRESSES = {
    1: "149.154.175.53",
    2: "149.154.167.51",
    3: "149.154.175.100",
    4: "149.154.167.91",
    5: "91.108.56.130",
}
TELEGRAM_DC_PORT = 443

UNSAFE_NAME_CHARS = re.compile(r"[^A-Za-z0-9._+-]")
PHONE_FILE_NAME = re.compile(r"^\+?\d{7,15}$")


class SessionFormat(StrEnum):
    TELETHON = "telethon"
    PYROGRAM = "pyrogram"


class SessionImportError(Exception):
    pass


@dataclass(slots=True)
class SessionCandidate:
    name: str
    session_path: Path
    api_id: int
    api_hash: str
    device: DeviceInfo
    phone: str | None
    two_fa: str | None
    has_json: bool
    source_format: SessionFormat


@dataclass(slots=True)
class CollectedSessions:
    candidates: list[SessionCandidate] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def safe_file_name(name: str) -> str:
    cleaned = UNSAFE_NAME_CHARS.sub("_", Path(name).name).lstrip(".")
    return cleaned or "file"


def normalize_phone(raw: Any) -> str | None:
    if raw in (None, ""):
        return None
    digits = re.sub(r"\D", "", str(raw))
    return digits if 7 <= len(digits) <= 15 else None


def extract_zip(archive_path: Path, target_dir: Path) -> list[str]:
    extracted: list[str] = []
    total_size = 0
    with zipfile.ZipFile(archive_path) as archive:
        members = [info for info in archive.infolist() if not info.is_dir()]
        if len(members) > MAX_ZIP_MEMBERS:
            raise SessionImportError(f"в архиве больше {MAX_ZIP_MEMBERS} файлов")
        for info in members:
            name = safe_file_name(info.filename)
            if Path(name).suffix.lower() not in {SESSION_SUFFIX, JSON_SUFFIX}:
                continue
            if info.file_size > MAX_ZIP_MEMBER_SIZE:
                raise SessionImportError(f"{name}: файл слишком большой")
            total_size += info.file_size
            if total_size > MAX_ZIP_TOTAL_SIZE:
                raise SessionImportError("архив слишком большой после распаковки")
            target = unique_path(target_dir / name)
            with archive.open(info) as source, target.open("wb") as destination:
                shutil.copyfileobj(source, destination)
            extracted.append(target.name)
    return extracted


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    for index in range(1, 10_000):
        candidate = path.with_name(f"{path.stem}_{index}{path.suffix}")
        if not candidate.exists():
            return candidate
    raise SessionImportError(f"не удалось подобрать имя для {path.name}")


def read_sqlite_session(path: Path) -> tuple[set[str], tuple[Any, ...] | None]:
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as connection:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(sessions)")}
            if not columns:
                return set(), None
            selected = ["dc_id", "auth_key"]
            if "server_address" in columns:
                selected.append("server_address")
            row = connection.execute(f"SELECT {', '.join(selected)} FROM sessions LIMIT 1").fetchone()
            return columns, row
    except sqlite3.DatabaseError as error:
        raise SessionImportError("файл не похож на сессию Telegram") from error


def detect_session_format(path: Path) -> SessionFormat:
    columns, row = read_sqlite_session(path)
    if not columns or row is None or not row[1]:
        raise SessionImportError("в сессии нет ключа авторизации")
    if {"server_address", "port", "auth_key"} <= columns:
        return SessionFormat.TELETHON
    if {"dc_id", "auth_key"} <= columns:
        return SessionFormat.PYROGRAM
    raise SessionImportError("неизвестный формат сессии")


def convert_pyrogram_session(source: Path, target: Path) -> None:
    _, row = read_sqlite_session(source)
    if row is None:
        raise SessionImportError("в сессии Pyrogram нет данных")
    dc_id, auth_key = int(row[0]), bytes(row[1])
    address = TELEGRAM_DC_ADDRESSES.get(dc_id)
    if address is None:
        raise SessionImportError(f"неизвестный DC {dc_id}")
    session = SQLiteSession(str(target))
    try:
        session.set_dc(dc_id, address, TELEGRAM_DC_PORT)
        session.auth_key = AuthKey(auth_key)
        session.save()
    finally:
        session.close()


def read_seller_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise SessionImportError(f"{path.name}: битый JSON") from error
    if not isinstance(data, dict):
        raise SessionImportError(f"{path.name}: ожидаю JSON-объект")
    return data


def resolve_api_credentials(data: dict[str, Any], config: TelethonConfig) -> tuple[int, str]:
    api_id = data.get("app_id") or data.get("api_id")
    api_hash = data.get("app_hash") or data.get("api_hash")
    if api_id and api_hash and str(api_id).isdigit():
        return int(api_id), str(api_hash)
    if config.api_id and config.api_hash:
        return config.api_id, config.api_hash
    raise SessionImportError("нет app_id/app_hash в JSON и api_id/api_hash в settings.ini")


def phone_from_file_name(stem: str) -> str | None:
    return normalize_phone(stem) if PHONE_FILE_NAME.match(stem) else None


def build_candidate(session_path: Path, json_path: Path | None, config: TelethonConfig) -> SessionCandidate:
    name = session_path.stem
    source_format = detect_session_format(session_path)
    if source_format is SessionFormat.PYROGRAM:
        converted = session_path.with_name(f"{session_path.stem}.telethon{SESSION_SUFFIX}")
        convert_pyrogram_session(session_path, converted)
        session_path = converted

    data = read_seller_json(json_path) if json_path else {}
    api_id, api_hash = resolve_api_credentials(data, config)
    fallback_device = DeviceInfo.from_config(config.device)
    two_fa = data.get("twoFA") or data.get("two_fa") or data.get("password") or data.get("2fa")
    return SessionCandidate(
        name=name,
        session_path=session_path,
        api_id=api_id,
        api_hash=api_hash,
        device=device_from_seller_json(data, fallback_device) if data else fallback_device,
        phone=normalize_phone(data.get("phone") or data.get("phone_number")) or phone_from_file_name(name),
        two_fa=str(two_fa) if two_fa else None,
        has_json=json_path is not None,
        source_format=source_format,
    )


def collect_session_candidates(staging_dir: Path, config: TelethonConfig) -> CollectedSessions:
    result = CollectedSessions()
    files = sorted(path for path in staging_dir.iterdir() if path.is_file())
    json_by_stem = {path.stem.lower(): path for path in files if path.suffix.lower() == JSON_SUFFIX}
    sessions = [path for path in files if path.suffix.lower() == SESSION_SUFFIX]
    if not sessions:
        result.errors.append("не нашёл ни одного .session")
        return result

    for session_path in sessions:
        json_path = json_by_stem.pop(session_path.stem.lower(), None)
        try:
            result.candidates.append(build_candidate(session_path, json_path, config))
        except SessionImportError as error:
            result.errors.append(f"{session_path.name}: {error}")
        except Exception as error:
            logger.exception("Cannot import session %s", session_path.name)
            result.errors.append(f"{session_path.name}: {type(error).__name__}")

    for orphan in json_by_stem.values():
        result.errors.append(f"{orphan.name}: нет парного .session")
    return result


class LoginError(Exception):
    def __init__(self, message: str, can_retry: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.can_retry = can_retry


@dataclass(slots=True)
class PendingLogin:
    client: TelegramClient
    phone: str
    phone_code_hash: str
    session_path: Path
    device: DeviceInfo
    api_id: int
    api_hash: str
    proxy_id: int | None
    started_at: datetime


@dataclass(frozen=True, slots=True)
class LoginResult:
    phone: str
    session_file: str
    tg_id: int
    username: str | None
    first_name: str | None
    api_id: int
    api_hash: str
    device: DeviceInfo
    two_fa: str | None
    proxy_id: int | None


def describe_flood(error: errors.FloodWaitError) -> str:
    minutes = max(1, error.seconds // 60)
    return f"Telegram просит подождать {minutes} мин. Попробуйте позже."


class LoginManager:
    def __init__(self, config: TelethonConfig) -> None:
        self.config = config
        self.pending: dict[int, PendingLogin] = {}

    @property
    def is_configured(self) -> bool:
        return bool(self.config.api_id and self.config.api_hash)

    def has_pending(self, admin_id: int) -> bool:
        return admin_id in self.pending

    def pending_phone(self, admin_id: int) -> str | None:
        pending = self.pending.get(admin_id)
        return pending.phone if pending else None

    async def start(self, admin_id: int, phone: str, proxy: ParsedProxy | None, proxy_id: int | None) -> None:
        await self.drop_expired()
        await self.cancel(admin_id)
        if not self.config.api_id or not self.config.api_hash:
            raise LoginError("Укажите api_id и api_hash в settings.ini, раздел [telethon].")

        self.config.sessions_dir.mkdir(parents=True, exist_ok=True)
        session_path = self.config.sessions_dir / f"{phone}{SESSION_SUFFIX}"
        if session_path.exists():
            raise LoginError("Файл сессии для этого номера уже есть. Удалите аккаунт и попробуйте снова.")

        device = DeviceInfo.from_config(self.config.device)
        client = build_client(session_path, self.config.api_id, self.config.api_hash, device, proxy, receive_updates=False)
        try:
            async with asyncio.timeout(LOGIN_CONNECT_TIMEOUT):
                await client.connect()
                sent = await client.send_code_request(f"+{phone}")
        except errors.PhoneNumberInvalidError:
            await self.discard(client, session_path)
            raise LoginError("Telegram не принял номер. Проверьте и отправьте ещё раз.", can_retry=True)
        except errors.PhoneNumberBannedError:
            await self.discard(client, session_path)
            raise LoginError("Этот номер заблокирован в Telegram.")
        except errors.FloodWaitError as error:
            await self.discard(client, session_path)
            raise LoginError(describe_flood(error))
        except (OSError, TimeoutError) as error:
            await self.discard(client, session_path)
            raise LoginError(f"Не удалось подключиться к Telegram: {type(error).__name__}. Проверьте прокси.")
        except errors.RPCError as error:
            await self.discard(client, session_path)
            raise LoginError(f"Telegram ответил ошибкой: {error.message}")

        self.pending[admin_id] = PendingLogin(
            client=client,
            phone=phone,
            phone_code_hash=sent.phone_code_hash,
            session_path=session_path,
            device=device,
            api_id=self.config.api_id,
            api_hash=self.config.api_hash,
            proxy_id=proxy_id,
            started_at=datetime.now(UTC),
        )

    async def submit_code(self, admin_id: int, code: str) -> LoginResult | None:
        pending = self.require_pending(admin_id)
        try:
            await pending.client.sign_in(phone=f"+{pending.phone}", code=code, phone_code_hash=pending.phone_code_hash)
        except errors.SessionPasswordNeededError:
            return None
        except errors.PhoneCodeInvalidError:
            raise LoginError("Код неверный. Отправьте ещё раз, через дефисы.", can_retry=True)
        except (errors.PhoneCodeExpiredError, errors.PhoneCodeEmptyError):
            await self.cancel(admin_id)
            raise LoginError("Код истёк. Начните вход заново.")
        except errors.FloodWaitError as error:
            await self.cancel(admin_id)
            raise LoginError(describe_flood(error))
        except errors.RPCError as error:
            await self.cancel(admin_id)
            raise LoginError(f"Telegram ответил ошибкой: {error.message}")
        return await self.finish(admin_id, two_fa=None)

    async def submit_password(self, admin_id: int, password: str) -> LoginResult:
        pending = self.require_pending(admin_id)
        try:
            await pending.client.sign_in(password=password)
        except errors.PasswordHashInvalidError:
            raise LoginError("Пароль неверный. Отправьте ещё раз.", can_retry=True)
        except errors.FloodWaitError as error:
            await self.cancel(admin_id)
            raise LoginError(describe_flood(error))
        except errors.RPCError as error:
            await self.cancel(admin_id)
            raise LoginError(f"Telegram ответил ошибкой: {error.message}")
        return await self.finish(admin_id, two_fa=password)

    async def finish(self, admin_id: int, two_fa: str | None) -> LoginResult:
        pending = self.pending.pop(admin_id)
        try:
            me: TelethonUser = await pending.client.get_me()
        finally:
            await safe_disconnect(pending.client)
        return LoginResult(
            phone=normalize_phone(me.phone) or pending.phone,
            session_file=pending.session_path.name,
            tg_id=me.id,
            username=me.username,
            first_name=me.first_name,
            api_id=pending.api_id,
            api_hash=pending.api_hash,
            device=pending.device,
            two_fa=two_fa,
            proxy_id=pending.proxy_id,
        )

    def require_pending(self, admin_id: int) -> PendingLogin:
        pending = self.pending.get(admin_id)
        if pending is None:
            raise LoginError("Сессия входа устарела. Начните заново.")
        return pending

    async def cancel(self, admin_id: int) -> None:
        pending = self.pending.pop(admin_id, None)
        if pending is not None:
            await self.discard(pending.client, pending.session_path)

    async def drop_expired(self) -> None:
        deadline = datetime.now(UTC) - LOGIN_TTL
        for admin_id in [key for key, value in self.pending.items() if value.started_at < deadline]:
            await self.cancel(admin_id)

    async def close(self) -> None:
        for admin_id in list(self.pending):
            await self.cancel(admin_id)

    @staticmethod
    async def discard(client: TelegramClient, session_path: Path) -> None:
        await safe_disconnect(client)
        for path in (session_path, session_path.with_name(f"{session_path.name}-journal")):
            path.unlink(missing_ok=True)
