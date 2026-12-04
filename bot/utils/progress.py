"""Progress-card formatting helpers (pure functions, unit tested)."""
from __future__ import annotations

import math
import time
from collections import deque
from dataclasses import dataclass, field

FILLED = "■"
EMPTY = "□"
CELLS = 12

_UNITS = ["B", "KB", "MB", "GB", "TB", "PB"]


def format_size(num: float | int | None, precision: int = 2) -> str:
    """1536 -> '1.5KB', 705_404 -> '688.87KB', 2093796557 -> '1.95GB'."""
    if num is None:
        return "0B"
    num = float(num)
    if num < 0:
        num = 0.0
    idx = 0
    while num >= 1024 and idx < len(_UNITS) - 1:
        num /= 1024
        idx += 1
    text = f"{num:.{precision}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return f"{text}{_UNITS[idx]}"


def format_speed(bytes_per_sec: float | None) -> str:
    return f"{format_size(bytes_per_sec or 0)}/s"


def format_time(seconds: float | int | None) -> str:
    """Compact duration: 0 -> '0s', 291 -> '4m51s', 3725 -> '1h2m5s', 90061 -> '1d1h1m1s'."""
    if seconds is None:
        return "-"
    seconds = int(max(0, round(seconds)))
    days, rem = divmod(seconds, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    out = ""
    if days:
        out += f"{days}d"
    if hours:
        out += f"{hours}h"
    if minutes:
        out += f"{minutes}m"
    if secs or not out:
        out += f"{secs}s"
    return out


def percentage(done: float, total: float) -> float:
    if not total or total <= 0:
        return 0.0
    return max(0.0, min(100.0, done * 100.0 / total))


def progress_bar(pct: float, cells: int = CELLS) -> str:
    """'[■■■■□□□□□□□□] 33.3%' (12 cells, one decimal place)."""
    pct = max(0.0, min(100.0, float(pct)))
    filled = int(round(pct / 100 * cells))
    filled = max(0, min(cells, filled))
    # display with one decimal, truncated so 33.33 -> 33.3 and 99.99 -> 99.9 (never shows 100 early)
    shown = math.floor(pct * 10) / 10
    return f"[{FILLED * filled}{EMPTY * (cells - filled)}] {shown:.1f}%"


def eta(done: float, total: float, speed: float) -> float | None:
    if not speed or speed <= 0 or not total or total <= 0:
        return None
    return max(0.0, (total - done) / speed)


@dataclass
class SpeedMeter:
    """Moving-window transfer speed estimator."""

    window: float = 8.0
    samples: deque = field(default_factory=deque)

    def reset(self) -> None:
        self.samples.clear()

    def update(self, done: float, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        self.samples.append((now, done))
        while len(self.samples) > 2 and now - self.samples[0][0] > self.window:
            self.samples.popleft()
        return self.speed

    @property
    def speed(self) -> float:
        if len(self.samples) < 2:
            return 0.0
        (t0, d0), (t1, d1) = self.samples[0], self.samples[-1]
        if t1 - t0 <= 0:
            return 0.0
        return max(0.0, (d1 - d0) / (t1 - t0))


@dataclass
class TaskSnapshot:
    """Everything needed to render one task block of the progress card."""

    index: int
    stage: str
    filename: str
    processed: float
    size: float
    speed: float
    eta: float | None
    elapsed: float
    upload: str
    engine: str
    user_mention: str
    user_id: int
    cancel_url: str
    detail: str | None = None  # extra line: "<b>Encode:</b> 24.0 fps · 2.15x" or "<b>Segments:</b> 12/480"


def render_task_block(t: TaskSnapshot) -> str:
    import html

    pct = percentage(t.processed, t.size)
    lines = [
        f"<b>{t.index}. {html.escape(t.stage)}</b> <code>{html.escape(t.filename)}</code>",
        progress_bar(pct),
        *([t.detail] if t.detail else []),
        f"<b>Processed:</b> {format_size(t.processed)}",
        f"<b>Size:</b> {format_size(t.size)}",
        f"<b>Speed:</b> {format_speed(t.speed)}",
        f"<b>ETA:</b> {format_time(t.eta) if t.eta is not None else '-'}",
        f"<b>Elapsed:</b> {format_time(t.elapsed)}",
        f"<b>Upload:</b> {html.escape(t.upload)}",
        f"<b>Engine:</b> {html.escape(t.engine)}",
        f"<b>User:</b> {t.user_mention} (<code>{t.user_id}</code>)",
        f'<a href="{t.cancel_url}">Cancel Task</a>',
    ]
    return "\n".join(lines)


def render_progress_card(tasks: list[TaskSnapshot], max_tasks: int) -> str:
    head = f"<b>Tasks: {len(tasks)}/{max_tasks}</b>"
    blocks = [render_task_block(t) for t in tasks]
    return head + "\n\n" + "\n\n".join(blocks)
