"""/mediainfo and /thumb."""
from __future__ import annotations

import logging
import shutil

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.services import mediainfo
from bot.services.tgclients import clients
from bot.utils.helpers import default_name, message_file, quote, safe_delete, safe_edit
from bot.utils.filename import sanitize_filename

log = logging.getLogger(__name__)
router = Router(name="misc")
PARTIAL_CHUNKS = 20  # 20 x 1MB is enough for mediainfo on nearly every container


async def _fetch_for_mediainfo(bot: Bot, msg: Message, dest: str) -> str:
    client = await clients.bot()
    if client is not None:
        pmsg = await client.get_messages(msg.chat.id, msg.message_id)
        with open(dest, "wb") as fh:
            async for chunk in client.stream_media(pmsg, limit=PARTIAL_CHUNKS):
                fh.write(chunk)
        return dest
    file_obj, _ = message_file(msg)
    await bot.download(file_obj.file_id, destination=dest)
    return dest


@router.message(Command("mediainfo"))
async def cmd_mediainfo(message: Message, bot: Bot) -> None:
    target = message.reply_to_message
    found = message_file(target) if target else None
    if not found:
        await message.answer(T.MEDIAINFO_USAGE, reply_parameters=quote(message.message_id))
        return
    file_obj, kind = found
    name = default_name(file_obj, kind, target.message_id)
    status = await message.answer(T.MEDIAINFO_WORKING, reply_parameters=quote(target.message_id))
    workdir = config.download_dir / f"mi_{message.from_user.id}_{target.message_id}"
    workdir.mkdir(parents=True, exist_ok=True)
    try:
        path = await _fetch_for_mediainfo(bot, target, str(workdir / sanitize_filename(name)))
        report = await mediainfo.report_text(path, name)
        url = await mediainfo.publish(name, report, message.from_user.first_name or "MediaInfo")
        await safe_edit(bot, status.chat.id, status.message_id, mediainfo.result_text(name, url),
                        K.kb([K.btn("📄 Open Media Info", url=url)], [K.close_btn()]))
    except Exception as exc:  # noqa: BLE001
        log.exception("mediainfo failed")
        await safe_edit(bot, status.chat.id, status.message_id, T.task_failed(str(exc)), K.failed_kb())
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


@router.message(Command("thumb"))
async def cmd_thumb(message: Message, bot: Bot, db: BaseDatabase) -> None:
    target = message.reply_to_message
    uid = message.from_user.id
    if target is not None:
        file_id = None
        if target.photo:
            file_id = target.photo[-1].file_id
        elif target.document and (target.document.mime_type or "").startswith("image/"):
            file_id = target.document.file_id
        if not file_id:
            await message.answer("❌ Reply to a photo with /thumb.", reply_parameters=quote(message.message_id))
            return
        await db.set_setting(uid, "tg.thumb", file_id)
        await message.answer(T.THUMB_SAVED, reply_parameters=quote(target.message_id))
        return
    settings = await db.get_settings(uid)
    thumb = settings["tg"]["thumb"]
    if not thumb:
        await message.answer(T.THUMB_NONE, reply_parameters=quote(message.message_id))
        return
    try:
        await bot.send_photo(message.chat.id, thumb, caption=T.THUMB_CURRENT, reply_markup=K.thumb_kb(),
                             reply_parameters=quote(message.message_id))
    except Exception:  # noqa: BLE001
        await bot.send_document(message.chat.id, thumb, caption=T.THUMB_CURRENT, reply_markup=K.thumb_kb(),
                                reply_parameters=quote(message.message_id))


@router.callback_query(F.data == "th:del")
async def cb_thumb_delete(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    await db.set_setting(cb.from_user.id, "tg.thumb", None)
    await cb.answer(T.THUMB_DELETED)
    await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
