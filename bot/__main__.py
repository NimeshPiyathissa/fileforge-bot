"""Entry point: python -m bot"""
from __future__ import annotations

import asyncio
import logging
import sys
from logging.handlers import RotatingFileHandler

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent, LinkPreviewOptions

from bot.commands import bot_commands
from bot.config import config
from bot.db import create_database
from bot.handlers import build_router
from bot.handlers.middlewares import (
    CallbackDebounceMiddleware, ForceSubMiddleware, RateLimitMiddleware, UserMiddleware,
)
from bot.queue.manager import QueueManager
from bot.services.engine import detect_engine
from bot.services.tgclients import clients
from bot.utils.errors import RedactFilter, report_error

log = logging.getLogger("bot")


def setup_logging() -> None:
    config.log_file.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    redact = RedactFilter()
    file_handler = RotatingFileHandler(config.log_file, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8")
    stream_handler = logging.StreamHandler(sys.stdout)
    for handler in (file_handler, stream_handler):
        handler.setFormatter(fmt)
        handler.addFilter(redact)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = [file_handler, stream_handler]
    for noisy in ("aiogram.event", "pyrogram", "googleapiclient.discovery_cache"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def create_bot() -> Bot:
    session = AiohttpSession(timeout=3600)
    if config.local_api_url:
        session = AiohttpSession(api=TelegramAPIServer.from_base(config.local_api_url, is_local=True), timeout=3600)
    return Bot(
        token=config.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview=LinkPreviewOptions(is_disabled=True)),
    )


async def main() -> None:
    setup_logging()
    if not config.bot_token:
        raise SystemExit("BOT_TOKEN is not set")
    if not config.local_api_url and not (config.api_id and config.api_hash):
        raise SystemExit("USE_LOCAL_BOT_API=false needs API_ID and API_HASH: "
                         "Pyrofork moves the files (the cloud Bot API is limited to 20MB/50MB)")
    config.download_dir.mkdir(parents=True, exist_ok=True)
    from bot.services import disk

    disk.setup_temp_dir()

    db = create_database(config.mongo_uri, config.mongo_db)
    await db.connect()
    from bot.db.migrations import run_all

    await run_all(db)  # one-time, idempotent: removes plan / custom-bot data
    bot = create_bot()
    queue = QueueManager(bot, db)
    users_mw = UserMiddleware(db)

    dp = Dispatcher()
    dp["db"] = db
    dp["queue"] = queue
    dp["users_mw"] = users_mw
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(users_mw)
    rate = RateLimitMiddleware(config.rate_limit_per_minute)
    fsub = ForceSubMiddleware()
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(rate)
        observer.outer_middleware(fsub)
    dp.callback_query.outer_middleware(CallbackDebounceMiddleware())
    dp.include_router(build_router())

    @dp.errors()
    async def on_error(event: ErrorEvent) -> bool:
        log.error("Unhandled error: %s", event.exception, exc_info=event.exception)
        update = event.update
        context = f"update {update.update_id}"
        await report_error(bot, context, event.exception)
        cb = update.callback_query
        if cb is not None:
            try:
                await cb.answer("Something went wrong ❌")
            except Exception:  # noqa: BLE001
                pass
        return True

    @dp.startup()
    async def on_startup() -> None:
        me = await bot.get_me()
        queue.bot_username = me.username or ""
        await bot.set_my_commands(bot_commands())
        await detect_engine()
        from bot.queue.bulk import bulk_jobs
        from bot.services.capabilities import detect as detect_caps
        from bot.services.downloader.social import version as ytdlp_version

        bulk_jobs.attach(queue, db)
        try:
            await detect_caps()
        except Exception:  # noqa: BLE001 - the bot still runs; editor features report missing tools per task
            log.exception("ffmpeg capability check failed")
        log.info("yt-dlp %s", ytdlp_version())
        if not config.local_api_url:
            log.info("Cloud Bot API mode: file transfers go through Pyrofork (MTProto)")
            if await clients.bot() is None:
                log.error("Pyrofork could not start - files over 20MB (download) / 50MB (upload) will fail. "
                          "Check API_ID, API_HASH and that the pyrofork package is installed.")
        # leftovers of crashed tasks go before anything starts; folders of resuming tasks stay
        resuming = [str(d.get("_id")) for d in await db.pending_tasks()] if config.resume_tasks else []
        await asyncio.to_thread(disk.startup_cleanup, resuming)
        disk.attach(bot)
        from bot.utils.helpers import spawn

        spawn(disk.cleanup_loop(lambda: list(queue.tasks)), "disk-cleanup")
        if disk.low_space():
            log.warning("Low disk space: %s free", disk.format_size(disk.free_bytes()))
        await queue.resume()
        log.info("Started @%s", me.username)

    @dp.shutdown()
    async def on_shutdown() -> None:
        await queue.shutdown()
        await clients.stop_all()
        await db.close()

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit) as exc:
        if isinstance(exc, SystemExit) and exc.code not in (0, None):
            raise
