import logging
from datetime import UTC, datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from config import Config
from tgbot.database.models import AiUsage, User
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.callbacks import OrderAction
from tgbot.keyboards.orders import COPY_TEXT_LIMIT, ai_reply_keyboard, order_keyboard
from tgbot.services.ai import AI_ENABLED_KEY, AiError, DeepSeekClient, build_reply_request, load_ai_settings
from tgbot.services.notifications import notify_admins
from tgbot.services.subscriptions import is_pro
from tgbot.utils import emoji

logger = logging.getLogger(__name__)

router = Router(name="user_orders")

IRRELEVANT_FEEDBACK = "irrelevant"
AI_KIND_REPLY = "reply"


@router.callback_query(OrderAction.filter(F.action == "irrelevant"))
async def callback_order_irrelevant(
    callback: CallbackQuery, callback_data: OrderAction, user: User, repo: RequestRepo
) -> None:
    await repo.orders.set_feedback(callback_data.order_id, user.id, IRRELEVANT_FEEDBACK)
    order = await repo.orders.get(callback_data.order_id)
    if isinstance(callback.message, Message):
        markup: InlineKeyboardMarkup | None = (
            order_keyboard(order.id, order.link, with_feedback=False) if order and order.link else None
        )
        try:
            await callback.message.edit_reply_markup(reply_markup=markup)
        except TelegramBadRequest as error:
            logger.debug("Cannot update order keyboard: %s", error.message)
    await callback.answer("Спасибо, учту. Уточнить подбор можно минус-словами в профиле.")


def start_of_day(config: Config) -> datetime:
    now = datetime.now(config.bot.timezone)
    return now.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


@router.callback_query(OrderAction.filter(F.action == "reply"))
async def callback_generate_reply(
    callback: CallbackQuery,
    callback_data: OrderAction,
    user: User,
    repo: RequestRepo,
    config: Config,
    bot: Bot,
    ai: DeepSeekClient,
) -> None:
    settings = await load_ai_settings(repo, config.deepseek)
    if not settings.enabled or not ai.is_configured:
        await callback.answer("ИИ-отклики сейчас выключены", show_alert=True)
        return
    if not await is_pro(repo, user.id):
        await callback.answer("ИИ-отклики доступны на Pro. Оформить — в разделе «Подписка».", show_alert=True)
        return
    order = await repo.orders.get(callback_data.order_id)
    if order is None:
        await callback.answer("Заказ уже удалён", show_alert=True)
        return
    used = await repo.ai_usage.count_for_user(user.id, AI_KIND_REPLY, start_of_day(config))
    if used >= settings.reply_daily_limit:
        await callback.answer(
            f"На сегодня отклики закончились (лимит: {settings.reply_daily_limit}). Завтра снова можно.",
            show_alert=True,
        )
        return

    await callback.answer("Пишу отклик…")
    profile = await repo.profiles.get(user.id)
    directions = await repo.categories.selected_titles(user.id)
    try:
        reply, usage = await ai.generate_reply(
            settings.model,
            settings.reply_prompt,
            build_reply_request(order.text, directions, profile.about),
            user_tag=str(user.id),
        )
    except AiError as error:
        if error.disables_ai:
            await repo.settings.set(AI_ENABLED_KEY, False)
            await notify_admins(bot, config.bot.admin_ids, f"{emoji.BELL} <b>ИИ выключен:</b> {error.message}.")
        await bot.send_message(user.id, f"{emoji.CROSS} Не получилось написать отклик, попробуйте позже.")
        return

    await repo.ai_usage.add(AiUsage(
        kind=AI_KIND_REPLY,
        model=usage.model,
        user_id=user.id,
        order_id=order.id,
        prompt_tokens=usage.prompt_tokens,
        cache_hit_tokens=usage.cache_hit_tokens,
        completion_tokens=usage.completion_tokens,
        cost_usd=usage.cost_usd,
    ))
    left = settings.reply_daily_limit - used - 1
    hint = "" if len(reply) <= COPY_TEXT_LIMIT else "\n<i>Нажмите на блок с текстом, чтобы скопировать.</i>"
    about_hint = "" if profile.about else f"\n\n{emoji.INFO} Заполните «О себе» в профиле — отклики станут точнее."
    await bot.send_message(
        user.id,
        f"{emoji.WRITE} <b>Отклик готов</b> · осталось сегодня: {left}\n\n<pre>{escape(reply)}</pre>{hint}{about_hint}",
        reply_markup=ai_reply_keyboard(order.id, reply, order.link),
    )
