"""Bot command menu (the blue "Menu" button) — exact order and descriptions."""
from __future__ import annotations

from aiogram.types import BotCommand

COMMANDS: list[tuple[str, str]] = [
    ("start", "Start bot"),
    ("list", "View and manage files in the queue"),
    ("clearall", "if bot not accepting file"),
    ("help", "Help menu"),
    ("features", "Get Bot Features"),
    ("settings", "User settings"),
    ("status", "or /s Bot Status"),
    ("mediainfo", "Get Media Info"),
    ("thumb", "Save thumbnail"),
    ("privacy", "Privacy Policy"),
    ("edit", "Video Editor (reply to a video)"),
    ("dl", "Download any direct link or m3u8"),
    ("social", "Facebook, TikTok, Pinterest downloader"),
    ("gdrive", "Google Drive downloader"),
    ("bulk", "Bulk download many links"),
    ("fonts", "Manage watermark fonts"),
]


def bot_commands() -> list[BotCommand]:
    return [BotCommand(command=c, description=d) for c, d in COMMANDS]
