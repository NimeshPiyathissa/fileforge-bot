"""Social media and "anything yt-dlp supports" (Facebook, TikTok, Pinterest, YouTube, Instagram, X, DASH .mpd...).

yt-dlp is used as a Python library inside a worker thread. Only public content is supported; for content that
needs a login the owner can upload a cookies.txt per platform (/cookies), stored encrypted and never logged.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from typing import Any

from bot.queue.task import Task, TaskCancelled
from bot.services.downloader import DownloadError
from bot.utils.filename import source_filename
from bot.utils.progress import format_size

log = logging.getLogger(__name__)
QUALITY_HEIGHTS = (2160, 1440, 1080, 720, 480, 360, 240)
LOGIN_HINTS = ("login", "log in", "sign in", "private", "cookies", "authentication", "age-restricted",
               "confirm your age", "not available in your country", "members-only", "registered users")


class SocialError(DownloadError):
    pass


@dataclass
class Choice:
    label: str
    selector: str
    audio_only: bool = False


@dataclass
class SocialInfo:
    url: str
    title: str
    uploader: str
    description: str
    duration: float
    ext: str
    choices: list[Choice] = field(default_factory=list)
    entries: list[str] = field(default_factory=list)  # playlist / board / slideshow entries
    images: list[str] = field(default_factory=list)  # photo posts (TikTok slideshows, image pins)
    platform: str = "other"
    id: str = ""
    thumbnail: str | None = None  # the post's own thumbnail (sent with the video)

    @property
    def is_playlist(self) -> bool:
        return bool(self.entries)


def version() -> str:
    try:
        from yt_dlp.version import __version__

        return __version__
    except Exception:  # noqa: BLE001
        return "not installed"


def _ffmpeg_location() -> str | None:
    from bot.services.video import FFMPEG

    return FFMPEG if os.path.sep in FFMPEG or FFMPEG.endswith(".exe") else None


def _base_opts(cookies_file: str | None) -> dict[str, Any]:
    opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 5,
        "fragment_retries": 10,
        "concurrent_fragment_downloads": 4,
        "windowsfilenames": True,
        "restrictfilenames": False,
        "logger": _QuietLogger(),
        "noplaylist": True,
    }
    if cookies_file:
        opts["cookiefile"] = cookies_file
    loc = _ffmpeg_location()
    if loc:
        opts["ffmpeg_location"] = loc
    return opts


class _QuietLogger:
    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        log.debug("yt-dlp: %s", msg[:300])

    def error(self, msg: str) -> None:
        log.debug("yt-dlp error: %s", msg[:300])


def friendly_error(exc: Exception) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(exc))
    text = text.replace("ERROR: ", "")
    low = text.lower()
    if any(h in low for h in LOGIN_HINTS):
        return "This content is private or needs a login. Only public posts can be downloaded."
    if "unsupported url" in low:
        return "This link is not supported."
    if "http error 404" in low or "not found" in low:
        return "The post was not found (deleted or private)."
    return text[:300] or "The link could not be downloaded."


def _video_formats(info: dict) -> list[dict]:
    return [f for f in info.get("formats") or [] if f.get("vcodec") not in (None, "none")]


def _audio_formats(info: dict) -> list[dict]:
    return [f for f in info.get("formats") or [] if f.get("vcodec") in (None, "none") and f.get("acodec") not in
            (None, "none")]


def _size_of(fmt: dict, duration: float) -> int:
    size = fmt.get("filesize") or fmt.get("filesize_approx") or 0
    if not size and fmt.get("tbr") and duration:
        size = int(fmt["tbr"] * 1000 / 8 * duration)
    return int(size or 0)


def no_watermark(selector: str, platform: str) -> str:
    """TikTok: prefer formats not marked as watermarked (when the source provides them)."""
    if platform != "tiktok":
        return selector
    flt = "[format_note!*=atermark]"
    parts = []
    for alt in selector.split("/"):
        video, plus, audio = alt.partition("+")
        parts.append(f"{video}{flt}{plus}{audio}")  # the filter belongs to the video format
    return "/".join(parts) + "/" + selector


def build_choices(info: dict, platform: str) -> list[Choice]:
    duration = float(info.get("duration") or 0)
    videos = _video_formats(info)
    choices: list[Choice] = []
    heights = sorted({int(f["height"]) for f in videos if f.get("height")}, reverse=True)
    best_audio = max((_size_of(f, duration) for f in _audio_formats(info)), default=0)
    for h in heights:
        if h not in QUALITY_HEIGHTS and h < 144:
            continue
        candidates = [f for f in videos if f.get("height") == h]
        size = max((_size_of(f, duration) for f in candidates), default=0)
        if size and all(f.get("acodec") in (None, "none") for f in candidates):
            size += best_audio
        label = f"{h}p" + (f" · ~{format_size(size)}" if size else "")
        selector = no_watermark(f"bv*[height<={h}]+ba/b[height<={h}]", platform)
        if platform == "facebook":
            label = ("HD · " if h >= 720 else "SD · ") + label
        choices.append(Choice(label, selector))
        if len(choices) >= 6:
            break
    if videos and not choices:
        choices.append(Choice("Best quality", no_watermark("bv*+ba/b", platform)))
    if videos or _audio_formats(info):
        choices.append(Choice("🎵 Audio only", "ba/b", audio_only=True))
    if not choices and info.get("url"):
        choices.append(Choice("Original", "b"))
    return choices


def _images(info: dict) -> list[str]:
    """Photo posts: TikTok slideshows expose images in the info dict; image pins expose the original image."""
    urls: list[str] = []
    for key in ("images", "image_post_info"):
        val = info.get(key)
        if isinstance(val, list):
            for item in val:
                u = item.get("url") if isinstance(item, dict) else item
                if isinstance(u, str):
                    urls.append(u)
    if not urls and not _video_formats(info):
        for f in info.get("formats") or []:
            if (f.get("ext") or "").lower() in {"jpg", "jpeg", "png", "webp"} and f.get("url"):
                urls.append(f["url"])
        if urls:
            urls = urls[-1:]  # the largest image of an image pin
    return urls


def best_thumbnail(info: dict) -> str | None:
    """The largest thumbnail yt-dlp knows about (falls back to the plain `thumbnail` field)."""
    thumbs = [t for t in info.get("thumbnails") or [] if isinstance(t, dict) and str(t.get("url", "")).startswith("http")]
    if thumbs:
        best = max(thumbs, key=lambda t: ((t.get("width") or 0) * (t.get("height") or 0), t.get("preference") or 0))
        if best.get("width") or len(thumbs) == 1:
            return best["url"]
    thumb = info.get("thumbnail")
    return thumb if isinstance(thumb, str) and thumb.startswith("http") else (thumbs[-1]["url"] if thumbs else None)


def original_caption(info: "SocialInfo") -> str | None:
    """The post's own text exactly as published (description, else title), hashtags and emojis kept."""
    text = (info.description or "").strip() or (info.title or "").strip()
    return text or None


