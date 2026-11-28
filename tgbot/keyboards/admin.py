from collections.abc import Sequence

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from tgbot.database.models import Account, Chat, Proxy
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AccountAction, AdminAction, ChatAction, ProxyAction
from tgbot.utils import emoji
from tgbot.utils.formatting import mask_phone
from tgbot.utils.statuses import account_status_emoji, chat_status_emoji, proxy_status_emoji


def admin_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Статистика", AdminAction(section="stats"), emoji=emoji.STATS),
            inline_button("Пользователи", AdminAction(section="users"), emoji=emoji.PEOPLE),
        ],
        [inline_button("Рассылка", AdminAction(section="broadcast"), emoji=emoji.MEGAPHONE, style="primary")],
        [
            inline_button("Аккаунты", AdminAction(section="accounts"), emoji=emoji.BOT),
            inline_button("Прокси", AdminAction(section="proxies"), emoji=emoji.LINK),
        ],
        [
            inline_button("Чаты", AdminAction(section="chats"), emoji=emoji.FILE),
            inline_button("Фильтры", AdminAction(section="filters"), emoji=emoji.FONT),
        ],
        [
            inline_button("Категории", AdminAction(section="categories"), emoji=emoji.TAG),
            inline_button("ИИ", AdminAction(section="ai"), emoji=emoji.CODE),
        ],
        [inline_button("Тарифы и оплаты", AdminAction(section="tariffs"), emoji=emoji.MONEY)],
        [inline_button("Обновить", AdminAction(section="home"), emoji=emoji.LOADING)],
    ])


def pagination_row(page: int, pages: int, make_callback) -> list[InlineKeyboardButton]:
    if pages <= 1:
        return []
    row = []
    if page > 0:
        row.append(inline_button("◁", make_callback(page - 1)))
    row.append(inline_button(f"{page + 1}/{pages}", "noop"))
    if page < pages - 1:
        row.append(inline_button("▷", make_callback(page + 1)))
    return row


def cancel_button(callback_data: CallbackData) -> InlineKeyboardButton:
    return inline_button("Отмена", callback_data, emoji=emoji.CROSS)


def proxies_menu_keyboard(direct_allowed: bool, accounts_per_proxy: int, has_dead: bool) -> InlineKeyboardMarkup:
    rows = [
        [
            inline_button("Добавить", ProxyAction(action="add"), emoji=emoji.SEND, style="success"),
            inline_button("Список", ProxyAction(action="list"), emoji=emoji.FILE),
        ],
        [inline_button("Проверить все", ProxyAction(action="check_all"), emoji=emoji.LOADING)],
    ]
    if has_dead:
        rows[1].append(inline_button("Удалить битые", ProxyAction(action="delete_dead"), emoji=emoji.TRASH, style="danger"))
    rows.append([
        inline_button(f"Аккаунтов на прокси: {accounts_per_proxy}", ProxyAction(action="per_proxy"), emoji=emoji.PEOPLE),
    ])
    rows.append([
        inline_button(
            "Без прокси: разрешено" if direct_allowed else "Без прокси: запрещено",
            ProxyAction(action="toggle_direct"),
            emoji=emoji.UNLOCK if direct_allowed else emoji.LOCK,
            style="danger" if direct_allowed else None,
        ),
    ])
    rows.append([back_button(AdminAction(section="home"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def proxies_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[cancel_button(ProxyAction(action="menu"))]])


def proxies_report_keyboard(has_dead: bool) -> InlineKeyboardMarkup:
    rows = [[inline_button("Список", ProxyAction(action="list"), emoji=emoji.FILE)]]
    if has_dead:
        rows[0].append(inline_button("Удалить битые", ProxyAction(action="delete_dead"), emoji=emoji.TRASH, style="danger"))
    rows.append([back_button(ProxyAction(action="menu"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def proxies_list_keyboard(
    proxies: Sequence[Proxy],
    loads: dict[int, int],
    page: int,
    pages: int,
) -> InlineKeyboardMarkup:
    rows = []
    for proxy in proxies:
        parts = [proxy.address]
        if proxy.ping_ms is not None:
            parts.append(f"{proxy.ping_ms} мс")
        if loads.get(proxy.id):
            parts.append(f"акк: {loads[proxy.id]}")
        rows.append([
            inline_button(
                " · ".join(parts),
                ProxyAction(action="open", proxy_id=proxy.id, page=page),
                emoji=proxy_status_emoji(proxy.status),
            ),
        ])
    navigation = pagination_row(page, pages, lambda target: ProxyAction(action="list", page=target))
    if navigation:
        rows.append(navigation)
    rows.append([back_button(ProxyAction(action="menu"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def proxy_card_keyboard(proxy_id: int, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Проверить", ProxyAction(action="check", proxy_id=proxy_id, page=page), emoji=emoji.LOADING),
            inline_button(
                "Удалить",
                ProxyAction(action="delete", proxy_id=proxy_id, page=page),
                emoji=emoji.TRASH,
                style="danger",
            ),
        ],
        [back_button(ProxyAction(action="list", page=page))],
    ])


def proxies_delete_dead_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Да, удалить", ProxyAction(action="delete_dead_confirm"), emoji=emoji.TRASH, style="danger"),
            cancel_button(ProxyAction(action="menu")),
        ],
    ])


def accounts_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Добавить", AccountAction(action="add"), emoji=emoji.SEND, style="success"),
            inline_button("Список", AccountAction(action="list"), emoji=emoji.FILE),
        ],
        [inline_button("Проверить все", AccountAction(action="check_all"), emoji=emoji.LOADING)],
        [back_button(AdminAction(section="home"))],
    ])


def accounts_add_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Файлы .session / .json / .zip", AccountAction(action="add_files"), emoji=emoji.CLIP)],
        [inline_button("Вход по номеру", AccountAction(action="add_phone"), emoji=emoji.WRITE)],
        [back_button(AccountAction(action="menu"))],
    ])


