"""Runs Downloader tasks (direct, HLS, DASH, social, Google Drive, bulk zip). The downloaded files then go through
the normal flow: rename/AutoRename name, Extra/Video/TG settings, the user's upload target."""
from __future__ import annotations

import html
import logging
import os
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

from bot.queue.task import Task
from bot.services import crypto
from bot.services.downloader import DownloadError
from bot.services.downloader import direct as D
from bot.services.downloader import gdrive as GD
from bot.services.downloader import hls as H
from bot.services.downloader import social as S
from bot.services.downloader.detect import Link
from bot.services import user_limits
from bot.services import video as V
from bot.services.streamable import ensure_streamable
from bot.utils.filename import apply_template, build_final_name, is_extension_allowed, parse_name, sanitize_filename
from bot.utils.helpers import quote, with_flood_wait

if TYPE_CHECKING:
    from bot.queue.pipeline import Pipeline, Prepared

log = logging.getLogger(__name__)

QUALITY_HEIGHT = {"1080p": 1080, "720p": 720, "480p": 480}


class DLError(RuntimeError):
    pass


def selector_for(quality: str, platform: str | None) -> tuple[str, bool]:
    """yt-dlp format selector for a bulk/default quality."""
    if quality == "Audio only":
        return "ba/b", True
    h = QUALITY_HEIGHT.get(quality)
    sel = f"bv*[height<={h}]+ba/b[height<={h}]/bv*+ba/b" if h else "bv*+ba/b"
    return S.no_watermark(sel, platform or ""), False


def pick_variant(master: H.Master, quality: str) -> H.Variant | None:
    if not master.variants:
        return None
    h = QUALITY_HEIGHT.get(quality)
    if not h:
        return master.variants[0]
    fitting = [v for v in master.variants if v.height and v.height <= h]
    return fitting[0] if fitting else master.variants[-1]


async def _cookies(pipe: "Pipeline", platform: str | None) -> bytes | None:
    if not platform:
        return None
    raw = await pipe.db.get_kv(f"cookies:{platform}")
    return crypto.decrypt(raw) if raw else None


def _auto_name(name: str, extra: dict) -> str:
    movie, auto = extra.get("movie_template"), extra.get("autorename")
    if movie and parse_name(name).is_movie:
        name = apply_template(movie, name)
    elif auto:
        name = apply_template(auto, name)
    return build_final_name(name, extra)


