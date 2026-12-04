"""Fade In / Out for video (fade) and audio (afade)."""
from __future__ import annotations

from bot.services.editor.audio_tools import fade_filters
from bot.services.editor.spec import ff_time


def video_filters(p: dict, duration: float) -> list[str]:
    if not p.get("video"):
        return []
    out = []
    if p.get("vin"):
        out.append(f"fade=t=in:st=0:d={ff_time(p['vin'])}")
    if p.get("vout") and duration > p["vout"]:
        out.append(f"fade=t=out:st={ff_time(duration - p['vout'])}:d={ff_time(p['vout'])}")
    return out


def audio_filters(p: dict, duration: float) -> list[str]:
    if not p.get("audio"):
        return []
    return fade_filters(p.get("vin") or 0, p.get("vout") or 0, duration)
