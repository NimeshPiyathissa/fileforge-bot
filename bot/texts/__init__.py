"""Every user-facing string lives here. Screen texts are reproduced exactly from the reference recording."""
from __future__ import annotations

import html
from typing import Any

from bot.db.models import PDF_TOOLS
from bot.utils.progress import format_size, format_time

# ----------------------------------------------------------------------------
# Generic helpers
# ----------------------------------------------------------------------------


def v(value: Any, limit: int = 60) -> str:
    """Render a setting value: 'None' when empty, escaped and single-line otherwise."""
    if value is None or value == "" or value == []:
        return "None"
    if isinstance(value, (list, tuple)):
        value = ", ".join(str(x) for x in value)
    text = str(value).replace("\n", " | ")
    if len(text) > limit:
        text = text[: limit - 1] + "…"
    return html.escape(text)


def enabled(flag: bool) -> str:
    return "Enabled" if flag else "Disabled"


def truefalse(flag: bool) -> str:
    return "True" if flag else "False"


SPEED_LABELS = {
    0.5: "Slower (0.5x)",
    0.75: "Slow (0.75x)",
    1.0: "Normal (1.0x)",
    1.25: "Fast (1.25x)",
    1.5: "Faster (1.5x)",
    2.0: "Double (2.0x)",
}


def speed_label(speed: float) -> str:
    return SPEED_LABELS.get(float(speed), f"{float(speed)}x")


POSITION_LABELS = {
    "top_left": "Top Left",
    "top_right": "Top Right",
    "bottom_left": "Bottom Left",
    "bottom_right": "Bottom Right",
    "center": "Center",
}

TIMEOUT_LINE = "Timeout: 60 Seconds"

# ----------------------------------------------------------------------------
# /start, /help, /features, /privacy
# ----------------------------------------------------------------------------
def home(mention: str, max_size: str, done_today: int, queue_count: int) -> str:
    """The /start home screen."""
    return (
        f"👋 Hi {mention}!\n\n"
        "<b>FileForge</b> — rename, edit and download files, free for everyone.\n\n"
        "<b>What I can do</b>\n"
        f"✏️ Rename any file up to {max_size}\n"
        "🎬 Edit videos — trim, split, merge, watermark, compress, extract audio\n"
        "📥 Download direct links &amp; m3u8 streams\n"
        "📱 Facebook · TikTok · Pinterest downloads with the original caption\n"
        "📁 Google Drive files &amp; folders · 📦 Bulk links\n\n"
        "<b>How to start</b>\n"
        "Just send me a file or a link 👇\n\n"
        f"<b>Your stats:</b> {done_today} done today · {queue_count} in queue"
    )


HELP = (
    "<b>❓ Help</b>\n\n"
    "<b>✏️ Rename</b>\n"
    "Send or forward any file. Copy the name shown in <b>Manual Rename Mode</b>, edit it and send it back with "
    "the extension. AutoRename templates in /settings → Extra Tools skip the question.\n\n"
    "<b>🎬 Video Editor</b>\n"
    "Reply to a video with /edit (or set <b>File Mode</b> to Editor/Ask in Extra Tools). Pick tools — trim, "
    "split, merge, watermark, compress, extract audio and more — then tap <b>Process Now</b>.\n\n"
    "<b>📥 Downloader</b>\n"
    "Send a direct link or an m3u8 link. Add headers with <code>URL | Referer: https://…</code>. The name comes "
    "from the source; turn on <b>Ask Filename For Links</b> in Downloader Settings to choose it yourself.\n\n"
    "<b>📱 Social Media</b>\n"
    "Send a Facebook, TikTok or Pinterest link. The video arrives with its original caption and thumbnail.\n\n"
    "<b>📁 Google Drive</b>\n"
    "Send a file or folder link. Folders open a list where you pick the files.\n\n"
    "<b>📦 Bulk</b>\n"
    "Send many links in one message or a <code>.txt</code> file, then tap <b>Start All</b>.\n\n"
    "<b>🔤 Fonts</b>\n"
    "/fonts: upload your own TTF/OTF fonts for watermarks and subtitles (Sinhala works).\n\n"
    "<b>⚙️ Settings &amp; queue</b>\n"
    "/settings for upload, caption, thumbnail and tools · /list to manage tasks · /clearall if the bot is "
    "stuck · /status for the bot status.\n\n"
    "<b>Note:</b> Do not delete the original file from the chat until the task is finished."
)

