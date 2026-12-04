"""HLS (.m3u8): master playlist parsing, quality picker, DRM detection, parallel ordered segment download with
retries, standard AES-128 decryption, alternate audio/subtitle renditions, remux to MP4 with ffmpeg -c copy.

DRM-protected streams (Widevine / FairPlay / PlayReady, SAMPLE-AES with a non-identity key format) are refused;
nothing here circumvents DRM. Plain AES-128 with a key served by the playlist is standard HLS and is supported.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse

import aiohttp

from bot.queue.task import Task
from bot.services.downloader import DownloadError, ensure_public_url
from bot.services.downloader.direct import UA
from bot.utils.filename import sanitize_filename, source_filename
from bot.utils.progress import format_size

log = logging.getLogger(__name__)
MAX_PLAYLIST = 8 * 1024 * 1024
RETRIES = 5
GENERIC_PLAYLISTS = re.compile(
    r"^(master|index|playlist|chunklist[\w-]*|prog_index|video|manifest|stream|main|media[\w-]*|hls|"
    r"mono|output|out|default|source|\d{3,4}p?)\.m3u8$", re.I)
GENERIC_DIRS = re.compile(r"^(hls|video|videos|stream|streams|media|output|out|\d{3,4}p|v\d+|audio|playlist|"
                          r"source|default|master|processed|transcoded|encoded|hd|sd)$", re.I)
WINDOWS_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
DRM_KEYFORMATS = ("urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed",  # Widevine
                  "com.apple.streamingkeydelivery",  # FairPlay
                  "com.microsoft.playready", "urn:uuid:9a04f079-9840-4286-ab92-e65be0885f95")  # PlayReady


class DRMError(DownloadError):
    pass


@dataclass
class Variant:
    url: str
    bandwidth: int
    width: int = 0
    height: int = 0
    codecs: str = ""
    audio: str | None = None
    subtitles: str | None = None
    name: str = ""


@dataclass
class Rendition:
    type: str  # AUDIO | SUBTITLES
    group: str
    url: str | None
    language: str = ""
    name: str = ""
    default: bool = False


@dataclass
class Master:
    url: str
    variants: list[Variant] = field(default_factory=list)
    renditions: list[Rendition] = field(default_factory=list)
    is_media: bool = False  # the URL is already a media playlist (single quality)
    poster: str | None = None  # EXT-X-SESSION-DATA poster / EXT-X-IMAGE thumbnail, when the playlist has one


@dataclass
class Segment:
    url: str
    duration: float
    key: dict | None = None  # {"method", "uri", "iv"}
    byterange: tuple[int, int] | None = None  # (length, offset)
    sequence: int = 0


@dataclass
class MediaPlaylist:
    segments: list[Segment]
    init: Segment | None
    duration: float


# ----------------------------------------------------------------------------
# naming
# ----------------------------------------------------------------------------
def clean_title(text: str) -> str:
    text = WINDOWS_FORBIDDEN.sub(" ", text)
    text = re.sub(r"\s+", " ", text).strip().strip(".")
    return text[:180]


def title_from_url(url: str) -> str:
    """master.m3u8 / index.m3u8 / playlist.m3u8 -> URL-decoded parent folder name (Sinhala names included)."""
    parts = [unquote(p) for p in urlparse(url).path.split("/") if p]
    if not parts:
        return "video"
    last = parts[-1]
    if not GENERIC_PLAYLISTS.match(last):
        stem = re.sub(r"\.m3u8$", "", last, flags=re.I)
        return clean_title(stem) or "video"
    for folder in reversed(parts[:-1]):
        title = clean_title(folder)
        if title and not GENERIC_DIRS.match(title):
            return title
    return "video"


def file_name(url: str) -> str:
    return source_filename(f"{title_from_url(url)}.mp4")


# ----------------------------------------------------------------------------
# fetching / parsing
# ----------------------------------------------------------------------------
def _headers(extra: dict | None) -> dict:
    return {"User-Agent": UA, "Accept": "*/*", **(extra or {})}


async def fetch_text(url: str, headers: dict | None = None) -> tuple[str, str]:
    """(final URL, playlist text) with SSRF checks on every redirect."""
    from bot.services.downloader.direct import _request

    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
        resp = await _request(session, "GET", url, _headers(headers))
        try:
            if resp.status >= 400:
                raise DownloadError(f"HTTP {resp.status} while reading the playlist")
            data = bytearray()
            async for chunk in resp.content.iter_chunked(65536):
                data.extend(chunk)
                if len(data) > MAX_PLAYLIST:
                    raise DownloadError("The playlist is too large")
            return str(resp.url), data.decode("utf-8", "replace")
        finally:
            resp.release()


_ATTR = re.compile(r'([A-Z0-9-]+)=("[^"]*"|[^,]*)')


def attrs(line: str) -> dict[str, str]:
    body = line.split(":", 1)[1] if ":" in line else ""
    return {k: v.strip('"') for k, v in _ATTR.findall(body)}


def detect_drm(text: str) -> str | None:
    """Reason string when the playlist uses DRM (or encryption that can't be handled), else None."""
    for line in text.splitlines():
        if not (line.startswith("#EXT-X-KEY") or line.startswith("#EXT-X-SESSION-KEY")):
            continue
        a = attrs(line)
        method = a.get("METHOD", "NONE").upper()
        keyformat = a.get("KEYFORMAT", "identity").lower()
        if method == "NONE":
            continue
        if any(k in keyformat for k in DRM_KEYFORMATS) or keyformat != "identity":
            return "drm"
        if method != "AES-128":  # SAMPLE-AES with an identity key: not DRM, but not something we can decrypt
            return "unsupported"
    return None


def poster_url(text: str, base_url: str) -> str | None:
    """A poster/thumbnail image announced by the playlist (rare, but used when present)."""
    for line in text.splitlines():
        if line.startswith("#EXT-X-SESSION-DATA"):
            a = attrs(line)
            if re.search(r"poster|thumb|image", a.get("DATA-ID", ""), re.I) and a.get("URI"):
                return urljoin(base_url, a["URI"])
        if line.startswith("#EXT-X-IMAGE") and "URI=" in line:
            uri = attrs(line).get("URI")
            if uri and re.search(r"\.(jpe?g|png|webp)(\?|$)", uri, re.I):
                return urljoin(base_url, uri)
    return None


def parse_master(text: str, base_url: str) -> Master:
    import m3u8

    pl = m3u8.loads(text, uri=base_url)
    master = Master(base_url, poster=poster_url(text, base_url))
    if not pl.is_variant:
        master.is_media = True
        master.variants = [Variant(base_url, 0)]
        return master
    for p in pl.playlists:
        info = p.stream_info
        w, h = (info.resolution or (0, 0)) if info.resolution else (0, 0)
        master.variants.append(Variant(
            url=urljoin(base_url, p.uri), bandwidth=int(info.bandwidth or info.average_bandwidth or 0),
            width=int(w or 0), height=int(h or 0), codecs=info.codecs or "", audio=info.audio,
            subtitles=info.subtitles, name=getattr(info, "video", "") or ""))
    for m in pl.media:
        if m.type not in {"AUDIO", "SUBTITLES"}:
            continue
        master.renditions.append(Rendition(m.type, m.group_id or "", urljoin(base_url, m.uri) if m.uri else None,
                                           m.language or "", m.name or "", (m.default or "").upper() == "YES"))
    # best first
    master.variants.sort(key=lambda v: (v.height, v.bandwidth), reverse=True)
    return master


def parse_media(text: str, base_url: str) -> MediaPlaylist:
    segments: list[Segment] = []
    init: Segment | None = None
    key: dict | None = None
    seq = 0
    duration = 0.0
    pending_dur = 0.0
    pending_range: tuple[int, int] | None = None
    last_end = 0
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXT-X-MEDIA-SEQUENCE"):
            try:
                seq = int(line.split(":", 1)[1])
            except ValueError:
                seq = 0
        elif line.startswith("#EXT-X-KEY"):
            a = attrs(line)
            method = a.get("METHOD", "NONE").upper()
            key = None if method == "NONE" else {"method": method, "uri": urljoin(base_url, a.get("URI", "")),
                                                 "iv": a.get("IV")}
        elif line.startswith("#EXT-X-MAP"):
            a = attrs(line)
            br = _byterange(a.get("BYTERANGE"), 0)
            init = Segment(urljoin(base_url, a["URI"]), 0.0, key, br)
        elif line.startswith("#EXTINF"):
            try:
                pending_dur = float(line.split(":", 1)[1].split(",")[0])
            except ValueError:
                pending_dur = 0.0
        elif line.startswith("#EXT-X-BYTERANGE"):
            pending_range = _byterange(line.split(":", 1)[1], last_end)
        elif not line.startswith("#"):
            seg = Segment(urljoin(base_url, line), pending_dur, key, pending_range, seq)
            if pending_range:
                last_end = pending_range[1] + pending_range[0]
            segments.append(seg)
            duration += pending_dur
            seq += 1
            pending_dur = 0.0
            pending_range = None
    if not segments:
        raise DownloadError("The playlist has no segments")
    return MediaPlaylist(segments, init, duration)


def _byterange(value: str | None, default_offset: int) -> tuple[int, int] | None:
    if not value:
        return None
    length, _, offset = value.partition("@")
    return int(length), int(offset) if offset else default_offset


def estimate_size(bandwidth: int, duration: float) -> int:
    return int(bandwidth * duration / 8) if bandwidth and duration else 0


def quality_label(v: Variant, duration: float) -> str:
    res = f"{v.height}p" if v.height else (v.name or "Auto")
    parts = [res]
    if v.bandwidth:
        parts.append(f"{v.bandwidth / 1_000_000:.1f} Mbps")
    size = estimate_size(v.bandwidth, duration)
    if size:
        parts.append(f"~{format_size(size)}")
    return " · ".join(parts)


def audio_rendition(master: Master, variant: Variant) -> Rendition | None:
    group = [r for r in master.renditions if r.type == "AUDIO" and r.group == variant.audio and r.url]
    if not group:
        return None
    return next((r for r in group if r.default), group[0])


def subtitle_renditions(master: Master, variant: Variant) -> list[Rendition]:
    return [r for r in master.renditions if r.type == "SUBTITLES" and r.group == variant.subtitles and r.url][:4]


def audio_only_variant(master: Master) -> Rendition | Variant | None:
    """'Audio only' choice: a separate audio rendition, or an audio-only variant (codecs without avc/hvc)."""
    for r in master.renditions:
        if r.type == "AUDIO" and r.url:
            return r
    for v in master.variants:
        if v.codecs and not re.search(r"avc|hvc|hev|vp0?9|av01", v.codecs):
            return v
    return None


# ----------------------------------------------------------------------------
# download
# ----------------------------------------------------------------------------
def _iv_for(seg: Segment) -> bytes:
    iv = (seg.key or {}).get("iv")
    if iv:
        return bytes.fromhex(iv[2:] if iv.lower().startswith("0x") else iv).rjust(16, b"\0")[-16:]
    return seg.sequence.to_bytes(16, "big")


def decrypt_aes128(data: bytes, key: bytes, iv: bytes) -> bytes:
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    plain = decryptor.update(data) + decryptor.finalize()
    try:
        unpadder = padding.PKCS7(128).unpadder()
        return unpadder.update(plain) + unpadder.finalize()
    except ValueError:
        return plain


class _Fetcher:
    def __init__(self, headers: dict | None, connections: int) -> None:
        self.headers = _headers(headers)
        self.sem = asyncio.Semaphore(max(1, connections))
        self.keys: dict[str, bytes] = {}
        self.session: aiohttp.ClientSession | None = None
        self.checked_hosts: set[str] = set()

    async def __aenter__(self) -> "_Fetcher":
        self.session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_connect=30,
                                                                           sock_read=60))
        return self

    async def __aexit__(self, *exc) -> None:
        if self.session:
            await self.session.close()

    async def get(self, url: str, byterange: tuple[int, int] | None = None) -> bytes:
        from bot.services.downloader.direct import _request

        headers = dict(self.headers)
        if byterange:
            length, offset = byterange
            headers["Range"] = f"bytes={offset}-{offset + length - 1}"
        for attempt in range(RETRIES):
            try:
                async with self.sem:
                    resp = await _request(self.session, "GET", url, headers)
                    try:
                        if resp.status >= 400:
                            raise DownloadError(f"HTTP {resp.status} for a segment")
                        return await resp.read()
                    finally:
                        resp.release()
            except (aiohttp.ClientError, asyncio.TimeoutError, ConnectionError) as exc:
                if attempt == RETRIES - 1:
                    raise DownloadError(f"A segment failed after {RETRIES} tries: {exc.__class__.__name__}") from exc
                await asyncio.sleep(min(20, 1.5 * 2 ** attempt))
        raise DownloadError("Segment download failed")

    async def key(self, uri: str) -> bytes:
        if uri not in self.keys:
            data = await self.get(uri)
            if len(data) != 16:
                raise DRMError("drm")
            self.keys[uri] = data
        return self.keys[uri]

    async def segment(self, seg: Segment) -> bytes:
        data = await self.get(seg.url, seg.byterange)
        if seg.key and seg.key["method"] == "AES-128":
            data = decrypt_aes128(data, await self.key(seg.key["uri"]), _iv_for(seg))
        return data


