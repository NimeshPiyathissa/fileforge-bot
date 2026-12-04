"""Snapshot tests: every screen's text must match the reference strings exactly."""
import pytest
from aiogram.enums import ButtonStyle

from bot import keyboards as K
from bot import texts as T
from bot.commands import COMMANDS
from bot.db.models import default_settings, set_path
from bot.texts.screens import ScreenContext, render
from tests.conftest import MENTION


def ctx(**overrides) -> ScreenContext:
    s = default_settings()
    s["default_upload"] = "Gdrive API"
    for path, value in overrides.items():
        set_path(s, path.replace("__", "."), value)
    return ScreenContext(mention=MENTION, settings=s)


def labels(markup):
    return [[b.text for b in row] for row in markup.inline_keyboard]


def styles(markup):
    return [[b.style for b in row] for row in markup.inline_keyboard]


def all_buttons(markup):
    return [b for row in markup.inline_keyboard for b in row]


# ---------------------------------------------------------------------------- /start
def test_start_home_screen():
    assert T.home(MENTION, "4GB", 3, 1) == (
        f"👋 Hi {MENTION}!\n\n"
        "<b>FileForge</b> — rename, edit and download files, free for everyone.\n\n"
        "<b>What I can do</b>\n"
        "✏️ Rename any file up to 4GB\n"
        "🎬 Edit videos — trim, split, merge, watermark, compress, extract audio\n"
        "📥 Download direct links &amp; m3u8 streams\n"
        "📱 Facebook · TikTok · Pinterest downloads with the original caption\n"
        "📁 Google Drive files &amp; folders · 📦 Bulk links\n\n"
        "<b>How to start</b>\n"
        "Just send me a file or a link 👇\n\n"
        "<b>Your stats:</b> 3 done today · 1 in queue"
    )
    markup = K.home_kb()
    assert labels(markup) == [
        ["🎬 Video Editor", "📥 Downloader"],
        ["📱 Social Media", "📁 Google Drive"],
        ["📦 Bulk Download", "🔤 Fonts"],
        ["⚙️ Settings", "📋 My Queue"],
        ["❓ Help", "📊 Bot Status"],
    ]
    green, blue = ButtonStyle.SUCCESS, ButtonStyle.PRIMARY
    assert styles(markup) == [[green, green], [green, green], [green, green], [blue, green], [green, green]]
    assert not any(b.url for b in all_buttons(markup))
    assert "Close" not in sum(labels(markup), [])


def test_help_and_settings_from_home():
    assert T.HELP.startswith("<b>❓ Help</b>")
    for section in ("✏️ Rename", "🎬 Video Editor", "📥 Downloader", "📱 Social Media", "📁 Google Drive",
                    "📦 Bulk", "🔤 Fonts"):
        assert f"<b>{section}</b>" in T.HELP
    assert "premium" not in T.HELP.lower() and "/addbot" not in T.HELP and "/upgrade" not in T.HELP
    home_ctx = ctx()
    home_ctx.home = True
    _, markup = render("main", home_ctx)
    assert labels(markup)[-1] == ["⬅️ Back"] and markup.inline_keyboard[-1][0].callback_data == "hm:main"
    _, normal = render("main", ctx())
    assert labels(normal)[-1] == ["Close"]


def test_no_paid_or_custom_bot_text_anywhere():
    import inspect

    from bot import texts

    source = inspect.getsource(texts)
    for word in ("Upgrade", "Premium", "Subscription", "Stars", "custom Telegram bot", "Skip &amp; Continue",
                 "Click To Add Bot"):
        assert word not in source, word


# ---------------------------------------------------------------------------- main settings
def test_main_settings_text():
    text, _ = render("main", ctx())
    assert text == (
        f"Settings for {MENTION}\n\n"
        "Default Upload is <b>Gdrive API</b>\n"
        "Using <b>OWNER</b> token/config"
    )


def test_main_settings_keyboard_without_reset():
    c = ctx()
    c.settings = default_settings()  # untouched defaults => no Reset All
    _, markup = render("main", c)
    assert labels(markup) == [
        [f"Default Upload | {c.settings['default_upload']}"],
        ["Watermark Tools", "TG Tools"],
        ["Cloud Tools", "Extra Tools"],
        ["Video Tools", "PDF Tools"],
        ["Sample Video", "Screenshot"],
        ["Import/Export", "Intro Subs"],
        ["Intro Audio"],
        ["Close"],
    ]
    assert all_buttons(markup)[-1].style == ButtonStyle.DANGER
    assert all(b.style == ButtonStyle.SUCCESS for b in all_buttons(markup)[:-1])


