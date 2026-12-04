"""Video Editor: /edit, the File Mode quick-action card, tool menus (edit in place), value prompts, merge collecting,
font picker and Process Now. Edits stack on the session and run as one queue task."""
from __future__ import annotations

import logging
import secrets
import shutil
import time
from dataclasses import dataclass, field
from typing import Any

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.handlers.state import Pending, pending
from bot.keyboards import editor as KE
from bot.queue.manager import QueueManager
from bot.services import fonts
from bot.services import video as V
from bot.services.capabilities import caps
from bot.services.editor import menus as M
from bot.services.editor import spec as S
from bot.services.editor.pipeline import check_edits
from bot.services import user_limits
from bot.services.tgclients import clients
from bot.texts import editor as TE
from bot.utils.filename import sanitize_filename, split_ext
from bot.utils.helpers import default_name, mention, message_file, quote, safe_delete, safe_edit, send_temp

log = logging.getLogger(__name__)
router = Router(name="editor")
router.message.filter(F.chat.type == ChatType.PRIVATE)

SESSION_TTL = 6 * 3600
INPUT_TIMEOUT = 60
MERGE_TIMEOUT = 300
PARTIAL_CHUNKS = 20
MAX_ASSET_BYTES = {"audio": 200 * 1024 * 1024, "subtitle": 5 * 1024 * 1024, "image": 10 * 1024 * 1024}


@dataclass
class EditorSession:
    sid: str
    user_id: int
    chat_id: int
    first_name: str
    file_msg_id: int
    file_id: str
    name: str
    size: int
    kind: str
    meta: dict
    edits: dict = field(default_factory=dict)
    menu_id: int | None = None
    draft: dict | None = None  # quick card: the rename draft
    file_obj: Any = field(default=None, repr=False)  # quick card: probed when the editor is chosen
    touched: float = field(default_factory=time.time)


sessions: dict[str, EditorSession] = {}


def _gc() -> None:
    now = time.time()
    for sid in [k for k, v in sessions.items() if now - v.touched > SESSION_TTL]:
        sessions.pop(sid, None)


def get_session(sid: str, user_id: int) -> EditorSession | None:
    s = sessions.get(sid)
    if s is None or s.user_id != user_id:
        return None
    s.touched = time.time()
    return s


# ----------------------------------------------------------------------------
# media info for the main screen (first ~20MB, so 4GB files open instantly)
# ----------------------------------------------------------------------------
def meta_from(info: V.MediaInfo | None, file_obj: Any, size: int) -> dict:
    meta: dict = {"size": size, "duration": float(getattr(file_obj, "duration", 0) or 0),
                  "width": getattr(file_obj, "width", None), "height": getattr(file_obj, "height", None),
                  "vcodec": None, "fps": None, "acodec": None, "channels": None, "lang": "", "subs": 0,
                  "audio_tracks": None, "sub_tracks": None}
    if info and info.streams:
        from bot.services.editor.graph import fps_of

        if info.duration:
            meta["duration"] = info.duration
        if info.video:
            v = info.video[0]
            meta.update(vcodec=v.get("codec_name"), width=v.get("width"), height=v.get("height"), fps=fps_of(info))
        meta["audio_tracks"] = len(info.audio)
        if info.audio:
            a = info.audio[0]
            meta.update(acodec=a.get("codec_name"), channels=a.get("channels"),
                        lang=((a.get("tags") or {}).get("language") or ""))
        meta["subs"] = meta["sub_tracks"] = len(info.subs)
    return meta


async def probe_partial(bot: Bot, chat_id: int, message_id: int, file_obj: Any, name: str, size: int) -> V.MediaInfo | None:
    work = config.download_dir / f"probe_{chat_id}_{message_id}"
    work.mkdir(parents=True, exist_ok=True)
    dest = work / sanitize_filename(name or "video.mp4")
    try:
        client = await clients.bot()
        if client is not None:
            pmsg = await client.get_messages(chat_id, message_id)
            with open(dest, "wb") as fh:
                async for chunk in client.stream_media(pmsg, limit=PARTIAL_CHUNKS):
                    fh.write(chunk)
        elif size <= config.botapi_download_limit:
            await bot.download(file_obj.file_id, destination=str(dest))
        else:
            return None
        return await V.probe(str(dest))
    except Exception as exc:  # noqa: BLE001 - the editor still opens with Telegram's metadata
        log.debug("partial probe failed: %s", exc)
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)


