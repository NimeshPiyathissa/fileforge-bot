"""Intro / Outro: join the user's saved clips before/after the video, normalised to the main video."""
from __future__ import annotations

from bot.services.editor.graph import Graph, even
from bot.services.editor.merge import AUDIO_FMT, normalize_video
from bot.services.video import MediaInfo


def join(g: Graph, intro: tuple[int, MediaInfo] | None, outro: tuple[int, MediaInfo] | None) -> float:
    """Concat [intro] + current stream + [outro]; returns the added duration."""
    if not intro and not outro:
        return 0.0
    w, h, fps = even(g.w), even(g.h), g.fps
    main_v = g.label("v")
    g.chain(f"[{g.v}]scale={w}:{h},setsar=1,fps={fps:g},format=yuv420p[{main_v}]")
    main_a = g.label("a")
    if g.a:
        g.chain(f"[{g.a[0]}]{AUDIO_FMT}[{main_a}]")
    else:
        g.chain(f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.1, g.duration):.3f}[{main_a}]")
    pieces: list[str] = []
    added = 0.0

    def clip(idx: int, info: MediaInfo) -> str:
        v, a = g.label("v"), g.label("a")
        g.chain(f"[{idx}:v:0]{normalize_video(w, h, fps)}[{v}]")
        if info.audio:
            g.chain(f"[{idx}:a:0]{AUDIO_FMT}[{a}]")
        else:
            g.chain(f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.1, info.duration):.3f}[{a}]")
        return f"[{v}][{a}]"

    if intro:
        pieces.append(clip(*intro))
        added += intro[1].duration
    pieces.append(f"[{main_v}][{main_a}]")
    if outro:
        pieces.append(clip(*outro))
        added += outro[1].duration
    vo, ao = g.label("v"), g.label("a")
    g.chain(f"{''.join(pieces)}concat=n={len(pieces)}:v=1:a=1[{vo}][{ao}]")
    g.v, g.a = vo, [ao]
    g.duration += added
    return added
