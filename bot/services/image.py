"""Pillow helpers: Telegram thumbnails and image watermarks."""
from __future__ import annotations

import asyncio
import os

from bot.services.video import FONT_PATH

_POS = ("top_left", "top_right", "bottom_left", "bottom_right", "center")
_SIZE_RATIO = {"small": 0.10, "medium": 0.16, "large": 0.25}


def _thumb_sync(src: str, dst: str) -> str:
    from PIL import Image

    with Image.open(src) as im:
        im = im.convert("RGB")
        im.thumbnail((320, 320))
        quality = 90
        while True:
            im.save(dst, "JPEG", quality=quality)
            if os.path.getsize(dst) <= 200 * 1024 or quality <= 40:
                break
            quality -= 10
    return dst


async def make_tg_thumb(src: str, dst: str) -> str:
    """Telegram thumbnails must be JPEG, <= 320px and <= 200KB."""
    return await asyncio.to_thread(_thumb_sync, src, dst)


def _place(base_w: int, base_h: int, w: int, h: int, position: str, margin: int = 20) -> tuple[int, int]:
    return {
        "top_left": (margin, margin),
        "top_right": (base_w - w - margin, margin),
        "bottom_left": (margin, base_h - h - margin),
        "bottom_right": (base_w - w - margin, base_h - h - margin),
        "center": ((base_w - w) // 2, (base_h - h) // 2),
    }.get(position, (base_w - w - margin, base_h - h - margin))


def _watermark_sync(src: str, dst: str, wm: dict, image_path: str | None) -> str:
    from PIL import Image, ImageDraw, ImageFont

    opacity = int(255 * max(0.05, min(1.0, wm["opacity"] / 100)))
    with Image.open(src) as base_img:
        fmt = base_img.format or "PNG"
        base = base_img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    if wm["type"] == "image" and image_path:
        with Image.open(image_path) as mark_img:
            mark = mark_img.convert("RGBA")
        width = max(16, int(base.width * _SIZE_RATIO.get(wm["size"], 0.16)))
        mark = mark.resize((width, max(1, int(mark.height * width / mark.width))))
        alpha = mark.getchannel("A").point(lambda a: a * opacity // 255)
        mark.putalpha(alpha)
        layer.paste(mark, _place(base.width, base.height, mark.width, mark.height, wm["position"]), mark)
    elif wm.get("text"):
        div = {"small": 30, "medium": 20, "large": 12}.get(wm["size"], 20)
        size = max(12, base.height // div)
        try:
            font = ImageFont.truetype(FONT_PATH, size)
        except OSError:
            font = ImageFont.load_default(size=size)
        draw = ImageDraw.Draw(layer)
        box = draw.textbbox((0, 0), wm["text"], font=font, stroke_width=2)
        w, h = box[2] - box[0], box[3] - box[1]
        xy = _place(base.width, base.height, w, h, wm["position"])
        draw.text(xy, wm["text"], font=font, fill=(255, 255, 255, opacity),
                  stroke_width=2, stroke_fill=(0, 0, 0, opacity))
    else:
        return src
    out = Image.alpha_composite(base, layer)
    if fmt.upper() in {"JPEG", "JPG"}:
        out = out.convert("RGB")
    out.save(dst, fmt)
    return dst


async def watermark_image(src: str, dst: str, wm: dict, image_path: str | None) -> str:
    return await asyncio.to_thread(_watermark_sync, src, dst, wm, image_path)