# ----------------------------------------------------------------------------
# rendering
# ----------------------------------------------------------------------------
async def _font_name(db: BaseDatabase, s: EditorSession, ref: str | None) -> str:
    settings = await db.get_settings(s.user_id)
    user = await db.get_user(s.user_id) or {}
    return fonts.resolve(ref or settings["fonts"]["selected"], user).name


async def render(db: BaseDatabase, s: EditorSession, view: str) -> tuple[str, Any]:
    m = mention(s.user_id, s.first_name)
    if view == "main":
        pending_list = [S.describe(t, p) for t, p in s.edits.items()]
        return TE.editor_main(m, s.name, s.meta, pending_list), KE.main_kb(s.sid)
    tool = view
    active = tool in s.edits
    p = s.edits.get(tool) or await _tool_defaults(db, s, tool)
    extra: dict = {}
    if tool in {"wmtext", "subs"}:
        extra["font_name"] = await _font_name(db, s, p.get("font"))
    if tool == "compress":
        settings = await db.get_settings(s.user_id)
        extra["hw"] = bool(settings["editor"].get("hw"))
        extra["hw_name"] = ", ".join(sorted(caps.hw_working)) or None
    if tool == "intro":
        settings = await db.get_settings(s.user_id)
        for key in ("intro", "outro"):
            clip = settings["editor"].get(key)
            extra[f"{key}_name"] = clip.get("name") if clip else None
    return TE.tool_screen(m, tool, p, active, extra), KE.tool_kb(s.sid, tool, p, active, extra)


async def _tool_defaults(db: BaseDatabase, s: EditorSession, tool: str) -> dict:
    p = S.defaults(tool)
    if tool == "wmtext":
        settings = await db.get_settings(s.user_id)
        preset = settings["editor"].get("wm_preset")
        if preset:
            p.update({k: v for k, v in preset.items() if k in p})
    if tool == "speed":
        settings = await db.get_settings(s.user_id)
        current = float(settings["video"]["speed"])
        if current != 1.0 and current in S.SPEEDS:
            p["speed"] = current
    return p


async def show(bot: Bot, db: BaseDatabase, s: EditorSession, view: str) -> None:
    text, markup = await render(db, s, view)
    if s.menu_id:
        await safe_edit(bot, s.chat_id, s.menu_id, text, markup)


# ----------------------------------------------------------------------------
# entry points
# ----------------------------------------------------------------------------
async def _new_session(bot: Bot, user_id: int, first_name: str, chat_id: int, file_msg_id: int, file_obj: Any,
                       name: str, size: int, kind: str) -> EditorSession:
    _gc()
    info = await probe_partial(bot, chat_id, file_msg_id, file_obj, name, size)
    s = EditorSession(sid=secrets.token_hex(4), user_id=user_id, chat_id=chat_id, first_name=first_name or "User",
                      file_msg_id=file_msg_id, file_id=file_obj.file_id, name=name, size=size, kind=kind,
                      meta=meta_from(info, file_obj, size))
    sessions[s.sid] = s
    return s


async def open_editor(bot: Bot, db: BaseDatabase, message: Message, file_obj: Any, name: str, size: int, kind: str,
                      view: str = "main", reuse_menu: int | None = None) -> EditorSession:
    """Open the editor for the file in `message` (quoted by the menu)."""
    s = await _new_session(bot, message.from_user.id, message.from_user.first_name, message.chat.id,
                           message.message_id, file_obj, name, size, kind)
    text, markup = await render(db, s, view)
    if reuse_menu:
        s.menu_id = reuse_menu
        await safe_edit(bot, s.chat_id, reuse_menu, text, markup)
    else:
        msg = await bot.send_message(message.chat.id, text, reply_markup=markup,
                                     reply_parameters=quote(message.message_id))
        s.menu_id = msg.message_id
    return s


async def open_quick_card(bot: Bot, message: Message, draft: dict, file_obj: Any, name: str, size: int,
                          kind: str) -> None:
    """File Mode = Ask: Rename / Video Editor / Extract Audio / Split."""
    _gc()
    s = EditorSession(sid=secrets.token_hex(4), user_id=message.from_user.id, chat_id=message.chat.id,
                      first_name=message.from_user.first_name or "User", file_msg_id=message.message_id,
                      file_id=file_obj.file_id, name=name, size=size, kind=kind, meta={}, draft=draft,
                      file_obj=file_obj)
    sessions[s.sid] = s
    msg = await bot.send_message(message.chat.id, TE.quick_card(name), reply_markup=KE.quick_kb(s.sid),
                                 reply_parameters=quote(message.message_id))
    s.menu_id = msg.message_id


