"""Telegram uploads: the main bot (MTProto with progress, Bot API fallback) for files up to 2GB, and the
Telegram Premium account in PREMIUM_SESSION for 2GB-4GB (uploaded to DUMP_CHANNEL, then copied by the bot)."""
from __future__ import annotations

import html
import inspect
import logging
import os
from dataclasses import dataclass
from typing import Any

from aiogram import Bot
from aiogram.types import FSInputFile

from bot.config import config
from bot.queue.task import Task
from bot.services import video as V
from bot.services.tgclients import clients
from bot.utils.helpers import quote, with_flood_wait
from bot.utils.progress import format_size, format_time

log = logging.getLogger(__name__)
BOT_LIMIT = 2000 * 1024 * 1024  # Telegram limit for bots / non-premium accounts


class UploadError(RuntimeError):
    pass


@dataclass
class TgOptions:
    caption: str
    thumb: str | None
    as_document: bool
    spoiler: bool
    caption_above: bool
    upload_chat: int | str | None
    title: str | None = None  # audio tags shown by Telegram's player
    performer: str | None = None


CAPTION_LIMIT = 1024  # bots can't send longer media captions


def build_caption(template: str | None, name: str, size: int, duration: float = 0,
                  original: str | None = None) -> str:
    """TG Tools caption template, or the filename in <code>. `original` is the post's own caption (social media);
    it fills {original_caption} and is used as-is when no template is set."""
    stem_ext = name.rsplit(".", 1)
    ext = stem_ext[1] if len(stem_ext) == 2 else ""
    if not template:
        return html.escape(original) if original else f"<code>{html.escape(name)}</code>"
    values = {
        "filename": html.escape(name),
        "size": format_size(size),
        "ext": html.escape(ext),
        "duration": format_time(duration) if duration else "-",
        "original_caption": html.escape(original or ""),
    }
    out = template
    for key, value in values.items():
        out = out.replace("{" + key + "}", value)
    return out


def split_caption(text: str, limit: int = CAPTION_LIMIT) -> tuple[str, str]:
    """(caption, rest): cut at a word boundary (never inside an HTML entity or tag) when longer than `limit`."""
    if len(text) <= limit:
        return text, ""
    cut = text.rfind("\n", 0, limit + 1)
    if cut < limit * 0.5:
        cut = text.rfind(" ", 0, limit + 1)
    if cut < limit * 0.5:
        cut = limit
    head = text[:cut]
    # don't split "&amp;" or "<b>"
    amp, semi = head.rfind("&"), head.rfind(";")
    if amp > semi:
        cut = amp
    lt, gt = head.rfind("<"), head.rfind(">")
    if lt > gt:
        cut = min(cut, lt)
    return text[:cut].rstrip(), text[cut:].lstrip()


def chunk_text(text: str, limit: int = 4096) -> list[str]:
    parts = []
    while text:
        head, text = split_caption(text, limit)
        parts.append(head)
    return parts


def _media_kind(path: str, as_document: bool, size: int) -> str:
    if as_document:
        return "document"
    ext = V.ext_of(path)
    if ext in V.VIDEO_EXTS:
        return "video"
    if ext in V.AUDIO_EXTS:
        return "audio"
    if ext in V.IMAGE_EXTS and size <= 10 * 1024 * 1024:
        return "photo"
    return "document"


def _filter_kwargs(func: Any, kwargs: dict) -> dict:
    try:
        params = inspect.signature(func).parameters
    except (TypeError, ValueError):
        return kwargs
    return {k: v for k, v in kwargs.items() if k in params and v is not None}


def _progress(task: Task):
    async def cb(current: int, total: int) -> None:
        try:
            task.report(current, total)
        except Exception:  # noqa: BLE001
            pass

    return cb


async def _mtproto_send(client: Any, chat_id: int | str, path: str, opts: TgOptions, task: Task,
                        reply_to: int | None, meta: V.MediaInfo) -> Any:
    from pyrogram import enums

    size = os.path.getsize(path)
    kind = _media_kind(path, opts.as_document, size)
    common: dict[str, Any] = {
        "chat_id": chat_id,
        "caption": opts.caption,
        "parse_mode": enums.ParseMode.HTML,
        "progress": _progress(task),
    }
    if reply_to:
        common["reply_to_message_id"] = reply_to
    if opts.caption_above:
        common["show_caption_above_media"] = True
        common["invert_media"] = True
    name = os.path.basename(path)
    if kind == "video":
        func = client.send_video
        kwargs = {**common, "video": path, "file_name": name, "duration": int(meta.duration), "width": meta.width,
                  "height": meta.height, "thumb": opts.thumb, "supports_streaming": True,
                  "has_spoiler": opts.spoiler or None}
    elif kind == "audio":
        func = client.send_audio
        kwargs = {**common, "audio": path, "file_name": name, "duration": int(meta.duration), "thumb": opts.thumb,
                  "title": opts.title, "performer": opts.performer}
    elif kind == "photo":
        func = client.send_photo
        kwargs = {**common, "photo": path, "has_spoiler": opts.spoiler or None}
    else:
        func = client.send_document
        kwargs = {**common, "document": path, "file_name": name, "thumb": opts.thumb, "force_document": True}
    params = inspect.signature(func).parameters
    if reply_to and "reply_to_message_id" not in params and "reply_parameters" in params:
        from pyrogram.types import ReplyParameters

        kwargs.pop("reply_to_message_id", None)
        kwargs["reply_parameters"] = ReplyParameters(message_id=reply_to)
    return await func(**_filter_kwargs(func, kwargs))


