"""Video editor: tool registry, default parameters, input parsers/validators and pending-edit labels.

Everything here is pure (no I/O) so it can be unit tested. Edits are JSON-safe dicts stored on the session and,
when "Process Now" is pressed, on Task.job["edits"] (persisted in MongoDB so tasks survive a restart).
"""
from __future__ import annotations

import copy
import re
from typing import Any

from bot.utils.filename import parse_size
from bot.utils.progress import format_size

# tool key -> keyboard label (order = keyboard order, 2 columns)
TOOLS: dict[str, str] = {
    "trim": "✂️ Trim / Cut",
    "split": "🔪 Split",
    "merge": "🔗 Merge Videos",
    "audio": "🎵 Extract Audio",
    "wmtext": "💧 Text Watermark",
    "wmlogo": "🖼 Logo Watermark",
    "compress": "🗜 Compress",
    "convert": "🔄 Convert Format",
    "res": "📐 Resolution",
    "crop": "✂️ Crop / Aspect",
    "rotate": "🔁 Rotate / Flip",
    "speed": "⏩ Speed",
    "atools": "🔊 Audio Tools",
    "subs": "💬 Subtitles",
    "gif": "🎞 GIF Maker",
    "ss": "📸 Screenshots",
    "fade": "🌗 Fade In / Out",
    "reverse": "⏪ Reverse",
    "meta": "🧹 Remove Metadata",
    "intro": "🎬 Intro / Outro",
}

DEFAULTS: dict[str, dict[str, Any]] = {
    "trim": {"mode": "keep", "ranges": None, "accurate": False},
    "split": {"by": "time", "value": None, "album": False},
    "merge": {"items": [], "audio": None, "audio_mode": "replace"},
    "audio": {"fmt": "mp3", "br": 192, "track": 0, "range": None},
    "wmtext": {"text": None, "font": None, "size": 6, "color": "#FFFFFF", "opacity": 80, "outline": 2,
               "shadow": False, "box": False, "pos": "br", "xy": None, "margin": 24, "window": None,
               "motion": "static", "every": 5},
    "wmlogo": {"file": None, "size": 15, "opacity": 90, "pos": "tr", "margin": 24, "window": None},
    "compress": {"preset": "balanced", "target": None, "codec": "h264"},
    "convert": {"fmt": "mp4"},
    "res": {"h": 720, "upscale": False},
    "crop": {"aspect": "9:16", "mode": "blur", "custom": None},
    "rotate": {"rot": 0, "hflip": False, "vflip": False},
    "speed": {"speed": 1.5},
    "atools": {"mute": False, "volume": 100, "normalize": False, "voice": False, "remove": None, "default": None,
               "music": None, "music_vol": 30, "music_loop": True, "fade": 0},
    "subs": {"mode": "soft", "file": None, "font": None, "size": 24, "color": "#FFFFFF", "outline": 2,
             "pos": "bottom", "track": 0, "lang": "sin"},
    "gif": {"range": None, "fps": 12, "width": 480, "sticker": False},
    "ss": {"mode": "count", "count": 6, "at": None, "every": 30, "grid": False},
    "fade": {"vin": 1.0, "vout": 1.0, "video": True, "audio": True},
    "reverse": {},
    "meta": {"title": False},
    "intro": {"intro": True, "outro": True},
}

# option lists used by the keyboards
TRIM_MODES = {"keep": "Keep range", "remove": "Remove range", "multi": "Keep multiple"}
SPLIT_BY = {"time": "Every N min", "at": "At timestamps", "parts": "N equal parts", "size": "By size"}
AUDIO_FORMATS = {"copy": "Original", "mp3": "MP3", "m4a": "M4A/AAC", "opus": "OPUS", "wav": "WAV", "flac": "FLAC"}
AUDIO_BITRATES = (64, 128, 192, 256, 320)
COMPRESS_PRESETS = {"high": ("High quality", 20), "balanced": ("Balanced", 24), "small": ("Small", 28),
                    "target": ("Target size", 0)}
