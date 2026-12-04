"""Text and logo watermarks as PNG overlays (the text PNG is rendered with correct Unicode shaping first)."""
from __future__ import annotations

from bot.services.editor.graph import Graph
from bot.services.editor.spec import ff_time

# overlay x/y for the 9-grid (W/H = video, w/h = overlay, m = margin)
GRID = {
    "tl": ("{m}", "{m}"), "t": ("(W-w)/2", "{m}"), "tr": ("W-w-{m}", "{m}"),
    "l": ("{m}", "(H-h)/2"), "c": ("(W-w)/2", "(H-h)/2"), "r": ("W-w-{m}", "(H-h)/2"),
    "bl": ("{m}", "H-h-{m}"), "b": ("(W-w)/2", "H-h-{m}"), "br": ("W-w-{m}", "H-h-{m}"),
}
MOVE_SPEED = 120  # px per second for the bouncing / scrolling modes


def position(pos: str, margin: int, xy: list | tuple | None = None) -> tuple[str, str]:
    if pos == "xy" and xy:
        return str(int(xy[0])), str(int(xy[1]))
    x, y = GRID.get(pos, GRID["br"])
    return x.format(m=int(margin)), y.format(m=int(margin))


def motion_xy(motion: str, pos: str, margin: int, xy, every: float) -> tuple[str, str]:
    if motion == "move":  # diagonal bounce inside the frame
        return (f"abs(mod(t*{MOVE_SPEED},2*(W-w))-(W-w))", f"abs(mod(t*{MOVE_SPEED * 0.7:g},2*(H-h))-(H-h))")
    if motion == "scroll":  # right-to-left ticker on the chosen row
        _, y = position(pos, margin, xy)
        return f"W-mod(t*{MOVE_SPEED},W+w)", y
    if motion == "random":  # jumps to a pseudo-random spot every N seconds (deterministic per interval)
        n = ff_time(max(1.0, float(every)))
        return (f"(W-w)*abs(sin(floor(t/{n})*12.9898+1.7))", f"(H-h)*abs(sin(floor(t/{n})*78.233+0.3))")
    return position(pos, margin, xy)


def _enable(window) -> str:
    if not window:
        return ""
    s, e = window
    return f":enable='between(t,{ff_time(s)},{ff_time(e)})'"


def text_px(p: dict, frame_h: int) -> int:
    """Font size in pixels: size % of the (output) video height."""
    return max(8, int(round(frame_h * float(p["size"]) / 100)))


def overlay_text(g: Graph, png_index: int, p: dict) -> None:
    """The PNG already carries colour/opacity/outline; only placement happens here."""
    x, y = motion_xy(p["motion"], p["pos"], p["margin"], p.get("xy"), p.get("every") or 5)
    new = g.label("v")
    g.chain(f"[{g.v}][{png_index}:v]overlay=x='{x}':y='{y}'{_enable(p.get('window'))}[{new}]")
    g.v = new


def overlay_logo(g: Graph, png_index: int, p: dict) -> None:
    width = max(8, int(round(g.w * float(p["size"]) / 100)))
    opacity = max(0.05, min(1.0, float(p["opacity"]) / 100))
    logo = g.label("v")
    g.chain(f"[{png_index}:v]scale={width}:-1,format=rgba,colorchannelmixer=aa={opacity:g}[{logo}]")
    x, y = position(p["pos"], p["margin"], p.get("xy"))
    new = g.label("v")
    g.chain(f"[{g.v}][{logo}]overlay=x='{x}':y='{y}'{_enable(p.get('window'))}[{new}]")
    g.v = new
