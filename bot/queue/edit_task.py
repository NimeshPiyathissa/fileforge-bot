"""Runs a Video Editor task: download the video and the assets it needs, run the editor pipeline, send outputs."""
from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path
from typing import TYPE_CHECKING

from bot.queue import limits
from bot.queue.task import Task
from bot.services import fonts, image, uploader
from bot.services import video as V
from bot.services.capabilities import caps
from bot.services.downloader import download_telegram
from bot.services.editor import crop as crop_tool
from bot.services.editor import resolution, rotate
from bot.services.editor.graph import Ctx, Graph
from bot.services.editor.pipeline import EditorJob, main_edits
from bot.services.editor.spec import EditError
from bot.services.editor.watermark import overlay_text, text_px
from bot.services import user_limits
from bot.utils.filename import split_ext
from bot.utils.helpers import quote, with_flood_wait

if TYPE_CHECKING:
    from bot.queue.pipeline import Pipeline, Prepared

log = logging.getLogger(__name__)


def _ext(name: str, fallback: str = "bin") -> str:
    ext = split_ext(name or "")[1].lower()
    return ext if ext and len(ext) <= 5 and ext.isalnum() else fallback


async def fetch_asset(pipe: "Pipeline", task: Task, asset: dict, dest: str) -> str:
    """Download a file the user sent for the editor (logo, subtitle, music, clip...)."""
    sub = Task(user_id=task.user_id, chat_id=asset.get("chat_id") or task.chat_id, first_name=task.first_name,
               source="tg", message_id=asset.get("message_id") or 0, new_name="")
    sub.cancel_event = task.cancel_event
    path = await download_telegram(pipe.bot, sub, asset.get("chat_id") or task.chat_id, asset.get("message_id") or 0,
                                   asset.get("file_id"), dest, int(asset.get("size") or 0))
    if path != dest and os.path.exists(path):
        shutil.move(path, dest)
    return dest


def output_height(edits: dict, w: int, h: int) -> int:
    """Frame height after crop / rotate / resolution (the text watermark is sized from it)."""
    g = Graph()
    g.w, g.h, g.v = w, h, "0:v:0"
    if "crop" in edits:
        crop_tool.apply(g, edits["crop"])
    if "rotate" in edits and rotate.swaps_size(int(edits["rotate"].get("rot") or 0)):
        g.w, g.h = g.h, g.w
    if "res" in edits:
        _f, _w, nh = resolution.scale(g.w, g.h, int(edits["res"]["h"]), bool(edits["res"]["upscale"]))
        g.h = nh or g.h
    return g.h or h


async def render_watermark(p: dict, user_doc: dict, settings: dict, frame_h: int, dst: str) -> str:
    font = fonts.resolve(p.get("font") or settings["fonts"]["selected"], user_doc)
    style = fonts.TextStyle(font=font.path, px=text_px(p, frame_h), color=p["color"], opacity=int(p["opacity"]),
                            outline=int(p["outline"]), shadow=bool(p["shadow"]), box=bool(p["box"]))
    return await fonts.render_text_png(p["text"], style, dst)


