"""Task pipeline: Download -> Processing -> Upload."""
from __future__ import annotations

import logging
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

from aiogram import Bot

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.queue.task import Task
from bot.services import crypto, gdrive, image, pdf, rclone, splitter, uploader
from bot.services import video as V
from bot.services.downloader import download_link, download_telegram, fetch_small
from bot.utils.filename import apply_template, build_final_name, is_extension_allowed, sanitize_filename, split_ext
from bot.utils.files import remove_tree
from bot.utils.helpers import quote, with_flood_wait

log = logging.getLogger(__name__)


class PipelineError(RuntimeError):
    pass


@dataclass
class Prepared:
    settings: dict
    rclone_conf: bytes | None
    gdrive_token: bytes | None


def resolve_upload(settings: dict, has_rclone: bool, has_token: bool) -> str:
    """Default Upload with graceful fallback to Telegram when the cloud isn't configured."""
    choice = settings["default_upload"]
    own = settings["cloud"]["use_own"]
    if choice == "Gdrive API" and not ((own and has_token) or gdrive.owner_configured()):
        return "Telegram"
    if choice == "Rclone" and not ((own and has_rclone) or rclone.owner_configured()):
        return "Telegram"
    return choice


async def _prepare(db: BaseDatabase, task: Task) -> Prepared:
    user = await db.get_user(task.user_id) or {}
    settings = await db.get_settings(task.user_id)
    files = user.get("files") or {}
    return Prepared(
        settings=settings,
        rclone_conf=crypto.decrypt(files.get("rclone")),
        gdrive_token=crypto.decrypt(files.get("token")),
    )


async def _fetch_tg_small(bot: Bot, file_id: str, dest: str) -> str | None:
    try:
        await bot.download(file_id, destination=dest)
        return dest if os.path.exists(dest) else None
    except Exception as exc:  # noqa: BLE001
        log.warning("could not fetch %s: %s", dest, exc)
        return None


