"""Owner-only: /broadcast, /stats, /ban, /unban, /restart, /logs."""
from __future__ import annotations

import asyncio
import logging
import os
import sys

from aiogram import Bot, Router
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject, Filter
from aiogram.types import FSInputFile, Message

from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.handlers.middlewares import UserMiddleware
from bot.queue.manager import QueueManager
from bot.utils.helpers import quote

log = logging.getLogger(__name__)
RESTART_EXIT_CODE = 3  # run.bat restarts the bot when it exits with this code
router = Router(name="owner")


class IsOwner(Filter):
    async def __call__(self, message: Message) -> bool:
        if message.from_user and config.is_owner(message.from_user.id):
            return True
        return False


router.message.filter(IsOwner())


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: BaseDatabase, queue: QueueManager) -> None:
    data = {
        "users": await db.count_users(),
        "banned": await db.count_users({"banned": True}),
        "active": len(queue.tasks),
        "done_today": await db.bot_done_today(),
    }
    await message.answer(T.stats_text(data), reply_parameters=quote(message.message_id))


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, bot: Bot, db: BaseDatabase) -> None:
    src = message.reply_to_message
    if src is None:
        await message.answer("Reply to a message with /broadcast.")
        return
    status = await message.answer("📣 Broadcasting…")
    ok = failed = blocked = 0
    async for uid in db.iter_user_ids():
        for _ in range(3):
            try:
                await bot.copy_message(uid, src.chat.id, src.message_id)
                ok += 1
                break
            except TelegramRetryAfter as exc:
                await asyncio.sleep(exc.retry_after + 1)
            except TelegramForbiddenError:
                blocked += 1
                break
            except Exception:  # noqa: BLE001
                failed += 1
                break
        await asyncio.sleep(0.05)
    await status.edit_text(T.broadcast_done(ok, failed, blocked))


async def _set_ban(message: Message, command: CommandObject, db: BaseDatabase, users_mw: UserMiddleware,
                   banned: bool) -> None:
    arg = (command.args or "").strip()
    if not arg.lstrip("-").isdigit():
        await message.answer(f"Usage: <code>/{'ban' if banned else 'unban'} user_id</code>")
        return
    uid = int(arg)
    if config.is_owner(uid):
        await message.answer("❌ Owners can't be banned.")
        return
    await db.update_user(uid, {"banned": banned})
    users_mw.forget(uid)
    await message.answer(f"✅ <code>{uid}</code> {'banned' if banned else 'unbanned'}.")


@router.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject, db: BaseDatabase, users_mw: UserMiddleware,
                  queue: QueueManager) -> None:
    await _set_ban(message, command, db, users_mw, True)
    if (command.args or "").strip().isdigit():
        await queue.cancel_all(int(command.args.strip()))


@router.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject, db: BaseDatabase, users_mw: UserMiddleware) -> None:
    await _set_ban(message, command, db, users_mw, False)


@router.message(Command("restart"))
async def cmd_restart(message: Message, bot: Bot, queue: QueueManager) -> None:
    await message.answer("♻️ Restarting…")
    await queue.shutdown()
    await bot.session.close()
    log.info("Restart requested by %s", message.from_user.id)
    if os.name == "nt":
        # execv on Windows spawns a detached child and the console loses it; run.bat restarts on exit code 3
        os._exit(RESTART_EXIT_CODE)
    os.execv(sys.executable, [sys.executable, "-m", "bot"])


@router.message(Command("logs"))
async def cmd_logs(message: Message) -> None:
    if not config.log_file.exists():
        await message.answer("No log file yet.")
        return
    await message.answer_document(FSInputFile(config.log_file, filename="bot.log"),
                                  reply_parameters=quote(message.message_id))