@router.message(Command("edit"))
async def cmd_edit(message: Message, bot: Bot, db: BaseDatabase) -> None:
    target = message.reply_to_message
    found = message_file(target) if target else None
    if not found:
        await message.answer(TE.EDITOR_NEEDS_VIDEO, reply_parameters=quote(message.message_id))
        return
    file_obj, kind = found
    name = default_name(file_obj, kind, target.message_id)
    size = getattr(file_obj, "file_size", 0) or 0
    target_user = target.model_copy(update={"from_user": message.from_user})
    await open_editor(bot, db, target_user, file_obj, name, size, kind)


@router.callback_query(F.data.startswith("qa:"))
async def cb_quick(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    _, sid, action = cb.data.split(":", 2)
    s = get_session(sid, cb.from_user.id)
    if s is None or s.draft is None:
        await cb.answer(T.MENU_EXPIRED, show_alert=True)
        return
    draft, s.draft = s.draft, None  # before any await: a second tap finds the card expired
    await cb.answer()
    if action == "x":
        sessions.pop(sid, None)
        await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
        return
    if action == "r":
        sessions.pop(sid, None)
        await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
        from bot.handlers.files import continue_rename

        settings = await db.get_settings(cb.from_user.id)
        await continue_rename(bot, db, queue, cb.message, draft, s.name, settings["extra"])
        return
    view = {"e": "main", "a": "audio", "s": "split"}.get(action, "main")
    file_obj = s.file_obj
    info = await probe_partial(bot, s.chat_id, s.file_msg_id, file_obj, s.name, s.size) if file_obj else None
    s.meta = meta_from(info, file_obj, s.size)
    if action == "a":
        s.edits["audio"] = S.defaults("audio")
    await show(bot, db, s, view)


# ----------------------------------------------------------------------------
# menu callbacks: e:<sid>:<action>[:args]
# ----------------------------------------------------------------------------
@router.callback_query(F.data.startswith("e:"))
async def cb_editor(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    parts = cb.data.split(":")
    sid, action, args = parts[1], parts[2], parts[3:]
    s = get_session(sid, cb.from_user.id)
    if s is None:
        await cb.answer(TE.SESSION_EXPIRED, show_alert=True)
        return
    s.menu_id = cb.message.message_id
    uid = cb.from_user.id
    if action == "t":
        await cb.answer(T.SETTING_UPDATED)
    elif action not in {"i", "go", "a", "s", "mg"}:
        await cb.answer()
    if action == "m":
        pending.pop(pending.inputs, uid)
        await show(bot, db, s, "main")
    elif action == "o":
        pending.pop(pending.inputs, uid)
        await show(bot, db, s, args[0])
    elif action == "s":
        await _set_choice(cb, bot, db, s, args[0], args[1], int(args[2]))
    elif action == "t":
        tool, fld = args[0], args[1]
        p = s.edits.get(tool) or await _tool_defaults(db, s, tool)
        p[fld] = not bool(p.get(fld))
        s.edits[tool] = p
        await _after_change(db, s, tool)
        await show(bot, db, s, tool)
    elif action == "i":
        await _open_input(cb, bot, db, s, args[0], args[1])
    elif action == "rf":
        await _reset_field(bot, db, s, args[0], args[1])
    elif action == "a":
        await _action(cb, bot, db, s, args[0], args[1])
    elif action == "r":
        s.edits.pop(args[0], None)
        await show(bot, db, s, args[0])
    elif action == "fp":
        await _font_picker(bot, db, s, args[0], int(args[1]))
    elif action == "fs":
        await _font_select(bot, db, s, args[0], int(args[1]))
    elif action == "clr":
        s.edits.clear()
        await show(bot, db, s, "main")
    elif action == "x":
        pending.pop(pending.inputs, uid)
        sessions.pop(sid, None)
        from bot.handlers.common import close_message

        await close_message(bot, cb.message)
    elif action == "mv":
        _move_item(s, int(args[0]), args[1])
        await _show_merge(bot, s)
    elif action == "mg":
        await cb.answer()
        pending.pop(pending.inputs, uid)
        if args[0] == "go":
            if not (s.edits.get("merge") or {}).get("items"):
                await send_temp(bot, s.chat_id, "❌ Send at least one more video to merge.")
                await _show_merge(bot, s)
                return
            await process_now(cb, bot, db, queue, s, answered=True)
        else:
            m = s.edits.get("merge")
            if m:
                m["items"] = []
                if not m.get("audio"):
                    s.edits.pop("merge", None)
            await show(bot, db, s, "main")
    elif action == "go":
        await process_now(cb, bot, db, queue, s)


async def _after_change(db: BaseDatabase, s: EditorSession, tool: str) -> None:
    """The text watermark is saved as the user's preset every time it changes."""
    if tool == "wmtext":
        await db.set_setting(s.user_id, "editor.wm_preset", dict(s.edits["wmtext"]))


async def _set_choice(cb: CallbackQuery, bot: Bot, db: BaseDatabase, s: EditorSession, tool: str, fld: str,
                      index: int) -> None:
    try:
        value = M.choice_value(tool, fld, index)
    except (KeyError, IndexError):
        await cb.answer()
        return
    p = s.edits.get(tool) or await _tool_defaults(db, s, tool)
    if tool == "res" and fld == "h":
        from bot.services.editor.resolution import is_upscale

        w, h = s.meta.get("width") or 0, s.meta.get("height") or 0
        if is_upscale(w, h, int(value)) and not p.get("upscale"):
            await cb.answer(TE.UPSCALE_CONFIRM, show_alert=True)
            return
    if tool == "wmtext" and fld == "pos":
        p["xy"] = None
    p[fld] = value
    s.edits[tool] = p
    await cb.answer(T.SETTING_UPDATED)
    await _after_change(db, s, tool)
    await show(bot, db, s, tool)


async def _action(cb: CallbackQuery, bot: Bot, db: BaseDatabase, s: EditorSession, tool: str, action: str) -> None:
    if action == "add":
        await cb.answer(T.SETTING_UPDATED)
        s.edits[tool] = s.edits.get(tool) or await _tool_defaults(db, s, tool)
        await _after_change(db, s, tool)
        await show(bot, db, s, tool)
    elif action == "hw":
        settings = await db.get_settings(s.user_id)
        new = not bool(settings["editor"].get("hw"))
        if new and not caps.hw_working:
            await cb.answer(TE.HW_UNAVAILABLE, show_alert=True)
            return
        await cb.answer(T.SETTING_UPDATED)
        await db.set_setting(s.user_id, "editor.hw", new)
        await show(bot, db, s, tool)
    elif action == "collect":
        await cb.answer()
        s.edits.setdefault("merge", S.defaults("merge"))
        await _arm_merge(bot, s)
        await _show_merge(bot, s)
    elif action == "subs":
        await cb.answer()
        p = s.edits.get("subs") or S.defaults("subs")
        p["mode"] = "soft"
        s.edits["subs"] = p
        await show(bot, db, s, "subs")
    else:
        await cb.answer()


async def _reset_field(bot: Bot, db: BaseDatabase, s: EditorSession, tool: str, fld: str) -> None:
    pending.pop(pending.inputs, s.user_id)
    if tool == "intro" and fld in {"intro", "outro"}:
        await db.set_setting(s.user_id, f"editor.{fld}", None)
    elif tool in s.edits:
        s.edits[tool][fld] = S.defaults(tool).get(fld)
    await show(bot, db, s, tool)


def _current_text(tool: str, fld: str, p: dict, extra: dict | None = None) -> str:
    value = p.get(fld)
    return f"<b>{T.html.escape(M.value_text(tool, fld, value, p))}</b>"


async def _open_input(cb: CallbackQuery, bot: Bot, db: BaseDatabase, s: EditorSession, tool: str, fld: str) -> None:
    spec = M.INPUTS.get((tool, fld))
    if spec is None:
        await cb.answer()
        return
    await cb.answer()
    p = s.edits.get(tool) or await _tool_defaults(db, s, tool)
    if tool == "intro":
        settings = await db.get_settings(s.user_id)
        clip = settings["editor"].get(fld)
        current = f"<b>{T.html.escape(clip.get('name') or 'Set') if clip else 'None'}</b>"
    else:
        current = _current_text(tool, fld, p)
    text = TE.edit_prompt(mention(s.user_id, s.first_name), spec.title, current, spec.example, spec.note)
    await safe_edit(bot, s.chat_id, s.menu_id, text, KE.input_kb(s.sid, tool, fld))
    chat_id, mid = s.chat_id, s.menu_id

    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, mid)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_input(Pending("edit", s.user_id, chat_id, mid, {"sid": s.sid, "tool": tool, "field": fld}),
                      INPUT_TIMEOUT, on_timeout)


# ----------------------------------------------------------------------------
# merge collecting
# ----------------------------------------------------------------------------
async def _arm_merge(bot: Bot, s: EditorSession) -> None:
    chat_id, mid = s.chat_id, s.menu_id

    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, mid)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_input(Pending("edit", s.user_id, chat_id, mid, {"sid": s.sid, "tool": "merge", "field": "items"}),
                      MERGE_TIMEOUT, on_timeout)


