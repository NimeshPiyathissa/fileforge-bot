"""Editor input parsers and validators."""
import pytest

from bot.services.editor import menus as M
from bot.services.editor import spec as S


@pytest.mark.parametrize("text,sec", [
    ("90", 90), ("90.5", 90.5), ("1:30", 90), ("00:01:30", 90), ("01:30.250", 90.25), ("1h2m3s", 3723),
    ("10m", 600), ("45s", 45), ("2h", 7200), ("90:00", 5400),
])
def test_parse_time(text, sec):
    assert S.parse_time(text) == pytest.approx(sec)


@pytest.mark.parametrize("bad", ["", "abc", "1:2:3:4", "00:61", "-5"])
def test_parse_time_rejects(bad):
    with pytest.raises(S.EditError):
        S.parse_time(bad)


def test_ranges():
    assert S.parse_range("00:01:30-00:05:00") == (90, 300)
    assert S.parse_range("90 to 300") == (90, 300)
    assert S.parse_range("90–300", duration=200) == (90, 200)
    with pytest.raises(S.EditError, match="after the start"):
        S.parse_range("300-90")
    with pytest.raises(S.EditError, match="after the end"):
        S.parse_range("500-600", duration=200)
    assert S.parse_ranges("2:00-3:00, 0:10-0:50, 0:40-1:00") == [(10, 60), (120, 180)]
    assert S.complement([(10, 60), (120, 180)], 200) == [(0, 10), (60, 120), (180, 200)]
    with pytest.raises(S.EditError, match="At most"):
        S.parse_ranges(",".join(f"{i}-{i + 0.5}" for i in range(25)))


def test_split_values_and_misc():
    assert S.parse_split_value("time", "10m") == 600
    assert S.parse_split_value("at", "40:00, 05:00, 12:30, 05:00") == [300, 750, 2400]
    assert S.parse_split_value("parts", "4") == 4
    assert S.parse_split_value("size", "500MB") == 500 * 1024 * 1024
    with pytest.raises(S.EditError):
        S.parse_split_value("time", "5")
    with pytest.raises(S.EditError):
        S.parse_split_value("parts", "1")
    assert S.parse_color("yellow") == "#FFD400" and S.parse_color("#a1b2c3") == "#A1B2C3"
    with pytest.raises(S.EditError):
        S.parse_color("purple-ish")
    assert S.parse_crop("1281:721:0:0", 1920, 1080) == (1280, 720, 0, 0)
    with pytest.raises(S.EditError, match="outside"):
        S.parse_crop("1920:1080:10:0", 1920, 1080)
    assert S.parse_xy("40x60") == (40, 60)
    assert S.parse_int("80%", 5, 100, "Opacity") == 80
    assert S.parse_target_size("50MB") == 50 * 1024 * 1024
    assert S.parse_lang("SIN") == "sin"
    assert S.atempo_chain(1.25) == ["atempo=1.25"]
    assert S.atempo_chain(4.0) == ["atempo=2", "atempo=2"]
    assert S.fmt_time(5400.5) == "01:30:00.5" and S.ff_time(12.0) == "12"


def test_describe_and_ready():
    assert S.describe("trim", {"mode": "keep", "ranges": [[90, 300]], "accurate": False}) == \
        "Trim: keep range 00:01:30-00:05:00 (fast)"
    assert S.describe("compress", S.defaults("compress")) == "Compress: Balanced (CRF 24), H.264"
    assert S.describe("split", {"by": "size", "value": 500 * 1024 * 1024, "album": False}) == "Split: parts ≤ 500MB"
    assert S.validate_ready("wmtext", S.defaults("wmtext")) == "Set the watermark text first."
    assert S.validate_ready("convert", S.defaults("convert")) is None
    for tool in S.TOOLS:
        assert S.describe(tool, S.defaults(tool))


def test_menu_inputs_parse_with_context():
    ctx = {"duration": 600, "width": 1920, "height": 1080, "audio_tracks": 2, "sub_tracks": 0,
           "p": {"mode": "multi", "by": "at"}}
    assert M.INPUTS[("trim", "ranges")].parse("0:10-0:50, 2:00-3:00", ctx) == [[10, 50], [120, 180]]
    assert M.INPUTS[("split", "value")].parse("05:00, 12:30", ctx) == [300, 750]
    assert M.INPUTS[("audio", "track")].parse("2", ctx) == 1
    with pytest.raises(S.EditError, match="2 audio track"):
        M.INPUTS[("audio", "track")].parse("3", ctx)
    with pytest.raises(S.EditError, match="30 seconds"):
        M.INPUTS[("gif", "range")].parse("0-45", ctx)
    assert M.value_text("split", "value", [300, 750], {"by": "at"}) == "at 00:05:00, 00:12:30"


def test_layouts_reference_valid_choices_and_inputs():
    from bot.keyboards.editor import main_kb, tool_kb

    for tool, rows in M.LAYOUT.items():
        assert tool in S.TOOLS
        for row in rows:
            for item in row:
                if item[0] == "c":
                    assert M.CHOICES[(tool, item[1])][item[2]]
                elif item[0] == "i":
                    assert (tool, item[1]) in M.INPUTS
                elif item[0] == "grid":
                    assert len(M.CHOICES[(tool, item[1])]) == 9
        # every callback fits Telegram's 64-byte limit (btn() raises otherwise)
        tool_kb("abcd1234", tool, S.defaults(tool), True, {"hw": True})
        tool_kb("abcd1234", tool, S.defaults(tool), False)
    labels = [[b.text for b in row] for row in main_kb("abcd1234").inline_keyboard]
    assert labels[0] == ["✂️ Trim / Cut", "🔪 Split"] and labels[9] == ["🧹 Remove Metadata", "🎬 Intro / Outro"]
    assert labels[10] == ["▶️ Process Now"] and labels[11] == ["🗑 Clear Edits", "Close"]
