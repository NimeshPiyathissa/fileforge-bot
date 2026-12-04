"""Advanced Downloader: home screen, link prompts, auto-detection of links in messages, quality pickers (HLS /
DASH / social), Google Drive folder selection, bulk jobs, owner /cookies and /update_ytdlp."""
from __future__ import annotations

import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, Message

from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.db.models import BULK_MODES, DL_QUALITIES, cycle
from bot.handlers.common import show_section
from bot.handlers.state import Pending, pending
from bot.keyboards import downloader as KD
from bot.queue.bulk import bulk_jobs
from bot.queue.manager import QueueManager
from bot.queue.pipeline import resolve_upload
from bot.services import crypto
from bot.services.downloader import DownloadError, ensure_public_url
from bot.services.downloader import bulk as B
from bot.services.downloader import direct as D
from bot.services.downloader import gdrive as GD
from bot.services.downloader import hls as H
from bot.services.downloader import social as SO
from bot.services.downloader.detect import PLATFORMS, URL_RE, Link, classify, dedupe, extract_links
from bot.services import platforms, user_limits
from bot.texts import downloader as TD
from bot.utils.filename import build_final_name, sanitize_filename
from bot.utils.helpers import mention, quote, safe_delete, safe_edit, send_temp

log = logging.getLogger(__name__)
router = Router(name="downloader")
router.message.filter(F.chat.type == ChatType.PRIVATE)

PROMPT_TIMEOUT = 120
PICK_TTL = 1800
MAX_TXT_BYTES = 2 * 1024 * 1024


@dataclass
class Pick:
    user_id: int
    chat_id: int
    first_name: str
    message_id: int
    link: Link
    name: str
    options: list[tuple[str, dict]]  # (label, job patch)
    size_hint: int = 0
    base_job: dict = field(default_factory=dict)
    created: float = field(default_factory=time.time)


@dataclass
class DriveSelect:
    user_id: int
    chat_id: int
    first_name: str
    message_id: int
    folder: str
    files: list[GD.DriveFile]
    selected: set[int] = field(default_factory=set)
    page: int = 0
    created: float = field(default_factory=time.time)


picks: dict[str, Pick] = {}
drives: dict[str, DriveSelect] = {}


def _gc() -> None:
    now = time.time()
    for store in (picks, drives):
        for k in [k for k, v in store.items() if now - v.created > PICK_TTL]:
            store.pop(k, None)


async def upload_target(db: BaseDatabase, user_id: int) -> str:
    settings = await db.get_settings(user_id)
    doc = await db.get_user(user_id) or {}
    files = doc.get("files") or {}
    dest = resolve_upload(settings, bool(files.get("rclone")), bool(files.get("token")))
    return {"Gdrive API": "Gdrive", "Rclone": "Rclone"}.get(dest, "Telegram")


# ----------------------------------------------------------------------------
# home / menus
# ----------------------------------------------------------------------------
async def home_screen(db: BaseDatabase, user, home: bool = False):
    on = await platforms.enabled(db, user.id)
    return TD.home(mention(user.id, user.first_name), await upload_target(db, user.id)), KD.home_kb(home, on)


async def social_screen(db: BaseDatabase, user, home: bool = False):
    on = await platforms.enabled(db, user.id)
    return TD.social_menu(mention(user.id, user.first_name)), KD.social_kb(home, on)


async def open_prompt(bot: Bot, db: BaseDatabase, user, chat_id: int, mid: int, what: str, back: str) -> None:
    """Edit a menu into a link prompt (Back returns to `back`)."""
    await safe_edit(bot, chat_id, mid, TD.link_prompt(mention(user.id, user.first_name), what), KD.prompt_kb(back))
    _arm_prompt(bot, user.id, chat_id, mid, what)


