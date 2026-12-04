"""Direct http(s) downloads: redirect-safe probing, filename detection, multi-connection Range download with
resume, aria2c when available, single-stream fallback. Every hop is checked against the SSRF guard."""
from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import aiohttp

from bot.queue.task import Task, TaskCancelled
from bot.services.downloader import ARIA2C, DownloadError, ensure_public_url, parse_aria_readout
from bot.utils import proc
from bot.utils.filename import sanitize_filename, source_filename

log = logging.getLogger(__name__)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
MAX_REDIRECTS = 10
CHUNK = 1024 * 1024
MIN_MULTI = 8 * 1024 * 1024  # below this a single connection is as fast
RETRIES = 5


@dataclass
class RemoteFile:
    url: str  # final URL after redirects
    name: str
    size: int  # 0 = unknown
    mime: str
    ranges: bool

    @property
    def is_html(self) -> bool:
        return self.mime.startswith("text/html")


def _headers(extra: dict | None) -> dict:
    h = {"User-Agent": UA, "Accept": "*/*"}
    h.update(extra or {})
    return h


def filename_from(url: str, content_disposition: str | None, mime: str = "") -> str:
    """Content-Disposition (RFC 5987 first) or the URL-decoded last path part; keeps Unicode (Sinhala) text."""
    name = ""
    cd = content_disposition or ""
    m = re.search(r"filename\*\s*=\s*([\w-]+)''([^;]+)", cd, re.I)
    if m:
        try:
            name = unquote(m.group(2).strip().strip('"'), encoding=m.group(1) or "utf-8", errors="replace")
        except LookupError:
            name = unquote(m.group(2))
    if not name:
        m = re.search(r'filename\s*=\s*"([^"]+)"', cd, re.I) or re.search(r"filename\s*=\s*([^;]+)", cd, re.I)
        if m:
            raw = m.group(1).strip()
            try:  # servers often send UTF-8 bytes as latin-1
                raw = raw.encode("latin-1").decode("utf-8")
            except (UnicodeEncodeError, UnicodeDecodeError):
                pass
            name = unquote(raw)
    if not name:
        name = unquote(os.path.basename(urlparse(url).path.rstrip("/")))
    name = source_filename(name) if name else ""
    if not name or name in {"_", "file"}:
        name = "download"
    if "." not in name.strip(".") and mime:
        ext = mimetypes.guess_extension(mime.split(";")[0].strip()) or ""
        name += {".jpe": ".jpg", ".mpga": ".mp3"}.get(ext, ext)
    return name


async def _request(session: aiohttp.ClientSession, method: str, url: str, headers: dict) -> aiohttp.ClientResponse:
    """Follow redirects manually so every hop passes the SSRF guard."""
    for _ in range(MAX_REDIRECTS + 1):
        await ensure_public_url(url)
        resp = await session.request(method, url, headers=headers, allow_redirects=False)
        if resp.status in {301, 302, 303, 307, 308} and resp.headers.get("Location"):
            location = urljoin(url, resp.headers["Location"])
            resp.release()
            if method == "HEAD" or resp.status == 303:
                method = "HEAD" if method == "HEAD" else "GET"
            url = location
            continue
        return resp
    raise DownloadError("Too many redirects")


def _session(total: float | None = None) -> aiohttp.ClientSession:
    return aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=total, sock_connect=30, sock_read=120))


async def probe(url: str, headers: dict | None = None) -> RemoteFile:
    """HEAD (or a 1-byte ranged GET when HEAD is refused) for size, type, name and range support."""
    h = _headers(headers)
    async with _session(60) as session:
        resp = await _request(session, "HEAD", url, h)
        try:
            ok = resp.status < 400 and resp.status != 405
            final, hdrs = str(resp.url), resp.headers
        finally:
            resp.release()
        if ok:
            size = int(hdrs.get("Content-Length") or 0)
            ranges = hdrs.get("Accept-Ranges", "").lower() == "bytes"
            mime = hdrs.get("Content-Type", "")
            name = filename_from(final, hdrs.get("Content-Disposition"), mime)
            if size and not ranges:
                ranges = await _check_ranges(session, final, h)
            return RemoteFile(final, name, size, mime, ranges)
        resp = await _request(session, "GET", url, {**h, "Range": "bytes=0-0"})
        try:
            if resp.status >= 400:
                raise DownloadError(f"HTTP {resp.status}")
            final, hdrs = str(resp.url), resp.headers
            total = 0
            m = re.search(r"/(\d+)$", hdrs.get("Content-Range", ""))
            if m:
                total = int(m.group(1))
            elif resp.status == 200:
                total = int(hdrs.get("Content-Length") or 0)
            mime = hdrs.get("Content-Type", "")
            return RemoteFile(final, filename_from(final, hdrs.get("Content-Disposition"), mime), total, mime,
                              resp.status == 206)
        finally:
            resp.release()