def file_stem(info: "SocialInfo", platform: str) -> str:
    """Filename stem: the first 60 characters of the post title/description (Unicode kept), or {platform}_{id}."""
    for candidate in (info.title, info.description):
        text = re.sub(r"\s+", " ", (candidate or "")).strip()
        if text and text != info.id:
            text = text[:60].rstrip(" .")
            name = source_filename(text)
            if name and name.strip("_ "):
                return name
    return source_filename(f"{platform}_{info.id or 'post'}")


def _extract_sync(url: str, cookies_file: str | None, flat: bool) -> dict:
    import yt_dlp

    opts = _base_opts(cookies_file)
    opts["skip_download"] = True
    if flat:
        opts["noplaylist"] = False
        opts["extract_flat"] = "in_playlist"
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False) or {}


async def extract(url: str, platform: str, cookies: bytes | None = None) -> SocialInfo:
    cookie_path = _write_cookies(cookies)
    try:
        try:
            info = await asyncio.to_thread(_extract_sync, url, cookie_path, True)
        except Exception as exc:  # noqa: BLE001 - yt-dlp raises many types
            raise SocialError(friendly_error(exc)) from exc
    finally:
        _remove(cookie_path)
    entries: list[str] = []
    if info.get("_type") in {"playlist", "multi_video"}:
        for e in info.get("entries") or []:
            if not isinstance(e, dict):
                continue
            u = e.get("webpage_url") or e.get("url")
            if u and str(u).startswith("http"):
                entries.append(str(u))
    images = _images(info) if not entries else []
    choices = build_choices(info, platform) if not entries else []
    return SocialInfo(
        url=info.get("webpage_url") or url,
        title=(info.get("title") or info.get("id") or "video").strip(),
        uploader=(info.get("uploader") or info.get("channel") or info.get("creator") or "").strip(),
        description=(info.get("description") or "").strip(),
        duration=float(info.get("duration") or 0),
        ext=info.get("ext") or "mp4",
        choices=choices, entries=entries[:500], images=images, platform=platform,
        id=str(info.get("id") or ""), thumbnail=best_thumbnail(info))


