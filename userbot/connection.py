import logging
from pathlib import Path
from typing import Any

from telethon import TelegramClient
from telethon.network import ConnectionTcpMTProxyRandomizedIntermediate

from tgbot.database.models import ProxyType
from tgbot.utils.proxy_parser import ParsedProxy
from userbot.devices import DeviceInfo

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT = 15
CONNECTION_RETRIES = 2
RETRY_DELAY = 3
REQUEST_RETRIES = 3
FLOOD_SLEEP_THRESHOLD = 10


def telethon_proxy_options(proxy: ParsedProxy | None) -> dict[str, Any]:
    if proxy is None:
        return {}
    if proxy.type is ProxyType.MTPROTO:
        return {
            "connection": ConnectionTcpMTProxyRandomizedIntermediate,
            "proxy": (proxy.host, proxy.port, proxy.secret),
        }
    return {
        "proxy": {
            "proxy_type": (proxy.type or ProxyType.SOCKS5).value,
            "addr": proxy.host,
            "port": proxy.port,
            "username": proxy.username,
            "password": proxy.password,
            "rdns": True,
        },
    }


def build_client(
    session_path: Path,
    api_id: int,
    api_hash: str,
    device: DeviceInfo,
    proxy: ParsedProxy | None,
    receive_updates: bool = True,
) -> TelegramClient:
    return TelegramClient(
        session=str(session_path),
        api_id=api_id,
        api_hash=api_hash,
        device_model=device.device_model,
        system_version=device.system_version,
        app_version=device.app_version,
        lang_code=device.lang_code,
        system_lang_code=device.system_lang_code,
        timeout=CONNECT_TIMEOUT,
        connection_retries=CONNECTION_RETRIES,
        retry_delay=RETRY_DELAY,
        request_retries=REQUEST_RETRIES,
        flood_sleep_threshold=FLOOD_SLEEP_THRESHOLD,
        receive_updates=receive_updates,
        **telethon_proxy_options(proxy),
    )


async def safe_disconnect(client: TelegramClient) -> None:
    try:
        await client.disconnect()
    except Exception as error:
        logger.debug("Disconnect failed: %s", error)
