"""Fonts for watermarks and burned subtitles, and Unicode-correct text rendering.

* Bot fonts: TTF/OTF files in FONTS_DIR (the owner fills it).
* User fonts: uploaded .ttf/.otf (validated with fontTools), kept on disk in FONT_CACHE_DIR/<user_id>/ and
  listed on the user document as {"id", "name", "file", "file_id", "sinhala"}.
* render_text_png(): transparent PNG of a text. Complex scripts (Sinhala, Tamil...) need shaping: Pillow with
  libraqm when available, otherwise libass through ffmpeg (HarfBuzz), otherwise plain Pillow.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from bot.config import config
from bot.services.capabilities import caps
from bot.utils import proc

log = logging.getLogger(__name__)

FONT_EXTS = {".ttf", ".otf"}
MAX_FONT_BYTES = 10 * 1024 * 1024
MAX_USER_FONTS = 20
PAGE_SIZE = 8
PREVIEW_TEXT = "සිංහල අකුරු · Sinhala · ABC abc 123"
SINHALA_PROBE = "සිංහලඅකුරු"  # every base glyph + vowel signs used by the preview
_WIN_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


class FontError(ValueError):
    pass


@dataclass
class FontInfo:
    ref: str  # "bot:<file name>" or "user:<id>"
    name: str  # family + style, shown to the user
    path: str
    sinhala: bool

    @property
    def is_user(self) -> bool:
        return self.ref.startswith("user:")


# ----------------------------------------------------------------------------
# inspection / validation
# ----------------------------------------------------------------------------
def inspect_font(path: str) -> tuple[str, str, bool]:
    """(family, full name, covers Sinhala). Raises FontError for anything that isn't a usable TTF/OTF."""
    from fontTools.ttLib import TTFont, TTLibError

    try:
        font = TTFont(path, lazy=True, fontNumber=0)
    except (TTLibError, OSError, ValueError, AssertionError, KeyError) as exc:
        raise FontError("This is not a valid TTF/OTF font.") from exc
    try:
        if "cmap" not in font or "name" not in font or not ("glyf" in font or "CFF " in font or "CFF2" in font):
            raise FontError("This font has no glyph outlines.")
        cmap = font.getBestCmap() or {}
        if not cmap:
            raise FontError("This font has no character map.")
        names = font["name"]
        family = (names.getDebugName(16) or names.getDebugName(1) or "").strip()
        full = (names.getDebugName(4) or family).strip()
        if not family:
            raise FontError("This font has no name.")
        sinhala = all(ord(ch) in cmap for ch in SINHALA_PROBE)
        return family, full, sinhala
    finally:
        font.close()


def covers(path: str, text: str) -> set[str]:
    """Characters of `text` the font has no glyph for (ignoring whitespace)."""
    from fontTools.ttLib import TTFont

    font = TTFont(path, lazy=True, fontNumber=0)
    try:
        cmap = font.getBestCmap() or {}
    finally:
        font.close()
    return {ch for ch in text if not ch.isspace() and ord(ch) not in cmap and ord(ch) > 0x2F
            and not 0x200B <= ord(ch) <= 0x200D}


def validate_upload(name: str, size: int, path: str) -> tuple[str, str, bool]:
    if Path(name).suffix.lower() not in FONT_EXTS:
        raise FontError("Send a .ttf or .otf font file.")
    if size > MAX_FONT_BYTES:
        raise FontError("Font files must be 10MB or smaller.")
    return inspect_font(path)


# ----------------------------------------------------------------------------
# catalogue
# ----------------------------------------------------------------------------
_bot_cache: tuple[float, list[FontInfo]] | None = None


def bot_fonts() -> list[FontInfo]:
    global _bot_cache
    folder = config.fonts_dir
    if not folder.is_dir():
        return []
    stamp = folder.stat().st_mtime
    if _bot_cache and _bot_cache[0] == stamp:
        return _bot_cache[1]
    out = []
    for path in sorted(folder.iterdir(), key=lambda p: p.name.lower()):
        if path.suffix.lower() not in FONT_EXTS or not path.is_file():
            continue
        try:
            _family, full, sinhala = inspect_font(str(path))
        except FontError:
            log.warning("Skipping invalid font %s", path.name)
            continue
        out.append(FontInfo(f"bot:{path.name}", full, str(path), sinhala))
    _bot_cache = (stamp, out)
    return out