async def fetch_link(pipe: "Pipeline", task: Task, link: Link, job: dict, out_dir: str, s: dict,
                     max_bytes: int, prefer_user: bool, gdrive_token: bytes | None) -> list[str]:
    """Download one link into out_dir; returns the files."""
    dl = s["dl"]
    conns = int(dl["connections"])
    quality = job.get("quality") or dl["quality"]
    kind = link.kind
    if kind == "direct":
        path = await D.download(task, link.url, out_dir, job.get("name"), link.headers, conns, dl["aria2"], max_bytes)
        return [path]
    if kind == "hls":
        try:
            variant_url, audio_url, subs = job.get("variant"), job.get("audio"), job.get("subs") or []
            if not variant_url and not job.get("audio_only"):
                master, _dur = await H.inspect(link.url, link.headers)
                v = pick_variant(master, quality)
                if v and not master.is_media:
                    variant_url = v.url
                    rend = H.audio_rendition(master, v)
                    audio_url = rend.url if rend else None
                    subs = [(r.language, r.url) for r in H.subtitle_renditions(master, v)]
            name = job.get("name") or H.file_name(link.url)
            if job.get("audio_only"):
                name = os.path.splitext(name)[0] + ".m4a"
            path = await H.download(task, link.url, out_dir, name, link.headers, conns, variant_url, audio_url, subs,
                                    max_bytes)
            return [path]
        except H.DRMError as exc:
            raise DLError(T_dl().DRM if str(exc) == "drm" else T_dl().ENCRYPTED) from exc
        except DownloadError as exc:
            if "plan allows" in str(exc):
                raise
            log.warning("HLS downloader failed (%s); trying yt-dlp", exc)
            sel, audio_only = selector_for(quality, None)
            return await S.download(task, link.url, sel, out_dir, None, audio_only, max_bytes)
    if kind in {"social", "dash"}:
        cookies = await _cookies(pipe, link.platform)
        if link.platform in {"facebook", "tiktok", "pinterest"} and "name_stem" not in job:
            # bulk / Drive-folder style tasks: read the post first for its caption, name, thumbnail and photos
            info = await S.extract(link.url, link.platform, cookies)
            job["name_stem"] = S.file_stem(info, link.platform)
            job["thumb_url"] = info.thumbnail
            job["title"] = info.title
            if s["dl"].get("original_caption", True):
                job["original_caption"] = S.original_caption(info)
            if info.images and not any(not c.audio_only for c in info.choices):
                job["images"] = info.images
                job["slideshow_audio"] = next((c.selector for c in info.choices if c.audio_only), None)
        if job.get("images"):
            return await S.download_images(task, job["images"], out_dir, job.get("title") or "image")
        sel = job.get("format")
        audio_only = bool(job.get("audio_only"))
        if not sel:
            sel, audio_only = selector_for(quality, link.platform)
        return await S.download(task, link.url, sel, out_dir, cookies, audio_only, max_bytes)
    if kind == "gdrive":
        f = GD.DriveFile.from_dict(job["file"]) if job.get("file") else None
        if f is None:
            parsed = GD.parse_link(link.url)
            if not parsed:
                raise DLError("This Google Drive link is not supported.")
            if parsed.kind == "folder":
                raise DLError("Folder links are downloaded with the selection card (/gdrive).")
            f = await GD.metadata(parsed, gdrive_token, prefer_user)
        path, notice = await GD.download(task, f, out_dir, gdrive_token, prefer_user, max_bytes)
        if notice:
            await with_flood_wait(lambda: pipe.bot.send_message(
                task.chat_id, f"ℹ️ {html.escape(notice)}", reply_parameters=quote(task.message_id)))
        return [path]
    if kind in {"magnet", "torrent"}:
        from bot.services.downloader import download_link

        return await download_link(task, link.url, out_dir)
    raise DLError(f"Unsupported link type: {kind}")


def T_dl():
    from bot.texts import downloader as TD

    return TD


async def download_job(pipe: "Pipeline", task: Task, prep: "Prepared", workdir: Path) -> list[tuple[str, str]]:
    s = prep.settings
    max_bytes = user_limits.current().max_size
    prefer_user = bool(s["cloud"]["use_own"])
    job = task.job
    out_dir = str(workdir / "dl")
    if task.source == "bulkzip":
        return await _zip_job(pipe, task, prep, workdir, max_bytes, prefer_user)
    link = Link.from_dict(job["link"])
    try:
        files = await fetch_link(pipe, task, link, job, out_dir, s, max_bytes, prefer_user, prep.gdrive_token)
    except DLError:
        raise
    except DownloadError as exc:
        raise DLError(str(exc)) from exc
    if job.get("images") and job.get("slideshow_audio"):  # TikTok slideshow: photos + the post's audio
        try:
            files += await S.download(task, link.url, job["slideshow_audio"], str(workdir / "audio"),
                                      await _cookies(pipe, link.platform), True, max_bytes)
        except Exception as exc:  # noqa: BLE001 - the photos are still sent
            if task.cancelled:
                raise
            log.info("slideshow audio unavailable: %s", exc)
    files = [f for f in files if is_extension_allowed(os.path.basename(f), s["extra"])]
    if not files:
        raise DLError("No files left after applying the extension filters")
    # play inline in Telegram: faststart / MP4 remux; social media & streams are always converted to MP4
    convert = link.kind in {"social", "hls", "dash"}
    ready = []
    for path in files:
        task.check_cancelled()
        try:
            from bot.queue import limits

            path = await ensure_streamable(path, convert, task.report,
                                           lambda: limits.encode_slot(task.user_id, user_limits.current().max_encodes))
        except Exception as exc:  # noqa: BLE001 - the original file is still uploaded
            if task.cancelled:
                raise
            log.warning("could not make %s streamable: %s", os.path.basename(path), exc)
        ready.append(path)
    out = []
    for path in ready:
        name = os.path.basename(path)
        if task.new_name and len(ready) == 1:
            final = with_extension_of(task.new_name, path)
        elif job.get("name_stem") and (len(ready) == 1 or V.ext_of(path) not in V.IMAGE_EXTS):
            # the post's title names the video, or the audio of a photo slideshow
            final = build_final_name(f"{job['name_stem']}{os.path.splitext(path)[1]}", s["extra"])
        else:
            final = _auto_name(name, s["extra"])
        out.append((path, final))
    task.file_size = sum(os.path.getsize(p) for p, _ in out)
    return out


