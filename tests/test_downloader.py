"""Downloader: link detection, bulk parsing, Drive links, filenames, HLS parsing/naming/DRM, yt-dlp choices."""
import pytest

from bot.services.downloader import bulk as B
from bot.services.downloader import direct as D
from bot.services.downloader import gdrive as GD
from bot.services.downloader import hls as H
from bot.services.downloader import social as SO
from bot.services.downloader.detect import classify, dedupe, extract_links, normalize


@pytest.mark.parametrize("url,kind,platform", [
    ("https://example.com/files/movie.mkv", "direct", None),
    ("https://cdn.site.com/hls/master.m3u8?token=1", "hls", None),
    ("https://cdn.site.com/play?file=index.m3u8", "hls", None),
    ("https://cdn.site.com/dash/manifest.mpd", "dash", None),
    ("https://www.facebook.com/watch?v=123", "social", "facebook"),
    ("https://fb.watch/abcDEF/", "social", "facebook"),
    ("https://vm.tiktok.com/ZMabc/", "social", "tiktok"),
    ("https://www.tiktok.com/@u/video/7", "social", "tiktok"),
    ("https://pin.it/3xyz", "social", "pinterest"),
    ("https://www.pinterest.co.uk/pin/123/", "social", "pinterest"),
    ("https://youtu.be/dQw4w9WgXcQ", "social", "other"),
    ("https://www.instagram.com/reel/abc/", "social", "other"),
    ("https://drive.google.com/file/d/1AbCdEfGhIjKl/view", "gdrive", None),
    ("https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKl", "gdrive", None),
    ("magnet:?xt=urn:btih:ABCDEF", "magnet", None),
    ("https://site.org/ubuntu.torrent", "torrent", None),
    ("https://notfacebook.com/video.mp4", "direct", None),
])
def test_classify(url, kind, platform):
    assert classify(url) == (kind, platform)


def test_extract_links_headers_and_trailing_punctuation():
    text = ("Check this: https://a.com/x.mp4, and (https://b.com/y_(1).mkv)\n"
            "https://cdn.c.com/v/master.m3u8 | Referer: https://c.com/watch | Origin: https://c.com | Cookie: secret")
    links = extract_links(text)
    assert [link.url for link in links] == ["https://a.com/x.mp4", "https://b.com/y_(1).mkv",
                                            "https://cdn.c.com/v/master.m3u8"]
    assert links[2].kind == "hls"
    assert links[2].headers == {"Referer": "https://c.com/watch", "Origin": "https://c.com"}  # Cookie is not passed


def test_bulk_parse_dedupe_counts():
    text = "\n".join([
        "https://a.com/1.mp4", "https://A.com/1.mp4/", "https://a.com/1.mp4#frag", "# comment", "",
        "not a link", "https://cdn.x/master.m3u8", "https://vm.tiktok.com/abc", "https://drive.google.com/file/d/1AbCdEfGhIjKl/view",
        "magnet:?xt=urn:btih:ABC&dn=x", "magnet:?xt=urn:btih:abc",
    ])
    parsed = B.parse(text)
    assert len(parsed.links) == 5
    assert parsed.duplicates == 3 and parsed.invalid == 1
    assert parsed.counts == {"direct": 2, "m3u8": 1, "social": 1, "drive": 1}
    assert normalize("HTTPS://Example.COM/a/") == "https://example.com/a"
    assert len(dedupe(extract_links("https://x.com/a https://x.com/a"))) == 1
    assert B.decode_txt("https://ä.com/x\n".encode("utf-16")) .strip() == "https://ä.com/x"


@pytest.mark.parametrize("url,kind,fid", [
    ("https://drive.google.com/file/d/1AbCdEfGhIjKlMn/view?usp=sharing", "file", "1AbCdEfGhIjKlMn"),
    ("https://drive.google.com/open?id=1AbCdEfGhIjKlMn", "file", "1AbCdEfGhIjKlMn"),
    ("https://drive.google.com/uc?export=download&id=1AbCdEfGhIjKlMn", "file", "1AbCdEfGhIjKlMn"),
    ("https://drive.usercontent.google.com/download?id=1AbCdEfGhIjKlMn&export=download", "file", "1AbCdEfGhIjKlMn"),
    ("https://drive.google.com/drive/folders/0BxYzAbCdEfGh?usp=sharing", "folder", "0BxYzAbCdEfGh"),
    ("https://drive.google.com/drive/u/1/folders/0BxYzAbCdEfGh", "folder", "0BxYzAbCdEfGh"),
    ("https://docs.google.com/spreadsheets/d/1SheetIdAbCdEf/edit#gid=0", "doc", "1SheetIdAbCdEf"),
])
def test_drive_links(url, kind, fid):
    link = GD.parse_link(url)
    assert (link.kind, link.id) == (kind, fid)
    if kind == "doc":
        assert GD.DriveFile(fid, "Budget", 0, link.mime).final_name == "Budget.xlsx"


