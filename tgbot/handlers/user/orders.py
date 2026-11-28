import logging

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from tgbot.database.models import User
from tgbot.database.repositories import RequestRepo
from tgbot.keyboards.callbacks import OrderAction
from tgbot.keyboards.orders import order_keyboard

logger = logging.getLogger(__name__)

router = Router(name="user_orders")

IRRELEVANT_FEEDBACK = "irrelevant"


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
