from aiogram.fsm.state import State, StatesGroup


class EditProfile(StatesGroup):
    waiting_for_about = State()