def _download_sync(task: Task, url: str, selector: str, out_dir: str, cookies_file: str | None, audio_only: bool,
                   max_bytes: int) -> list[str]:
    import yt_dlp

    def hook(d: dict) -> None:
        if d.get("status") == "downloading":
            done = d.get("downloaded_bytes") or 0
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            if max_bytes and total and total > max_bytes:
                raise DownloadError("The file is larger than your plan allows")
            task.report(done, total or done)  # raises TaskCancelled after /cancel

    opts = _base_opts(cookies_file)
    opts.update({
        "format": selector,
        "outtmpl": os.path.join(out_dir, "%(title).150B [%(id)s].%(ext)s"),
        "progress_hooks": [hook],
        "merge_output_format": "mp4",
        "noplaylist": True,
    })
    if max_bytes:
        opts["max_filesize"] = max_bytes
    if audio_only:
        opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "m4a"}]
    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    files = [os.path.join(out_dir, f) for f in os.listdir(out_dir)
             if not f.endswith((".part", ".ytdl", ".json")) and os.path.isfile(os.path.join(out_dir, f))]
    return sorted(files)


async def download(task: Task, url: str, selector: str, out_dir: str, cookies: bytes | None = None,
                   audio_only: bool = False, max_bytes: int = 0) -> list[str]:
    os.makedirs(out_dir, exist_ok=True)
    task.set_stage("Download", 0)
    cookie_path = _write_cookies(cookies)
    try:
        files = await asyncio.to_thread(_download_sync, task, url, selector, out_dir, cookie_path, audio_only,
                                        max_bytes)
    except TaskCancelled:
        raise
    except DownloadError:
        raise
    except Exception as exc:  # noqa: BLE001
        if task.cancelled:
            raise TaskCancelled() from exc
        raise SocialError(friendly_error(exc)) from exc
    finally:
        _remove(cookie_path)
    if not files:
        raise SocialError("Nothing was downloaded (the file may be larger than your plan allows).")
    return files


async def download_images(task: Task, urls: list[str], out_dir: str, title: str) -> list[str]:
    from bot.services.downloader.direct import download as direct_download

    os.makedirs(out_dir, exist_ok=True)
    out = []
    for i, u in enumerate(urls, 1):
        name = source_filename(f"{title[:80]} {i:02d}.jpg")
        out.append(await direct_download(task, u, out_dir, name, connections=1, aria2="Off"))
    return out


def _write_cookies(data: bytes | None) -> str | None:
    if not data:
        return None
    fd, path = tempfile.mkstemp(prefix="ck_", suffix=".txt")
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    return path


def _remove(path: str | None) -> None:
    if path:
        try:
            os.remove(path)
        except OSError:
            pass


def validate_cookies(data: bytes) -> None:
    text = data.decode("utf-8", "ignore")
    lines = [ln for ln in text.splitlines() if ln.strip() and not ln.startswith("#")]
    if not lines or not all(len(ln.split("\t")) >= 7 for ln in lines[:20]):
        raise SocialError("This is not a Netscape cookies.txt file (export it with a 'Get cookies.txt' extension).")


async def update_ytdlp() -> tuple[bool, str]:
    """pip install -U yt-dlp into the running interpreter; the new version loads after /restart."""
    import sys

    from bot.utils import proc

    code, out, err = await proc.run([sys.executable, "-m", "pip", "install", "-U", "--disable-pip-version-check",
                                     "yt-dlp"], check=False)
    if code != 0:
        return False, (err or out).strip().splitlines()[-1][:300] if (err or out).strip() else f"pip exit code {code}"
    code, out, _ = await proc.run([sys.executable, "-c", "import yt_dlp.version as v; print(v.__version__)"],
                                  check=False)
    return True, out.strip() or "unknown"