def user_dir(user_id: int) -> Path:
    return config.font_cache_dir / str(int(user_id))


def user_fonts(user_doc: dict | None) -> list[FontInfo]:
    out = []
    for item in (user_doc or {}).get("fonts") or []:
        path = user_dir(int(user_doc["_id"])) / item["file"]
        out.append(FontInfo(f"user:{item['id']}", item["name"], str(path), bool(item.get("sinhala"))))
    return out


def system_default() -> FontInfo:
    if os.name == "nt":
        path = _WIN_FONTS / "arialbd.ttf"
        return FontInfo("sys:arialbd", "Arial Bold", str(path), False)
    path = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
    return FontInfo("sys:dejavu", "DejaVu Sans Bold", str(path), False)


def default_font() -> FontInfo:
    """First Sinhala-capable bot font, else the first bot font, else Arial Bold / DejaVu Sans Bold."""
    fonts = bot_fonts()
    for f in fonts:
        if f.sinhala:
            return f
    return fonts[0] if fonts else system_default()


def resolve(ref: str | None, user_doc: dict | None) -> FontInfo:
    """Font for a stored reference; falls back to the default when it no longer exists."""
    if ref:
        if ref.startswith("bot:"):
            for f in bot_fonts():
                if f.ref == ref:
                    return f
        elif ref.startswith("user:"):
            for f in user_fonts(user_doc):
                if f.ref == ref and os.path.exists(f.path):
                    return f
    return default_font()


async def ensure_local(bot, user_doc: dict | None) -> None:
    """Re-download user fonts whose cached file is missing (new server, cleaned volume) by Telegram file_id."""
    if not user_doc:
        return
    folder = user_dir(int(user_doc["_id"]))
    for item in user_doc.get("fonts") or []:
        path = folder / item["file"]
        if path.exists() or not item.get("file_id"):
            continue
        folder.mkdir(parents=True, exist_ok=True)
        try:
            await bot.download(item["file_id"], destination=str(path))
        except Exception as exc:  # noqa: BLE001
            log.warning("could not restore font %s: %s", item.get("name"), exc)


def font_id(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:10]


def store_user_font(user_id: int, src: str, original_name: str) -> tuple[str, str]:
    """Copy a validated font into the user's folder. Returns (id, stored file name)."""
    data = Path(src).read_bytes()
    fid = font_id(data)
    suffix = Path(original_name).suffix.lower()
    folder = user_dir(user_id)
    folder.mkdir(parents=True, exist_ok=True)
    name = f"{fid}{suffix}"
    shutil.copyfile(src, folder / name)
    return fid, name


def remove_user_font(user_id: int, file_name: str) -> None:
    path = user_dir(user_id) / os.path.basename(file_name)
    try:
        path.unlink()
    except FileNotFoundError:
        pass


def family_name(path: str) -> str:
    try:
        return inspect_font(path)[0]
    except FontError:
        return "Arial"


# ----------------------------------------------------------------------------
# rendering
# ----------------------------------------------------------------------------
_HEX = re.compile(r"^#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")


def parse_rgb(color: str) -> tuple[int, int, int]:
    from bot.services.editor.spec import COLOR_PRESETS

    color = COLOR_PRESETS.get(color.lower(), color)
    m = _HEX.match(color.strip())
    if not m:
        raise ValueError(f"bad colour {color}")
    v = m.group(1)
    return int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16)


@dataclass
class TextStyle:
    font: str  # font file path
    px: int  # font size in pixels
    color: str = "#FFFFFF"
    opacity: int = 100  # %
    outline: int = 2  # px, 0 = none
    shadow: bool = False
    box: bool = False