async def _check_ranges(session: aiohttp.ClientSession, url: str, h: dict) -> bool:
    try:
        resp = await _request(session, "GET", url, {**h, "Range": "bytes=0-0"})
        try:
            return resp.status == 206
        finally:
            resp.release()
    except (aiohttp.ClientError, asyncio.TimeoutError, DownloadError):
        return False


# ----------------------------------------------------------------------------
# multi-connection download with resume
# ----------------------------------------------------------------------------
def plan_ranges(size: int, connections: int) -> list[list[int]]:
    """[[start, end_inclusive, done_bytes], ...] - equal parts, at least 4MB each."""
    n = max(1, min(connections, size // (4 * 1024 * 1024) or 1))
    step = size // n
    parts = []
    for i in range(n):
        start = i * step
        end = size - 1 if i == n - 1 else (i + 1) * step - 1
        parts.append([start, end, 0])
    return parts


class _Progress:
    def __init__(self, task: Task, total: int, max_bytes: int) -> None:
        self.task, self.total, self.max_bytes = task, total, max_bytes
        self.done = 0

    def add(self, n: int) -> None:
        self.done += n
        if self.max_bytes and self.done > self.max_bytes:
            raise DownloadError("The file is larger than your plan allows")
        self.task.report(self.done, self.total or self.done)


async def _range_worker(url: str, h: dict, path: str, part: list[int], prog: _Progress, state_cb) -> None:
    for attempt in range(RETRIES):
        start = part[0] + part[2]
        if start > part[1]:
            return
        try:
            async with _session() as session:
                resp = await _request(session, "GET", url, {**h, "Range": f"bytes={start}-{part[1]}"})
                try:
                    if resp.status != 206:
                        raise DownloadError(f"Range request refused (HTTP {resp.status})")
                    with open(path, "r+b") as fh:
                        fh.seek(start)
                        async for chunk in resp.content.iter_chunked(CHUNK):
                            fh.write(chunk)
                            part[2] += len(chunk)
                            prog.add(len(chunk))
                            state_cb()
                finally:
                    resp.release()
            if part[0] + part[2] > part[1]:
                return
        except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError) as exc:
            if attempt == RETRIES - 1:
                raise DownloadError(f"Download failed: {exc.__class__.__name__}") from exc
            await asyncio.sleep(min(30, 2 ** attempt))
    raise DownloadError("Download failed after retries")


async def _multi(task: Task, rf: RemoteFile, h: dict, path: str, connections: int, max_bytes: int) -> None:
    state_file = path + ".parts.json"
    parts = None
    if os.path.exists(state_file) and os.path.exists(path) and os.path.getsize(path) == rf.size:
        try:
            saved = json.loads(Path(state_file).read_text())
            if saved.get("size") == rf.size and saved.get("url") == rf.url:
                parts = saved["parts"]
        except (ValueError, KeyError):
            parts = None
    if parts is None:
        parts = plan_ranges(rf.size, connections)
        with open(path, "wb") as fh:
            fh.truncate(rf.size)
    prog = _Progress(task, rf.size, max_bytes)
    prog.done = sum(p[2] for p in parts)
    last_save = [0.0]

    def save_state(force: bool = False) -> None:
        loop_time = asyncio.get_running_loop().time()
        if force or loop_time - last_save[0] > 2:
            last_save[0] = loop_time
            Path(state_file).write_text(json.dumps({"size": rf.size, "url": rf.url, "parts": parts}))

    try:
        await asyncio.gather(*(_range_worker(rf.url, h, path, p, prog, save_state) for p in parts))
    finally:
        save_state(force=True)
    os.remove(state_file)


async def _single(task: Task, url: str, h: dict, path: str, total: int, max_bytes: int, ranges: bool) -> None:
    for attempt in range(RETRIES):
        have = os.path.getsize(path) if os.path.exists(path) else 0
        req = dict(h)
        if have and ranges:
            req["Range"] = f"bytes={have}-"
        else:
            have = 0
        try:
            async with _session() as session:
                resp = await _request(session, "GET", url, req)
                try:
                    if resp.status >= 400:
                        raise DownloadError(f"HTTP {resp.status}")
                    if have and resp.status != 206:
                        have = 0
                    size = total or (have + int(resp.headers.get("Content-Length") or 0))
                    if max_bytes and size > max_bytes:
                        raise DownloadError("The file is larger than your plan allows")
                    prog = _Progress(task, size, max_bytes)
                    prog.done = have
                    with open(path, "ab" if have else "wb") as fh:
                        async for chunk in resp.content.iter_chunked(CHUNK):
                            fh.write(chunk)
                            prog.add(len(chunk))
                finally:
                    resp.release()
            return
        except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError) as exc:
            if attempt == RETRIES - 1:
                raise DownloadError(f"Download failed: {exc.__class__.__name__}") from exc
            await asyncio.sleep(min(30, 2 ** attempt))


