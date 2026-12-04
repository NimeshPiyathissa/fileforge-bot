"""Filter-graph builder shared by every editor tool.

All edits that need re-encoding are appended to ONE Graph, so the video is encoded once. Labels are generated
sequentially (v1, a2, ...) which keeps the produced argument lists deterministic for snapshot tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from bot.services.video import MP4_LIKE, TEXT_SUBS, MediaInfo

CONTAINERS = {"mp4", "mkv", "webm", "mov", "avi"}


def even(value: float) -> int:
    v = int(round(value))
    return max(2, v - v % 2)


def fps_of(info: MediaInfo) -> float:
    if not info.video:
        return 25.0
    raw = info.video[0].get("avg_frame_rate") or info.video[0].get("r_frame_rate") or "25/1"
    try:
        num, _, den = str(raw).partition("/")
        value = float(num) / float(den or 1)
    except (ValueError, ZeroDivisionError):
        return 25.0
    return round(value, 3) if 1 <= value <= 240 else 25.0


def vcodec_of(info: MediaInfo) -> str:
    return info.video[0].get("codec_name", "") if info.video else ""


def acodecs_of(info: MediaInfo) -> list[str]:
    return [s.get("codec_name", "") for s in info.audio]


@dataclass
class Ctx:
    """Everything a builder needs besides the edits themselves."""

    src: str  # main input (relative to workdir or absolute)
    info: MediaInfo
    stem: str  # output file stem
    src_ext: str
    assets: dict[str, Any] = field(default_factory=dict)  # downloaded / rendered inputs: logo, subs, music...
    asset_info: dict[str, MediaInfo] = field(default_factory=dict)
    hw: str | None = None  # hardware encoder chosen for the target codec (None = software)
    hw_by_codec: dict[str, str] = field(default_factory=dict)
    display_rotation: bool = True
    two_pass: bool = False
    has_x265: bool = True
    has_vp9: bool = True
    null_sink: str = "-"

    @property
    def width(self) -> int:
        return self.info.width

    @property
    def height(self) -> int:
        return self.info.height

    @property
    def duration(self) -> float:
        return self.info.duration


class Graph:
    def __init__(self) -> None:
        self.inputs: list[tuple[list[str], str]] = []
        self.chains: list[str] = []
        self.n = 0
        self.v: str | None = None
        self.a: list[str] = []
        self.w = 0
        self.h = 0
        self.fps = 25.0
        self.duration = 0.0

    # -- inputs ------------------------------------------------------------
    def add_input(self, path: str, opts: list[str] | None = None) -> int:
        self.inputs.append((list(opts or []), path))
        return len(self.inputs) - 1

    def input_args(self) -> list[str]:
        out: list[str] = []
        for opts, path in self.inputs:
            out += [*opts, "-i", path]
        return out

    # -- labels ------------------------------------------------------------
    def label(self, prefix: str) -> str:
        self.n += 1
        return f"{prefix}{self.n}"

    def chain(self, text: str) -> None:
        self.chains.append(text)

    def vf(self, *filters: str) -> None:
        """Append filters to the current video stream."""
        filters = tuple(f for f in filters if f)
        if not filters or self.v is None:
            return
        new = self.label("v")
        self.chain(f"[{self.v}]{','.join(filters)}[{new}]")
        self.v = new

    def af(self, *filters: str, index: int | None = None) -> None:
        """Append filters to every current audio stream (or one of them)."""
        filters = tuple(f for f in filters if f)
        if not filters:
            return
        for i, lab in enumerate(list(self.a)):
            if index is not None and i != index:
                continue
            new = self.label("a")
            self.chain(f"[{lab}]{','.join(filters)}[{new}]")
            self.a[i] = new

    @property
    def filtergraph(self) -> str:
        return ";".join(self.chains)

    def map_args(self) -> list[str]:
        out: list[str] = []
        if self.v is not None:
            out += ["-map", self._ref(self.v)]
        for lab in self.a:
            out += ["-map", self._ref(lab)]
        return out

    @staticmethod
    def _ref(label: str) -> str:
        return label if ":" in label else f"[{label}]"


def sub_copy_args(info: MediaInfo, ext: str, input_index: int = 0) -> list[str]:
    """Maps + codec for keeping the subtitle tracks (and mkv attachments) when the timeline is unchanged."""
    if ext in MP4_LIKE:
        text = [s for s in info.subs if s.get("codec_name") in TEXT_SUBS]
        out: list[str] = []
        for s in text:
            out += ["-map", f"{input_index}:{s['index']}"]
        return out + (["-c:s", "mov_text"] if text else [])
    if ext == "mkv":
        return ["-map", f"{input_index}:s?", "-map", f"{input_index}:t?", "-c:s", "copy"]
    return []


def faststart(ext: str) -> list[str]:
    return ["-movflags", "+faststart"] if ext in MP4_LIKE else []
