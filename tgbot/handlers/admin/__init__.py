from aiogram import Router

from tgbot.filters.admin import IsAdmin
from tgbot.handlers.admin import panel, proxies


def build_admin_router() -> Router:
    router = Router(name="admin")
    router.message.filter(IsAdmin())
    router.callback_query.filter(IsAdmin())
    router.include_routers(panel.router, proxies.router)
    return router
