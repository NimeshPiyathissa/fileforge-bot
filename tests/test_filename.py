import pytest

from bot.utils.filename import (
    apply_template, build_final_name, is_extension_allowed, parse_duration, parse_name, parse_pages, parse_size,
    parse_track_list, sanitize_filename, split_ext, validate_filename, validate_regex_rules,
)


@pytest.mark.parametrize("name", [
    "Inorganic RB 1 EM.pdf", "movie.mkv", "Show S01E02 1080p.mp4", "a.mp3", "archive.tar.gz", "x.7z", "clip.3gp",
    "Name With Spaces.MKV",
])
def test_valid_filenames(name):
    assert validate_filename(name)


@pytest.mark.parametrize("name", [
    "", None, "noextension", ".mkv", "file.", "file.123", "multi\nline.mkv", "a" * 300 + ".mkv", "...mkv", "x.toolongext",
])
def test_invalid_filenames(name):
    assert not validate_filename(name)


def test_split_ext():
    assert split_ext("a.b.mkv") == ("a.b", "mkv")
    assert split_ext("noext") == ("noext", "")


def test_sanitize():
    assert "/" not in sanitize_filename("a/b\\c.mkv")
    assert sanitize_filename("  a   b.mkv ") == "a b.mkv"
    long = sanitize_filename("x" * 400 + ".mkv")
    assert long.endswith(".mkv") and len(long.encode()) <= 255


def test_parse_name_series():
    info = parse_name("The.Show.S02E05.1080p.WEB-DL.x264.mkv")
    assert (info.title, info.season, info.episode, info.quality, info.ext) == ("The Show", "02", "05", "1080p", "mkv")
    assert not info.is_movie


def test_parse_name_movie():
    info = parse_name("Great.Movie.2021.720p.BluRay.mp4")
    assert (info.title, info.year, info.quality) == ("Great Movie", "2021", "720p")
    assert info.is_movie


def test_apply_template():
    assert apply_template("{title} S{season}E{episode} [{quality}].{ext}",
                          "The.Show.S02E05.1080p.mkv") == "The Show S02E05 [1080p].mkv"
    assert apply_template("{title} ({year})", "Great.Movie.2021.720p.mp4") == "Great Movie (2021).mp4"
    assert apply_template("{title} {unknown}.{ext}", "a.mkv").endswith(".mkv")


def test_build_final_name_rules():
    extra = {"simple": "www.site.com\n_ => .", "regex": r"\[.*?\] =>", "prefix": "[CH] ", "suffix": " @ch"}
    assert build_final_name("[tag] www.site.com my_movie.mkv", extra) == "[CH] my.movie @ch.mkv"
    assert build_final_name("plain.mp4", {}) == "plain.mp4"


def test_regex_validation():
    assert validate_regex_rules("(ok) => x") is None
    assert validate_regex_rules("(bad => x") is not None


def test_extension_filters():
    assert is_extension_allowed("a.mkv", {"included_ext": "mkv, mp4"})
    assert not is_extension_allowed("a.txt", {"included_ext": "mkv, mp4"})
    assert not is_extension_allowed("a.nfo", {"excluded_ext": "nfo"})
    assert is_extension_allowed("a.mkv", {})


def test_value_parsers():
    assert parse_size("1GB") == 1024 ** 3
    assert parse_size("500MB") == 500 * 1024 ** 2
    assert parse_size("1.95gb") == int(1.95 * 1024 ** 3)
    assert parse_size("500") == 500 * 1024 ** 2
    assert parse_size("abc") is None
    assert parse_duration("10m") == 600
    assert parse_duration("1h30m") == 5400
    assert parse_duration("600") == 600
    assert parse_duration("01:30:00") == 5400
    assert parse_duration("nope") is None
    assert parse_pages("1,3,5-7") == [1, 3, 5, 6, 7]
    assert parse_pages("0") is None
    assert parse_pages("5-2") is None
    assert parse_track_list("eng, hin") == ["eng", "hin"]
    assert parse_track_list("0,2") == ["0", "2"]
    assert parse_track_list("english") is None