@router.message(Command("dl"))
async def cmd_dl(message: Message, command: CommandObject, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    if command.args and URL_RE.search(command.args):
        await route_text(message, bot, db, queue, command.args)
        return
    text, markup = await home_screen(db, message.from_user)
    await message.answer(text, reply_markup=markup, reply_parameters=quote(message.message_id))


@router.message(Command("social"))
async def cmd_social(message: Message, command: CommandObject, bot: Bot, db: BaseDatabase,
                     queue: QueueManager) -> None:
    if command.args and URL_RE.search(command.args):
        await route_text(message, bot, db, queue, command.args)
        return
    text, markup = await social_screen(db, message.from_user)
    await message.answer(text, reply_markup=markup, reply_parameters=quote(message.message_id))


@router.message(Command("gdrive"))
async def cmd_gdrive(message: Message, command: CommandObject, bot: Bot, db: BaseDatabase,
                     queue: QueueManager) -> None:
    if command.args and URL_RE.search(command.args):
        await route_text(message, bot, db, queue, command.args)
        return
    msg = await message.answer(TD.link_prompt(mention(message.from_user.id, message.from_user.first_name), "gdrive"),
                               reply_markup=KD.prompt_kb("dl:home"), reply_parameters=quote(message.message_id))
    _arm_prompt(bot, message.from_user.id, message.chat.id, msg.message_id, "gdrive")


@router.message(Command("bulk"))
async def cmd_bulk(message: Message, command: CommandObject, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    text = message.text or ""
    body = text.split(None, 1)[1] if len(text.split(None, 1)) > 1 else ""
    if body.strip():
        await open_bulk(message, bot, db, body)
        return
    msg = await message.answer(TD.link_prompt(mention(message.from_user.id, message.from_user.first_name), "bulk"),
                               reply_markup=KD.prompt_kb("dl:home"), reply_parameters=quote(message.message_id))
    _arm_prompt(bot, message.from_user.id, message.chat.id, msg.message_id, "bulk")


def _arm_prompt(bot: Bot, user_id: int, chat_id: int, mid: int, what: str) -> None:
    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, mid)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_input(Pending("dl", user_id, chat_id, mid, {"what": what}), PROMPT_TIMEOUT, on_timeout)


PROMPT_PLATFORM = {"direct": "direct", "gdrive": "gdrive", "facebook": "facebook", "tiktok": "tiktok",
                   "pinterest": "pinterest"}


@router.callback_query(F.data.startswith("dl:"))
async def cb_dl(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    from bot.handlers.home import is_home

    parts = cb.data.split(":")
    action = parts[1]
    uid = cb.from_user.id
    if cb.message is None:
        await cb.answer(T.MENU_EXPIRED, show_alert=True)
        return
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    if action == "p" and len(parts) > 2 and PROMPT_PLATFORM.get(parts[2]):
        on = await platforms.enabled(db, uid)
        if not on.get(PROMPT_PLATFORM[parts[2]], True):
            await cb.answer(TD.turned_off(platforms.NAMES[PROMPT_PLATFORM[parts[2]]], "user"), show_alert=True)
            return
    await cb.answer()
    home = is_home(chat_id, mid)
    if action == "new":  # an old /start keyboard: open the downloader below it
        text, markup = await home_screen(db, cb.from_user)
        await bot.send_message(chat_id, text, reply_markup=markup, reply_parameters=quote(mid))
        return
    pending.pop(pending.inputs, uid)
    if action == "home":
        text, markup = await home_screen(db, cb.from_user, home)
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action == "soc":
        text, markup = await social_screen(db, cb.from_user, False)
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action == "set":
        await show_section(bot, db, cb.from_user, chat_id, mid, "dl")
    elif action == "p":
        what = parts[2]
        back = "dl:soc" if what in PLATFORMS else "dl:home"
        await open_prompt(bot, db, cb.from_user, chat_id, mid, what, back)


async def handle_prompt(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, p: Pending) -> None:
    """Reply to a link prompt (routed by handlers/inputs.py)."""
    what = p.data["what"]
    if what == "bulk":
        text = message.text or message.caption or ""
        if message.document and (message.document.file_name or "").lower().endswith(".txt"):
            text = await _read_txt(bot, message)
        if not URL_RE.search(text or ""):
            await send_temp(bot, message.chat.id, TD.NO_LINKS)
            return
        pending.pop(pending.inputs, p.user_id)
        await safe_delete(bot, p.chat_id, p.message_id)
        await open_bulk(message, bot, db, text)
        return
    if not message.text or not URL_RE.search(message.text):
        await send_temp(bot, message.chat.id, TD.NOT_A_LINK)
        return
    pending.pop(pending.inputs, p.user_id)
    await safe_delete(bot, p.chat_id, p.message_id)
    links = extract_links(message.text)
    if what in PLATFORMS:
        for link in links:
            if link.kind not in {"social", "gdrive"}:
                link.kind, link.platform = "social", what
    await route_links(message, bot, db, queue, links)


async def _read_txt(bot: Bot, message: Message) -> str:
    import io

    if (message.document.file_size or 0) > MAX_TXT_BYTES:
        return ""
    buf = io.BytesIO()
    await bot.download(message.document.file_id, destination=buf)
    return B.decode_txt(buf.getvalue())


# ----------------------------------------------------------------------------
# auto-detect: any message with http(s) links
# ----------------------------------------------------------------------------
def _has_http_link(message: Message) -> bool:
    text = message.text or ""
    return bool(text) and not text.startswith("/") and bool(URL_RE.search(text)) and "http" in text.lower()


@router.message(_has_http_link)
async def on_links(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    await route_text(message, bot, db, queue, message.text)


def _is_txt(message: Message) -> bool:
    return bool(message.document and (message.document.file_name or "").lower().endswith(".txt"))


@router.message(_is_txt)
async def on_txt(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    """A .txt full of links opens the bulk card (other .txt files keep the normal rename flow)."""
    text = await _read_txt(bot, message)
    links = extract_links(text)
    if len(links) >= 2:
        await open_bulk(message, bot, db, text)
        return
    from bot.handlers.files import on_file

    await on_file(message, bot, db, queue)


async def route_text(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, text: str) -> None:
    await route_links(message, bot, db, queue, dedupe(extract_links(text)))


async def route_links(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, links: list[Link]) -> None:
    if not links:
        await message.answer(TD.NO_LINKS, reply_parameters=quote(message.message_id))
        return
    if len(links) > 1:
        await open_bulk(message, bot, db, "\n".join(_line(link) for link in links))
        return
    await route_one(message, bot, db, queue, links[0])


def _line(link: Link) -> str:
    return link.url + "".join(f" | {k}: {v}" for k, v in link.headers.items())


async def route_one(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, link: Link) -> None:
    from bot.handlers.files import check_limits, on_link

    if link.kind in {"magnet", "torrent"}:
        await on_link(message.model_copy(update={"text": link.url}), bot, db, queue)  # the existing mirror flow
        return
    off = await platforms.blocked(db, message.from_user.id, link)
    if off:
        name, by = off
        await message.answer(TD.turned_off(name, by), reply_markup=KD.turned_off_kb() if by == "user" else None,
                             reply_parameters=quote(message.message_id))
        return
    if not await check_limits(message, db, queue, 0):
        return
    status = await message.answer(TD.READING, reply_parameters=quote(message.message_id))
    try:
        if link.kind == "direct":
            await _route_direct(message, bot, db, queue, link, status)
        elif link.kind == "hls":
            await _route_hls(message, bot, db, queue, link, status)
        elif link.kind in {"social", "dash"}:
            await _route_social(message, bot, db, queue, link, status)
        elif link.kind == "gdrive":
            await _route_drive(message, bot, db, queue, link, status)
    except H.DRMError as exc:
        await safe_edit(bot, status.chat.id, status.message_id, TD.DRM if str(exc) == "drm" else TD.ENCRYPTED,
                        KD.prompt_kb("dl:home"))
    except (DownloadError, ValueError) as exc:
        await safe_edit(bot, status.chat.id, status.message_id, T.task_failed(str(exc)), _close_kb())
    except Exception as exc:  # noqa: BLE001
        log.exception("link routing failed")
        await safe_edit(bot, status.chat.id, status.message_id, T.task_failed(str(exc) or "Error"), _close_kb())


def _close_kb():
    from bot import keyboards as K

    return K.kb([K.close_btn()])


def _draft(message: Message, link: Link, name: str, size: int, job: dict) -> dict:
    return {
        "user_id": message.from_user.id, "chat_id": message.chat.id, "first_name": message.from_user.first_name,
        "source": "dl", "message_id": message.message_id, "original_name": name, "file_size": size,
        "media_type": "document", "link": link.url, "job": {"link": link.to_dict(), **job}, "new_name": "",
    }


async def start_named(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, draft: dict,
                      ask: bool | None = None) -> None:
    """The name comes from the source (Content-Disposition / URL / Drive / m3u8 folder / post title).

    Manual Rename Mode is only used when "Ask Filename For Links" is on (never for social media posts).
    AutoRename / Movie templates still apply when "Auto Rename" is enabled.
    """
    from bot.handlers.files import auto_name, open_rename, proceed

    settings = await db.get_settings(message.from_user.id)
    name = sanitize_filename(draft["original_name"] or "download")
    draft["original_name"] = name
    if ask is None:
        ask = bool(settings["dl"].get("ask_filename"))
    if ask:
        await open_rename(bot, message, draft, name)
        return
    templated = auto_name(name, settings["extra"]) if settings["dl"]["auto_rename"] else None
    draft["new_name"] = build_final_name(templated or name, settings["extra"])
    await proceed(bot, db, queue, draft)


async def _route_direct(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, link: Link,
                        status: Message) -> None:
    rf = await D.probe(link.url, link.headers)
    if rf.is_html:  # a web page: let yt-dlp find the media on it
        await safe_edit(bot, status.chat.id, status.message_id, TD.HTML_PAGE)
        link = Link(link.url, "social", "other", link.headers)
        await _route_social(message, bot, db, queue, link, status)
        return
    plan = user_limits.current()
    if rf.size and rf.size > plan.max_size:
        from bot.utils.progress import format_size

        await safe_edit(bot, status.chat.id, status.message_id,
                        T.SIZE_LIMIT.format(size=format_size(rf.size), max=format_size(plan.max_size)), _close_kb())
        return
    await safe_delete(bot, status.chat.id, status.message_id)
    await start_named(message, bot, db, queue, _draft(message, link, rf.name, rf.size, {}))


async def _route_hls(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, link: Link,
                     status: Message) -> None:
    master, duration = await H.inspect(link.url, link.headers)
    name = H.file_name(link.url)
    poster = master.poster
    options: list[tuple[str, dict]] = []
    if not master.is_media:
        for v in master.variants:
            rend = H.audio_rendition(master, v)
            subs = [(r.language, r.url) for r in H.subtitle_renditions(master, v)]
            options.append((H.quality_label(v, duration), {"variant": v.url, "audio": rend.url if rend else None,
                                                          "subs": subs, "size": H.estimate_size(v.bandwidth, duration)}))
        audio = H.audio_only_variant(master)
        if audio is not None:
            options.append(("🎵 Audio only", {"variant": audio.url, "audio": None, "subs": [], "audio_only": True}))
    if len(options) <= 1:
        await safe_delete(bot, status.chat.id, status.message_id)
        job = dict(options[0][1]) if options else {}
        size = job.pop("size", 0) if job else 0
        if poster:
            job["thumb_url"] = poster
        await start_named(message, bot, db, queue, _draft(message, link, name, size, job))
        return
    await _show_picker(bot, status, message, link, name, options, duration, "m3u8 / HLS",
                       {"thumb_url": poster} if poster else None)


NO_QUESTIONS = {"facebook", "tiktok", "pinterest"}


async def _route_social(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, link: Link,
                        status: Message) -> None:
    await ensure_public_url(link.url)
    platform = link.platform or ("other" if link.kind == "dash" else classify(link.url)[1] or "other")
    raw = await db.get_kv(f"cookies:{platform}")
    info = await SO.extract(link.url, platform, crypto.decrypt(raw) if raw else None)
    settings = await db.get_settings(message.from_user.id)
    if info.is_playlist:  # board / playlist -> bulk
        await safe_delete(bot, status.chat.id, status.message_id)
        await open_bulk(message, bot, db, "\n".join(info.entries))
        return
    original = None
    if platform in NO_QUESTIONS:
        if settings["dl"].get("original_caption", True):
            original = SO.original_caption(info)
    elif settings["dl"]["caption"]:
        original = TD.plain_caption(info.title, info.uploader)
    stem = SO.file_stem(info, platform)
    base = {"original_caption": original, "title": info.title, "thumb_url": info.thumbnail, "name_stem": stem}
    if info.images and (not info.choices or platform in NO_QUESTIONS):
        # photo post (TikTok slideshow / image pin): album with the caption on the first photo, then the audio
        await safe_delete(bot, status.chat.id, status.message_id)
        audio = next((c.selector for c in info.choices if c.audio_only), None)
        job = {**base, "images": info.images, "slideshow_audio": audio}
        await start_named(message, bot, db, queue, _draft(message, link, f"{stem}.jpg", 0, job), ask=False)
        return
    if not info.choices:
        raise SO.SocialError("No downloadable media found on this page.")
    name = sanitize_filename(f"{stem}.{'mp4' if info.ext not in {'jpg', 'png', 'webp'} else info.ext}")
    if platform in NO_QUESTIONS:  # no quality question either: the Default Quality setting decides
        from bot.queue.dl_task import selector_for

        selector, audio_only = selector_for(settings["dl"]["quality"], platform)
        if not any(not c.audio_only for c in info.choices):
            selector, audio_only = info.choices[0].selector, info.choices[0].audio_only
        await safe_delete(bot, status.chat.id, status.message_id)
        job = {**base, "format": selector, "audio_only": audio_only}
        await start_named(message, bot, db, queue, _draft(message, link, name, 0, job), ask=False)
        return
    options = [(c.label, {"format": c.selector, "audio_only": c.audio_only}) for c in info.choices]
    if info.images:
        options.insert(0, ("🖼 Photos (album)", {"images": info.images}))
    if len(options) == 1:
        await safe_delete(bot, status.chat.id, status.message_id)
        await start_named(message, bot, db, queue, _draft(message, link, name, 0, {**base, **options[0][1]}),
                          ask=False)
        return
    source = PLATFORMS.get(platform, "Link") if link.kind != "dash" else "DASH (mpd)"
    await _show_picker(bot, status, message, link, name, options, info.duration, source, base)


async def _show_picker(bot: Bot, status: Message, message: Message, link: Link, name: str,
                       options: list[tuple[str, dict]], duration: float, source: str, base: dict | None = None) -> None:
    _gc()
    sid = secrets.token_hex(4)
    picks[sid] = Pick(message.from_user.id, message.chat.id, message.from_user.first_name, message.message_id, link,
                      name, options[:12], base_job=base or {})
    await safe_edit(bot, status.chat.id, status.message_id, TD.quality_card(name, duration, source),
                    KD.quality_kb(sid, [label for label, _ in options[:12]]))


@router.callback_query(F.data.startswith("dq:"))
async def cb_quality(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    _, sid, choice = cb.data.split(":", 2)
    pick = picks.get(sid)
    if pick is None or pick.user_id != cb.from_user.id:
        await cb.answer(TD.QUALITY_EXPIRED, show_alert=True)
        return
    picks.pop(sid, None)  # before any await: a double tap must not start two downloads
    await cb.answer()
    await safe_delete(bot, cb.message.chat.id, cb.message.message_id)
    if choice == "x":
        return
    label, patch = pick.options[int(choice)]
    job = {**pick.base_job, **patch}
    size = int(job.pop("size", 0) or 0)
    name = pick.name
    if job.get("audio_only"):
        name = name.rsplit(".", 1)[0] + ".m4a"
    elif job.get("images"):
        name = name.rsplit(".", 1)[0] + ".jpg"
    original = cb.message.reply_to_message
    message = original if original is not None else cb.message
    message = message.model_copy(update={"from_user": cb.from_user, "message_id": pick.message_id})
    draft = {
        "user_id": pick.user_id, "chat_id": pick.chat_id, "first_name": pick.first_name, "source": "dl",
        "message_id": pick.message_id, "original_name": name, "file_size": size, "media_type": "document",
        "link": pick.link.url, "job": {"link": pick.link.to_dict(), **job}, "new_name": "",
    }
    await start_named(message, bot, db, queue, draft, ask=False if pick.link.kind == "social" else None)


# ----------------------------------------------------------------------------
# Google Drive
# ----------------------------------------------------------------------------
async def _drive_tokens(db: BaseDatabase, user_id: int) -> tuple[bytes | None, bool]:
    settings = await db.get_settings(user_id)
    doc = await db.get_user(user_id) or {}
    token = crypto.decrypt((doc.get("files") or {}).get("token"))
    return token, bool(settings["cloud"]["use_own"])


async def _route_drive(message: Message, bot: Bot, db: BaseDatabase, queue: QueueManager, link: Link,
                       status: Message) -> None:
    parsed = GD.parse_link(link.url)
    if parsed is None:
        raise GD.DriveError("This Google Drive link is not supported.")
    token, prefer_user = await _drive_tokens(db, message.from_user.id)
    if parsed.kind == "folder":
        folder, files = await GD.list_folder(parsed, token, prefer_user)
        if not files:
            await safe_edit(bot, status.chat.id, status.message_id, TD.FOLDER_EMPTY, _close_kb())
            return
        _gc()
        sid = secrets.token_hex(4)
        drives[sid] = DriveSelect(message.from_user.id, message.chat.id, message.from_user.first_name,
                                  message.message_id, folder, files)
        await _show_drive(bot, status.chat.id, status.message_id, sid)
        return
    f = await GD.metadata(parsed, token, prefer_user)
    plan = user_limits.current()
    if f.size and f.size > plan.max_size:
        from bot.utils.progress import format_size

        await safe_edit(bot, status.chat.id, status.message_id,
                        T.SIZE_LIMIT.format(size=format_size(f.size), max=format_size(plan.max_size)),
                        _close_kb())
        return
    await safe_delete(bot, status.chat.id, status.message_id)
    job = {"file": f.to_dict()}
    if f.thumbnail:
        job["thumb_url"] = f.thumbnail
    await start_named(message, bot, db, queue, _draft(message, link, f.final_name, f.size, job))


async def _show_drive(bot: Bot, chat_id: int, mid: int, sid: str) -> None:
    d = drives[sid]
    pages = max(1, (len(d.files) + KD.PER_PAGE - 1) // KD.PER_PAGE)
    size = sum(d.files[i].size for i in d.selected)
    await safe_edit(bot, chat_id, mid,
                    TD.drive_folder(mention(d.user_id, d.first_name), d.folder, len(d.files), len(d.selected), size,
                                    d.page + 1, pages),
                    KD.drive_kb(sid, d.files, d.selected, d.page))


@router.callback_query(F.data.startswith("gd:"))
async def cb_drive(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    parts = cb.data.split(":")
    sid, action = parts[1], parts[2]
    d = drives.get(sid)
    if d is None or d.user_id != cb.from_user.id:
        await cb.answer(TD.QUALITY_EXPIRED, show_alert=True)
        return
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    if action == "go":
        if not d.selected:
            await cb.answer(TD.SELECT_SOMETHING, show_alert=True)
            return
        drives.pop(sid, None)  # before any await: a double tap must not queue the files twice
        await cb.answer()
        await safe_delete(bot, chat_id, mid)
        settings = await db.get_settings(d.user_id)
        links = []
        for i in sorted(d.selected):
            f = d.files[i]
            links.append((Link(f"https://drive.google.com/file/d/{f.id}/view", "gdrive"), f))
        await _start_drive_files(bot, db, queue, d, links, settings)
        return
    await cb.answer()
    if action == "t":
        i = int(parts[3])
        d.selected.symmetric_difference_update({i})
    elif action == "all":
        d.selected = set(range(len(d.files)))
    elif action == "none":
        d.selected.clear()
    elif action == "p":
        d.page = int(parts[3])
    elif action == "x":
        drives.pop(sid, None)
        await safe_delete(bot, chat_id, mid)
        return
    await _show_drive(bot, chat_id, mid, sid)


async def _start_drive_files(bot: Bot, db: BaseDatabase, queue: QueueManager, d: DriveSelect,
                             items: list[tuple[Link, GD.DriveFile]], settings: dict) -> None:
    """Every selected file becomes a task (bulk-style); the folder path goes into the caption."""
    if await _disk_full(bot, d.chat_id, d.message_id):
        return
    plan = user_limits.current()
    mode = settings["dl"]["bulk_mode"] if settings["dl"]["bulk_mode"] != "Zip all" else "One by one"
    job = bulk_jobs.create(user_id=d.user_id, chat_id=d.chat_id, first_name=d.first_name, message_id=d.message_id,
                           links=[link for link, _f in items], quality="Best", mode=mode)
    for link, f in items:
        job.extras[link.url] = {"file": f.to_dict(), "caption": TD.drive_path_caption(f.path, f.final_name),
                                "display_name": f.final_name, **({"thumb_url": f.thumbnail} if f.thumbnail else {})}
    await bulk_jobs.start(job, plan.parallel_downloads, plan.max_tasks)
    await send_temp(bot, d.chat_id, TD.BULK_STARTED.format(n=len(items)), delay=6, reply_to=d.message_id)


# ----------------------------------------------------------------------------
# Bulk
# ----------------------------------------------------------------------------
async def open_bulk(message: Message, bot: Bot, db: BaseDatabase, text: str) -> None:
    parsed = B.parse(text)
    if not parsed.links:
        await message.answer(TD.NO_LINKS, reply_parameters=quote(message.message_id))
        return
    uid = message.from_user.id
    plan = user_limits.current()
    settings = await db.get_settings(uid)
    allowed = []
    for link in parsed.links:  # links of platforms that are turned off are skipped (counted as invalid)
        if await platforms.blocked(db, uid, link):
            parsed.invalid += 1
        else:
            allowed.append(link)
    parsed.links = allowed
    if not allowed:
        await message.answer(TD.NO_LINKS, reply_parameters=quote(message.message_id))
        return
    links = parsed.links[:plan.max_bulk]
    job = bulk_jobs.create(user_id=uid, chat_id=message.chat.id, first_name=message.from_user.first_name or "User",
                           message_id=message.message_id, links=links, quality=settings["dl"]["quality"],
                           mode=settings["dl"]["bulk_mode"])
    target = await upload_target(db, uid)
    text_out = TD.bulk_card(mention(uid, message.from_user.first_name), parsed.counts, len(parsed.links),
                            parsed.invalid, target, parsed.duplicates, plan.max_bulk)
    msg = await message.answer(text_out, reply_markup=KD.bulk_kb(job.id, job.quality, job.mode),
                               reply_parameters=quote(message.message_id))
    job.card_id = msg.message_id


@router.callback_query(F.data.startswith("bk:"))
async def cb_bulk(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    _, bid, action = cb.data.split(":", 2)
    job = bulk_jobs.get(bid, cb.from_user.id)
    if job is None:
        await cb.answer(TD.QUALITY_EXPIRED, show_alert=True)
        return
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    if action in {"q", "m"}:
        if job.started:
            await cb.answer()
            return
        if action == "q":
            job.quality = cycle(DL_QUALITIES, job.quality)
        else:
            job.mode = cycle(BULK_MODES, job.mode)
        await cb.answer(T.SETTING_UPDATED)
        await safe_edit(bot, chat_id, mid, cb.message.html_text if cb.message.text else "",
                        KD.bulk_kb(job.id, job.quality, job.mode))
        return
    await cb.answer()
    if action == "ls":
        await bot.send_message(chat_id, TD.bulk_list([link.url for link in job.links]),
                               reply_markup=_close_kb(), reply_parameters=quote(mid))
    elif action == "x":
        bulk_jobs.jobs.pop(bid, None)
        await safe_delete(bot, chat_id, mid)
    elif action in {"go", "rt"} and await _disk_full(bot, chat_id, mid):
        return
    elif action == "go":
        if job.started:
            return
        job.started = True  # set before any await: a double tap must not start the job twice
        plan = user_limits.current()
        await safe_delete(bot, chat_id, mid)
        await bulk_jobs.start(job, plan.parallel_downloads, plan.max_tasks)
    elif action == "rt":
        failed = [u for u in job.failed if u]
        if not failed:
            return
        job.failed = []  # a second tap finds nothing left to retry
        retry = bulk_jobs.create(user_id=job.user_id, chat_id=job.chat_id, first_name=job.first_name,
                                 message_id=job.message_id, links=dedupe(extract_links("\n".join(failed))),
                                 quality=job.quality, mode=job.mode if job.mode != "Zip all" else "One by one")
        plan = user_limits.current()
        await safe_delete(bot, chat_id, mid)
        await bulk_jobs.start(retry, plan.parallel_downloads, plan.max_tasks)


async def _disk_full(bot: Bot, chat_id: int, reply_to: int) -> bool:
    """Low-disk guard for buttons that start many tasks at once."""
    from bot.services import disk

    error = disk.guard_error()
    if error:
        await bot.send_message(chat_id, error, reply_parameters=quote(reply_to))
    return bool(error)


def forget_user(user_id: int) -> None:
    """/clearall: drop the user's quality pickers and Drive selections."""
    for store in (picks, drives):
        for key in [k for k, v in store.items() if v.user_id == user_id]:
            store.pop(key, None)


# ----------------------------------------------------------------------------
# owner: global platform switches
# ----------------------------------------------------------------------------
@router.message(Command("platforms"))
async def cmd_platforms(message: Message, db: BaseDatabase) -> None:
    if not config.is_owner(message.from_user.id):
        await message.answer(T.NOT_OWNER, reply_parameters=quote(message.message_id))
        return
    off = await platforms.admin_off(db)
    await message.answer(TD.platforms_admin(off), reply_markup=KD.platforms_admin_kb(off),
                         reply_parameters=quote(message.message_id))


@router.callback_query(F.data.startswith("pf:"))
async def cb_platforms(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    if not config.is_owner(cb.from_user.id):
        await cb.answer(T.NOT_OWNER, show_alert=True)
        return
    key = cb.data.split(":", 1)[1]
    if key not in platforms.KEYS:
        await cb.answer(T.MENU_EXPIRED, show_alert=True)
        return
    off = await platforms.admin_off(db)
    off = await platforms.set_admin(db, key, key in off)
    await cb.answer(T.SETTING_UPDATED)
    await safe_edit(bot, cb.message.chat.id, cb.message.message_id, TD.platforms_admin(off),
                    KD.platforms_admin_kb(off))


# ----------------------------------------------------------------------------
# owner: cookies, yt-dlp update
# ----------------------------------------------------------------------------
async def _saved_cookies(db: BaseDatabase) -> set[str]:
    return {k for k in PLATFORMS if await db.get_kv(f"cookies:{k}")}


@router.message(Command("cookies"))
async def cmd_cookies(message: Message, db: BaseDatabase) -> None:
    if not config.is_owner(message.from_user.id):
        await message.answer(T.NOT_OWNER, reply_parameters=quote(message.message_id))
        return
    await message.answer(TD.COOKIES_MENU, reply_markup=KD.cookies_kb(await _saved_cookies(db)),
                         reply_parameters=quote(message.message_id))


@router.callback_query(F.data.startswith("ck:"))
async def cb_cookies(cb: CallbackQuery, bot: Bot, db: BaseDatabase) -> None:
    if not config.is_owner(cb.from_user.id):
        await cb.answer(T.NOT_OWNER, show_alert=True)
        return
    _, action, platform = cb.data.split(":", 2)
    if platform not in PLATFORMS:
        await cb.answer()
        return
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    if action == "rm":
        await db.set_kv(f"cookies:{platform}", None)
        await cb.answer(TD.COOKIES_REMOVED.format(platform=PLATFORMS[platform]))
        await safe_edit(bot, chat_id, mid, TD.COOKIES_MENU, KD.cookies_kb(await _saved_cookies(db)))
        return
    await cb.answer()
    await safe_edit(bot, chat_id, mid, TD.COOKIES_PROMPT.format(platform=PLATFORMS[platform]), _close_kb())

    async def on_timeout() -> None:
        await safe_delete(bot, chat_id, mid)
        await send_temp(bot, chat_id, T.TIMEOUT)

    pending.set_input(Pending("cookies", cb.from_user.id, chat_id, mid, {"platform": platform}), PROMPT_TIMEOUT,
                      on_timeout)


async def handle_cookies(message: Message, bot: Bot, db: BaseDatabase, p: Pending) -> None:
    import io

    platform = p.data["platform"]
    doc = message.document
    # the file contains session cookies: delete it from the chat right away, never log its content
    await safe_delete(bot, message.chat.id, message.message_id)
    if not doc or (doc.file_size or 0) > 1024 * 1024:
        await send_temp(bot, message.chat.id, "❌ Send cookies.txt as a file (max 1MB).")
        return
    buf = io.BytesIO()
    await bot.download(doc.file_id, destination=buf)
    data = buf.getvalue()
    try:
        SO.validate_cookies(data)
    except SO.SocialError as exc:
        await send_temp(bot, message.chat.id, f"❌ {T.html.escape(str(exc))}", delay=6)
        return
    pending.pop(pending.inputs, p.user_id)
    await db.set_kv(f"cookies:{platform}", crypto.encrypt(data))
    await safe_edit(bot, p.chat_id, p.message_id, TD.COOKIES_SAVED.format(platform=PLATFORMS[platform]),
                    KD.cookies_kb(await _saved_cookies(db)))


@router.message(Command("update_ytdlp"))
async def cmd_update_ytdlp(message: Message, bot: Bot) -> None:
    if not config.is_owner(message.from_user.id):
        await message.answer(T.NOT_OWNER, reply_parameters=quote(message.message_id))
        return
    status = await message.answer(TD.YTDLP_UPDATING, reply_parameters=quote(message.message_id))
    ok, detail = await SO.update_ytdlp()
    text = TD.YTDLP_DONE.format(version=T.html.escape(detail)) if ok else TD.YTDLP_FAILED.format(
        error=T.html.escape(detail))
    await safe_edit(bot, status.chat.id, status.message_id, text, _close_kb())


def selection_summary(job: Any) -> str:  # pragma: no cover - debug helper
    return f"{job.id}: {job.position}/{len(job.links)}"
