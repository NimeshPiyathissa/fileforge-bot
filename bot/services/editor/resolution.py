"""Resolution: scale the short side to 2160/1440/1080/720/480/360/240 keeping the aspect ratio."""
from __future__ import annotations

from bot.services.editor.graph import even


def is_upscale(w: int, h: int, target: int) -> bool:
    return target > min(w, h) if w and h else False


def scale(w: int, h: int, target: int, allow_upscale: bool) -> tuple[str | None, int, int]:
    """(filter or None when nothing to do, new width, new height)."""
    if not w or not h:
        return f"scale=-2:{target}", 0, target
    short = min(w, h)
    if target == short or (target > short and not allow_upscale):
        return None, w, h
    if w >= h:
        nw, nh = even(w * target / h), target
        return f"scale=-2:{target}:flags=lanczos", nw, nh
    nw, nh = target, even(h * target / w)
    return f"scale={target}:-2:flags=lanczos", nw, nh
