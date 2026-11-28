import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, unquote, urlsplit

from tgbot.database.models import ProxyType

SCHEME_ALIASES: dict[str, ProxyType] = {
    "socks5": ProxyType.SOCKS5,
    "socks5h": ProxyType.SOCKS5,
    "socks": ProxyType.SOCKS5,
    "socks4": ProxyType.SOCKS4,
    "socks4a": ProxyType.SOCKS4,
    "http": ProxyType.HTTP,
    "https": ProxyType.HTTP,
}

TELEGRAM_LINK_HOSTS = frozenset({"t.me", "telegram.me", "telegram.dog"})
SCHEME_PATTERN = re.compile(r"^([a-z][a-z0-9+.-]*)://(.*)$", re.IGNORECASE)
DOMAIN_PATTERN = re.compile(r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}$", re.IGNORECASE)
COLON_OUTSIDE_BRACKETS = re.compile(r":(?![^\[]*\])")
HEX_SECRET_PATTERN = re.compile(r"^(?:dd)?[0-9a-f]{32}$", re.IGNORECASE)


class ProxyParseError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ParsedProxy:
    type: ProxyType | None
    host: str
    port: int
    username: str | None = None
    password: str | None = None
    secret: str | None = None

    @property
    def key(self) -> tuple[str, int, str]:
        return self.host.lower(), self.port, self.username or ""

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"


@dataclass(slots=True)
class ParsedProxyList:
    proxies: list[ParsedProxy]
    invalid_lines: list[str]
    duplicates: int


def is_port(value: str) -> bool:
    return value.isdigit() and 0 < int(value) < 65536


def is_host(value: str) -> bool:
    if value.startswith("[") and value.endswith("]"):
        value = value[1:-1]
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return value.lower() == "localhost" or bool(DOMAIN_PATTERN.match(value))


def normalize_host(value: str) -> str:
    return value[1:-1] if value.startswith("[") and value.endswith("]") else value


def split_host_port(value: str) -> tuple[str, int] | None:
    parts = COLON_OUTSIDE_BRACKETS.split(value)
    if len(parts) != 2 or not is_host(parts[0]) or not is_port(parts[1]):
        return None
    return normalize_host(parts[0]), int(parts[1])


def split_credentials(value: str) -> tuple[str | None, str | None]:
    if not value:
        return None, None
    username, _, password = value.partition(":")
    return unquote(username) or None, unquote(password) or None


def normalize_secret(secret: str) -> str:
    secret = secret.strip()
    if secret[:2].lower() == "ee":
        raise ProxyParseError("fake-TLS секреты (ee...) Telethon не поддерживает")
    if not HEX_SECRET_PATTERN.match(secret):
        raise ProxyParseError("секрет MTProto должен быть hex: 32 символа или dd + 32 символа")
    return secret.lower()


def parse_telegram_link(line: str) -> ParsedProxy | None:
    candidate = line if "://" in line else f"https://{line}"
    try:
        url = urlsplit(candidate)
    except ValueError:
        return None
    scheme = url.scheme.lower()
    if scheme == "tg":
        kind = url.netloc.lower()
    elif scheme in {"http", "https"} and url.netloc.lower() in TELEGRAM_LINK_HOSTS:
        kind = url.path.strip("/").lower()
    else:
        return None
    if kind not in {"proxy", "socks"}:
        return None

    query = {name: values[0] for name, values in parse_qs(url.query).items() if values}
    server = query.get("server", "")
    port = query.get("port", "")
    if not is_host(server) or not is_port(port):
        raise ProxyParseError("в ссылке нет server или port")

    if kind == "socks":
        return ParsedProxy(
            type=ProxyType.SOCKS5,
            host=normalize_host(server),
            port=int(port),
            username=query.get("user") or None,
            password=query.get("pass") or None,
        )

    secret = query.get("secret")
    if not secret:
        raise ProxyParseError("в ссылке MTProto нет secret")
    return ParsedProxy(
        type=ProxyType.MTPROTO,
        host=normalize_host(server),
        port=int(port),
        secret=normalize_secret(secret),
    )


def parse_with_at_sign(body: str) -> tuple[str, int, str | None, str | None]:
    left, right = body.rsplit("@", 1)
    address = split_host_port(right)
    if address is not None:
        return *address, *split_credentials(left)

    left_part, right_part = body.split("@", 1)
    address = split_host_port(left_part)
    if address is not None:
        return *address, *split_credentials(right_part)
    raise ProxyParseError("не нашёл host:port")


def parse_colon_separated(body: str) -> tuple[str, int, str | None, str | None]:
    parts = COLON_OUTSIDE_BRACKETS.split(body)
    if len(parts) == 2:
        address = split_host_port(body)
        if address is None:
            raise ProxyParseError("неверный host или port")
        return *address, None, None

    if len(parts) >= 4:
        if is_host(parts[0]) and is_port(parts[1]):
            return normalize_host(parts[0]), int(parts[1]), parts[2] or None, ":".join(parts[3:]) or None
        if is_host(parts[-2]) and is_port(parts[-1]):
            return normalize_host(parts[-2]), int(parts[-1]), parts[0] or None, ":".join(parts[1:-2]) or None
    raise ProxyParseError("не понял формат")


def parse_whitespace_separated(body: str) -> tuple[str, int, str | None, str | None]:
    parts = body.split()
    if len(parts) not in {2, 4} or not is_host(parts[0]) or not is_port(parts[1]):
        raise ProxyParseError("ожидаю: host port [user pass]")
    username, password = (parts[2], parts[3]) if len(parts) == 4 else (None, None)
    return normalize_host(parts[0]), int(parts[1]), username, password


def parse_proxy(line: str) -> ParsedProxy:
    line = line.strip()
    if not line:
        raise ProxyParseError("пустая строка")

    telegram_proxy = parse_telegram_link(line)
    if telegram_proxy is not None:
        return telegram_proxy

    proxy_type: ProxyType | None = None
    body = line
    scheme_match = SCHEME_PATTERN.match(line)
    if scheme_match:
        scheme = scheme_match.group(1).lower()
        proxy_type = SCHEME_ALIASES.get(scheme)
        if proxy_type is None:
            raise ProxyParseError(f"неизвестная схема {scheme}")
        body = scheme_match.group(2).rstrip("/")

    if any(char.isspace() for char in body):
        host, port, username, password = parse_whitespace_separated(body)
    elif "@" in body:
        host, port, username, password = parse_with_at_sign(body)
    else:
        host, port, username, password = parse_colon_separated(body)

    return ParsedProxy(type=proxy_type, host=host, port=port, username=username, password=password)


def parse_proxy_list(text: str) -> ParsedProxyList:
    proxies: list[ParsedProxy] = []
    invalid_lines: list[str] = []
    seen: set[tuple[str, int, str]] = set()
    duplicates = 0
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        try:
            proxy = parse_proxy(line)
        except ProxyParseError:
            invalid_lines.append(line)
            continue
        if proxy.key in seen:
            duplicates += 1
            continue
        seen.add(proxy.key)
        proxies.append(proxy)
    return ParsedProxyList(proxies=proxies, invalid_lines=invalid_lines, duplicates=duplicates)