async def download_playlist(task: Task | None, url: str, out_path: str, headers: dict | None, connections: int,
                            progress=None, max_bytes: int = 0) -> MediaPlaylist:
    """Download every segment of a media playlist, in order, into out_path."""
    final, text = await fetch_text(url, headers)
    reason = detect_drm(text)
    if reason:
        raise DRMError(reason)
    pl = parse_media(text, final)
    total_segments = len(pl.segments)
    done_bytes = 0
    done_count = 0
    window = max(4, connections * 3)
    async with _Fetcher(headers, connections) as fetcher:
        with open(out_path, "wb") as out:
            if pl.init:
                out.write(await fetcher.segment(pl.init))
            results: dict[int, bytes] = {}
            next_write = 0
            index = 0
            running: dict[int, asyncio.Task] = {}
            try:
                while next_write < total_segments:
                    while index < total_segments and index < next_write + window:
                        running[index] = asyncio.ensure_future(fetcher.segment(pl.segments[index]))
                        index += 1
                    done, _ = await asyncio.wait(running.values(), return_when=asyncio.FIRST_COMPLETED)
                    for i, t in list(running.items()):
                        if t in done:
                            results[i] = t.result()
                            del running[i]
                    while next_write in results:
                        data = results.pop(next_write)
                        out.write(data)
                        next_write += 1
                        done_bytes += len(data)
                        done_count += 1
                        if max_bytes and done_bytes > max_bytes:
                            raise DownloadError("The stream is larger than your plan allows")
                        if progress:
                            progress(len(data), done_count, total_segments)
            finally:
                for t in running.values():
                    t.cancel()
    return pl


