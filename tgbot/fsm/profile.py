from aiogram.fsm.state import State, StatesGroup


class EditProfile(StatesGroup):
    waiting_for_about = State()
    waiting_for_keywords = State()
    waiting_for_minus_words = State()