FEATURES = (
    "<b>Bot Features</b>\n\n"
    "  - Rename files up to <b>4GB</b> with a custom thumbnail and caption\n"
    "  - Auto rename with templates: <code>{filename} {ext} {season} {episode} {quality} {year} {title}</code>\n"
    "  - Prefix, suffix and remove/replace words (simple and regex)\n"
    "  - Upload to Telegram, Google Drive or any rclone cloud\n"
    "  - Split by size or duration, equal splits, spoiler effect, caption above media\n"
    "  - Video tools: keep/swap audio and subtitles, audio split, video speed\n"
    "  - Watermark tools for videos and images\n"
    "  - PDF tools: compress, strip metadata, merge, split, remove pages/keywords/watermark, add watermark\n"
    "  - Sample video and screenshots\n"
    "  - Intro subtitles and intro audio\n"
    "  - Metadata and cover attachment\n"
    "  - Mirror direct links, magnets and torrents\n"
    "  - Import/Export rclone.conf, token.pickle and settings backups"
)

PRIVACY = (
    "<b>Privacy Policy</b>\n\n"
    "<b>What we store</b>\n"
    "  - Your Telegram user ID and first name\n"
    "  - Your bot settings, thumbnail file ID and how many tasks you finished today\n"
    "  - Your rclone.conf and token.pickle, encrypted at rest\n\n"
    "<b>Your files</b>\n"
    "  - Files are downloaded only to process your task and are deleted from the server right after it finishes.\n"
    "  - We never share your files or data with third parties.\n\n"
    "<b>Your rights</b>\n"
    "  - Use <b>Reset All</b> in /settings to delete your settings and configs at any time.\n"
    "<i>Note:</i> <i>18+ content is not allowed in any bot. If found, it may result in a permanent ban from all bots.</i>"
)

# ----------------------------------------------------------------------------
# Settings screens
# ----------------------------------------------------------------------------


def main_settings(mention: str, s: dict, using: str) -> str:
    return (
        f"Settings for {mention}\n\n"
        f"Default Upload is <b>{html.escape(s['default_upload'])}</b>\n"
        f"Using <b>{using}</b> token/config"
    )


def reset_confirm(mention: str) -> str:
    return (
        f"Reset All Settings for {mention}\n\n"
        "This will delete all your custom settings, thumbnail, templates, "
        "imported rclone.conf and token.pickle.\n\n"
        "<b>Are you sure?</b>"
    )


def tg_settings(mention: str, s: dict) -> str:
    tg = s["tg"]
    chat = None
    if tg.get("upload_chat"):
        title = tg.get("upload_chat_title")
        chat = f"{title} ({tg['upload_chat']})" if title else tg["upload_chat"]
    split_duration = format_time(tg["split_duration"]) if tg.get("split_duration") else None
    return (
        f"TG Upload Settings for {mention}\n\n"
        f"Upload Type is <b>{'DOCUMENT' if tg['as_document'] else 'MEDIA'}</b>\n"
        f"Split Size is <b>{format_size(tg['split_size'])}</b>\n"
        f"Split Duration is <b>{v(split_duration)}</b>\n"
        f"Equal Splits is <b>{enabled(tg['equal_splits'])}</b>\n"
        f"Spoiler Effect is <b>{truefalse(tg['spoiler'])}</b>\n"
        f"Caption Above Media is <b>{truefalse(tg['caption_above'])}</b>\n"
        f"Upload Chat is <b>{v(chat)}</b>\n"
        f"Caption is <b>{v(tg.get('caption'))}</b>"
    )


def _attachment(att: Any) -> str | None:
    if not att:
        return None
    if isinstance(att, dict):
        return "Photo" if att.get("type") == "photo" else att.get("value")
    return str(att)


def extra_settings(mention: str, s: dict) -> str:
    ex = s["extra"]
    return (
        f"Extra Settings for {mention}\n\n"
        "Remove/Replace Words:\n"
        f"  - Regex Method is <b>{v(ex['regex'])}</b>\n"
        f"  - Simple Method is <b>{v(ex['simple'])}</b>\n"
        f"Prefix is <b>{v(ex['prefix'])}</b>\n"
        f"Suffix is <b>{v(ex['suffix'])}</b>\n"
        f"Metadata is <b>{v(ex['metadata']) if ex['metadata'] else 'Disabled'}</b>\n"
        f"Attachment is <b>{v(_attachment(ex['attachment']))}</b>\n"
        f"AutoRename Template is <b>{v(ex['autorename'])}</b>\n"
        f"Movie Template is <b>{v(ex['movie_template'])}</b>\n"
        f"Excluded Extensions is <b>{v(ex['excluded_ext'])}</b>\n"
        f"Included Extensions is <b>{v(ex['included_ext'])}</b>\n"
        f"File Mode is <b>{html.escape(ex.get('file_mode') or 'Rename')}</b>"
    )