async def _botapi_send(bot: Bot, chat_id: int, path: str, opts: TgOptions, reply_to: int | None,
                       meta: V.MediaInfo) -> int:
    size = os.path.getsize(path)
    kind = _media_kind(path, opts.as_document, size)
    name = os.path.basename(path)
    file = FSInputFile(path, filename=name)
    thumb = FSInputFile(opts.thumb) if opts.thumb else None
    common = {"chat_id": chat_id, "caption": opts.caption, "reply_parameters": quote(reply_to),
              "show_caption_above_media": opts.caption_above or None}
    if kind == "video":
        msg = await bot.send_video(video=file, duration=int(meta.duration) or None, width=meta.width or None,
                                   height=meta.height or None, thumbnail=thumb, supports_streaming=True,
                                   has_spoiler=opts.spoiler or None, request_timeout=3600, **common)
    elif kind == "audio":
        common.pop("show_caption_above_media")
        msg = await bot.send_audio(audio=file, duration=int(meta.duration) or None, thumbnail=thumb,
                                   title=opts.title, performer=opts.performer, request_timeout=3600, **common)
    elif kind == "photo":
        msg = await bot.send_photo(photo=file, has_spoiler=opts.spoiler or None, request_timeout=3600, **common)
    else:
        common.pop("show_caption_above_media")
        msg = await bot.send_document(document=file, thumbnail=thumb, disable_content_type_detection=True,
                                      request_timeout=3600, **common)
    return msg.message_id


