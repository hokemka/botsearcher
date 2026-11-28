from aiogram import F, Router
from aiogram.types import CallbackQuery, Message

from config import Config
from tgbot import texts
from tgbot.database.models import User
from tgbot.keyboards.user import main_menu_keyboard

router = Router(name="user_fallback")


@router.message(F.chat.type == "private")
async def unknown_message(message: Message, user: User, config: Config) -> None:
    await message.answer(texts.UNKNOWN_MESSAGE, reply_markup=main_menu_keyboard(user.id in config.bot.admin_ids))


@router.callback_query(F.data == "noop")
async def noop_callback(callback: CallbackQuery) -> None:
    await callback.answer()


@router.callback_query()
async def unknown_callback(callback: CallbackQuery) -> None:
    await callback.answer("Кнопка устарела, откройте меню заново")
