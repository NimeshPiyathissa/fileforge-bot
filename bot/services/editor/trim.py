"""Trim / Cut: keep a range, remove a range, or keep several ranges (joined)."""
from __future__ import annotations

from bot.services.editor.graph import Graph
from bot.services.editor.spec import complement, ff_time


def kept_ranges(p: dict, duration: float) -> list[tuple[float, float]]:
    ranges = [(float(s), min(float(e), duration) if duration else float(e)) for s, e in (p.get("ranges") or [])]
    if p["mode"] == "remove":
        return complement(ranges, duration)
    if p["mode"] == "keep":
        return ranges[:1]
    return ranges


def kept_duration(ranges: list[tuple[float, float]]) -> float:
    return sum(e - s for s, e in ranges)


def input_seek(ranges: list[tuple[float, float]]) -> list[str]:
    """Input options for a single kept range (fast seek; accurate when the video is re-encoded)."""
    s, e = ranges[0]
    return ["-ss", ff_time(s), "-t", ff_time(e - s)]


def trim_video(s: float, e: float) -> str:
    return f"trim=start={ff_time(s)}:end={ff_time(e)},setpts=PTS-STARTPTS"


def trim_audio(s: float, e: float) -> str:
    return f"atrim=start={ff_time(s)}:end={ff_time(e)},asetpts=PTS-STARTPTS"


def segment_copy_args(src: str, s: float, e: float, dst: str) -> list[str]:
    """Fast (keyframe) copy of one range; used for 'keep multiple / remove' without re-encoding."""
    return ["-ss", ff_time(s), "-i", src, "-t", ff_time(e - s), "-map", "0:v?", "-map", "0:a?", "-c", "copy",
            "-avoid_negative_ts", "make_zero", dst]


def join_ranges(g: Graph, ranges: list[tuple[float, float]]) -> None:
    """Keep several ranges of the current streams and join them (split -> trim/atrim -> concat).

    select/aselect is not used: aselect lets every audio frame through on some ffmpeg builds (8.0), which
    desynchronises audio from video.
    """
    n = len(ranges)
    has_v = g.v is not None
    v_src = [g.label("v") for _ in range(n)] if has_v else []
    if has_v:
        g.chain(f"[{g.v}]split={n}" + "".join(f"[{x}]" for x in v_src))
    a_src: list[list[str]] = []
    for lab in g.a:
        outs = [g.label("a") for _ in range(n)]
        g.chain(f"[{lab}]asplit={n}" + "".join(f"[{x}]" for x in outs))
        a_src.append(outs)
    pieces = []
    for i, (s, e) in enumerate(ranges):
        seg = ""
        if has_v:
            v = g.label("v")
            g.chain(f"[{v_src[i]}]{trim_video(s, e)}[{v}]")
            seg += f"[{v}]"
        for track in a_src:
            a = g.label("a")
            g.chain(f"[{track[i]}]{trim_audio(s, e)}[{a}]")
            seg += f"[{a}]"
        pieces.append(seg)
    v_out = g.label("v") if has_v else None
    a_out = [g.label("a") for _ in g.a]
    outs = (f"[{v_out}]" if v_out else "") + "".join(f"[{a}]" for a in a_out)
    g.chain(f"{''.join(pieces)}concat=n={n}:v={1 if has_v else 0}:a={len(a_out)}{outs}")
    g.v = v_out
    g.a = a_out
    g.duration = kept_duration(ranges)
