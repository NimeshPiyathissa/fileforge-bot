"""Editor and downloader tasks through QueueManager + Pipeline (real ffmpeg, local HTTP server, uploads stubbed)."""
import asyncio
import os
import shutil

import pytest
from aiogram import Bot

from bot.config import config
from bot.db.database import MemoryDatabase
from bot.queue import edit_task, limits
from bot.queue import pipeline as P
from bot.queue.manager import QueueManager, _detail
from bot.queue.task import Task
from bot.services import video as V
from bot.services.editor.spec import defaults
from bot.utils import proc
from bot.utils.progress import TaskSnapshot, render_task_block
from tests.test_handlers import FakeSession

HAS_FFMPEG = shutil.which("ffmpeg") is not None


def ed(tool, **kw):
    p = defaults(tool)
    p.update(kw)
    return p


@pytest.fixture
def env(tmp_path, monkeypatch):
    limits.reset()
    monkeypatch.setattr(config, "download_dir", tmp_path / "dl")
    monkeypatch.setattr(config, "progress_interval", 0.05)
    session = FakeSession()
    bot = Bot("123456:TEST_TOKEN_FOR_UNIT_TESTS_ONLY_xxxxxxxx", session=session)
    db = MemoryDatabase()
    queue = QueueManager(bot, db)
    queue.bot_username = "renamebot"
    sent = []
    clip = tmp_path / "clip.mp4"

    async def fake_download(bot, task, chat_id, message_id, file_id, dest, size=0):
        shutil.copyfile(clip, dest)
        task.report(os.path.getsize(dest), os.path.getsize(dest))
        return dest

    async def fake_upload(bot, task, path, opts):
        info = await V.probe(path)
        sent.append(("upload", os.path.basename(path), info, opts))

    async def fake_photo(bot, chat_id, path, reply_to, caption=None):
        sent.append(("photo", os.path.basename(path), None, None))

    async def fake_shots(bot, chat_id, paths, reply_to):
        sent.append(("album", len(paths), None, None))

    monkeypatch.setattr(edit_task, "download_telegram", fake_download)
    monkeypatch.setattr(P, "download_telegram", fake_download)
    monkeypatch.setattr(P.uploader, "upload_telegram", fake_upload)
    monkeypatch.setattr(P.uploader, "send_photo", fake_photo)
    monkeypatch.setattr(P.uploader, "send_screenshots", fake_shots)
    return session, db, queue, sent, clip


async def _clip(path, dur=4):
    await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", f"testsrc2=size=320x240:rate=25:duration={dur}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}", "-c:v", "libx264", "-preset",
                    "ultrafast", "-c:a", "aac", "-shortest", str(path)])


async def _wait(queue, timeout=60.0):
    for _ in range(int(timeout / 0.05)):
        if not queue.tasks:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("tasks did not finish")


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_editor_task_end_to_end(env):
    session, db, queue, sent, clip = env

    async def go():
        await _clip(clip)
        task = Task(user_id=1, chat_id=1, first_name="T", source="edit", message_id=10, new_name="Movie.mp4",
                    original_name="Movie.mp4", file_size=os.path.getsize(clip), file_id="F", media_type="video",
                    job={"edits": {"trim": ed("trim", ranges=[[1, 3]], accurate=True),
                                   "audio": ed("audio", fmt="mp3"), "ss": ed("ss", count=4, grid=True)},
                         "stem": "Movie"})
        await queue.add(task)
        await _wait(queue)
        return task

    task = asyncio.run(go())
    assert task.status == "done"
    kinds = [(k, n) for k, n, _i, _o in sent]
    assert kinds == [("upload", "Movie.mp4"), ("upload", "Movie.mp3"), ("photo", "Movie - Screenshots.jpg")]
    video, audio = sent[0], sent[1]
    assert 1.9 < video[2].duration < 2.2
    assert audio[3].as_document is False and audio[3].title == "Movie"
    assert not os.path.exists(config.download_dir / task.id)  # temp files cleaned up


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_auto_preset_watermark_in_rename_flow(env, monkeypatch):
    session, db, queue, sent, clip = env
    calls = []
    original = edit_task.preset_watermark_pass

    async def spy(src, dst, info, preset, *args):
        calls.append(preset["text"])
        return await original(src, dst, info, preset, *args)

    monkeypatch.setattr(edit_task, "preset_watermark_pass", spy)

    async def go():
        await _clip(clip, dur=2)
        await db.set_setting(1, "wm.auto_preset", True)
        await db.set_setting(1, "editor.wm_preset", ed("wmtext", text="@MyChannel"))
        task = Task(user_id=1, chat_id=1, first_name="T", source="tg", message_id=10, new_name="Renamed.mp4",
                    original_name="orig.mp4", file_size=os.path.getsize(clip), file_id="F", media_type="video")
        await queue.add(task)
        await _wait(queue)
        return task

    task = asyncio.run(go())
    assert task.status == "done"
    (kind, name, info, _opts), = sent
    assert name == "Renamed.mp4" and info.video and 1.9 < info.duration < 2.2
    assert calls == ["@MyChannel"]  # the saved preset was burned in during the normal rename flow


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_failed_edit_reports_reason(env):
    session, db, queue, sent, clip = env

    async def go():
        await _clip(clip, dur=2)
        task = Task(user_id=1, chat_id=1, first_name="T", source="edit", message_id=10, new_name="a.mp4",
                    original_name="a.mp4", file_size=10, file_id="F",
                    job={"edits": {"intro": ed("intro")}, "stem": "a"})
        await queue.add(task)
        await _wait(queue)
        return task

    task = asyncio.run(go())
    assert task.status == "failed"
    from aiogram.methods import EditMessageText, SendMessage

    texts = [r.text for r in session.of(EditMessageText)] + [r.text for r in session.of(SendMessage)]
    assert any("Save an intro or outro clip first" in t for t in texts)


def test_card_detail_lines():
    t = Task(user_id=1, chat_id=1, first_name="T", source="edit", message_id=1, new_name="a.mp4")
    t.stage, t.ff_stats = "Processing", "24.0 fps · 1.50x"
    assert _detail(t) == "<b>Encode:</b> 24.0 fps · 1.50x"
    t.stage, t.segments = "Download", (12, 480)
    assert _detail(t) == "<b>Segments:</b> 12/480"
    t.stage = "Upload"
    assert _detail(t) is None
    snap = TaskSnapshot(index=1, stage="Processing", filename="a.mp4", processed=50, size=100, speed=0, eta=None,
                        elapsed=1, upload="Telegram", engine="Bot API", user_mention="u", user_id=1,
                        cancel_url="https://t.me/x", detail="<b>Encode:</b> 24.0 fps · 1.50x")
    lines = render_task_block(snap).split("\n")
    assert lines[2] == "<b>Encode:</b> 24.0 fps · 1.50x" and lines[3].startswith("<b>Processed:</b>")


def test_ffprogress_parser():
    p = V.FFProgress(100.0)
    assert p.feed("out_time_us=25000000") and p.fraction == 0.25
    p.feed("fps=29.97")
    p.feed("speed=2.5x")
    assert not p.feed("speed=N/A") and p.stats == "30.0 fps · 2.50x"
    assert V.FFProgress(0).feed("out_time_us=5") is False
