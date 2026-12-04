"""/mediainfo: run mediainfo (or ffprobe as fallback) and publish the report to Telegraph."""
from __future__ import annotations

import html
import json
import logging
import os

import aiohttp

from bot.services import video as V
from bot.utils import proc

log = logging.getLogger(__name__)
MEDIAINFO = os.getenv("MEDIAINFO_BIN", "mediainfo")
TELEGRAPH_API = "https://api.telegra.ph"
_token: str | None = None


async def report_text(path: str, display_name: str) -> str:
    if proc.which(MEDIAINFO):
        _, out, _ = await proc.run([MEDIAINFO, path])
        text = out
    else:
        info = await V.probe(path)
        text = json.dumps(info.raw, indent=2)
    return text.replace(path, display_name).replace(os.path.basename(path), display_name)


async def _telegraph_token(session: aiohttp.ClientSession, author: str) -> str:
    global _token
    if _token:
        return _token
    async with session.post(f"{TELEGRAPH_API}/createAccount",
                            data={"short_name": author[:32] or "MediaInfo", "author_name": author[:128]}) as resp:
        data = await resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegraph: {data.get('error')}")
    _token = data["result"]["access_token"]
    return _token


async def publish(title: str, report: str, author: str) -> str:
    """Create a Telegraph page; long reports are truncated to Telegraph's 64KB content limit."""
    body = report if len(report) < 60_000 else report[:60_000] + "\n…"
    content = [
        {"tag": "h4", "children": [title]},
        {"tag": "pre", "children": [body]},
    ]
    timeout = aiohttp.ClientTimeout(total=30)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        token = await _telegraph_token(session, author)
        async with session.post(
            f"{TELEGRAPH_API}/createPage",
            data={"access_token": token, "title": title[:256] or "MediaInfo", "author_name": author[:128],
                  "content": json.dumps(content), "return_content": "false"},
        ) as resp:
            data = await resp.json()
    if not data.get("ok"):
        raise RuntimeError(f"Telegraph: {data.get('error')}")
    return data["result"]["url"]


def result_text(name: str, url: str) -> str:
    return f"<b>Media Info</b>\n\n<b>File:</b> <code>{html.escape(name)}</code>\n<b>Report:</b> {url}"
