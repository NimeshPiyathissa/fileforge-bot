"""GIF Maker (palettegen/paletteuse) and Video -> Telegram video sticker (WEBM, VP9, 512px, max 3s)."""
from __future__ import annotations

from bot.services.editor.spec import ff_time

DEFAULT_SECONDS = 5.0
STICKER_MAX_SECONDS = 3.0
STICKER_MAX_BYTES = 256 * 1024


def gif_args(src: str, dst: str, p: dict, duration: float) -> list[str]:
    start, end = (p["range"] if p.get("range") else (0.0, min(DEFAULT_SECONDS, duration or DEFAULT_SECONDS)))
    graph = (f"fps={int(p['fps'])},scale={int(p['width'])}:-2:flags=lanczos,split[s0][s1];"
             "[s0]palettegen=stats_mode=diff[p];[s1][p]paletteuse=dither=bayer:bayer_scale=5")
    return ["-ss", ff_time(start), "-t", ff_time(end - start), "-i", src, "-filter_complex", graph,
            "-loop", "0", "-an", dst]


def sticker_args(src: str, dst: str, p: dict, kbps: int) -> list[str]:
    start = p["range"][0] if p.get("range") else 0.0
    length = min(STICKER_MAX_SECONDS, (p["range"][1] - start) if p.get("range") else STICKER_MAX_SECONDS)
    scale = "scale='if(gte(iw,ih),512,-2)':'if(gte(iw,ih),-2,512)':flags=lanczos"
    return ["-ss", ff_time(start), "-t", ff_time(length), "-i", src, "-vf", f"{scale},fps=30",
            "-c:v", "libvpx-vp9", "-b:v", f"{kbps}k", "-maxrate", f"{kbps}k", "-bufsize", f"{kbps}k",
            "-pix_fmt", "yuva420p", "-an", "-deadline", "good", "-cpu-used", "4", dst]