async def _show_merge(bot: Bot, s: EditorSession) -> None:
    items = (s.edits.get("merge") or {}).get("items") or []
    await safe_edit(bot, s.chat_id, s.menu_id, TE.merge_card(mention(s.user_id, s.first_name), s.name, items),
                    KE.merge_kb(s.sid, len(items)))


def _move_item(s: EditorSession, index: int, how: str) -> None:
    items = (s.edits.get("merge") or {}).get("items") or []
    if not 0 <= index < len(items):
        return
    if how == "x":
        items.pop(index)
    elif how == "u" and index > 0:
        items[index - 1], items[index] = items[index], items[index - 1]
    elif how == "d" and index < len(items) - 1:
        items[index + 1], items[index] = items[index], items[index + 1]


# ----------------------------------------------------------------------------
# fonts inside the editor
# ----------------------------------------------------------------------------
async def _all_fonts(db: BaseDatabase, user_id: int) -> list:
    user = await db.get_user(user_id) or {}
    return fonts.bot_fonts() + fonts.user_fonts(user)


async def _font_picker(bot: Bot, db: BaseDatabase, s: EditorSession, tool: str, page: int) -> None:
    items = await _all_fonts(db, s.user_id)
    p = s.edits.get(tool) or await _tool_defaults(db, s, tool)
    settings = await db.get_settings(s.user_id)
    selected = p.get("font") or settings["fonts"]["selected"]
    name = await _font_name(db, s, p.get("font"))
    await safe_edit(bot, s.chat_id, s.menu_id, TE.font_picker(mention(s.user_id, s.first_name), tool, name),
                    KE.font_picker_kb(s.sid, tool, items, selected or fonts.default_font().ref, page))


