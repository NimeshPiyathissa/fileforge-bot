"""Database, settings model, splitter planning, global limits, migrations, parsers and prompt timeouts."""
import asyncio
import pickle

import pytest

from bot.db.database import MemoryDatabase, utcnow
from bot.db.models import (
    VIDEO_SPEEDS, cycle, default_settings, has_custom_settings, merged_settings, sanitize_import,
)
from bot.handlers.state import Pending, PendingRegistry
from bot.queue.task import Task
from bot.services import crypto
from bot.services.downloader import parse_aria_readout
from bot.services.gdrive import GdriveError, load_user_credentials
from bot.services.pdf import parse_watermark
from bot.services.rclone import list_remotes, parse_stats
from bot.services.splitter import plan_parts
from bot.services.uploader import build_caption
from bot.utils.errors import redact


def run(coro):
    return asyncio.run(coro)


def test_settings_roundtrip_and_reset():
    async def go():
        db = MemoryDatabase()
        await db.ensure_user(1, "THESH")
        s = await db.get_settings(1)
        assert s == default_settings()
        await db.set_setting(1, "tg.spoiler", True)
        await db.set_file(1, "rclone", b"x")
        s = await db.get_settings(1)
        assert s["tg"]["spoiler"] is True and s["tg"]["split_size"] == default_settings()["tg"]["split_size"]
        assert has_custom_settings(s)
        await db.reset_settings(1)
        assert await db.get_settings(1) == default_settings()
        assert await db.get_file(1, "rclone") is None

    run(go())


def test_done_stats_and_tasks():
    async def go():
        db = MemoryDatabase()
        assert await db.get_done_today(1) == 0
        await db.add_done(1)
        await db.add_done(1)
        await db.add_done(2)
        assert await db.get_done_today(1) == 2 and await db.bot_done_today() == 3
        await db.update_user(1, {"stats": {"date": "2000-01-01", "done": 9, "total": 9}})
        assert await db.get_done_today(1) == 0  # a new day starts at 0
        await db.add_done(1)
        assert (await db.get_user(1))["stats"]["total"] == 10
        t = Task(user_id=1, chat_id=1, first_name="a", source="tg", message_id=5, new_name="x.mkv")
        await db.save_task(t.to_doc())
        docs = await db.pending_tasks()
        assert Task.from_doc(docs[0]).new_name == "x.mkv"
        await db.delete_user_tasks(1)
        assert await db.pending_tasks() == []

    run(go())


def test_cycle_and_merge():
    assert cycle(VIDEO_SPEEDS, 1.0) == 1.25
    assert cycle(VIDEO_SPEEDS, 2.0) == 0.5
    assert cycle(VIDEO_SPEEDS, 9) == 0.5
    merged = merged_settings({"tg": {"spoiler": True}})
    assert merged["tg"]["spoiler"] and merged["tg"]["caption"] is None


def test_sanitize_import_drops_unknown_and_bad_types():
    data = {"default_upload": "Hacker", "tg": {"spoiler": "yes", "caption": "hi", "evil": 1},
            "pdf": {"tools": ["compress", "rm -rf"]}, "unknown": 5}
    clean = sanitize_import(data)
    assert clean["default_upload"] == default_settings()["default_upload"]
    assert clean["tg"]["spoiler"] is False and clean["tg"]["caption"] == "hi" and "evil" not in clean["tg"]
    assert clean["pdf"]["tools"] == ["compress"]
    assert "unknown" not in clean


def test_plan_parts():
    gb = 1024 ** 3
    assert plan_parts(1 * gb, 2 * gb, False) == [1 * gb]
    parts = plan_parts(5 * gb, 2 * gb, False)
    assert parts == [2 * gb, 2 * gb, 1 * gb]
    eq = plan_parts(5 * gb, 2 * gb, True)
    assert len(eq) == 3 and sum(eq) == 5 * gb and max(eq) - min(eq) <= 2


