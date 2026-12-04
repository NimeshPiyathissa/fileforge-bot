"""What the installed ffmpeg / Pillow can do. Detected once at start-up and logged as a short report."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from bot.utils import proc

log = logging.getLogger(__name__)

HW_ENCODERS = {
    "h264": ("h264_nvenc", "h264_qsv", "h264_amf"),
    "h265": ("hevc_nvenc", "hevc_qsv", "hevc_amf"),
}


@dataclass
class Capabilities:
    ffmpeg: bool = False
    version: str = ""
    encoders: set[str] = field(default_factory=set)
    filters: set[str] = field(default_factory=set)
    hw_working: set[str] = field(default_factory=set)  # hardware encoders that really encoded a test clip
    drawtext_shaping: bool = False
    libass: bool = False
    display_rotation: bool = False
    raqm: bool = False
    detected: bool = False

    def has(self, encoder: str) -> bool:
        return encoder in self.encoders

    def hw_encoder(self, codec: str) -> str | None:
        for name in HW_ENCODERS.get(codec, ()):
            if name in self.hw_working:
                return name
        return None

    @property
    def text_backend(self) -> str:
        """How Unicode (Sinhala/Tamil) text is shaped: Pillow RAQM, libass (HarfBuzz, via ffmpeg) or plain Pillow.

        ffmpeg drawtext is not used: its text_shaping only covers bidi/Arabic joining, so Sinhala vowel signs
        such as the kombuva in "කෙ" end up on the wrong side of the consonant.
        """
        if self.raqm:
            return "raqm"
        if self.libass:
            return "libass"
        return "basic"

    def report(self) -> str:
        hw = ", ".join(sorted(self.hw_working)) or "none"
        return (f"ffmpeg {self.version or 'missing'} | text shaping: {self.text_backend} | "
                f"libass: {'yes' if self.libass else 'no'} | hw encoders: {hw} | "
                f"metadata rotation: {'yes' if self.display_rotation else 'no'} | "
                f"x265: {'yes' if self.has('libx265') else 'no'} | vp9: {'yes' if self.has('libvpx-vp9') else 'no'}")


caps = Capabilities()


def _pillow_raqm() -> bool:
    try:
        from PIL import features

        return bool(features.check("raqm"))
    except Exception:  # noqa: BLE001
        return False


async def _out(args: list[str]) -> str:
    try:
        _, out, err = await proc.run(args, check=False)
        return out + "\n" + err
    except (FileNotFoundError, OSError):
        return ""


async def _hw_works(ffmpeg: str, encoder: str) -> bool:
    """Encode 5 frames of a test pattern; NVENC/QSV/AMF are listed even when the GPU or driver is absent."""
    code, _, _ = await proc.run(
        [ffmpeg, "-hide_banner", "-nostdin", "-f", "lavfi", "-i", "testsrc2=size=256x144:rate=25", "-frames:v", "5",
         "-c:v", encoder, "-f", "null", "-"], check=False)
    return code == 0


async def detect(test_hw: bool = True) -> Capabilities:
    from bot.services.video import FFMPEG

    caps.raqm = _pillow_raqm()
    version = await _out([FFMPEG, "-hide_banner", "-version"])
    m = re.search(r"ffmpeg version (\S+)", version)
    caps.ffmpeg = bool(m)
    caps.version = m.group(1) if m else ""
    if caps.ffmpeg:
        enc = await _out([FFMPEG, "-hide_banner", "-encoders"])
        caps.encoders = set(re.findall(r"^\s*[VAS][\.\w]{5}\s+(\S+)", enc, re.M))
        flt = await _out([FFMPEG, "-hide_banner", "-filters"])
        caps.filters = set(re.findall(r"^\s*[\.\w]{2,3}\s+(\w+)\s+\S+->", flt, re.M))
        drawtext = await _out([FFMPEG, "-hide_banner", "-h", "filter=drawtext"])
        caps.drawtext_shaping = "text_shaping" in drawtext
        caps.libass = "subtitles" in caps.filters and "ass" in caps.filters
        full = await _out([FFMPEG, "-hide_banner", "-h", "full"])
        caps.display_rotation = "-display_rotation" in full
        caps.hw_working = set()
        if test_hw:
            for names in HW_ENCODERS.values():
                for name in names:
                    if name in caps.encoders:
                        try:
                            if await _hw_works(FFMPEG, name):
                                caps.hw_working.add(name)
                        except (FileNotFoundError, OSError):
                            pass
    caps.detected = True
    log.info("Media capabilities: %s", caps.report())
    if caps.text_backend == "basic":
        log.warning("No text shaping available: Sinhala/Tamil watermarks will not render correctly. "
                    "Install libraqm for Pillow or an ffmpeg built with libass.")
    return caps