CODECS = {"h264": "H.264", "h265": "H.265"}
CONVERT_FORMATS = ("mp4", "mkv", "webm", "mov", "avi", "mp3")
RESOLUTIONS = (2160, 1440, 1080, 720, 480, 360, 240)
ASPECTS = ("16:9", "9:16", "1:1", "4:5")
CROP_MODES = {"crop": "Crop centre", "blur": "Blurred background", "bars": "Black bars"}
ROTATIONS = (0, 90, 180, 270)
SPEEDS = (0.25, 0.5, 0.75, 1.25, 1.5, 2.0, 3.0, 4.0)
POSITIONS = {"tl": "↖", "t": "↑", "tr": "↗", "l": "←", "c": "•", "r": "→", "bl": "↙", "b": "↓", "br": "↘"}
POSITION_NAMES = {"tl": "Top left", "t": "Top", "tr": "Top right", "l": "Left", "c": "Centre", "r": "Right",
                  "bl": "Bottom left", "b": "Bottom", "br": "Bottom right", "xy": "Custom"}
MOTIONS = {"static": "Static", "move": "Moving", "scroll": "Scrolling ticker", "random": "Random spot"}
SUB_MODES = {"soft": "Add soft subs", "burn": "Burn in", "extract": "Extract to SRT"}
SUB_POSITIONS = {"bottom": "Bottom", "middle": "Middle", "top": "Top"}
SS_MODES = {"count": "Count", "at": "At timestamps", "every": "Every N sec"}
SS_COUNTS = (3, 6, 9, 12, 16)
GIF_FPS = (10, 12, 15, 20, 25)
GIF_WIDTHS = (240, 320, 480, 640)
COLOR_PRESETS = {"white": "#FFFFFF", "black": "#000000", "yellow": "#FFD400", "red": "#FF3B30", "green": "#34C759",
                 "blue": "#0A84FF", "cyan": "#32D2F5", "orange": "#FF9500", "pink": "#FF2D55", "grey": "#9E9E9E"}
FADE_LENGTHS = (0.5, 1.0, 2.0, 3.0, 5.0)
VOLUME_STEPS = (25, 50, 75, 125, 150, 200, 300)

# tools whose only purpose is to produce an extra output (the edited video itself is not re-sent)
OUTPUT_ONLY = {"audio", "gif", "ss"}
MAX_RANGES = 20
MAX_SPLIT_PARTS = 50


class EditError(ValueError):
    """Invalid user value; the message is shown to the user."""


def defaults(tool: str) -> dict[str, Any]:
    return copy.deepcopy(DEFAULTS[tool])


# ----------------------------------------------------------------------------
# time parsing
# ----------------------------------------------------------------------------
_HMS = re.compile(r"^(?:(\d+):)?(\d{1,2}):(\d{1,2}(?:\.\d+)?)$")
_UNITS = re.compile(r"^(?:(\d+(?:\.\d+)?)h)?\s*(?:(\d+(?:\.\d+)?)m(?!s))?\s*(?:(\d+(?:\.\d+)?)s)?$", re.I)


def parse_time(text: str) -> float:
    """'90', '90.5', '1:30', '00:01:30', '01:30.250', '1h2m3s', '10m', '45s' -> seconds."""
    t = (text or "").strip().lower().replace(",", ".")
    if not t:
        raise EditError("❌ Empty time.")
    if re.fullmatch(r"\d+(?:\.\d+)?", t):
        return float(t)
    m = _HMS.match(t)
    if m:
        h, mnt, s = m.groups()
        if int(mnt) >= 60 and h is not None or float(s) >= 60:
            raise EditError(f"❌ Invalid time: <code>{text}</code>")
        return int(h or 0) * 3600 + int(mnt) * 60 + float(s)
    m = _UNITS.match(t)
    if m and any(m.groups()):
        h, mnt, s = (float(x) if x else 0.0 for x in m.groups())
        return h * 3600 + mnt * 60 + s
    raise EditError(f"❌ Invalid time: <code>{text}</code>")


def fmt_time(sec: float) -> str:
    """Seconds -> 'HH:MM:SS' (with .mmm when fractional)."""
    sec = max(0.0, float(sec))
    whole = int(sec)
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    frac = sec - whole
    base = f"{h:02d}:{m:02d}:{s:02d}"
    return base + (f".{int(round(frac * 1000)):03d}".rstrip("0").rstrip(".") if frac > 0.0005 else "")


def ff_time(sec: float) -> str:
    """Seconds formatted for ffmpeg arguments (3 decimals, trailing zeros removed)."""
    out = f"{float(sec):.3f}".rstrip("0").rstrip(".")
    return out or "0"


