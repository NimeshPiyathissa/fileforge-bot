"""Disk housekeeping: start-up and periodic cleanup, the Bot API files cleaner, the low-disk guard, /status."""
import asyncio
import os
import time
from pathlib import Path

import pytest

from bot.config import config
from bot.services import disk
from bot import texts as T

HOUR = 3600


def make(path: Path, size: int = 10, age: float = 0.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if age:
        t = time.time() - age
        os.utime(path, (t, t))
    return path


def age_tree(path: Path, age: float) -> None:
    t = time.time() - age
    for root, dirs, files in os.walk(path):
        for name in dirs + files:
            os.utime(os.path.join(root, name), (t, t))
    os.utime(path, (t, t))


@pytest.fixture
def dirs(tmp_path, monkeypatch):
    dl, tmp = tmp_path / "downloads", tmp_path / "temp"
    dl.mkdir()
    tmp.mkdir()
    monkeypatch.setattr(config, "download_dir", dl)
    monkeypatch.setattr(config, "temp_dir", tmp)
    return dl, tmp


def test_startup_cleanup_keeps_resuming_tasks(dirs):
    dl, tmp = dirs
    make(dl / "resume1" / "dl" / "part.mp4", 100)
    make(dl / "crashed" / "out" / "video.mp4", 300)
    make(dl / "probe_1_2" / "head.bin", 50)
    make(dl / "stray.mp4", 20)
    make(tmp / "font_x" / "a.ttf", 30)
    result = disk.startup_cleanup(["resume1"])
    assert sorted(p.name for p in dl.iterdir()) == ["resume1"]
    assert list(tmp.iterdir()) == []
    assert result.removed == 4 and result.freed == 400


def test_periodic_cleanup_only_old_and_inactive(dirs, monkeypatch):
    dl, tmp = dirs
    monkeypatch.setattr(config, "cleanup_max_age", 6 * HOUR)
    make(dl / "old_done" / "out" / "a.mkv", 100)
    age_tree(dl / "old_done", 7 * HOUR)
    make(dl / "active_old" / "dl" / "b.mkv", 100)
    age_tree(dl / "active_old", 9 * HOUR)
    make(dl / "fresh" / "c.mkv", 100)
    # an old folder that is still being written to is not "old"
    make(dl / "busy" / "old.bin", 10)
    age_tree(dl / "busy", 8 * HOUR)
    make(dl / "busy" / "new.bin", 10)
    make(tmp / "ck_cookie.txt", 5, age=7 * HOUR)
    make(tmp / "pv_new.png", 5)
    result = disk.periodic_cleanup(["active_old"])
    assert sorted(p.name for p in dl.iterdir()) == ["active_old", "busy", "fresh"]
    assert [p.name for p in tmp.iterdir()] == ["pv_new.png"]
    assert result.removed == 2 and result.freed == 105


def test_bot_api_files_cleaner_never_touches_the_database(tmp_path):
    root = tmp_path / "telegram-bot-api"
    bot = root / "123456_ABC"  # "<id>:<token>" on the server; ":" is not allowed on Windows
    db_files = [make(bot / "td.binlog", age=5 * HOUR), make(bot / "db.sqlite", age=5 * HOUR)]
    old = make(bot / "documents" / "file_1.mp4", 1000, age=2 * HOUR)
    nested = make(bot / "videos" / "sub" / "file_2.mp4", 500, age=2 * HOUR)
    new = make(bot / "documents" / "file_3.mp4", 70)
    result = disk.clean_bot_api_dir(root)
    assert all(p.exists() for p in db_files) and new.exists()
    assert not old.exists() and not nested.exists()
    assert result.removed == 2 and result.freed == 1500
    assert disk.clean_bot_api_dir(tmp_path / "missing").removed == 0


def test_manual_clean_keeps_pending_and_very_recent(dirs):
    dl, _tmp = dirs
    make(dl / "queued_task" / "x.bin")
    age_tree(dl / "queued_task", 3 * HOUR)
    make(dl / "leftover" / "y.bin", 40)
    age_tree(dl / "leftover", 3 * HOUR)
    make(dl / "pv_now" / "z.png")  # the live bot may be writing this right now
    result = disk.manual_clean({"queued_task"}, None)
    assert sorted(p.name for p in dl.iterdir()) == ["pv_now", "queued_task"]
    assert result.freed == 40


def test_setup_temp_dir_routes_tempfile_and_falls_back(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)
    dl = tmp_path / "downloads"
    blocked = tmp_path / "blocked"
    blocked.write_text("a file, not a folder")
    monkeypatch.setattr(config, "download_dir", dl)
    monkeypatch.setattr(config, "temp_dir", blocked / "temp")
    chosen = disk.setup_temp_dir()
    assert chosen == dl / "_tmp" and config.temp_dir == chosen
    assert Path(tempfile.mkdtemp()).parent == chosen
    assert dl / "_tmp" in disk.work_dirs()


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **_kw):
        self.sent.append((chat_id, text))


