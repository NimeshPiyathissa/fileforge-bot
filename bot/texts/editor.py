"""Video Editor and /fonts strings."""
from __future__ import annotations

import html

from bot.services.editor import menus as M
from bot.services.editor import spec as S
from bot.utils.progress import format_size

TIMEOUT_60 = "Timeout: 60 Seconds"
TIMEOUT_300 = "Timeout: 300 Seconds"


def editor_main(mention: str, filename: str, meta: dict, pending: list[str]) -> str:
    dur = S.fmt_time(meta.get("duration") or 0).split(".")[0]
    fps = meta.get("fps")
    fps_text = f"{fps:g}" if isinstance(fps, (int, float)) and fps else "?"
    video = f"{meta.get('vcodec') or '?'} {meta.get('width') or '?'}x{meta.get('height') or '?'} {fps_text}fps"
    if meta.get("audio_tracks", 1) == 0:
        audio = "None"
    else:
        audio = " ".join(x for x in (meta.get("acodec") or "?", f"{meta.get('channels') or '?'}ch",
                                     meta.get("lang") or "") if x)
    if pending:
        edits = "\n" + "\n".join(f"  {i}. {html.escape(p)}" for i, p in enumerate(pending, 1))
    else:
        edits = "None"
    return (
        f"🎬 Video Editor for {mention}\n\n"
        f"<b>File:</b> <code>{html.escape(filename)}</code>\n"
        f"<b>Duration:</b> {dur}   <b>Size:</b> {format_size(meta.get('size') or 0)}\n"
        f"<b>Video:</b> {html.escape(video)}\n"
        f"<b>Audio:</b> {html.escape(audio)}   <b>Subtitles:</b> {meta.get('subs', 0)}\n\n"
        f"<b>Pending edits:</b> {edits}"
    )


HINTS = {
    "trim": "Fast mode cuts on keyframes without re-encoding (instant, lossless). Accurate mode re-encodes.",
    "split": "Parts are copied without re-encoding and named <code>Name - Part 01.mp4</code>…",
    "merge": "Matching videos are joined without re-encoding; different ones are scaled to this video first.",
    "audio": "<b>Original</b> copies the audio track without converting it.",
    "wmtext": "Saved as your preset. Turn on <b>Auto-apply to every video</b> in /settings → Watermark Tools.",
    "wmlogo": "Send the logo as a file to keep its transparency.",
    "compress": "Target size uses two-pass encoding for an accurate file size.",
    "convert": "Remuxed without re-encoding when the codecs fit the new format.",
    "res": "The short side is scaled, the aspect ratio is kept. Larger sizes need <b>Allow upscale</b>.",
    "crop": "Reels/Shorts/Status: 9:16. <b>Blurred background</b> keeps the whole picture.",
    "rotate": "Rotation alone is applied as metadata, without re-encoding.",
    "speed": "The audio is time-stretched, so voices keep their pitch.",
    "atools": "Track numbers start at 1.",
    "subs": "Burned subtitles use your font from /fonts, so Sinhala renders correctly.",
    "gif": "Without a range the first 5 seconds are used. Stickers are max 3 seconds.",
    "ss": "Grid sends one contact-sheet image instead of an album.",
    "fade": "Fades at the start and end of the edited video.",
    "reverse": "⚠️ Reversing keeps the whole clip in memory, so long videos need a lot of RAM. "
               "Trim long videos first.",
    "meta": "Removes title, author, encoder tags and chapters. Streams are copied as they are.",
    "intro": "Your saved clips are scaled to match each video.",
}