def test_drive_confirm_form_and_quota_text():
    page = ('<form id="download-form" action="https://drive.usercontent.google.com/download" method="get">'
            '<input type="hidden" name="id" value="ID123456789"><input type="hidden" name="export" value="download">'
            '<input type="hidden" name="confirm" value="t"><input type="hidden" name="uuid" value="u-1"></form>')
    assert GD.parse_confirm_form(page, "https://drive.usercontent.google.com/x") == (
        "https://drive.usercontent.google.com/download?id=ID123456789&export=download&confirm=t&uuid=u-1")
    assert "quota" in GD.friendly("downloadQuotaExceeded")
    assert GD._quota_page("Sorry, too many users have viewed or downloaded this file recently")


def test_filenames_keep_sinhala():
    assert D.filename_from("https://x.com/a/%E0%B7%83%E0%B7%92%E0%B6%82%E0%B7%84%E0%B6%BD%20Lesson.mp4", None) == \
        "සිංහල Lesson.mp4"
    assert D.filename_from("https://x.com/dl?id=1",
                           "attachment; filename*=UTF-8''%E0%B6%B4%E0%B7%8F%E0%B6%A9%E0%B6%B8.pdf") == "පාඩම.pdf"
    assert D.filename_from("https://x.com/dl", 'attachment; filename="report:2024?.pdf"') == "report_2024_.pdf"
    assert D.filename_from("https://x.com/", None, "video/mp4") == "download.mp4"
    assert D.plan_ranges(100 * 1024 * 1024, 8)[-1][1] == 100 * 1024 * 1024 - 1
    assert len(D.plan_ranges(5 * 1024 * 1024, 8)) == 1


def test_hls_title_from_percent_encoded_folder():
    lesson = "%E0%B6%B4%E0%B7%85%E0%B6%B8%E0%B7%94%20%E0%B6%B4%E0%B7%8F%E0%B6%A9%E0%B6%B8%3A%20Intro"  # පළමු පාඩම: Intro
    url = f"https://cdn.edu.lk/processed/Course%20A/{lesson}/master.m3u8?sig=1"
    assert H.title_from_url(url) == "පළමු පාඩම Intro"
    assert H.file_name(url) == "පළමු පාඩම Intro.mp4"
    assert H.title_from_url("https://c.com/vod/My%20Movie/hls/720p/index.m3u8") == "My Movie"
    assert H.title_from_url("https://c.com/vod/Trailer_2024.m3u8") == "Trailer_2024"
    assert H.title_from_url("https://c.com/master.m3u8") == "video"


MASTER = """#EXTM3U
#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="aud",NAME="English",LANGUAGE="en",DEFAULT=YES,URI="audio/en.m3u8"
#EXT-X-MEDIA:TYPE=SUBTITLES,GROUP-ID="subs",NAME="Sinhala",LANGUAGE="si",URI="subs/si.m3u8"
#EXT-X-STREAM-INF:BANDWIDTH=1200000,RESOLUTION=854x480,CODECS="avc1.4d401f,mp4a.40.2",AUDIO="aud",SUBTITLES="subs"
480/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=4200000,RESOLUTION=1920x1080,CODECS="avc1.640028,mp4a.40.2",AUDIO="aud",SUBTITLES="subs"
1080/index.m3u8
#EXT-X-STREAM-INF:BANDWIDTH=64000,CODECS="mp4a.40.2"
audio_only.m3u8
"""

MEDIA = """#EXTM3U
#EXT-X-VERSION:3
#EXT-X-TARGETDURATION:10
#EXT-X-MEDIA-SEQUENCE:5
#EXT-X-KEY:METHOD=AES-128,URI="key.bin"
#EXTINF:10.0,
seg0.ts
#EXTINF:10.0,
seg1.ts
#EXT-X-KEY:METHOD=NONE
#EXTINF:4.5,
seg2.ts
#EXT-X-ENDLIST
"""