class Pipeline:
    def __init__(self, bot: Bot, db: BaseDatabase) -> None:
        self.bot = bot
        self.db = db

    async def run(self, task: Task) -> None:
        prep = await _prepare(self.db, task)
        s = prep.settings
        workdir = config.download_dir / task.id
        if task.source != "dl":  # link downloads keep their partial file so a restarted task resumes it
            shutil.rmtree(workdir, ignore_errors=True)
        (workdir / "dl").mkdir(parents=True, exist_ok=True)
        (workdir / "out").mkdir(parents=True, exist_ok=True)
        task.upload_dest = resolve_upload(s, bool(prep.rclone_conf), bool(prep.gdrive_token))
        try:
            if task.source == "edit":
                from bot.queue.edit_task import run_edit

                await run_edit(self, task, prep, workdir)
                await self.db.add_done(task.user_id)
                return
            if task.source in {"dl", "bulkzip"}:
                from bot.queue.dl_task import download_job, send_slideshow

                inputs = await download_job(self, task, prep, workdir)
                if task.job.get("images") and task.upload_dest == "Telegram":
                    await send_slideshow(self, task, prep, workdir, inputs)
                    await self.db.add_done(task.user_id)
                    return
            else:
                inputs = await self._download(task, s, workdir)
            caption = task.job.get("caption") if task.job else None
            original = task.job.get("original_caption") if task.job else None
            for index, (src, final_name) in enumerate(inputs):
                task.check_cancelled()
                outputs, extras = await self._process(task, prep, workdir, src, final_name)
                for out in outputs:
                    await self._upload(task, prep, workdir, out, caption=caption,
                                       original=original if index == 0 else None)
                await self._send_extras(task, prep, workdir, extras)
            await self.db.add_done(task.user_id)
        finally:
            await remove_tree(workdir)

    # ------------------------------------------------------------------ download
    async def _download(self, task: Task, s: dict, workdir: Path) -> list[tuple[str, str]]:
        dl = workdir / "dl"
        if task.source == "tg":
            task.set_stage("Download", task.file_size)
            safe = sanitize_filename(task.original_name or "file")
            path = await download_telegram(self.bot, task, task.chat_id, task.message_id, task.file_id,
                                           str(dl / safe), task.file_size)
            if path.lower().endswith(".torrent") and task.link == "torrent":
                return await self._links(task, s, path, workdir)
            return [(path, task.new_name)]
        if task.source == "merge":
            paths = []
            task.set_stage("Download", task.file_size or 1)
            done = 0.0
            for i, mid in enumerate(task.merge_ids):
                sub = Task(user_id=task.user_id, chat_id=task.chat_id, first_name=task.first_name, source="tg",
                           message_id=mid, new_name="")
                sub.cancel_event = task.cancel_event
                p = await download_telegram(self.bot, sub, task.chat_id, mid, None, str(dl / f"{i:03d}.pdf"))
                done += os.path.getsize(p)
                task.report(done, max(task.file_size, done))
                paths.append(p)
            task.set_stage("Processing", len(paths))
            merged = str(dl / "merged.pdf")
            await pdf.merge_pdfs(paths, merged)
            task.report(len(paths), len(paths))
            return [(merged, task.new_name)]
        if task.source == "link":
            return await self._links(task, s, task.link or "", workdir)
        raise PipelineError(f"Unknown task source {task.source}")

    async def _links(self, task: Task, s: dict, link: str, workdir: Path) -> list[tuple[str, str]]:
        task.set_stage("Download", task.file_size or 0)
        files = await download_link(task, link, str(workdir / "links"))
        out = []
        for path in files:
            name = os.path.basename(path)
            if not is_extension_allowed(name, s["extra"]):
                continue
            if task.auto_name or len(files) > 1:
                template = s["extra"]["autorename"]
                info_movie = s["extra"]["movie_template"]
                from bot.utils.filename import parse_name

                if info_movie and parse_name(name).is_movie:
                    name = apply_template(info_movie, name)
                elif template:
                    name = apply_template(template, name)
            elif task.new_name:
                name = task.new_name
            out.append((path, build_final_name(name, s["extra"])))
        if not out:
            raise PipelineError("No files left after applying the extension filters")
        task.file_size = sum(os.path.getsize(p) for p, _ in out)
        return out

    # ---------------------------------------------------------------- processing
    async def _process(self, task: Task, prep: Prepared, workdir: Path, src: str, name: str
                       ) -> tuple[list[str], dict]:
        s = prep.settings
        out_dir = workdir / "out"
        name = sanitize_filename(name)
        final = str(out_dir / name)
        extras: dict = {"stem": split_ext(name)[0]}
        ext = V.ext_of(name)
        size = os.path.getsize(src)

        # PDF tools
        if ext == "pdf" and pdf.needs_processing(s["pdf"]):
            task.set_stage("Processing", size)
            stage_dir = workdir / "pdf"
            stage_dir.mkdir(exist_ok=True)
            outputs = await pdf.process_pdf(src, str(stage_dir), name,
                                            s["pdf"], lambda d, t: task.report(d * size / max(t, 1), size))
            return [self._move(p, out_dir) for p in outputs], extras

        # Image watermark
        if ext in V.IMAGE_EXTS and s["wm"]["enabled"]:
            task.set_stage("Processing", size)
            wm_img = await self._wm_image(s, workdir)
            await image.watermark_image(src, final, s["wm"], wm_img)
            if not os.path.exists(final):
                shutil.move(src, final)
            task.report(size, size)
            return [final], extras

        is_av = ext in V.VIDEO_EXTS or ext in V.AUDIO_EXTS
        if not is_av:
            shutil.move(src, final)
            return [final], extras

        info = await V.probe(src)
        cur = src
        step = 0

        def next_path() -> str:
            nonlocal step
            step += 1
            d = workdir / f"p{step}"
            d.mkdir(exist_ok=True)
            return str(d / name)

        vs = s["video"]
        ex = s["extra"]
        cover = await self._cover(s, workdir) if info.is_video else None
        nxt = next_path()
        task.set_stage("Processing", size)
        if await V.streams_pass(cur, nxt, info, vs, ex["metadata"], cover, task.report):
            cur = nxt
            info = await V.probe(cur)
        if info.is_video and vs["enabled"] and float(vs["speed"]) != 1.0:
            nxt = next_path()
            task.set_stage("Processing", size)
            await V.speed_pass(cur, nxt, info, float(vs["speed"]), task.report)
            cur, info = nxt, await V.probe(nxt)
        if info.is_video and s["wm"]["enabled"]:
            wm_img = await self._wm_image(s, workdir)
            nxt = next_path()
            task.set_stage("Processing", size)
            if await V.watermark_pass(cur, nxt, info, s["wm"], wm_img, str(workdir), task.report):
                cur, info = nxt, await V.probe(nxt)
        preset = s["editor"].get("wm_preset")
        if info.is_video and s["wm"].get("auto_preset") and preset and preset.get("text"):
            from bot.queue.edit_task import preset_watermark_pass

            nxt = next_path()
            task.set_stage("Processing", size)
            user_doc = await self.db.get_user(task.user_id) or {}
            if await preset_watermark_pass(cur, nxt, info, preset, user_doc, s, str(workdir), task.report):
                cur, info = nxt, await V.probe(nxt)
        if info.is_video and s["isub"]["enabled"] and s["isub"]["text"]:
            nxt = next_path()
            task.set_stage("Processing", size)
            await V.intro_subs_pass(cur, nxt, info, s["isub"]["text"], int(s["isub"]["duration"]), str(workdir),
                                    task.report)
            cur, info = nxt, await V.probe(nxt)
        if s["iaud"]["enabled"] and s["iaud"]["file_id"]:
            intro = await _fetch_tg_small(self.bot, s["iaud"]["file_id"], str(workdir / "intro_audio"))
            if intro:
                nxt = next_path()
                task.set_stage("Processing", size)
                await V.intro_audio_pass(cur, nxt, info, intro, task.report)
                cur, info = nxt, await V.probe(nxt)
        shutil.move(cur, final)

        if info.is_video:
            extras["info"] = info
            extras["final"] = final
            if vs["enabled"] and vs["audio_split"] and len(info.audio) > 0:
                task.set_stage("Processing", size)
                tracks_dir = workdir / "tracks"
                tracks_dir.mkdir(exist_ok=True)
                extras["tracks"] = await V.split_audio_tracks(final, info, str(tracks_dir), extras["stem"])
            if s["ss"]["enabled"]:
                ss_dir = workdir / "ss"
                ss_dir.mkdir(exist_ok=True)
                extras["screenshots"] = await V.screenshots(final, info, int(s["ss"]["count"]), str(ss_dir))
            if s["sample"]["enabled"]:
                smp_dir = workdir / "sample"
                smp_dir.mkdir(exist_ok=True)
                try:
                    extras["sample"] = await V.sample_video(final, info, int(s["sample"]["duration"]),
                                                            int(s["sample"]["parts"]), str(smp_dir), extras["stem"])
                except Exception as exc:  # noqa: BLE001
                    log.warning("sample video failed: %s", exc)
        return [final], extras

    @staticmethod
    def _move(path: str, out_dir: Path) -> str:
        dst = str(out_dir / os.path.basename(path))
        if os.path.abspath(path) != os.path.abspath(dst):
            shutil.move(path, dst)
        return dst

    async def _wm_image(self, s: dict, workdir: Path) -> str | None:
        if s["wm"]["type"] != "image" or not s["wm"]["image"]:
            return None
        dest = str(workdir / "wm_image")
        if os.path.exists(dest):
            return dest
        return await _fetch_tg_small(self.bot, s["wm"]["image"], dest)

    async def _cover(self, s: dict, workdir: Path) -> str | None:
        att = s["extra"]["attachment"]
        if not isinstance(att, dict) or not att.get("value"):
            return None
        raw = str(workdir / "cover_src")
        try:
            if att.get("type") == "photo":
                if not await _fetch_tg_small(self.bot, att["value"], raw):
                    return None
            else:
                await fetch_small(att["value"], raw)
            return await V.image_to_jpeg(raw, str(workdir / "cover.jpg"))
        except Exception as exc:  # noqa: BLE001
            log.warning("cover attachment failed: %s", exc)
            return None

    # -------------------------------------------------------------------- upload
    async def _thumb(self, s: dict, workdir: Path, path: str, source_url: str | None = None) -> str | None:
        """1. the user's /thumb  2. the source's own thumbnail  3. a frame at 10% of the video (not black)."""
        from bot.services import streamable

        thumb_id = s["tg"]["thumb"]
        dest = str(workdir / "thumb.jpg")
        if thumb_id:
            raw = await _fetch_tg_small(self.bot, thumb_id, str(workdir / "thumb_src"))
            if raw:
                return await image.make_tg_thumb(raw, dest)
        if source_url and (V.is_video_file(path) or V.is_audio_file(path)):
            src_thumb = await streamable.source_thumbnail(source_url, str(workdir))
            if src_thumb:
                return src_thumb
        if V.is_video_file(path):
            info = await V.probe(path)
            frame = await streamable.frame_thumbnail(path, info, str(workdir / "auto_thumb.jpg"))
            if frame:
                return await image.make_tg_thumb(frame, str(workdir / "auto_thumb_tg.jpg"))
        return None

    async def _upload(self, task: Task, prep: Prepared, workdir: Path, path: str, caption: str | None = None,
                      as_document: bool | None = None, original: str | None = None) -> None:
        s = prep.settings
        name = os.path.basename(path)
        size = os.path.getsize(path)
        started = time.time()
        if task.upload_dest == "Gdrive API":
            task.set_stage("Upload", size)
            own = s["cloud"]["use_own"] and prep.gdrive_token
            link, index = await gdrive.upload(
                task, path, name,
                s["cloud"]["gdrive_id"] if own else None,
                prep.gdrive_token if own else None,
                s["cloud"]["index_url"] if own else None,
            )
            await self._cloud_done(task, name, size, started, "Google Drive", link, index)
            return
        if task.upload_dest == "Rclone":
            task.set_stage("Upload", size)
            conf_path, remote, folder = self._rclone_target(s, prep, workdir)
            link = await rclone.upload(task, path, name, conf_path, remote, folder)
            await self._cloud_done(task, name, size, started, f"Rclone ({remote})", link, None)
            return

        tg = s["tg"]
        limit = min(int(tg["split_size"] or config.default_split_size), config.max_split_size)
        parts = await splitter.split_for_upload(task, path, str(workdir / "parts"), name, limit,
                                                bool(tg["equal_splits"]), tg["split_duration"])
        thumb = await self._thumb(s, workdir, path, (task.job or {}).get("thumb_url"))
        for index, part in enumerate(parts):
            task.check_cancelled()
            part_size = os.path.getsize(part)
            duration = 0.0
            if V.is_video_file(part) or V.is_audio_file(part):
                duration = (await V.probe(part)).duration
            part_original = original if index == 0 else None  # a long post caption is sent once, with part 1
            text = uploader.build_caption(tg["caption"], os.path.basename(part), part_size, duration, part_original)
            if caption and not tg["caption"] and not part_original:
                text = caption
            text, rest = uploader.split_caption(text)
            opts = uploader.TgOptions(
                caption=text,
                thumb=thumb,
                as_document=bool(tg["as_document"]) if as_document is None else as_document,
                spoiler=bool(tg["spoiler"]),
                caption_above=bool(tg["caption_above"]),
                upload_chat=tg["upload_chat"],
            )
            message_id = await uploader.upload_telegram(self.bot, task, part, opts)
            if rest:  # the rest of a long caption goes right under the media
                await uploader.send_rest(self.bot, task.chat_id, message_id or task.message_id, rest)

    def _rclone_target(self, s: dict, prep: Prepared, workdir: Path) -> tuple[str, str, str]:
        cloud = s["cloud"]
        user_path = re.sub(r"(^|/)\.\.(?=/|$)", "", (cloud["path"] or "").strip("/"))
        if cloud["use_own"] and prep.rclone_conf:
            conf_path = str(workdir / "rclone.conf")
            Path(conf_path).write_bytes(prep.rclone_conf)
            os.chmod(conf_path, 0o600)
            remotes = rclone.list_remotes(prep.rclone_conf.decode("utf-8", "ignore"))
            remote = cloud["remote"] if cloud["remote"] in remotes else (remotes[0] if remotes else "")
            return conf_path, remote, user_path
        remotes = rclone.list_remotes(rclone.owner_conf_text())
        remote = cloud["remote"] if cloud["remote"] in remotes else (config.rclone_remote or (remotes[0] if remotes else ""))
        base = config.rclone_path.strip("/")
        folder = "/".join(p for p in (base, user_path) if p)
        return config.rclone_config, remote, folder

    async def _cloud_done(self, task: Task, name: str, size: int, started: float, dest: str,
                          link: str | None, index: str | None) -> None:
        await with_flood_wait(lambda: self.bot.send_message(
            task.chat_id, T.cloud_done(name, size, time.time() - started, dest),
            reply_markup=K.cloud_links_kb(link, index), reply_parameters=quote(task.message_id)))

    async def _send_extras(self, task: Task, prep: Prepared, workdir: Path, extras: dict) -> None:
        s = prep.settings
        for track in extras.get("tracks") or []:
            task.check_cancelled()
            opts = uploader.TgOptions(caption=uploader.build_caption(None, os.path.basename(track), os.path.getsize(track)),
                                      thumb=None, as_document=True, spoiler=False, caption_above=False,
                                      upload_chat=None)
            await uploader.upload_telegram(self.bot, task, track, opts)
        shots = extras.get("screenshots") or []
        if shots:
            await uploader.send_screenshots(self.bot, task.chat_id, shots, task.message_id)
        sample = extras.get("sample")
        if sample and os.path.exists(sample):
            opts = uploader.TgOptions(caption=uploader.build_caption(None, os.path.basename(sample), os.path.getsize(sample)),
                                      thumb=None, as_document=False, spoiler=bool(s["tg"]["spoiler"]),
                                      caption_above=False, upload_chat=None)
            await uploader.upload_telegram(self.bot, task, sample, opts)
