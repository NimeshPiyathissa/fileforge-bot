"""One-time data migrations, run at start-up. Each one is idempotent: running it twice changes nothing."""
from __future__ import annotations

import logging

from bot.db.database import BaseDatabase

log = logging.getLogger(__name__)

# The bot became free and uploads only through the main bot: plan/subscription data, the daily-quota counter and
# the custom uploader bot (token, prompt preference) are deleted from every user.
REMOVED_USER_FIELDS = ("plan", "usage", "bot", "skip_bot_prompt")


async def drop_plans_and_custom_bots(db: BaseDatabase) -> int:
    changed = await db.unset_all_users(*REMOVED_USER_FIELDS)
    if changed:
        log.info("Migration: removed plan/custom-bot data from %d user(s)", changed)
    return changed


async def run_all(db: BaseDatabase) -> None:
    done = set(await db.get_kv("migrations") or [])
    # always safe to run again (only unsets fields), but skip the scan once it has completed
    if "2026-12-free-bot" not in done:
        await drop_plans_and_custom_bots(db)
        done.add("2026-12-free-bot")
        await db.set_kv("migrations", sorted(done))


async def _main() -> None:
    """python -m bot.db.migrations: run the migrations without starting the bot (used by `fileforge update`)."""
    from bot.config import config
    from bot.db import create_database

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    db = create_database(config.mongo_uri, config.mongo_db)
    await db.connect()
    try:
        await run_all(db)
    finally:
        await db.close()
    log.info("Migrations are up to date")


if __name__ == "__main__":
    import asyncio

    asyncio.run(_main())
