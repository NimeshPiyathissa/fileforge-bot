"""Real ffmpeg runs on tiny generated clips (editor) and real downloads from a local HTTP server (HLS + direct)."""
import asyncio
import os
import shutil
from pathlib import Path

import pytest

from bot.queue.task import Task
from bot.services import fonts
from bot.services import video as V
from bot.services.editor.graph import Ctx
from bot.services.editor.pipeline import EditorJob
from bot.services.editor.spec import defaults
from bot.utils import proc

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
NOTO = str(Path(__file__).parent / "data" / "NotoSansSinhala-Bold.ttf")


def run(coro):
    return asyncio.run(coro)


def ed(tool, **kw):
    p = defaults(tool)
    p.update(kw)
    return p


async def make_clip(path, dur=4, size="320x240", rate=25, tone=440):
    await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={rate}:duration={dur}",
                    "-f", "lavfi", "-i", f"sine=frequency={tone}:duration={dur}", "-c:v", "libx264", "-preset",
                    "ultrafast", "-g", str(rate), "-c:a", "aac", "-shortest", str(path)])


async def edit(tmp_path, edits, assets=None, extra_clips=None):
    work = str(tmp_path)
    await make_clip(tmp_path / "in.mp4")
    asset_info = {}
    for key, (name, kwargs) in (extra_clips or {}).items():
        await make_clip(tmp_path / name, **kwargs)
        asset_info.setdefault(key, []).append(await V.probe(str(tmp_path / name)))
    ctx = Ctx(src="in.mp4", info=await V.probe(str(tmp_path / "in.mp4")), stem="සිංහල Clip", src_ext="mp4",
              assets=assets or {}, asset_info=asset_info)
    stages = []
    job = EditorJob(work, edits, ctx, lambda d, t: None, lambda s, t: stages.append(s))
    result = await job.run()
    probed = [(o.kind, os.path.basename(o.path), await V.probe(o.path)) for o in result.outputs]
    return result, probed, stages


def test_trim_and_compress_one_encode(tmp_path):
    _, out, stages = run(edit(tmp_path, {"trim": ed("trim", ranges=[[1, 3]], accurate=True),
                                         "compress": ed("compress", preset="small")}))
    (kind, name, info), = out
    assert kind == "video" and name == "සිංහල Clip.mp4"
    assert 1.9 < info.duration < 2.2
    assert stages == ["Processing"]


def test_split_parts_named_in_order(tmp_path):
    result, out, _ = run(edit(tmp_path, {"split": ed("split", by="parts", value=2, album=True)}))
    assert [n for _, n, _ in out] == ["සිංහල Clip - Part 01.mp4", "සිංහල Clip - Part 02.mp4"]
    assert result.album and all(1.5 < i.duration < 2.5 for _, _, i in out)


def test_merge_different_clips(tmp_path):
    _, out, _ = run(edit(tmp_path, {"merge": ed("merge", items=[{"x": 1}])}, {"merge": ["m1.mp4"]},
                         {"merge": ("m1.mp4", {"dur": 2, "size": "640x360", "rate": 30})}))
    (_, _, info), = out
    assert 5.8 < info.duration < 6.3 and (info.width, info.height) == (320, 240)


def test_extract_audio_mp3_with_cover(tmp_path):
    _, out, _ = run(edit(tmp_path, {"audio": ed("audio", fmt="mp3", br=128)}))
    (kind, name, info), = out
    assert kind == "audio" and name == "සිංහල Clip.mp3"
    assert [s["codec_name"] for s in info.streams] == ["mp3", "mjpeg"]


def test_sinhala_text_watermark_and_logo(tmp_path):
    async def go():
        png = tmp_path / "wm_text.png"
        await fonts.render_text_png("සිංහල චැනලය", fonts.TextStyle(font=NOTO, px=24, outline=2), str(png))
        await proc.run(["ffmpeg", "-hide_banner", "-y", "-f", "lavfi", "-i", "color=c=red@0.6:s=80x40,format=rgba",
                        "-frames:v", "1", str(tmp_path / "logo.png")])
        return await edit(tmp_path, {"wmtext": ed("wmtext", text="සිංහල චැනලය", motion="move", window=[0, 3]),
                                     "wmlogo": ed("wmlogo", file={"x": 1}, pos="tl")},
                          {"wm_text": "wm_text.png", "logo": "logo.png"})

    _, out, _ = run(go())
    (kind, _, info), = out
    assert kind == "video" and info.video and 3.9 < info.duration < 4.2


