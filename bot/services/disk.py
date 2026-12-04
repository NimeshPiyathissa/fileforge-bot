"""Disk housekeeping: start-up cleanup, the periodic cleaner, the low-disk guard and `fileforge clean`.

- On start-up everything in DOWNLOAD_DIR and TEMP_DIR is deleted except the folders of tasks that resume.
- Every 30 minutes, entries older than CLEANUP_MAX_AGE_HOURS that don't belong to a queued/running task are deleted.
- Below MIN_FREE_DISK_GB free, new tasks are refused and the owners are told (at most once an hour).

    python -m bot.services.disk clean      # what `fileforge clean` runs (as root, outside the bot)
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import tempfile
import time
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from bot.config import config
from bot.utils.files import remove_tree_sync
from bot.utils.progress import format_size

log = logging.getLogger(__name__)

GB = 1024 ** 3
CLEANUP_INTERVAL = 30 * 60
NOTIFY_EVERY = 3600
# `fileforge clean` runs next to a live bot that may be writing a short-lived folder right now
MANUAL_MIN_AGE = 10 * 60
BOT_API_MAX_AGE = 3600

_last_notice = 0.0
_bot = None


@dataclass
class CleanResult:
    removed: int = 0
    freed: int = 0

    def add(self, other: "CleanResult") -> None:
        self.removed += other.removed
        self.freed += other.freed


# ---------------------------------------------------------------------------- helpers
def size_of(path: Path) -> int:
    try:
        if path.is_symlink() or path.is_file():
            return path.lstat().st_size
        total = 0
        for root, _dirs, files in os.walk(path, onerror=lambda _e: None):
            for f in files:
                try:
                    total += os.lstat(os.path.join(root, f)).st_size
                except OSError:
                    pass
        return total
    except OSError:
        return 0


def last_change(path: Path) -> float:
    """Newest mtime inside an entry, so a folder that is still being written to never looks old."""
    try:
        newest = path.lstat().st_mtime
    except OSError:
        return 0.0
    if path.is_dir() and not path.is_symlink():
        for root, dirs, files in os.walk(path, onerror=lambda _e: None):
            for name in dirs + files:
                try:
                    newest = max(newest, os.lstat(os.path.join(root, name)).st_mtime)
                except OSError:
                    pass
    return newest


def _remove(path: Path) -> int:
    freed = size_of(path)
    try:
        if path.is_dir() and not path.is_symlink():
            remove_tree_sync(path)
        else:
            path.unlink(missing_ok=True)
    except OSError as exc:
        log.warning("cleanup: could not delete %s: %s", path.name, exc)
        return 0
    return freed if not path.exists() else 0


def clean_dir(folder: Path, keep: Iterable[str] = (), max_age: float | None = None,
              now: float | None = None) -> CleanResult:
    """Delete the entries of `folder` except the names in `keep`; with max_age only entries unchanged for that long."""
    result = CleanResult()
    if not folder.is_dir():
        return result
    keep = set(keep)
    now = time.time() if now is None else now
    for entry in folder.iterdir():
        if entry.name in keep:
            continue
        if max_age is not None and now - last_change(entry) < max_age:
            continue
        freed = _remove(entry)
        if not entry.exists():
            result.removed += 1
            result.freed += freed
    return result


def work_dirs() -> list[Path]:
    dirs = [config.download_dir]
    for extra in (config.temp_dir, config.download_dir / "_tmp"):  # _tmp: fallback when TEMP_DIR isn't writable
        if extra != config.download_dir and extra not in dirs and (extra == config.temp_dir or extra.is_dir()):
            dirs.append(extra)
    return dirs


def setup_temp_dir() -> Path:
    """Create TEMP_DIR and send every tempfile.* call there, so the cleaner sees leftovers of crashed tasks too.
    Falls back to DOWNLOAD_DIR/_tmp when TEMP_DIR can't be created (read-only install folder)."""
    for candidate in (config.temp_dir, config.download_dir / "_tmp"):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / f".w{os.getpid()}"
            probe.write_bytes(b"")
            probe.unlink()
        except OSError:
            continue
        config.temp_dir = candidate
        tempfile.tempdir = str(candidate)
        return candidate
    return Path(tempfile.gettempdir())


# ---------------------------------------------------------------------------- cleaning
def startup_cleanup(keep_task_ids: Iterable[str]) -> CleanResult:
    """Leftovers of crashed tasks: everything except the folders of the tasks that are resuming."""
    keep = set(keep_task_ids) | {"_tmp"}
    result = CleanResult()
    for folder in work_dirs():
        result.add(clean_dir(folder, keep))
    if result.removed:
        log.info("Start-up cleanup: removed %d leftover item(s), freed %s", result.removed, format_size(result.freed))
    return result