def accounts_import_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Готово", AccountAction(action="import_done"), emoji=emoji.CHECK, style="success"),
            cancel_button(AccountAction(action="import_cancel")),
        ],
    ])


def login_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[cancel_button(AccountAction(action="login_cancel"))]])


def accounts_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Список аккаунтов", AccountAction(action="list"), emoji=emoji.FILE)],
        [back_button(AccountAction(action="menu"))],
    ])


def accounts_list_keyboard(accounts: Sequence[Account], page: int, pages: int) -> InlineKeyboardMarkup:
    rows = []
    for account in accounts:
        name = mask_phone(account.phone) if account.phone else account.title
        text = f"{name} · @{account.username}" if account.username else name
        rows.append([
            inline_button(
                text,
                AccountAction(action="open", account_id=account.id, page=page),
                emoji=account_status_emoji(account.status),
            ),
        ])
    navigation = pagination_row(page, pages, lambda target: AccountAction(action="list", page=target))
    if navigation:
        rows.append(navigation)
    rows.append([back_button(AccountAction(action="menu"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def account_card_keyboard(account: Account, page: int) -> InlineKeyboardMarkup:
    toggle = (
        inline_button("Выключить", AccountAction(action="toggle", account_id=account.id, page=page),
                      emoji=emoji.HIDDEN, style="danger")
        if account.is_enabled
        else inline_button("Включить", AccountAction(action="toggle", account_id=account.id, page=page),
                           emoji=emoji.EYE, style="success")
    )
    return InlineKeyboardMarkup(inline_keyboard=[
        [toggle, inline_button("Сменить прокси", AccountAction(action="reproxy", account_id=account.id, page=page),
                               emoji=emoji.LINK)],
        [
            inline_button("Журнал", AccountAction(action="events", account_id=account.id, page=page), emoji=emoji.FILE),
            inline_button("Удалить", AccountAction(action="delete", account_id=account.id, page=page),
                          emoji=emoji.TRASH, style="danger"),
        ],
        [back_button(AccountAction(action="list", page=page))],
    ])


def account_delete_keyboard(account_id: int, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Да, удалить", AccountAction(action="delete_confirm", account_id=account_id, page=page),
                          emoji=emoji.TRASH, style="danger"),
            cancel_button(AccountAction(action="open", account_id=account_id, page=page)),
        ],
    ])


def account_events_keyboard(account_id: int, page: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [back_button(AccountAction(action="open", account_id=account_id, page=page))],
    ])


def chats_menu_keyboard(has_dead: bool) -> InlineKeyboardMarkup:
    rows = [
        [
            inline_button("Добавить", ChatAction(action="add"), emoji=emoji.SEND, style="success"),
            inline_button("Список", ChatAction(action="list"), emoji=emoji.FILE),
        ],
    ]
    if has_dead:
        rows.append([inline_button("Мёртвые чаты", ChatAction(action="dead"), emoji=emoji.TRASH, style="danger")])
    rows.append([back_button(AdminAction(section="home"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def chats_cancel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[cancel_button(ChatAction(action="menu"))]])


def chats_back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button("Список чатов", ChatAction(action="list"), emoji=emoji.FILE)],
        [back_button(ChatAction(action="menu"))],
    ])


def chats_list_keyboard(chats: Sequence[Chat], page: int, pages: int) -> InlineKeyboardMarkup:
    rows = []
    for chat in chats:
        name = chat.display_name[:40]
        text = f"{name} · {chat.orders_count} зак." if chat.orders_count else name
        rows.append([
            inline_button(text, ChatAction(action="open", chat_id=chat.id, page=page), emoji=chat_status_emoji(chat.status)),
        ])
    navigation = pagination_row(page, pages, lambda target: ChatAction(action="list", page=target))
    if navigation:
        rows.append(navigation)
    rows.append([back_button(ChatAction(action="menu"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def chat_card_keyboard(chat: Chat, page: int) -> InlineKeyboardMarkup:
    rows = []
    if chat.link:
        rows.append([inline_button("Открыть", url=chat.link, emoji=emoji.LINK)])
    rows.append([
        inline_button("Удалить", ChatAction(action="delete", chat_id=chat.id, page=page), emoji=emoji.TRASH, style="danger"),
    ])
    rows.append([back_button(ChatAction(action="list", page=page))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def chats_dead_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Да, удалить", ChatAction(action="dead_confirm"), emoji=emoji.TRASH, style="danger"),
            cancel_button(ChatAction(action="menu")),
        ],
    ])