async def preset_watermark_pass(src: str, dst: str, info: V.MediaInfo, preset: dict, user_doc: dict,
                                settings: dict, workdir: str, report) -> bool:
    """'Auto-apply to every video': the saved text watermark preset on a renamed video (one encode)."""
    if not info.is_video or not preset.get("text"):
        return False
    png = os.path.join(workdir, "preset_wm.png")
    await render_watermark(preset, user_doc, settings, info.height, png)
    g = Graph()
    g.w, g.h = info.width, info.height
    g.add_input(src)
    g.v = "0:v:0"
    idx = g.add_input(png)
    overlay_text(g, idx, preset)
    ext = V.ext_of(dst)
    args = [*g.input_args(), "-filter_complex", g.filtergraph, "-map", f"[{g.v}]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "copy"]
    if ext in V.MP4_LIKE:
        args += ["-map", "0:s?", "-c:s", "mov_text", "-movflags", "+faststart"]
    else:
        args += ["-map", "0:s?", "-c:s", "copy", "-map", "0:t?"]
    args.append(dst)
    await V.run_ffmpeg(args, info.duration, report)
    return True


async def run_edit(pipe: "Pipeline", task: Task, prep: "Prepared", workdir: Path) -> None:
    job = task.job
    edits: dict = {k: dict(v) for k, v in (job.get("edits") or {}).items()}
    s = prep.settings
    user_doc = await pipe.db.get_user(task.user_id) or {}
    await fonts.ensure_local(pipe.bot, user_doc)
    plan = user_limits.current()
    work = str(workdir)
    src_ext = _ext(task.original_name, "mp4")
    src = f"in.{src_ext}"

    # main video
    task.set_stage("Download", task.file_size)
    path = await download_telegram(pipe.bot, task, task.chat_id, task.message_id, task.file_id,
                                   os.path.join(work, src), task.file_size)
    if os.path.abspath(path) != os.path.abspath(os.path.join(work, src)):
        shutil.move(path, os.path.join(work, src))
    info = await V.probe(os.path.join(work, src))
    if not info.streams:
        raise EditError("❌ This file can't be read as a video.")
    if info.duration > plan.max_edit_duration:
        from bot.texts.editor import TOO_LONG
        from bot.utils.progress import format_time

        raise EditError(TOO_LONG.format(limit=format_time(plan.max_edit_duration)))

    # the saved text watermark preset is applied automatically when enabled
    preset = s["editor"].get("wm_preset")
    if s["wm"].get("auto_preset") and preset and preset.get("text") and "wmtext" not in edits and (
            main_edits(edits) or "split" in edits):
        edits["wmtext"] = dict(preset)

    assets: dict = {}
    asset_info: dict = {}
    m = edits.get("merge") or {}
    if m.get("items"):
        names = []
        for i, item in enumerate(m["items"], 1):
            name = f"m{i}.{_ext(item.get('name', ''), src_ext)}"
            await fetch_asset(pipe, task, item, os.path.join(work, name))
            names.append(name)
        assets["merge"] = names
        asset_info["merge"] = [await V.probe(os.path.join(work, n)) for n in names]
    if m.get("audio"):
        name = f"maudio.{_ext(m['audio'].get('name', ''), 'm4a')}"
        assets["merge_audio"] = await _asset(pipe, task, m["audio"], work, name)
    at = edits.get("atools") or {}
    if at.get("music"):
        assets["music"] = await _asset(pipe, task, at["music"], work, f"music.{_ext(at['music'].get('name', ''), 'm4a')}")
    lg = edits.get("wmlogo") or {}
    if lg.get("file"):
        raw = await _asset(pipe, task, lg["file"], work, "logo_src")
        assets["logo"] = await _to_png(os.path.join(work, raw), os.path.join(work, "logo.png"))
    sb = edits.get("subs") or {}
    if sb.get("file") and sb.get("mode") in {"soft", "burn"}:
        ext = _ext(sb["file"].get("name", ""), "srt")
        assets["subs"] = await _asset(pipe, task, sb["file"], work, f"subs.{ext}")
        if sb.get("mode") == "burn":
            font = fonts.resolve(sb.get("font") or s["fonts"]["selected"], user_doc)
            os.makedirs(os.path.join(work, "subfonts"), exist_ok=True)
            if os.path.exists(font.path):
                shutil.copyfile(font.path, os.path.join(work, "subfonts", "font" + Path(font.path).suffix.lower()))
                assets["sub_family"] = fonts.family_name(font.path)
    if "intro" in edits:
        for key in ("intro", "outro"):
            clip = s["editor"].get(key)
            if edits["intro"].get(key) and clip:
                name = f"{key}.{_ext(clip.get('name', ''), 'mp4')}"
                assets[key] = await _asset(pipe, task, clip, work, name)
                asset_info[key] = await V.probe(os.path.join(work, name))
        if not assets.get("intro") and not assets.get("outro"):
            raise EditError("❌ Save an intro or outro clip first (Video Editor → Intro / Outro).")
    if edits.get("wmtext", {}).get("text"):
        frame_h = output_height(edits, info.width, info.height)
        await render_watermark(edits["wmtext"], user_doc, s, frame_h, os.path.join(work, "wm_text.png"))
        assets["wm_text"] = "wm_text.png"

    hw_by_codec = {}
    if s["editor"].get("hw"):
        for codec in ("h264", "h265"):
            enc = caps.hw_encoder(codec)
            if enc:
                hw_by_codec[codec] = enc
    stem = job.get("stem") or split_ext(task.original_name)[0] or "video"
    ctx = Ctx(src=src, info=info, stem=stem, src_ext=src_ext, assets=assets, asset_info=asset_info,
              hw="on" if hw_by_codec else None, hw_by_codec=hw_by_codec,
              display_rotation=caps.display_rotation if caps.detected else True,
              two_pass=plan.two_pass, has_x265=caps.has("libx265") if caps.detected else True,
              has_vp9=caps.has("libvpx-vp9") if caps.detected else True)
    runner = EditorJob(work, edits, ctx, task.report, task.set_stage,
                       encode_slot=lambda: limits.encode_slot(task.user_id, plan.max_encodes),
                       title=stem, artist=None)
    result = await runner.run()
    await send_outputs(pipe, task, prep, workdir, result)


async def _asset(pipe: "Pipeline", task: Task, asset: dict, work: str, name: str) -> str:
    await fetch_asset(pipe, task, asset, os.path.join(work, name))
    return name


async def _to_png(src: str, dst: str) -> str:
    import asyncio

    def convert() -> str:
        from PIL import Image

        with Image.open(src) as im:
            im.convert("RGBA").save(dst, "PNG")
        return os.path.basename(dst)

    return await asyncio.to_thread(convert)


async def send_outputs(pipe: "Pipeline", task: Task, prep: "Prepared", workdir: Path, result) -> None:
    bot = pipe.bot
    s = prep.settings
    tg_dest = task.upload_dest == "Telegram"
    videos = [o.path for o in result.outputs if o.kind == "video"]
    if videos:
        if result.album and tg_dest and len(videos) > 1:
            thumb = await pipe._thumb(s, workdir, videos[0])
            opts = uploader.TgOptions(caption="", thumb=thumb, as_document=bool(s["tg"]["as_document"]),
                                      spoiler=False, caption_above=False, upload_chat=None)
            await uploader.send_album(bot, task, videos, opts)
        else:
            for v in videos:
                task.check_cancelled()
                await pipe._upload(task, prep, workdir, v)
    for o in result.outputs:
        task.check_cancelled()
        if o.kind == "video":
            continue
        if o.kind in {"audio", "gif", "document"}:
            if not tg_dest:
                await pipe._upload(task, prep, workdir, o.path)
                continue
            thumb = None
            cover = os.path.join(str(workdir), "cover.jpg")
            if o.kind == "audio" and os.path.exists(cover):
                thumb = await image.make_tg_thumb(cover, os.path.join(str(workdir), "cover_tg.jpg"))
            name = os.path.basename(o.path)
            opts = uploader.TgOptions(
                caption=uploader.build_caption(s["tg"]["caption"], name, os.path.getsize(o.path)), thumb=thumb,
                as_document=o.kind != "audio", spoiler=False, caption_above=False, upload_chat=s["tg"]["upload_chat"], title=split_ext(name)[0] if o.kind == "audio" else None)
            await uploader.upload_telegram(bot, task, o.path, opts)
        elif o.kind == "sticker":
            await uploader.send_sticker(bot, task.chat_id, o.path, task.message_id)
        elif o.kind == "grid":
            await uploader.send_photo(bot, task.chat_id, o.path, task.message_id)
    shots = [o.path for o in result.outputs if o.kind == "photo"]
    if shots:
        await uploader.send_screenshots(bot, task.chat_id, shots, task.message_id)


async def notify(pipe: "Pipeline", task: Task, text: str) -> None:
    await with_flood_wait(lambda: pipe.bot.send_message(task.chat_id, text, reply_parameters=quote(task.message_id)))
