"""Audio Tools: mute, volume, loudness normalisation, voice boost, track removal / default, background music,
audio fade."""
from __future__ import annotations

from bot.services.editor.graph import Graph
from bot.services.editor.merge import AUDIO_FMT
from bot.services.editor.spec import ff_time

NORMALIZE = "loudnorm=I=-16:TP=-1.5:LRA=11"
VOICE_BOOST = ("highpass=f=80", "equalizer=f=2500:t=q:w=1.2:g=6",
               "acompressor=threshold=-20dB:ratio=3:attack=5:release=60:makeup=2")


def kept_tracks(p: dict | None, n_tracks: int) -> list[int]:
    if p and p.get("mute"):
        return []
    remove = p.get("remove") if p else None
    tracks = [i for i in range(n_tracks) if i != remove]
    return tracks or list(range(min(1, n_tracks)))


def default_position(p: dict | None, tracks: list[int]) -> int | None:
    """Position (in the output) of the track chosen as default."""
    if not p or p.get("default") is None or p["default"] not in tracks:
        return None
    return tracks.index(p["default"])


def disposition_args(position: int | None, count: int) -> list[str]:
    if position is None:
        return []
    out: list[str] = []
    for i in range(count):
        out += [f"-disposition:a:{i}", "default" if i == position else "0"]
    return out


def filters(p: dict | None) -> list[str]:
    """Per-track filters (fade is added separately because it needs the output duration)."""
    if not p:
        return []
    out: list[str] = []
    if int(p.get("volume", 100)) != 100:
        out.append(f"volume={int(p['volume']) / 100:g}")
    if p.get("voice"):
        out += list(VOICE_BOOST)
    if p.get("normalize"):
        out.append(NORMALIZE)
    return out


def has_filters(p: dict | None) -> bool:
    return bool(filters(p)) or bool(p and (p.get("music") or p.get("fade")))


def fade_filters(fade_in: float, fade_out: float, duration: float) -> list[str]:
    out = []
    if fade_in:
        out.append(f"afade=t=in:st=0:d={ff_time(fade_in)}")
    if fade_out and duration > fade_out:
        out.append(f"afade=t=out:st={ff_time(duration - fade_out)}:d={ff_time(fade_out)}")
    return out


def music_input_opts(p: dict) -> list[str]:
    return ["-stream_loop", "-1"] if p.get("music_loop", True) else []


def mix_music(g: Graph, music_index: int, p: dict, duration: float) -> None:
    """Mix background music under every kept track."""
    if not g.a:
        m = g.label("a")
        g.chain(f"[{music_index}:a:0]{AUDIO_FMT},volume={int(p['music_vol']) / 100:g},"
                f"atrim=0:{duration:.3f}[{m}]")
        g.a = [m]
        return
    src = g.label("a")
    g.chain(f"[{music_index}:a:0]{AUDIO_FMT},volume={int(p['music_vol']) / 100:g},atrim=0:{duration:.3f}[{src}]")
    feeds = [src]
    if len(g.a) > 1:
        feeds = [g.label("a") for _ in g.a]
        g.chain(f"[{src}]asplit={len(g.a)}" + "".join(f"[{f}]" for f in feeds))
    for i, lab in enumerate(list(g.a)):
        out = g.label("a")
        g.chain(f"[{lab}][{feeds[i]}]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[{out}]")
        g.a[i] = out
