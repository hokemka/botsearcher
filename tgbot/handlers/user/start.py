from html import escape

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from config import Config
from tgbot import texts
from tgbot.database.models import User
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.user import main_menu_keyboard, start_categories_keyboard
from tgbot.utils import emoji

router = Router(name="user_start")


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(
    message: Message, user: User, repo: RequestRepo, config: Config, state: FSMContext, is_new_user: bool = False
) -> None:
    await state.clear()
    is_admin = user.id in config.bot.admin_ids
    await message.answer(
        texts.WELCOME.format(home=emoji.HOME, tag=emoji.TAG, pencil=emoji.PENCIL, name=escape(user.first_name)),
        reply_markup=main_menu_keyboard(is_admin),
    )
    if is_new_user:
        await message.answer(texts.TRIAL_STARTED.format(gift=emoji.GIFT))
    if not await repo.categories.selected_ids(user.id):
        await message.answer(texts.CHOOSE_CATEGORIES, reply_markup=start_categories_keyboard())
