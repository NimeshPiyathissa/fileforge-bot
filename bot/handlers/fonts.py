"""/fonts: bot fonts, user font uploads (validated with fontTools), previews, selection."""
from __future__ import annotations

import logging
import os
import shutil
import tempfile

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import CallbackQuery, FSInputFile, Message

from bot import texts as T
from bot.db.database import BaseDatabase
from bot.handlers.state import Pending, pending
from bot.keyboards import editor as KE
from bot.services import fonts
from bot.texts import editor as TE
from bot.texts.screens import render
from bot.utils.helpers import mention, quote, safe_delete, safe_edit, send_temp

log = logging.getLogger(__name__)
router = Router(name="fonts")
router.message.filter(F.chat.type == ChatType.PRIVATE)
UPLOAD_TIMEOUT = 60


async def _state(db: BaseDatabase, user_id: int, bot: Bot | None = None) -> tuple[dict, str | None, list, list]:
    user = await db.get_user(user_id) or {}
    if bot is not None:
        await fonts.ensure_local(bot, user)
    settings = await db.get_settings(user_id)
    return user, settings["fonts"]["selected"], fonts.bot_fonts(), fonts.user_fonts(user)


async def main_screen(db: BaseDatabase, user_id: int, first_name: str, home: bool = False) -> tuple[str, object]:
    user, selected, bot_list, mine = await _state(db, user_id)
    current = fonts.resolve(selected, user)
    return (TE.fonts_main(mention(user_id, first_name), current.name, len(mine), len(bot_list)),
            KE.fonts_main_kb(home))


@router.message(Command("fonts"))
async def cmd_fonts(message: Message, db: BaseDatabase) -> None:
    text, markup = await main_screen(db, message.from_user.id, message.from_user.first_name)
    await message.answer(text, reply_markup=markup, reply_parameters=quote(message.message_id))


async def _send_preview(bot: Bot, chat_id: int, reply_to: int, font: fonts.FontInfo, selected: bool,
                        use_cb: str, delete_cb: str | None) -> None:
    from bot.config import config

    work = tempfile.mkdtemp(prefix="pv_", dir=str(config.download_dir)) if config.download_dir.exists() else \
        tempfile.mkdtemp(prefix="pv_")
    try:
        path = await fonts.render_preview(font, os.path.join(work, "preview.png"))
        await bot.send_photo(chat_id, FSInputFile(path), caption=TE.font_preview_caption(font.name, font.sinhala,
                                                                                          selected),
                             reply_markup=KE.font_preview_kb(use_cb, delete_cb), reply_parameters=quote(reply_to))
    finally:
        shutil.rmtree(work, ignore_errors=True)


