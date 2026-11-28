from aiogram.filters.callback_data import CallbackData


class ProfileAction(CallbackData, prefix="profile"):
    action: str


class CategoryAction(CallbackData, prefix="cat"):
    action: str
    category_id: int = 0


class HelpAction(CallbackData, prefix="help"):
    action: str


class AdminAction(CallbackData, prefix="adm"):
    section: str


class ProxyAction(CallbackData, prefix="prx"):
    action: str
    proxy_id: int = 0
    page: int = 0


class AccountAction(CallbackData, prefix="acc"):
    action: str
    account_id: int = 0
    page: int = 0


class OrderAction(CallbackData, prefix="ord"):
    action: str
    order_id: int


class ChatAction(CallbackData, prefix="cht"):
    action: str
    chat_id: int = 0
    page: int = 0


class UserAdminAction(CallbackData, prefix="usr"):
    action: str
    user_id: int = 0


class BroadcastAction(CallbackData, prefix="bc"):
    action: str


class FilterAction(CallbackData, prefix="flt"):
    action: str
    kind: str = ""


class CategoryAdminAction(CallbackData, prefix="cta"):
    action: str
    category_id: int = 0


class AiAdminAction(CallbackData, prefix="ai"):
    action: str
    value: str = ""


class SubscriptionAction(CallbackData, prefix="sub"):
    action: str
    tariff_id: int = 0
    payment_id: int = 0


class TariffAdminAction(CallbackData, prefix="trf"):
    action: str
    tariff_id: int = 0
    payment_id: int = 0
