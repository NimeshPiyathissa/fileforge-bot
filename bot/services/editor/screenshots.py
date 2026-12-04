"""Screenshots: N evenly spaced, at timestamps, or every N seconds; sent as an album or one contact sheet."""
from __future__ import annotations

import math
import os

from bot.services.editor.spec import ff_time, fmt_time

MAX_SHOTS = 40


def timestamps(p: dict, duration: float) -> list[float]:
    if duration <= 0:
        return []
    if p["mode"] == "at":
        points = [t for t in (p.get("at") or []) if 0 <= t < duration]
    elif p["mode"] == "every":
        step = max(1.0, float(p["every"]))
        points = [step * i for i in range(1, int(duration // step) + 1) if step * i < duration]
    else:
        count = max(1, int(p["count"]))
        points = [duration * (i + 0.5) / count for i in range(count)]
    return [round(t, 3) for t in points[:MAX_SHOTS]]


def shot_args(src: str, t: float, dst: str) -> list[str]:
    return ["-ss", ff_time(t), "-i", src, "-frames:v", "1", "-q:v", "3", dst]


def make_grid(paths: list[str], times: list[float], dst: str, title: str) -> str:
    """Contact sheet: thumbnails in a grid with their timestamps."""
    from PIL import Image, ImageDraw, ImageFont

    images = [Image.open(p).convert("RGB") for p in paths]
    try:
        cols = 3 if len(images) > 4 else 2 if len(images) > 1 else 1
        rows = math.ceil(len(images) / cols)
        tw = 480
        th = int(tw * images[0].height / max(1, images[0].width))
        gap, header = 8, 56
        sheet = Image.new("RGB", (cols * tw + (cols + 1) * gap, header + rows * (th + gap) + gap), (18, 18, 22))
        draw = ImageDraw.Draw(sheet)
        try:
            font = ImageFont.truetype(_font(), 22)
            small = ImageFont.truetype(_font(), 18)
        except OSError:
            font = small = ImageFont.load_default()
        draw.text((gap * 2, 16), title[:90], fill=(240, 240, 240), font=font)
        for i, (img, t) in enumerate(zip(images, times, strict=True)):
            r, c = divmod(i, cols)
            x, y = gap + c * (tw + gap), header + r * (th + gap)
            sheet.paste(img.resize((tw, th)), (x, y))
            label = fmt_time(t)
            box = draw.textbbox((0, 0), label, font=small)
            draw.rectangle([x + tw - (box[2] - box[0]) - 14, y + th - 30, x + tw - 2, y + th - 2], fill=(0, 0, 0))
            draw.text((x + tw - (box[2] - box[0]) - 8, y + th - 28), label, fill=(255, 255, 255), font=small)
        sheet.save(dst, quality=88)
    finally:
        for img in images:
            img.close()
    return dst


def _font() -> str:
    from bot.services.fonts import system_default

    path = system_default().path
    return path if os.path.exists(path) else "DejaVuSans.ttf"
