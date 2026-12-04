"""Filename validation, rename rules and value parsers (pure functions, unit tested)."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

MAX_NAME_BYTES = 255
_EXT_RE = re.compile(r"^(?P<stem>.+?)\.(?P<ext>[A-Za-z0-9]{1,6})$", re.S)
_ILLEGAL = re.compile(r'[\x00-\x1f/\\]')
_WINDOWS_BAD = re.compile(r'[<>:"|?*]')


def split_ext(name: str) -> tuple[str, str]:
    """('Movie.2024.1080p', 'mkv') -> extension without dot, lowercase preserved as-is."""
    m = _EXT_RE.match(name.strip())
    if not m:
        return name, ""
    return m.group("stem"), m.group("ext")


def validate_filename(name: str | None) -> bool:
    """A valid filename has a non-empty stem and an extension that contains at least one letter."""
    if not name:
        return False
    name = name.strip()
    if not name or "\n" in name or name in {".", ".."}:
        return False
    if len(name.encode("utf-8")) > MAX_NAME_BYTES:
        return False
    m = _EXT_RE.match(name)
    if not m:
        return False
    stem, ext = m.group("stem").strip(), m.group("ext")
    if not stem or stem.strip(".") == "":
        return False
    return any(c.isalpha() for c in ext)


def sanitize_filename(name: str) -> str:
    """Remove path separators / control chars so the name is safe on disk."""
    name = _ILLEGAL.sub("_", name.strip())
    if os.name == "nt":  # local development on Windows
        name = _WINDOWS_BAD.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip()
    # keep within filesystem limit while preserving the extension
    while len(name.encode("utf-8")) > MAX_NAME_BYTES:
        stem, ext = split_ext(name)
        if not ext:
            name = name[:-1]
        else:
            name = f"{stem[:-1]}.{ext}"
    return name or "file"


def source_filename(name: str) -> str:
    """A name taken from a source (URL, Content-Disposition, post title, Drive): also without the characters
    Windows forbids, on every OS, so the file opens everywhere the user saves it."""
    return sanitize_filename(_WINDOWS_BAD.sub("_", name or ""))


# ----------------------------------------------------------------------------
# Template variables
# ----------------------------------------------------------------------------
TEMPLATE_VARS = ("filename", "ext", "season", "episode", "quality", "year", "title")

_SE_RE = re.compile(r"(?i)\bS(?P<s>\d{1,2})[ ._-]*E(?P<e>\d{1,4})\b")
_X_RE = re.compile(r"(?i)\b(?P<s>\d{1,2})x(?P<e>\d{1,3})\b")
_EP_RE = re.compile(r"(?i)\b(?:EP|Episode)[ ._-]*(?P<e>\d{1,4})\b")
_SEASON_RE = re.compile(r"(?i)\bSeason[ ._-]*(?P<s>\d{1,2})\b")
_QUALITY_RE = re.compile(r"(?i)\b(2160p|1440p|1080p|720p|576p|480p|360p|240p|4k|uhd|hd|sd)\b")
_YEAR_RE = re.compile(r"(?<!\d)(19[2-9]\d|20[0-9]\d)(?!\d)")


@dataclass
class NameInfo:
    filename: str
    ext: str
    season: str = ""
    episode: str = ""
    quality: str = ""
    year: str = ""
    title: str = ""

    @property
    def is_movie(self) -> bool:
        return bool(self.year) and not self.episode

    def as_dict(self) -> dict[str, str]:
        return {k: getattr(self, k) for k in TEMPLATE_VARS}


def parse_name(original: str) -> NameInfo:
    stem, ext = split_ext(original)
    info = NameInfo(filename=stem, ext=ext)
    m = _SE_RE.search(stem) or _X_RE.search(stem)
    cut = len(stem)
    if m:
        info.season = f"{int(m.group('s')):02d}"
        info.episode = f"{int(m.group('e')):02d}"
        cut = min(cut, m.start())
    else:
        e = _EP_RE.search(stem)
        if e:
            info.episode = f"{int(e.group('e')):02d}"
            cut = min(cut, e.start())
        s = _SEASON_RE.search(stem)
        if s:
            info.season = f"{int(s.group('s')):02d}"
            cut = min(cut, s.start())
    q = _QUALITY_RE.search(stem)
    if q:
        val = q.group(1)
        info.quality = val.lower() if val.lower().endswith("p") else val.upper()
        cut = min(cut, q.start())
    y = _YEAR_RE.search(stem)
    if y:
        info.year = y.group(1)
        cut = min(cut, y.start())
    title = stem[:cut] if cut > 0 else stem
    title = re.sub(r"[._]+", " ", title)
    title = re.sub(r"[\[\(\{]\s*$", "", title)
    title = re.sub(r"\s+", " ", title).strip(" -_[]()")
    info.title = title or re.sub(r"[._]+", " ", stem).strip()
    return info


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def apply_template(template: str, original: str) -> str:
    """Fill {filename} {ext} {season} {episode} {quality} {year} {title}. Adds .ext when missing."""
    info = parse_name(original)
    result = template.format_map(_SafeDict(info.as_dict()))
    # collapse separators left behind by empty variables
    result = re.sub(r"\s{2,}", " ", result)
    result = re.sub(r"\(\s*\)|\[\s*\]", "", result)
    result = re.sub(r"\s+([.\-])", r"\1", result).strip(" -_")
    if info.ext and not validate_filename(result):
        result = f"{result}.{info.ext}"
    return result


# ----------------------------------------------------------------------------
# Remove / replace words
# ----------------------------------------------------------------------------
def parse_rules(text: str | None) -> list[tuple[str, str]]:
    """One rule per line: 'old => new' replaces, 'old' alone removes."""
    rules: list[tuple[str, str]] = []
    if not text:
        return rules
    for line in text.splitlines():
        if not line.strip():
            continue
        if "=>" in line:
            old, new = line.split("=>", 1)
            old, new = old.strip(), new.strip()
        else:
            old, new = line.strip(), ""
        if old:
            rules.append((old, new))
    return rules


def apply_simple_rules(stem: str, rules_text: str | None) -> str:
    for old, new in parse_rules(rules_text):
        stem = re.sub(re.escape(old), lambda _m, n=new: n, stem, flags=re.I)
    return stem


def apply_regex_rules(stem: str, rules_text: str | None) -> str:
    for pattern, repl in parse_rules(rules_text):
        try:
            stem = re.sub(pattern, repl, stem)
        except re.error:
            continue
    return stem


def validate_regex_rules(text: str) -> str | None:
    """Return an error message when a pattern does not compile."""
    for pattern, _ in parse_rules(text):
        try:
            re.compile(pattern)
        except re.error as exc:
            return f"{pattern}: {exc}"
    return None


def build_final_name(new_name: str, extra: dict) -> str:
    """Apply remove/replace words, prefix and suffix to the stem, then sanitize."""
    stem, ext = split_ext(new_name)
    stem = apply_simple_rules(stem, extra.get("simple"))
    stem = apply_regex_rules(stem, extra.get("regex"))
    prefix = extra.get("prefix") or ""
    suffix = extra.get("suffix") or ""
    stem = f"{prefix}{stem}{suffix}"
    stem = re.sub(r"\s{2,}", " ", stem).strip() or "file"
    return sanitize_filename(f"{stem}.{ext}" if ext else stem)


def ext_list(text: str | None) -> list[str]:
    if not text:
        return []
    return [e.strip().lstrip(".").lower() for e in re.split(r"[\s,|]+", text) if e.strip().lstrip(".")]


def is_extension_allowed(filename: str, extra: dict) -> bool:
    _, ext = split_ext(filename)
    ext = ext.lower()
    included = ext_list(extra.get("included_ext"))
    excluded = ext_list(extra.get("excluded_ext"))
    if included and ext not in included:
        return False
    if excluded and ext in excluded:
        return False
    return True


# ----------------------------------------------------------------------------
# Value parsers used by the settings input prompts
# ----------------------------------------------------------------------------
_SIZE_RE = re.compile(r"^\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>b|kb|k|mb|m|gb|g|tb|t)?\s*$", re.I)
_UNIT_MULT = {"b": 1, "k": 1024, "kb": 1024, "m": 1024 ** 2, "mb": 1024 ** 2, "g": 1024 ** 3, "gb": 1024 ** 3,
              "t": 1024 ** 4, "tb": 1024 ** 4}


def parse_size(text: str) -> int | None:
    m = _SIZE_RE.match(text or "")
    if not m:
        return None
    unit = (m.group("unit") or "mb").lower()
    return int(float(m.group("num")) * _UNIT_MULT[unit])


_DUR_RE = re.compile(r"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>h|m|s)?", re.I)


def parse_duration(text: str) -> int | None:
    """'600' -> 600, '10m' -> 600, '1h30m' -> 5400, '01:30:00' -> 5400."""
    text = (text or "").strip().lower()
    if not text:
        return None
    if re.fullmatch(r"\d{1,2}(:\d{1,2}){1,2}", text):
        parts = [int(p) for p in text.split(":")]
        while len(parts) < 3:
            parts.insert(0, 0)
        h, m, s = parts
        return h * 3600 + m * 60 + s or None
    if not re.fullmatch(r"(\d+(\.\d+)?\s*[hms]?\s*)+", text):
        return None
    total = 0.0
    for m in _DUR_RE.finditer(text):
        num = float(m.group("num"))
        unit = (m.group("unit") or "s").lower()
        total += num * {"h": 3600, "m": 60, "s": 1}[unit]
    return int(total) or None


def parse_pages(text: str) -> list[int] | None:
    """'1,3,5-7' -> [1, 3, 5, 6, 7] (1-based)."""
    pages: set[int] = set()
    text = (text or "").replace(" ", "")
    if not text:
        return None
    for part in text.split(","):
        if not part:
            continue
        if re.fullmatch(r"\d+", part):
            if int(part) < 1:
                return None
            pages.add(int(part))
        elif re.fullmatch(r"\d+-\d+", part):
            a, b = (int(x) for x in part.split("-"))
            if a < 1 or b < a or b - a > 100_000:
                return None
            pages.update(range(a, b + 1))
        else:
            return None
    return sorted(pages) or None


def parse_track_list(text: str) -> list[str] | None:
    """'eng, hin' or '0,2' -> ['eng', 'hin']; language codes are 2-3 letters, indexes are digits."""
    items = [p.strip().lower() for p in re.split(r"[\s,|]+", text or "") if p.strip()]
    if not items:
        return None
    for item in items:
        if not (re.fullmatch(r"[a-z]{2,3}", item) or re.fullmatch(r"\d{1,2}", item)):
            return None
    return items