def words_settings(mention: str, s: dict) -> str:
    ex = s["extra"]
    return (
        f"Remove/Replace Words Settings for {mention}\n\n"
        f"Regex Method is <b>{v(ex['regex'])}</b>\n"
        f"Simple Method is <b>{v(ex['simple'])}</b>\n\n"
        "<i>One rule per line:</i> <code>old =&gt; new</code> <i>replaces,</i> <code>old</code> <i>alone removes.</i>"
    )


def pdf_settings(mention: str, s: dict) -> str:
    p = s["pdf"]
    tools = [PDF_TOOLS[t] for t in PDF_TOOLS if t in p["tools"]]
    return (
        f"PDF Tools Settings for {mention}\n\n"
        f"Status: <b>{enabled(p['enabled'])}</b>\n"
        f"Active Tools: <b>{v(tools, 120)}</b>\n"
        f"Remove Keywords: <b>{v(p['keywords'])}</b>\n"
        f"Remove Pages: <b>{v(p['pages'])}</b>\n"
        f"Watermark: <b>{v(p['watermark'])}</b>"
    )


def video_settings(mention: str, s: dict) -> str:
    vd = s["video"]
    return (
        f"Video Tools Settings for {mention}\n\n"
        f"Video Tools: <b>{enabled(vd['enabled'])}</b>\n"
        f"Kept Audio: <b>{v(vd['kept_audio'])}</b>\n"
        f"Kept Subtitles: <b>{v(vd['kept_subs'])}</b>\n"
        f"Audio Swap: <b>{v(vd['audio_swap'])}</b>\n"
        f"Subtitle Swap: <b>{v(vd['sub_swap'])}</b>\n"
        f"Audio Split: <b>{enabled(vd['audio_split'])}</b>\n"
        f"Video Speed: <code>{speed_label(vd['speed'])}</code>"
    )


def watermark_settings(mention: str, s: dict) -> str:
    w = s["wm"]
    return (
        f"Watermark Tools Settings for {mention}\n\n"
        f"Watermark: <b>{enabled(w['enabled'])}</b>\n"
        f"Type: <b>{w['type'].title()}</b>\n"
        f"Text: <b>{v(w['text'])}</b>\n"
        f"Image: <b>{'Set' if w['image'] else 'None'}</b>\n"
        f"Position: <b>{POSITION_LABELS.get(w['position'], w['position'])}</b>\n"
        f"Opacity: <b>{w['opacity']}%</b>\n"
        f"Size: <b>{w['size'].title()}</b>"
    )


def cloud_settings(mention: str, s: dict, using: str, has_rclone: bool, has_token: bool) -> str:
    c = s["cloud"]
    return (
        f"Cloud Tools Settings for {mention}\n\n"
        f"Config: <b>{using}</b>\n"
        f"My rclone.conf: <b>{'Uploaded' if has_rclone else 'None'}</b>\n"
        f"My token.pickle: <b>{'Uploaded' if has_token else 'None'}</b>\n"
        f"Rclone Remote: <b>{v(c['remote'])}</b>\n"
        f"Upload Path: <b>{v(c['path'])}</b>\n"
        f"Gdrive Folder ID: <b>{v(c['gdrive_id'])}</b>\n"
        f"Index URL: <b>{v(c['index_url'])}</b>"
    )


def remote_picker(mention: str, remotes: list[str]) -> str:
    if not remotes:
        return (
            f"Rclone Remotes for {mention}\n\n"
            "No remotes found in the active rclone.conf.\n"
            "Upload your own rclone.conf from <b>Import/Export</b>."
        )
    return f"Rclone Remotes for {mention}\n\nChoose the remote to upload to:"