def test_hls_master_and_quality_picker():
    m = H.parse_master(MASTER, "https://cdn.x/v/master.m3u8")
    assert [(v.height, v.bandwidth) for v in m.variants] == [(1080, 4200000), (480, 1200000), (0, 64000)]
    assert m.variants[0].url == "https://cdn.x/v/1080/index.m3u8"
    assert H.quality_label(m.variants[0], 1240) == "1080p · 4.2 Mbps · ~620.84MB"
    rend = H.audio_rendition(m, m.variants[0])
    assert rend.url == "https://cdn.x/v/audio/en.m3u8" and rend.default
    assert [(r.language, r.url) for r in H.subtitle_renditions(m, m.variants[0])] == [("si", "https://cdn.x/v/subs/si.m3u8")]
    assert H.audio_only_variant(m).url == "https://cdn.x/v/audio/en.m3u8"
    assert H.estimate_size(4_000_000, 100) == 50_000_000


def test_hls_media_playlist_keys_and_iv():
    pl = H.parse_media(MEDIA, "https://cdn.x/v/1080/index.m3u8")
    assert pl.duration == pytest.approx(24.5)
    assert [s.sequence for s in pl.segments] == [5, 6, 7]
    assert pl.segments[0].key == {"method": "AES-128", "uri": "https://cdn.x/v/1080/key.bin", "iv": None}
    assert pl.segments[2].key is None
    assert H._iv_for(pl.segments[1]) == (6).to_bytes(16, "big")


@pytest.mark.parametrize("line,reason", [
    ('#EXT-X-KEY:METHOD=AES-128,URI="k"', None),
    ('#EXT-X-KEY:METHOD=SAMPLE-AES,URI="skd://x",KEYFORMAT="com.apple.streamingkeydelivery"', "drm"),
    ('#EXT-X-KEY:METHOD=SAMPLE-AES-CTR,URI="data:x",KEYFORMAT="urn:uuid:edef8ba9-79d6-4ace-a3c8-27dcd51d21ed"', "drm"),
    ('#EXT-X-SESSION-KEY:METHOD=SAMPLE-AES,KEYFORMAT="com.microsoft.playready",URI="x"', "drm"),
    ('#EXT-X-KEY:METHOD=SAMPLE-AES,URI="k"', "unsupported"),
    ('#EXT-X-KEY:METHOD=NONE', None),
])
def test_hls_drm_detection(line, reason):
    assert H.detect_drm(f"#EXTM3U\n{line}\n#EXTINF:1,\na.ts\n") == reason


def test_aes128_roundtrip():
    from cryptography.hazmat.primitives import padding
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    key, iv = b"k" * 16, (3).to_bytes(16, "big")
    padder = padding.PKCS7(128).padder()
    data = padder.update(b"segment-bytes" * 10) + padder.finalize()
    enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    assert H.decrypt_aes128(enc.update(data) + enc.finalize(), key, iv) == b"segment-bytes" * 10


def test_ytdlp_choices_and_errors():
    info = {"duration": 100, "formats": [
        {"format_id": "a", "vcodec": "none", "acodec": "mp4a", "filesize": 1_000_000},
        {"format_id": "sd", "vcodec": "avc1", "acodec": "none", "height": 360, "tbr": 800},
        {"format_id": "hd", "vcodec": "avc1", "acodec": "none", "height": 720, "filesize": 20_000_000},
        {"format_id": "wm", "vcodec": "h264", "acodec": "aac", "height": 1024, "format_note": "watermarked"},
    ]}
    choices = SO.build_choices(info, "facebook")
    assert [c.label for c in choices] == ["HD · 1024p", "HD · 720p · ~20.03MB", "SD · 360p · ~10.49MB", "🎵 Audio only"]
    assert choices[-1].selector == "ba/b" and choices[-1].audio_only
    tiktok = SO.build_choices(info, "tiktok")[0].selector
    assert tiktok.startswith("bv*[height<=1024][format_note!*=atermark]+ba/b[height<=1024][format_note!*=atermark]/")
    assert SO.friendly_error(Exception("ERROR: [instagram] x: Login required to view this post")).startswith(
        "This content is private")
    with pytest.raises(SO.SocialError):
        SO.validate_cookies(b"not cookies")
    SO.validate_cookies(b"# Netscape HTTP Cookie File\n.site.com\tTRUE\t/\tTRUE\t0\tsid\tabc\n")
