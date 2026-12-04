"""ffmpeg / ffprobe based video tools."""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from bot.utils import proc
from bot.utils.filename import split_ext

log = logging.getLogger(__name__)

FFMPEG = os.getenv("FFMPEG_BIN", "ffmpeg")
FFPROBE = os.getenv("FFPROBE_BIN", "ffprobe")
FONT_PATH = os.getenv("FONT_PATH", "").strip() or (
    os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", "arialbd.ttf") if os.name == "nt"
    else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

VIDEO_EXTS = {"mkv", "mp4", "m4v", "mov", "avi", "webm", "ts", "m2ts", "flv", "wmv", "mpg", "mpeg", "3gp"}
AUDIO_EXTS = {"mp3", "m4a", "aac", "flac", "wav", "ogg", "opus", "ac3", "eac3", "dts", "mka", "wma"}
IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "bmp"}
TEXT_SUBS = {"subrip", "ass", "ssa", "mov_text", "webvtt", "text", "srt"}
MP4_LIKE = {"mp4", "m4v", "mov", "3gp"}

Report = Callable[[float, float], None]


@dataclass
class MediaInfo:
    raw: dict

    @property
    def streams(self) -> list[dict]:
        return self.raw.get("streams", [])

    def of(self, kind: str) -> list[dict]:
        return [s for s in self.streams if s.get("codec_type") == kind]

    @property
    def video(self) -> list[dict]:
        return [s for s in self.of("video") if not (s.get("disposition") or {}).get("attached_pic")]

    @property
    def audio(self) -> list[dict]:
        return self.of("audio")

    @property
    def subs(self) -> list[dict]:
        return self.of("subtitle")

    @property
    def attachments(self) -> list[dict]:
        return self.of("attachment")

    @property
    def duration(self) -> float:
        try:
            return float(self.raw.get("format", {}).get("duration") or 0)
        except (TypeError, ValueError):
            return 0.0

    @property
    def width(self) -> int:
        return int(self.video[0].get("width") or 0) if self.video else 0

    @property
    def height(self) -> int:
        return int(self.video[0].get("height") or 0) if self.video else 0

    @property
    def is_video(self) -> bool:
        return bool(self.video) and self.duration > 0


def ext_of(path: str | Path) -> str:
    return split_ext(Path(path).name)[1].lower()


def is_video_file(path: str | Path) -> bool:
    return ext_of(path) in VIDEO_EXTS


def is_audio_file(path: str | Path) -> bool:
    return ext_of(path) in AUDIO_EXTS


async def probe(path: str | Path) -> MediaInfo:
    try:
        _, out, _ = await proc.run(
            [FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)]
        )
        return MediaInfo(json.loads(out or "{}"))
    except (proc.ProcessError, json.JSONDecodeError, FileNotFoundError) as exc:
        log.debug("ffprobe failed for %s: %s", path, exc)
        return MediaInfo({})


_TIME_RE = re.compile(r"out_time_(?:ms|us)=(\d+)")


class FFProgress:
    """Parses `-progress pipe:1` key=value lines: out_time vs duration -> fraction, plus fps and speed."""

    def __init__(self, duration: float) -> None:
        self.duration = duration
        self.fraction = 0.0
        self.fps = 0.0
        self.speed = 0.0

    def feed(self, line: str) -> bool:
        """Returns True when the fraction changed."""
        key, _, value = line.strip().partition("=")
        if key in {"out_time_us", "out_time_ms"} and value.strip().lstrip("-").isdigit():
            if self.duration > 0:
                self.fraction = max(0.0, min(1.0, int(value) / 1_000_000 / self.duration))
                return True
        elif key == "fps":
            try:
                self.fps = float(value)
            except ValueError:
                pass
        elif key == "speed":
            try:
                self.speed = float(value.strip().rstrip("x"))
            except ValueError:
                pass
        return False

    @property
    def stats(self) -> str:
        parts = []
        if self.fps > 0:
            parts.append(f"{self.fps:.1f} fps")
        if self.speed > 0:
            parts.append(f"{self.speed:.2f}x")
        return " · ".join(parts)