def test_gif_and_screenshot_grid_only(tmp_path):
    _, out, _ = run(edit(tmp_path, {"gif": ed("gif", range=[0, 1.5]), "ss": ed("ss", count=4, grid=True)}))
    assert [k for k, _, _ in out] == ["gif", "grid"]  # output-only tools: the video itself is not re-sent


# ---------------------------------------------------------------------------- downloads from a local server
@pytest.fixture
def local_site(tmp_path, monkeypatch):
    """aiohttp static server on 127.0.0.1 (the SSRF guard is relaxed for this test only)."""
    from bot.services import downloader
    from bot.services.downloader import direct, hls

    async def allow(url):
        return None

    monkeypatch.setattr(direct, "ensure_public_url", allow)
    monkeypatch.setattr(hls, "ensure_public_url", allow)
    monkeypatch.setattr(downloader, "ensure_public_url", allow)
    root = tmp_path / "site"
    root.mkdir()
    return root


async def _serve(root, coro_fn):
    from aiohttp import web

    app = web.Application()
    app.router.add_static("/", str(root))
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        return await coro_fn(f"http://127.0.0.1:{port}")
    finally:
        await runner.cleanup()


def _task():
    return Task(user_id=1, chat_id=1, first_name="T", source="dl", message_id=1, new_name="")


def test_hls_aes128_download_and_remux(local_site, tmp_path):
    from bot.services.downloader import hls

    folder = local_site / "processed" / "Course" / "පළමු පාඩම"
    folder.mkdir(parents=True)

    async def prepare():
        await make_clip(tmp_path / "src.mp4", dur=4)
        (folder / "enc.key").write_bytes(b"0123456789abcdef")
        (tmp_path / "keyinfo").write_text(f"enc.key\n{folder / 'enc.key'}\n", encoding="utf-8")
        await proc.run(["ffmpeg", "-hide_banner", "-y", "-i", str(tmp_path / "src.mp4"), "-c", "copy",
                        "-hls_time", "1", "-hls_playlist_type", "vod", "-hls_key_info_file", str(tmp_path / "keyinfo"),
                        "-hls_segment_filename", str(folder / "seg%03d.ts"), str(folder / "v720.m3u8")])
        (folder / "master.m3u8").write_text(
            "#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=900000,RESOLUTION=320x240,CODECS=\"avc1.64000d,mp4a.40.2\"\n"
            "v720.m3u8\n", encoding="utf-8")

    run(prepare())

    async def go(base):
        url = f"{base}/processed/Course/{'%E0%B6%B4%E0%B7%85%E0%B6%B8%E0%B7%94%20%E0%B6%B4%E0%B7%8F%E0%B6%A9%E0%B6%B8'}/master.m3u8"
        master, duration = await hls.inspect(url)
        assert 3.5 < duration < 4.5 and master.variants[0].height == 240
        task = _task()
        out = await hls.download(task, url, str(tmp_path / "dl"), hls.file_name(url), None, 4,
                                 master.variants[0].url, None, [])
        return out, task

    out, task = run(_serve(local_site, go))
    assert os.path.basename(out) == "පළමු පාඩම.mp4"
    info = run(V.probe(out))
    assert info.video and info.audio and 3.5 < info.duration < 4.5
    assert task.segments is None and task.processed > 0


def test_direct_multi_connection_download(local_site, tmp_path):
    from bot.services.downloader import direct

    payload = os.urandom(9 * 1024 * 1024 + 123)
    (local_site / "big file.bin").write_bytes(payload)

    async def go(base):
        task = _task()
        path = await direct.download(task, f"{base}/big%20file.bin", str(tmp_path / "dl"), connections=4, aria2="Off")
        return path, task

    path, task = run(_serve(local_site, go))
    assert os.path.basename(path) == "big file.bin"
    assert Path(path).read_bytes() == payload
    assert not os.path.exists(path + ".parts.json") and task.processed == len(payload)


def test_ssrf_guard_blocks_local_addresses():
    from bot.services.downloader import DownloadError, ensure_public_url

    with pytest.raises(DownloadError, match="private"):
        run(ensure_public_url("http://127.0.0.1:8081/bot/getMe"))
