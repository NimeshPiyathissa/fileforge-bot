"""/settings and every settings sub-menu (edit-in-place navigation)."""
from __future__ import annotations

import io
import json
import logging
import re

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.db.models import (
    BULK_MODES, DL_ARIA2, DL_CONNECTIONS, DL_QUALITIES, FILE_MODES, INTRO_DURATIONS, PDF_TOOLS, SAMPLE_DURATIONS, SAMPLE_PARTS, SCREENSHOT_COUNTS, UPLOAD_CHOICES, VIDEO_SPEEDS,
    WM_OPACITIES, WM_POSITIONS, WM_SIZES, WM_TYPES, cycle, default_for, get_path, merged_settings,
)
from bot.handlers.common import close_message, screen_ctx, show_section
from bot.handlers.state import Pending, pending
from bot.queue.manager import QueueManager
from bot.services import crypto, gdrive, rclone
from bot.texts.screens import SECTION_NS, current_value_text, input_path, render
from bot.utils.filename import (
    ext_list, parse_duration, parse_pages, parse_size, parse_track_list, validate_regex_rules,
)
from bot.utils.helpers import quote, safe_delete, safe_edit, send_temp
from bot.utils.progress import format_size

log = logging.getLogger(__name__)
router = Router(name="settings")
router.message.filter(F.chat.type == ChatType.PRIVATE)

INPUT_TIMEOUT = 60
CYCLES = {
    ("main", "upload"): ("default_upload", UPLOAD_CHOICES),
    ("vid", "speed"): ("video.speed", VIDEO_SPEEDS),
    ("wm", "type"): ("wm.type", WM_TYPES),
    ("wm", "position"): ("wm.position", WM_POSITIONS),
    ("wm", "opacity"): ("wm.opacity", WM_OPACITIES),
    ("wm", "size"): ("wm.size", WM_SIZES),
    ("smp", "duration"): ("sample.duration", SAMPLE_DURATIONS),
    ("smp", "parts"): ("sample.parts", SAMPLE_PARTS),
    ("ss", "count"): ("ss.count", SCREENSHOT_COUNTS),
    ("isub", "duration"): ("isub.duration", INTRO_DURATIONS),
    ("ex", "file_mode"): ("extra.file_mode", FILE_MODES),
    ("dl", "quality"): ("dl.quality", DL_QUALITIES),
    ("dl", "connections"): ("dl.connections", DL_CONNECTIONS),
    ("dl", "aria2"): ("dl.aria2", DL_ARIA2),
    ("dl", "bulk_mode"): ("dl.bulk_mode", BULK_MODES),
}
TOGGLES = {
    ("tg", "as_document"), ("tg", "equal_splits"), ("tg", "spoiler"), ("tg", "caption_above"),
    ("pdf", "enabled"), ("vid", "enabled"), ("vid", "audio_split"), ("wm", "enabled"), ("cl", "use_own"),
    ("smp", "enabled"), ("ss", "enabled"), ("isub", "enabled"), ("iaud", "enabled"),
    ("wm", "auto_preset"), ("dl", "auto_rename"), ("dl", "caption"), ("dl", "original_caption"),
    ("dl", "ask_filename"), ("dl", "pf_facebook"), ("dl", "pf_tiktok"), ("dl", "pf_pinterest"), ("dl", "pf_gdrive"),
    ("dl", "pf_direct"),
}


class InvalidInput(ValueError):
    pass


# ----------------------------------------------------------------------------
# /settings
# ----------------------------------------------------------------------------
@router.message(Command("settings"))
async def cmd_settings(message: Message, db: BaseDatabase) -> None:
    ctx = await screen_ctx(db, message.from_user)
    text, markup = render("main", ctx)
    await message.answer(text, reply_markup=markup, reply_parameters=quote(message.message_id))


