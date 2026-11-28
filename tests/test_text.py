from tgbot.database.models import ChatKind
from tgbot.services.text import compile_words, extract_budget, extract_contacts, find_words, normalize_text, text_hash
from tgbot.utils.chat_links import parse_chat_link, parse_chat_links


def test_normalize_and_hash_ignore_punctuation_and_case() -> None:
    assert normalize_text("Нужен  БОТ!!! Ёлки, 🔥") == "нужен бот елки"
    assert text_hash("Нужен бот.") == text_hash("нужен   бот")


def test_words_match_by_prefix_and_phrase() -> None:
    pattern = compile_words(["бот", "мини апп", "#помогу"])
    assert find_words(pattern, "Нужен Бота для записи") == ["бот"]
    assert find_words(pattern, "делаем мини   апп") == ["мини   апп"]
    assert find_words(pattern, "#помогу с ботами") == ["#помогу", "бот"]
    assert find_words(pattern, "работа") == []
    assert compile_words([" ", ""]) is None


def test_extract_contacts() -> None:
    text = "Пишите @client_name или t.me/other_user, почта me@mail.ru, тел +7 999 123-45-67, wa.me/79991234567"
    assert extract_contacts(text) == [
        "@client_name", "@other_user", "wa.me/79991234567", "me@mail.ru", "+7999123-45-67",
    ]


def test_extract_budget() -> None:
    assert extract_budget("Бюджет: 15 000 ₽") == "15 000 ₽"
    assert extract_budget("плачу 5к руб") == "5к руб"
    assert extract_budget("оплата 100$") == "100$"
    assert extract_budget("без цены") is None


def test_chat_links() -> None:
    assert parse_chat_link("@freelance_chat").username == "freelance_chat"
    assert parse_chat_link("https://t.me/freelance_chat/123").username == "freelance_chat"
    assert parse_chat_link("t.me/+AbCdEfGh12345").invite_hash == "AbCdEfGh12345"
    assert parse_chat_link("https://t.me/joinchat/AbCdEfGh12345").invite_hash == "AbCdEfGh12345"
    folder = parse_chat_link("https://t.me/addlist/abcDEF123")
    assert folder.kind is ChatKind.FOLDER and folder.folder_slug == "abcDEF123"
    assert parse_chat_link("t.me/proxy") is None
    assert parse_chat_link("not a link!") is None

    parsed = parse_chat_links("@chat_one, t.me/chat_one\nhttps://t.me/addlist/slug1234 garbage!")
    assert [link.key for link in parsed.links] == ["username:chat_one", "folder:slug1234"]
    assert parsed.duplicates == 1
    assert parsed.invalid_lines == ["garbage!"]
