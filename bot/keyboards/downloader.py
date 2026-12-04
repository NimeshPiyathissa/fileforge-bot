"""Downloader keyboards."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from bot.keyboards import BLUE, RED, btn, close_btn, kb
from bot.utils.progress import format_size

PER_PAGE = 8


PLATFORM_LABELS = {"facebook": "📘 Facebook", "tiktok": "🎵 TikTok", "pinterest": "📌 Pinterest",
                   "gdrive": "📁 Google Drive", "direct": "🔗 Direct / m3u8"}
PLATFORM_NAMES = {"facebook": "Facebook", "tiktok": "TikTok", "pinterest": "Pinterest", "gdrive": "Google Drive",
                  "direct": "Direct / m3u8"}


def _platform_btn(key: str, cb: str, enabled: dict[str, bool] | None, label: str | None = None):
    if enabled is not None and not enabled.get(key, True):
        return btn(f"🚫 {PLATFORM_NAMES[key]} (Off)", "dl:set", style=RED)
    return btn(label or PLATFORM_LABELS[key], cb)


def home_kb(home: bool = False, enabled: dict[str, bool] | None = None) -> InlineKeyboardMarkup:
    """Downloader menu. From the /start home screen the last row is Back (home) instead of Close."""
    return kb(
        [_platform_btn("direct", "dl:p:direct", enabled), btn("📱 Social Media", "dl:soc")],
        [_platform_btn("gdrive", "dl:p:gdrive", enabled), btn("📦 Bulk Download", "dl:p:bulk")],
        [btn("⚙️ Downloader Settings", "dl:set")],
        [btn("⬅️ Back", "hm:main")] if home else [close_btn()],
    )


def social_kb(home: bool = False, enabled: dict[str, bool] | None = None) -> InlineKeyboardMarkup:
    return kb(
        [_platform_btn("facebook", "dl:p:facebook", enabled), _platform_btn("tiktok", "dl:p:tiktok", enabled)],
        [_platform_btn("pinterest", "dl:p:pinterest", enabled), btn("🌐 Other (yt-dlp)", "dl:p:other")],
        [btn("⬅️ Back", "hm:main")] if home else [btn("Back", "dl:home"), close_btn()],
    )


def prompt_kb(back: str) -> InlineKeyboardMarkup:
    return kb([btn("Back", back), close_btn()])


def _switch(key: str, on: bool) -> str:
    return f"{PLATFORM_LABELS[key].split(' ', 1)[0]} {PLATFORM_NAMES[key] if key != 'gdrive' else 'Gdrive'}: " \
           f"{'✅ ON' if on else '❌ OFF'}"


def settings_kb(platforms: dict[str, bool] | None = None) -> InlineKeyboardMarkup:
    on = platforms or {}
    return kb(
        [btn(_switch("facebook", on.get("facebook", True)), "t:dl:pf_facebook"),
         btn(_switch("tiktok", on.get("tiktok", True)), "t:dl:pf_tiktok")],
        [btn(_switch("pinterest", on.get("pinterest", True)), "t:dl:pf_pinterest"),
         btn(_switch("gdrive", on.get("gdrive", True)), "t:dl:pf_gdrive")],
        [btn(_switch("direct", on.get("direct", True)).replace("Direct / m3u8", "Direct/m3u8"), "t:dl:pf_direct")],
        [btn("Default Quality", "c:dl:quality"), btn("Connections", "c:dl:connections")],
        [btn("Use aria2c", "c:dl:aria2"), btn("Auto Rename", "t:dl:auto_rename")],
        [btn("Send Caption", "t:dl:caption"), btn("Bulk Mode", "c:dl:bulk_mode")],
        [btn("Original Caption", "t:dl:original_caption"), btn("Ask Filename For Links", "t:dl:ask_filename")],
        [btn("Back", "dl:home"), close_btn()],
    )


def platforms_admin_kb(off: set[str]) -> InlineKeyboardMarkup:
    """/platforms (owner): global switches."""
    keys = list(PLATFORM_LABELS)
    rows = []
    for i in range(0, len(keys), 2):
        rows.append([btn(_switch(k, k not in off), f"pf:{k}") for k in keys[i:i + 2]])
    rows.append([close_btn()])
    return kb(*rows)


def turned_off_kb() -> InlineKeyboardMarkup:
    return kb([btn("⚙️ Open Settings", "dl:set", style=BLUE)])


def quality_kb(sid: str, labels: list[str]) -> InlineKeyboardMarkup:
    rows = [[btn(label, f"dq:{sid}:{i}")] for i, label in enumerate(labels)]
    rows.append([btn("Cancel", f"dq:{sid}:x", style=RED)])
    return kb(*rows)


def bulk_kb(bid: str, quality: str, mode: str) -> InlineKeyboardMarkup:
    return kb(
        [btn("▶️ Start All", f"bk:{bid}:go", style=BLUE)],
        [btn(f"🎚 Quality: {quality} ▾", f"bk:{bid}:q"), btn(f"🗂 Mode: {mode} ▾", f"bk:{bid}:m")],
        [btn("📋 Show List", f"bk:{bid}:ls"), btn("Cancel", f"bk:{bid}:x", style=RED)],
    )


def bulk_summary_kb(bid: str, has_failed: bool) -> InlineKeyboardMarkup:
    rows = []
    if has_failed:
        rows.append([btn("🔁 Retry Failed", f"bk:{bid}:rt", style=BLUE)])
    rows.append([close_btn()])
    return kb(*rows)


def drive_kb(sid: str, files: list, selected: set[int], page: int) -> InlineKeyboardMarkup:
    pages = max(1, (len(files) + PER_PAGE - 1) // PER_PAGE)
    page = max(0, min(page, pages - 1))
    rows = []
    for i in range(page * PER_PAGE, min(len(files), (page + 1) * PER_PAGE)):
        f = files[i]
        name = f.final_name if len(f.final_name) <= 40 else f.final_name[:37] + "…"
        label = f"{'✅ ' if i in selected else ''}{name} · {format_size(f.size) if f.size else 'Doc'}"
        rows.append([btn(label, f"gd:{sid}:t:{i}")])
    rows.append([btn("Select All", f"gd:{sid}:all"), btn("Select None", f"gd:{sid}:none")])
    rows.append([btn("⬇️ Download Selected", f"gd:{sid}:go", style=BLUE)])
    if pages > 1:
        rows.append([btn("◀", f"gd:{sid}:p:{(page - 1) % pages}"), btn(f"{page + 1}/{pages}", f"gd:{sid}:p:{page}"),
                     btn("▶", f"gd:{sid}:p:{(page + 1) % pages}")])
    rows.append([btn("Cancel", f"gd:{sid}:x", style=RED)])
    return kb(*rows)


def cookies_kb(saved: set[str]) -> InlineKeyboardMarkup:
    def b(key: str, label: str):
        return btn(f"✅ {label}" if key in saved else label, f"ck:set:{key}")

    rows = [[b("facebook", "Facebook"), b("tiktok", "TikTok")], [b("pinterest", "Pinterest"), b("other", "Other")]]
    removable = [btn(f"🗑 {k.title()}", f"ck:rm:{k}", style=RED) for k in sorted(saved)]
    for i in range(0, len(removable), 2):
        rows.append(removable[i:i + 2])
    rows.append([close_btn()])
    return kb(*rows)
