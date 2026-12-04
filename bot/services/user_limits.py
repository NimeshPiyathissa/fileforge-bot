"""Limits for every user. The bot is free: there are no plans, everyone gets the same (generous) limits from .env."""
from __future__ import annotations

from dataclasses import dataclass

from bot.config import config


@dataclass(frozen=True)
class Limits:
    max_size: int  # bytes per file (MAX_FILE_SIZE)
    max_tasks: int  # tasks in the queue per user (MAX_TASKS_PER_USER)
    max_bulk: int  # links per bulk job (MAX_BULK_LINKS)
    parallel_downloads: int  # bulk "Parallel" mode (MAX_PARALLEL_DOWNLOADS)
    max_encodes: int  # encodes at once on the server (MAX_ENCODES)
    max_edit_duration: int  # seconds of video the editor accepts (MAX_VIDEO_DURATION)
    reverse_max_seconds: int  # Reverse buffers the clip in memory; capped only by the video length limit
    two_pass: bool = True  # target-size compression uses two passes for everyone


def current() -> Limits:
    return Limits(
        max_size=config.max_file_size,
        max_tasks=max(1, config.max_tasks_per_user),
        max_bulk=max(1, config.max_bulk_links),
        parallel_downloads=max(1, config.max_parallel_downloads),
        max_encodes=max(1, config.max_encodes),
        max_edit_duration=config.max_video_duration,
        reverse_max_seconds=config.max_video_duration,
    )