def parse_range(text: str, duration: float | None = None) -> tuple[float, float]:
    t = (text or "").strip().replace("–", "-").replace("—", "-")
    parts = re.split(r"\s*(?:-|\bto\b)\s*", t, maxsplit=1)
    if len(parts) != 2:
        raise EditError("❌ Send a range like <code>00:01:30-00:05:00</code> or <code>90-300</code>.")
    start, end = parse_time(parts[0]), parse_time(parts[1])
    if end <= start:
        raise EditError("❌ The end must be after the start.")
    if duration and start >= duration:
        raise EditError("❌ The start is after the end of the video.")
    if duration:
        end = min(end, duration)
    return start, end


def parse_ranges(text: str, duration: float | None = None) -> list[tuple[float, float]]:
    """'0:10-0:50, 2:00-3:00' -> sorted, overlapping ranges merged."""
    items = [p for p in re.split(r"[,;\n]+", text or "") if p.strip()]
    if not items:
        raise EditError("❌ Send at least one range.")
    if len(items) > MAX_RANGES:
        raise EditError(f"❌ At most {MAX_RANGES} ranges.")
    ranges = sorted(parse_range(p, duration) for p in items)
    merged: list[list[float]] = []
    for s, e in ranges:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return [(s, e) for s, e in merged]


