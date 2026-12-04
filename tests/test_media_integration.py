"""Runs the real ffmpeg / PyMuPDF tooling on generated media. Skipped when ffmpeg is not installed."""
import asyncio
import os
import shutil

import pytest

from bot.db.models import default_settings
from bot.services import pdf
from bot.services import video as V

HAS_FFMPEG = bool(shutil.which(V.FFMPEG) and shutil.which(V.FFPROBE))


def run(coro):
    return asyncio.run(coro)


async def _make_video(path: str) -> None:
    srt = path + ".srt"
    with open(srt, "w", encoding="utf-8") as fh:
        fh.write("1\n00:00:00,000 --> 00:00:02,000\nhello\n")
    from bot.utils import proc

    await proc.run([
        V.FFMPEG, "-hide_banner", "-y",
        "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=880:duration=6",
        "-i", srt,
        "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s",
        "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-c:a", "aac", "-c:s", "srt",
        "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=hin", "-metadata:s:s:0", "language=eng",
        path,
    ])


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_video_passes(tmp_path):
    async def go():
        src = str(tmp_path / "in.mkv")
        await _make_video(src)
        info = await V.probe(src)
        assert info.is_video and len(info.audio) == 2 and len(info.subs) == 1
        reports = []

        # keep only hindi audio + metadata
        out1 = str(tmp_path / "keep.mkv")
        vs = {**default_settings()["video"], "enabled": True, "kept_audio": "hin"}
        assert await V.streams_pass(src, out1, info, vs, "MyChannel", None, lambda d, t: reports.append(d))
        i1 = await V.probe(out1)
        assert [a["tags"]["language"] for a in i1.audio] == ["hin"]
        assert i1.raw["format"]["tags"].get("title") == "MyChannel"
        assert reports

        # swap: hin first, both kept
        out2 = str(tmp_path / "swap.mkv")
        vs = {**default_settings()["video"], "enabled": True, "audio_swap": "hin"}
        await V.streams_pass(src, out2, info, vs, None, None, None)
        i2 = await V.probe(out2)
        assert [a["tags"]["language"] for a in i2.audio] == ["hin", "eng"]

        # speed 2x halves duration
        out3 = str(tmp_path / "fast.mkv")
        await V.speed_pass(src, out3, info, 2.0, None)
        assert abs((await V.probe(out3)).duration - 3) < 0.6

        # intro subtitle adds a default track
        out4 = str(tmp_path / "intro.mkv")
        await V.intro_subs_pass(src, out4, info, "Welcome", 3, str(tmp_path), None)
        assert len((await V.probe(out4)).subs) == 2

        # cover attachment (mkv attachment and mp4 attached_pic)
        cover = str(tmp_path / "cover.jpg")
        await V.screenshots(src, info, 1, str(tmp_path))
        shutil.copy(str(tmp_path / "ss_01.jpg"), cover)
        out5 = str(tmp_path / "cover.mkv")
        await V.streams_pass(src, out5, info, default_settings()["video"], None, cover, None)
        i5 = await V.probe(out5)
        covers = i5.attachments + [s for s in i5.of("video") if (s.get("disposition") or {}).get("attached_pic")]
        assert len(covers) == 1 and len(i5.video) == 1
        out5b = str(tmp_path / "cover.mp4")
        await V.streams_pass(src, out5b, info, default_settings()["video"], None, cover, None)
        i5b = await V.probe(out5b)
        assert any((s.get("disposition") or {}).get("attached_pic") for s in i5b.of("video"))

        # split by time, screenshots, sample, audio split
        parts_dir = tmp_path / "parts"
        parts_dir.mkdir()
        parts = await V.split_by_time(src, 2, str(parts_dir), "Movie.mkv", None, info)
        assert len(parts) >= 2 and all(os.path.basename(p).startswith("Movie.part") for p in parts)
        shots = await V.screenshots(src, info, 3, str(tmp_path))
        assert len(shots) == 3
        sample = await V.sample_video(src, info, 4, 2, str(tmp_path), "Movie")
        assert sample and (await V.probe(sample)).duration > 0
        tracks = await V.split_audio_tracks(src, info, str(tmp_path), "Movie")
        assert len(tracks) == 2 and all(os.path.getsize(t) > 0 for t in tracks)

        # intro audio prepends the clip
        intro = str(tmp_path / "intro.m4a")
        from bot.utils import proc
        await proc.run([V.FFMPEG, "-y", "-f", "lavfi", "-i", "sine=frequency=220:duration=2", intro])
        out6 = str(tmp_path / "introaudio.mkv")
        await V.intro_audio_pass(src, out6, info, intro, None)
        assert (await V.probe(out6)).duration > info.duration + 1.5

        # image watermark overlay
        out7 = str(tmp_path / "wm.mkv")
        wm = {**default_settings()["wm"], "enabled": True, "type": "image"}
        assert await V.watermark_pass(src, out7, info, wm, cover, str(tmp_path), None)
        assert (await V.probe(out7)).is_video

    run(go())


def _make_pdf(path: str, pages: int) -> None:
    import pymupdf as fitz

    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 72), f"Page {i + 1} Confidential text")
    doc.set_metadata({"author": "Someone", "title": "Secret"})
    doc.save(path)


def test_pdf_tools(tmp_path):
    import pymupdf as fitz

    src = str(tmp_path / "in.pdf")
    _make_pdf(src, 25)
    settings = {**default_settings()["pdf"], "enabled": True, "tools": ["compress", "strip", "split"],
                "pages": "1,3,5-7", "keywords": "Confidential", "watermark": "My Channel | 20 | center"}
    assert pdf.needs_processing(settings)
    outs = run(pdf.process_pdf(src, str(tmp_path), "Book.pdf", settings, None))
    assert [os.path.basename(o) for o in outs] == ["Book.part1.pdf", "Book.part2.pdf"]
    total = 0
    for o in outs:
        with fitz.open(o) as d:
            total += d.page_count
            text = d[0].get_text()
            assert "Confidential" not in text
            assert not (d.metadata or {}).get("author")
    assert total == 20

    a, b = str(tmp_path / "a.pdf"), str(tmp_path / "b.pdf")
    _make_pdf(a, 2)
    _make_pdf(b, 3)
    merged = run(pdf.merge_pdfs([a, b], str(tmp_path / "m.pdf")))
    with fitz.open(merged) as d:
        assert d.page_count == 5


def test_image_watermark_and_thumb(tmp_path):
    from PIL import Image

    from bot.services import image

    src = str(tmp_path / "img.png")
    Image.new("RGB", (800, 600), "blue").save(src)
    wm = {**default_settings()["wm"], "enabled": True, "text": "@MyChannel"}
    out = run(image.watermark_image(src, str(tmp_path / "out.png"), wm, None))
    with Image.open(out) as im:
        assert im.size == (800, 600)
    thumb = run(image.make_tg_thumb(src, str(tmp_path / "t.jpg")))
    with Image.open(thumb) as im:
        assert max(im.size) <= 320
    assert os.path.getsize(thumb) <= 200 * 1024
