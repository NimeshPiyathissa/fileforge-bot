"""Remove Metadata: drop global, stream and chapter metadata (streams are copied, nothing is re-encoded)."""
from __future__ import annotations


def args(title: str | None) -> list[str]:
    out = ["-map_metadata", "-1", "-map_metadata:s:v", "-1", "-map_metadata:s:a", "-1", "-map_chapters", "-1",
           "-fflags", "+bitexact"]
    if title:
        out += ["-metadata", f"title={title}"]
    return out
