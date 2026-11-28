import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import DefaultKeyBuilder, RedisStorage

from config import load_config
from tgbot.database.engine import create_engine, create_sessionmaker
from tgbot.handlers import build_root_router
from tgbot.middlewares import register_middlewares
from tgbot.services.ai import DeepSeekClient
from tgbot.services.billing_jobs import run_billing_jobs
from tgbot.services.cryptopay import CryptoPayClient
from tgbot.utils.commands import set_bot_commands
from tgbot.utils.logging import setup_logging
from tgbot.utils.redis import create_redis
from userbot.auth import LoginManager

logger = logging.getLogger(__name__)


async def main() -> None:
    setup_logging()
    config = load_config()

    engine = create_engine(config.database)
    sessionmaker = create_sessionmaker(engine)
    redis = create_redis(config.redis.url)
    storage = RedisStorage(redis, key_builder=DefaultKeyBuilder(prefix="fsm", with_destiny=True))

    bot = Bot(
        token=config.bot.token,
        session=AiohttpSession(proxy=config.bot.proxy) if config.bot.proxy else None,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    login_manager = LoginManager(config.telethon)
    cryptopay = CryptoPayClient(config.cryptobot)
    dp = Dispatcher(
        storage=storage,
        config=config,
        redis=redis,
        sessionmaker=sessionmaker,
        login_manager=login_manager,
        ai=DeepSeekClient(config.deepseek),
        cryptopay=cryptopay,
    )
    register_middlewares(dp, sessionmaker)
    dp.include_router(build_root_router())

    billing_task: asyncio.Task | None = None
    try:
        await set_bot_commands(bot, config)
        me = await bot.get_me()
        logger.info("Bot @%s started", me.username)
        logger.info("Premium emoji in messages and buttons render only if the bot owner has Telegram Premium")
        billing_task = asyncio.create_task(run_billing_jobs(bot, sessionmaker, cryptopay, config), name="billing-jobs")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        if billing_task is not None:
            billing_task.cancel()
        await login_manager.close()
        await bot.session.close()
        await redis.aclose()
        await engine.dispose()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped")
