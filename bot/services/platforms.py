"""Per-platform on/off switches: each user's own (Downloader Settings) and the owner's global ones (/platforms)."""
from __future__ import annotations

from bot.db.database import BaseDatabase
from bot.services.downloader.detect import Link

KEYS = ("facebook", "tiktok", "pinterest", "gdrive", "direct")
NAMES = {"facebook": "Facebook", "tiktok": "TikTok", "pinterest": "Pinterest", "gdrive": "Google Drive",
         "direct": "Direct / m3u8"}
GLOBAL_KEY = "platforms_off"


def key_for(link: Link) -> str | None:
    """Switch that controls a link; None for links without a switch (magnets, other yt-dlp sites)."""
    if link.kind in {"direct", "hls", "dash"}:
        return "direct"
    if link.kind == "gdrive":
        return "gdrive"
    if link.kind == "social" and link.platform in {"facebook", "tiktok", "pinterest"}:
        return link.platform
    return None


async def admin_off(db: BaseDatabase) -> set[str]:
    return {k for k in (await db.get_kv(GLOBAL_KEY) or []) if k in KEYS}


async def set_admin(db: BaseDatabase, key: str, on: bool) -> set[str]:
    off = await admin_off(db)
    if on:
        off.discard(key)
    else:
        off.add(key)
    await db.set_kv(GLOBAL_KEY, sorted(off))
    return off


def user_on(settings: dict) -> dict[str, bool]:
    return {k: bool(settings["dl"].get(f"pf_{k}", True)) for k in KEYS}


async def enabled(db: BaseDatabase, user_id: int, settings: dict | None = None) -> dict[str, bool]:
    """Effective state: on only when both the user and the owner allow it."""
    settings = settings or await db.get_settings(user_id)
    off = await admin_off(db)
    return {k: on and k not in off for k, on in user_on(settings).items()}


async def blocked(db: BaseDatabase, user_id: int, link: Link) -> tuple[str, str] | None:
    """(platform name, "admin" | "user") when the link's platform is turned off, else None."""
    key = key_for(link)
    if key is None:
        return None
    if key in await admin_off(db):
        return NAMES[key], "admin"
    settings = await db.get_settings(user_id)
    if not settings["dl"].get(f"pf_{key}", True):
        return NAMES[key], "user"
    return None
