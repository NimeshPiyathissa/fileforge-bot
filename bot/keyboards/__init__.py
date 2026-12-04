"""Inline keyboards. Colours use Bot API `style`: success = green, danger = red, primary = blue."""
from __future__ import annotations

from aiogram.enums import ButtonStyle
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.db.models import PDF_TOOLS
from bot.texts import POSITION_LABELS, speed_label

GREEN = ButtonStyle.SUCCESS
RED = ButtonStyle.DANGER
BLUE = ButtonStyle.PRIMARY


def btn(text: str, cb: str | None = None, *, url: str | None = None, style: ButtonStyle | None = GREEN) -> InlineKeyboardButton:
    if cb is not None and len(cb.encode()) > 64:
        raise ValueError(f"callback data too long: {cb}")
    return InlineKeyboardButton(text=text, callback_data=cb, url=url, style=style)


def kb(*rows: list[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[list(r) for r in rows if r])


def close_btn(cb: str = "x") -> InlineKeyboardButton:
    return btn("Close", cb, style=RED)


def back_close(back_cb: str = "m:main") -> list[InlineKeyboardButton]:
    return [btn("Back", back_cb), close_btn()]


# ----------------------------------------------------------------------------
# /start
# ----------------------------------------------------------------------------
def home_kb() -> InlineKeyboardMarkup:
    """/start home screen: every button opens its screen in place; there is no Close."""
    return kb(
        [btn("🎬 Video Editor", "hm:edit"), btn("📥 Downloader", "hm:dl")],
        [btn("📱 Social Media", "hm:soc"), btn("📁 Google Drive", "hm:gd")],
        [btn("📦 Bulk Download", "hm:bulk"), btn("🔤 Fonts", "hm:fonts")],
        [btn("⚙️ Settings", "hm:set", style=BLUE), btn("📋 My Queue", "hm:q")],
        [btn("❓ Help", "hm:help"), btn("📊 Bot Status", "hm:st")],
    )


def back_home_btn() -> InlineKeyboardButton:
    return btn("⬅️ Back", "hm:main")


def back_home_kb() -> InlineKeyboardMarkup:
    return kb([back_home_btn()])


# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
def main_settings_kb(s: dict, show_reset: bool, home: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [btn(f"Default Upload | {s['default_upload']}", "c:main:upload")],
        [btn("Watermark Tools", "m:wm"), btn("TG Tools", "m:tg")],
        [btn("Cloud Tools", "m:cl"), btn("Extra Tools", "m:ex")],
        [btn("Video Tools", "m:vid"), btn("PDF Tools", "m:pdf")],
        [btn("Sample Video", "m:smp"), btn("Screenshot", "m:ss")],
    ]
    if show_reset:
        rows.append([btn("Import/Export", "m:ie"), btn("Reset All", "ra")])
        rows.append([btn("Intro Subs", "m:isub")])
    else:
        rows.append([btn("Import/Export", "m:ie"), btn("Intro Subs", "m:isub")])
    rows.append([btn("Intro Audio", "m:iaud")])
    rows.append([back_home_btn()] if home else [close_btn()])
    return kb(*rows)


def reset_confirm_kb() -> InlineKeyboardMarkup:
    return kb([btn("Yes, Reset", "ray", style=RED), btn("Cancel", "m:main")])


def tg_kb(s: dict) -> InlineKeyboardMarkup:
    as_doc = s["tg"]["as_document"]
    return kb(
        [btn("Send As Media" if as_doc else "Send As Document", "t:tg:as_document")],
        [btn("Thumbnail", "i:tg:thumb"), btn("Split Size", "i:tg:split_size")],
        [btn("Split Duration", "i:tg:split_duration"), btn("Equal Splits", "t:tg:equal_splits")],
        [btn("Spoiler Effect", "t:tg:spoiler"), btn("Caption Above Media", "t:tg:caption_above")],
        [btn("Add Upload Chat", "i:tg:upload_chat"), btn("Set Caption", "i:tg:caption")],
        back_close(),
    )


def extra_kb(s: dict | None = None) -> InlineKeyboardMarkup:
    mode = (s or {}).get("extra", {}).get("file_mode", "Rename")
    return kb(
        [btn("Remove/Replace Words", "m:rw")],
        [btn("Set Prefix", "i:ex:prefix"), btn("Set Suffix", "i:ex:suffix")],
        [btn("Metadata", "i:ex:metadata"), btn("AutoRename", "i:ex:autorename")],
        [btn("Attachment Photo", "i:ex:attach_photo"), btn("Attachment URL", "i:ex:attach_url")],
        [btn("Excluded Extensions", "i:ex:excluded_ext"), btn("Included Extensions", "i:ex:included_ext")],
        [btn("Set Movie Template", "i:ex:movie_template")],
        [btn(f"File Mode | {mode}", "c:ex:file_mode")],
        back_close(),
    )


def words_kb() -> InlineKeyboardMarkup:
    return kb(
        [btn("Regex Method", "i:rw:regex"), btn("Simple Method", "i:rw:simple")],
        back_close("m:ex"),
    )


def _tick(active: bool, label: str) -> str:
    return f"✅ {label}" if active else label


def pdf_kb(s: dict) -> InlineKeyboardMarkup:
    tools = s["pdf"]["tools"]

    def tool(key: str) -> InlineKeyboardButton:
        return btn(_tick(key in tools, PDF_TOOLS[key]), f"pt:{key}")

    return kb(
        [btn("PDF Tools", "t:pdf:enabled")],
        [tool("compress"), tool("strip")],
        [tool("merge"), tool("split")],
        [tool("rmwm"), btn("Set Remove Keywords", "i:pdf:keywords")],
        [btn("Set Remove Pages", "i:pdf:pages"), btn("Add Watermark", "i:pdf:watermark")],
        back_close(),
    )


def video_kb(s: dict) -> InlineKeyboardMarkup:
    return kb(
        [btn("Video Tools", "t:vid:enabled")],
        [btn("Set Kept Audio", "i:vid:kept_audio"), btn("Set Kept Subtitles", "i:vid:kept_subs")],
        [btn("Set Audio Swap", "i:vid:audio_swap"), btn("Set Subtitle Swap", "i:vid:sub_swap")],
        [btn("Audio Split", "t:vid:audio_split"), btn(f"Video Speed | {speed_label(s['video']['speed'])}", "c:vid:speed")],
        back_close(),
    )


def watermark_kb(s: dict) -> InlineKeyboardMarkup:
    w = s["wm"]
    return kb(
        [btn("Watermark", "t:wm:enabled")],
        [btn("Set Text", "i:wm:text"), btn("Set Image", "i:wm:image")],
        [btn(f"Type | {w['type'].title()}", "c:wm:type"), btn(f"Position | {POSITION_LABELS[w['position']]}", "c:wm:position")],
        [btn(f"Opacity | {w['opacity']}%", "c:wm:opacity"), btn(f"Size | {w['size'].title()}", "c:wm:size")],
        [btn(_tick(bool(w.get("auto_preset")), "Auto-apply to every video"), "t:wm:auto_preset")],
        back_close(),
    )


def cloud_kb(s: dict) -> InlineKeyboardMarkup:
    own = s["cloud"]["use_own"]
    return kb(
        [btn("Use Owner Config" if own else "Use My Config", "t:cl:use_own")],
        [btn("Rclone Remote", "cl:pick"), btn("Upload Path", "i:cl:path")],
        [btn("Gdrive Folder ID", "i:cl:gdrive_id"), btn("Index URL", "i:cl:index_url")],
        back_close(),
    )


def remote_picker_kb(remotes: list[str], current: str | None) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []
    for i, name in enumerate(remotes[:40]):
        pair.append(btn(_tick(name == current, name), f"cl:rm:{i}"))
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append([btn("Type Remote Name", "i:cl:remote")])
    rows.append(back_close("m:cl"))
    return kb(*rows)


def sample_kb(s: dict) -> InlineKeyboardMarkup:
    sm = s["sample"]
    return kb(
        [btn("Sample Video", "t:smp:enabled")],
        [btn(f"Duration | {sm['duration']}s", "c:smp:duration"), btn(f"Parts | {sm['parts']}", "c:smp:parts")],
        back_close(),
    )


def screenshot_kb(s: dict) -> InlineKeyboardMarkup:
    return kb(
        [btn("Screenshot", "t:ss:enabled")],
        [btn(f"Screenshots | {s['ss']['count']}", "c:ss:count")],
        back_close(),
    )


def import_export_kb() -> InlineKeyboardMarkup:
    return kb(
        [btn("Import rclone.conf", "i:ie:rclone"), btn("Export rclone.conf", "ie:x:rclone")],
        [btn("Import token.pickle", "i:ie:token"), btn("Export token.pickle", "ie:x:token")],
        [btn("Import Settings", "i:ie:settings"), btn("Export Settings", "ie:x:settings")],
        back_close(),
    )


def intro_subs_kb(s: dict) -> InlineKeyboardMarkup:
    return kb(
        [btn("Intro Subs", "t:isub:enabled")],
        [btn("Set Text", "i:isub:text"), btn(f"Duration | {s['isub']['duration']}s", "c:isub:duration")],
        back_close(),
    )


def intro_audio_kb() -> InlineKeyboardMarkup:
    return kb(
        [btn("Intro Audio", "t:iaud:enabled")],
        [btn("Set Audio", "i:iaud:audio")],
        back_close(),
    )


def input_kb(section: str, key: str) -> InlineKeyboardMarkup:
    """[ Back ] [ Remove ] row shown under every value prompt."""
    return kb([btn("Back", f"i:{section}:back"), btn("Remove", f"r:{section}:{key}", style=RED)])


# ----------------------------------------------------------------------------
# Flows
# ----------------------------------------------------------------------------
def progress_kb(card_id: str) -> InlineKeyboardMarkup:
    return kb([btn("♻️ Refresh", f"rf:{card_id}", style=BLUE)])


def failed_kb() -> InlineKeyboardMarkup:
    return kb([close_btn()])


def cloud_links_kb(cloud_url: str | None, index_url: str | None) -> InlineKeyboardMarkup | None:
    row = []
    if cloud_url:
        row.append(btn("☁️ Cloud Link", url=cloud_url))
    if index_url:
        row.append(btn("⚡ Index Link", url=index_url))
    return kb(row) if row else None


def queue_kb(rows: list[tuple[str, str, str]], home: bool = False) -> InlineKeyboardMarkup:
    buttons = [[btn(f"Cancel {i}", f"ls:c:{tid}")] for i, (tid, _s, _n) in enumerate(rows, 1)]
    out = []
    for i in range(0, len(buttons), 2):
        out.append([b[0] for b in buttons[i:i + 2]])
    if rows:
        out.append([btn("Cancel All", "ls:all", style=RED)])
    out.append([back_home_btn()] if home else [close_btn()])
    return kb(*out)


def merge_kb() -> InlineKeyboardMarkup:
    return kb([btn("Merge Now", "mg:now")], [close_btn("mg:x")])


def thumb_kb() -> InlineKeyboardMarkup:
    return kb([btn("Delete", "th:del", style=RED)])


def fsub_kb(url: str) -> InlineKeyboardMarkup:
    return kb([btn("Join Channel", url=url, style=BLUE)], [btn("Try Again", "fs:chk")])