async def run_ffmpeg(args: list[str], duration: float, report: Report | None, total_size: float = 0,
                     cwd: str | None = None) -> None:
    """Run ffmpeg reporting progress as (processed_bytes_estimate, total)."""
    total = total_size or duration or 1
    progress = FFProgress(duration)
    owner = getattr(report, "__self__", None)  # Task.report -> live fps/speed on the progress card

    def on_line(line: str) -> None:
        if progress.feed(line) and report:
            report(progress.fraction * total, total)
        if owner is not None and hasattr(owner, "ff_stats"):
            owner.ff_stats = progress.stats or None

    cmd = [FFMPEG, "-hide_banner", "-nostdin", "-y", "-progress", "pipe:1", "-nostats", *args]
    try:
        await proc.run(cmd, on_stdout=on_line, cwd=cwd)
    finally:
        if owner is not None and hasattr(owner, "ff_stats"):
            owner.ff_stats = None
    if report:
        report(total, total)


# ----------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------
def _lang(stream: dict) -> str:
    return ((stream.get("tags") or {}).get("language") or "").lower()


def _matches(stream: dict, pos: int, keys: list[str]) -> bool:
    lang = _lang(stream)
    return str(pos) in keys or (lang and (lang in keys or lang[:2] in keys))


def select_streams(streams: list[dict], keep: list[str] | None, swap: list[str] | None) -> list[dict]:
    """Filter by kept languages/indexes, then move the swap target to the front."""
    chosen = list(streams)
    if keep:
        filtered = [s for i, s in enumerate(streams) if _matches(s, i, keep)]
        chosen = filtered or chosen  # never drop every track
    if swap:
        first = [s for s in chosen if _matches(s, streams.index(s), swap)]
        if first:
            chosen = [first[0]] + [s for s in chosen if s is not first[0]]
    return chosen


def _split_keys(value: str | None) -> list[str] | None:
    if not value:
        return None
    return [p.strip().lower() for p in re.split(r"[\s,|]+", value) if p.strip()]


async def image_to_jpeg(src: str, dst: str) -> str:
    await proc.run([FFMPEG, "-hide_banner", "-y", "-i", src, "-frames:v", "1", "-q:v", "2", dst])
    return dst


# ----------------------------------------------------------------------------
# passes
# ----------------------------------------------------------------------------
async def streams_pass(
    src: str, dst: str, info: MediaInfo, vsettings: dict, metadata: str | None, cover: str | None, report: Report | None
) -> bool:
    """Lossless pass: keep/swap tracks, metadata, cover attachment. Returns False when nothing to do."""
    use_tools = vsettings.get("enabled")
    keep_a = _split_keys(vsettings.get("kept_audio")) if use_tools else None
    keep_s = _split_keys(vsettings.get("kept_subs")) if use_tools else None
    swap_a = _split_keys(vsettings.get("audio_swap")) if use_tools else None
    swap_s = _split_keys(vsettings.get("sub_swap")) if use_tools else None
    if not any([keep_a, keep_s, swap_a, swap_s, metadata, cover]):
        return False

    out_ext = ext_of(dst)
    mp4 = out_ext in MP4_LIKE
    audio = select_streams(info.audio, keep_a, swap_a)
    subs = select_streams(info.subs, keep_s, swap_s)
    if mp4:
        subs = [s for s in subs if s.get("codec_name") in TEXT_SUBS]

    args = ["-i", src]
    if cover and mp4:
        args += ["-i", cover]
    args += ["-map", "0:v?"]
    for s in audio:
        args += ["-map", f"0:{s['index']}"]
    for s in subs:
        args += ["-map", f"0:{s['index']}"]
    if not mp4:
        args += ["-map", "0:t?"]
    args += ["-map_chapters", "0", "-c", "copy"]
    if mp4 and subs:
        args += ["-c:s", "mov_text"]
    if swap_a or keep_a:
        for i in range(len(audio)):
            args += [f"-disposition:a:{i}", "default" if i == 0 else "0"]
    if swap_s or keep_s:
        for i in range(len(subs)):
            args += [f"-disposition:s:{i}", "default" if i == 0 else "0"]
    if metadata:
        args += ["-metadata", f"title={metadata}", "-metadata", f"author={metadata}",
                 "-metadata", f"artist={metadata}", "-metadata", f"comment={metadata}"]
        args += ["-metadata:s:v", f"title={metadata}", "-metadata:s:a", f"title={metadata}",
                 "-metadata:s:s", f"title={metadata}"]
    if cover:
        if mp4:
            n_video = len(info.of("video"))
            args += ["-map", "1:v:0", f"-c:v:{n_video}", "mjpeg", f"-disposition:v:{n_video}", "attached_pic"]
        else:
            n_att = len(info.attachments)
            args += ["-attach", cover, f"-metadata:s:t:{n_att}", "mimetype=image/jpeg",
                     f"-metadata:s:t:{n_att}", "filename=cover.jpg"]
    if mp4:
        args += ["-movflags", "+faststart"]
    args.append(dst)
    await run_ffmpeg(args, info.duration, report)
    return True