def test_global_limits_for_everyone(monkeypatch):
    from bot.config import config
    from bot.services import user_limits

    monkeypatch.setattr(config, "max_file_size_raw", "")
    monkeypatch.setattr(config, "premium_session", "")
    assert user_limits.current().max_size == 2 * 1024 ** 3  # no Premium account: 2GB uploads
    monkeypatch.setattr(config, "premium_session", "session-string")
    assert user_limits.current().max_size == 4 * 1024 ** 3
    monkeypatch.setattr(config, "max_file_size_raw", "1.5GB")
    monkeypatch.setattr(config, "max_video_duration_raw", "90m")
    monkeypatch.setattr(config, "max_bulk_links", 50)
    limits = user_limits.current()
    assert limits.max_size == int(1.5 * 1024 ** 3) and limits.max_edit_duration == 5400
    assert limits.max_bulk == 50 and limits.two_pass and limits.reverse_max_seconds == 5400


def test_migration_drops_plans_and_custom_bots_and_is_idempotent():
    from bot.db.migrations import drop_plans_and_custom_bots, run_all

    async def go():
        db = MemoryDatabase()
        await db.update_user(1, {"plan": {"type": "premium", "expires": utcnow()}, "bot": {"token": b"x"},
                                 "skip_bot_prompt": True, "usage": {"bytes": 5}, "settings": {"tg": {"spoiler": True}}})
        await db.update_user(2, {"first_name": "B"})
        assert await drop_plans_and_custom_bots(db) == 1
        user = await db.get_user(1)
        assert set(user) == {"_id", "created_at", "settings"} and user["settings"]["tg"]["spoiler"]
        assert await drop_plans_and_custom_bots(db) == 0  # safe to run twice
        await db.update_user(3, {"plan": {"type": "premium"}})
        await run_all(db)
        await run_all(db)
        assert "plan" not in await db.get_user(3)
        assert await db.get_kv("migrations") == ["2026-12-free-bot"]

    run(go())


def test_crypto_roundtrip():
    token = crypto.encrypt("123:abc")
    assert token != b"123:abc"
    assert crypto.decrypt_str(token) == "123:abc"


def test_redaction():
    assert "<bot-token>" in redact("token 1234567890:AAEhBP0av28Rk2xxxxxxxxxxxxxxxxxxxxx leaked")


def test_parsers():
    assert parse_aria_readout("[#2089b0 400.0KiB/33.2MiB(1%) CN:1 DL:115.7KiB ETA:4m51s]") == (
        400 * 1024, 33.2 * 1024 ** 2)
    assert parse_stats('{"level":"notice","stats":{"bytes":10,"totalBytes":100,"speed":5}}') == (10.0, 100.0)
    assert parse_stats("not json") is None
    assert list_remotes("[gdrive]\ntype = drive\n\n[od]\ntype = onedrive\n") == ["gdrive", "od"]
    assert parse_watermark("My Channel | 30 | top") == ("My Channel", 0.3, "top")
    assert parse_watermark("Only text") == ("Only text", 0.3, "center")


def test_caption_template():
    assert build_caption(None, "a<b>.mkv", 10) == "<code>a&lt;b&gt;.mkv</code>"
    assert build_caption("{filename} | {size} | {ext}", "x.mkv", 1536) == "x.mkv | 1.5KB | mkv"


def test_restricted_unpickler_blocks_code_execution():
    class Evil:
        def __reduce__(self):
            return (print, ("pwned",))

    with pytest.raises(GdriveError):
        load_user_credentials(pickle.dumps(Evil()))


def test_task_report_and_cancel():
    t = Task(user_id=1, chat_id=1, first_name="a", source="tg", message_id=1, new_name="x.mkv")
    t.set_stage("Download", 100)
    t.report(50)
    assert t.processed == 50
    t.cancel_event.set()
    from bot.queue.task import TaskCancelled

    with pytest.raises(TaskCancelled):
        t.report(60)


def test_pending_timeout_fires_and_cancel():
    async def go():
        reg = PendingRegistry()
        fired = []

        async def on_timeout():
            fired.append(True)

        reg.set_input(Pending("setting", 1, 1, 10), 0.05, on_timeout)
        await asyncio.sleep(0.15)
        assert fired == [True] and 1 not in reg.inputs

        reg.set_rename(Pending("rename", 2, 2, 11), 0.05, on_timeout)
        reg.pop(reg.renames, 2)
        await asyncio.sleep(0.1)
        assert fired == [True]

    run(go())
