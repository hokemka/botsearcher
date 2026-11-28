from aiogram import Router

from tgbot.filters.admin import IsAdmin
from tgbot.handlers.admin import (
    accounts,
    ai,
    accounts_add,
    broadcast,
    categories,
    chats,
    filters,
    panel,
    proxies,
    stats,
    tariffs,
    users,
)


def build_admin_router() -> Router:
    router = Router(name="admin")
    router.message.filter(IsAdmin())
    router.callback_query.filter(IsAdmin())
    router.include_routers(
        panel.router,
        stats.router,
        users.router,
        broadcast.router,
        accounts.router,
        accounts_add.router,
        chats.router,
        proxies.router,
        filters.router,
        categories.router,
        ai.router,
        tariffs.router,
    )
    return router
