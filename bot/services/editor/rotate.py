"""Rotate / Flip: metadata-only (instant, lossless) when possible, otherwise transpose/flip filters."""
from __future__ import annotations


def filters(rot: int, hflip: bool, vflip: bool) -> list[str]:
    out = {90: ["transpose=1"], 180: ["hflip", "vflip"], 270: ["transpose=2"]}.get(int(rot) % 360, [])
    if hflip:
        out.append("hflip")
    if vflip:
        out.append("vflip")
    return out


def swaps_size(rot: int) -> bool:
    return int(rot) % 180 == 90


def metadata_input_args(rot: int, hflip: bool, vflip: bool) -> list[str]:
    """Input options that only change the display matrix (-c copy keeps every frame untouched).

    ffmpeg's -display_rotation is counter-clockwise; the editor's rotations are clockwise.
    """
    out: list[str] = []
    if int(rot) % 360:
        out += ["-display_rotation:v:0", str((360 - int(rot)) % 360)]
    if hflip:
        out += ["-display_hflip:v:0"]
    if vflip:
        out += ["-display_vflip:v:0"]
    return out