async def _flood_retry(func, *args, **kwargs):
    """Run an MTProto call, sleeping through FloodWait (Pyrogram raises it when the wait is above its threshold)."""
    import asyncio

    for attempt in range(5):
        try:
            return await func(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            wait = getattr(exc, "value", None) if exc.__class__.__name__ in {"FloodWait", "FloodPremiumWait"} else None
            if wait is None or attempt == 4:
                raise
            log.info("FloodWait %ss while uploading", wait)
            await asyncio.sleep(int(wait) + 1)
    return None


async def upload_telegram(bot: Bot, task: Task, path: str, opts: TgOptions) -> int | None:
    """Upload one file as a reply to the user's message. Returns the sent message id (None when unknown)."""
    size = os.path.getsize(path)
    meta = await V.probe(path) if _media_kind(path, opts.as_document, size) in {"video", "audio"} else V.MediaInfo({})
    task.set_stage("Upload", size)
    opts = TgOptions(**{**opts.__dict__, "caption": split_caption(opts.caption)[0]})

    # 2GB - 4GB: the Premium account uploads to the dump channel, the bot copies it to the user
    if size > BOT_LIMIT:
        user = await clients.user()
        if user is None or not config.dump_channel:
            raise UploadError("Files over 2GB need PREMIUM_SESSION and DUMP_CHANNEL")
        sent = await _flood_retry(_mtproto_send, user, config.dump_channel, path, opts, task, None, meta)
        copied = await with_flood_wait(lambda: bot.copy_message(
            chat_id=task.chat_id, from_chat_id=config.dump_channel, message_id=sent.id,
            reply_parameters=quote(task.message_id)))
        if opts.upload_chat:
            await _copy_safe(bot, opts.upload_chat, config.dump_channel, sent.id)
        return getattr(copied, "message_id", None)

    client = await clients.bot()
    if client is not None:
        sent = await _flood_retry(_mtproto_send, client, task.chat_id, path, opts, task, task.message_id, meta)
        message_id = sent.id
    else:
        if size > config.botapi_upload_limit:
            raise UploadError(f"Pyrofork is not running and the Bot API can only upload files up to "
                              f"{format_size(config.botapi_upload_limit)}")
        task.report(0, size)
        message_id = await with_flood_wait(lambda: _botapi_send(bot, task.chat_id, path, opts, task.message_id, meta))
        task.report(size, size)
    if opts.upload_chat:
        await _copy_safe(bot, opts.upload_chat, task.chat_id, message_id)
    return message_id


async def send_rest(bot: Bot, chat_id: int, reply_to: int | None, rest: str) -> None:
    """The part of a long caption that didn't fit, as text message(s) right under the media."""
    for part in chunk_text(rest):
        await with_flood_wait(lambda p=part: bot.send_message(chat_id, p, reply_parameters=quote(reply_to)))


async def _copy_safe(bot: Bot, chat: int | str, from_chat: int | str, message_id: int) -> None:
    try:
        await with_flood_wait(lambda: bot.copy_message(chat_id=chat, from_chat_id=from_chat, message_id=message_id))
    except Exception as exc:  # noqa: BLE001
        log.warning("copy to upload chat %s failed: %s", chat, exc)


async def send_screenshots(bot: Bot, chat_id: int, paths: list[str], reply_to: int) -> None:
    from aiogram.types import InputMediaPhoto

    for i in range(0, len(paths), 10):
        group = [InputMediaPhoto(media=FSInputFile(p)) for p in paths[i:i + 10]]
        if len(group) == 1:
            await with_flood_wait(lambda g=group: bot.send_photo(chat_id, g[0].media, reply_parameters=quote(reply_to)))
        else:
            await with_flood_wait(lambda g=group: bot.send_media_group(chat_id, g, reply_parameters=quote(reply_to)))


async def send_album(bot: Bot, task: Task, paths: list[str], opts: TgOptions) -> None:
    """Split parts as albums of up to 10 (MTProto send_media_group); falls back to one by one."""
    client = await clients.bot()
    sizes = [os.path.getsize(p) for p in paths]
    if client is None or any(size > BOT_LIMIT for size in sizes) or len(paths) < 2:
        for p in paths:
            await upload_telegram(bot, task, p, opts)
        return
    from pyrogram import enums
    from pyrogram.types import InputMediaDocument, InputMediaVideo

    total = sum(sizes)
    task.set_stage("Upload", total)
    done = 0
    for i in range(0, len(paths), 10):
        group = paths[i:i + 10]
        media = []
        for p in group:
            caption = build_caption(None, os.path.basename(p), os.path.getsize(p))
            if V.ext_of(p) in V.VIDEO_EXTS and not opts.as_document:
                info = await V.probe(p)
                media.append(InputMediaVideo(p, caption=caption, parse_mode=enums.ParseMode.HTML,
                                             duration=int(info.duration), width=info.width, height=info.height,
                                             supports_streaming=True, thumb=opts.thumb))
            else:
                media.append(InputMediaDocument(p, caption=caption, parse_mode=enums.ParseMode.HTML,
                                                thumb=opts.thumb))
        task.check_cancelled()
        kwargs = {"chat_id": task.chat_id, "media": media, "reply_to_message_id": task.message_id}
        await _flood_retry(client.send_media_group, **_filter_kwargs(client.send_media_group, kwargs))
        done += sum(os.path.getsize(p) for p in group)
        task.report(done, total)


async def send_sticker(bot: Bot, chat_id: int, path: str, reply_to: int) -> None:
    await with_flood_wait(lambda: bot.send_sticker(chat_id, FSInputFile(path), reply_parameters=quote(reply_to)))


async def send_photo(bot: Bot, chat_id: int, path: str, reply_to: int, caption: str | None = None) -> None:
    await with_flood_wait(lambda: bot.send_photo(chat_id, FSInputFile(path), caption=caption,
                                                 reply_parameters=quote(reply_to)))


async def send_photo_album(bot: Bot, task: Task, paths: list[str], caption: str) -> int | None:
    """Photo posts (TikTok slideshows, multi-image pins): albums of up to 10, the caption on the first photo.

    Returns the id of the first message; the caption part that doesn't fit is sent by the caller (send_rest).
    """
    from aiogram.types import InputMediaPhoto

    head, _rest = split_caption(caption)
    first_id = None
    task.set_stage("Upload", sum(os.path.getsize(p) for p in paths))
    done = 0
    for i in range(0, len(paths), 10):
        task.check_cancelled()
        group = [InputMediaPhoto(media=FSInputFile(p), caption=head if i == 0 and j == 0 and head else None)
                 for j, p in enumerate(paths[i:i + 10])]
        if len(group) == 1:
            msg = await with_flood_wait(lambda g=group: bot.send_photo(
                task.chat_id, g[0].media, caption=g[0].caption, reply_parameters=quote(task.message_id)))
            sent = [msg] if msg else []
        else:
            sent = await with_flood_wait(lambda g=group: bot.send_media_group(
                task.chat_id, g, reply_parameters=quote(task.message_id))) or []
        if first_id is None and isinstance(sent, list) and sent:
            first_id = sent[0].message_id
        done += sum(os.path.getsize(p) for p in paths[i:i + 10])
        task.report(done)
    return first_id
