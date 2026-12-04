"""Editor, File Mode, downloader, bulk and /fonts flows through the real dispatcher (fake Telegram session)."""
import pytest
from aiogram.enums import ButtonStyle
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, EditMessageText, SendMessage
from aiogram.types import Document, Video

from bot.handlers import editor as editor_handlers
from bot.handlers.state import pending
from bot.queue.bulk import bulk_jobs
from test_handlers import Env, run


@pytest.fixture
def env():
    pending.__init__()
    editor_handlers.sessions.clear()
    bulk_jobs.jobs.clear()
    e = Env()
    bulk_jobs.attach(e.queue, e.db)
    return e


def labels(markup):
    return [[b.text for b in row] for row in markup.inline_keyboard]


def last(env, kind):
    return env.session.of(kind)[-1]


def video_doc(fid="V1"):
    return Video(file_id=fid, file_unique_id=fid + "u", width=1920, height=1080, duration=120,
                 file_name="My Movie.mp4", mime_type="video/mp4", file_size=50_000_000)


def _sid(markup) -> str:
    return markup.inline_keyboard[0][0].callback_data.split(":")[1]


def test_edit_command_needs_a_reply(env):
    async def go():
        await env.message("/edit")
        assert last(env, SendMessage).text == "Reply to a video or audio file with /edit."

    run(go())


def test_editor_stack_edits_and_process_now(env):
    async def go():
        vid = await env.message(video=video_doc())
        await env.message("/edit", reply_to_message=vid)
        menu = last(env, SendMessage)
        assert menu.text.startswith('🎬 Video Editor for <a href="tg://user?id=1">THESH</a>')
        assert "<b>File:</b> <code>My Movie.mp4</code>" in menu.text
        assert "<b>Duration:</b> 00:02:00" in menu.text and "<b>Pending edits:</b> None" in menu.text
        assert menu.reply_parameters.message_id == vid.message_id
        rows = labels(menu.reply_markup)
        assert rows[10] == ["▶️ Process Now"] and menu.reply_markup.inline_keyboard[10][0].style == ButtonStyle.PRIMARY
        assert menu.reply_markup.inline_keyboard[11][1].style == ButtonStyle.DANGER
        sid = _sid(menu.reply_markup)

        await env.press(f"e:{sid}:o:trim", 700)
        assert last(env, EditMessageText).text.startswith("✂️ Trim / Cut for")
        await env.press(f"e:{sid}:s:trim:mode:2", 700)
        assert last(env, AnswerCallbackQuery).text == "Updated ✅"
        await env.press(f"e:{sid}:i:trim:ranges", 700)
        prompt = last(env, EditMessageText)
        assert prompt.text.startswith("Send <b>Trim Range</b> for") and prompt.text.endswith("Timeout: 60 Seconds")
        assert labels(prompt.reply_markup) == [["Back", "Remove"]]
        bad = await env.message("nonsense")
        assert bad.message_id in {r.message_id for r in env.session.of(DeleteMessage)}
        good = await env.message("0:10-0:50, 1:00-1:30")
        assert good.message_id in {r.message_id for r in env.session.of(DeleteMessage)}
        assert "<b>Ranges:</b> 00:00:10-00:00:50, 00:01:00-00:01:30" in last(env, EditMessageText).text

        await env.press(f"e:{sid}:o:compress", 700)
        await env.press(f"e:{sid}:s:compress:preset:2", 700)
        await env.press(f"e:{sid}:m", 700)
        main = last(env, EditMessageText).text
        assert "1. Trim: keep multiple 00:00:10-00:00:50, 00:01:00-00:01:30 (fast)" in main
        assert "2. Compress: Small (CRF 28), H.264" in main

        await env.press(f"e:{sid}:go", 700)
        assert last(env, AnswerCallbackQuery).text == "✅ Added to the queue."
        task = env.started[-1]
        assert task.source == "edit" and task.message_id == vid.message_id and task.file_id == "V1"
        assert task.job["edits"]["trim"]["ranges"] == [[10, 50], [60, 90]]
        assert task.job["edits"]["compress"]["preset"] == "small"
        assert 700 in {r.message_id for r in env.session.of(DeleteMessage)}

    run(go())