async def download(task: Task, url: str, dest_dir: str, name: str, headers: dict | None, connections: int,
                   variant_url: str | None, audio_url: str | None, subtitle_urls: list[tuple[str, str]],
                   max_bytes: int = 0) -> str:
    """Download the chosen quality (+ separate audio / subtitles) and remux to MP4."""
    from bot.services import video as V

    Path(dest_dir).mkdir(parents=True, exist_ok=True)
    media_url = variant_url or url
    parts = [("video", media_url)] + ([("audio", audio_url)] if audio_url else [])
    total_est = [0]
    state = {"bytes": 0, "segs": 0, "total_segs": 0}
    task.set_stage("Download", 0)

    def progress(n: int, done: int, total: int) -> None:
        state["bytes"] += n
        state["segs"] += 1
        task.segments = (state["segs"], state["total_segs"] or total)
        est = int(state["bytes"] / max(1, state["segs"]) * max(state["total_segs"], total)) if state["segs"] else 0
        total_est[0] = max(total_est[0], est, state["bytes"])
        task.report(state["bytes"], total_est[0])

    files = []
    playlist_types = {}
    for _kind, purl in parts:
        final, text = await fetch_text(purl, headers)
        reason = detect_drm(text)
        if reason:
            raise DRMError(reason)
        state["total_segs"] += len(parse_media(text, final).segments)
    for kind, purl in parts:
        path = os.path.join(dest_dir, f"hls_{kind}.bin")
        pl = await download_playlist(task, purl, path, headers, connections, progress, max_bytes)
        playlist_types[kind] = "fmp4" if pl.init else "ts"
        files.append((kind, path))
    subs = []
    for i, (lang, surl) in enumerate(subtitle_urls):
        try:
            path = os.path.join(dest_dir, f"hls_sub{i}.vtt")
            await _download_vtt(surl, path, headers)
            subs.append((lang, path))
        except Exception as exc:  # noqa: BLE001 - subtitles are optional
            log.warning("HLS subtitles skipped: %s", exc)
    task.segments = None
    out = os.path.join(dest_dir, sanitize_filename(name))
    task.set_stage("Processing", total_est[0] or os.path.getsize(files[0][1]))
    args: list[str] = []
    for _kind, path in files:
        args += ["-i", path]
    for _lang, path in subs:
        args += ["-i", path]
    args += ["-map", "0:v?", "-map", "0:a?" if len(files) == 1 else "1:a:0"]
    for i in range(len(subs)):
        args += ["-map", f"{len(files) + i}:0"]
    args += ["-c", "copy"]
    if subs:
        args += ["-c:s", "mov_text"]
        for i, (lang, _p) in enumerate(subs):
            if lang:
                args += [f"-metadata:s:s:{i}", f"language={lang}"]
    if any(t == "ts" for t in playlist_types.values()):
        args += ["-bsf:a", "aac_adtstoasc"]
    args += ["-movflags", "+faststart", out]
    await V.run_ffmpeg(args, 0, None)
    for _kind, path in files + [(None, p) for _l, p in subs]:
        try:
            os.remove(path)
        except OSError:
            pass
    task.report(os.path.getsize(out), os.path.getsize(out))
    return out


