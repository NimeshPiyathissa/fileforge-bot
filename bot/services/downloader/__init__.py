"""Downloads: Telegram files (MTProto with progress, Bot API fallback), direct links, magnets and torrents."""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

import aiohttp
from aiogram import Bot

from bot.config import config
from bot.queue.task import Task
from bot.services.tgclients import clients
from bot.utils import proc
from bot.utils.filename import sanitize_filename
from bot.utils.progress import format_size

log = logging.getLogger(__name__)
ARIA2C = os.getenv("ARIA2C_BIN", "aria2c")
LINK_RE = re.compile(r"^(https?://\S+|magnet:\?\S+)$", re.I)


class DownloadError(RuntimeError):
    pass


def _safe_cb(task: Task):
    async def cb(current: int, total: int) -> None:
        try:
            task.report(current, total)
        except Exception:  # noqa: BLE001 - cancellation is handled by asyncio task cancel
            pass

    return cb


async def download_telegram(bot: Bot, task: Task, chat_id: int, message_id: int, file_id: str | None,
                            dest: str, size: int = 0) -> str:
    """Download one Telegram file to `dest` (full path)."""
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    client = await clients.bot()
    if client is not None:
        msg = await client.get_messages(chat_id, message_id)
        if not msg or getattr(msg, "empty", False) or not msg.media:
            raise DownloadError("The original file was deleted from the chat")
        path = await client.download_media(msg, file_name=dest, progress=_safe_cb(task))
        if not path or not os.path.exists(path):
            raise DownloadError("Download failed")
        return path
    if not file_id:
        raise DownloadError("File is no longer available")
    if size > config.botapi_download_limit:
        raise DownloadError(f"Pyrofork is not running and the Bot API can only download files up to "
                            f"{format_size(config.botapi_download_limit)}")
    # Bot API fallback (local server returns an absolute path on the shared volume)
    task.report(0, size or 1)
    tg_file = await bot.get_file(file_id)
    await bot.download_file(tg_file.file_path, destination=dest, timeout=3600)
    task.report(size or os.path.getsize(dest), size or os.path.getsize(dest))
    return dest


# ----------------------------------------------------------------------------
# Links / torrents
# ----------------------------------------------------------------------------
_READOUT = re.compile(
    r"(?P<done>\d+(?:\.\d+)?)(?P<du>[KMGT]?i?B)/(?P<total>\d+(?:\.\d+)?)(?P<tu>[KMGT]?i?B)"
    r"(?:.*?DL:(?P<speed>\d+(?:\.\d+)?)(?P<su>[KMGT]?i?B))?"
)
_MULT = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2, "GiB": 1024 ** 3, "TiB": 1024 ** 4,
         "KB": 1000, "MB": 1000 ** 2, "GB": 1000 ** 3, "TB": 1000 ** 4}


def parse_aria_readout(line: str) -> tuple[float, float] | None:
    m = _READOUT.search(line)
    if not m:
        return None
    done = float(m.group("done")) * _MULT.get(m.group("du"), 1)
    total = float(m.group("total")) * _MULT.get(m.group("tu"), 1)
    return done, total


def _list_files(folder: str) -> list[str]:
    out = []
    for root, _dirs, files in os.walk(folder):
        for name in files:
            if name.endswith(".aria2") or name.endswith(".torrent"):
                continue
            out.append(os.path.join(root, name))
    return sorted(out)


async def ensure_public_url(url: str) -> None:
    """Reject links that point at private / loopback hosts (protects mongo, bot-api server, metadata APIs)."""
    import asyncio
    import ipaddress
    import socket

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise DownloadError("Only http(s) links are supported")
    loop = asyncio.get_running_loop()
    try:
        infos = await loop.getaddrinfo(parsed.hostname, parsed.port or 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise DownloadError("Could not resolve the link host") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise DownloadError("Links to private addresses are not allowed")


async def download_link(task: Task, link: str, dest_dir: str) -> list[str]:
    """Download a direct link, magnet or .torrent path into dest_dir; returns the downloaded files."""
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    if link.lower().startswith("http"):
        await ensure_public_url(link)
    if proc.which(ARIA2C):
        def on_line(line: str) -> None:
            parsed = parse_aria_readout(line)
            if parsed and parsed[1] > 0:
                try:
                    task.report(*parsed)
                except Exception:  # noqa: BLE001
                    pass

        args = [
            ARIA2C, f"--dir={dest_dir}", "--console-log-level=warn", "--summary-interval=1",
            "--show-console-readout=true", "--seed-time=0", "--max-connection-per-server=8", "--split=8",
            "--follow-torrent=mem", "--follow-metalink=mem", "--bt-stop-timeout=900", "--file-allocation=none",
            "--allow-overwrite=true", "--auto-file-renaming=false", "--check-certificate=true", link,
        ]
        await proc.run(args, on_stdout=on_line)
        files = _list_files(dest_dir)
        if not files:
            raise DownloadError("Nothing was downloaded")
        return files
    if link.lower().startswith("magnet:") or link.endswith(".torrent"):
        raise DownloadError("aria2c is required for torrents")
    return [await _http_download(task, link, dest_dir)]


async def _http_download(task: Task, url: str, dest_dir: str) -> str:
    timeout = aiohttp.ClientTimeout(total=None, sock_read=120)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url, allow_redirects=True) as resp:
            if resp.status >= 400:
                raise DownloadError(f"HTTP {resp.status}")
            name = _name_from_response(resp, url)
            total = int(resp.headers.get("Content-Length") or 0)
            path = os.path.join(dest_dir, name)
            done = 0
            with open(path, "wb") as fh:
                async for chunk in resp.content.iter_chunked(1024 * 1024):
                    fh.write(chunk)
                    done += len(chunk)
                    task.report(done, total or done)
    return path


def _name_from_response(resp: aiohttp.ClientResponse, url: str) -> str:
    cd = resp.headers.get("Content-Disposition", "")
    m = re.search(r"filename\*=UTF-8''([^;]+)", cd) or re.search(r'filename="?([^";]+)"?', cd)
    name = unquote(m.group(1)) if m else unquote(os.path.basename(urlparse(str(resp.url)).path))
    return sanitize_filename(name or "download.bin")


async def fetch_small(url: str, dest: str, max_bytes: int = 10 * 1024 * 1024) -> str:
    """Download a small resource (attachment URL) with a hard size limit."""
    await ensure_public_url(url)
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(url) as resp:
            if resp.status >= 400:
                raise DownloadError(f"HTTP {resp.status}")
            data = bytearray()
            async for chunk in resp.content.iter_chunked(64 * 1024):
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise DownloadError("Attachment is too large")
    Path(dest).write_bytes(bytes(data))
    return dest
