"""Font validation and Unicode (Sinhala) rendering.

tests/data/sinhala_ref.png is a known-good render of "සිංහල ලකුණ Test 123" (Noto Sans Sinhala Bold, 48px, checked by
eye: the anusvara, vowel signs and conjuncts are in place). The test renders the same text with whatever shaping
backend this machine has and compares the glyph masks; a font without Sinhala (tofu boxes) must not match.
"""
import asyncio
import os
import shutil
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFont

from bot.services import fonts
from bot.services.capabilities import caps, detect

DATA = Path(__file__).parent / "data"
NOTO = str(DATA / "NotoSansSinhala-Bold.ttf")
SAMPLE = "සිංහල ලකුණ Test 123"
HAS_FFMPEG = shutil.which("ffmpeg") is not None


def run(coro):
    return asyncio.run(coro)


def mask(path_or_img, size=(400, 48)) -> list[int]:
    img = Image.open(path_or_img) if isinstance(path_or_img, (str, Path)) else path_or_img
    alpha = img.convert("RGBA").getchannel("A")
    box = alpha.getbbox()
    alpha = alpha.crop(box).resize(size)
    data = alpha.get_flattened_data() if hasattr(alpha, "get_flattened_data") else alpha.getdata()
    return [1 if v > 110 else 0 for v in data]


def iou(a: list[int], b: list[int]) -> float:
    inter = sum(1 for x, y in zip(a, b, strict=True) if x and y)
    union = sum(1 for x, y in zip(a, b, strict=True) if x or y)
    return inter / union if union else 0.0


def test_inspect_and_validate(tmp_path):
    family, full, sinhala = fonts.inspect_font(NOTO)
    assert (family, full, sinhala) == ("Noto Sans Sinhala", "Noto Sans Sinhala Bold", True)
    bad = tmp_path / "fake.ttf"
    bad.write_bytes(b"not a font at all" * 100)
    with pytest.raises(fonts.FontError, match="not a valid"):
        fonts.validate_upload("fake.ttf", bad.stat().st_size, str(bad))
    with pytest.raises(fonts.FontError, match=".ttf or .otf"):
        fonts.validate_upload("font.woff2", 10, NOTO)
    with pytest.raises(fonts.FontError, match="10MB"):
        fonts.validate_upload("big.ttf", 11 * 1024 * 1024, NOTO)
    assert fonts.covers(NOTO, "සිංහල · A") == {"·"}
    assert fonts.preview_text(NOTO) == "සිංහල අකුරු - Sinhala - ABC abc 123"


def test_bot_fonts_and_default(monkeypatch, tmp_path):
    from bot.config import config

    shutil.copy(NOTO, tmp_path / "NotoSansSinhala-Bold.ttf")
    (tmp_path / "broken.ttf").write_bytes(b"x" * 50)
    monkeypatch.setattr(config, "fonts_dir", tmp_path)
    monkeypatch.setattr(fonts, "_bot_cache", None)
    found = fonts.bot_fonts()
    assert [f.ref for f in found] == ["bot:NotoSansSinhala-Bold.ttf"] and found[0].sinhala
    assert fonts.default_font().ref == "bot:NotoSansSinhala-Bold.ttf"
    user_doc = {"_id": 5, "fonts": [{"id": "abc", "name": "Mine", "file": "abc.ttf"}]}
    assert fonts.resolve("user:abc", user_doc).ref == "bot:NotoSansSinhala-Bold.ttf"  # file missing -> default
    monkeypatch.setattr(config, "font_cache_dir", tmp_path / "cache")
    (tmp_path / "cache" / "5").mkdir(parents=True)
    shutil.copy(NOTO, tmp_path / "cache" / "5" / "abc.ttf")
    assert fonts.resolve("user:abc", user_doc).name == "Mine"


def test_ass_escape_blocks_override_tags():
    # "{" and "}" are escaped, a backslash gets a word joiner after it so "\b1" is no longer a tag, "\n" -> "\N"
    assert fonts.ass_escape("a{\\b1}b\nc") == "a\\{\\⁠b1\\}b\\Nc"
    doc = fonts.ass_document("x", "Noto Sans Sinhala", fonts.TextStyle(font=NOTO, px=40, color="#FFD400"), (400, 100))
    assert "Style: W,Noto Sans Sinhala,40,&H0000D4FF" in doc


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_sinhala_renders_like_reference_not_tofu(tmp_path):
    run(detect(test_hw=False))
    if caps.text_backend == "basic":
        pytest.skip("no shaping backend (libraqm or libass) on this machine")
    out = tmp_path / "render.png"
    style = fonts.TextStyle(font=NOTO, px=48, color="#FFFFFF", opacity=100, outline=0)
    run(fonts.render_text_png(SAMPLE, style, str(out)))
    rendered = mask(out)
    reference = mask(DATA / "sinhala_ref.png")
    # the reference is a libass render (IoU 1.0 there); Pillow + libraqm shapes the same glyphs with slightly heavier
    # strokes (~0.74), while unshaped boxes score ~0.19
    assert iou(rendered, reference) > 0.65

    # negative control: a font without Sinhala glyphs draws boxes (tofu)
    tofu_font = ImageFont.load_default(size=48)
    img = Image.new("RGBA", (900, 120), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((10, 10), SAMPLE, font=tofu_font, fill=(255, 255, 255, 255))
    assert iou(mask(img), reference) < iou(rendered, reference) - 0.2


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_shaping_reorders_vowel_signs(tmp_path):
    """'කෙ' is stored as ක + ෙ but drawn with the kombuva first; unshaped rendering gets this wrong."""
    run(detect(test_hw=False))
    if caps.text_backend == "basic":
        pytest.skip("no shaping backend")
    text = "කෙටි ශ්‍රී"
    shaped = tmp_path / "shaped.png"
    run(fonts.render_text_png(text, fonts.TextStyle(font=NOTO, px=48, outline=0), str(shaped)))
    plain = Image.new("RGBA", (600, 120), (0, 0, 0, 0))
    ImageDraw.Draw(plain).text((10, 10), text, fill=(255, 255, 255, 255),
                               font=ImageFont.truetype(NOTO, 48, layout_engine=ImageFont.Layout.BASIC))
    assert iou(mask(shaped), mask(plain)) < 0.8


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_preview_card(tmp_path):
    dst = tmp_path / "p.png"
    run(fonts.render_preview(fonts.FontInfo("bot:x", "Noto Sans Sinhala Bold", NOTO, True), str(dst)))
    with Image.open(dst) as im:
        assert im.width > 400 and im.height > 80
    assert not [p for p in os.listdir(tmp_path) if p.startswith("pv_")]
