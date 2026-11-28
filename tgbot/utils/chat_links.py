import re
from dataclasses import dataclass

from tgbot.database.models import ChatKind

USERNAME = r"[a-zA-Z][a-zA-Z0-9_]{3,31}"
FOLDER_LINK = re.compile(r"^(?:https?://)?(?:t\.me|telegram\.me)/addlist/([a-zA-Z0-9_-]{4,64})/?$", re.IGNORECASE)
INVITE_LINK = re.compile(
    r"^(?:https?://)?(?:t\.me|telegram\.me)/(?:\+|joinchat/)([a-zA-Z0-9_-]{8,64})/?$", re.IGNORECASE
)
TG_JOIN_LINK = re.compile(r"^tg://join\?invite=([a-zA-Z0-9_-]{8,64})$", re.IGNORECASE)
PUBLIC_LINK = re.compile(rf"^(?:https?://)?(?:t\.me|telegram\.me)/({USERNAME})(?:/\d+)?/?$", re.IGNORECASE)
TG_RESOLVE_LINK = re.compile(rf"^tg://resolve\?domain=({USERNAME})", re.IGNORECASE)
MENTION = re.compile(rf"^@?({USERNAME})$")
RESERVED_PATHS = frozenset({"addlist", "joinchat", "proxy", "socks", "share", "c", "s", "login", "iv"})


@dataclass(frozen=True, slots=True)
class ParsedChatLink:
    kind: ChatKind
    username: str | None = None
    invite_hash: str | None = None
    folder_slug: str | None = None

    @property
    def key(self) -> str:
        if self.folder_slug:
            return f"folder:{self.folder_slug}"
        if self.invite_hash:
            return f"invite:{self.invite_hash}"
        return f"username:{(self.username or '').lower()}"


@dataclass(slots=True)
class ParsedChatLinks:
    links: list[ParsedChatLink]
    invalid_lines: list[str]
    duplicates: int


def parse_chat_link(raw: str) -> ParsedChatLink | None:
    value = raw.strip().rstrip(",;")
    if match := FOLDER_LINK.match(value):
        return ParsedChatLink(ChatKind.FOLDER, folder_slug=match.group(1))
    if match := INVITE_LINK.match(value) or TG_JOIN_LINK.match(value):
        return ParsedChatLink(ChatKind.CHAT, invite_hash=match.group(1))
    match = PUBLIC_LINK.match(value) or TG_RESOLVE_LINK.match(value) or MENTION.match(value)
    if match and match.group(1).lower() not in RESERVED_PATHS:
        return ParsedChatLink(ChatKind.CHAT, username=match.group(1))
    return None


def parse_chat_links(text: str) -> ParsedChatLinks:
    links: list[ParsedChatLink] = []
    invalid: list[str] = []
    seen: set[str] = set()
    duplicates = 0
    for token in re.split(r"[\s,]+", text):
        if not token:
            continue
        link = parse_chat_link(token)
        if link is None:
            invalid.append(token)
            continue
        if link.key in seen:
            duplicates += 1
            continue
        seen.add(link.key)
        links.append(link)
    return ParsedChatLinks(links=links, invalid_lines=invalid, duplicates=duplicates)
