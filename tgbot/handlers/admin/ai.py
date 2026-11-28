from datetime import UTC, datetime, timedelta
from html import escape

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from redis.asyncio import Redis

from config import Config
from tgbot.database.repositories import RequestRepo
from tgbot.database.repositories.ai import AiSpend
from tgbot.fsm.admin import EditAi
from tgbot.keyboards.builders import back_button, inline_button
from tgbot.keyboards.callbacks import AdminAction, AiAdminAction
from tgbot.keyboards.user import MENU_TEXTS
from tgbot.services.ai import (
    AI_CLASSIFY_PROMPT_KEY,
    AI_ENABLED_KEY,
    AI_MODEL_KEY,
    AI_REPLY_LIMIT_KEY,
    AI_REPLY_PROMPT_KEY,
    CATEGORIES_PLACEHOLDER,
    DEFAULT_CLASSIFY_PROMPT,
    DEFAULT_REPLY_PROMPT,
    REPLY_LIMIT_CHOICES,
    AiError,
    DeepSeekClient,
    load_ai_settings,
)
from tgbot.services.worker_commands import WorkerAction, send_worker_command
from tgbot.utils import emoji
from tgbot.utils.messages import edit_or_send

router = Router(name="admin_ai")

PROMPTS = {
    "classify": (AI_CLASSIFY_PROMPT_KEY, DEFAULT_CLASSIFY_PROMPT, "Промпт классификации"),
    "reply": (AI_REPLY_PROMPT_KEY, DEFAULT_REPLY_PROMPT, "Промпт отклика"),
}
PROMPT_MAX_LENGTH = 6000
PROMPT_PREVIEW = 3000


def format_spend(spend: AiSpend) -> str:
    return f"<b>{spend.calls}</b> запр. · {spend.tokens} ток. · <b>${spend.cost_usd:.4f}</b>"


def ai_menu_keyboard(enabled: bool, reply_limit: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [inline_button(
            "ИИ включён" if enabled else "ИИ выключен",
            AiAdminAction(action="toggle"),
            emoji=emoji.CHECK if enabled else emoji.CROSS,
            style="success" if enabled else "danger",
        )],
        [inline_button("Модель", AiAdminAction(action="models"), emoji=emoji.SETTINGS)],
        [
            inline_button("Промпт классификации", AiAdminAction(action="prompt", value="classify"), emoji=emoji.FILE),
            inline_button("Промпт отклика", AiAdminAction(action="prompt", value="reply"), emoji=emoji.WRITE),
        ],
        [inline_button(f"Откликов в день на юзера: {reply_limit}", AiAdminAction(action="limit"), emoji=emoji.PEOPLE)],
        [inline_button("Обновить", AiAdminAction(action="menu"), emoji=emoji.LOADING)],
        [back_button(AdminAction(section="home"))],
    ])


async def build_menu(repo: RequestRepo, config: Config, ai: DeepSeekClient) -> tuple[str, InlineKeyboardMarkup]:
    settings = await load_ai_settings(repo, config.deepseek)
    now = datetime.now(UTC)
    day, week = now - timedelta(days=1), now - timedelta(days=7)
    balance = await ai.get_balance() if ai.is_configured else None
    key_line = "" if ai.is_configured else (
        f"\n{emoji.CROSS} Не указан <code>[deepseek] api_key</code> в settings.ini — ИИ не заработает.\n"
    )
    text = (
        f"<b>{emoji.CODE} ИИ (DeepSeek)</b>\n{key_line}\n"
        f"Статус: <b>{'включён' if settings.enabled else 'выключен'}</b>\n"
        f"Модель: <code>{escape(settings.model)}</code>\n"
        f"Баланс: <b>{escape(balance) if balance else '—'}</b>\n\n"
        f"<b>Расход за сутки</b>\n"
        f"Классификация: {format_spend(await repo.ai_usage.spend(day, 'classify'))}\n"
        f"Отклики: {format_spend(await repo.ai_usage.spend(day, 'reply'))}\n\n"
        f"<b>За неделю:</b> {format_spend(await repo.ai_usage.spend(week))}\n\n"
        f"{emoji.INFO} Пока ИИ выключен, заказы отбираются по ключевым словам. "
        "Если на балансе DeepSeek кончатся деньги, ИИ выключится сам и придёт алерт."
    )
    return text, ai_menu_keyboard(settings.enabled, settings.reply_daily_limit)


@router.callback_query(AdminAction.filter(F.section == "ai"))
@router.callback_query(AiAdminAction.filter(F.action == "menu"))
async def callback_ai_menu(
    callback: CallbackQuery, repo: RequestRepo, config: Config, ai: DeepSeekClient, state: FSMContext
) -> None:
    await state.clear()
    await callback.answer()
    text, keyboard = await build_menu(repo, config, ai)
    await edit_or_send(callback, text, keyboard)


@router.callback_query(AiAdminAction.filter(F.action == "toggle"))
async def callback_toggle_ai(
    callback: CallbackQuery, repo: RequestRepo, redis: Redis, config: Config, ai: DeepSeekClient
) -> None:
    enabled = bool(await repo.settings.get(AI_ENABLED_KEY, False))
    if not enabled and not ai.is_configured:
        await callback.answer("Сначала укажите [deepseek] api_key в settings.ini и перезапустите бота", show_alert=True)
        return
    await repo.settings.set(AI_ENABLED_KEY, not enabled)
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await callback.answer("ИИ выключен" if enabled else "ИИ включён")
    text, keyboard = await build_menu(repo, config, ai)
    await edit_or_send(callback, text, keyboard)


