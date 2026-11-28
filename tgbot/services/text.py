import hashlib
import re
from collections.abc import Iterable

NON_WORD = re.compile(r"[^\w\s]+", re.UNICODE)
SPACES = re.compile(r"\s+")
USERNAME_MENTION = re.compile(r"(?<![\w@/])@([a-zA-Z][a-zA-Z0-9_]{3,31})\b")
TME_LINK = re.compile(r"(?:https?://)?(?:t\.me|telegram\.me)/(\+?[a-zA-Z0-9_]{4,64})(?:/\d+)?", re.IGNORECASE)
WHATSAPP_LINK = re.compile(r"(?:https?://)?wa\.me/\+?\d{7,15}", re.IGNORECASE)
EMAIL = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
PHONE = re.compile(r"(?<!\d)(?:\+7|8|\+380|\+375|\+998|\+77)[\s(-]*\d{3}[\s)-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)")
BUDGET = re.compile(
    r"(?:бюджет|оплата|цена|стоимость|плачу|заплачу|оплачу|до|от|за)?\s*[:\-–—]?\s*"
    r"(\d[\d\s.,]{0,9}\s*(?:к|k|тыс\.?|тысяч)?\s*(?:₽|руб\.?|рублей|р\.|р\b|\$|usd|usdt|ton|€|eur|долл))",
    re.IGNORECASE,
)
MAX_CONTACTS = 8


def lower_text(text: str) -> str:
    return text.lower().replace("ё", "е")


def normalize_text(text: str) -> str:
    cleaned = NON_WORD.sub(" ", lower_text(text))
    return SPACES.sub(" ", cleaned).strip()


def text_hash(text: str) -> str:
    return hashlib.sha1(normalize_text(text).encode()).hexdigest()


def compile_words(words: Iterable[str]) -> re.Pattern[str] | None:
    variants = sorted({lower_text(word.strip()) for word in words if word.strip()}, key=len, reverse=True)
    if not variants:
        return None
    alternatives = "|".join(r"\s+".join(re.escape(part) for part in word.split()) for word in variants)
    return re.compile(rf"(?<!\w)(?:{alternatives})", re.IGNORECASE)


def find_words(pattern: re.Pattern[str] | None, text: str) -> list[str]:
    if pattern is None:
        return []
    return list(dict.fromkeys(match.group(0) for match in pattern.finditer(lower_text(text))))


def extract_contacts(text: str) -> list[str]:
    found: list[str] = []
    for match in USERNAME_MENTION.finditer(text):
        found.append(f"@{match.group(1)}")
    for match in TME_LINK.finditer(text):
        target = match.group(1)
        found.append(f"t.me/{target}" if target.startswith("+") else f"@{target}")
    found += [match.group(0) for match in WHATSAPP_LINK.finditer(text)]
    found += [match.group(0) for match in EMAIL.finditer(text)]
    found += [SPACES.sub("", match.group(0)) for match in PHONE.finditer(text)]
    unique = list(dict.fromkeys(contact for contact in found if contact.lower() not in {"@addlist", "@joinchat"}))
    return unique[:MAX_CONTACTS]


def extract_budget(text: str) -> str | None:
    match = BUDGET.search(text)
    if match is None:
        return None
    return SPACES.sub(" ", match.group(1)).strip()[:64]
