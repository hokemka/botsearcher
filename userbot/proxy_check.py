import asyncio
import ipaddress
import logging
import ssl
import time
from collections.abc import Sequence
from dataclasses import dataclass

from python_socks import ProxyType as SocksProxyType
from python_socks.async_.asyncio.v2 import Proxy as SocksProxy

from tgbot.database.models import Proxy, ProxyType
from tgbot.utils.proxy_parser import ParsedProxy

logger = logging.getLogger(__name__)

TELEGRAM_DC_HOST = "149.154.167.51"
TELEGRAM_DC_PORT = 443
IP_ECHO_HOST = "api.ipify.org"
CHECK_TIMEOUT = 10.0
CHECK_CONCURRENCY = 50
AUTODETECT_ORDER = (ProxyType.SOCKS5, ProxyType.HTTP)

SOCKS_TYPES = {
    ProxyType.SOCKS5: SocksProxyType.SOCKS5,
    ProxyType.SOCKS4: SocksProxyType.SOCKS4,
    ProxyType.HTTP: SocksProxyType.HTTP,
}


@dataclass(frozen=True, slots=True)
class ProxyCheckResult:
    is_alive: bool
    type: ProxyType | None
    ping_ms: int | None = None
    exit_ip: str | None = None
    error: str | None = None


def parsed_from_model(proxy: Proxy) -> ParsedProxy:
    return ParsedProxy(
        type=ProxyType(proxy.type),
        host=proxy.host,
        port=proxy.port,
        username=proxy.username,
        password=proxy.password,
        secret=proxy.secret,
    )


def build_socks_proxy(proxy: ParsedProxy, proxy_type: ProxyType) -> SocksProxy:
    return SocksProxy(
        proxy_type=SOCKS_TYPES[proxy_type],
        host=proxy.host,
        port=proxy.port,
        username=proxy.username,
        password=proxy.password,
        rdns=True,
    )


def describe_error(error: BaseException) -> str:
    message = str(error).strip()
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


async def fetch_exit_ip(socks_proxy: SocksProxy, timeout: float) -> str | None:
    request = f"GET / HTTP/1.1\r\nHost: {IP_ECHO_HOST}\r\nConnection: close\r\n\r\n".encode()
    try:
        stream = await socks_proxy.connect(IP_ECHO_HOST, 443, dest_ssl=ssl.create_default_context(), timeout=timeout)
        try:
            await stream.write(request)
            response = b""
            async with asyncio.timeout(timeout):
                while chunk := await stream.read():
                    response += chunk
        finally:
            await stream.close()
    except Exception as error:
        logger.debug("Exit IP lookup failed: %s", describe_error(error))
        return None

    body = response.partition(b"\r\n\r\n")[2].decode(errors="ignore").strip()
    try:
        return str(ipaddress.ip_address(body))
    except ValueError:
        return None


async def check_socks_like(proxy: ParsedProxy, proxy_type: ProxyType, timeout: float) -> ProxyCheckResult:
    socks_proxy = build_socks_proxy(proxy, proxy_type)
    started = time.perf_counter()
    try:
        stream = await socks_proxy.connect(TELEGRAM_DC_HOST, TELEGRAM_DC_PORT, timeout=timeout)
    except Exception as error:
        return ProxyCheckResult(is_alive=False, type=proxy_type, error=describe_error(error))
    ping_ms = round((time.perf_counter() - started) * 1000)
    await stream.close()
    exit_ip = await fetch_exit_ip(socks_proxy, timeout)
    return ProxyCheckResult(is_alive=True, type=proxy_type, ping_ms=ping_ms, exit_ip=exit_ip)


async def check_mtproto(proxy: ParsedProxy, timeout: float) -> ProxyCheckResult:
    started = time.perf_counter()
    try:
        async with asyncio.timeout(timeout):
            _, writer = await asyncio.open_connection(proxy.host, proxy.port)
    except Exception as error:
        return ProxyCheckResult(is_alive=False, type=ProxyType.MTPROTO, error=describe_error(error))
    ping_ms = round((time.perf_counter() - started) * 1000)
    writer.close()
    return ProxyCheckResult(is_alive=True, type=ProxyType.MTPROTO, ping_ms=ping_ms)


async def check_proxy(proxy: ParsedProxy, timeout: float = CHECK_TIMEOUT) -> ProxyCheckResult:
    if proxy.type is ProxyType.MTPROTO:
        return await check_mtproto(proxy, timeout)
    if proxy.type is not None:
        return await check_socks_like(proxy, proxy.type, timeout)

    last_result: ProxyCheckResult | None = None
    for proxy_type in AUTODETECT_ORDER:
        last_result = await check_socks_like(proxy, proxy_type, timeout)
        if last_result.is_alive:
            return last_result
    return ProxyCheckResult(is_alive=False, type=None, error=last_result.error if last_result else None)


async def check_many(
    proxies: Sequence[ParsedProxy],
    concurrency: int = CHECK_CONCURRENCY,
    timeout: float = CHECK_TIMEOUT,
) -> list[ProxyCheckResult]:
    semaphore = asyncio.Semaphore(concurrency)

    async def check_limited(proxy: ParsedProxy) -> ProxyCheckResult:
        async with semaphore:
            return await check_proxy(proxy, timeout)

    return list(await asyncio.gather(*(check_limited(proxy) for proxy in proxies)))