# fields shown on each tool screen (in order)
FIELDS = {
    "trim": ["mode", "ranges", "accurate"],
    "split": ["by", "value", "album"],
    "merge": ["items", "audio", "audio_mode"],
    "audio": ["fmt", "br", "track", "range"],
    "wmtext": ["text", "font", "size", "color", "opacity", "outline", "shadow", "box", "pos", "margin", "motion",
               "window"],
    "wmlogo": ["file", "pos", "size", "opacity", "margin", "window"],
    "compress": ["preset", "target", "codec"],
    "convert": ["fmt"],
    "res": ["h", "upscale"],
    "crop": ["aspect", "mode", "custom"],
    "rotate": ["rot", "hflip", "vflip"],
    "speed": ["speed"],
    "atools": ["mute", "volume", "normalize", "voice", "remove", "default", "music", "music_vol", "music_loop", "fade"],
    "subs": ["mode", "file", "font", "size", "color", "outline", "pos", "track", "lang"],
    "gif": ["range", "sticker", "fps", "width"],
    "ss": ["mode", "count", "at", "every", "grid"],
    "fade": ["vin", "vout", "video", "audio"],
    "reverse": [],
    "meta": ["title"],
    "intro": ["intro", "outro"],
}
FIELD_NAMES = {
    "mode": "Mode", "ranges": "Ranges", "accurate": "Accurate", "by": "Split by", "value": "Value", "album": "Album",
    "items": "Videos", "audio": "Audio", "audio_mode": "Audio mode", "fmt": "Format", "br": "Bitrate",
    "track": "Track", "range": "Range", "text": "Text", "font": "Font", "size": "Size", "color": "Colour",
    "opacity": "Opacity", "outline": "Outline", "shadow": "Shadow", "box": "Box", "pos": "Position",
    "margin": "Margin", "motion": "Motion", "window": "Show between", "file": "File", "preset": "Preset",
    "target": "Target size", "codec": "Codec", "h": "Height", "upscale": "Allow upscale", "aspect": "Aspect",
    "custom": "Custom crop", "rot": "Rotation", "hflip": "Flip horizontal", "vflip": "Flip vertical",
    "speed": "Speed", "mute": "Mute", "volume": "Volume", "normalize": "Normalize", "voice": "Voice boost",
    "remove": "Remove track", "default": "Default track", "music": "Music", "music_vol": "Music volume",
    "music_loop": "Loop music", "fade": "Fade", "lang": "Language", "sticker": "Sticker", "fps": "FPS",
    "width": "Width", "count": "Count", "at": "Timestamps", "every": "Every", "grid": "Grid", "vin": "Fade in",
    "vout": "Fade out", "video": "Video", "intro": "Intro", "outro": "Outro", "title": "Title = filename",
}


def tool_screen(mention: str, tool: str, p: dict, active: bool, extra: dict | None = None) -> str:
    extra = extra or {}
    lines = [f"{S.TOOLS[tool]} for {mention}", ""]
    for field in FIELDS[tool]:
        if field == "items":
            value = f"{len(p.get('items') or []) + 1} (this video + {len(p.get('items') or [])})"
        elif field == "font":
            value = extra.get("font_name") or "Default"
        elif field in {"intro", "outro"} and tool == "intro":
            saved = extra.get(f"{field}_name")
            value = f"{'On' if p.get(field) else 'Off'} · {html.escape(saved) if saved else 'no clip saved'}"
            lines.append(f"<b>{FIELD_NAMES[field]}:</b> {value}")
            continue
        elif field == "pos":
            value = S.POSITION_NAMES.get(p.get("pos"), "Custom") + (f" ({p['xy'][0]}:{p['xy'][1]})"
                                                                    if p.get("pos") == "xy" and p.get("xy") else "")
        elif field == "text" and p.get("text"):
            value = f"<code>{html.escape(p['text'])}</code>"
            lines.append(f"<b>{FIELD_NAMES[field]}:</b> {value}")
            continue
        else:
            value = M.value_text(tool, field, p.get(field), p)
        lines.append(f"<b>{FIELD_NAMES[field]}:</b> {html.escape(str(value))}")
    if tool == "compress":
        lines.append(f"<b>Hardware encoding:</b> {'On' if extra.get('hw') else 'Off'}"
                     + (f" ({extra['hw_name']})" if extra.get("hw") and extra.get("hw_name") else ""))
    lines.append("")
    lines.append(f"<b>Status:</b> {'✅ Added to pending edits' if active else 'Not added'}")
    if HINTS.get(tool):
        lines += ["", f"<i>{HINTS[tool]}</i>"]
    return "\n".join(lines)


def edit_prompt(mention: str, title: str, current: str, example: str, note: str = "",
                timeout: str = TIMEOUT_60) -> str:
    lines = [f"Send <b>{title}</b> for {mention}", "", f"<b>Current:</b> {current}", f"<b>Example:</b> {example}"]
    if note:
        lines.append(note)
    lines += ["", timeout]
    return "\n".join(lines)


