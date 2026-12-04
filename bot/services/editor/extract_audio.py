"""Extract Audio: original codec (copy) or MP3 / M4A / OPUS / WAV / FLAC, with tags and cover art."""
from __future__ import annotations

from bot.services.editor.spec import ff_time
from bot.services.video import MediaInfo

COPY_EXT = {"aac": "m4a", "mp3": "mp3", "ac3": "ac3", "eac3": "eac3", "opus": "opus", "vorbis": "ogg",
            "flac": "flac", "dts": "dts", "truehd": "mka", "alac": "m4a", "pcm_s16le": "wav", "pcm_s24le": "wav"}
CODEC = {"mp3": ["-c:a", "libmp3lame"], "m4a": ["-c:a", "aac"], "opus": ["-c:a", "libopus"],
         "wav": ["-c:a", "pcm_s16le"], "flac": ["-c:a", "flac"]}
LOSSLESS = {"wav", "flac", "copy"}
COVER_OK = {"mp3", "m4a", "flac"}


def output_ext(p: dict, info: MediaInfo) -> str:
    if p["fmt"] != "copy":
        return p["fmt"]
    track = info.audio[p["track"]] if p["track"] < len(info.audio) else (info.audio[0] if info.audio else {})
    return COPY_EXT.get(track.get("codec_name", ""), "mka")


def args(src: str, dst: str, p: dict, info: MediaInfo, title: str, artist: str | None,
         cover: str | None) -> list[str]:
    track = p["track"] if p["track"] < len(info.audio) else 0
    ext = output_ext(p, info)
    out = []
    if p.get("range"):
        s, e = p["range"]
        out += ["-ss", ff_time(s), "-t", ff_time(e - s)]
    out += ["-i", src]
    with_cover = bool(cover) and ext in COVER_OK
    if with_cover:
        out += ["-i", cover]
    out += ["-map", f"0:a:{track}"]
    if with_cover:
        out += ["-map", "1:v:0", "-c:v", "mjpeg", "-disposition:v:0", "attached_pic",
                "-metadata:s:v", "title=Cover", "-metadata:s:v", "comment=Cover (front)"]
    else:
        out += ["-vn"]
    out += ["-c:a", "copy"] if p["fmt"] == "copy" else CODEC[p["fmt"]]
    if p["fmt"] not in LOSSLESS:
        out += ["-b:a", f"{int(p['br'])}k"]
    out += ["-map_metadata", "-1", "-metadata", f"title={title}"]
    if artist:
        out += ["-metadata", f"artist={artist}"]
    if ext == "mp3":
        out += ["-id3v2_version", "3"]
    out.append(dst)
    return out
