"""QueueManager + Pipeline with network transfers stubbed: card lifecycle, splitting, failures, cancel."""
import asyncio
import os

import pytest
from aiogram import Bot
from aiogram.methods import DeleteMessage, EditMessageText, SendMessage

from bot.config import config
from bot.db.database import MemoryDatabase
from bot.queue import pipeline as P
from bot.queue.manager import QueueManager
from bot.queue.task import Task
from tests.test_handlers import FakeSession


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "download_dir", tmp_path / "dl")
    monkeypatch.setattr(config, "progress_interval", 0.05)
    session = FakeSession()
    bot = Bot("123456:TEST_TOKEN_FOR_UNIT_TESTS_ONLY_xxxxxxxx", session=session)
    db = MemoryDatabase()
    queue = QueueManager(bot, db)
    queue.bot_username = "renamebot"
    uploads = []

    async def fake_download(bot, task, chat_id, message_id, file_id, dest, size=0):
        task.report(0, size)
        with open(dest, "wb") as fh:
            fh.write(os.urandom(size))
        task.report(size, size)
        await asyncio.sleep(0.15)
        return dest

    async def fake_upload(bot, task, path, opts):
        task.set_stage("Upload", os.path.getsize(path))
        uploads.append((os.path.basename(path), os.path.getsize(path), opts))
        task.report(os.path.getsize(path))

    monkeypatch.setattr(P, "download_telegram", fake_download)
    monkeypatch.setattr(P.uploader, "upload_telegram", fake_upload)
    return session, db, queue, uploads


def _task(name="Notes.bin", size=250_000, **kw):
    return Task(user_id=1, chat_id=1, first_name="THESH", source="tg", message_id=10, new_name=name,
                original_name="orig.bin", file_size=size, file_id="F", **kw)


async def _wait(queue, timeout=10.0):
    for _ in range(int(timeout / 0.05)):
        if not queue.tasks:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("tasks did not finish")


def test_card_created_updated_and_deleted(env):
    session, db, queue, uploads = env

    async def go():
        await queue.add(_task())
        card = session.of(SendMessage)[0]
        assert card.text.startswith("<b>Tasks: 1/20</b>\n\n<b>1. ")
        assert card.reply_parameters.message_id == 10
        assert card.reply_markup.inline_keyboard[0][0].text == "♻️ Refresh"
        await _wait(queue)
        await asyncio.sleep(0.1)
        assert uploads and uploads[0][0] == "Notes.bin" and uploads[0][2].caption == "<code>Notes.bin</code>"
        deleted = {r.message_id for r in session.of(DeleteMessage)}
        assert 1001 in deleted  # FakeSession gave the progress card id 1001
        assert await db.pending_tasks() == []
        assert await db.get_done_today(1) == 1  # "done today" on /start
        assert not os.listdir(config.download_dir)  # temp files cleaned

    asyncio.run(go())


def test_split_non_video_into_numbered_parts(env):
    session, db, queue, uploads = env

    async def go():
        await db.set_setting(1, "tg.split_size", 100_000)
        await db.set_setting(1, "tg.equal_splits", True)
        await queue.add(_task(size=250_000))
        await _wait(queue)
        names = [u[0] for u in uploads]
        assert names == ["Notes.bin.001", "Notes.bin.002", "Notes.bin.003"]
        sizes = [u[1] for u in uploads]
        assert sum(sizes) == 250_000 and max(sizes) - min(sizes) <= 2

    asyncio.run(go())


def test_failure_edits_card(env, monkeypatch):
    session, db, queue, uploads = env

    async def boom(*a, **kw):
        raise RuntimeError("The original file was deleted from the chat")

    monkeypatch.setattr(P, "download_telegram", boom)

    async def go():
        await queue.add(_task())
        await _wait(queue)
        edit = session.of(EditMessageText)[-1]
        assert edit.text == "❌ Task Failed: The original file was deleted from the chat"
        assert [b.text for b in edit.reply_markup.inline_keyboard[0]] == ["Close"]

    asyncio.run(go())


def test_cancel_via_deep_link(env):
    session, db, queue, uploads = env

    async def go():
        t = _task(size=5_000_000)
        await queue.add(t)
        await asyncio.sleep(0.05)
        assert f"start=cancel_{t.id}" in session.of(SendMessage)[0].text
        assert await queue.cancel(t.id, 1)
        await _wait(queue)
        assert any("❌ Task Cancelled" in (r.text or "") for r in session.of(SendMessage))
        assert not uploads

    asyncio.run(go())


def test_resolve_upload_falls_back_to_telegram():
    from bot.db.models import default_settings

    s = default_settings()
    s["default_upload"] = "Gdrive API"
    assert P.resolve_upload(s, False, False) == "Telegram"
    s["cloud"]["use_own"] = True
    assert P.resolve_upload(s, False, True) == "Gdrive API"
    s["default_upload"] = "Rclone"
    assert P.resolve_upload(s, True, False) == "Rclone"