def test_main_settings_keyboard_with_reset():
    _, markup = render("main", ctx(tg__spoiler=True))
    assert labels(markup)[5:] == [["Import/Export", "Reset All"], ["Intro Subs"], ["Intro Audio"], ["Close"]]


def test_using_my_config():
    c = ctx(cloud__use_own=True)
    c.has_token = True
    text, _ = render("main", c)
    assert "Using <b>MY</b> token/config" in text


def test_reset_confirm():
    _, markup = render("reset", ctx())
    assert labels(markup) == [["Yes, Reset", "Cancel"]]
    assert all_buttons(markup)[0].style == ButtonStyle.DANGER


# ---------------------------------------------------------------------------- TG tools
def test_tg_tools_text():
    text, _ = render("tg", ctx())
    assert text == (
        f"TG Upload Settings for {MENTION}\n\n"
        "Upload Type is <b>MEDIA</b>\n"
        "Split Size is <b>1.95GB</b>\n"
        "Split Duration is <b>None</b>\n"
        "Equal Splits is <b>Disabled</b>\n"
        "Spoiler Effect is <b>False</b>\n"
        "Caption Above Media is <b>False</b>\n"
        "Upload Chat is <b>None</b>\n"
        "Caption is <b>None</b>"
    )


def test_tg_tools_keyboard():
    _, markup = render("tg", ctx())
    assert labels(markup) == [
        ["Send As Document"],
        ["Thumbnail", "Split Size"],
        ["Split Duration", "Equal Splits"],
        ["Spoiler Effect", "Caption Above Media"],
        ["Add Upload Chat", "Set Caption"],
        ["Back", "Close"],
    ]
    _, markup = render("tg", ctx(tg__as_document=True))
    assert labels(markup)[0] == ["Send As Media"]
    text, _ = render("tg", ctx(tg__as_document=True))
    assert "Upload Type is <b>DOCUMENT</b>" in text


# ---------------------------------------------------------------------------- Extra tools
def test_extra_tools_text():
    text, _ = render("ex", ctx())
    assert text == (
        f"Extra Settings for {MENTION}\n\n"
        "Remove/Replace Words:\n"
        "  - Regex Method is <b>None</b>\n"
        "  - Simple Method is <b>None</b>\n"
        "Prefix is <b>None</b>\n"
        "Suffix is <b>None</b>\n"
        "Metadata is <b>Disabled</b>\n"
        "Attachment is <b>None</b>\n"
        "AutoRename Template is <b>None</b>\n"
        "Movie Template is <b>None</b>\n"
        "Excluded Extensions is <b>None</b>\n"
        "Included Extensions is <b>None</b>\n"
        "File Mode is <b>Rename</b>"  # appended by the editor upgrade; every line above is unchanged
    )


def test_extra_tools_keyboard():
    _, markup = render("ex", ctx())
    assert labels(markup) == [
        ["Remove/Replace Words"],
        ["Set Prefix", "Set Suffix"],
        ["Metadata", "AutoRename"],
        ["Attachment Photo", "Attachment URL"],
        ["Excluded Extensions", "Included Extensions"],
        ["Set Movie Template"],
        ["File Mode | Rename"],  # appended by the editor upgrade
        ["Back", "Close"],
    ]
    _, sub = render("rw", ctx())
    assert labels(sub) == [["Regex Method", "Simple Method"], ["Back", "Close"]]


# ---------------------------------------------------------------------------- PDF tools
def test_pdf_tools_text():
    text, _ = render("pdf", ctx())
    assert text == (
        f"PDF Tools Settings for {MENTION}\n\n"
        "Status: <b>Disabled</b>\n"
        "Active Tools: <b>None</b>\n"
        "Remove Keywords: <b>None</b>\n"
        "Remove Pages: <b>None</b>\n"
        "Watermark: <b>None</b>"
    )


def test_pdf_tools_keyboard_and_ticks():
    _, markup = render("pdf", ctx())
    assert labels(markup) == [
        ["PDF Tools"],
        ["Compress PDF", "Strip Metadata"],
        ["Merge PDFs", "Split PDF"],
        ["Remove Watermark", "Set Remove Keywords"],
        ["Set Remove Pages", "Add Watermark"],
        ["Back", "Close"],
    ]
    text, markup = render("pdf", ctx(pdf__tools=["compress", "split"], pdf__enabled=True))
    assert "Status: <b>Enabled</b>" in text
    assert "Active Tools: <b>Compress PDF, Split PDF</b>" in text
    assert labels(markup)[1] == ["✅ Compress PDF", "Strip Metadata"]
    assert labels(markup)[2] == ["Merge PDFs", "✅ Split PDF"]


