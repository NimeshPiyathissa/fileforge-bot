"""Downloader strings."""
from __future__ import annotations

import html

from bot.utils.progress import format_size

TIMEOUT_120 = "Timeout: 120 Seconds"


def home(mention: str, upload_to: str) -> str:
    return (
        f"📥 Downloader for {mention}\n\n"
        "Send me any link and I'll download it.\n\n"
        "<b>Supported:</b> Direct files · m3u8 / HLS · DASH (mpd) · Facebook · TikTok · Pinterest · "
        "Google Drive · Bulk lists\n"
        f"<b>Upload to:</b> {html.escape(upload_to)}"
    )


def social_menu(mention: str) -> str:
    return f"📱 Social Media Downloader for {mention}\n\nChoose the platform:"


EXAMPLES = {
    "direct": "<code>https://example.com/video.mp4</code>\n<code>https://cdn.site/hls/master.m3u8 | Referer: https://site.com</code>",
    "facebook": "<code>https://www.facebook.com/watch?v=123</code> or <code>https://fb.watch/abc</code>",
    "tiktok": "<code>https://www.tiktok.com/@user/video/123</code> or <code>https://vm.tiktok.com/abc</code>",
    "pinterest": "<code>https://www.pinterest.com/pin/123/</code> or <code>https://pin.it/abc</code>",
    "other": "<code>https://youtu.be/abc</code>, Instagram reels, X posts…",
    "gdrive": "<code>https://drive.google.com/file/d/ID/view</code> or a folder link",
    "bulk": "One link per line, or a <code>.txt</code> file with links",
}
TITLES = {"direct": "Direct / m3u8 Link", "facebook": "Facebook Link", "tiktok": "TikTok Link",
          "pinterest": "Pinterest Link", "other": "Link", "gdrive": "Google Drive Link", "bulk": "Links"}


def link_prompt(mention: str, what: str) -> str:
    return (
        f"Send the <b>{TITLES[what]}</b> for {mention}\n\n"
        f"<b>Example:</b> {EXAMPLES[what]}\n\n"
        f"{TIMEOUT_120}"
    )


def quality_card(name: str, duration: float, source: str) -> str:
    from bot.services.editor.spec import fmt_time

    dur = f"\n<b>Duration:</b> {fmt_time(duration).split('.')[0]}" if duration else ""
    return f"<b>Choose a quality</b>\n\n<code>{html.escape(name)}</code>\n<b>Source:</b> {html.escape(source)}{dur}"


def bulk_card(mention: str, counts: dict, total: int, invalid: int, target: str, duplicates: int = 0,
              limit: int | None = None) -> str:
    extra = f"\n<b>Duplicates removed:</b> {duplicates}" if duplicates else ""
    over = f"\n⚠️ Your plan allows {limit} links per bulk job; only the first {limit} will be downloaded." if (
        limit and total > limit) else ""
    return (
        f"📦 Bulk Download for {mention}\n\n"
        f"<b>Links found:</b> {total}  (Direct {counts['direct']} · m3u8 {counts['m3u8']} · "
        f"Social {counts['social']} · Drive {counts['drive']} · Invalid {invalid})\n"
        f"<b>Upload to:</b> {html.escape(target)}{extra}{over}"
    )


def bulk_list(urls: list[str]) -> str:
    shown = "\n".join(f"{i}. <code>{html.escape(u[:200])}</code>" for i, u in enumerate(urls[:50], 1))
    more = f"\n… and {len(urls) - 50} more" if len(urls) > 50 else ""
    return f"<b>Links</b>\n\n{shown}{more}"


def bulk_summary(mention: str, done: int, failed: list[str]) -> str:
    text = f"📦 Bulk Download for {mention}\n\n✅ {done} done · ❌ {len(failed)} failed"
    if failed:
        text += "\n\n<b>Failed:</b>\n" + "\n".join(f"<code>{html.escape(u[:300])}</code>" for u in failed[:30])
        if len(failed) > 30:
            text += f"\n… and {len(failed) - 30} more"
    return text


PLATFORM_LINES = (("facebook", "Facebook"), ("tiktok", "TikTok"), ("pinterest", "Pinterest"),
                  ("gdrive", "Google Drive"), ("direct", "Direct / m3u8"))


