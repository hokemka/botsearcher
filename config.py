import os
from configparser import ConfigParser
from dataclasses import dataclass
from pathlib import Path
from zoneinfo import ZoneInfo

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG_PATH = BASE_DIR / "settings.ini"


@dataclass(frozen=True, slots=True)
class BotConfig:
    token: str
    admin_ids: tuple[int, ...]
    support_username: str
    timezone: ZoneInfo
    proxy: str | None


@dataclass(frozen=True, slots=True)
class DatabaseConfig:
    dsn: str


@dataclass(frozen=True, slots=True)
class RedisConfig:
    url: str


@dataclass(frozen=True, slots=True)
class TelethonDeviceConfig:
    device_model: str
    system_version: str
    app_version: str
    lang_code: str
    system_lang_code: str


@dataclass(frozen=True, slots=True)
class TelethonConfig:
    api_id: int | None
    api_hash: str | None
    sessions_dir: Path
    default_proxy_type: str
    device: TelethonDeviceConfig


@dataclass(frozen=True, slots=True)
class DeepSeekConfig:
    api_key: str | None
    base_url: str
    model: str


@dataclass(frozen=True, slots=True)
class CryptoBotConfig:
    token: str | None
    testnet: bool


@dataclass(frozen=True, slots=True)
class StarsConfig:
    test_environment: bool


@dataclass(frozen=True, slots=True)
class Config:
    bot: BotConfig
    database: DatabaseConfig
    redis: RedisConfig
    telethon: TelethonConfig
    deepseek: DeepSeekConfig
    cryptobot: CryptoBotConfig
    stars: StarsConfig


def parse_id_list(raw: str) -> tuple[int, ...]:
    parts = raw.replace(",", " ").split()
    return tuple(int(part) for part in parts if part.lstrip("-").isdigit())


def optional_str(raw: str) -> str | None:
    value = raw.strip()
    return value or None


def env_override(name: str, value: str) -> str:
    return os.environ.get(name) or value


def load_config(path: Path | str | None = None) -> Config:
    path = path or os.environ.get("BOTSEARCHER_CONFIG") or DEFAULT_CONFIG_PATH
    parser = ConfigParser(interpolation=None)
    if not parser.read(path, encoding="utf-8"):
        raise FileNotFoundError(f"Config file not found: {path}")

    api_id_raw = parser.get("telethon", "api_id", fallback="").strip()
    sessions_dir = Path(parser.get("telethon", "sessions_dir", fallback="sessions"))
    if not sessions_dir.is_absolute():
        sessions_dir = BASE_DIR / sessions_dir

    return Config(
        bot=BotConfig(
            token=parser.get("bot", "token"),
            admin_ids=parse_id_list(parser.get("bot", "admin_ids", fallback="")),
            support_username=parser.get("bot", "support_username", fallback="").lstrip("@"),
            timezone=ZoneInfo(parser.get("bot", "timezone", fallback="Europe/Moscow")),
            proxy=optional_str(parser.get("bot", "proxy", fallback="")),
        ),
        database=DatabaseConfig(dsn=env_override("DATABASE_DSN", parser.get("database", "dsn", fallback=""))),
        redis=RedisConfig(url=env_override("REDIS_URL", parser.get("redis", "url", fallback="redis://localhost:6379/0"))),
        telethon=TelethonConfig(
            api_id=int(api_id_raw) if api_id_raw.isdigit() else None,
            api_hash=optional_str(parser.get("telethon", "api_hash", fallback="")),
            sessions_dir=sessions_dir,
            default_proxy_type=parser.get("telethon", "default_proxy_type", fallback="socks5"),
            device=TelethonDeviceConfig(
                device_model=parser.get("telethon", "device_model", fallback="Desktop"),
                system_version=parser.get("telethon", "system_version", fallback="Windows 10 x64"),
                app_version=parser.get("telethon", "app_version", fallback="5.16.4 x64"),
                lang_code=parser.get("telethon", "lang_code", fallback="ru"),
                system_lang_code=parser.get("telethon", "system_lang_code", fallback="ru-RU"),
            ),
        ),
        deepseek=DeepSeekConfig(
            api_key=optional_str(parser.get("deepseek", "api_key", fallback="")),
            base_url=parser.get("deepseek", "base_url", fallback="https://api.deepseek.com"),
            model=parser.get("deepseek", "model", fallback="deepseek-flash"),
        ),
        cryptobot=CryptoBotConfig(
            token=optional_str(parser.get("cryptobot", "token", fallback="")),
            testnet=parser.getboolean("cryptobot", "testnet", fallback=True),
        ),
        stars=StarsConfig(
            test_environment=parser.getboolean("stars", "test_environment", fallback=False),
        ),
    )