def _pillow_render(text: str, style: TextStyle, dst: str, raqm: bool) -> str:
    from PIL import Image, ImageDraw, ImageFont

    layout = ImageFont.Layout.RAQM if raqm else ImageFont.Layout.BASIC
    font = ImageFont.truetype(style.font, style.px, layout_engine=layout)
    pad = max(4, style.outline * 2 + (style.px // 8 if style.shadow else 0) + (style.px // 3 if style.box else 0))
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    left, top, right, bottom = probe.textbbox((0, 0), text, font=font, stroke_width=style.outline)
    w, h = right - left + pad * 2, bottom - top + pad * 2
    img = Image.new("RGBA", (max(1, w), max(1, h)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    r, g, b = parse_rgb(style.color)
    alpha = int(255 * max(0, min(100, style.opacity)) / 100)
    origin = (pad - left, pad - top)
    if style.box:
        draw.rectangle([0, 0, w - 1, h - 1], fill=(0, 0, 0, int(alpha * 0.55)))
    if style.shadow:
        off = max(2, style.px // 16)
        draw.text((origin[0] + off, origin[1] + off), text, font=font, fill=(0, 0, 0, int(alpha * 0.7)))
    draw.text(origin, text, font=font, fill=(r, g, b, alpha), stroke_width=style.outline,
              stroke_fill=(0, 0, 0, alpha))
    img.save(dst)
    return dst


def ass_escape(text: str) -> str:
    """Make user text literal inside an ASS dialogue line (no override tags, no line-break sequences)."""
    text = text.replace("\\", "\\⁠").replace("{", "\\{").replace("}", "\\}")
    return text.replace("\r\n", "\n").replace("\n", "\\N")


def _ass_colour(rgb: tuple[int, int, int], alpha: int = 0) -> str:
    r, g, b = rgb
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def _is_bold(path: str) -> bool:
    from fontTools.ttLib import TTFont

    try:
        font = TTFont(path, lazy=True, fontNumber=0)
        try:
            return int(font["OS/2"].usWeightClass) >= 600 if "OS/2" in font else False
        finally:
            font.close()
    except Exception:  # noqa: BLE001
        return False


ASS_STYLE_FORMAT = (
    "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
    "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
    "MarginR, MarginV, Encoding"
)


def ass_document(text: str, family: str, style: TextStyle, canvas: tuple[int, int], bold: bool = False) -> str:
    """One-line ASS script that draws `text` at the top-left of a canvas (used for shaped text rendering)."""
    w, h = canvas
    rgb = parse_rgb(style.color)
    border_style = 3 if style.box else 1
    outline = max(style.outline, max(4, style.px // 6)) if style.box else style.outline
    back = _ass_colour((0, 0, 0), 0x60)
    outline_colour = back if style.box else _ass_colour((0, 0, 0))
    shadow = max(2, style.px // 16) if style.shadow else 0
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {w}",
        f"PlayResY: {h}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        ASS_STYLE_FORMAT,
        f"Style: W,{family.replace(',', ' ')},{style.px},{_ass_colour(rgb)},{_ass_colour(rgb)},{outline_colour},"
        f"{back},{-1 if bold else 0},0,0,0,100,100,0,0,{border_style},{outline},{shadow},7,{outline + 6},10,"
        f"{outline + 6},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        f"Dialogue: 0,0:00:00.00,0:00:01.00,W,,0,0,0,,{ass_escape(text)}",
    ]
    return "\n".join(lines) + "\n"


def _pixels(img):
    """Pixel values (Pillow 13 deprecates getdata in favour of get_flattened_data)."""
    return img.get_flattened_data() if hasattr(img, "get_flattened_data") else img.getdata()


def _matte(black: str, white: str, dst: str, opacity: int) -> None:
    """Recover RGBA from renders on black and on white: alpha = 255 - (white - black), colour = black / alpha.

    libass draws onto opaque frames only, so the transparent PNG is reconstructed exactly from two renders.
    """
    from PIL import Image, ImageChops

    with Image.open(black) as bi, Image.open(white) as wi:
        b = bi.convert("RGB")
        w = wi.convert("RGB")
    alpha = ImageChops.invert(ImageChops.subtract(w, b).convert("L"))
    scale = max(0, min(100, opacity)) / 100
    out = []
    for (r, g, bl), a in zip(_pixels(b), _pixels(alpha), strict=True):
        if a:
            out.append((min(255, r * 255 // a), min(255, g * 255 // a), min(255, bl * 255 // a), int(a * scale)))
        else:
            out.append((0, 0, 0, 0))
    img = Image.new("RGBA", b.size)
    img.putdata(out)
    box = img.getchannel("A").getbbox()
    if box:
        left, top, right, bottom = box
        pad = 4
        img = img.crop((max(0, left - pad), max(0, top - pad), min(img.width, right + pad),
                        min(img.height, bottom + pad)))
    img.save(dst)


async def _libass_render(text: str, style: TextStyle, dst: str) -> str:
    from bot.services.video import FFMPEG

    work = Path(tempfile.mkdtemp(prefix="txt_", dir=str(Path(dst).parent)))
    try:
        (work / "fd").mkdir()
        shutil.copyfile(style.font, work / "fd" / ("f" + Path(style.font).suffix.lower()))
        family = family_name(style.font)
        lines = text.splitlines() or [text]
        longest = max(len(line) for line in lines)
        canvas = (min(7680, max(64, int(style.px * (longest * 1.1 + 2)))) // 2 * 2,
                  min(4320, max(32, int(style.px * 2.2 * len(lines) + style.px))) // 2 * 2)
        (work / "t.ass").write_text(ass_document(text, family, style, canvas, _is_bold(style.font)),
                                    encoding="utf-8")
        for bg in ("black", "white"):
            await proc.run([FFMPEG, "-hide_banner", "-nostdin", "-y", "-f", "lavfi", "-i",
                            f"color=c={bg}:s={canvas[0]}x{canvas[1]},format=rgb24",
                            "-vf", "ass=t.ass:fontsdir=fd:shaping=complex", "-frames:v", "1", "-update", "1",
                            f"{bg}.png"], cwd=str(work))
        await asyncio.to_thread(_matte, str(work / "black.png"), str(work / "white.png"), dst, style.opacity)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return dst


async def render_text_png(text: str, style: TextStyle, dst: str, backend: str | None = None) -> str:
    """Render `text` to a transparent PNG with correct shaping for complex scripts."""
    backend = backend or caps.text_backend
    if not os.path.exists(style.font):
        style = TextStyle(**{**style.__dict__, "font": default_font().path})
    if backend == "libass":
        try:
            return await _libass_render(text, style, dst)
        except (proc.ProcessError, OSError) as exc:
            log.warning("libass text rendering failed, using Pillow: %s", exc)
            backend = "basic"
    return await asyncio.to_thread(_pillow_render, text, style, dst, backend == "raqm")


def preview_text(path: str) -> str:
    """The sample line, with characters the font lacks replaced (the middle dot is often missing)."""
    missing = covers(path, PREVIEW_TEXT)
    return "".join("-" if ch in missing and ch == "·" else ch for ch in PREVIEW_TEXT)


async def render_preview(font: FontInfo, dst: str) -> str:
    """PNG card: font name on the first line, the Sinhala/Latin sample below."""
    from PIL import Image

    work = Path(dst).parent
    title = await render_text_png(font.name, TextStyle(font=default_font().path if not os.path.exists(font.path)
                                                       else font.path, px=40, color="#FFD54F", outline=0),
                                  str(work / f"pv_title_{os.getpid()}.png"))
    sample = await render_text_png(preview_text(font.path), TextStyle(font=font.path, px=64, color="#FFFFFF",
                                                                      outline=0), str(work / f"pv_body_{os.getpid()}.png"))

    def _compose() -> str:
        with Image.open(title) as t, Image.open(sample) as s:
            w = max(t.width, s.width) + 80
            h = t.height + s.height + 100
            card = Image.new("RGBA", (w, h), (24, 26, 33, 255))
            card.alpha_composite(t.convert("RGBA"), (40, 30))
            card.alpha_composite(s.convert("RGBA"), (40, 60 + t.height))
            card.convert("RGB").save(dst, "PNG")
        for p in (title, sample):
            try:
                os.remove(p)
            except OSError:
                pass
        return dst

    return await asyncio.to_thread(_compose)
