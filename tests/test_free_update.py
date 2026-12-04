"""Original captions, source names, streamable videos, thumbnails, slideshows, flood waits, cleanup on cancel."""
import asyncio
import os
import shutil

import pytest
from aiogram import Bot
from aiogram.methods import SendMediaGroup, SendMessage, SendPhoto

from bot.config import config
from bot.db.database import MemoryDatabase
from bot.queue import dl_task, limits
from bot.queue import pipeline as P
from bot.queue.manager import QueueManager
from bot.queue.task import Task
from bot.services import streamable, uploader
from bot.services import video as V
from bot.services.downloader import gdrive as GD
from bot.services.downloader import hls as H
from bot.services.downloader import social as SO
from bot.utils import proc
from bot.utils.files import remove_tree
from tests.test_handlers import FakeSession

HAS_FFMPEG = shutil.which("ffmpeg") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")


def run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------- captions
def test_build_caption_original_and_template():
    post = "ශ්‍රී ලංකා 🇱🇰 Sunset at Galle <3 #srilanka #travel"
    assert uploader.build_caption(None, "a.mp4", 10, 0, post) == "ශ්‍රී ලංකා 🇱🇰 Sunset at Galle &lt;3 #srilanka #travel"
    assert uploader.build_caption(None, "a.mp4", 10) == "<code>a.mp4</code>"
    tpl = "<b>{filename}</b>\n{original_caption}"
    assert uploader.build_caption(tpl, "a.mp4", 10, 0, post).endswith("Galle &lt;3 #srilanka #travel")
    assert uploader.build_caption(tpl, "a.mp4", 10) == "<b>a.mp4</b>\n"


def test_split_caption_at_word_boundary():
    text = ("word " * 300).strip()
    head, rest = uploader.split_caption(text)
    assert len(head) <= 1024 and not head.endswith(" ") and head.endswith("word")
    assert (head + " " + rest) == text
    head, rest = uploader.split_caption("x" * 1020 + " &amp; tail" * 5)
    assert not head.endswith("&") and "&amp" not in head[-4:]
    assert uploader.split_caption("short") == ("short", "")
    parts = uploader.chunk_text("a " * 5000)
    assert all(len(p) <= 4096 for p in parts) and len(parts) == 3


def test_social_names_captions_thumbnails():
    info = SO.SocialInfo(url="u", title="Video by Kamal", uploader="Kamal", duration=10, ext="mp4", id="123",
                         description="  ගාල්ල කොටුව 🌅 at sunset — best view on the island!!! #srilanka #galle  ")
    assert SO.original_caption(info) == "ගාල්ල කොටුව 🌅 at sunset — best view on the island!!! #srilanka #galle"
    assert SO.file_stem(info, "facebook") == "Video by Kamal"
    tiktok = SO.SocialInfo(url="u", title="ගාල්ල කොටුව 🌅 at sunset — best view on the island!!! #srilanka #galle",
                           uploader="", description="", duration=0, ext="mp4", id="99")
    stem = SO.file_stem(tiktok, "tiktok")
    assert stem.startswith("ගාල්ල කොටුව") and len(stem) <= 60 and "/" not in stem
    empty = SO.SocialInfo(url="u", title="", uploader="", description="", duration=0, ext="mp4", id="777")
    assert SO.file_stem(empty, "pinterest") == "pinterest_777"
    thumb = SO.best_thumbnail({"thumbnails": [{"url": "https://x/s.jpg", "width": 100, "height": 100},
                                              {"url": "https://x/l.jpg", "width": 1080, "height": 1920}]})
    assert thumb == "https://x/l.jpg"
    assert SO.best_thumbnail({"thumbnail": "https://x/t.jpg"}) == "https://x/t.jpg"
    assert GD.large_thumbnail("https://lh3.googleusercontent.com/abc=s220") == "https://lh3.googleusercontent.com/abc=s1280"
    master = "#EXTM3U\n#EXT-X-SESSION-DATA:DATA-ID=\"com.example.poster\",URI=\"poster.jpg\"\n#EXT-X-STREAM-INF:BANDWIDTH=1\na.m3u8\n"
    assert H.parse_master(master, "https://c.com/v/master.m3u8").poster == "https://c.com/v/poster.jpg"


def test_downloaded_name_keeps_real_extension():
    assert dl_task.with_extension_of("ගීතය.mp4", "/t/x.m4a") == "ගීතය.m4a"
    assert dl_task.with_extension_of("Lesson.mkv", "/t/x.mkv") == "Lesson.mkv"
    assert dl_task.with_extension_of("Notes.pdf", "/t/x.bin") == "Notes.pdf"


