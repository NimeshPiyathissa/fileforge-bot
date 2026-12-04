"""Telegram helpers shared by every handler: mentions, safe edits/deletes, flood-wait handling."""
from __future__ import annotations

import asyncio
import html
import logging
from typing import Any, Awaitable, Callable, TypeVar

from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNotFound,
    TelegramRetryAfter,
)
from aiogram.types import InlineKeyboardMarkup, Message, ReplyParameters

log = logging.getLogger(__name__)
T = TypeVar("T")


def mention(user_id: int, first_name: str | None) -> str:
    name = html.escape(first_name or "User")
    return f'<a href="tg://user?id={user_id}">{name}</a>'


def esc(value: Any) -> str:
    return html.escape(str(value))


def quote(message_id: int | None) -> ReplyParameters | None:
    """Reply parameters that quote the triggering message (grey quote header)."""
    if not message_id:
        return None
    return ReplyParameters(message_id=message_id, allow_sending_without_reply=True)


async def with_flood_wait(func: Callable[[], Awaitable[T]], retries: int = 3) -> T | None:
    """Run a Bot API call, sleeping through flood waits. Returns None on 'not modified'."""
    for attempt in range(retries + 1):
        try:
            return await func()
        except TelegramRetryAfter as exc:
            if attempt >= retries:
                raise
            await asyncio.sleep(exc.retry_after + 0.5)
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc).lower():
                return None
            raise
    return None


async def safe_edit(
    bot: Bot,
    chat_id: int,
    message_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """Edit a message in place; silently ignores 'not modified', flood waits and vanished messages."""
    try:
        await with_flood_wait(
            lambda: bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=text,
                reply_markup=reply_markup,
                link_preview_options=None,
            )
        )
        return True
    except (TelegramBadRequest, TelegramNotFound, TelegramForbiddenError, TelegramRetryAfter) as exc:
        log.debug("safe_edit failed: %s", exc)
        return False


async def safe_delete(bot: Bot, chat_id: int, message_id: int | None) -> bool:
    if not message_id:
        return False
    try:
        await with_flood_wait(lambda: bot.delete_message(chat_id=chat_id, message_id=message_id))
        return True
    except Exception as exc:  # noqa: BLE001 - deleting is best-effort
        log.debug("safe_delete failed: %s", exc)
        return False


async def delete_later(bot: Bot, chat_id: int, message_id: int, delay: float) -> None:
    await asyncio.sleep(delay)
    await safe_delete(bot, chat_id, message_id)


def spawn(coro: Awaitable[Any], name: str | None = None) -> asyncio.Task:
    """Fire-and-forget task that keeps a strong reference and logs failures."""
    task = asyncio.ensure_future(coro)
    _background.add(task)

    def _done(t: asyncio.Task) -> None:
        _background.discard(t)
        if not t.cancelled() and t.exception():
            log.error("background task %s failed", name or t, exc_info=t.exception())

    task.add_done_callback(_done)
    return task


_background: set[asyncio.Task] = set()


async def send_temp(bot: Bot, chat_id: int, text: str, delay: float = 5.0, reply_to: int | None = None) -> None:
    """Send a short notice that auto-deletes (e.g. 'Timeout ⏰')."""
    try:
        msg = await with_flood_wait(
            lambda: bot.send_message(chat_id, text, reply_parameters=quote(reply_to))
        )
    except Exception as exc:  # noqa: BLE001
        log.debug("send_temp failed: %s", exc)
        return
    if msg:
        spawn(delete_later(bot, chat_id, msg.message_id, delay), "temp-delete")


def message_file(message: Message) -> tuple[Any, str] | None:
    """Return (file object, media type) for document/video/audio/voice/animation messages."""
    for kind in ("document", "video", "audio", "animation", "voice", "video_note"):
        obj = getattr(message, kind, None)
        if obj is not None:
            return obj, kind
    return None


def default_name(file_obj: Any, kind: str, message_id: int) -> str:
    name = getattr(file_obj, "file_name", None)
    if name:
        return name
    mime = getattr(file_obj, "mime_type", "") or ""
    ext = {
        "video": "mp4",
        "animation": "mp4",
        "video_note": "mp4",
        "voice": "ogg",
        "audio": (mime.split("/")[-1] if "/" in mime else "mp3").replace("mpeg", "mp3"),
    }.get(kind, mime.split("/")[-1] if "/" in mime else "bin")
    return f"{kind}_{message_id}.{ext}"
