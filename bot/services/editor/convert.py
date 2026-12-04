"""Convert Format: remux without re-encoding when the codecs fit the target container."""
from __future__ import annotations

from bot.services.editor.graph import acodecs_of, vcodec_of
from bot.services.video import MediaInfo

VIDEO_OK = {
    "mp4": {"h264", "hevc", "av1", "mpeg4", "vp9"},
    "mov": {"h264", "hevc", "mpeg4", "prores", "mjpeg"},
    "webm": {"vp8", "vp9", "av1"},
    "avi": {"h264", "mpeg4", "msmpeg4v3", "mjpeg", "mpeg2video"},
}
AUDIO_OK = {
    "mp4": {"aac", "mp3", "ac3", "eac3", "alac", "opus", "flac"},
    "mov": {"aac", "mp3", "ac3", "eac3", "alac", "pcm_s16le"},
    "webm": {"opus", "vorbis"},
    "avi": {"mp3", "ac3", "pcm_s16le", "aac"},
}
AUDIO_ENCODER = {"webm": ["-c:a", "libopus", "-b:a", "128k"], "avi": ["-c:a", "libmp3lame", "-b:a", "192k"],
                 "mp3": ["-c:a", "libmp3lame", "-b:a", "192k"]}
DEFAULT_AUDIO = ["-c:a", "aac", "-b:a", "192k"]


def remux_ok(info: MediaInfo, fmt: str) -> bool:
    if fmt == "mkv":
        return True
    if fmt == "mp3":
        return bool(info.audio) and info.audio[0].get("codec_name") == "mp3"
    vids = VIDEO_OK.get(fmt)
    auds = AUDIO_OK.get(fmt)
    if vids is None:
        return False
    if info.video and vcodec_of(info) not in vids:
        return False
    return all(c in auds for c in acodecs_of(info))


def video_fits(info: MediaInfo, fmt: str) -> bool:
    if fmt in {"mkv", "mp3"} or not info.video:
        return True
    vids = VIDEO_OK.get(fmt)
    return vids is not None and vcodec_of(info) in vids


def audio_encoder(ext: str) -> list[str]:
    return list(AUDIO_ENCODER.get(ext, DEFAULT_AUDIO))


def audio_copy_ok(info: MediaInfo, ext: str) -> bool:
    if ext == "mkv":
        return True
    auds = AUDIO_OK.get(ext)
    return auds is not None and all(c in auds for c in acodecs_of(info))
