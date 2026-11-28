import asyncio
import logging
import signal

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode

from config import load_config
from tgbot.database.engine import create_engine, create_sessionmaker
from tgbot.services.ai import DeepSeekClient
from tgbot.services.worker_commands import WORKER_HEARTBEAT_KEY
from tgbot.utils.logging import setup_logging
from tgbot.utils.redis import create_redis
from userbot.chats import ChatManager
from userbot.commands import listen_commands, send_heartbeats
from userbot.health import HEALTH_CHECK_INTERVAL, StatusRecorder
from userbot.listener import MessageListener
from userbot.pool import AccountPool
from userbot.processor import OrderProcessor

logger = logging.getLogger(__name__)


async def main() -> None:
    setup_logging()
    logging.getLogger("telethon").setLevel(logging.WARNING)
    config = load_config()
    config.telethon.sessions_dir.mkdir(parents=True, exist_ok=True)

    engine = create_engine(config.database)
    sessionmaker = create_sessionmaker(engine)
    redis = create_redis(config.redis.url)
    bot = Bot(
        token=config.bot.token,
        session=AiohttpSession(proxy=config.bot.proxy) if config.bot.proxy else None,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True),
    )
    listener = MessageListener(redis)
    pool = AccountPool(
        config=config,
        sessionmaker=sessionmaker,
        recorder=StatusRecorder(sessionmaker, bot, config),
        listener=listener,
    )
    chats = ChatManager(pool=pool, sessionmaker=sessionmaker, listener=listener)
    processor = OrderProcessor(
        redis=redis, sessionmaker=sessionmaker, bot=bot, config=config, ai=DeepSeekClient(config.deepseek)
    )
    await chats.refresh_listened()

    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for stop_signal in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(stop_signal, stop_event.set)

    background = [
        asyncio.create_task(listen_commands(redis, pool, chats, processor), name="worker-commands"),
        asyncio.create_task(chats.run(), name="worker-chats"),
        asyncio.create_task(processor.run(), name="worker-processor"),
        asyncio.create_task(processor.run_deliveries(), name="worker-deliveries"),
        asyncio.create_task(processor.run_delayed_deliveries(), name="worker-delayed-deliveries"),
        asyncio.create_task(processor.run_counters_flush(), name="worker-counters"),
        asyncio.create_task(send_heartbeats(redis, pool), name="worker-heartbeat"),
        asyncio.create_task(pool.run_health_loop(HEALTH_CHECK_INTERVAL), name="worker-health"),
    ]
    logger.info("Worker started")
    try:
        await pool.start_all()
        await stop_event.wait()
    finally:
        logger.info("Worker stopping")
        for task in background:
            task.cancel()
        await asyncio.gather(*background, return_exceptions=True)
        await processor.flush_counters()
        await chats.flush_read_counters()
        await pool.shutdown()
        await redis.delete(WORKER_HEARTBEAT_KEY)
        await redis.aclose()
        await bot.session.close()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