async def speed_pass(src: str, dst: str, info: MediaInfo, speed: float, report: Report | None) -> None:
    filters = [f"[0:v:0]setpts=PTS/{speed}[v]"]
    maps = ["-map", "[v]"]
    for i in range(len(info.audio)):
        filters.append(f"[0:a:{i}]atempo={speed}[a{i}]")
        maps += ["-map", f"[a{i}]"]
    args = ["-i", src, "-filter_complex", ";".join(filters), *maps,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "192k"]
    if ext_of(dst) in MP4_LIKE:
        args += ["-movflags", "+faststart"]
    args.append(dst)
    await run_ffmpeg(args, info.duration / speed if speed else info.duration, report)


_POS = {
    "top_left": ("20", "20"),
    "top_right": ("W-w-20", "20"),
    "bottom_left": ("20", "H-h-20"),
    "bottom_right": ("W-w-20", "H-h-20"),
    "center": ("(W-w)/2", "(H-h)/2"),
}
_TEXT_POS = {
    "top_left": ("20", "20"),
    "top_right": ("w-tw-20", "20"),
    "bottom_left": ("20", "h-th-20"),
    "bottom_right": ("w-tw-20", "h-th-20"),
    "center": ("(w-tw)/2", "(h-th)/2"),
}
_SIZE_RATIO = {"small": 0.10, "medium": 0.16, "large": 0.25}
_FONT_DIV = {"small": 30, "medium": 20, "large": 12}


def _ff_path(path: str) -> str:
    """Escape a path for use inside a filtergraph option."""
    return path.replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