def with_extension_of(name: str, path: str) -> str:
    """The chosen name with the real extension of the downloaded file (a post may arrive as .m4a, a stream as
    .mp4 after remuxing...)."""
    real = os.path.splitext(path)[1]
    stem, ext = os.path.splitext(name)
    if not real or ext.lower() == real.lower():
        return name
    if V.ext_of(path) in V.VIDEO_EXTS | V.AUDIO_EXTS | V.IMAGE_EXTS:
        return f"{stem}{real}"
    return name


async def send_slideshow(pipe: "Pipeline", task: Task, prep: "Prepared", workdir: Path,
                         inputs: list[tuple[str, str]]) -> None:
    """Photo posts: the photos as an album with the original caption on the first photo, then the audio."""
    from bot.services import uploader

    s = prep.settings
    photos = [p for p, _n in inputs if V.ext_of(p) in V.IMAGE_EXTS]
    others = [(p, n) for p, n in inputs if V.ext_of(p) not in V.IMAGE_EXTS]
    original = task.job.get("original_caption")
    caption = uploader.build_caption(s["tg"]["caption"], inputs[0][1], 0, 0, original) if (
        original or s["tg"]["caption"]) else ""
    head, rest = uploader.split_caption(caption)
    first_id = await uploader.send_photo_album(pipe.bot, task, photos, head) if photos else None
    if rest:
        await uploader.send_rest(pipe.bot, task.chat_id, first_id or task.message_id, rest)
    for path, name in others:
        final = os.path.join(str(workdir / "out"), sanitize_filename(name))
        os.replace(path, final)
        await pipe._upload(task, prep, workdir, final)


async def _zip_job(pipe: "Pipeline", task: Task, prep: "Prepared", workdir: Path, max_bytes: int,
                   prefer_user: bool) -> list[tuple[str, str]]:
    s = prep.settings
    job = task.job
    links = [Link.from_dict(d) for d in job.get("links", [])]
    collected: list[str] = []
    failed: list[str] = []
    for i, link in enumerate(links, 1):
        task.check_cancelled()
        sub_dir = str(workdir / "dl" / f"{i:03d}")
        try:
            files = await fetch_link(pipe, task, link, {"quality": job.get("quality")}, sub_dir, s, max_bytes,
                                     prefer_user, prep.gdrive_token)
            collected += files
        except Exception as exc:  # noqa: BLE001 - one bad link shouldn't fail the archive
            if task.cancelled:
                raise
            log.info("bulk zip: %s failed: %s", link.url, exc)
            failed.append(link.url)
    if not collected:
        raise DLError("None of the links could be downloaded")
    zip_name = sanitize_filename(job.get("zip_name") or "Bulk Download.zip")
    zip_path = str(workdir / "dl" / zip_name)
    task.set_stage("Processing", sum(os.path.getsize(p) for p in collected))
    done = 0
    used: set[str] = set()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as zf:
        for path in collected:
            arc = os.path.basename(path)
            base, ext = os.path.splitext(arc)
            n = 2
            while arc in used:
                arc = f"{base} ({n}){ext}"
                n += 1
            used.add(arc)
            zf.write(path, arc)
            done += os.path.getsize(path)
            task.report(done, None)
            os.remove(path)
    if failed:
        job["failed"] = failed
    task.file_size = os.path.getsize(zip_path)
    return [(zip_path, zip_name)]
