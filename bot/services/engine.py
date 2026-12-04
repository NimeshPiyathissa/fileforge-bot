"""Engine label for the progress card: 'TDLib v<version>' of the local Bot API server."""
from __future__ import annotations

import logging
import re
from pathlib import Path

import aiohttp

from bot.config import config

log = logging.getLogger(__name__)
_cached: str | None = None
_VERSION_RE = re.compile(r"(?i)tdlib[^\d\n]*(\d+\.\d+\.\d+)")
_ANY_RE = re.compile(r"(\d+\.\d+\.\d+)")


async def detect_engine() -> str:
    """Resolve once at start-up: env TDLIB_VERSION > version file > stats page."""
    global _cached
    if not config.local_api_url:
        _cached = "Bot API"  # cloud mode: no local TDLib server
        log.info("Engine: %s", _cached)
        return _cached
    version = config.tdlib_version
    if not version:
        version_file = Path("/var/lib/telegram-bot-api/tdlib_version")
        if version_file.exists():
            m = _ANY_RE.search(version_file.read_text(errors="ignore"))
            version = m.group(1) if m else ""
    if not version and config.bot_api_stat_url:
        try:
            timeout = aiohttp.ClientTimeout(total=5)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(config.bot_api_stat_url) as resp:
                    body = await resp.text()
            m = _VERSION_RE.search(body)
            version = m.group(1) if m else ""
        except Exception as exc:  # noqa: BLE001
            log.debug("Could not read Bot API stats: %s", exc)
    if version:
        _cached = f"TDLib v{version.lstrip('v')}"
    else:
        _cached = "TDLib"
    log.info("Engine: %s", _cached)
    return _cached


def engine_label() -> str:
    return _cached or ("TDLib" if config.local_api_url else "Bot API")