@router.callback_query(F.data.startswith("fo:"))
async def cb_fonts(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    parts = cb.data.split(":")
    action = parts[1]
    uid = cb.from_user.id
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    user, selected, bot_list, mine = await _state(db, uid, bot)
    m = mention(uid, cb.from_user.first_name)

    if action in {"ub", "uu"}:  # use this font
        ref = None
        if action == "ub":
            i = int(parts[2])
            ref = bot_list[i].ref if 0 <= i < len(bot_list) else None
        else:
            ref = next((f.ref for f in mine if f.ref == f"user:{parts[2]}"), None)
        if ref is None:
            await cb.answer("Font not found", show_alert=True)
            return
        await db.set_setting(uid, "fonts.selected", ref)
        await cb.answer(TE.FONT_SELECTED)
        await safe_delete(bot, chat_id, mid)
        return
    if action == "du":
        fid = parts[2]
        items = [f for f in (user.get("fonts") or []) if f.get("id") != fid]
        removed = [f for f in (user.get("fonts") or []) if f.get("id") == fid]
        for f in removed:
            fonts.remove_user_font(uid, f["file"])
        await db.update_user(uid, {"fonts": items})
        if selected == f"user:{fid}":
            await db.set_setting(uid, "fonts.selected", None)
        await cb.answer(TE.FONT_DELETED)
        await safe_delete(bot, chat_id, mid)
        return
    if action == "xp":
        await cb.answer()
        await safe_delete(bot, chat_id, mid)
        return

    await cb.answer()
    if action == "main":
        from bot.handlers.home import is_home

        pending.pop(pending.inputs, uid)
        text, markup = await main_screen(db, uid, cb.from_user.first_name, is_home(chat_id, mid))
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action == "back":
        from bot.handlers.common import screen_ctx

        ctx = await screen_ctx(db, cb.from_user)
        text, markup = render("main", ctx)
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action in {"b", "m"}:
        items = bot_list if action == "b" else mine
        title = "📚 Bot Fonts" if action == "b" else "🗂 My Fonts"
        await safe_edit(bot, chat_id, mid, TE.fonts_list(m, title, len(items)),
                        KE.fonts_list_kb(items, action, int(parts[2]), selected or fonts.default_font().ref))
    elif action == "pb":
        i = int(parts[2])
        if 0 <= i < len(bot_list):
            f = bot_list[i]
            await _send_preview(bot, chat_id, mid, f, f.ref == (selected or fonts.default_font().ref), f"fo:ub:{i}", None)
    elif action == "pu":
        f = next((x for x in mine if x.ref == f"user:{parts[2]}"), None)
        if f:
            await _send_preview(bot, chat_id, mid, f, f.ref == selected, f"fo:uu:{parts[2]}", f"fo:du:{parts[2]}")
    elif action == "pv":
        f = fonts.resolve(selected, user)
        use = f"fo:ub:{bot_list.index(f)}" if f in bot_list else (
            f"fo:uu:{f.ref.split(':', 1)[1]}" if f.is_user else "fo:xp")
        await _send_preview(bot, chat_id, mid, f, True, use, None)
    elif action in {"up", "upn"}:
        prompt_text = TE.font_upload_prompt(m, len(mine), fonts.MAX_USER_FONTS)
        if action == "up":
            await safe_edit(bot, chat_id, mid, prompt_text, KE.font_prompt_kb())
            target = mid
        else:  # from the editor's font picker: keep the editor menu, ask in a new message
            msg = await bot.send_message(chat_id, prompt_text, reply_markup=T_close(),
                                         reply_parameters=quote(mid))
            target = msg.message_id

        async def on_timeout() -> None:
            await safe_delete(bot, chat_id, target)
            await send_temp(bot, chat_id, T.TIMEOUT)

        pending.set_input(Pending("font", uid, chat_id, target, {"inplace": action == "up"}), UPLOAD_TIMEOUT,
                          on_timeout)


def T_close():
    from bot import keyboards as K

    return K.kb([K.close_btn()])


async def handle_upload(message: Message, bot: Bot, db: BaseDatabase, p: Pending) -> None:
    doc = message.document
    uid = message.from_user.id
    if not doc:
        await safe_delete(bot, message.chat.id, message.message_id)
        await send_temp(bot, message.chat.id, "❌ Send the font as a file (.ttf or .otf).")
        return
    user = await db.get_user(uid) or {}
    existing = user.get("fonts") or []
    if len(existing) >= fonts.MAX_USER_FONTS:
        await send_temp(bot, message.chat.id, TE.FONT_LIMIT.format(limit=fonts.MAX_USER_FONTS))
        return
    tmp_dir = tempfile.mkdtemp(prefix="font_")
    try:
        tmp = os.path.join(tmp_dir, "upload" + os.path.splitext(doc.file_name or "")[1].lower())
        try:
            if (doc.file_size or 0) > fonts.MAX_FONT_BYTES:
                raise fonts.FontError("Font files must be 10MB or smaller.")
            if os.path.splitext(doc.file_name or "")[1].lower() not in fonts.FONT_EXTS:
                raise fonts.FontError("Send a .ttf or .otf font file.")
            await bot.download(doc.file_id, destination=tmp)
            _family, full, sinhala = fonts.validate_upload(doc.file_name or "", os.path.getsize(tmp), tmp)
        except fonts.FontError as exc:
            await send_temp(bot, message.chat.id, f"❌ {T.html.escape(str(exc))}", delay=6)
            return
        fid, stored = fonts.store_user_font(uid, tmp, doc.file_name or "font.ttf")
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    if any(f.get("id") == fid for f in existing):
        await send_temp(bot, message.chat.id, TE.FONT_DUPLICATE)
        await db.set_setting(uid, "fonts.selected", f"user:{fid}")
    else:
        existing.append({"id": fid, "name": full, "file": stored, "file_id": doc.file_id, "sinhala": sinhala})
        await db.update_user(uid, {"fonts": existing})
        await db.set_setting(uid, "fonts.selected", f"user:{fid}")
    pending.pop(pending.inputs, uid)
    if p.data.get("inplace"):
        text, markup = await main_screen(db, uid, message.from_user.first_name)
        await safe_edit(bot, p.chat_id, p.message_id, text, markup)
        await send_temp(bot, message.chat.id, TE.font_saved(full, sinhala), delay=6)
    else:
        await safe_edit(bot, p.chat_id, p.message_id, TE.font_saved(full, sinhala), T_close())