# ---------------------------------------------------------------------------- streamable + thumbnails
async def _clip(path, extra=(), vcodec=("-c:v", "libx264"), acodec=("-c:a", "aac"), dur=3, src="testsrc2"):
    speed = ["-preset", "ultrafast"] if vcodec[1] == "libx264" else ["-deadline", "realtime", "-cpu-used", "8"]
    await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", f"{src}=size=320x240:rate=25:duration={dur}",
                    "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur}", *vcodec, *speed, *acodec, "-shortest",
                    *extra, str(path)])


@needs_ffmpeg
def test_faststart_remux_and_reencode(tmp_path):
    async def go():
        mp4 = tmp_path / "late moov.mp4"
        await _clip(mp4)  # ffmpeg writes moov at the end unless +faststart
        assert streamable.moov_at_start(str(mp4)) is False
        out = await streamable.ensure_streamable(str(mp4), convert_container=False)
        assert out == str(mp4) and streamable.moov_at_start(out) is True

        mkv = tmp_path / "සිංහල clip.mkv"
        await _clip(mkv)
        assert await streamable.ensure_streamable(str(mkv), convert_container=False) == str(mkv)  # direct links keep
        out = await streamable.ensure_streamable(str(mkv), convert_container=True)
        assert out.endswith("සිංහල clip.mp4") and not mkv.exists() and streamable.moov_at_start(out)
        info = await V.probe(out)
        assert info.video[0]["codec_name"] == "h264"

        webm = tmp_path / "vp9.webm"
        await _clip(webm, vcodec=("-c:v", "libvpx-vp9"), acodec=("-c:a", "libopus"))
        out = await streamable.ensure_streamable(str(webm), convert_container=True)
        info = await V.probe(out)
        assert out.endswith(".mp4") and info.video[0]["codec_name"] == "h264" and info.audio[0]["codec_name"] == "aac"

    run(go())


@needs_ffmpeg
def test_frame_thumbnail_skips_black_start(tmp_path):
    async def go():
        clip = tmp_path / "fade.mp4"
        # 2s black, then colour bars: 10% (0.6s) is black, so the next try (25%) is used
        await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "color=black:size=320x240:duration=2",
                        "-f", "lavfi", "-i", "testsrc2=size=320x240:duration=4", "-filter_complex",
                        "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-c:v", "libx264", "-preset", "ultrafast",
                        str(clip)])
        info = await V.probe(str(clip))
        thumb = await streamable.frame_thumbnail(str(clip), info, str(tmp_path / "t.jpg"))
        assert thumb and streamable._brightness(thumb) >= streamable.DARK_LUMA

    run(go())


# ---------------------------------------------------------------------------- pipeline: social post end to end
@pytest.fixture
def queue_env(tmp_path, monkeypatch):
    limits.reset()
    monkeypatch.setattr(config, "download_dir", tmp_path / "work")
    monkeypatch.setattr(config, "progress_interval", 0.05)
    session = FakeSession()
    bot = Bot("123456:TEST_TOKEN_FOR_UNIT_TESTS_ONLY_xxxxxxxx", session=session)
    db = MemoryDatabase()
    queue = QueueManager(bot, db)
    queue.bot_username = "renamebot"
    sent = []

    async def fake_upload(bot, task, path, opts):
        sent.append((os.path.basename(path), opts, await V.probe(path), os.path.exists(path)))
        return 4242

    monkeypatch.setattr(P.uploader, "upload_telegram", fake_upload)
    return session, db, queue, sent, tmp_path


async def _wait(queue, timeout=60.0):
    for _ in range(int(timeout / 0.05)):
        if not queue.tasks:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("tasks did not finish")


