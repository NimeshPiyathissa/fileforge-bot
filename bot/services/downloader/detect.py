"""Link detection: find links in a message, classify them, parse optional headers, deduplicate."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, unquote, urlparse, urlunparse

URL_RE = re.compile(r"(?:https?://|magnet:\?)[^\s<>\"'|]+", re.I)
HEADER_RE = re.compile(r"\|\s*(referer|origin|user-agent|cookie|authorization)\s*:\s*([^|]+)", re.I)
TRAILING = ".,;:!?)]}>»”’\"'"

FACEBOOK = ("facebook.com", "fb.watch", "fb.com", "fb.gg")
TIKTOK = ("tiktok.com",)
PINTEREST = ("pinterest.", "pin.it")
DRIVE = ("drive.google.com", "docs.google.com", "drive.usercontent.google.com")
OTHER_SOCIAL = ("youtube.com", "youtu.be", "instagram.com", "x.com", "twitter.com", "vimeo.com", "dailymotion.com",
                "reddit.com", "redd.it", "twitch.tv", "soundcloud.com", "threads.net", "bilibili.com", "streamable.com")
PLATFORMS = {"facebook": "Facebook", "tiktok": "TikTok", "pinterest": "Pinterest", "other": "Other"}
ALLOWED_HEADERS = {"referer": "Referer", "origin": "Origin", "user-agent": "User-Agent"}


@dataclass
class Link:
    url: str
    kind: str  # direct | hls | dash | social | gdrive | magnet | torrent
    platform: str | None = None  # facebook | tiktok | pinterest | other (social only)
    headers: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {"url": self.url, "kind": self.kind, "platform": self.platform, "headers": dict(self.headers)}

    @classmethod
    def from_dict(cls, d: dict) -> "Link":
        return cls(d["url"], d["kind"], d.get("platform"), dict(d.get("headers") or {}))


def _host_matches(host: str, domains: tuple[str, ...]) -> bool:
    host = host.lower()
    for d in domains:
        if d.endswith("."):
            if host.startswith(d) or f".{d}" in f".{host}":
                return True
        elif host == d or host.endswith("." + d):
            return True
    return False


def classify(url: str) -> tuple[str, str | None]:
    low = url.lower()
    if low.startswith("magnet:"):
        return "magnet", None
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    path = unquote(parsed.path).lower()
    if _host_matches(host, DRIVE):
        return "gdrive", None
    if _host_matches(host, FACEBOOK):
        return "social", "facebook"
    if _host_matches(host, TIKTOK):
        return "social", "tiktok"
    if _host_matches(host, PINTEREST):
        return "social", "pinterest"
    if _host_matches(host, OTHER_SOCIAL):
        return "social", "other"
    query = parsed.query.lower()
    if path.endswith(".m3u8") or ".m3u8" in query:
        return "hls", None
    if path.endswith(".mpd") or ".mpd" in query:
        return "dash", None
    if path.endswith(".torrent"):
        return "torrent", None
    return "direct", None


def _clean(url: str) -> str:
    while url and url[-1] in TRAILING:
        # keep a closing bracket that is part of the URL, e.g. ..._(film).mp4
        if url[-1] == ")" and url.count("(") >= url.count(")"):
            break
        url = url[:-1]
    return url


def parse_headers(line_rest: str) -> dict[str, str]:
    out = {}
    for name, value in HEADER_RE.findall(line_rest):
        key = ALLOWED_HEADERS.get(name.lower())
        if key:
            out[key] = value.strip()[:500]
    return out


def extract_links(text: str) -> list[Link]:
    """All links in the text, one entry per URL, with `URL | Referer: ... | Origin: ...` headers per line."""
    links: list[Link] = []
    for line in (text or "").splitlines():
        header_spans = [h.span() for h in HEADER_RE.finditer(line)]
        for m in URL_RE.finditer(line):
            if any(start <= m.start() < end for start, end in header_spans):
                continue  # a URL inside "| Referer: https://..." is a header value, not a link
            url = _clean(m.group(0))
            if not url:
                continue
            kind, platform = classify(url)
            headers = parse_headers(line[m.end():]) if kind in {"direct", "hls", "dash"} else {}
            links.append(Link(url, kind, platform, headers))
    return links


def normalize(url: str) -> str:
    """Key used for deduplication: lower-case scheme/host, no fragment, no trailing slash."""
    if url.lower().startswith("magnet:"):
        m = re.search(r"xt=urn:btih:([a-z0-9]+)", url, re.I)
        return f"magnet:{m.group(1).lower()}" if m else url
    p = urlparse(url)
    path = p.path.rstrip("/") or "/"
    return urlunparse((p.scheme.lower(), (p.netloc or "").lower(), path, "", p.query, ""))


def dedupe(links: list[Link]) -> list[Link]:
    seen: set[str] = set()
    out = []
    for link in links:
        key = normalize(link.url)
        if key in seen:
            continue
        seen.add(key)
        out.append(link)
    return out


def query_id(url: str) -> str | None:
    q = parse_qs(urlparse(url).query)
    return (q.get("id") or [None])[0]