def test_editor_upscale_needs_confirmation_and_watermark_preset_saved(env):
    async def go():
        vid = await env.message(video=Video(file_id="V2", file_unique_id="u2", width=1280, height=720, duration=30,
                                            file_name="a.mp4", file_size=1000))
        await env.message("/edit", reply_to_message=vid)
        sid = _sid(last(env, SendMessage).reply_markup)
        await env.press(f"e:{sid}:s:res:h:2", 700)  # 1080p on a 720p video
        ans = last(env, AnswerCallbackQuery)
        assert ans.show_alert and "Allow upscale" in ans.text
        await env.press(f"e:{sid}:i:wmtext:text", 700)
        await env.message("සිංහල චැනලය")
        assert (await env.db.get_settings(1))["editor"]["wm_preset"]["text"] == "සිංහල චැනලය"
        await env.press(f"e:{sid}:go", 700)
        assert env.started[-1].job["edits"]["wmtext"]["text"] == "සිංහල චැනලය"

    run(go())


def test_file_mode_ask_shows_quick_card_then_rename(env):
    async def go():
        await env.db.set_setting(1, "extra.file_mode", "Ask")
        msg = await env.message(video=video_doc("V3"))
        card = last(env, SendMessage)
        assert card.text == "<b>What do you want to do with this file?</b>\n\n<code>My Movie.mp4</code>"
        assert labels(card.reply_markup) == [["✏️ Rename", "🎬 Video Editor"], ["🎵 Extract Audio", "✂️ Split"], ["Close"]]
        assert card.reply_parameters.message_id == msg.message_id
        sid = card.reply_markup.inline_keyboard[0][0].callback_data.split(":")[1]
        await env.press(f"qa:{sid}:r", 800, msg)
        assert "<b>Manual Rename Mode</b>" in last(env, SendMessage).text

    run(go())


def test_file_mode_editor_opens_editor_and_rename_mode_unchanged(env):
    async def go():
        await env.db.set_setting(1, "extra.file_mode", "Editor")
        await env.message(video=video_doc("V4"))
        assert last(env, SendMessage).text.startswith("🎬 Video Editor for")
        await env.db.set_setting(1, "extra.file_mode", "Rename")
        await env.message(video=video_doc("V5"))
        assert "<b>Manual Rename Mode</b>" in last(env, SendMessage).text
        # non-media files never open the editor
        await env.db.set_setting(1, "extra.file_mode", "Editor")
        await env.message(document=Document(file_id="D1", file_unique_id="d1", file_name="notes.pdf", file_size=10))
        assert "<b>Manual Rename Mode</b>" in last(env, SendMessage).text

    run(go())


def test_downloader_home_and_settings(env):
    async def go():
        await env.message("/dl")
        home = last(env, SendMessage)
        assert home.text.startswith('📥 Downloader for <a href="tg://user?id=1">THESH</a>')
        assert "<b>Upload to:</b> Telegram" in home.text
        assert labels(home.reply_markup) == [["🔗 Direct / m3u8", "📱 Social Media"],
                                             ["📁 Google Drive", "📦 Bulk Download"],
                                             ["⚙️ Downloader Settings"], ["Close"]]
        await env.press("dl:set", 900)
        assert last(env, EditMessageText).text == (
            'Downloader Settings for <a href="tg://user?id=1">THESH</a>\n\n'
            "Facebook is <b>ON</b>\nTikTok is <b>ON</b>\nPinterest is <b>ON</b>\nGoogle Drive is <b>ON</b>\n"
            "Direct / m3u8 is <b>ON</b>\n"
            "Default Quality is <b>Best</b>\nConnections is <b>8</b>\nUse aria2c is <b>Auto</b>\n"
            "Auto Rename is <b>Disabled</b>\nSend Caption is <b>True</b>\nBulk Mode is <b>One by one</b>\n"
            "Original Caption is <b>True</b>\nAsk Filename For Links is <b>False</b>")
        settings_rows = labels(last(env, EditMessageText).reply_markup)
        assert settings_rows[:3] == [["📘 Facebook: ✅ ON", "🎵 TikTok: ✅ ON"],
                                     ["📌 Pinterest: ✅ ON", "📁 Gdrive: ✅ ON"], ["🔗 Direct/m3u8: ✅ ON"]]
        await env.press("c:dl:quality", 900)
        assert "Default Quality is <b>1080p</b>" in last(env, EditMessageText).text
        await env.press("t:dl:auto_rename", 900)
        assert "Auto Rename is <b>Enabled</b>" in last(env, EditMessageText).text
        await env.press("dl:soc", 900)
        assert labels(last(env, EditMessageText).reply_markup)[0] == ["📘 Facebook", "🎵 TikTok"]
        await env.press("dl:p:tiktok", 900)
        assert last(env, EditMessageText).text.endswith("Timeout: 120 Seconds")

    run(go())


