"""Routes the user's next message to whichever prompt is waiting for it."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import Message

from bot.db.database import BaseDatabase
import asyncio
from collections import defaultdict

from bot.handlers import files, settings
from bot.handlers.state import pending
from bot.queue.manager import QueueManager

router = Router(name="inputs")
# one reply at a time per user: two quick messages must not both answer the same prompt (and start a task twice)
_locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock)
router.message.filter(F.chat.type == ChatType.PRIVATE)


def _is_command(message: Message) -> bool:
    return bool(message.text and message.text.startswith("/"))


def _waiting(message: Message) -> bool:
    if message.from_user is None or _is_command(message):
        return False
    uid = message.from_user.id
    if uid in pending.inputs:
        return True
    return uid in pending.renames and bool(message.text)


@router.message(_waiting)
async def on_input(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    uid = message.from_user.id
    async with _locks[uid]:
        await _route(message, bot, db, queue, uid)


async def _route(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, uid: int) -> None:
    p = pending.inputs.get(uid)  # read again inside the lock: an earlier reply may have answered it
    if p is not None:
        if p.kind == "setting":
            await settings.handle_setting_input(message, bot, db, p)
        elif p.kind == "edit":
            from bot.handlers import editor

            await editor.handle_input(message, bot, db, queue, p)
        elif p.kind == "font":
            from bot.handlers import fonts

            await fonts.handle_upload(message, bot, db, p)
        elif p.kind == "dl":
            from bot.handlers import downloader

            await downloader.handle_prompt(message, bot, db, queue, p)
        elif p.kind == "cookies":
            from bot.handlers import downloader

            await downloader.handle_cookies(message, bot, db, p)
        return
    p = pending.renames.get(uid)
    if p is not None and message.text:
        await files.handle_rename_reply(message, bot, db, queue, p)
