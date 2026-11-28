from aiogram.fsm.state import State, StatesGroup


class AddProxies(StatesGroup):
    waiting_for_proxies = State()


class ImportAccounts(StatesGroup):
    waiting_for_files = State()


class LoginAccount(StatesGroup):
    waiting_for_phone = State()
    waiting_for_code = State()
    waiting_for_password = State()


class AddChats(StatesGroup):
    waiting_for_chats = State()


class AdminUsers(StatesGroup):
    waiting_for_query = State()
    waiting_for_balance = State()
    waiting_for_grant_days = State()


class Broadcast(StatesGroup):
    waiting_for_message = State()
    choosing_buttons = State()
    waiting_for_button_text = State()
    waiting_for_button_url = State()
    confirming = State()


class EditFilters(StatesGroup):
    waiting_for_add = State()
    waiting_for_remove = State()


class EditCategories(StatesGroup):
    waiting_for_title = State()
    waiting_for_keywords = State()


class EditAi(StatesGroup):
    waiting_for_prompt = State()


class EditTariffs(StatesGroup):
    waiting_for_price = State()
    waiting_for_refund_user = State()
