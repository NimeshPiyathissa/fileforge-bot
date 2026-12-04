"""Split: every N minutes, at timestamps, into N equal parts, or by size. Parts are stream copies."""
from __future__ import annotations

from bot.services.editor.spec import ff_time


def part_name(stem: str, index: int, ext: str) -> str:
    return f"{stem} - Part {index:02d}.{ext}"


def pattern(stem: str, ext: str) -> str:
    """segment muxer output pattern; '%' in the name must be doubled."""
    return f"{stem.replace('%', '%%')} - Part %02d.{ext}"


def segment_args(src: str, out_pattern: str, by: str, value, duration: float, ext: str) -> list[str]:
    args = ["-i", src, "-map", "0:v?", "-map", "0:a?", "-c", "copy", "-f", "segment"]
    if by == "time":
        args += ["-segment_time", ff_time(value)]
    elif by == "parts":
        args += ["-segment_time", ff_time(duration / int(value))]
    elif by == "at":
        cuts = [ff_time(t) for t in value if 0 < t < duration]
        args += ["-segment_times", ",".join(cuts) or ff_time(duration)]
    else:
        raise ValueError(f"segment split does not handle {by}")
    args += ["-reset_timestamps", "1", "-segment_start_number", "1"]
    if ext == "mp4":
        args += ["-segment_format_options", "movflags=+faststart"]
    args.append(out_pattern)
    return args


def size_part_args(src: str, start: float, limit: int, dst: str) -> list[str]:
    """One part of at most `limit` bytes starting at `start` (ffmpeg stops writing at -fs)."""
    return ["-ss", ff_time(start), "-i", src, "-map", "0:v?", "-map", "0:a?", "-c", "copy", "-fs", str(int(limit)),
            "-avoid_negative_ts", "make_zero", dst]
