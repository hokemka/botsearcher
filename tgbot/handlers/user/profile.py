from html import escape

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from config import Config
from tgbot.database.models import User
from tgbot.database.repositories import RequestRepo
from tgbot.fsm.profile import EditProfile
from tgbot.keyboards.callbacks import ProfileAction
from tgbot.keyboards.user import MENU_PROFILE, MENU_TEXTS, cancel_keyboard, profile_keyboard
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="user_profile")

ABOUT_MAX_LENGTH = 2000

ABOUT_PROMPT = (
    f"{emoji.PENCIL} <b>О себе</b>\n\n"
    "Напишите пару абзацев: чем занимаетесь, стек, опыт, примерные цены, какие заказы не берёте.\n"
    "По этому тексту ИИ будет писать отклики от вашего лица.\n\n"
    f"<i>До {ABOUT_MAX_LENGTH} символов.</i>"
)


async def build_profile_text(repo: RequestRepo, user: User, config: Config) -> tuple[str, bool]:
    profile = await repo.profiles.get(user.id)
    categories = await repo.categories.selected_titles(user.id)
    registered = user.created_at.astimezone(config.bot.timezone).strftime("%d.%m.%Y")
    categories_text = escape(", ".join(categories)) if categories else "<i>не выбраны</i>"
    about_text = f"<blockquote expandable>{escape(profile.about)}</blockquote>" if profile.about else "<i>не заполнено</i>"
    notify_text = "включены" if profile.notify else "выключены"
    text = (
        f"<b>{emoji.PROFILE} Профиль</b>\n\n"
        f"ID: <code>{user.id}</code>\n"
        f"Регистрация: {registered}\n\n"
        f"<b>{emoji.TAG} Направления:</b> {categories_text}\n\n"
        f"<b>{emoji.PENCIL} О себе:</b>\n{about_text}\n\n"
        f"{emoji.BELL} Уведомления: {notify_text}"
    )
    return text, profile.notify


@router.message(F.text == MENU_PROFILE)
@router.message(Command("profile"))
async def show_profile(message: Message, user: User, repo: RequestRepo, config: Config, state: FSMContext) -> None:
    await state.clear()
    text, notify = await build_profile_text(repo, user, config)
    await message.answer(text, reply_markup=profile_keyboard(notify))


@router.callback_query(ProfileAction.filter(F.action == "show"))
async def callback_show_profile(
    callback: CallbackQuery, user: User, repo: RequestRepo, config: Config, state: FSMContext
) -> None:
    await state.clear()
    text, notify = await build_profile_text(repo, user, config)
    await edit_or_send(callback, text, profile_keyboard(notify))
    await callback.answer()


@router.callback_query(ProfileAction.filter(F.action == "notify"))
async def callback_toggle_notify(callback: CallbackQuery, user: User, repo: RequestRepo, config: Config) -> None:
    profile = await repo.profiles.get(user.id)
    profile.notify = not profile.notify
    text, notify = await build_profile_text(repo, user, config)
    await edit_or_send(callback, text, profile_keyboard(notify))
    await callback.answer("Уведомления включены" if notify else "Уведомления выключены")


@router.callback_query(ProfileAction.filter(F.action == "about"))
async def callback_edit_about(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(EditProfile.waiting_for_about)
    await edit_or_send(callback, ABOUT_PROMPT, cancel_keyboard(ProfileAction(action="show")))
    await callback.answer()


@router.message(
    StateFilter(EditProfile.waiting_for_about),
    F.text,
    ~F.text.in_(MENU_TEXTS),
    ~F.text.startswith("/"),
)
async def process_about_input(
    message: Message, user: User, repo: RequestRepo, config: Config, state: FSMContext
) -> None:
    about = message.text.strip()
    if len(about) > ABOUT_MAX_LENGTH:
        await message.answer(
            f"{emoji.CROSS} Слишком длинно: {len(about)} символов из {ABOUT_MAX_LENGTH}. Сократите и отправьте ещё раз.",
            reply_markup=cancel_keyboard(ProfileAction(action="show")),
        )
        return

    profile = await repo.profiles.get(user.id)
    profile.about = about
    await state.clear()
    text, notify = await build_profile_text(repo, user, config)
    await message.answer(f"{emoji.CHECK} Сохранено.")
    await message.answer(text, reply_markup=profile_keyboard(notify))


@router.message(StateFilter(EditProfile.waiting_for_about), ~F.text)
async def process_about_invalid(message: Message) -> None:
    await message.answer(
        f"{emoji.INFO} Нужен обычный текст.",
        reply_markup=cancel_keyboard(ProfileAction(action="show")),
    )
