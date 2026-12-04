"""/list, /clearall, /status (/s) and the progress card Refresh button."""
from __future__ import annotations

import time

import psutil
from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.handlers.state import pending
from bot.queue.manager import QueueManager
from bot.services.engine import engine_label
from bot.utils.helpers import mention, quote, safe_delete, safe_edit
from bot.utils.progress import format_size, format_speed, format_time

router = Router(name="tasks")
STARTED = time.time()


def queue_rows(queue: QueueManager, user_id: int) -> list[tuple[str, str, str]]:
    return [(t.id, t.stage, t.display_name) for t in queue.user_tasks(user_id)]


@router.message(Command("list"))
async def cmd_list(message: Message, queue: QueueManager) -> None:
    rows = queue_rows(queue, message.from_user.id)
    await message.answer(T.queue_list(mention(message.from_user.id, message.from_user.first_name), rows),
                         reply_markup=K.queue_kb(rows), reply_parameters=quote(message.message_id))


async def _rerender_list(cb: CallbackQuery, queue: QueueManager) -> None:
    from bot.handlers.home import is_home

    rows = queue_rows(queue, cb.from_user.id)
    home = is_home(cb.message.chat.id, cb.message.message_id)
    await safe_edit(cb.bot, cb.message.chat.id, cb.message.message_id,
                    T.queue_list(mention(cb.from_user.id, cb.from_user.first_name), rows), K.queue_kb(rows, home))


@router.callback_query(F.data.startswith("ls:c:"))
async def cb_cancel_one(cb: CallbackQuery, queue: QueueManager) -> None:
    ok = await queue.cancel(cb.data.split(":", 2)[2], cb.from_user.id)
    await cb.answer("Cancelled ✅" if ok else T.TASK_NOT_FOUND)
    await _rerender_list(cb, queue)


@router.callback_query(F.data == "ls:all")
async def cb_cancel_all(cb: CallbackQuery, queue: QueueManager) -> None:
    n = await queue.cancel_all(cb.from_user.id)
    await cb.answer(f"Cancelled {n} task(s) ✅")
    await _rerender_list(cb, queue)


async def clear_user_state(bot: Bot, uid: int) -> None:
    """Forget everything the user is in the middle of: prompts, rename, PDF merge, editor sessions (incl. video
    merge collecting), quality pickers, Drive selections, bulk jobs not started yet, font uploads."""
    for p in pending.clear_user(uid):
        if p.message_id:
            await safe_delete(bot, p.chat_id, p.message_id)
    from bot.handlers import downloader, editor

    for s in [s for s in editor.sessions.values() if s.user_id == uid]:
        editor.sessions.pop(s.sid, None)
        await safe_delete(bot, s.chat_id, s.menu_id)
    downloader.forget_user(uid)
    from bot.queue.bulk import bulk_jobs

    for bid, job in list(bulk_jobs.jobs.items()):
        if job.user_id == uid and not job.started:
            bulk_jobs.jobs.pop(bid, None)
            await safe_delete(bot, job.chat_id, job.card_id)


@router.message(Command("clearall"))
async def cmd_clearall(message: Message, bot: Bot, queue: QueueManager) -> None:
    uid = message.from_user.id
    await clear_user_state(bot, uid)
    await queue.clear(uid)
    await message.answer(T.CLEARED, reply_parameters=quote(message.message_id))


@router.callback_query(F.data.startswith("rf:"))
async def cb_refresh(cb: CallbackQuery, queue: QueueManager) -> None:
    card_id = cb.data.split(":", 1)[1]
    ok = await queue.refresh(cb.from_user.id, card_id)
    await cb.answer(None if ok else T.PLEASE_WAIT)


def status_data(queue: QueueManager) -> dict:
    from bot.services import user_limits

    limits = user_limits.current()
    disk = psutil.disk_usage(str(config.download_dir if config.download_dir.exists() else "/"))
    dl, ul = queue.speeds()
    return {
        "max_size": format_size(limits.max_size),
        "max_tasks": limits.max_tasks,
        "max_bulk": limits.max_bulk,
        "parallel": limits.parallel_downloads,
        "encodes": limits.max_encodes,
        "max_duration": format_time(limits.max_edit_duration),
        "cpu": psutil.cpu_percent(interval=None),
        "ram": psutil.virtual_memory().percent,
        "disk": disk.percent,
        "disk_used": format_size(disk.used),
        "disk_total": format_size(disk.total),
        "disk_free": format_size(disk.free),
        "disk_low": bool(config.min_free_disk and disk.free < config.min_free_disk),
        "uptime": format_time(time.time() - STARTED),
        "active": len(queue.active),
        "queued": len(queue.queued),
        "dl": format_speed(dl),
        "ul": format_speed(ul),
        "engine": engine_label(),
        "version": config.bot_version,
    }


@router.message(Command("status", "s"))
async def cmd_status(message: Message, queue: QueueManager) -> None:
    from bot.handlers.home import status_kb

    await message.answer(T.status_text(status_data(queue)), reply_markup=status_kb(False),
                         reply_parameters=quote(message.message_id))


@router.callback_query(F.data == "st:rf")
async def cb_status_refresh(cb: CallbackQuery, queue: QueueManager) -> None:
    from bot.handlers.home import is_home, status_kb

    await cb.answer()
    home = is_home(cb.message.chat.id, cb.message.message_id)
    await safe_edit(cb.bot, cb.message.chat.id, cb.message.message_id, T.status_text(status_data(queue)),
                    status_kb(home))
