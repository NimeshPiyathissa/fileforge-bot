"""Flow A (Manual Rename Mode), links, torrents and PDF merge. Tasks start as soon as the name is known."""
from __future__ import annotations

import logging
import os

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Message

from bot import keyboards as K
from bot import texts as T
from bot.db.database import BaseDatabase
from bot.handlers.state import Pending, pending
from bot.queue.manager import QueueManager
from bot.queue.task import Task
from bot.services import user_limits
from bot.services.downloader import LINK_RE
from bot.utils.filename import (
    apply_template, build_final_name, is_extension_allowed, parse_name, split_ext, validate_filename,
)
from bot.utils.helpers import default_name, message_file, quote, safe_delete, safe_edit, send_temp
from bot.utils.progress import format_size

log = logging.getLogger(__name__)
router = Router(name="files")
router.message.filter(F.chat.type == ChatType.PRIVATE)

RENAME_TIMEOUT = 120
MERGE_TIMEOUT = 300


# ----------------------------------------------------------------------------
# Limits (the same for every user)
# ----------------------------------------------------------------------------
async def limit_error(db: BaseDatabase, queue: QueueManager, uid: int, size: int) -> str | None:
    """The message explaining why a new task can't start (task count or file size), or None."""
    from bot.services import disk

    limits = user_limits.current()
    full = disk.guard_error()
    if full:
        return full
    running = queue.count(uid)
    if running >= limits.max_tasks:
        return T.TASK_LIMIT.format(n=running, max=limits.max_tasks)
    if size and size > limits.max_size:
        return T.SIZE_LIMIT.format(size=format_size(size), max=format_size(limits.max_size))
    return None


async def check_limits(message: Message, db: BaseDatabase, queue: QueueManager, size: int) -> bool:
    error = await limit_error(db, queue, message.from_user.id, size)
    if error:
        await message.answer(error, reply_parameters=quote(message.message_id))
        return False
    return True


def auto_name(original: str, extra: dict) -> str | None:
    """Return the template-based name when AutoRename / Movie Template applies."""
    movie, auto = extra.get("movie_template"), extra.get("autorename")
    if movie and parse_name(original).is_movie:
        return apply_template(movie, original)
    if auto:
        return apply_template(auto, original)
    return None


# ----------------------------------------------------------------------------
# task start
# ----------------------------------------------------------------------------
async def proceed(bot: Bot, db: BaseDatabase, queue: QueueManager, draft: dict) -> Task:
    """The name is known: start the task right away."""
    return await start_task(queue, draft)


async def start_task(queue: QueueManager, draft: dict) -> Task:
    task = Task(
        user_id=draft["user_id"],
        chat_id=draft["chat_id"],
        first_name=draft["first_name"],
        source=draft["source"],
        message_id=draft["message_id"],
        new_name=draft.get("new_name") or "",
        original_name=draft.get("original_name") or "",
        file_size=draft.get("file_size") or 0,
        media_type=draft.get("media_type") or "document",
        file_id=draft.get("file_id"),
        link=draft.get("link"),
        merge_ids=list(draft.get("merge_ids") or []),
        auto_name=bool(draft.get("auto_name")),
        job=dict(draft.get("job") or {}),
    )
    await queue.add(task)
    return task


# ----------------------------------------------------------------------------
# Flow A — Manual Rename Mode
# ----------------------------------------------------------------------------
async def open_rename(bot: Bot, message: Message, draft: dict, current_name: str) -> None:
    uid = draft["user_id"]
    old = pending.pop(pending.renames, uid)
    if old is not None:
        await safe_delete(bot, old.chat_id, old.message_id)
    prompt = await bot.send_message(message.chat.id, T.rename_prompt(current_name),
                                    reply_parameters=quote(draft["message_id"]))
    chat_id = message.chat.id

    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, prompt.message_id)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_rename(Pending("rename", uid, chat_id, prompt.message_id, {"draft": draft}), RENAME_TIMEOUT, on_timeout)


async def handle_rename_reply(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, p: Pending) -> None:
    name = (message.text or "").strip()
    if not validate_filename(name):
        await message.answer(T.INVALID_FILENAME, reply_parameters=quote(message.message_id))
        return  # keep waiting
    if pending.pop(pending.renames, p.user_id) is not p:
        return  # already answered (a second quick reply must not start the task twice)
    settings = await db.get_settings(p.user_id)
    draft = dict(p.data["draft"])
    draft["new_name"] = build_final_name(name, settings["extra"])
    await safe_delete(bot, p.chat_id, p.message_id)
    await proceed(bot, db, queue, draft)


def _draft(message: Message, source: str, **extra) -> dict:
    return {
        "user_id": message.from_user.id,
        "chat_id": message.chat.id,
        "first_name": message.from_user.first_name,
        "source": source,
        "message_id": message.message_id,
        **extra,
    }


