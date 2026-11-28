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
WORDS_LIMIT = 30
WORD_MAX_LENGTH = 40
CLEAR_MARKERS = frozenset({"-", "—", "нет", "очистить"})

WORDS_PROMPTS = {
    "keywords": (
        f"{emoji.ADD_TEXT} <b>Ключевые слова</b>\n\n"
        "Заказ придёт, если в нём есть любое из этих слов — даже вне ваших направлений.\n"
        "Пишите через запятую, достаточно начала слова: <code>парс, вордпресс, чат-бот</code>\n\n"
        f"До {WORDS_LIMIT} слов. Чтобы очистить список, отправьте <code>-</code>"
    ),
    "minus_words": (
        f"{emoji.CROSS} <b>Минус-слова</b>\n\n"
        "Заказы с этими словами я присылать не буду.\n"
        "Пишите через запятую: <code>1с, битрикс, бесплатно</code>\n\n"
        f"До {WORDS_LIMIT} слов. Чтобы очистить список, отправьте <code>-</code>"
    ),
}
WORDS_STATES = {"keywords": EditProfile.waiting_for_keywords, "minus_words": EditProfile.waiting_for_minus_words}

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
    keywords_text = escape(", ".join(profile.keywords)) if profile.keywords else "<i>нет</i>"
    minus_text = escape(", ".join(profile.minus_words)) if profile.minus_words else "<i>нет</i>"
    text = (
        f"<b>{emoji.PROFILE} Профиль</b>\n\n"
        f"ID: <code>{user.id}</code>\n"
        f"Регистрация: {registered}\n\n"
        f"<b>{emoji.TAG} Направления:</b> {categories_text}\n\n"
        f"<b>{emoji.PENCIL} О себе:</b>\n{about_text}\n\n"
        f"<b>{emoji.ADD_TEXT} Ключевые слова:</b> {keywords_text}\n"
        f"<b>{emoji.CROSS} Минус-слова:</b> {minus_text}\n\n"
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


def parse_words(raw: str) -> list[str]:
    if raw.strip().lower() in CLEAR_MARKERS:
        return []
    words = [word.strip().lower() for word in raw.replace("\n", ",").replace(";", ",").split(",")]
    return list(dict.fromkeys(word for word in words if word))


@router.callback_query(ProfileAction.filter(F.action.in_(WORDS_STATES)))
async def callback_edit_words(callback: CallbackQuery, callback_data: ProfileAction, state: FSMContext) -> None:
    await state.set_state(WORDS_STATES[callback_data.action])
    await edit_or_send(callback, WORDS_PROMPTS[callback_data.action], cancel_keyboard(ProfileAction(action="show")))
    await callback.answer()


@router.message(
    StateFilter(EditProfile.waiting_for_keywords, EditProfile.waiting_for_minus_words),
    F.text,
    ~F.text.in_(MENU_TEXTS),
    ~F.text.startswith("/"),
)
async def process_words_input(
    message: Message, user: User, repo: RequestRepo, config: Config, state: FSMContext
) -> None:
    words = parse_words(message.text)
    too_long = [word for word in words if len(word) > WORD_MAX_LENGTH]
    if len(words) > WORDS_LIMIT or too_long:
        problem = f"слишком длинное слово: {escape(too_long[0][:60])}" if too_long else f"больше {WORDS_LIMIT} слов"
        await message.answer(
            f"{emoji.CROSS} Не сохранил: {problem}. Исправьте и отправьте ещё раз.",
            reply_markup=cancel_keyboard(ProfileAction(action="show")),
        )
        return

    profile = await repo.profiles.get(user.id)
    if await state.get_state() == EditProfile.waiting_for_keywords.state:
        profile.keywords = words
    else:
        profile.minus_words = words
    await state.clear()
    text, notify = await build_profile_text(repo, user, config)
    await message.answer(f"{emoji.CHECK} Сохранено." if words else f"{emoji.CHECK} Список очищен.")
    await message.answer(text, reply_markup=profile_keyboard(notify))