def test_direct_link_starts_with_the_source_name(env, monkeypatch):
    from bot.services.downloader import direct

    async def fake_probe(url, headers=None):
        return direct.RemoteFile(url, "සිංහල Lesson.mp4", 1000, "video/mp4", True)

    monkeypatch.setattr(direct, "probe", fake_probe)

    async def go():
        msg = await env.message("https://example.com/%E0%B7%83.mp4 | Referer: https://example.com/page")
        assert not any("Manual Rename Mode" in r.text for r in env.session.of(SendMessage))  # no filename question
        task = env.started[-1]
        assert task.source == "dl" and task.new_name == "සිංහල Lesson.mp4" and task.message_id == msg.message_id

        # "Ask Filename For Links" brings the rename prompt back, for links only
        await env.db.set_setting(1, "dl.ask_filename", True)
        await env.message("https://example.com/b.mp4")
        prompt = last(env, SendMessage)
        assert "<b>Manual Rename Mode</b>" in prompt.text and "<code>සිංහල Lesson.mp4</code>" in prompt.text
        await env.message("Lesson 01.mp4")
        task = env.started[-1]
        assert task.source == "dl" and task.new_name == "Lesson 01.mp4"
        assert env.started[0].job["link"] == {"url": "https://example.com/%E0%B7%83.mp4", "kind": "direct",
                                              "platform": None, "headers": {"Referer": "https://example.com/page"}}

    run(go())


def test_bulk_card_and_start(env):
    async def go():
        text = "/bulk https://a.com/1.mp4\nhttps://a.com/1.mp4\nhttps://cdn.x/v/master.m3u8\nnot a link"
        await env.message(text)
        card = last(env, SendMessage)
        assert card.text == (
            '📦 Bulk Download for <a href="tg://user?id=1">THESH</a>\n\n'
            "<b>Links found:</b> 2  (Direct 1 · m3u8 1 · Social 0 · Drive 0 · Invalid 1)\n"
            "<b>Upload to:</b> Telegram\n<b>Duplicates removed:</b> 1")
        assert labels(card.reply_markup) == [["▶️ Start All"], ["🎚 Quality: Best ▾", "🗂 Mode: One by one ▾"],
                                             ["📋 Show List", "Cancel"]]
        bid = card.reply_markup.inline_keyboard[0][0].callback_data.split(":")[1]
        await env.press(f"bk:{bid}:q", 1000)
        assert labels(last(env, EditMessageText).reply_markup)[1][0] == "🎚 Quality: 1080p ▾"
        await env.press(f"bk:{bid}:go", 1000)
        assert [t.source for t in env.started] == ["dl", "dl"]
        assert env.started[1].job["link"]["kind"] == "hls" and env.started[1].job["quality"] == "1080p"
        assert env.started[1].original_name == "master.mp4" or env.started[1].original_name.endswith(".mp4")

        job = bulk_jobs.jobs[bid]
        env.started[0].status = "done"
        env.started[1].status = "failed"
        await bulk_jobs.on_finish(env.started[0], None)
        await bulk_jobs.on_finish(env.started[1], "boom")
        summary = last(env, SendMessage)
        assert "✅ 1 done · ❌ 1 failed" in summary.text and "<code>https://cdn.x/v/master.m3u8</code>" in summary.text
        assert labels(summary.reply_markup) == [["🔁 Retry Failed"], ["Close"]]
        assert job.summary_sent

    run(go())


def test_fonts_screen(env):
    async def go():
        await env.message("/fonts")
        screen = last(env, SendMessage)
        assert screen.text.startswith('🔤 Fonts for <a href="tg://user?id=1">THESH</a>\n\n<b>Selected:</b> ')
        assert "<b>Your fonts:</b> 0   <b>Bot fonts:</b>" in screen.text
        assert labels(screen.reply_markup) == [["➕ Upload Font", "👁 Preview"], ["📚 Bot Fonts", "🗂 My Fonts"],
                                               ["Back", "Close"]]
        await env.press("fo:up", 1100)
        prompt = last(env, EditMessageText)
        assert prompt.text.startswith("Send <b>Font File</b> for") and prompt.text.endswith("Timeout: 60 Seconds")
        assert 1 in pending.inputs and pending.inputs[1].kind == "font"

    run(go())