def periodic_cleanup(active_task_ids: Iterable[str], max_age: float | None = None) -> CleanResult:
    max_age = config.cleanup_max_age if max_age is None else max_age
    keep = set(active_task_ids) | {"_tmp"}
    result = CleanResult()
    for folder in work_dirs():
        result.add(clean_dir(folder, keep, max_age))
    if result.removed:
        log.info("Cleanup: removed %d old item(s), freed %s", result.removed, format_size(result.freed))
    return result


def clean_bot_api_dir(folder: Path, max_age: float = BOT_API_MAX_AGE, now: float | None = None) -> CleanResult:
    """Files the local Bot API server downloaded (<dir>/<bot>/<type>/<file>), older than max_age. Its own database
    (td.binlog, db.sqlite) sits one level higher and is never touched."""
    result = CleanResult()
    if not folder.is_dir():
        return result
    now = time.time() if now is None else now
    for bot_dir in folder.iterdir():
        if not bot_dir.is_dir():
            continue
        for kind in bot_dir.iterdir():
            if not kind.is_dir():
                continue
            for root, _dirs, files in os.walk(kind):
                for name in files:
                    p = Path(root) / name
                    try:
                        st = p.lstat()
                        if now - st.st_mtime < max_age:
                            continue
                        p.unlink()
                    except OSError:
                        continue
                    result.removed += 1
                    result.freed += st.st_size
    return result


# ---------------------------------------------------------------------------- disk guard
def disk_usage() -> "shutil._ntuple_diskusage":
    target = config.download_dir if config.download_dir.exists() else Path(config.download_dir.anchor or "/")
    return shutil.disk_usage(target)


def free_bytes() -> int:
    try:
        return disk_usage().free
    except OSError:
        return 1 << 62


def low_space() -> bool:
    return config.min_free_disk > 0 and free_bytes() < config.min_free_disk


def attach(bot) -> None:
    global _bot
    _bot = bot


def guard_error() -> str | None:
    """The message for a refused task when the disk is almost full (and an owner notice), else None."""
    if not low_space():
        return None
    _notify_owners()
    from bot.texts import DISK_FULL

    return DISK_FULL


def _notify_owners(force: bool = False) -> None:
    global _last_notice
    if _bot is None or not config.owner_ids:
        return
    now = time.monotonic()
    if not force and _last_notice and now - _last_notice < NOTIFY_EVERY:
        return
    _last_notice = now
    from bot.texts import disk_low_owner
    from bot.utils.helpers import spawn, with_flood_wait

    text = disk_low_owner(format_size(free_bytes()), format_size(config.min_free_disk))
    for owner in config.owner_ids:
        spawn(with_flood_wait(lambda o=owner: _bot.send_message(o, text)), "disk-notice")


async def cleanup_loop(active_ids) -> None:
    """Background job: every 30 minutes delete old files that no task needs, then check the free space."""
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL)
        try:
            await asyncio.to_thread(periodic_cleanup, list(active_ids()))
            if low_space():
                _notify_owners()
        except Exception:  # noqa: BLE001 - housekeeping must never stop the bot
            log.exception("periodic cleanup failed")


# ---------------------------------------------------------------------------- fileforge clean
async def _pending_ids() -> set[str]:
    from bot.db import create_database

    db = create_database(config.mongo_uri, config.mongo_db)
    await db.connect()
    try:
        return {str(d.get("_id")) for d in await db.pending_tasks()}
    finally:
        await db.close()


def manual_clean(pending: set[str], bot_api_dir: Path | None) -> CleanResult:
    result = CleanResult()
    keep = pending | {"_tmp"}
    for folder in work_dirs():
        result.add(clean_dir(folder, keep, MANUAL_MIN_AGE))
    if bot_api_dir is not None:
        result.add(clean_bot_api_dir(bot_api_dir))
    return result


def _main() -> None:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m bot.services.disk")
    ap.add_argument("command", choices=["clean", "usage"])
    ap.add_argument("--bot-api-dir", default="")
    args = ap.parse_args()
    if args.command == "usage":
        u = disk_usage()
        print(f"free {format_size(u.free)} of {format_size(u.total)}; downloads {format_size(size_of(config.download_dir))}"
              f", temp {format_size(size_of(config.temp_dir))}")
        return
    try:
        pending = asyncio.run(_pending_ids())
    except Exception as exc:  # noqa: BLE001 - without the database, keep every task-looking folder
        print(f"note: database unreachable ({exc.__class__.__name__}); only entries older than "
              f"{config.cleanup_max_age // 3600:.0f}h are removed")
        pending = None
    before = free_bytes()
    if pending is None:
        result = CleanResult()
        for folder in work_dirs():
            result.add(clean_dir(folder, {"_tmp"}, config.cleanup_max_age))
    else:
        result = manual_clean(pending, Path(args.bot_api_dir) if args.bot_api_dir else None)
    if pending is None and args.bot_api_dir:
        result.add(clean_bot_api_dir(Path(args.bot_api_dir)))
    after = free_bytes()
    print(f"removed {result.removed} item(s), freed {format_size(result.freed)}; "
          f"free space {format_size(before)} -> {format_size(after)}")


if __name__ == "__main__":
    _main()
