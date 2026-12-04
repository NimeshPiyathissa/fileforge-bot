"""Reverse: plays the video backwards. The whole clip is buffered in memory (allowed for everyone; the length is
limited by MAX_VIDEO_DURATION)."""
from __future__ import annotations

VIDEO = "reverse"
AUDIO = "areverse"


def check(duration: float, max_seconds: int) -> str | None:
    if max_seconds <= 0:
        return "Reverse is turned off on this bot."
    if duration > max_seconds:
        return (f"Reverse needs a lot of memory, so it's limited to {max_seconds}s. "
                "Trim the video first.")
    return None
