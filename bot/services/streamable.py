"""Make downloaded videos play inline in Telegram ("as uploaded"), and pick a good thumbnail.

* MP4/MOV with the moov atom after the media data -> remux with +faststart (no re-encode).
* Codecs Telegram plays: H.264 / HEVC video, AAC / MP3 audio. Other containers (MKV, WEBM, TS...) are remuxed to
  MP4 when the codecs fit; video is re-encoded to H.264 (and audio to AAC) only when the codec can't play.
* Thumbnail: the user's /thumb, else the source's own thumbnail, else a frame at 10% of the duration (never second
  0), skipping near-black frames. Always JPEG <= 320px and <= 200KB.
"""
from __future__ import annotations

import asyncio
import logging
import os
import struct
from contextlib import nullcontext
from pathlib import Path

from bot.services import image
from bot.services import video as V
from bot.utils import proc

log = logging.getLogger(__name__)
PLAYABLE_VIDEO = {"h264", "hevc"}
PLAYABLE_AUDIO = {"aac", "mp3"}
MP4_LIKE = {"mp4", "m4v", "mov"}
DARK_LUMA = 22  # average brightness (0-255) below which a frame counts as black


def moov_at_start(path: str) -> bool | None:
    """True when 'moov' comes before 'mdat' (streamable), False when after, None for non-MP4 files."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as fh:
            offset = 0
            seen_ftyp = False
            while offset + 8 <= size:
                fh.seek(offset)
                header = fh.read(16)
                if len(header) < 8:
                    return None
                box_size, box_type = struct.unpack(">I4s", header[:8])
                if box_size == 1 and len(header) >= 16:
                    box_size = struct.unpack(">Q", header[8:16])[0]
                elif box_size == 0:
                    box_size = size - offset
                kind = box_type.decode("latin-1")
                if kind == "ftyp":
                    seen_ftyp = True
                elif kind == "moov":
                    return True
                elif kind == "mdat":
                    return False if seen_ftyp else None
                if box_size < 8:
                    return None
                offset += box_size
    except OSError:
        return None
    return None


def needs_work(info: V.MediaInfo, ext: str, faststart_ok: bool | None) -> str | None:
    """'faststart' | 'remux' | 'encode' | None for a video file."""
    if not info.video:
        return None
    vcodec = info.video[0].get("codec_name", "")
    acodecs = [s.get("codec_name", "") for s in info.audio]
    codecs_ok = vcodec in PLAYABLE_VIDEO and all(a in PLAYABLE_AUDIO for a in acodecs)
    if ext in MP4_LIKE and codecs_ok:
        return "faststart" if faststart_ok is False else None
    if vcodec not in PLAYABLE_VIDEO:
        return "encode"
    return "remux"


def convert_args(src: str, dst: str, info: V.MediaInfo, mode: str) -> list[str]:
    vcodec = info.video[0].get("codec_name", "") if info.video else ""
    args = ["-i", src, "-map", "0:v:0", "-map", "0:a?", "-sn", "-dn", "-map_metadata", "0"]
    if mode == "encode" or vcodec not in PLAYABLE_VIDEO:
        args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p"]
    else:
        args += ["-c:v", "copy"]
        if vcodec == "hevc":
            args += ["-tag:v", "hvc1"]
    if all(s.get("codec_name") in PLAYABLE_AUDIO for s in info.audio):
        args += ["-c:a", "copy"]
    else:
        args += ["-c:a", "aac", "-b:a", "192k"]
    args += ["-movflags", "+faststart", dst]
    return args


async def ensure_streamable(path: str, convert_container: bool = True, report=None, encode_slot=None) -> str:
    """Return the path of a file that streams in Telegram (the same path when nothing had to change).

    `convert_container=False` keeps MKV/WEBM/... files as they are (direct links and Drive files the user may want
    in their original container); MP4/MOV files are always fixed.
    """
    ext = V.ext_of(path)
    if ext not in V.VIDEO_EXTS:
        return path
    info = await V.probe(path)
    if not info.is_video:
        return path
    mode = needs_work(info, ext, moov_at_start(path) if ext in MP4_LIKE else None)
    if mode is None or (mode in {"remux", "encode"} and ext not in MP4_LIKE and not convert_container):
        return path
    folder, name = os.path.split(path)
    stem = os.path.splitext(name)[0]
    tmp = os.path.join(folder, f".streamable_{os.getpid()}.mp4")
    slot = encode_slot() if (mode == "encode" and encode_slot) else nullcontext()
    async with slot:
        await V.run_ffmpeg(convert_args(path, tmp, info, mode), info.duration, report)
    final = os.path.join(folder, f"{stem}.mp4")
    os.remove(path)
    os.replace(tmp, final)
    log.info("made %s streamable (%s)", name, mode)
    return final


# ----------------------------------------------------------------------------
# thumbnails
# ----------------------------------------------------------------------------
def _brightness(path: str) -> float:
    from PIL import Image, ImageStat

    with Image.open(path) as im:
        return ImageStat.Stat(im.convert("L")).mean[0]


async def frame_thumbnail(src: str, info: V.MediaInfo, dst: str) -> str | None:
    """A representative frame from 10% into the video (then 25%, 50% if the frame is near black)."""
    if not info.is_video:
        return None
    for frac in (0.10, 0.25, 0.50):
        t = max(1.0, info.duration * frac) if info.duration > 2 else info.duration * frac
        try:
            await proc.run([V.FFMPEG, "-hide_banner", "-nostdin", "-y", "-ss", f"{t:.2f}", "-i", src,
                            "-vf", "thumbnail=40,scale=640:640:force_original_aspect_ratio=decrease",
                            "-frames:v", "1", "-q:v", "3", dst])
        except proc.ProcessError:
            continue
        if os.path.exists(dst) and os.path.getsize(dst) > 0:
            if await asyncio.to_thread(_brightness, dst) >= DARK_LUMA:
                return dst
    return dst if os.path.exists(dst) and os.path.getsize(dst) > 0 else None


async def source_thumbnail(url: str, workdir: str) -> str | None:
    """Download the source's own thumbnail (yt-dlp / Drive / m3u8 poster) and convert it for Telegram."""
    from bot.services.downloader import fetch_small

    raw = str(Path(workdir) / "src_thumb")
    try:
        await fetch_small(url, raw, max_bytes=8 * 1024 * 1024)
        return await image.make_tg_thumb(raw, str(Path(workdir) / "src_thumb.jpg"))
    except Exception as exc:  # noqa: BLE001 - the generated frame is the fallback
        log.info("source thumbnail unavailable: %s", exc)
        return None
