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