def complement(ranges: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    """Ranges to keep when `ranges` are removed."""
    out: list[tuple[float, float]] = []
    cur = 0.0
    for s, e in sorted(ranges):
        if s > cur:
            out.append((cur, min(s, duration)))
        cur = max(cur, e)
    if cur < duration:
        out.append((cur, duration))
    return [(s, e) for s, e in out if e - s > 0.04]


def parse_timestamps(text: str) -> list[float]:
    items = [p for p in re.split(r"[,;\s]+", text or "") if p.strip()]
    if not items:
        raise EditError("❌ Send timestamps like <code>05:00, 12:30, 40:00</code>.")
    if len(items) > MAX_SPLIT_PARTS:
        raise EditError(f"❌ At most {MAX_SPLIT_PARTS} timestamps.")
    values = sorted({round(parse_time(p), 3) for p in items})
    if values and values[0] <= 0:
        values = [v for v in values if v > 0]
    if not values:
        raise EditError("❌ Timestamps must be after 00:00:00.")
    return values


# ----------------------------------------------------------------------------
# other values
# ----------------------------------------------------------------------------
def parse_color(text: str) -> str:
    t = (text or "").strip().lower()
    if t in COLOR_PRESETS:
        return COLOR_PRESETS[t]
    m = re.fullmatch(r"#?([0-9a-f]{6})", t)
    if not m:
        raise EditError("❌ Send a colour like <code>#FFD400</code> or <code>yellow</code>.")
    return "#" + m.group(1).upper()


def parse_int(text: str, low: int, high: int, what: str) -> int:
    t = (text or "").strip().rstrip("%").strip()
    if not re.fullmatch(r"\d{1,6}", t):
        raise EditError(f"❌ {what} must be a whole number.")
    value = int(t)
    if not low <= value <= high:
        raise EditError(f"❌ {what} must be between {low} and {high}.")
    return value


def parse_xy(text: str) -> tuple[int, int]:
    m = re.fullmatch(r"\s*(\d{1,5})\s*[:x,]\s*(\d{1,5})\s*", text or "")
    if not m:
        raise EditError("❌ Send a position like <code>40:60</code> (x:y pixels from the top-left).")
    return int(m.group(1)), int(m.group(2))


def parse_crop(text: str, width: int = 0, height: int = 0) -> tuple[int, int, int, int]:
    m = re.fullmatch(r"\s*(\d{1,5})\s*:\s*(\d{1,5})\s*:\s*(\d{1,5})\s*:\s*(\d{1,5})\s*", text or "")
    if not m:
        raise EditError("❌ Send a crop like <code>1280:720:0:0</code> (w:h:x:y).")
    w, h, x, y = (int(v) for v in m.groups())
    if w < 16 or h < 16:
        raise EditError("❌ The crop must be at least 16x16.")
    if width and height and (x + w > width or y + h > height):
        raise EditError(f"❌ The crop goes outside the {width}x{height} video.")
    return w - w % 2, h - h % 2, x, y


def parse_target_size(text: str) -> int:
    size = parse_size((text or "").strip())
    if not size or size < 1024 * 1024:
        raise EditError("❌ Send a size like <code>50MB</code> (minimum 1MB).")
    return size


def parse_split_value(by: str, text: str) -> Any:
    if by == "time":
        sec = parse_time(text)
        if sec < 10:
            raise EditError("❌ Parts must be at least 10 seconds long.")
        return sec
    if by == "at":
        return parse_timestamps(text)
    if by == "parts":
        return parse_int(text, 2, MAX_SPLIT_PARTS, "Parts")
    if by == "size":
        size = parse_size((text or "").strip())
        if not size or size < 5 * 1024 * 1024:
            raise EditError("❌ Send a size like <code>500MB</code> (minimum 5MB).")
        return size
    raise EditError("❌ Unknown split mode.")


def parse_text(text: str, limit: int = 200) -> str:
    t = (text or "").strip()
    if not t:
        raise EditError("❌ Send some text.")
    if len(t) > limit:
        raise EditError(f"❌ Too long (max {limit} characters).")
    return t


def parse_window(text: str) -> list[float]:
    s, e = parse_range(text)
    return [s, e]


def parse_lang(text: str) -> str:
    t = (text or "").strip().lower()
    if not re.fullmatch(r"[a-z]{2,3}", t):
        raise EditError("❌ Send a language code like <code>sin</code>, <code>eng</code> or <code>tam</code>.")
    return t


def atempo_chain(speed: float) -> list[str]:
    """atempo factors (each within 0.5-2.0) whose product is `speed` - keeps the pitch correct."""
    if speed <= 0:
        raise EditError("❌ Speed must be positive.")
    factors: list[float] = []
    s = float(speed)
    while s > 2.0:
        factors.append(2.0)
        s /= 2.0
    while s < 0.5:
        factors.append(0.5)
        s /= 0.5
    if abs(s - 1.0) > 1e-9 or not factors:
        factors.append(round(s, 6))
    return [f"atempo={ff_time(f)}" for f in factors]


# ----------------------------------------------------------------------------
# labels
# ----------------------------------------------------------------------------
def _ranges_text(ranges: list | None) -> str:
    if not ranges:
        return "not set"
    return ", ".join(f"{fmt_time(s)}-{fmt_time(e)}" for s, e in ranges)


def describe(tool: str, p: dict) -> str:
    """Short label for the 'Pending edits' list."""
    if tool == "trim":
        method = "accurate" if p.get("accurate") else "fast"
        return f"Trim: {TRIM_MODES[p['mode']].lower()} {_ranges_text(p.get('ranges'))} ({method})"
    if tool == "split":
        v = p.get("value")
        if v is None:
            return "Split: not set"
        if p["by"] == "time":
            return f"Split: every {fmt_time(v)}"
        if p["by"] == "at":
            return f"Split: at {', '.join(fmt_time(x) for x in v)}"
        if p["by"] == "parts":
            return f"Split: {v} equal parts"
        return f"Split: parts ≤ {format_size(v)}"
    if tool == "merge":
        parts = []
        if p.get("items"):
            parts.append(f"{len(p['items']) + 1} videos")
        if p.get("audio"):
            parts.append(f"audio ({p['audio_mode']})")
        return "Merge: " + (" + ".join(parts) if parts else "nothing added")
    if tool == "audio":
        fmt = AUDIO_FORMATS[p["fmt"]]
        br = "" if p["fmt"] in {"copy", "wav", "flac"} else f" {p['br']}k"
        rng = f" {_ranges_text([p['range']])}" if p.get("range") else ""
        return f"Extract audio: {fmt}{br}, track {p['track'] + 1}{rng}"
    if tool == "wmtext":
        motion = MOTIONS[p["motion"]].lower()
        return f"Text watermark: “{(p.get('text') or 'not set')[:30]}” ({POSITION_NAMES.get(p['pos'], 'custom')}, {motion})"
    if tool == "wmlogo":
        return f"Logo watermark: {'set' if p.get('file') else 'not set'} ({POSITION_NAMES.get(p['pos'], 'custom')}, {p['size']}%)"
    if tool == "compress":
        if p["preset"] == "target":
            target = format_size(p["target"]) if p.get("target") else "not set"
            return f"Compress: target {target}, {CODECS[p['codec']]}"
        name, crf = COMPRESS_PRESETS[p["preset"]]
        return f"Compress: {name} (CRF {crf}), {CODECS[p['codec']]}"
    if tool == "convert":
        return f"Convert: {p['fmt'].upper()}"
    if tool == "res":
        return f"Resolution: {p['h']}p" + (" (upscale)" if p.get("upscale") else "")
    if tool == "crop":
        if p.get("custom"):
            w, h, x, y = p["custom"]
            return f"Crop: {w}:{h}:{x}:{y}"
        return f"Aspect: {p['aspect']} ({CROP_MODES[p['mode']].lower()})"
    if tool == "rotate":
        parts = []
        if p["rot"]:
            parts.append(f"{p['rot']}°")
        if p["hflip"]:
            parts.append("flip H")
        if p["vflip"]:
            parts.append("flip V")
        return "Rotate: " + (", ".join(parts) or "none")
    if tool == "speed":
        return f"Speed: {ff_time(p['speed'])}x"
    if tool == "atools":
        parts = []
        if p["mute"]:
            parts.append("mute")
        if p["volume"] != 100:
            parts.append(f"volume {p['volume']}%")
        if p["normalize"]:
            parts.append("normalize")
        if p["voice"]:
            parts.append("voice boost")
        if p.get("remove") is not None:
            parts.append(f"remove track {p['remove'] + 1}")
        if p.get("default") is not None:
            parts.append(f"default track {p['default'] + 1}")
        if p.get("music"):
            parts.append(f"music {p['music_vol']}%")
        if p["fade"]:
            parts.append(f"fade {ff_time(p['fade'])}s")
        return "Audio: " + (", ".join(parts) or "no changes")
    if tool == "subs":
        if p["mode"] == "extract":
            return f"Subtitles: extract track {p['track'] + 1} to SRT"
        state = "file set" if p.get("file") else "no file"
        return f"Subtitles: {SUB_MODES[p['mode']].lower()} ({state})"
    if tool == "gif":
        kind = "sticker (WEBM)" if p["sticker"] else f"GIF {p['width']}px {p['fps']}fps"
        return f"GIF: {kind} {_ranges_text([p['range']]) if p.get('range') else 'first 5s'}"
    if tool == "ss":
        how = {"count": f"{p['count']} shots", "at": f"at {len(p.get('at') or [])} timestamps",
               "every": f"every {ff_time(p['every'])}s"}[p["mode"]]
        return f"Screenshots: {how}" + (" as grid" if p["grid"] else "")
    if tool == "fade":
        parts = []
        if p["vin"]:
            parts.append(f"in {ff_time(p['vin'])}s")
        if p["vout"]:
            parts.append(f"out {ff_time(p['vout'])}s")
        what = "+".join(x for x, on in (("video", p["video"]), ("audio", p["audio"])) if on) or "nothing"
        return f"Fade: {', '.join(parts) or 'none'} ({what})"
    if tool == "reverse":
        return "Reverse"
    if tool == "meta":
        return "Remove metadata" + (" (title = filename)" if p.get("title") else "")
    if tool == "intro":
        parts = [x for x, on in (("intro", p["intro"]), ("outro", p["outro"])) if on]
        return "Intro/Outro: " + (" + ".join(parts) or "none")
    return TOOLS.get(tool, tool)


def validate_ready(tool: str, p: dict) -> str | None:
    """Reason why an edit can't run yet (missing value), or None."""
    if tool == "trim" and not p.get("ranges"):
        return "Set the trim range first."
    if tool == "split" and p.get("value") is None:
        return "Set how to split first."
    if tool == "merge" and not p.get("items") and not p.get("audio"):
        return "Add videos or an audio file to merge."
    if tool == "wmtext" and not p.get("text"):
        return "Set the watermark text first."
    if tool == "wmlogo" and not p.get("file"):
        return "Send the logo PNG first."
    if tool == "compress" and p["preset"] == "target" and not p.get("target"):
        return "Set the target size first."
    if tool == "subs" and p["mode"] in {"soft", "burn"} and not p.get("file"):
        return "Send the subtitle file first."
    if tool == "ss" and p["mode"] == "at" and not p.get("at"):
        return "Set the screenshot timestamps first."
    if tool == "crop" and p.get("custom") is None and p["aspect"] not in ASPECTS:
        return "Choose an aspect ratio."
    return None
