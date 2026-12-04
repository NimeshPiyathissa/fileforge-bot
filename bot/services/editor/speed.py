"""Speed: setpts for video, chained atempo for audio so the pitch stays correct."""
from __future__ import annotations

from bot.services.editor.spec import atempo_chain, ff_time


def video_filter(speed: float) -> str:
    return f"setpts=PTS/{ff_time(speed)}"


def audio_filters(speed: float) -> list[str]:
    return atempo_chain(speed)