@router.callback_query(AiAdminAction.filter(F.action == "models"))
async def callback_models(callback: CallbackQuery, repo: RequestRepo, config: Config, ai: DeepSeekClient) -> None:
    try:
        models = await ai.list_models()
    except AiError as error:
        await callback.answer(f"Не получил список моделей: {error.message}", show_alert=True)
        return
    current = (await load_ai_settings(repo, config.deepseek)).model
    models = [model for model in models if ":" not in model] or [current]
    rows = [
        [inline_button(
            model, AiAdminAction(action="model", value=model),
            emoji=emoji.CHECK if model == current else None, style="success" if model == current else None,
        )]
        for model in models
    ]
    rows.append([back_button(AiAdminAction(action="menu"))])
    await edit_or_send(
        callback,
        f"<b>{emoji.SETTINGS} Модель</b>\n\nСписок взят из DeepSeek. Для классификации хватает самой дешёвой.",
        InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(AiAdminAction.filter(F.action == "model"))
async def callback_choose_model(
    callback: CallbackQuery, callback_data: AiAdminAction, repo: RequestRepo, redis: Redis, config: Config,
    ai: DeepSeekClient,
) -> None:
    await repo.settings.set(AI_MODEL_KEY, callback_data.value)
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await callback.answer(f"Модель: {callback_data.value}")
    text, keyboard = await build_menu(repo, config, ai)
    await edit_or_send(callback, text, keyboard)


@router.callback_query(AiAdminAction.filter(F.action == "limit"))
async def callback_cycle_limit(callback: CallbackQuery, repo: RequestRepo, config: Config, ai: DeepSeekClient) -> None:
    current = (await load_ai_settings(repo, config.deepseek)).reply_daily_limit
    choices = list(REPLY_LIMIT_CHOICES)
    following = next((choice for choice in choices if choice > current), choices[0])
    await repo.settings.set(AI_REPLY_LIMIT_KEY, following)
    await callback.answer(f"Откликов в день: {following}")
    text, keyboard = await build_menu(repo, config, ai)
    await edit_or_send(callback, text, keyboard)


def prompt_keyboard(kind: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            inline_button("Изменить", AiAdminAction(action="prompt_edit", value=kind), emoji=emoji.PENCIL),
            inline_button("Сбросить", AiAdminAction(action="prompt_reset", value=kind), emoji=emoji.LOADING),
        ],
        [back_button(AiAdminAction(action="menu"))],
    ])


async def build_prompt_text(repo: RequestRepo, kind: str) -> str:
    key, default, title = PROMPTS[kind]
    prompt = str(await repo.settings.get(key, default))
    preview = prompt if len(prompt) <= PROMPT_PREVIEW else f"{prompt[:PROMPT_PREVIEW]}…"
    note = (
        f"\n\n{emoji.INFO} <code>{CATEGORIES_PLACEHOLDER}</code> заменится списком направлений. В промпте должно быть слово json."
        if kind == "classify" else ""
    )
    marker = " · стандартный" if prompt == default else " · изменён"
    return f"<b>{emoji.FILE} {title}</b>{marker}\n\n<blockquote expandable>{escape(preview)}</blockquote>{note}"


@router.callback_query(AiAdminAction.filter(F.action == "prompt"))
async def callback_prompt(callback: CallbackQuery, callback_data: AiAdminAction, repo: RequestRepo, state: FSMContext) -> None:
    await state.clear()
    await edit_or_send(callback, await build_prompt_text(repo, callback_data.value), prompt_keyboard(callback_data.value))
    await callback.answer()


@router.callback_query(AiAdminAction.filter(F.action == "prompt_edit"))
async def callback_prompt_edit(callback: CallbackQuery, callback_data: AiAdminAction, state: FSMContext) -> None:
    await state.set_state(EditAi.waiting_for_prompt)
    await state.update_data(prompt_kind=callback_data.value)
    await edit_or_send(
        callback,
        f"{emoji.PENCIL} Отправьте новый текст промпта целиком.",
        InlineKeyboardMarkup(inline_keyboard=[[
            inline_button("Отмена", AiAdminAction(action="prompt", value=callback_data.value), emoji=emoji.CROSS),
        ]]),
    )
    await callback.answer()


@router.message(EditAi.waiting_for_prompt, F.text, ~F.text.in_(MENU_TEXTS), ~F.text.startswith("/"))
async def process_prompt_input(message: Message, state: FSMContext, repo: RequestRepo, redis: Redis) -> None:
    kind = (await state.get_data()).get("prompt_kind", "classify")
    prompt = message.text.strip()
    if len(prompt) > PROMPT_MAX_LENGTH:
        await message.answer(f"{emoji.CROSS} Слишком длинно, до {PROMPT_MAX_LENGTH} символов.")
        return
    if kind == "classify" and "json" not in prompt.lower():
        await message.answer(f"{emoji.CROSS} В промпте классификации должно быть слово json и пример ответа — так требует DeepSeek.")
        return
    await repo.settings.set(PROMPTS[kind][0], prompt)
    await repo.session.commit()
    await state.clear()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await message.answer(f"{emoji.CHECK} Промпт сохранён.")
    await message.answer(await build_prompt_text(repo, kind), reply_markup=prompt_keyboard(kind))


@router.callback_query(AiAdminAction.filter(F.action == "prompt_reset"))
async def callback_prompt_reset(
    callback: CallbackQuery, callback_data: AiAdminAction, repo: RequestRepo, redis: Redis
) -> None:
    key, default, _ = PROMPTS[callback_data.value]
    await repo.settings.set(key, default)
    await repo.session.commit()
    await send_worker_command(redis, WorkerAction.RELOAD_RULES)
    await edit_or_send(callback, await build_prompt_text(repo, callback_data.value), prompt_keyboard(callback_data.value))
    await callback.answer("Вернул стандартный промпт")