@router.message(F.document | F.video | F.audio | F.animation | F.voice | F.video_note)
async def on_file(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    found = message_file(message)
    if not found:
        return
    file_obj, kind = found
    original = default_name(file_obj, kind, message.message_id)
    size = getattr(file_obj, "file_size", 0) or 0
    settings = await db.get_settings(message.from_user.id)
    extra = settings["extra"]

    if not is_extension_allowed(original, extra):
        await message.answer(T.EXT_SKIPPED.format(ext=T.html.escape(split_ext(original)[1] or "?")),
                             reply_parameters=quote(message.message_id))
        return

    # PDF merge collection
    if (original.lower().endswith(".pdf") and settings["pdf"]["enabled"] and "merge" in settings["pdf"]["tools"]):
        await add_to_merge(message, bot, original, size)
        return

    if not await check_limits(message, db, queue, size):
        return

    draft = _draft(message, "tg", original_name=original, file_size=size, media_type=kind, file_id=file_obj.file_id)

    # .torrent files are mirrored, not renamed
    if original.lower().endswith(".torrent"):
        draft.update(link="torrent", auto_name=True, new_name="")
        await proceed(bot, db, queue, draft)
        return

    # File Mode (Extra Tools): Rename keeps the flow below unchanged; Editor / Ask apply to video and audio
    mode = extra.get("file_mode") or "Rename"
    if mode != "Rename" and is_media(original, kind):
        from bot.handlers import editor

        if mode == "Editor":
            await editor.open_editor(bot, db, message, file_obj, original, size, kind)
        else:
            await editor.open_quick_card(bot, message, draft, file_obj, original, size, kind)
        return

    await continue_rename(bot, db, queue, message, draft, original, extra)


def is_media(name: str, kind: str) -> bool:
    if kind in {"video", "audio", "animation", "video_note", "voice"}:
        return True
    ext = split_ext(name)[1].lower()
    from bot.services.video import AUDIO_EXTS, VIDEO_EXTS

    return ext in VIDEO_EXTS or ext in AUDIO_EXTS


async def continue_rename(bot: Bot, db: BaseDatabase, queue: QueueManager, message: Message, draft: dict,
                          original: str, extra: dict) -> None:
    """AutoRename / Movie template, otherwise Manual Rename Mode (the original Flow A)."""
    templated = auto_name(original, extra)
    if templated:
        draft["new_name"] = build_final_name(templated, extra)
        await proceed(bot, db, queue, draft)
        return
    await open_rename(bot, message, draft, original)


@router.message(F.text.regexp(LINK_RE))
async def on_link(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    if not await check_limits(message, db, queue, 0):
        return
    link = message.text.strip()
    draft = _draft(message, "link", link=link, auto_name=True, original_name=os.path.basename(link.split("?")[0])[:100],
                   new_name="")
    await proceed(bot, db, queue, draft)


# ----------------------------------------------------------------------------
# PDF merge
# ----------------------------------------------------------------------------
async def add_to_merge(message: Message, bot: Bot, name: str, size: int) -> None:
    uid = message.from_user.id
    chat_id = message.chat.id
    session = pending.merges.get(uid)
    if session is None:
        session = Pending("merge", uid, chat_id, None,
                          {"ids": [], "names": [], "size": 0, "first_name": message.from_user.first_name})
    session.data["ids"].append(message.message_id)
    session.data["names"].append(name)
    session.data["size"] += size
    text = T.merge_status(len(session.data["ids"]), session.data["names"])
    if session.message_id:
        await safe_edit(bot, chat_id, session.message_id, text, K.merge_kb())
    else:
        msg = await message.answer(text, reply_markup=K.merge_kb(), reply_parameters=quote(message.message_id))
        session.message_id = msg.message_id

    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, session.message_id)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_merge(session, MERGE_TIMEOUT, on_timeout)


@router.callback_query(F.data == "mg:now")
async def cb_merge_now(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    uid = cb.from_user.id
    session = pending.merges.get(uid)
    if session is None:
        await cb.answer(T.MENU_EXPIRED, show_alert=True)
        return
    if len(session.data["ids"]) < 2:
        await cb.answer("Send at least 2 PDFs to merge.", show_alert=True)
        return
    pending.pop(pending.merges, uid)  # before any await: a double tap must not merge twice
    await cb.answer()
    await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
    first_id = session.data["ids"][0]
    stem = split_ext(session.data["names"][0])[0]
    draft = {
        "user_id": uid, "chat_id": cb.message.chat.id, "first_name": cb.from_user.first_name, "source": "merge",
        "message_id": first_id, "merge_ids": session.data["ids"], "file_size": session.data["size"],
        "original_name": f"{stem}_merged.pdf",
    }
    settings = await db.get_settings(uid)
    templated = auto_name(draft["original_name"], settings["extra"])
    if templated:
        draft["new_name"] = build_final_name(templated, settings["extra"])
        await proceed(bot, db, queue, draft)
        return
    await open_rename(bot, cb.message, draft, draft["original_name"])


@router.callback_query(F.data == "mg:x")
async def cb_merge_close(cb: CallbackQuery, bot: Bot) -> None:
    pending.pop(pending.merges, cb.from_user.id)
    await cb.answer()
    await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
