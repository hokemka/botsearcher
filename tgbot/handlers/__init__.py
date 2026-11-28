from aiogram import Router

from tgbot.handlers.admin import build_admin_router
from tgbot.handlers.user import build_user_router, fallback


def build_root_router() -> Router:
    router = Router(name="root")
    router.include_routers(build_admin_router(), build_user_router(), fallback.router)
    return router
