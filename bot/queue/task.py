"""Task model shared by the queue, services and progress card."""
from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from bot.utils.progress import SpeedMeter, eta


class TaskCancelled(Exception):
    pass


@dataclass
class Task:
    user_id: int
    chat_id: int
    first_name: str
    source: str  # "tg" | "link" | "merge" | "edit" | "dl" | "bulkzip"
    message_id: int  # the user's original message (quoted by every reply)
    new_name: str
    original_name: str = ""
    file_size: int = 0
    media_type: str = "document"
    file_id: str | None = None
    link: str | None = None
    merge_ids: list[int] = field(default_factory=list)
    auto_name: bool = False  # name derived from template, re-applied after link download
    job: dict = field(default_factory=dict)  # editor edits / downloader options (JSON-safe)
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    created_at: float = field(default_factory=time.time)

    # runtime only -------------------------------------------------------------
    stage: str = field(default="Queued", repr=False)
    processed: float = field(default=0.0, repr=False)
    total: float = field(default=0.0, repr=False)
    status: str = field(default="queued", repr=False)
    upload_dest: str = field(default="Telegram", repr=False)
    started_at: float = field(default=0.0, repr=False)
    meter: SpeedMeter = field(default_factory=SpeedMeter, repr=False)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    runner: asyncio.Task | None = field(default=None, repr=False)
    ff_stats: str | None = field(default=None, repr=False)  # "24.0 fps · 2.15x" while ffmpeg runs
    segments: tuple[int, int] | None = field(default=None, repr=False)  # HLS segments done/total

    _PERSIST = (
        "user_id", "chat_id", "first_name", "source", "message_id", "new_name", "original_name",
        "file_size", "media_type", "file_id", "link", "merge_ids", "auto_name", "job", "id", "created_at",
    )

    # ------------------------------------------------------------------------
    def to_doc(self) -> dict[str, Any]:
        data = {k: getattr(self, k) for k in self._PERSIST}
        data["merge_ids"] = list(self.merge_ids)
        data["job"] = dict(self.job)
        data["_id"] = data.pop("id")
        return data

    @classmethod
    def from_doc(cls, doc: dict[str, Any]) -> "Task":
        data = {k: v for k, v in doc.items() if k in cls._PERSIST}
        data["id"] = doc["_id"]
        return cls(**data)

    # ------------------------------------------------------------------------
    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise TaskCancelled()

    def set_stage(self, stage: str, total: float | None = None) -> None:
        self.stage = stage
        self.processed = 0.0
        if total is not None:
            self.total = float(total)
        self.meter.reset()
        self.meter.update(0)
        if not self.started_at:
            self.started_at = time.time()

    def report(self, done: float, total: float | None = None) -> None:
        """Progress callback used by downloaders, ffmpeg and uploaders."""
        if self.cancel_event.is_set():
            raise TaskCancelled()
        if total:
            self.total = float(total)
        self.processed = float(min(done, self.total) if self.total else done)
        self.meter.update(self.processed)

    @property
    def speed(self) -> float:
        return self.meter.speed

    @property
    def eta(self) -> float | None:
        if self.stage == "Queued":
            return None
        return eta(self.processed, self.total, self.speed)

    @property
    def elapsed(self) -> float:
        return time.time() - self.started_at if self.started_at else 0.0

    @property
    def display_name(self) -> str:
        return self.new_name or self.original_name or "file"