@needs_ffmpeg
def test_social_post_arrives_with_original_caption_and_thumbnail(queue_env, monkeypatch):
    session, db, queue, sent, tmp_path = queue_env
    long_caption = "ගාල්ල 🌅 " + "beautiful sunset by the sea " * 50 + "#srilanka"
    thumbs = []

    async def fake_social(task, url, selector, out_dir, cookies=None, audio_only=False, max_bytes=0):
        os.makedirs(out_dir, exist_ok=True)
        path = os.path.join(out_dir, "Some Title [123].mkv")
        await _clip(path)
        return [path]

    async def fake_source_thumb(url, workdir):
        thumbs.append(url)
        return None  # unreachable source thumbnail -> generated frame

    monkeypatch.setattr(dl_task.S, "download", fake_social)
    monkeypatch.setattr(streamable, "source_thumbnail", fake_source_thumb)

    async def go():
        task = Task(user_id=1, chat_id=1, first_name="T", source="dl", message_id=10, new_name="ගාල්ල 🌅 beautiful.mp4",
                    original_name="x.mp4", link="https://www.tiktok.com/@a/video/1",
                    job={"link": {"url": "https://www.tiktok.com/@a/video/1", "kind": "social", "platform": "tiktok",
                                  "headers": {}},
                         "format": "bv*+ba/b", "original_caption": long_caption, "thumb_url": "https://x/t.jpg",
                         "name_stem": "ගාල්ල 🌅 beautiful"})
        await queue.add(task)
        await _wait(queue)
        return task

    task = run(go())
    assert task.status == "done"
    (name, opts, info, existed), = sent
    assert name == "ගාල්ල 🌅 beautiful.mp4" and existed
    assert info.video[0]["codec_name"] == "h264" and opts.as_document is False
    assert opts.thumb and opts.thumb.endswith("auto_thumb_tg.jpg") and thumbs == ["https://x/t.jpg"]
    assert len(opts.caption) <= 1024 and opts.caption.startswith("ගාල්ල 🌅 beautiful sunset")
    rest = [r for r in session.of(SendMessage) if r.reply_parameters and r.reply_parameters.message_id == 4242]
    assert rest and rest[-1].text.endswith("#srilanka")
    assert (opts.caption + " " + " ".join(r.text for r in rest)).replace("  ", " ").count("#srilanka") == 1
    assert not (config.download_dir / task.id).exists()


@needs_ffmpeg
def test_tiktok_slideshow_album_then_audio(queue_env, monkeypatch):
    session, db, queue, sent, tmp_path = queue_env

    async def fake_images(task, urls, out_dir, title):
        os.makedirs(out_dir, exist_ok=True)
        out = []
        for i, _u in enumerate(urls, 1):
            p = os.path.join(out_dir, f"{title} {i:02d}.jpg")
            await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "testsrc2=size=64x64",
                            "-frames:v", "1", p])
            out.append(p)
        return out

    async def fake_audio(task, url, selector, out_dir, cookies=None, audio_only=False, max_bytes=0):
        os.makedirs(out_dir, exist_ok=True)
        p = os.path.join(out_dir, "sound.m4a")
        await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "sine=duration=1", "-c:a", "aac", p])
        return [p]

    monkeypatch.setattr(dl_task.S, "download_images", fake_images)
    monkeypatch.setattr(dl_task.S, "download", fake_audio)

    async def go():
        task = Task(user_id=1, chat_id=1, first_name="T", source="dl", message_id=10, new_name="slides.jpg",
                    link="https://www.tiktok.com/@a/photo/1",
                    job={"link": {"url": "https://www.tiktok.com/@a/photo/1", "kind": "social", "platform": "tiktok",
                                  "headers": {}}, "images": ["https://i/1", "https://i/2", "https://i/3"],
                         "slideshow_audio": "ba/b", "original_caption": "Three photos #trip", "title": "Trip",
                         "name_stem": "Trip"})
        await queue.add(task)
        await _wait(queue)
        return task

    task = run(go())
    assert task.status == "done"
    album = session.of(SendMediaGroup)[-1]
    assert len(album.media) == 3 and album.media[0].caption == "Three photos #trip" and album.media[1].caption is None
    assert [s[0] for s in sent] == ["Trip.m4a"]  # then the audio
    assert not session.of(SendPhoto)


# ---------------------------------------------------------------------------- flood wait, cleanup, cancel
def test_mtproto_flood_wait_is_retried(monkeypatch):
    calls = []

    class FloodWait(Exception):
        def __init__(self, value):
            super().__init__(f"wait {value}")
            self.value = value

    async def flaky(x):
        calls.append(x)
        if len(calls) < 3:
            raise FloodWait(0)
        return "ok"

    assert run(uploader._flood_retry(flaky, 1)) == "ok" and len(calls) == 3

    async def broken():
        raise ValueError("boom")

    with pytest.raises(ValueError):
        run(uploader._flood_retry(broken))


def test_remove_tree_retries_until_unlocked(tmp_path):
    folder = tmp_path / "work"
    (folder / "sub").mkdir(parents=True)
    (folder / "sub" / "සිංහල.mp4").write_bytes(b"x")
    os.chmod(folder / "sub" / "සිංහල.mp4", 0o444)  # read-only file (Windows refuses to delete it by default)
    assert run(remove_tree(folder)) and not folder.exists()
    assert run(remove_tree(folder))  # already gone