async def _font_select(bot: Bot, db: BaseDatabase, s: EditorSession, tool: str, index: int) -> None:
    items = await _all_fonts(db, s.user_id)
    if 0 <= index < len(items):
        p = s.edits.get(tool) or await _tool_defaults(db, s, tool)
        p["font"] = items[index].ref
        s.edits[tool] = p
        await _after_change(db, s, tool)
    await show(bot, db, s, tool)


# ----------------------------------------------------------------------------
# replies to editor prompts (routed by handlers/inputs.py)
# ----------------------------------------------------------------------------
def _asset_from(message: Message, kind: str) -> dict:
    """Validate the file the user sent for an editor prompt; returns the stored reference."""
    media = None
    name = ""
    if kind == "video":
        media = message.video or message.animation or (
            message.document if message.document and (
                (message.document.mime_type or "").startswith("video/")
                or split_ext(message.document.file_name or "")[1].lower() in V.VIDEO_EXTS) else None)
        if media is None:
            raise S.EditError(TE.VIDEO_ONLY)
    elif kind == "audio":
        media = message.audio or message.voice or (
            message.document if message.document and (
                (message.document.mime_type or "").startswith("audio/")
                or split_ext(message.document.file_name or "")[1].lower() in V.AUDIO_EXTS) else None)
        if media is None:
            raise S.EditError(TE.AUDIO_ONLY)
    elif kind == "subtitle":
        doc = message.document
        if not doc or split_ext(doc.file_name or "")[1].lower() not in {"srt", "ass", "ssa", "vtt"}:
            raise S.EditError(TE.SUB_ONLY)
        media = doc
    elif kind == "image":
        if message.photo:
            media = message.photo[-1]
            name = "logo.jpg"
        elif message.document and ((message.document.mime_type or "").startswith("image/")
                                   or split_ext(message.document.file_name or "")[1].lower() in V.IMAGE_EXTS):
            media = message.document
        else:
            raise S.EditError(TE.IMAGE_ONLY)
    size = getattr(media, "file_size", 0) or 0
    limit = MAX_ASSET_BYTES.get(kind)
    if limit and size > limit:
        raise S.EditError(TE.FILE_TOO_LARGE)
    name = getattr(media, "file_name", None) or name or default_name(media, kind if kind != "image" else "document",
                                                                       message.message_id)
    return {"file_id": media.file_id, "chat_id": message.chat.id, "message_id": message.message_id,
            "name": name, "size": size}


