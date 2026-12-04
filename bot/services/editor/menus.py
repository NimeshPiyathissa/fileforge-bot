"""Data that drives the editor tool menus: choices, input prompts (with their parsers) and button layouts.

Callback data never carries free text: choices are sent as indexes into CHOICES, so every callback stays short.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from bot.services.editor import spec as S
from bot.utils.progress import format_size


def _c(values, label=str) -> list[tuple[Any, str]]:
    return [(v, label(v)) for v in values]


CHOICES: dict[tuple[str, str], list[tuple[Any, str]]] = {
    ("trim", "mode"): list(S.TRIM_MODES.items()),
    ("split", "by"): list(S.SPLIT_BY.items()),
    ("merge", "audio_mode"): [("replace", "Replace audio"), ("mix", "Mix audio")],
    ("audio", "fmt"): list(S.AUDIO_FORMATS.items()),
    ("audio", "br"): _c(S.AUDIO_BITRATES, lambda b: f"{b}k"),
    ("wmtext", "pos"): list(S.POSITIONS.items()),
    ("wmtext", "motion"): list(S.MOTIONS.items()),
    ("wmlogo", "pos"): list(S.POSITIONS.items()),
    ("compress", "preset"): [(k, v[0] + (f" (CRF {v[1]})" if v[1] else "")) for k, v in S.COMPRESS_PRESETS.items()],
    ("compress", "codec"): list(S.CODECS.items()),
    ("convert", "fmt"): _c(S.CONVERT_FORMATS, lambda f: f.upper() + (" (audio)" if f == "mp3" else "")),
    ("res", "h"): _c(S.RESOLUTIONS, lambda h: f"{h}p"),
    ("crop", "aspect"): _c(S.ASPECTS, lambda a: a + {"9:16": " Reels", "1:1": " Square", "4:5": " Portrait",
                                                      "16:9": " Wide"}[a]),
    ("crop", "mode"): list(S.CROP_MODES.items()),
    ("rotate", "rot"): [(90, "↻ 90°"), (180, "↻ 180°"), (270, "↻ 270°"), (0, "No rotation")],
    ("speed", "speed"): _c(S.SPEEDS, lambda v: f"{S.ff_time(v)}x"),
    ("subs", "mode"): list(S.SUB_MODES.items()),
    ("subs", "pos"): list(S.SUB_POSITIONS.items()),
    ("gif", "fps"): _c(S.GIF_FPS, lambda f: f"{f} fps"),
    ("gif", "width"): _c(S.GIF_WIDTHS, lambda w: f"{w}px"),
    ("ss", "mode"): list(S.SS_MODES.items()),
    ("ss", "count"): _c(S.SS_COUNTS, lambda c: f"{c} shots"),
}


@dataclass
class InputSpec:
    title: str
    example: str
    kind: str = "text"  # text | video | audio | subtitle | image
    parse: Callable[[str, dict], Any] | None = None  # (text, ctx{"duration","width","height","p"}) -> value
    note: str = ""


def _dur(ctx: dict) -> float | None:
    return ctx.get("duration") or None


def _track(text: str, ctx: dict) -> int:
    n = S.parse_int(text, 1, 99, "Track") - 1
    count = ctx.get("audio_tracks")
    if count is not None and n >= max(1, count):
        raise S.EditError(f"❌ This video has {count} audio track(s).")
    return n


def _sub_track(text: str, ctx: dict) -> int:
    n = S.parse_int(text, 1, 99, "Track") - 1
    count = ctx.get("sub_tracks")
    if count is not None and n >= max(1, count):
        raise S.EditError(f"❌ This video has {count} subtitle track(s).")
    return n


def _trim_ranges(text: str, ctx: dict) -> list:
    if ctx["p"]["mode"] == "multi" or ctx["p"]["mode"] == "remove":
        return [list(r) for r in S.parse_ranges(text, _dur(ctx))]
    return [list(S.parse_range(text, _dur(ctx)))]


def _fade_len(text: str, ctx: dict) -> float:
    value = S.parse_time(text)
    if value < 0 or value > 30:
        raise S.EditError("❌ Fade length must be between 0 and 30 seconds.")
    return value


def _seconds(low: float, high: float, what: str):
    def parse(text: str, ctx: dict) -> float:
        value = S.parse_time(text)
        if not low <= value <= high:
            raise S.EditError(f"❌ {what} must be between {S.ff_time(low)} and {S.ff_time(high)} seconds.")
        return value

    return parse


def _gif_range(text: str, ctx: dict) -> list:
    s, e = S.parse_range(text, _dur(ctx))
    if e - s > 30:
        raise S.EditError("❌ GIFs can be at most 30 seconds long.")
    return [s, e]


def _crop_custom(text: str, ctx: dict) -> list:
    return list(S.parse_crop(text, ctx.get("width") or 0, ctx.get("height") or 0))


INPUTS: dict[tuple[str, str], InputSpec] = {
    ("trim", "ranges"): InputSpec("Trim Range", "<code>00:01:30-00:05:00</code> or <code>90-300</code>",
                                  parse=_trim_ranges,
                                  note="For <b>Keep multiple</b> or <b>Remove</b> send several ranges: "
                                       "<code>0:10-0:50, 2:00-3:00</code>"),
    ("split", "value"): InputSpec("Split Value", "<code>10m</code> · <code>05:00, 12:30, 40:00</code> · "
                                                 "<code>4</code> · <code>500MB</code>",
                                  parse=lambda t, c: S.parse_split_value(c["p"]["by"], t),
                                  note="Matches the chosen mode: minutes per part, timestamps, number of parts or "
                                       "maximum part size."),
    ("merge", "audio"): InputSpec("Audio File", "Send an audio file (MP3, M4A, OPUS...)", "audio"),
    ("audio", "track"): InputSpec("Audio Track", "<code>1</code>", parse=_track),
    ("audio", "range"): InputSpec("Time Range", "<code>00:00:30-00:02:00</code>",
                                  parse=lambda t, c: list(S.parse_range(t, _dur(c)))),
    ("wmtext", "text"): InputSpec("Watermark Text", "<code>@MyChannel</code> or <code>සිංහල චැනලය</code>",
                                  parse=lambda t, c: S.parse_text(t, 120), note="Sinhala/Tamil/Unicode text works."),
    ("wmtext", "size"): InputSpec("Text Size", "<code>6</code> (% of the video height, 2-25)",
                                  parse=lambda t, c: S.parse_int(t, 2, 25, "Size")),
    ("wmtext", "color"): InputSpec("Text Colour", "<code>#FFD400</code> or <code>yellow</code>",
                                   parse=lambda t, c: S.parse_color(t),
                                   note="Presets: " + ", ".join(f"<code>{k}</code>" for k in S.COLOR_PRESETS)),
    ("wmtext", "opacity"): InputSpec("Opacity", "<code>80</code> (%)", parse=lambda t, c: S.parse_int(t, 5, 100, "Opacity")),
    ("wmtext", "outline"): InputSpec("Outline", "<code>2</code> (0-8 px)", parse=lambda t, c: S.parse_int(t, 0, 8, "Outline")),
    ("wmtext", "margin"): InputSpec("Margin", "<code>24</code> (px)", parse=lambda t, c: S.parse_int(t, 0, 400, "Margin")),
    ("wmtext", "xy"): InputSpec("Custom Position", "<code>40:60</code> (x:y px from the top-left)",
                                parse=lambda t, c: list(S.parse_xy(t))),
    ("wmtext", "window"): InputSpec("Show Between", "<code>00:00:05-00:01:00</code>",
                                    parse=lambda t, c: S.parse_window(t)),
    ("wmtext", "every"): InputSpec("Move Every", "<code>5</code> (seconds, random mode)",
                                   parse=_seconds(1, 600, "Interval")),
    ("wmlogo", "file"): InputSpec("Logo", "Send a PNG (as a file to keep transparency)", "image"),
    ("wmlogo", "size"): InputSpec("Logo Size", "<code>15</code> (% of the video width, 2-60)",
                                  parse=lambda t, c: S.parse_int(t, 2, 60, "Size")),
    ("wmlogo", "opacity"): InputSpec("Opacity", "<code>90</code> (%)", parse=lambda t, c: S.parse_int(t, 5, 100, "Opacity")),
    ("wmlogo", "margin"): InputSpec("Margin", "<code>24</code> (px)", parse=lambda t, c: S.parse_int(t, 0, 400, "Margin")),
    ("wmlogo", "window"): InputSpec("Show Between", "<code>00:00:05-00:01:00</code>",
                                    parse=lambda t, c: S.parse_window(t)),
    ("compress", "target"): InputSpec("Target Size", "<code>50MB</code>", parse=lambda t, c: S.parse_target_size(t)),
    ("crop", "custom"): InputSpec("Custom Crop", "<code>1280:720:0:0</code> (w:h:x:y)", parse=_crop_custom),
    ("atools", "volume"): InputSpec("Volume", "<code>150</code> (%, 0-400)",
                                    parse=lambda t, c: S.parse_int(t, 0, 400, "Volume")),
    ("atools", "remove"): InputSpec("Track To Remove", "<code>2</code>", parse=_track),
    ("atools", "default"): InputSpec("Default Track", "<code>1</code>", parse=_track),
    ("atools", "music"): InputSpec("Background Music", "Send an audio file", "audio"),
    ("atools", "music_vol"): InputSpec("Music Volume", "<code>30</code> (%)",
                                       parse=lambda t, c: S.parse_int(t, 1, 200, "Music volume")),
    ("atools", "fade"): InputSpec("Audio Fade", "<code>2</code> (seconds in and out)", parse=_fade_len),
    ("subs", "file"): InputSpec("Subtitle File", "Send a <code>.srt</code>, <code>.ass</code> or <code>.vtt</code> file",
                                "subtitle"),
    ("subs", "size"): InputSpec("Subtitle Size", "<code>24</code>", parse=lambda t, c: S.parse_int(t, 8, 96, "Size")),
    ("subs", "color"): InputSpec("Subtitle Colour", "<code>#FFFFFF</code> or <code>yellow</code>",
                                 parse=lambda t, c: S.parse_color(t)),
    ("subs", "outline"): InputSpec("Outline", "<code>2</code>", parse=lambda t, c: S.parse_int(t, 0, 8, "Outline")),
    ("subs", "track"): InputSpec("Subtitle Track", "<code>1</code>", parse=_sub_track),
    ("subs", "lang"): InputSpec("Language", "<code>sin</code>, <code>eng</code>, <code>tam</code>",
                                parse=lambda t, c: S.parse_lang(t)),
    ("gif", "range"): InputSpec("GIF Range", "<code>00:00:10-00:00:15</code>", parse=_gif_range),
    ("ss", "at"): InputSpec("Timestamps", "<code>00:01:00, 00:05:30, 00:10:00</code>",
                            parse=lambda t, c: S.parse_timestamps(t)),
    ("ss", "every"): InputSpec("Every N Seconds", "<code>30</code>", parse=_seconds(1, 3600, "Interval")),
    ("fade", "vin"): InputSpec("Fade In", "<code>1.5</code> (seconds)", parse=_fade_len),
    ("fade", "vout"): InputSpec("Fade Out", "<code>2</code> (seconds)", parse=_fade_len),
    ("intro", "intro"): InputSpec("Intro Clip", "Send a short video", "video",
                                  note="Saved to your settings and reused for every video."),
    ("intro", "outro"): InputSpec("Outro Clip", "Send a short video", "video",
                                  note="Saved to your settings and reused for every video."),
}

# Button layouts: ("c", field, index) choice · ("t", field, label) toggle · ("i", field, label) input ·
# ("a", action, label) action · ("font", label) font picker · ("grid", field) 9-grid of positions.
LAYOUT: dict[str, list[list[tuple]]] = {
    "trim": [[("c", "mode", 0), ("c", "mode", 1)], [("c", "mode", 2), ("t", "accurate", "Accurate (re-encode)")],
             [("i", "ranges", "✏️ Set Range")]],
    "split": [[("c", "by", 0), ("c", "by", 1)], [("c", "by", 2), ("c", "by", 3)],
              [("i", "value", "✏️ Set Value"), ("t", "album", "Send as album")]],
    "merge": [[("a", "collect", "➕ Add Videos"), ("i", "audio", "🎵 Video + Audio")],
              [("c", "audio_mode", 0), ("c", "audio_mode", 1)], [("a", "subs", "💬 Video + Subtitle")]],
    "audio": [[("c", "fmt", 0), ("c", "fmt", 1)], [("c", "fmt", 2), ("c", "fmt", 3)], [("c", "fmt", 4), ("c", "fmt", 5)],
              [("c", "br", 0), ("c", "br", 1)], [("c", "br", 2), ("c", "br", 3)], [("c", "br", 4)],
              [("i", "track", "🎚 Track"), ("i", "range", "⏱ Time Range")]],
    "wmtext": [[("i", "text", "✏️ Text"), ("font", "🔤 Font")], [("i", "size", "Size %"), ("i", "color", "🎨 Colour")],
               [("i", "opacity", "Opacity"), ("i", "outline", "Outline")], [("t", "shadow", "Shadow"), ("t", "box", "Background box")],
               [("grid", "pos")], [("i", "xy", "Custom x:y"), ("i", "margin", "Margin")],
               [("c", "motion", 0), ("c", "motion", 1)], [("c", "motion", 2), ("c", "motion", 3)],
               [("i", "window", "⏱ Time Window"), ("i", "every", "Random every N s")]],
    "wmlogo": [[("i", "file", "🖼 Send Logo PNG")], [("grid", "pos")], [("i", "size", "Size %"), ("i", "opacity", "Opacity")],
               [("i", "margin", "Margin"), ("i", "window", "⏱ Time Window")]],
    "compress": [[("c", "preset", 0), ("c", "preset", 1)], [("c", "preset", 2), ("c", "preset", 3)],
                 [("c", "codec", 0), ("c", "codec", 1)], [("i", "target", "🎯 Target Size"), ("a", "hw", "⚡ Hardware encoding")]],
    "convert": [[("c", "fmt", 0), ("c", "fmt", 1)], [("c", "fmt", 2), ("c", "fmt", 3)], [("c", "fmt", 4), ("c", "fmt", 5)]],
    "res": [[("c", "h", 0), ("c", "h", 1)], [("c", "h", 2), ("c", "h", 3)], [("c", "h", 4), ("c", "h", 5)],
            [("c", "h", 6), ("t", "upscale", "Allow upscale")]],
    "crop": [[("c", "aspect", 0), ("c", "aspect", 1)], [("c", "aspect", 2), ("c", "aspect", 3)],
             [("c", "mode", 0), ("c", "mode", 1)], [("c", "mode", 2), ("i", "custom", "✏️ Custom w:h:x:y")]],
    "rotate": [[("c", "rot", 0), ("c", "rot", 1)], [("c", "rot", 2), ("c", "rot", 3)],
               [("t", "hflip", "⇆ Flip horizontal"), ("t", "vflip", "⇅ Flip vertical")]],
    "speed": [[("c", "speed", 0), ("c", "speed", 1)], [("c", "speed", 2), ("c", "speed", 3)],
              [("c", "speed", 4), ("c", "speed", 5)], [("c", "speed", 6), ("c", "speed", 7)]],
    "atools": [[("t", "mute", "🔇 Mute"), ("i", "volume", "🔊 Volume %")], [("t", "normalize", "Normalize"), ("t", "voice", "🎙 Boost voice")],
               [("i", "remove", "Remove track"), ("i", "default", "Default track")],
               [("i", "music", "🎵 Background music"), ("i", "music_vol", "Music volume")],
               [("t", "music_loop", "Loop music"), ("i", "fade", "Audio fade")]],
    "subs": [[("c", "mode", 0), ("c", "mode", 1)], [("c", "mode", 2), ("i", "file", "📄 Subtitle File")],
             [("font", "🔤 Font"), ("i", "size", "Size")], [("i", "color", "🎨 Colour"), ("i", "outline", "Outline")],
             [("c", "pos", 0), ("c", "pos", 1)], [("c", "pos", 2), ("i", "track", "Track")], [("i", "lang", "Language")]],
    "gif": [[("i", "range", "⏱ Time Range"), ("t", "sticker", "Video → Sticker (WEBM)")],
            [("c", "fps", 0), ("c", "fps", 1)], [("c", "fps", 2), ("c", "fps", 3)], [("c", "fps", 4)],
            [("c", "width", 0), ("c", "width", 1)], [("c", "width", 2), ("c", "width", 3)]],
    "ss": [[("c", "mode", 0), ("c", "mode", 1)], [("c", "mode", 2), ("t", "grid", "Grid / contact sheet")],
           [("c", "count", 0), ("c", "count", 1)], [("c", "count", 2), ("c", "count", 3)], [("c", "count", 4)],
           [("i", "at", "✏️ Timestamps"), ("i", "every", "✏️ Every N sec")]],
    "fade": [[("i", "vin", "Fade in (s)"), ("i", "vout", "Fade out (s)")], [("t", "video", "Video"), ("t", "audio", "Audio")]],
    "reverse": [[("a", "add", "⏪ Reverse This Video")]],
    "meta": [[("a", "add", "🧹 Remove Metadata"), ("t", "title", "Title = filename")]],
    "intro": [[("i", "intro", "🎬 Set Intro Clip"), ("i", "outro", "🎬 Set Outro Clip")],
              [("t", "intro", "Use intro"), ("t", "outro", "Use outro")]],
}


def choice_value(tool: str, field: str, index: int) -> Any:
    return CHOICES[(tool, field)][index][0]


def choice_label(tool: str, field: str, value: Any) -> str:
    for v, label in CHOICES.get((tool, field), []):
        if v == value:
            return label
    return str(value)


def value_text(tool: str, field: str, value: Any, p: dict | None = None) -> str:
    """Human value of a parameter for the tool screen."""
    if value is None or value == [] or value == "":
        return "not set"
    if isinstance(value, bool):
        return "On" if value else "Off"
    if (tool, field) in CHOICES:
        return choice_label(tool, field, value)
    if field in {"file", "audio", "music", "intro", "outro"} and isinstance(value, dict):
        return value.get("name") or "set"
    if field in {"ranges"}:
        return ", ".join(f"{S.fmt_time(a)}-{S.fmt_time(b)}" for a, b in value)
    if field in {"range", "window"}:
        return f"{S.fmt_time(value[0])}-{S.fmt_time(value[1])}"
    if field == "target":
        return format_size(value)
    if field == "value" and tool == "split":
        return S.describe("split", {"by": (p or {}).get("by", "time"), "value": value}).removeprefix("Split: ")
    if field in {"track", "remove", "default"}:
        return str(int(value) + 1)
    if field in {"size", "opacity", "volume", "music_vol"} and tool != "subs":
        return f"{value}%"
    if field in {"vin", "vout", "fade", "every"}:
        return f"{S.ff_time(value)}s"
    if field == "xy":
        return f"{value[0]}:{value[1]}"
    if field == "custom":
        return ":".join(str(v) for v in value)
    if field == "at":
        return ", ".join(S.fmt_time(t) for t in value)
    return str(value)