async def _aria2(task: Task, rf: RemoteFile, h: dict, dest_dir: str, name: str, connections: int,
                 max_bytes: int) -> str:
    def on_line(line: str) -> None:
        parsed = parse_aria_readout(line)
        if parsed and parsed[1] > 0:
            if max_bytes and parsed[1] > max_bytes:
                raise_later.append(True)
            try:
                task.report(*parsed)
            except TaskCancelled:
                pass

    raise_later: list[bool] = []
    args = [ARIA2C, f"--dir={dest_dir}", f"--out={name}", "--console-log-level=warn", "--summary-interval=1",
            "--show-console-readout=true", f"--max-connection-per-server={min(16, connections)}",
            f"--split={connections}", "--min-split-size=4M", "--continue=true", "--file-allocation=none",
            "--allow-overwrite=true", "--auto-file-renaming=false", "--check-certificate=true", "--max-tries=5",
            "--retry-wait=3", "--follow-torrent=false", "--follow-metalink=false"]
    for key, value in h.items():
        args.append(f"--header={key}: {value}")
    args.append(rf.url)
    await proc.run(args, on_stdout=on_line)
    if raise_later:
        raise DownloadError("The file is larger than your plan allows")
    return os.path.join(dest_dir, name)


async def download(task: Task, url: str, dest_dir: str, name: str | None = None, headers: dict | None = None,
                   connections: int = 8, aria2: str = "Auto", max_bytes: int = 0) -> str:
    """Download one direct link into dest_dir; returns the file path."""
    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    h = _headers(headers)
    rf = await probe(url, headers)
    if max_bytes and rf.size and rf.size > max_bytes:
        raise DownloadError("The file is larger than your plan allows")
    name = sanitize_filename(name or rf.name)
    path = os.path.join(dest_dir, name)
    task.set_stage("Download", rf.size)
    use_aria2 = aria2 == "On" or (aria2 == "Auto" and proc.which(ARIA2C))
    if aria2 == "On" and not proc.which(ARIA2C):
        raise DownloadError("aria2c is not installed on the server (set Use aria2c to Auto)")
    if use_aria2:
        return await _aria2(task, rf, h, dest_dir, name, connections, max_bytes)
    if rf.size >= MIN_MULTI and rf.ranges and connections > 1:
        try:
            await _multi(task, rf, h, path, connections, max_bytes)
            return path
        except DownloadError as exc:
            if "plan allows" in str(exc):
                raise
            log.warning("multi-connection download failed (%s), using a single stream", exc)
            for leftover in (path, path + ".parts.json"):
                try:
                    os.remove(leftover)
                except OSError:
                    pass
    await _single(task, rf.url, h, path, rf.size, max_bytes, rf.ranges)
    if not os.path.exists(path) or os.path.getsize(path) == 0:
        raise DownloadError("Nothing was downloaded")
    return path