async def watermark_pass(src: str, dst: str, info: MediaInfo, wm: dict, image_path: str | None,
                         workdir: str, report: Report | None) -> bool:
    opacity = max(0.05, min(1.0, wm["opacity"] / 100))
    pos = wm["position"]
    args = ["-i", src]
    if wm["type"] == "image" and image_path:
        width = max(16, int(info.width * _SIZE_RATIO.get(wm["size"], 0.16)))
        x, y = _POS.get(pos, _POS["bottom_right"])
        args += ["-i", image_path, "-filter_complex",
                 f"[1:v]scale={width}:-1,format=rgba,colorchannelmixer=aa={opacity}[wm];[0:v:0][wm]overlay={x}:{y}[v]"]
    elif wm.get("text"):
        text_file = os.path.join(workdir, "wm.txt")
        Path(text_file).write_text(wm["text"], encoding="utf-8")
        x, y = _TEXT_POS.get(pos, _TEXT_POS["bottom_right"])
        size = _FONT_DIV.get(wm["size"], 20)
        font = f"fontfile='{_ff_path(FONT_PATH)}':" if os.path.exists(FONT_PATH) else ""
        args += ["-filter_complex",
                 f"[0:v:0]drawtext={font}textfile='{_ff_path(text_file)}':fontsize=h/{size}:"
                 f"fontcolor=white@{opacity}:borderw=2:bordercolor=black@{opacity}:x={x}:y={y}[v]"]
    else:
        return False
    args += ["-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "copy"]
    if ext_of(dst) in MP4_LIKE:
        args += ["-map", "0:s?", "-c:s", "mov_text", "-movflags", "+faststart"]
    else:
        args += ["-map", "0:s?", "-c:s", "copy", "-map", "0:t?"]
    args.append(dst)
    await run_ffmpeg(args, info.duration, report)
    return True


def _srt_time(sec: float) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


async def intro_subs_pass(src: str, dst: str, info: MediaInfo, text: str, duration: int, workdir: str,
                          report: Report | None) -> None:
    srt = os.path.join(workdir, "intro.srt")
    Path(srt).write_text(f"1\n{_srt_time(0)} --> {_srt_time(duration)}\n{text}\n", encoding="utf-8")
    mp4 = ext_of(dst) in MP4_LIKE
    subs = [s for s in info.subs if (s.get("codec_name") in TEXT_SUBS or not mp4)]
    args = ["-i", src, "-i", srt, "-map", "0:v?", "-map", "0:a?"]
    for s in subs:
        args += ["-map", f"0:{s['index']}"]
    args += ["-map", "1:0"]
    if not mp4:
        args += ["-map", "0:t?"]
    n = len(subs)
    args += ["-c", "copy"]
    args += ["-c:s", "mov_text"] if mp4 else [f"-c:s:{n}", "srt"]
    for i in range(n):
        args += [f"-disposition:s:{i}", "0"]
    args += [f"-disposition:s:{n}", "default", f"-metadata:s:s:{n}", "title=Intro", f"-metadata:s:s:{n}", "language=eng"]
    if mp4:
        args += ["-movflags", "+faststart"]
    args.append(dst)
    await run_ffmpeg(args, info.duration, report)


async def intro_audio_pass(src: str, dst: str, info: MediaInfo, intro: str, report: Report | None) -> None:
    intro_info = await probe(intro)
    d = max(0.1, intro_info.duration)
    fmt = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"
    mp4 = ext_of(dst) in MP4_LIKE
    if info.is_video:
        args = ["-i", src, "-i", intro, "-itsoffset", f"{d:.3f}", "-i", src]
        if info.audio:
            graph = (f"[0:v:0]tpad=start_duration={d:.3f}:start_mode=clone[v];"
                     f"[1:a:0]{fmt}[ia];[0:a:0]{fmt}[ma];[ia][ma]concat=n=2:v=0:a=1[a]")
        else:
            graph = f"[0:v:0]tpad=start_duration={d:.3f}:start_mode=clone[v];[1:a:0]{fmt},apad[a]"
        args += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", "-map", "2:s?",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-b:a", "192k",
                 "-c:s", "mov_text" if mp4 else "copy"]
        if not info.audio:
            args.append("-shortest")
        if mp4:
            args += ["-movflags", "+faststart"]
    else:
        args = ["-i", intro, "-i", src, "-filter_complex",
                f"[0:a:0]{fmt}[ia];[1:a:0]{fmt}[ma];[ia][ma]concat=n=2:v=0:a=1[a]", "-map", "[a]"]
    args.append(dst)
    await run_ffmpeg(args, info.duration + d, report)


# ----------------------------------------------------------------------------
# outputs: audio split, screenshots, sample, split by time, thumbnail
# ----------------------------------------------------------------------------
_AUDIO_EXT = {"aac": "m4a", "mp3": "mp3", "ac3": "ac3", "eac3": "eac3", "opus": "opus", "vorbis": "ogg",
              "flac": "flac", "dts": "dts", "truehd": "mka", "alac": "m4a", "pcm_s16le": "wav"}


