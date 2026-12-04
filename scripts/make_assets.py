"""Build the README assets: assets/banner.png (1280x640 social preview) and assets/fileforge-preview.gif.

    python scripts/make_assets.py --fonts <folder with Inter-*.ttf> [--video assets/fileforge-promo.mp4]

Inter (SIL OFL) is not bundled: download it from https://github.com/rsms/inter/releases.
© Nimesh Piyathissa
"""
from __future__ import annotations

import argparse
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
W, H = 1280, 640
NAVY = (11, 14, 34)
VIOLET = (109, 74, 232)
VIOLET_LIGHT = (139, 108, 255)
CYAN = (60, 200, 240)
TEXT = (236, 239, 255)
MUTED = (160, 168, 208)

# strongest scenes of the promo (start, length in seconds): logo, 20 tools, download card, social, bulk 6/6
GIF_SCENES = [(2.2, 1.6), (12.6, 1.6), (18.6, 1.6), (25.4, 1.6), (30.6, 1.6)]


def font(folder: Path, weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(folder / f"Inter-{weight}.ttf"), size)


def glow(size: tuple[int, int], center: tuple[float, float], radius: float, color: tuple[int, int, int],
         strength: float) -> Image.Image:
    """Soft radial light, like the gradients in the promo video."""
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    steps = 60
    for i in range(steps, 0, -1):
        r = radius * i / steps
        a = int(255 * strength * (1 - i / steps) ** 1.6)
        d.ellipse([center[0] - r, center[1] - r, center[0] + r, center[1] + r], fill=(*color, a))
    return layer.filter(ImageFilter.GaussianBlur(radius / 6))


def logo(size: int) -> Image.Image:
    """The FileForge mark: violet rounded square, white page with a folded corner, lightning bolt."""
    s = 4  # supersampling
    big = size * s
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, big - 1, big - 1], radius=int(big * 0.22), fill=VIOLET_LIGHT)
    inset = int(big * 0.025)
    d.rounded_rectangle([inset, inset, big - 1 - inset, big - 1 - inset], radius=int(big * 0.2), fill=VIOLET)
    # page
    x0, y0, x1, y1 = big * 0.26, big * 0.2, big * 0.74, big * 0.8
    fold = big * 0.16
    d.polygon([(x0, y0), (x1 - fold, y0), (x1, y0 + fold), (x1, y1), (x0, y1)], fill=(238, 240, 255))
    d.polygon([(x1 - fold, y0), (x1, y0 + fold), (x1 - fold, y0 + fold)], fill=(196, 200, 240))
    # bolt
    cx, cy = big * 0.5, big * 0.52
    u = big * 0.012
    bolt = [(cx + 3 * u, cy - 15 * u), (cx - 9 * u, cy + 2 * u), (cx - 1 * u, cy + 2 * u),
            (cx - 4 * u, cy + 15 * u), (cx + 9 * u, cy - 3 * u), (cx + 1 * u, cy - 3 * u)]
    d.polygon(bolt, fill=VIOLET)
    return img.resize((size, size), Image.LANCZOS)


def pill(d: ImageDraw.ImageDraw, x: int, y: int, text: str, f: ImageFont.FreeTypeFont) -> int:
    pad_x, h = 22, 46
    w = int(d.textlength(text, font=f)) + pad_x * 2
    d.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=(27, 33, 80), outline=(52, 62, 120), width=2)
    d.text((x + w / 2, y + h / 2 + 1), text, font=f, fill=CYAN, anchor="mm")
    return w


def banner(fonts: Path, out: Path) -> None:
    img = Image.new("RGBA", (W, H), (*NAVY, 255))
    img.alpha_composite(glow((W, H), (120, 40), 620, (70, 52, 190), 0.75))
    img.alpha_composite(glow((W, H), (1230, 640), 560, (30, 100, 190), 0.8))
    img.alpha_composite(glow((W, H), (640, 330), 380, (60, 50, 150), 0.18))
    # faint dot grid
    d = ImageDraw.Draw(img)
    for gx in range(20, W, 40):
        for gy in range(20, H, 40):
            d.point((gx, gy), fill=(255, 255, 255, 18))

    mark = logo(132)
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle([574, 82, 706, 214], radius=30, fill=(109, 74, 232, 140))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(26)))
    img.alpha_composite(mark, (574, 72))

    d = ImageDraw.Draw(img)
    d.text((W / 2, 300), "FileForge", font=font(fonts, "ExtraBold", 112), fill=TEXT, anchor="mm")
    d.text((W / 2, 392), "Rename · Edit · Download — a free Telegram bot", font=font(fonts, "Medium", 34),
           fill=MUTED, anchor="mm")
    pf = font(fonts, "SemiBold", 22)
    labels = ["100% Free", "Up to 4 GB", "20 video tools", "Sinhala ready"]
    gap = 16
    widths = [int(d.textlength(t, font=pf)) + 44 for t in labels]
    x = int(W / 2 - (sum(widths) + gap * (len(labels) - 1)) / 2)
    for t in labels:
        x += pill(d, x, 452, t, pf) + gap
    d.text((W / 2, 590), "© Nimesh Piyathissa", font=font(fonts, "Regular", 18), fill=(110, 118, 160),
           anchor="mm")
    out.parent.mkdir(parents=True, exist_ok=True)
    img.convert("RGB").save(out, optimize=True)


def gif(video: Path, out: Path, width: int = 960, fps: int = 12) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise SystemExit("ffmpeg is required for the GIF")
    parts = []
    for i, (start, length) in enumerate(GIF_SCENES):
        parts.append(f"[0:v]trim=start={start}:duration={length},setpts=PTS-STARTPTS,fps={fps},"
                     f"scale={width}:-2:flags=lanczos[s{i}]")
    joined = "".join(f"[s{i}]" for i in range(len(GIF_SCENES)))
    graph = (";".join(parts) + f";{joined}concat=n={len(GIF_SCENES)}:v=1:a=0,split[a][b];"
             "[a]palettegen=max_colors=128:stats_mode=diff[p];"
             "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle")
    with tempfile.TemporaryDirectory() as tmp:
        tmp_out = os.path.join(tmp, "preview.gif")
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(video), "-filter_complex", graph, "-loop", "0",
                        tmp_out], check=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(tmp_out, out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fonts", type=Path, required=True, help="folder containing Inter-*.ttf")
    ap.add_argument("--video", type=Path, default=ROOT / "assets" / "fileforge-promo.mp4")
    args = ap.parse_args()
    banner(args.fonts, ROOT / "assets" / "banner.png")
    gif(args.video, ROOT / "assets" / "fileforge-preview.gif")
    for name in ("banner.png", "fileforge-preview.gif"):
        p = ROOT / "assets" / name
        print(f"{p.relative_to(ROOT)}: {p.stat().st_size / 1024 / 1024:.2f} MB")
    total = sum(length for _s, length in GIF_SCENES)
    print(f"GIF length: {total:.1f}s ({math.ceil(total * 12)} frames)")


if __name__ == "__main__":
    main()
