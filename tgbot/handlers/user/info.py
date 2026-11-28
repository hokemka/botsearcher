from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import Config
from tgbot import texts
from tgbot.keyboards.callbacks import HelpAction
from tgbot.keyboards.user import MENU_HELP, help_keyboard, terms_keyboard
from tgbot.utils.messages import edit_or_send

router = Router(name="user_info")


def support_text(config: Config) -> str:
    if not config.bot.support_username:
        return texts.SUPPORT_NOT_SET
    return texts.SUPPORT.format(username=config.bot.support_username)


@router.message(F.text == MENU_HELP)
@router.message(Command("help"))
async def show_help(message: Message, config: Config, state: FSMContext) -> None:
    await state.clear()
    await message.answer(texts.HELP, reply_markup=help_keyboard(config.bot.support_username))


@router.callback_query(HelpAction.filter(F.action == "show"))
async def callback_show_help(callback: CallbackQuery, config: Config) -> None:
    await edit_or_send(callback, texts.HELP, help_keyboard(config.bot.support_username))
    await callback.answer()


@router.message(Command("terms"))
async def cmd_terms(message: Message) -> None:
    await message.answer(texts.TERMS)


@router.callback_query(HelpAction.filter(F.action == "terms"))
async def callback_terms(callback: CallbackQuery) -> None:
    await edit_or_send(callback, texts.TERMS, terms_keyboard())
    await callback.answer()


@router.message(Command("support"))
async def cmd_support(message: Message, config: Config) -> None:
    await message.answer(support_text(config))
