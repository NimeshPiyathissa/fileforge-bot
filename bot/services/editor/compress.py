"""Compress (CRF presets or target size with two-pass) and the video encoder settings used by every encode."""
from __future__ import annotations

from bot.services.editor.spec import COMPRESS_PRESETS

DEFAULT_CRF = 22  # quality used when the user did not choose Compress
SOFTWARE = {"h264": "libx264", "h265": "libx265"}


def crf_for(p: dict | None) -> int:
    if not p or p["preset"] == "target":
        return DEFAULT_CRF
    return COMPRESS_PRESETS[p["preset"]][1]


def target_kbps(target_bytes: int, duration: float, audio_kbps: int = 128) -> int:
    """Video bitrate that makes the file about `target_bytes` (3% container overhead)."""
    if duration <= 0:
        return 1000
    total_kbps = target_bytes * 8 * 0.97 / duration / 1000
    return max(100, int(total_kbps - audio_kbps))


def video_args(codec: str, crf: int, hw: str | None, ext: str) -> list[str]:
    """Constant-quality encoder arguments for software or hardware encoders."""
    if hw:
        if hw.endswith("_nvenc"):
            out = ["-c:v", hw, "-preset", "p4", "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
        elif hw.endswith("_qsv"):
            out = ["-c:v", hw, "-preset", "veryfast", "-global_quality", str(crf)]
        else:  # amf
            out = ["-c:v", hw, "-quality", "balanced", "-rc", "cqp", "-qp_i", str(crf), "-qp_p", str(crf)]
    else:
        out = ["-c:v", SOFTWARE[codec], "-preset", "veryfast", "-crf", str(crf)]
    out += ["-pix_fmt", "yuv420p"]
    if codec == "h265" and ext in {"mp4", "mov"}:
        out += ["-tag:v", "hvc1"]
    return out


def bitrate_args(codec: str, kbps: int, hw: str | None, ext: str) -> list[str]:
    enc = hw or SOFTWARE[codec]
    out = ["-c:v", enc]
    if not hw:
        out += ["-preset", "veryfast"]
    out += ["-b:v", f"{kbps}k", "-maxrate", f"{int(kbps * 1.5)}k", "-bufsize", f"{kbps * 2}k", "-pix_fmt", "yuv420p"]
    if codec == "h265" and ext in {"mp4", "mov"}:
        out += ["-tag:v", "hvc1"]
    return out


def pass_args(codec: str, n: int, log_prefix: str) -> list[str]:
    if codec == "h265":
        return ["-x265-params", f"pass={n}:stats={log_prefix}.log"]
    return ["-pass", str(n), "-passlogfile", log_prefix]


def vp9_args(crf: int) -> list[str]:
    return ["-c:v", "libvpx-vp9", "-crf", str(min(63, crf + 9)), "-b:v", "0", "-row-mt", "1", "-deadline", "good",
            "-cpu-used", "4", "-pix_fmt", "yuv420p"]