async def split_audio_tracks(src: str, info: MediaInfo, out_dir: str, stem: str) -> list[str]:
    outs = []
    for i, s in enumerate(info.audio):
        ext = _AUDIO_EXT.get(s.get("codec_name", ""), "mka")
        label = _lang(s) or f"track{i + 1}"
        dst = os.path.join(out_dir, f"{stem}.{label}.{i + 1}.{ext}")
        await proc.run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-i", src, "-map", f"0:a:{i}", "-c", "copy", "-vn", dst])
        outs.append(dst)
    return outs


async def screenshots(src: str, info: MediaInfo, count: int, out_dir: str) -> list[str]:
    outs = []
    if not info.duration:
        return outs
    for i in range(count):
        t = info.duration * (i + 0.5) / count
        dst = os.path.join(out_dir, f"ss_{i + 1:02d}.jpg")
        try:
            await proc.run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-ss", f"{t:.2f}", "-i", src,
                            "-frames:v", "1", "-q:v", "3", dst])
            if os.path.exists(dst) and os.path.getsize(dst) > 0:
                outs.append(dst)
        except proc.ProcessError as exc:
            log.debug("screenshot %s failed: %s", i, exc)
    return outs


async def sample_video(src: str, info: MediaInfo, total: int, parts: int, out_dir: str, stem: str) -> str | None:
    if not info.duration:
        return None
    total = min(total, int(info.duration))
    parts = max(1, parts)
    each = max(1.0, total / parts)
    out_ext = "mp4" if ext_of(src) in MP4_LIKE else "mkv"
    pieces = []
    for i in range(parts):
        start = max(0.0, info.duration * (i + 1) / (parts + 1) - each / 2)
        piece = os.path.join(out_dir, f"sample_part{i}.{out_ext}")
        await proc.run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-ss", f"{start:.2f}", "-i", src, "-t", f"{each:.2f}",
                        "-map", "0:v:0", "-map", "0:a:0?", "-c", "copy", "-avoid_negative_ts", "make_zero", piece])
        pieces.append(piece)
    listing = os.path.join(out_dir, "sample_list.txt")
    Path(listing).write_text("".join(f"file '{p.replace(os.sep, '/')}'\n" for p in pieces), encoding="utf-8")
    dst = os.path.join(out_dir, f"Sample - {stem}.{out_ext}")
    await proc.run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-f", "concat", "-safe", "0", "-i", listing,
                    "-c", "copy", dst])
    for p in pieces:
        os.remove(p)
    return dst


async def split_by_time(src: str, segment: float, out_dir: str, name: str, report: Report | None,
                        info: MediaInfo) -> list[str]:
    stem, ext = split_ext(name)
    pattern = os.path.join(out_dir, f"{stem}.part%03d.{ext}")
    args = ["-i", src, "-map", "0", "-c", "copy", "-f", "segment", "-segment_time", f"{segment:.2f}",
            "-reset_timestamps", "1", "-segment_start_number", "1"]
    if ext.lower() not in MP4_LIKE:
        args += ["-map", "-0:t?"]
    args.append(pattern)
    await run_ffmpeg(args, info.duration, report)
    prefix = f"{stem}.part"
    return sorted(str(p) for p in Path(out_dir).iterdir() if p.name.startswith(prefix) and p.name.endswith(f".{ext}"))


async def make_thumbnail(src: str, info: MediaInfo, dst: str) -> str | None:
    if not info.is_video:
        return None
    t = min(info.duration * 0.1, 30)
    try:
        await proc.run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-ss", f"{t:.2f}", "-i", src, "-frames:v", "1",
                        "-vf", "scale=320:320:force_original_aspect_ratio=decrease", "-q:v", "4", dst])
        return dst if os.path.exists(dst) else None
    except proc.ProcessError:
        return None
