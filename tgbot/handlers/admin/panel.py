from datetime import UTC, datetime, timedelta

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.admin import admin_menu_keyboard
from tgbot.keyboards.callbacks import AdminAction
from tgbot.keyboards.user import MENU_ADMIN
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="admin_panel")


async def build_admin_text(repo: RequestRepo) -> str:
    day_ago = datetime.now(UTC) - timedelta(days=1)
    total_users = await repo.users.count()
    new_users = await repo.users.count(since=day_ago)
    return (
        f"<b>{emoji.SETTINGS} Админ-панель</b>\n\n"
        f"{emoji.PEOPLE} Пользователей: <b>{total_users}</b>\n"
        f"{emoji.GROWTH} Новых за сутки: <b>{new_users}</b>"
    )


@router.message(Command("admin"))
@router.message(F.text == MENU_ADMIN)
async def cmd_admin(message: Message, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    await message.answer(await build_admin_text(repo), reply_markup=admin_menu_keyboard())


@router.callback_query(AdminAction.filter(F.section == "home"))
async def callback_admin_home(callback: CallbackQuery, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    await edit_or_send(callback, await build_admin_text(repo), admin_menu_keyboard())
    await callback.answer()
