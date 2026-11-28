import pytest

from tgbot.database.models import ProxyType
from tgbot.utils.proxy_parser import ParsedProxy, ProxyParseError, parse_proxy, parse_proxy_list

SECRET = "0123456789abcdef0123456789abcdef"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            "socks5://user:pass@1.2.3.4:1080",
            ParsedProxy(ProxyType.SOCKS5, "1.2.3.4", 1080, "user", "pass"),
        ),
        (
            "http://1.2.3.4:8080",
            ParsedProxy(ProxyType.HTTP, "1.2.3.4", 8080),
        ),
        (
            "user:pass@1.2.3.4:1080",
            ParsedProxy(None, "1.2.3.4", 1080, "user", "pass"),
        ),
        (
            "1.2.3.4:1080@user:pass",
            ParsedProxy(None, "1.2.3.4", 1080, "user", "pass"),
        ),
        (
            "1.2.3.4:1080:user:pass",
            ParsedProxy(None, "1.2.3.4", 1080, "user", "pass"),
        ),
        (
            "user:pass:1.2.3.4:1080",
            ParsedProxy(None, "1.2.3.4", 1080, "user", "pass"),
        ),
        (
            "1.2.3.4:1080",
            ParsedProxy(None, "1.2.3.4", 1080),
        ),
        (
            "1.2.3.4 1080 user pass",
            ParsedProxy(None, "1.2.3.4", 1080, "user", "pass"),
        ),
        (
            "1.2.3.4\t1080",
            ParsedProxy(None, "1.2.3.4", 1080),
        ),
        (
            f"tg://proxy?server=proxy.example.com&port=443&secret={SECRET}",
            ParsedProxy(ProxyType.MTPROTO, "proxy.example.com", 443, secret=SECRET),
        ),
        (
            f"https://t.me/proxy?server=1.2.3.4&port=8443&secret=dd{SECRET}",
            ParsedProxy(ProxyType.MTPROTO, "1.2.3.4", 8443, secret=f"dd{SECRET}"),
        ),
    ],
)
def test_supported_formats(line: str, expected: ParsedProxy) -> None:
    assert parse_proxy(line) == expected


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("socks5h://u:p@proxy.example.com:1080", ParsedProxy(ProxyType.SOCKS5, "proxy.example.com", 1080, "u", "p")),
        ("socks4://1.2.3.4:1080", ParsedProxy(ProxyType.SOCKS4, "1.2.3.4", 1080)),
        ("https://u:p@1.2.3.4:3128/", ParsedProxy(ProxyType.HTTP, "1.2.3.4", 3128, "u", "p")),
        ("socks5://1.2.3.4:1080:user:pass", ParsedProxy(ProxyType.SOCKS5, "1.2.3.4", 1080, "user", "pass")),
        ("user:p@ss@1.2.3.4:1080", ParsedProxy(None, "1.2.3.4", 1080, "user", "p@ss")),
        ("1.2.3.4:1080:user:pa:ss", ParsedProxy(None, "1.2.3.4", 1080, "user", "pa:ss")),
        ("[2001:db8::1]:1080", ParsedProxy(None, "2001:db8::1", 1080)),
        ("u:p@[2001:db8::1]:1080", ParsedProxy(None, "2001:db8::1", 1080, "u", "p")),
        ("socks5://us%40er:p%3Ass@1.2.3.4:1080", ParsedProxy(ProxyType.SOCKS5, "1.2.3.4", 1080, "us@er", "p:ss")),
        (
            "https://t.me/socks?server=1.2.3.4&port=1080&user=u&pass=p",
            ParsedProxy(ProxyType.SOCKS5, "1.2.3.4", 1080, "u", "p"),
        ),
        (
            f"t.me/proxy?server=1.2.3.4&port=443&secret={SECRET.upper()}",
            ParsedProxy(ProxyType.MTPROTO, "1.2.3.4", 443, secret=SECRET),
        ),
    ],
)
def test_extra_formats(line: str, expected: ParsedProxy) -> None:
    assert parse_proxy(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "",
        "1.2.3.4",
        "1.2.3.4:99999",
        "1.2.3.4:port",
        "ftp://1.2.3.4:21",
        "just some text",
        "user:pass",
        "1.2.3.4 1080 user",
        "tg://proxy?server=1.2.3.4&port=443",
        f"tg://proxy?server=1.2.3.4&port=443&secret=ee{SECRET}676f6f676c652e636f6d",
        "tg://proxy?server=1.2.3.4&port=443&secret=nothex",
    ],
)
def test_invalid_lines(line: str) -> None:
    with pytest.raises(ProxyParseError):
        parse_proxy(line)


def test_parse_list_counts_duplicates_and_invalid_lines() -> None:
    text = "\n".join([
        "# comment",
        "1.2.3.4:1080:user:pass",
        "socks5://user:pass@1.2.3.4:1080",
        "",
        "5.6.7.8:3128",
        "garbage",
        "5.6.7.8:3128",
    ])
    result = parse_proxy_list(text)
    assert [proxy.address for proxy in result.proxies] == ["1.2.3.4:1080", "5.6.7.8:3128"]
    assert result.duplicates == 2
    assert result.invalid_lines == ["garbage"]
