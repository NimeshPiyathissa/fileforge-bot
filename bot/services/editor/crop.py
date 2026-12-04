"""Crop / Aspect: 16:9, 9:16, 1:1, 4:5 by centre crop, blurred background or black bars; custom w:h:x:y."""
from __future__ import annotations

from bot.services.editor.graph import Graph, even


def ratio(aspect: str) -> float:
    a, b = aspect.split(":")
    return int(a) / int(b)


def canvas(w: int, h: int, aspect: str) -> tuple[int, int]:
    """Output size for fit modes: the long side of the source becomes the long side of the canvas."""
    r = ratio(aspect)
    long_side = max(w, h)
    if r >= 1:
        return even(long_side), even(long_side / r)
    return even(long_side * r), even(long_side)


def crop_centre(w: int, h: int, aspect: str) -> tuple[str, int, int]:
    r = ratio(aspect)
    if w / h > r:
        cw, ch = even(h * r), even(h)
    else:
        cw, ch = even(w), even(w / r)
    return f"crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2", cw, ch


def apply(g: Graph, p: dict) -> None:
    if p.get("custom"):
        cw, ch, x, y = p["custom"]
        g.vf(f"crop={cw}:{ch}:{x}:{y}")
        g.w, g.h = cw, ch
        return
    if p["mode"] == "crop":
        flt, cw, ch = crop_centre(g.w, g.h, p["aspect"])
        g.vf(flt)
        g.w, g.h = cw, ch
        return
    cw, ch = canvas(g.w, g.h, p["aspect"])
    fit = f"scale={cw}:{ch}:force_original_aspect_ratio=decrease"
    if p["mode"] == "bars":
        g.vf(fit, f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1")
        g.w, g.h = cw, ch
        return
    # blurred background: the frame scaled to cover the canvas and blurred, the sharp frame fitted on top
    bg, fg, out_bg, out = g.label("v"), g.label("v"), g.label("v"), g.label("v")
    g.chain(f"[{g.v}]split=2[{bg}][{fg}]")
    g.chain(f"[{bg}]scale={cw}:{ch}:force_original_aspect_ratio=increase,crop={cw}:{ch},boxblur=20:2[{out_bg}]")
    fitted = g.label("v")
    g.chain(f"[{fg}]{fit}[{fitted}]")
    g.chain(f"[{out_bg}][{fitted}]overlay=(W-w)/2:(H-h)/2,setsar=1[{out}]")
    g.v = out
    g.w, g.h = cw, ch
