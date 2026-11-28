from aiogram import Router

from tgbot.handlers.user import categories, info, profile, start


def build_user_router() -> Router:
    router = Router(name="user")
    router.include_routers(start.router, profile.router, categories.router, info.router)
    return router