# ---------------------------------------------------------------------------- Video tools
def test_video_tools_text():
    text, _ = render("vid", ctx())
    assert text == (
        f"Video Tools Settings for {MENTION}\n\n"
        "Video Tools: <b>Disabled</b>\n"
        "Kept Audio: <b>None</b>\n"
        "Kept Subtitles: <b>None</b>\n"
        "Audio Swap: <b>None</b>\n"
        "Subtitle Swap: <b>None</b>\n"
        "Audio Split: <b>Disabled</b>\n"
        "Video Speed: <code>Normal (1.0x)</code>"
    )


def test_video_tools_keyboard():
    _, markup = render("vid", ctx())
    assert labels(markup) == [
        ["Video Tools"],
        ["Set Kept Audio", "Set Kept Subtitles"],
        ["Set Audio Swap", "Set Subtitle Swap"],
        ["Audio Split", "Video Speed | Normal (1.0x)"],
        ["Back", "Close"],
    ]


# ---------------------------------------------------------------------------- other screens
@pytest.mark.parametrize("section,header", [
    ("wm", "Watermark Tools Settings for"),
    ("cl", "Cloud Tools Settings for"),
    ("smp", "Sample Video Settings for"),
    ("ss", "Screenshot Settings for"),
    ("ie", "Import/Export Settings for"),
    ("isub", "Intro Subs Settings for"),
    ("iaud", "Intro Audio Settings for"),
])
def test_other_screens_follow_pattern(section, header):
    text, markup = render(section, ctx())
    assert text.startswith(f"{header} {MENTION}\n\n")
    last = markup.inline_keyboard[-1]
    assert [b.text for b in last] == ["Back", "Close"]
    assert last[1].style == ButtonStyle.DANGER
    for row in markup.inline_keyboard:
        assert 1 <= len(row) <= 2


def test_every_close_is_red_and_callbacks_fit():
    sections = ["main", "tg", "ex", "rw", "pdf", "vid", "wm", "cl", "clr", "smp", "ss", "ie", "isub", "iaud", "reset"]
    c = ctx()
    c.remotes = ["gdrive", "onedrive"]
    for section in sections:
        _, markup = render(section, c)
        for b in all_buttons(markup):
            if b.text == "Close":
                assert b.style == ButtonStyle.DANGER
            if b.callback_data:
                assert len(b.callback_data.encode()) <= 64


# ---------------------------------------------------------------------------- flows
def test_rename_prompt_exact():
    assert T.rename_prompt("Inorganic RB 1 EM.pdf") == (
        "<b>Manual Rename Mode</b>\n\n"
        "Please send the new filename with a valid extension (e.g., <code>.mkv</code>, <code>.mp4</code>).\n\n"
        "<b>Current Filename:</b> <code>Inorganic RB 1 EM.pdf</code>\n\n"
        "<b>Note:</b> Do not delete the original file from the chat.\n\n"
        "<b>Timeout:</b> 120 Seconds"
    )
    assert T.INVALID_FILENAME == "❌ Invalid filename. Please include a valid extension."


def test_progress_keyboard():
    markup = K.progress_kb("a1b2c3")
    assert labels(markup) == [["♻️ Refresh"]]
    assert markup.inline_keyboard[0][0].style == ButtonStyle.PRIMARY


def test_input_prompt_has_back_remove_and_timeout():
    text = T.input_prompt(MENTION, "tg", "split_size", "<b>1.95GB</b>", "<b>Max:</b> 1.95GB")
    assert text.endswith("Timeout: 60 Seconds")
    assert "<b>Current:</b> <b>1.95GB</b>" in text
    markup = K.input_kb("tg", "split_size")
    assert labels(markup) == [["Back", "Remove"]]
    assert markup.inline_keyboard[0][1].style == ButtonStyle.DANGER


def test_command_menu_order():
    # the bot is free: /upgrade, /my_plan, /transfer and /addbot are gone; the rest keep their order
    assert [c for c, _ in COMMANDS] == [
        "start", "list", "clearall", "help", "features", "settings", "status", "mediainfo", "thumb", "privacy",
        "edit", "dl", "social", "gdrive", "bulk", "fonts",
    ]
    assert dict(COMMANDS)["edit"] == "Video Editor (reply to a video)"
    assert dict(COMMANDS)["dl"] == "Download any direct link or m3u8"
    assert dict(COMMANDS)["social"] == "Facebook, TikTok, Pinterest downloader"
    assert dict(COMMANDS)["gdrive"] == "Google Drive downloader"
    assert dict(COMMANDS)["bulk"] == "Bulk download many links"
    assert dict(COMMANDS)["fonts"] == "Manage watermark fonts"
    assert dict(COMMANDS)["status"] == "or /s Bot Status"
    assert dict(COMMANDS)["clearall"] == "if bot not accepting file"