def test_home_buttons_open_screens_in_place(env):
    async def go():
        await env.message("/start")
        home_id = env.session.sent_ids[id(last(env, SendMessage))]
        for cb, starts in (("hm:dl", "📥 Downloader for"), ("hm:soc", "📱 Social Media Downloader for"),
                           ("hm:fonts", "🔤 Fonts for"), ("hm:set", "Settings for"), ("hm:q", "Queue for"),
                           ("hm:help", "<b>❓ Help</b>"), ("hm:st", "<b>Bot Status</b>"),
                           ("hm:edit", "🎬 <b>Video Editor</b>"), ("hm:gd", "Send the <b>Google Drive Link</b>")):
            await env.press(cb, home_id)
            screen = last(env, EditMessageText)
            assert screen.message_id == home_id and screen.text.startswith(starts), cb
            back = [b for row in screen.reply_markup.inline_keyboard for b in row if "Back" in b.text]
            assert back and back[-1].callback_data == "hm:main", cb
            await env.press("hm:main", home_id)
            assert last(env, EditMessageText).text.startswith("👋 Hi")
        # sub-screens of the home screen also come back, and Close shows home instead of deleting it
        await env.press("hm:set", home_id)
        await env.press("m:tg", home_id)
        await env.press("m:main", home_id)
        assert labels(last(env, EditMessageText).reply_markup)[-1] == ["⬅️ Back"]
        await env.press("m:tg", home_id)
        await env.press("x", home_id)
        assert home_id not in {r.message_id for r in env.session.of(DeleteMessage)}
        assert last(env, EditMessageText).text.startswith("👋 Hi")

    run(go())


def test_platform_switches(env):
    from bot.services import platforms

    async def go():
        await env.message("/dl")
        menu_id = env.session.sent_ids[id(last(env, SendMessage))]
        await env.press("dl:set", menu_id)
        await env.press("t:dl:pf_tiktok", menu_id)
        screen = last(env, EditMessageText)
        assert "TikTok is <b>OFF</b>" in screen.text
        assert labels(screen.reply_markup)[0] == ["📘 Facebook: ✅ ON", "🎵 TikTok: ❌ OFF"]
        await env.press("dl:soc", menu_id)
        assert labels(last(env, EditMessageText).reply_markup)[0][1] == "🚫 TikTok (Off)"
        await env.message("https://vm.tiktok.com/abc/")
        off = last(env, SendMessage)
        assert off.text == "❌ TikTok downloads are turned off. Turn it on in Downloader Settings."
        assert labels(off.reply_markup) == [["⚙️ Open Settings"]]
        assert env.started == []
        # the owner's global switch wins over the user's own setting
        await env.db.set_setting(1, "dl.pf_tiktok", True)
        await platforms.set_admin(env.db, "tiktok", False)
        await env.message("https://vm.tiktok.com/abc/")
        assert last(env, SendMessage).text == "❌ TikTok downloads are turned off by the admin."
        await platforms.set_admin(env.db, "tiktok", True)
        assert await platforms.admin_off(env.db) == set()

    run(go())


def test_expired_buttons_answer_instead_of_failing(env):
    async def go():
        for data in ("e:deadbeef:go", "dq:deadbeef:0", "gd:deadbeef:go", "bk:deadbeef:go", "sk:abc", "up:30",
                     "tr:y:5", "ab:rm", "qa:deadbeef:e"):
            await env.press(data, 1300)
            ans = last(env, AnswerCallbackQuery)
            assert ans.text in {"This menu has expired, send /start"}, data
        assert env.started == []

    run(go())


def test_double_tap_process_now_starts_one_task(env):
    import asyncio

    async def go():
        vid = await env.message(video=video_doc("V9"))
        await env.message("/edit", reply_to_message=vid)
        sid = _sid(last(env, SendMessage).reply_markup)
        await env.press(f"e:{sid}:o:convert", 700)
        await env.press(f"e:{sid}:s:convert:fmt:1", 700)
        await asyncio.gather(env.press(f"e:{sid}:go", 700), env.press(f"e:{sid}:go", 700))
        assert len(env.started) == 1

    run(go())


def test_clearall_resets_editor_bulk_and_prompts(env):
    async def go():
        vid = await env.message(video=video_doc("V8"))
        await env.message("/edit", reply_to_message=vid)
        await env.message("/bulk https://a.com/1.mp4\nhttps://b.com/2.mp4")
        await env.message("/fonts")
        await env.press("fo:up", env.session.sent_ids[id(last(env, SendMessage))])
        assert editor_handlers.sessions and bulk_jobs.jobs and 1 in pending.inputs
        await env.message("/clearall")
        assert not editor_handlers.sessions and not bulk_jobs.jobs and 1 not in pending.inputs

    run(go())