def sample_settings(mention: str, s: dict) -> str:
    sm = s["sample"]
    each = max(1, sm["duration"] // max(1, sm["parts"]))
    return (
        f"Sample Video Settings for {mention}\n\n"
        f"Sample Video: <b>{enabled(sm['enabled'])}</b>\n"
        f"Duration: <b>{sm['duration']}s</b>\n"
        f"Parts: <b>{sm['parts']}</b>\n"
        f"Part Duration: <b>{each}s</b>"
    )


def screenshot_settings(mention: str, s: dict) -> str:
    ss = s["ss"]
    return (
        f"Screenshot Settings for {mention}\n\n"
        f"Screenshot: <b>{enabled(ss['enabled'])}</b>\n"
        f"Screenshots: <b>{ss['count']}</b>"
    )


def import_export_settings(mention: str, has_rclone: bool, has_token: bool, using: str) -> str:
    return (
        f"Import/Export Settings for {mention}\n\n"
        f"rclone.conf: <b>{'Uploaded' if has_rclone else 'None'}</b>\n"
        f"token.pickle: <b>{'Uploaded' if has_token else 'None'}</b>\n"
        f"Using <b>{using}</b> token/config"
    )


def intro_subs_settings(mention: str, s: dict) -> str:
    i = s["isub"]
    return (
        f"Intro Subs Settings for {mention}\n\n"
        f"Intro Subs: <b>{enabled(i['enabled'])}</b>\n"
        f"Text: <b>{v(i['text'])}</b>\n"
        f"Duration: <b>{i['duration']}s</b>"
    )


def intro_audio_settings(mention: str, s: dict) -> str:
    i = s["iaud"]
    return (
        f"Intro Audio Settings for {mention}\n\n"
        f"Intro Audio: <b>{enabled(i['enabled'])}</b>\n"
        f"Audio: <b>{v(i['name'] or ('Set' if i['file_id'] else None))}</b>"
    )


# ----------------------------------------------------------------------------
# Input prompts
# ----------------------------------------------------------------------------
TEMPLATE_HELP = (
    "<b>Variables:</b> <code>{filename}</code> <code>{ext}</code> <code>{season}</code> "
    "<code>{episode}</code> <code>{quality}</code> <code>{year}</code> <code>{title}</code>"
)

# (section, key) -> (title, example, note)
INPUTS: dict[tuple[str, str], tuple[str, str, str]] = {
    ("tg", "thumb"): ("Thumbnail", "Send a photo", "The photo is used as the cover of every upload."),
    ("tg", "split_size"): ("Split Size", "<code>1GB</code>, <code>500MB</code>, <code>1.95GB</code>", ""),
    ("tg", "split_duration"): ("Split Duration", "<code>10m</code>, <code>1h30m</code>, <code>600</code>",
                               "Videos longer than this are split into parts."),
    ("tg", "upload_chat"): ("Upload Chat", "<code>-1001234567890</code> or <code>@channel</code>",
                            "Add this bot as admin in that chat first."),
    ("tg", "caption"): ("Caption", "<code>{filename}</code> | <code>{size}</code>",
                        "<b>Variables:</b> <code>{filename}</code> <code>{size}</code> <code>{ext}</code> "
                        "<code>{duration}</code>. HTML formatting is allowed."),
    ("rw", "regex"): ("Regex Method", "<code>\\[.*?\\] =&gt;</code>\n<code>(?i)x265 =&gt; HEVC</code>",
                      "One rule per line: <code>pattern =&gt; replacement</code>."),
    ("rw", "simple"): ("Simple Method", "<code>www.site.com</code>\n<code>_ =&gt; .</code>",
                       "One rule per line: <code>old =&gt; new</code>, or just <code>old</code> to remove."),
    ("ex", "prefix"): ("Prefix", "<code>[MyChannel] </code>", ""),
    ("ex", "suffix"): ("Suffix", "<code> @MyChannel</code>", ""),
    ("ex", "metadata"): ("Metadata", "<code>@MyChannel</code>",
                         "Written as title, author and comment of every audio/video/subtitle stream."),
    ("ex", "attach_photo"): ("Attachment Photo", "Send a photo", "Embedded as the cover art of videos."),
    ("ex", "attach_url"): ("Attachment URL", "<code>https://example.com/cover.jpg</code>",
                           "Embedded as the cover art of videos."),
    ("ex", "excluded_ext"): ("Excluded Extensions", "<code>txt, nfo, jpg</code>", "Files with these extensions are ignored."),
    ("ex", "included_ext"): ("Included Extensions", "<code>mkv, mp4</code>", "Only files with these extensions are accepted."),
    ("ex", "autorename"): ("AutoRename Template",
                           "<code>{title} S{season}E{episode} [{quality}].{ext}</code>", TEMPLATE_HELP),
    ("ex", "movie_template"): ("Movie Template", "<code>{title} ({year}) [{quality}].{ext}</code>", TEMPLATE_HELP),
    ("pdf", "keywords"): ("Remove Keywords", "<code>Confidential, www.site.com</code>",
                          "Comma-separated text removed (redacted) from every page."),
    ("pdf", "pages"): ("Remove Pages", "<code>1,3,5-7</code>", ""),
    ("pdf", "watermark"): ("PDF Watermark", "<code>My Channel | 30 | center</code>",
                           "Format: <code>text | opacity% | position</code>. Positions: center, top, bottom."),
    ("vid", "kept_audio"): ("Kept Audio", "<code>eng, hin</code> or <code>0,2</code>",
                            "Language codes or track indexes. Other audio tracks are removed."),
    ("vid", "kept_subs"): ("Kept Subtitles", "<code>eng</code> or <code>0</code>",
                           "Language codes or track indexes. Other subtitle tracks are removed."),
    ("vid", "audio_swap"): ("Audio Swap", "<code>hin</code> or <code>1</code>",
                            "This audio track becomes the first and default track."),
    ("vid", "sub_swap"): ("Subtitle Swap", "<code>eng</code> or <code>1</code>",
                          "This subtitle track becomes the first and default track."),
    ("wm", "text"): ("Watermark Text", "<code>@MyChannel</code>", ""),
    ("wm", "image"): ("Watermark Image", "Send a PNG photo or document", "Transparent PNGs work best."),
    ("cl", "remote"): ("Rclone Remote", "<code>mydrive</code>", "Name of a remote from the rclone.conf in use."),
    ("cl", "path"): ("Upload Path", "<code>Movies/2024</code>", ""),
    ("cl", "gdrive_id"): ("Gdrive Folder ID", "<code>1AbCdEfGhIjKlMnOpQrStUvWxYz</code>", ""),
    ("cl", "index_url"): ("Index URL", "<code>https://index.example.workers.dev/0:</code>", ""),
    ("isub", "text"): ("Intro Subtitle", "<code>Uploaded by @MyChannel</code>", ""),
    ("iaud", "audio"): ("Intro Audio", "Send an audio file", "It is played before the video starts."),
    ("ie", "rclone"): ("rclone.conf", "Send your <code>rclone.conf</code> file", ""),
    ("ie", "token"): ("token.pickle", "Send your <code>token.pickle</code> file", ""),
    ("ie", "settings"): ("Settings Backup", "Send a <code>settings.json</code> exported by this bot", ""),
}


def input_prompt(mention: str, section: str, key: str, current: str, extra_note: str = "") -> str:
    title, example, note = INPUTS[(section, key)]
    lines = [f"Send <b>{title}</b> for {mention}", "", f"<b>Current:</b> {current}", f"<b>Example:</b> {example}"]
    if note:
        lines.append(note)
    if extra_note:
        lines.append(extra_note)
    lines += ["", TIMEOUT_LINE]
    return "\n".join(lines)


INVALID_INPUT = "❌ Invalid value. Please try again."
SETTING_UPDATED = "Updated ✅"
TIMEOUT = "Timeout ⏰"

# ----------------------------------------------------------------------------
# Rename flow (Flow A)
# ----------------------------------------------------------------------------


def rename_prompt(filename: str) -> str:
    return (
        "<b>Manual Rename Mode</b>\n\n"
        "Please send the new filename with a valid extension (e.g., <code>.mkv</code>, <code>.mp4</code>).\n\n"
        f"<b>Current Filename:</b> <code>{html.escape(filename)}</code>\n\n"
        "<b>Note:</b> Do not delete the original file from the chat.\n\n"
        "<b>Timeout:</b> 120 Seconds"
    )


INVALID_FILENAME = "❌ Invalid filename. Please include a valid extension."



# ----------------------------------------------------------------------------
# Tasks
# ----------------------------------------------------------------------------


def task_failed(reason: str) -> str:
    return f"❌ Task Failed: {html.escape(reason)}"


def task_cancelled(filename: str) -> str:
    return f"❌ Task Cancelled: <code>{html.escape(filename)}</code>"


TASK_NOT_FOUND = "❌ Task not found or already finished."
TASK_LIMIT = "❌ You already have {n}/{max} tasks running. Wait for one to finish or use /list."
EXT_SKIPPED = "❌ Skipped: <code>.{ext}</code> files are excluded in your Extra Tools settings."
SIZE_LIMIT = "❌ This file is {size}. The limit is {max} per file."
DISK_FULL = ("❌ The server is almost out of disk space, so new tasks are paused for a moment. "
             "Your file is safe in Telegram: send it again in a few minutes. The owner has been told.")


def disk_low_owner(free: str, minimum: str) -> str:
    return (f"⚠️ <b>Low disk space</b>\n\nOnly <b>{free}</b> is free (minimum {minimum}). New tasks are refused "
            "until there is more room.\n\nOn the server: <code>fileforge clean</code> frees leftovers; "
            "<code>fileforge doctor</code> shows what uses the disk.")
CLEARED = "✅ Cleared. You can send files again."
PLEASE_WAIT = "Please wait…"
MENU_EXPIRED = "This menu has expired, send /start"
BANNED = "🚫 You are banned from using this bot."


def cloud_done(name: str, size: int, elapsed: float, dest: str) -> str:
    return (
        f"<b>✅ Uploaded to {html.escape(dest)}</b>\n\n"
        f"<b>Name:</b> <code>{html.escape(name)}</code>\n"
        f"<b>Size:</b> {format_size(size)}\n"
        f"<b>Elapsed:</b> {format_time(elapsed)}"
    )


def queue_list(mention: str, rows: list[tuple[str, str, str]]) -> str:
    if not rows:
        return f"Queue for {mention}\n\nNo tasks in the queue."
    lines = [f"Queue for {mention}", ""]
    for i, (_tid, stage, name) in enumerate(rows, 1):
        lines.append(f"<b>{i}. {html.escape(stage)}</b> <code>{html.escape(name)}</code>")
    return "\n".join(lines)


def merge_status(count: int, names: list[str]) -> str:
    shown = "\n".join(f"  {i}. <code>{html.escape(n)}</code>" for i, n in enumerate(names[-10:], 1))
    return (
        "<b>Merge PDFs</b>\n\n"
        f"Files added: <b>{count}</b>\n{shown}\n\n"
        "Send more PDFs, then tap <b>Merge Now</b>.\n\n"
        "Timeout: 300 Seconds"
    )


# ----------------------------------------------------------------------------
# Misc
# ----------------------------------------------------------------------------
THUMB_SAVED = "✅ Thumbnail saved."
THUMB_DELETED = "✅ Thumbnail deleted."
THUMB_NONE = "❌ No thumbnail saved. Reply to a photo with /thumb to set one."
THUMB_CURRENT = "Your current thumbnail."
MEDIAINFO_USAGE = "Reply to a file with /mediainfo."
MEDIAINFO_WORKING = "⏳ Generating media info…"
FSUB_TEXT = "{mention}, please join our channel to use this bot, then tap <b>Try Again</b>."
NOT_OWNER = "❌ Owner only command."


def status_text(d: dict) -> str:
    return (
        "<b>Bot Status</b>\n\n"
        f"<b>CPU:</b> {d['cpu']}%\n"
        f"<b>RAM:</b> {d['ram']}%\n"
        f"<b>Disk:</b> {d['disk_used']} / {d['disk_total']} ({d['disk']}%)\n"
        f"<b>Free Space:</b> {d['disk_free']}{' ⚠️ new tasks paused' if d.get('disk_low') else ''}\n"
        f"<b>Uptime:</b> {d['uptime']}\n"
        f"<b>Active Tasks:</b> {d['active']}\n"
        f"<b>Queued Tasks:</b> {d['queued']}\n"
        f"<b>Download Speed:</b> {d['dl']}\n"
        f"<b>Upload Speed:</b> {d['ul']}\n"
        f"<b>Engine:</b> {d['engine']}\n"
        f"<b>Version:</b> v{d['version']}\n\n"
        "<b>Limits (same for everyone)</b>\n"
        f"<b>Max file size:</b> {d['max_size']}\n"
        f"<b>Tasks per user:</b> {d['max_tasks']}\n"
        f"<b>Bulk links:</b> {d['max_bulk']} · <b>Parallel downloads:</b> {d['parallel']}\n"
        f"<b>Encodes at once:</b> {d['encodes']} · <b>Max video length:</b> {d['max_duration']}"
    )


def stats_text(d: dict) -> str:
    return (
        "<b>Bot Stats</b>\n\n"
        f"<b>Users:</b> {d['users']}\n"
        f"<b>Banned Users:</b> {d['banned']}\n"
        f"<b>Active Tasks:</b> {d['active']}\n"
        f"<b>Finished Today:</b> {d['done_today']}"
    )


def broadcast_done(ok: int, failed: int, blocked: int) -> str:
    return f"✅ Broadcast finished.\n\nSent: <b>{ok}</b>\nBlocked: <b>{blocked}</b>\nFailed: <b>{failed}</b>"