def settings_screen(mention: str, d: dict, admin_off: set[str] | frozenset = frozenset()) -> str:
    def state(key: str) -> str:
        if key in admin_off:
            return "OFF (admin)"
        return "ON" if d.get(f"pf_{key}", True) else "OFF"

    platforms = "".join(f"{name} is <b>{state(key)}</b>\n" for key, name in PLATFORM_LINES)
    return (
        f"Downloader Settings for {mention}\n\n"
        f"{platforms}"
        f"Default Quality is <b>{html.escape(d['quality'])}</b>\n"
        f"Connections is <b>{d['connections']}</b>\n"
        f"Use aria2c is <b>{html.escape(d['aria2'])}</b>\n"
        f"Auto Rename is <b>{'Enabled' if d['auto_rename'] else 'Disabled'}</b>\n"
        f"Send Caption is <b>{'True' if d['caption'] else 'False'}</b>\n"
        f"Bulk Mode is <b>{html.escape(d['bulk_mode'])}</b>\n"
        f"Original Caption is <b>{'True' if d.get('original_caption', True) else 'False'}</b>\n"
        f"Ask Filename For Links is <b>{'True' if d.get('ask_filename') else 'False'}</b>"
    )


def turned_off(platform: str, by: str) -> str:
    if by == "admin":
        return f"❌ {html.escape(platform)} downloads are turned off by the admin."
    return f"❌ {html.escape(platform)} downloads are turned off. Turn it on in Downloader Settings."


def platforms_admin(off: set[str]) -> str:
    lines = "".join(f"{name} is <b>{'OFF' if key in off else 'ON'}</b>\n" for key, name in PLATFORM_LINES)
    return ("<b>Platforms (global)</b>\n\n" + lines +
            "\nA platform turned off here is off for every user, whatever their own setting.")


def drive_folder(mention: str, folder: str, total: int, selected: int, size: int, page: int, pages: int) -> str:
    return (
        f"📁 {html.escape(folder)} for {mention}\n\n"
        f"<b>Files:</b> {total}   <b>Selected:</b> {selected} ({format_size(size)})\n"
        f"<b>Page:</b> {page}/{pages}\n\n"
        "Tap files to select them, then tap <b>Download Selected</b>."
    )


def caption(title: str, uploader: str, description: str) -> str:
    parts = []
    if title:
        parts.append(f"<b>{html.escape(title[:200])}</b>")
    if description and description.strip() != title.strip():
        parts.append(html.escape(description[:700]))
    if uploader:
        parts.append(f"👤 {html.escape(uploader[:100])}")
    return "\n\n".join(parts)[:1024]


def plain_caption(title: str, uploader: str) -> str | None:
    """Caption for "other" yt-dlp sites (plain text; escaped when the caption is built)."""
    parts = [p for p in (title.strip(), f"👤 {uploader.strip()}" if uploader.strip() else "") if p]
    return "\n\n".join(parts) or None


def drive_path_caption(path: str, name: str) -> str:
    full = f"{path}/{name}" if path else name
    return f"<code>{html.escape(full[:900])}</code>"


READING = "⏳ Reading the link…"
DRM = "🔒 This stream is DRM protected and can't be downloaded."
ENCRYPTED = "🔒 This stream uses an encryption that can't be downloaded."
NO_LINKS = "❌ No links found. Send one link per line."
TOO_MANY = "❌ Your plan allows {limit} links per bulk job."
BULK_STARTED = "✅ {n} downloads added to the queue."
NOT_A_LINK = "❌ That doesn't look like a link."
HTML_PAGE = "This link opens a web page, not a file. Trying the page downloader…"
QUALITY_EXPIRED = "This menu has expired, send /start"
COOKIES_MENU = "<b>Cookies</b>\n\nChoose the platform to upload a <code>cookies.txt</code> for. Cookies are stored encrypted and used only for that platform."
COOKIES_PROMPT = "Send the <b>cookies.txt</b> for <b>{platform}</b> (Netscape format, as a file).\n\nTimeout: 120 Seconds"
COOKIES_SAVED = "✅ Cookies for {platform} saved."
COOKIES_REMOVED = "✅ Cookies for {platform} removed."
YTDLP_UPDATING = "⏳ Updating yt-dlp…"
YTDLP_DONE = "✅ yt-dlp updated to <b>{version}</b>. Send /restart to load the new version."
YTDLP_FAILED = "❌ yt-dlp update failed: <code>{error}</code>"
FOLDER_EMPTY = "❌ This folder has no downloadable files."
SELECT_SOMETHING = "Select at least one file."