def test_disk_guard_refuses_new_tasks_and_tells_the_owner_once(monkeypatch):
    from bot.handlers.files import limit_error

    class Q:
        @staticmethod
        def count(_uid):
            return 0

    bot = FakeBot()
    monkeypatch.setattr(config, "owner_ids", [42])
    monkeypatch.setattr(config, "min_free_disk", 3 * disk.GB)
    monkeypatch.setattr(disk, "_last_notice", 0.0)
    monkeypatch.setattr(disk, "free_bytes", lambda: 1 * disk.GB)
    disk.attach(bot)

    async def go():
        first = await limit_error(None, Q(), 7, 0)
        second = await limit_error(None, Q(), 8, 0)
        await asyncio.sleep(0.05)
        return first, second

    try:
        first, second = asyncio.run(go())
        assert first == second == T.DISK_FULL
        assert len(bot.sent) == 1 and bot.sent[0][0] == 42  # rate-limited: one notice per hour
        assert "Low disk space" in bot.sent[0][1] and "<b>1GB</b>" in bot.sent[0][1] and "fileforge clean" in bot.sent[0][1]
        monkeypatch.setattr(disk, "free_bytes", lambda: 50 * disk.GB)
        assert asyncio.run(limit_error(None, Q(), 7, 0)) is None
        monkeypatch.setattr(config, "min_free_disk", 0)  # 0 turns the guard off
        monkeypatch.setattr(disk, "free_bytes", lambda: 1)
        assert asyncio.run(limit_error(None, Q(), 7, 0)) is None
    finally:
        disk.attach(None)


def test_status_shows_free_space_and_paused_state():
    base = {"cpu": 1, "ram": 2, "disk": 50, "disk_used": "10 GB", "disk_total": "20 GB", "disk_free": "10 GB",
            "uptime": "1m", "active": 0, "queued": 0, "dl": "0", "ul": "0", "engine": "Bot API", "version": "1.0.1",
            "max_size": "2 GB", "max_tasks": 20, "max_bulk": 200, "parallel": 3, "encodes": 1, "max_duration": "6h"}
    text = T.status_text(base)
    assert "<b>Free Space:</b> 10 GB\n" in text and "paused" not in text
    assert "⚠️ new tasks paused" in T.status_text({**base, "disk_low": True})


def test_config_defaults_and_env(monkeypatch):
    from bot.config import Config

    monkeypatch.delenv("CLEANUP_MAX_AGE_HOURS", raising=False)
    monkeypatch.delenv("MIN_FREE_DISK_GB", raising=False)
    c = Config()
    assert c.cleanup_max_age == 6 * HOUR and c.min_free_disk == 3 * disk.GB
    monkeypatch.setenv("CLEANUP_MAX_AGE_HOURS", "1.5")
    monkeypatch.setenv("MIN_FREE_DISK_GB", "0")
    c = Config()
    assert c.cleanup_max_age == 1.5 * HOUR and c.min_free_disk == 0


def test_installer_cleanup_timer_spares_the_bot_api_database():
    text = (Path(__file__).resolve().parent.parent / "install.sh").read_text(encoding="utf-8")
    assert "find $BOTAPI_DATA -mindepth 3 -type f -mmin +60 -delete" in text
    assert "OnUnitActiveSec=30min" in text and "--upgrade-system" in text
    assert "for d in downloads temp sessions logs config font_cache" in text