@router.callback_query(F.data == "x")
async def cb_close(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    await cb.answer()
    pending.pop(pending.inputs, cb.from_user.id)
    from bot.handlers import home

    if cb.message is not None and home.is_home(cb.message.chat.id, cb.message.message_id):
        await home.show_home(bot, db, queue, cb.from_user, cb.message.chat.id, cb.message.message_id)
        return
    await close_message(bot, cb.message)


@router.callback_query(F.data.startswith("m:"))
async def cb_menu(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    await cb.answer()
    section = cb.data.split(":", 1)[1]
    pending.pop(pending.inputs, cb.from_user.id)
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, section)


@router.callback_query(F.data.startswith("t:"))
async def cb_toggle(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    _, section, key = cb.data.split(":", 2)
    if (section, key) not in TOGGLES:
        await cb.answer()
        return
    await cb.answer(T.SETTING_UPDATED)
    path = f"{SECTION_NS[section]}.{key}"
    settings = await db.get_settings(cb.from_user.id)
    await db.set_setting(cb.from_user.id, path, not bool(get_path(settings, path)))
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, section)


@router.callback_query(F.data.startswith("c:"))
async def cb_cycle(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    _, section, key = cb.data.split(":", 2)
    spec = CYCLES.get((section, key))
    if not spec:
        await cb.answer()
        return
    path, options = spec
    settings = await db.get_settings(cb.from_user.id)
    value = cycle(options, get_path(settings, path))
    await db.set_setting(cb.from_user.id, path, value)
    await cb.answer(T.SETTING_UPDATED)
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, section)


@router.callback_query(F.data.startswith("pt:"))
async def cb_pdf_tool(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    tool = cb.data.split(":", 1)[1]
    if tool not in PDF_TOOLS:
        await cb.answer()
        return
    settings = await db.get_settings(cb.from_user.id)
    tools = list(settings["pdf"]["tools"])
    if tool in tools:
        tools.remove(tool)
    else:
        tools.append(tool)
    await db.set_setting(cb.from_user.id, "pdf.tools", [t for t in PDF_TOOLS if t in tools])
    await cb.answer(T.SETTING_UPDATED)
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, "pdf")


@router.callback_query(F.data == "ra")
async def cb_reset_ask(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    await cb.answer()
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, "reset")


@router.callback_query(F.data == "ray")
async def cb_reset_yes(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    await db.reset_settings(cb.from_user.id)
    await cb.answer("Reset ✅")
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, "main")


@router.callback_query(F.data == "cl:pick")
async def cb_remote_picker(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    await cb.answer()
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, "clr")


@router.callback_query(F.data.startswith("cl:rm:"))
async def cb_remote_choose(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    ctx = await screen_ctx(db, cb.from_user, with_remotes=True)
    try:
        name = ctx.remotes[int(cb.data.rsplit(":", 1)[1])]
    except (ValueError, IndexError):
        await cb.answer("Remote not found", show_alert=True)
        return
    await db.set_setting(cb.from_user.id, "cloud.remote", name)
    await cb.answer(T.SETTING_UPDATED)
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, "cl")


@router.callback_query(F.data.startswith("ie:x:"))
async def cb_export(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    what = cb.data.rsplit(":", 1)[1]
    uid = cb.from_user.id
    if what == "settings":
        doc = await db.get_user(uid) or {}
        data = json.dumps(merged_settings(doc.get("settings")), indent=2, default=str).encode()
        await cb.answer()
        await bot.send_document(cb.message.chat.id, BufferedInputFile(data, "settings.json"),
                                caption="Settings backup", reply_parameters=quote(cb.message.message_id))
        return
    kind = {"rclone": ("rclone", "rclone.conf"), "token": ("token", "token.pickle")}.get(what)
    if not kind:
        await cb.answer()
        return
    raw = crypto.decrypt(await db.get_file(uid, kind[0]))
    if not raw:
        await cb.answer(f"No {kind[1]} uploaded", show_alert=True)
        return
    await cb.answer()
    await bot.send_document(cb.message.chat.id, BufferedInputFile(raw, kind[1]),
                            reply_parameters=quote(cb.message.message_id))


# ----------------------------------------------------------------------------
# Value prompts
# ----------------------------------------------------------------------------
@router.callback_query(F.data.startswith("i:"))
async def cb_input(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    _, section, key = cb.data.split(":", 2)
    uid = cb.from_user.id
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    if key == "back":
        await cb.answer()
        pending.pop(pending.inputs, uid)
        await show_section(bot, db, cb.from_user, chat_id, mid, section)
        return
    if (section, key) not in T.INPUTS:
        await cb.answer()
        return
    await cb.answer()
    ctx = await screen_ctx(db, cb.from_user)
    note = ""
    if key == "split_size":
        note = f"<b>Max:</b> {format_size(config.max_split_size)}"
    text = T.input_prompt(ctx.mention, section, key, current_value_text(section, key, ctx), note)
    await safe_edit(bot, chat_id, mid, text, K.input_kb(section, key))

    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, mid)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_input(Pending("setting", uid, chat_id, mid, {"section": section, "key": key}),
                      INPUT_TIMEOUT, on_timeout)


@router.callback_query(F.data.startswith("r:"))
async def cb_remove(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    _, section, key = cb.data.split(":", 2)
    uid = cb.from_user.id
    pending.pop(pending.inputs, uid)
    if section == "ie":
        if key in {"rclone", "token"}:
            await db.set_file(uid, key, None)
    elif section == "iaud" and key == "audio":
        await db.set_setting(uid, "iaud.file_id", None)
        await db.set_setting(uid, "iaud.name", None)
    elif (section, key) in T.INPUTS:
        path = input_path(section, key)
        await db.set_setting(uid, path, default_for(path))
        if key == "upload_chat":
            await db.set_setting(uid, "tg.upload_chat_title", None)
    await cb.answer(T.SETTING_UPDATED)
    await show_section(bot, db, cb.from_user, cb.message.chat.id, cb.message.message_id, section)


def _text(message: Message, limit: int = 200, multiline: bool = False) -> str:
    text = message.text or ""
    if not text.strip():
        raise InvalidInput(T.INVALID_INPUT)
    if not multiline and "\n" in text.strip():
        raise InvalidInput("❌ Send a single line.")
    if len(text) > limit:
        raise InvalidInput(f"❌ Too long (max {limit} characters).")
    return text


def _photo_id(message: Message) -> str:
    if message.photo:
        return message.photo[-1].file_id
    doc = message.document
    if doc and (doc.mime_type or "").startswith("image/") and (doc.file_size or 0) <= 10 * 1024 * 1024:
        return doc.file_id
    raise InvalidInput("❌ Send a photo.")


async def _read_document(bot: Bot, message: Message, max_bytes: int = 1024 * 1024) -> bytes:
    doc = message.document
    if not doc:
        raise InvalidInput("❌ Send the file as a document.")
    if (doc.file_size or 0) > max_bytes:
        raise InvalidInput("❌ File is too large.")
    buf = io.BytesIO()
    await bot.download(doc.file_id, destination=buf)
    return buf.getvalue()


async def parse_input(bot: Bot, db: BaseDatabase, message: Message, section: str, key: str) -> dict:
    """Validate the user's reply. Returns {settings_path: value}; special keys start with '@'."""
    if section == "tg":
        if key == "thumb":
            return {"tg.thumb": _photo_id(message)}
        if key == "split_size":
            size = parse_size(_text(message, 20))
            if not size or size < 10 * 1024 * 1024 or size > config.max_split_size:
                raise InvalidInput(f"❌ Split size must be between 10MB and {format_size(config.max_split_size)}.")
            return {"tg.split_size": size}
        if key == "split_duration":
            dur = parse_duration(_text(message, 20))
            if not dur or dur < 60:
                raise InvalidInput("❌ Split duration must be at least 1m.")
            return {"tg.split_duration": dur}
        if key == "upload_chat":
            raw = _text(message, 64).strip()
            chat_ref: int | str = int(raw) if re.fullmatch(r"-?\d+", raw) else (raw if raw.startswith("@") else f"@{raw}")
            try:
                chat = await bot.get_chat(chat_ref)
                member = await bot.get_chat_member(chat.id, bot.id)
            except Exception:  # noqa: BLE001
                raise InvalidInput("❌ I can't access that chat. Add me as admin first.") from None
            if chat.type == "channel" and member.status not in {"administrator", "creator"}:
                raise InvalidInput("❌ Make me an admin in that channel first.")
            return {"tg.upload_chat": chat.id, "tg.upload_chat_title": chat.title or chat.username or str(chat.id)}
        if key == "caption":
            text = message.html_text if message.text else ""
            if not text.strip() or len(text) > 1024:
                raise InvalidInput("❌ Caption must be 1-1024 characters.")
            return {"tg.caption": text}
    if section == "rw":
        text = _text(message, 2000, multiline=True)
        if key == "regex":
            err = validate_regex_rules(text)
            if err:
                raise InvalidInput(f"❌ Invalid regex: {T.html.escape(err)}")
        return {f"extra.{key}": text}
    if section == "ex":
        if key == "attach_photo":
            return {"extra.attachment": {"type": "photo", "value": _photo_id(message)}}
        if key == "attach_url":
            url = _text(message, 500).strip()
            if not re.fullmatch(r"https?://\S+", url):
                raise InvalidInput("❌ Send a valid http(s) URL.")
            return {"extra.attachment": {"type": "url", "value": url}}
        if key in {"excluded_ext", "included_ext"}:
            exts = ext_list(_text(message, 300))
            if not exts or any(not re.fullmatch(r"[a-z0-9]{1,6}", e) for e in exts):
                raise InvalidInput("❌ Send extensions like: mkv, mp4")
            return {f"extra.{key}": ", ".join(dict.fromkeys(exts))}
        if key in {"autorename", "movie_template"}:
            text = _text(message, 200)
            if "{" not in text:
                raise InvalidInput("❌ The template must contain at least one variable like {title}.")
            return {f"extra.{key}": text.strip()}
        if key in {"prefix", "suffix"}:
            return {f"extra.{key}": _text(message, 64)}
        if key == "metadata":
            return {"extra.metadata": _text(message, 100).strip()}
    if section == "pdf":
        if key == "pages":
            text = _text(message, 200).replace(" ", "")
            if not parse_pages(text):
                raise InvalidInput("❌ Send pages like: 1,3,5-7")
            return {"pdf.pages": text}
        if key == "keywords":
            words = [w.strip() for w in _text(message, 500).split(",") if w.strip()]
            if not words:
                raise InvalidInput(T.INVALID_INPUT)
            return {"pdf.keywords": ", ".join(words)}
        if key == "watermark":
            return {"pdf.watermark": _text(message, 120).strip()}
    if section == "vid":
        items = parse_track_list(_text(message, 100))
        if not items:
            raise InvalidInput("❌ Send language codes (eng, hin) or track numbers (0, 1).")
        if key in {"audio_swap", "sub_swap"}:
            items = items[:1]
        return {f"video.{key}": ", ".join(items)}
    if section == "wm":
        if key == "text":
            return {"wm.text": _text(message, 100).strip()}
        if key == "image":
            return {"wm.image": _photo_id(message), "wm.type": "image"}
    if section == "cl":
        if key == "remote":
            ctx = await screen_ctx(db, message.from_user, with_remotes=True)
            name = _text(message, 64).strip().rstrip(":")
            if name not in ctx.remotes:
                raise InvalidInput("❌ That remote is not in the rclone.conf in use.")
            return {"cloud.remote": name}
        if key == "path":
            path = _text(message, 200).strip().strip("/")
            if ".." in path.split("/"):
                raise InvalidInput(T.INVALID_INPUT)
            return {"cloud.path": path}
        if key == "gdrive_id":
            raw = _text(message, 200).strip()
            m = re.search(r"(?:folders/|id=)([\w-]{10,})", raw) or re.fullmatch(r"([\w-]{10,})", raw)
            if not m:
                raise InvalidInput("❌ Send a Google Drive folder ID or folder link.")
            return {"cloud.gdrive_id": m.group(1)}
        if key == "index_url":
            url = _text(message, 300).strip().rstrip("/")
            if not re.fullmatch(r"https?://\S+", url):
                raise InvalidInput("❌ Send a valid http(s) URL.")
            return {"cloud.index_url": url}
    if section == "isub" and key == "text":
        return {"isub.text": _text(message, 200, multiline=True).strip()}
    if section == "iaud" and key == "audio":
        media = message.audio or message.voice or (
            message.document if message.document and (message.document.mime_type or "").startswith("audio/") else None)
        if not media:
            raise InvalidInput("❌ Send an audio file.")
        if (media.file_size or 0) > 20 * 1024 * 1024:
            raise InvalidInput("❌ Intro audio must be under 20MB.")
        name = getattr(media, "file_name", None) or getattr(media, "title", None) or "voice.ogg"
        return {"iaud.file_id": media.file_id, "iaud.name": name}
    if section == "ie":
        data = await _read_document(bot, message)
        if key == "rclone":
            try:
                rclone.validate_conf(data)
            except rclone.RcloneError as exc:
                raise InvalidInput(f"❌ {exc}") from None
            return {"@file.rclone": crypto.encrypt(data), "cloud.use_own": True}
        if key == "token":
            try:
                gdrive.validate_token_file(data)
            except gdrive.GdriveError as exc:
                raise InvalidInput(f"❌ {T.html.escape(str(exc))}") from None
            return {"@file.token": crypto.encrypt(data), "cloud.use_own": True}
        if key == "settings":
            try:
                imported = json.loads(data.decode("utf-8"))
                if not isinstance(imported, dict):
                    raise ValueError
            except (UnicodeDecodeError, ValueError):
                raise InvalidInput("❌ Invalid settings.json") from None
            return {"@settings": imported}
    raise InvalidInput(T.INVALID_INPUT)


async def apply_updates(db: BaseDatabase, uid: int, updates: dict) -> None:
    for path, value in updates.items():
        if path == "@settings":
            await db.replace_settings(uid, value)
        elif path.startswith("@file."):
            await db.set_file(uid, path.split(".", 1)[1], value)
        else:
            await db.set_setting(uid, path, value)


async def handle_setting_input(message: Message, bot: Bot, db: BaseDatabase, p: Pending) -> None:
    section, key = p.data["section"], p.data["key"]
    try:
        updates = await parse_input(bot, db, message, section, key)
    except InvalidInput as exc:
        await safe_delete(bot, message.chat.id, message.message_id)
        await send_temp(bot, message.chat.id, str(exc), delay=5)
        return
    pending.pop(pending.inputs, p.user_id)
    await apply_updates(db, p.user_id, updates)
    await safe_delete(bot, message.chat.id, message.message_id)
    await show_section(bot, db, message.from_user, p.chat_id, p.message_id, section)