async def _download_vtt(url: str, dst: str, headers: dict | None) -> None:
    """Segmented WebVTT -> one .vtt file (headers of later segments are dropped)."""
    final, text = await fetch_text(url, headers)
    if "#EXTM3U" not in text:
        Path(dst).write_text(text, encoding="utf-8")
        return
    pl = parse_media(text, final)
    out = ["WEBVTT", ""]
    async with _Fetcher(headers, 4) as fetcher:
        for seg in pl.segments:
            body = (await fetcher.segment(seg)).decode("utf-8", "replace")
            lines = body.splitlines()
            keep = []
            skipping = True
            for line in lines:
                if skipping and (line.startswith("WEBVTT") or line.startswith("X-TIMESTAMP-MAP") or not line.strip()):
                    continue
                skipping = False
                keep.append(line)
            out += keep + [""]
    Path(dst).write_text("\n".join(out), encoding="utf-8")


async def inspect(url: str, headers: dict | None = None) -> tuple[Master, float]:
    """Master playlist + duration (read from the first variant) for the quality picker."""
    await ensure_public_url(url)
    final, text = await fetch_text(url, headers)
    reason = detect_drm(text)
    if reason:
        raise DRMError(reason)
    master = parse_master(text, final)
    duration = 0.0
    first = master.variants[0].url if master.variants else final
    try:
        if master.is_media:
            duration = parse_media(text, final).duration
        else:
            f2, t2 = await fetch_text(first, headers)
            reason = detect_drm(t2)
            if reason:
                raise DRMError(reason)
            duration = parse_media(t2, f2).duration
    except DRMError:
        raise
    except DownloadError as exc:
        log.debug("could not read variant duration: %s", exc)
    return master, duration