async def handle_input(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, p: Pending) -> None:
    s = get_session(p.data["sid"], message.from_user.id)
    if s is None:
        pending.pop(pending.inputs, p.user_id)
        return
    tool, fld = p.data["tool"], p.data["field"]
    if tool == "merge" and fld == "items":
        try:
            item = _asset_from(message, "video")
        except S.EditError as exc:
            await send_temp(bot, message.chat.id, str(exc), delay=5)
            return
        s.edits.setdefault("merge", S.defaults("merge"))["items"].append(item)
        await _arm_merge(bot, s)  # restart the 300s window
        await _show_merge(bot, s)
        return
    spec = M.INPUTS[(tool, fld)]
    try:
        if spec.kind == "text":
            if not message.text:
                raise S.EditError(T.INVALID_INPUT)
            p_tool = s.edits.get(tool) or await _tool_defaults(db, s, tool)
            ctx = {"duration": s.meta.get("duration"), "width": s.meta.get("width"), "height": s.meta.get("height"),
                   "audio_tracks": s.meta.get("audio_tracks"), "sub_tracks": s.meta.get("sub_tracks"), "p": p_tool}
            value = spec.parse(message.text, ctx)
        else:
            value = _asset_from(message, spec.kind)
    except S.EditError as exc:
        if spec.kind == "text":
            await safe_delete(bot, message.chat.id, message.message_id)
        await send_temp(bot, message.chat.id, str(exc), delay=5)
        return
    pending.pop(pending.inputs, p.user_id)
    if spec.kind == "text":
        await safe_delete(bot, message.chat.id, message.message_id)
    if tool == "intro":
        await db.set_setting(s.user_id, f"editor.{fld}", value)
        params = s.edits.get("intro") or S.defaults("intro")
        params[fld] = True
        s.edits["intro"] = params
    else:
        params = s.edits.get(tool) or await _tool_defaults(db, s, tool)
        params[fld] = value
        if tool == "wmtext" and fld == "xy":
            params["pos"] = "xy"
        s.edits[tool] = params
        await _after_change(db, s, tool)
    await show(bot, db, s, tool)


# ----------------------------------------------------------------------------
# Process Now
# ----------------------------------------------------------------------------
async def process_now(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager, s: EditorSession,
                      answered: bool = False) -> None:
    def answer(text: str | None = None, alert: bool = False):
        return cb.answer(text, show_alert=alert) if not answered else _noop()

    if s.sid in _starting or sessions.get(s.sid) is not s:
        await answer(T.MENU_EXPIRED, True)  # double tap: the first press is already starting the task
        return
    if not s.edits:
        await answer(TE.NOTHING_PENDING, True)
        return
    _starting.add(s.sid)
    try:
        await _process_now(answer, bot, db, queue, s)
    finally:
        _starting.discard(s.sid)


_starting: set[str] = set()


async def _process_now(answer, bot: Bot, db: BaseDatabase, queue: QueueManager, s: EditorSession) -> None:
    plan = user_limits.current()
    try:
        check_edits(s.edits, float(s.meta.get("duration") or 0), plan.reverse_max_seconds)
    except S.EditError as exc:
        await answer(str(exc).removeprefix("❌ "), True)
        return
    duration = float(s.meta.get("duration") or 0)
    if duration and duration > plan.max_edit_duration:
        from bot.utils.progress import format_time

        await answer(TE.TOO_LONG.format(limit=format_time(plan.max_edit_duration)).removeprefix("❌ "), True)
        return
    from bot.handlers.files import limit_error, proceed

    error = await limit_error(db, queue, s.user_id, s.size)
    if error:
        await answer(T.html.unescape(error.removeprefix("❌ ")).replace("<code>", "").replace("</code>", ""), True)
        return
    sessions.pop(s.sid, None)  # from here on the menu is spent
    await answer(TE.QUEUED)
    stem = split_ext(s.name)[0] or "video"
    draft = {
        "user_id": s.user_id, "chat_id": s.chat_id, "first_name": s.first_name, "source": "edit",
        "message_id": s.file_msg_id, "new_name": s.name, "original_name": s.name, "file_size": s.size,
        "media_type": s.kind, "file_id": s.file_id, "job": {"edits": s.edits, "stem": stem},
    }
    pending.pop(pending.inputs, s.user_id)
    await safe_delete(bot, s.chat_id, s.menu_id)
    await proceed(bot, db, queue, draft)


async def _noop() -> None:
    return None
