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
