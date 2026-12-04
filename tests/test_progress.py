from bot.utils.progress import (
    SpeedMeter, TaskSnapshot, format_size, format_speed, format_time, percentage, progress_bar, render_progress_card,
)
from tests.conftest import MENTION


def test_format_size():
    assert format_size(0) == "0B"
    assert format_size(1023) == "1023B"
    assert format_size(1024) == "1KB"
    assert format_size(1536) == "1.5KB"
    assert format_size(229_581) == "224.2KB"
    assert format_size(688_876) == "672.73KB"
    assert format_size(int(1.95 * 1024 ** 3)) == "1.95GB"
    assert format_size(4 * 1024 ** 3) == "4GB"
    assert format_speed(1.2 * 1024 ** 2) == "1.2MB/s"
    assert format_size(None) == "0B"


def test_format_time():
    assert format_time(0) == "0s"
    assert format_time(2) == "2s"
    assert format_time(291) == "4m51s"
    assert format_time(3600) == "1h"
    assert format_time(3725) == "1h2m5s"
    assert format_time(90061) == "1d1h1m1s"
    assert format_time(None) == "-"


def test_progress_bar_twelve_cells_one_decimal():
    assert progress_bar(percentage(229_581, 688_876)) == "[■■■■□□□□□□□□] 33.3%"
    assert progress_bar(0) == "[□□□□□□□□□□□□] 0.0%"
    assert progress_bar(100) == "[■■■■■■■■■■■■] 100.0%"
    assert progress_bar(50) == "[■■■■■■□□□□□□] 50.0%"
    assert progress_bar(99.99) == "[■■■■■■■■■■■■] 99.9%"
    assert progress_bar(150) == "[■■■■■■■■■■■■] 100.0%"
    for pct in range(0, 101, 7):
        bar = progress_bar(pct)
        assert bar.count("■") + bar.count("□") == 12


def test_percentage_guards():
    assert percentage(5, 0) == 0.0
    assert percentage(20, 10) == 100.0


def test_speed_meter():
    m = SpeedMeter()
    m.update(0, now=0.0)
    m.update(1024 * 1024, now=1.0)
    assert m.speed == 1024 * 1024
    m.reset()
    assert m.speed == 0.0


def _snap(i=1, **kw):
    base = dict(index=i, stage="Download", filename="Inorganic RB 1 EM.pdf", processed=229_581, size=688_876,
                speed=1.2 * 1024 ** 2, eta=2, elapsed=3, upload="Telegram", engine="TDLib v1.8.50",
                user_mention=MENTION, user_id=1, cancel_url="https://t.me/renamebot?start=cancel_ab12cd34")
    base.update(kw)
    return TaskSnapshot(**base)


def test_progress_card_snapshot():
    expected = (
        "<b>Tasks: 1/20</b>\n\n"
        "<b>1. Download</b> <code>Inorganic RB 1 EM.pdf</code>\n"
        "[■■■■□□□□□□□□] 33.3%\n"
        "<b>Processed:</b> 224.2KB\n"
        "<b>Size:</b> 672.73KB\n"
        "<b>Speed:</b> 1.2MB/s\n"
        "<b>ETA:</b> 2s\n"
        "<b>Elapsed:</b> 3s\n"
        "<b>Upload:</b> Telegram\n"
        "<b>Engine:</b> TDLib v1.8.50\n"
        f"<b>User:</b> {MENTION} (<code>1</code>)\n"
        '<a href="https://t.me/renamebot?start=cancel_ab12cd34">Cancel Task</a>'
    )
    assert render_progress_card([_snap()], 20) == expected


def test_progress_card_multiple_and_unknown_eta():
    card = render_progress_card([_snap(1), _snap(2, stage="Upload", eta=None)], 20)
    assert card.startswith("<b>Tasks: 2/20</b>\n\n<b>1. Download</b>")
    assert "\n\n<b>2. Upload</b>" in card
    assert "<b>ETA:</b> -" in card


def test_filename_is_escaped_in_card():
    card = render_progress_card([_snap(filename="a<b>&.mkv")], 20)
    assert "<code>a&lt;b&gt;&amp;.mkv</code>" in card
