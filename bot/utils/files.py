"""Temp-folder cleanup that survives Windows file locks (ffmpeg / antivirus may hold a file for a moment after a
process was killed on cancel)."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import stat
import sys
from pathlib import Path

log = logging.getLogger(__name__)


def _make_writable(func, path, _exc) -> None:
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except OSError:
        pass


def remove_tree_sync(path: str | Path) -> bool:
    """One synchronous attempt (the background cleaner runs in a thread). Returns True when it is gone."""
    path = Path(path)
    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_make_writable)
    else:  # pragma: no cover
        shutil.rmtree(path, onerror=_make_writable)
    return not path.exists()


async def remove_tree(path: str | Path, attempts: int = 6, delay: float = 0.5) -> bool:
    """Delete a folder, retrying while files are still locked. Returns True when it is gone."""
    path = Path(path)
    for attempt in range(attempts):
        if not path.exists():
            return True
        try:
            if sys.version_info >= (3, 12):
                shutil.rmtree(path, onexc=_make_writable)
            else:  # pragma: no cover
                shutil.rmtree(path, onerror=_make_writable)
        except OSError:
            pass
        if not path.exists():
            return True
        await asyncio.sleep(delay * (attempt + 1))
    log.warning("could not delete %s (still locked)", path)
    return False
