"""Merge Videos (concat), Merge Video + Audio (replace / mix)."""
from __future__ import annotations

from pathlib import Path

from bot.services.editor.graph import Graph, acodecs_of, even, fps_of, vcodec_of
from bot.services.video import MediaInfo

AUDIO_FMT = "aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo"


def _audio_sig(info: MediaInfo) -> tuple:
    if not info.audio:
        return ()
    a = info.audio[0]
    return a.get("codec_name"), str(a.get("sample_rate")), a.get("channels")


def compatible(infos: list[MediaInfo]) -> bool:
    """True when the concat demuxer can join the files with -c copy."""
    if not infos or any(not i.video for i in infos):
        return False
    first = infos[0]
    for info in infos[1:]:
        if (vcodec_of(info), info.width, info.height) != (vcodec_of(first), first.width, first.height):
            return False
        if abs(fps_of(info) - fps_of(first)) > 0.01:
            return False
        if (info.video[0].get("pix_fmt") != first.video[0].get("pix_fmt")
                or len(info.audio) != len(first.audio) or _audio_sig(info) != _audio_sig(first)):
            return False
        if acodecs_of(info) != acodecs_of(first):
            return False
    return True


def concat_list(paths: list[str]) -> str:
    """Body of a concat-demuxer list file (paths relative to the list file's folder or absolute)."""
    lines = []
    for p in paths:
        safe = p.replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{safe}'")
    return "\n".join(lines) + "\n"


def concat_copy_args(list_file: str, dst: str) -> list[str]:
    return ["-f", "concat", "-safe", "0", "-i", list_file, "-map", "0:v?", "-map", "0:a?", "-c", "copy", dst]


def normalize_video(w: int, h: int, fps: float) -> str:
    return (f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
            f"fps={fps:g},format=yuv420p")


def concat_inputs(g: Graph, sources: list[tuple[int, MediaInfo]], w: int, h: int, fps: float) -> None:
    """Normalise every (input index, info) to w x h @ fps, 48k stereo, then concat. Sets g.v / g.a."""
    pairs = []
    for idx, info in sources:
        v = g.label("v")
        g.chain(f"[{idx}:v:0]{normalize_video(w, h, fps)}[{v}]")
        a = g.label("a")
        if info.audio:
            g.chain(f"[{idx}:a:0]{AUDIO_FMT}[{a}]")
        else:
            g.chain(f"anullsrc=r=48000:cl=stereo,atrim=0:{max(0.1, info.duration):.3f}[{a}]")
        pairs.append(f"[{v}][{a}]")
    vo, ao = g.label("v"), g.label("a")
    g.chain(f"{''.join(pairs)}concat=n={len(pairs)}:v=1:a=1[{vo}][{ao}]")
    g.v, g.a = vo, [ao]
    g.w, g.h, g.fps = even(w), even(h), fps


def add_audio(g: Graph, audio_index: int, mode: str, duration: float) -> None:
    """Replace the soundtrack with input `audio_index`, or mix it in."""
    if mode == "replace" or not g.a:
        a = g.label("a")
        g.chain(f"[{audio_index}:a:0]{AUDIO_FMT},apad,atrim=0:{duration:.3f}[{a}]")
        g.a = [a]
        return
    src = g.label("a")
    g.chain(f"[{audio_index}:a:0]{AUDIO_FMT}[{src}]")
    mixed = g.label("a")
    g.chain(f"[{g.a[0]}][{src}]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[{mixed}]")
    g.a = [mixed] + g.a[1:]


def list_file_path(workdir: str) -> str:
    return str(Path(workdir) / "merge_list.txt")
