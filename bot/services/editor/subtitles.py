"""Subtitles: add soft subtitles, burn in (libass, shaped with HarfBuzz, fonts from /fonts), extract to SRT."""
from __future__ import annotations

from bot.services.editor.spec import ff_time
from bot.services.fonts import parse_rgb
from bot.services.video import MP4_LIKE, TEXT_SUBS, MediaInfo

ALIGNMENT = {"bottom": 2, "middle": 5, "top": 8}
SUB_FILE_EXTS = {"srt", "ass", "ssa", "vtt"}


def ass_colour(hex_colour: str) -> str:
    r, g, b = parse_rgb(hex_colour)
    return f"&H00{b:02X}{g:02X}{r:02X}"


def force_style(p: dict, family: str | None, is_ass: bool) -> str:
    """libass style override. ASS files keep their own styling except the chosen font."""
    if is_ass:
        return f"FontName={family}" if family else ""
    parts = []
    if family:
        parts.append(f"FontName={family}")
    parts += [f"FontSize={int(p['size'])}", f"PrimaryColour={ass_colour(p['color'])}", "OutlineColour=&H00000000",
              "BorderStyle=1", f"Outline={int(p['outline'])}", "Shadow=0",
              f"Alignment={ALIGNMENT.get(p['pos'], 2)}", "MarginV=28"]
    return ",".join(parts)


def burn_filter(sub_file: str, fonts_dir: str, style: str, shift: float = 0.0) -> list[str]:
    """Video filters that burn `sub_file` (paths relative to the ffmpeg working directory).

    When the input was fast-seeked (-ss before -i), timestamps start at 0, so they are shifted back to the
    subtitle timeline for the subtitles filter and reset afterwards.
    """
    opts = f"subtitles={sub_file}:fontsdir={fonts_dir}:charenc=UTF-8"
    if style:
        opts += f":force_style='{style}'"
    if shift:
        return [f"setpts=PTS+{ff_time(shift)}/TB", opts, "setpts=PTS-STARTPTS"]
    return [opts]


def soft_args(sub_index: int, ext: str, existing: int, lang: str) -> list[str]:
    """Maps/codec for adding the subtitle file (input `sub_index`) as an extra soft track."""
    codec = "mov_text" if ext in MP4_LIKE else ("webvtt" if ext == "webm" else "srt")
    return ["-map", f"{sub_index}:0", f"-c:s:{existing}", codec, f"-metadata:s:s:{existing}", f"language={lang}",
            f"-disposition:s:{existing}", "default"]


def extract_args(src: str, track: int, info: MediaInfo, dst: str) -> list[str]:
    subs = info.subs
    if not subs:
        raise ValueError("This video has no subtitle tracks.")
    if track >= len(subs):
        track = 0
    if subs[track].get("codec_name") not in TEXT_SUBS:
        raise ValueError("That subtitle track is an image format (PGS/VobSub) and can't be converted to SRT.")
    return ["-i", src, "-map", f"0:s:{track}", "-c:s", "srt", dst]
