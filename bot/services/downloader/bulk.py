"""Bulk Download: parse many links (message or .txt), count them by type, deduplicate."""
from __future__ import annotations

from dataclasses import dataclass, field

from bot.services.downloader.detect import URL_RE, Link, dedupe, extract_links

CATEGORY = {"direct": "direct", "magnet": "direct", "torrent": "direct", "hls": "m3u8", "dash": "m3u8",
            "social": "social", "gdrive": "drive"}


@dataclass
class BulkParse:
    links: list[Link] = field(default_factory=list)
    invalid: int = 0
    duplicates: int = 0

    @property
    def counts(self) -> dict[str, int]:
        out = {"direct": 0, "m3u8": 0, "social": 0, "drive": 0}
        for link in self.links:
            out[CATEGORY.get(link.kind, "direct")] += 1
        return out


def parse(text: str) -> BulkParse:
    """One link per line (several per line are accepted too); lines without a link count as invalid."""
    found: list[Link] = []
    invalid = 0
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not URL_RE.search(stripped):
            invalid += 1
            continue
        found += extract_links(stripped)
    unique = dedupe(found)
    return BulkParse(unique, invalid, len(found) - len(unique))


def decode_txt(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", "ignore")
    for enc in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", "ignore")