def merge_card(mention: str, main_name: str, items: list[dict]) -> str:
    lines = [f"🔗 Merge Videos for {mention}", "", f"<b>1.</b> <code>{html.escape(main_name)}</code> (this video)"]
    for i, item in enumerate(items, 2):
        size = format_size(item.get("size") or 0)
        lines.append(f"<b>{i}.</b> <code>{html.escape(item.get('name') or 'video')}</code> · {size}")
    lines += ["", "Send or forward more videos, use ⬆ ⬇ ❌ to reorder or remove them, then tap <b>Merge Now</b>.",
              "", TIMEOUT_300]
    return "\n".join(lines)


def quick_card(name: str) -> str:
    return f"<b>What do you want to do with this file?</b>\n\n<code>{html.escape(name)}</code>"


def font_picker(mention: str, tool: str, selected: str) -> str:
    return (f"🔤 Font for {S.TOOLS[tool]} · {mention}\n\n<b>Selected:</b> {html.escape(selected)}\n\n"
            "Fonts marked සි support Sinhala. Upload more with /fonts.")


EDITOR_NEEDS_VIDEO = "Reply to a video or audio file with /edit."
SESSION_EXPIRED = "This menu has expired, send /start"
NOTHING_PENDING = "Choose at least one edit first."
EDITS_CLEARED = "Edits cleared ✅"
QUEUED = "✅ Added to the queue."
VIDEO_ONLY = "❌ Send a video file."
AUDIO_ONLY = "❌ Send an audio file."
SUB_ONLY = "❌ Send a .srt, .ass, .ssa or .vtt file."
IMAGE_ONLY = "❌ Send a PNG or JPG image."
FILE_TOO_LARGE = "❌ That file is too large."
UPSCALE_CONFIRM = "That is larger than the video. Tap Allow upscale to confirm upscaling."
TOO_LONG = "❌ Videos up to {limit} long can be edited."
EDITOR_HOME = (
    "🎬 <b>Video Editor</b>\n\n"
    "1. Send or forward a video.\n"
    "2. Reply to it with /edit.\n"
    "3. Pick tools — trim, split, merge, watermark, compress, extract audio and more — then tap "
    "<b>▶️ Process Now</b>.\n\n"
    "Tip: set <b>File Mode</b> to <b>Editor</b> or <b>Ask</b> in ⚙️ Settings → Extra Tools and every video you send "
    "opens the editor."
)
HW_UNAVAILABLE = "No working hardware encoder was found on this server."


# ----------------------------------------------------------------------------
# /fonts
# ----------------------------------------------------------------------------
def fonts_main(mention: str, selected: str, mine: int, bot: int) -> str:
    return (
        f"🔤 Fonts for {mention}\n\n"
        f"<b>Selected:</b> {html.escape(selected)}\n"
        f"<b>Your fonts:</b> {mine}   <b>Bot fonts:</b> {bot}"
    )


def fonts_list(mention: str, title: str, count: int) -> str:
    if not count:
        return f"{title} for {mention}\n\nNo fonts yet."
    return f"{title} for {mention}\n\nTap a font to see its preview. Fonts marked සි support Sinhala."


def font_upload_prompt(mention: str, have: int, limit: int) -> str:
    return (
        f"Send <b>Font File</b> for {mention}\n\n"
        f"<b>Current:</b> {have}/{limit} fonts\n"
        "<b>Example:</b> a <code>.ttf</code> or <code>.otf</code> file (max 10MB)\n"
        "Send it as a file (document).\n\n"
        f"{TIMEOUT_60}"
    )


def font_preview_caption(name: str, sinhala: bool, selected: bool) -> str:
    support = "✅ Sinhala supported" if sinhala else "⚠️ No Sinhala glyphs"
    state = "\n<b>In use</b>" if selected else ""
    return f"<b>{html.escape(name)}</b>\n{support}{state}"


def font_saved(name: str, sinhala: bool) -> str:
    extra = "" if sinhala else "\n⚠️ This font has no Sinhala letters."
    return f"✅ Font <b>{html.escape(name)}</b> saved and selected.{extra}"


FONT_LIMIT = "❌ You already have {limit} fonts. Delete one in My Fonts first."
FONT_SELECTED = "Font selected ✅"
FONT_DELETED = "Font deleted ✅"
FONT_DUPLICATE = "You already uploaded this font."