class _Gate:
    """An asyncio.Event created inside the test's event loop."""

    def __init__(self) -> None:
        self.event: asyncio.Event | None = None

    def set_loop_event(self) -> None:
        self.event = asyncio.Event()

    def set(self) -> None:
        self.event.set()

    async def wait(self) -> None:
        await self.event.wait()


@needs_ffmpeg
@pytest.mark.parametrize("stage", ["Download", "Processing", "Upload"])
def test_cancel_in_every_stage_cleans_up(queue_env, monkeypatch, stage):
    session, db, queue, sent, tmp_path = queue_env
    gate = _Gate()

    async def slow_download(bot, task, chat_id, message_id, file_id, dest, size=0):
        await _clip(dest, dur=2)
        task.set_stage("Download", 100)
        if stage == "Download":
            gate.set()
            await asyncio.sleep(30)
        return dest

    async def slow_upload(bot, task, path, opts):
        task.set_stage("Upload", 100)
        if stage == "Upload":
            gate.set()
            await asyncio.sleep(30)
        return 1

    real_run = V.run_ffmpeg

    async def slow_ffmpeg(args, duration, report, total_size=0, cwd=None):
        if stage == "Processing":
            gate.set()
            await asyncio.sleep(30)
        return await real_run(args, duration, report, total_size, cwd)

    monkeypatch.setattr(P, "download_telegram", slow_download)
    monkeypatch.setattr(P.uploader, "upload_telegram", slow_upload)
    monkeypatch.setattr(V, "run_ffmpeg", slow_ffmpeg)

    async def go():
        gate.set_loop_event()
        await db.set_setting(1, "video.enabled", True)
        await db.set_setting(1, "video.speed", 1.5)  # forces a Processing pass
        task = Task(user_id=1, chat_id=1, first_name="T", source="tg", message_id=10, new_name="ගීතය.mp4",
                    original_name="in.mp4", file_size=100, file_id="F")
        await queue.add(task)
        await asyncio.wait_for(gate.wait(), 30)
        assert task.stage == stage
        await queue.cancel(task.id, 1)
        await _wait(queue, 20)
        return task

    task = run(go())
    assert task.status == "cancelled" and sent == []
    assert not (config.download_dir / task.id).exists()


def test_callback_debounce_drops_second_tap():
    from aiogram.types import CallbackQuery, User

    from bot.handlers.middlewares import CallbackDebounceMiddleware

    mw = CallbackDebounceMiddleware(window=5)
    calls = []

    async def handler(event, data):
        calls.append(event.data)

    async def answer(*a, **k):
        return True

    def cb(data):
        q = CallbackQuery(id="1", from_user=User(id=1, is_bot=False, first_name="A"), chat_instance="c", data=data)
        object.__setattr__(q, "answer", answer)
        return q

    async def go():
        for data in ("e:abcd1234:go", "e:abcd1234:go", "dq:ab:0", "dq:ab:0", "m:tg", "m:tg", "bk:x:go", "bk:x:q",
                     "bk:x:q"):
            await mw(handler, cb(data), {})

    run(go())
    assert calls == ["e:abcd1234:go", "dq:ab:0", "m:tg", "m:tg", "bk:x:go", "bk:x:q", "bk:x:q"]


@needs_ffmpeg
def test_sinhala_name_survives_rename_upload_and_caption(queue_env, monkeypatch):
    session, db, queue, sent, tmp_path = queue_env

    async def fake_download(bot, task, chat_id, message_id, file_id, dest, size=0):
        await _clip(dest, dur=1)
        return dest

    monkeypatch.setattr(P, "download_telegram", fake_download)

    async def go():
        await db.set_setting(1, "extra.prefix", "[චැනල්] ")
        task = Task(user_id=1, chat_id=1, first_name="T", source="tg", message_id=10, new_name="[චැනල්] ගීතය 01.mp4",
                    original_name="song.mp4", file_size=100, file_id="F")
        await queue.add(task)
        await _wait(queue)
        return task

    task = run(go())
    assert task.status == "done"
    (name, opts, info, _), = sent
    assert name == "[චැනල්] ගීතය 01.mp4" and opts.caption == "<code>[චැනල්] ගීතය 01.mp4</code>" and info.video
    assert opts.thumb  # a generated, non-black frame
