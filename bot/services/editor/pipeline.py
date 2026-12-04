"""Video editor pipeline: turns the stacked edits into as few ffmpeg runs as possible.

Order of work
  1. pre   - Merge Videos with matching streams: concat demuxer, -c copy.
  2. main  - every edit that changes the video/audio goes into ONE ffmpeg command (one filter graph, one encode).
             When no edit needs re-encoding the command is a pure stream copy (-c copy): trim on keyframes,
             metadata-only rotation, remove metadata, remux, track removal / default, soft subtitles.
             Keep-multiple / remove-range trims without re-encoding are cut as copies and joined.
  3. post  - outputs made from the result: split parts, extracted audio, GIF / sticker, screenshots, SRT.

The builders return plain argument lists (paths relative to the job's working directory, which is ffmpeg's cwd),
so they are snapshot-tested without running ffmpeg. EditorJob runs them with live progress.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from bot.services import video as V
from bot.services.editor import (
    audio_tools, compress, convert, crop, extract_audio, fade, gif, intro, merge, metadata, resolution, reverse,
    rotate, screenshots, speed, split, subtitles, trim, watermark,
)
from bot.services.editor.graph import CONTAINERS, Ctx, Graph, faststart, fps_of, sub_copy_args
from bot.services.editor.spec import OUTPUT_ONLY, EditError, ff_time, validate_ready
from bot.utils.filename import sanitize_filename

log = logging.getLogger(__name__)

Report = Callable[[float, float], None]


@dataclass
class Step:
    args: list[str]
    duration: float
    encode: bool = False


@dataclass
class MainBuild:
    steps: list[Step]
    output: str
    ext: str
    duration: float
    encodes: bool
    lists: dict[str, list[str]] = field(default_factory=dict)  # concat list files to write before running


@dataclass
class Output:
    kind: str  # video | audio | gif | sticker | photo | grid | document
    path: str
    group: str | None = None  # outputs sharing a group may be sent as an album


@dataclass
class EditResult:
    outputs: list[Output] = field(default_factory=list)
    album: bool = False


# ----------------------------------------------------------------------------
# classification
# ----------------------------------------------------------------------------
def is_output_only(tool: str, p: dict) -> bool:
    return tool in OUTPUT_ONLY or (tool == "subs" and p.get("mode") == "extract")


def main_edits(edits: dict) -> dict:
    return {k: v for k, v in edits.items() if k != "split" and not is_output_only(k, v)}


def check_edits(edits: dict, duration: float, reverse_max: int) -> None:
    for tool, p in edits.items():
        reason = validate_ready(tool, p)
        if reason:
            raise EditError(f"❌ {reason}")
    if "reverse" in edits:
        length = duration
        if "trim" in edits and duration:
            length = trim.kept_duration(trim.kept_ranges(edits["trim"], duration))
        reason = reverse.check(length, reverse_max)
        if reason:
            raise EditError(f"❌ {reason}")


def merge_in_graph(edits: dict, ctx: Ctx) -> bool:
    m = edits.get("merge")
    if not m or not m.get("items"):
        return False
    infos = [ctx.info] + list(ctx.asset_info.get("merge", []))
    return not merge.compatible(infos)


# ----------------------------------------------------------------------------
# 1. pre
# ----------------------------------------------------------------------------
def build_pre(edits: dict, ctx: Ctx) -> tuple[list[Step], str | None]:
    """Merge with identical streams: concat demuxer copy. Returns (steps, new main input or None)."""
    m = edits.get("merge")
    if not m or not m.get("items") or merge_in_graph(edits, ctx):
        return [], None
    out = f"merged.{ctx.src_ext}"
    total = ctx.duration + sum(i.duration for i in ctx.asset_info.get("merge", []))
    return [Step(merge.concat_copy_args("merge_list.txt", out), total)], out


def merge_list_body(ctx: Ctx) -> str:
    return merge.concat_list([ctx.src, *ctx.assets.get("merge", [])])


# ----------------------------------------------------------------------------
# 2. main
# ----------------------------------------------------------------------------
def _target_ext(edits: dict, ctx: Ctx, encode_video: bool) -> str:
    conv = edits.get("convert")
    if conv:
        return conv["fmt"]
    ext = ctx.src_ext.lower()
    if encode_video and ext not in CONTAINERS:
        return "mp4"
    return ext


def _needs_video_encode(edits: dict, ctx: Ctx) -> bool:
    if (edits.get("convert") or {}).get("fmt") == "mp3" or not ctx.info.video:
        return False
    if any(k in edits for k in ("wmtext", "wmlogo", "compress", "crop", "speed", "reverse")):
        return True
    if "intro" in edits and (ctx.assets.get("intro") or ctx.assets.get("outro")):
        return True
    if "res" in edits:
        flt, _, _ = resolution.scale(ctx.width, ctx.height, int(edits["res"]["h"]), bool(edits["res"]["upscale"]))
        if flt:
            return True
    f = edits.get("fade")
    if f and f.get("video") and (f.get("vin") or f.get("vout")):
        return True
    if (edits.get("subs") or {}).get("mode") == "burn":
        return True
    if merge_in_graph(edits, ctx):
        return True
    if "trim" in edits and edits["trim"].get("accurate"):
        return True
    if "rotate" in edits and not ctx.display_rotation and rotate.filters(**_rot(edits["rotate"])):
        return True
    conv = edits.get("convert")
    if conv and not convert.video_fits(ctx.info, conv["fmt"]):
        return True
    return False


def _rot(p: dict) -> dict:
    return {"rot": int(p.get("rot") or 0), "hflip": bool(p.get("hflip")), "vflip": bool(p.get("vflip"))}


def _needs_audio_filters(edits: dict) -> bool:
    at = edits.get("atools")
    if at and not at.get("mute") and audio_tools.has_filters(at):
        return True
    f = edits.get("fade")
    if f and f.get("audio") and (f.get("vin") or f.get("vout")):
        return True
    m = edits.get("merge")
    return bool(m and m.get("audio"))


def _video_codec_args(edits: dict, ctx: Ctx, ext: str, duration: float, audio_kbps: int,
                      pass_no: int = 0) -> list[str]:
    c = edits.get("compress")
    codec = (c or {}).get("codec", "h264")
    if codec == "h265" and not ctx.has_x265:
        codec = "h264"
    if ext == "webm":
        return compress.vp9_args(compress.crf_for(c))
    hw = ctx.hw_by_codec.get(codec) if ctx.hw else None
    if c and c["preset"] == "target" and c.get("target"):
        kbps = compress.target_kbps(int(c["target"]), duration, audio_kbps)
        out = compress.bitrate_args(codec, kbps, hw, ext)
        if pass_no and not hw:
            out += compress.pass_args(codec, pass_no, "passlog")
        return out
    return compress.video_args(codec, compress.crf_for(c), hw, ext)


def _audio_kbps(ext: str) -> int:
    return 128 if ext == "webm" else 192


def build_main(edits: dict, ctx: Ctx) -> MainBuild | None:
    E = main_edits(edits)
    if not E:
        return None
    info = ctx.info
    duration = ctx.duration
    encode_video = _needs_video_encode(E, ctx)
    ext = _target_ext(E, ctx, encode_video)
    audio_only = ext == "mp3"
    filters_audio = _needs_audio_filters(E)
    t = E.get("trim")
    ranges = trim.kept_ranges(t, duration) if t else []
    if t and not ranges:
        raise EditError("❌ Nothing is left after trimming.")
    if encode_video or audio_only or filters_audio or merge_in_graph(E, ctx):
        if len(ranges) > 1 and info.video and not audio_only:
            encode_video = True  # several ranges can't be stream-copied inside a filter graph
        return _build_encode(E, ctx, ext, ranges, encode_video and not audio_only)
    return _build_copy(E, ctx, ext, ranges)


# -- stream copy ---------------------------------------------------------------
def _build_copy(E: dict, ctx: Ctx, ext: str, ranges: list[tuple[float, float]]) -> MainBuild:
    info = ctx.info
    steps: list[Step] = []
    src = ctx.src
    in_opts: list[str] = []
    duration = ctx.duration
    if ranges and len(ranges) > 1:
        parts = []
        for i, (s, e) in enumerate(ranges, 1):
            part = f"seg{i:02d}.{ctx.src_ext}"
            steps.append(Step(trim.segment_copy_args(src, s, e, part), e - s))
            parts.append(part)
        steps.append(Step(merge.concat_copy_args("seg_list.txt", f"trimmed.{ctx.src_ext}"), trim.kept_duration(ranges)))
        src = f"trimmed.{ctx.src_ext}"
        duration = trim.kept_duration(ranges)
    elif ranges:
        in_opts += trim.input_seek(ranges)
        duration = trim.kept_duration(ranges)
    if "rotate" in E:
        in_opts = rotate.metadata_input_args(**_rot(E["rotate"])) + in_opts
    lists = {"seg_list.txt": [f"seg{i:02d}.{ctx.src_ext}" for i in range(1, len(steps))]} if steps else {}
    has_copy_work = bool(in_opts) or any(k in E for k in ("meta", "convert", "atools", "subs", "rotate"))
    if steps and not has_copy_work:  # the joined segments are the result
        last = steps[-1]
        last.args[-1] = f"out.{ext}"
        return MainBuild(steps, f"out.{ext}", ext, duration, False, lists)
    args = [*in_opts, "-i", src]
    subs_p = E.get("subs") if (E.get("subs") or {}).get("mode") == "soft" else None
    if subs_p:
        args += ["-i", ctx.assets["subs"]]
    at = E.get("atools")
    tracks = audio_tools.kept_tracks(at, len(info.audio))
    args += ["-map", "0:v?"]
    for i in tracks:
        args += ["-map", f"0:a:{i}"]
    args += ["-c", "copy"]
    args += sub_copy_args(info, ext)
    if subs_p:
        args += subtitles.soft_args(1, ext, _sub_count(info, ext), subs_p.get("lang") or "und")
    args += audio_tools.disposition_args(audio_tools.default_position(at, tracks), len(tracks))
    if "meta" in E:
        args += metadata.args(ctx.stem if E["meta"].get("title") else None)
    args += faststart(ext)
    out = f"out.{ext}"
    args.append(out)
    steps.append(Step(args, duration))
    return MainBuild(steps, out, ext, duration, False, lists)


def _sub_count(info: V.MediaInfo, ext: str) -> int:
    if ext in V.MP4_LIKE:
        return len([s for s in info.subs if s.get("codec_name") in V.TEXT_SUBS])
    if ext == "mkv":
        return len(info.subs)
    return 0


# -- encode ------------------------------------------------------------------
def _build_encode(E: dict, ctx: Ctx, ext: str, ranges: list[tuple[float, float]], encode_video: bool) -> MainBuild:
    info = ctx.info
    g = Graph()
    g.w, g.h, g.fps = ctx.width, ctx.height, fps_of(info)
    ingraph_merge = merge_in_graph(E, ctx)
    at = E.get("atools")
    single_track = ingraph_merge or ("intro" in E) or bool((E.get("merge") or {}).get("audio")) or bool(
        at and at.get("music"))
    tracks = audio_tools.kept_tracks(at, len(info.audio))
    if single_track:
        tracks = tracks[:1]
    seek_shift = 0.0
    if ingraph_merge:
        g.add_input(ctx.src)
        sources = [(0, info)]
        for path, minfo in zip(ctx.assets.get("merge", []), ctx.asset_info.get("merge", []), strict=False):
            sources.append((g.add_input(path), minfo))
        merge.concat_inputs(g, sources, ctx.width, ctx.height, fps_of(info))
        g.duration = sum(i.duration for _, i in sources)
        if at and at.get("mute"):
            g.a = []
        if ranges:
            if len(ranges) == 1:
                g.vf(trim.trim_video(*ranges[0]))
                g.af(trim.trim_audio(*ranges[0]))
                g.duration = trim.kept_duration(ranges)
            else:
                trim.join_ranges(g, ranges)
    else:
        opts: list[str] = []
        if len(ranges) == 1:
            opts = trim.input_seek(ranges)
            seek_shift = ranges[0][0]
        g.add_input(ctx.src, opts)
        g.v = "0:v:0" if encode_video and info.video else None
        g.a = [f"0:a:{i}" for i in tracks]
        g.duration = trim.kept_duration(ranges) if ranges else ctx.duration

    timeline_changed = ingraph_merge or len(ranges) > 1 or any(k in E for k in ("speed", "reverse", "intro"))

    if encode_video and g.v is not None:
        if "crop" in E:
            crop.apply(g, E["crop"])
        if "rotate" in E:
            r = _rot(E["rotate"])
            g.vf(*rotate.filters(**r))
            if rotate.swaps_size(r["rot"]):
                g.w, g.h = g.h, g.w
        if "res" in E:
            flt, nw, nh = resolution.scale(g.w, g.h, int(E["res"]["h"]), bool(E["res"]["upscale"]))
            if flt:
                g.vf(flt)
                g.w, g.h = nw, nh
        s = E.get("subs")
        if s and s.get("mode") == "burn":
            style = subtitles.force_style(s, ctx.assets.get("sub_family"), ctx.assets["subs"].endswith((".ass", ".ssa")))
            g.vf(*subtitles.burn_filter(ctx.assets["subs"], "subfonts", style, seek_shift))
    if len(ranges) > 1 and not ingraph_merge:
        if not (encode_video and g.v is not None):
            g.v = None
        trim.join_ranges(g, ranges)
    if "reverse" in E:
        if encode_video and g.v is not None:
            g.vf(reverse.VIDEO)
        g.af(reverse.AUDIO)
    if "speed" in E:
        sp = float(E["speed"]["speed"])
        if encode_video and g.v is not None:
            g.vf(speed.video_filter(sp))
        g.af(*speed.audio_filters(sp))
        g.duration = g.duration / sp
    if encode_video and g.v is not None:
        if "wmtext" in E and ctx.assets.get("wm_text"):
            idx = g.add_input(ctx.assets["wm_text"])
            watermark.overlay_text(g, idx, E["wmtext"])
        if "wmlogo" in E and ctx.assets.get("logo"):
            idx = g.add_input(ctx.assets["logo"])
            watermark.overlay_logo(g, idx, E["wmlogo"])
        if "fade" in E:
            g.vf(*fade.video_filters(E["fade"], g.duration))
    # audio edits
    g.af(*audio_tools.filters(at))
    m = E.get("merge") or {}
    if m.get("audio") and ctx.assets.get("merge_audio"):
        idx = g.add_input(ctx.assets["merge_audio"])
        merge.add_audio(g, idx, m.get("audio_mode", "replace"), g.duration)
    if at and at.get("music") and ctx.assets.get("music"):
        idx = g.add_input(ctx.assets["music"], audio_tools.music_input_opts(at))
        audio_tools.mix_music(g, idx, at, g.duration)
    fade_out = []
    if "fade" in E:
        fade_out += fade.audio_filters(E["fade"], g.duration)
    if at and at.get("fade"):
        fade_out += audio_tools.fade_filters(at["fade"], at["fade"], g.duration)
    g.af(*fade_out)
    if at and at.get("mute"):
        g.a = []
    # intro / outro (normalised to the edited video, joined in the same graph)
    if encode_video and "intro" in E and g.v is not None:
        p = E["intro"]
        ii = (g.add_input(ctx.assets["intro"]), ctx.asset_info["intro"]) if p.get("intro") and ctx.assets.get("intro") else None
        oo = (g.add_input(ctx.assets["outro"]), ctx.asset_info["outro"]) if p.get("outro") and ctx.assets.get("outro") else None
        intro.join(g, ii, oo)

    audio_kbps = _audio_kbps(ext)
    out = f"out.{ext}"
    head = g.input_args()
    if g.chains:
        head += ["-filter_complex", g.filtergraph]
    maps = g.map_args() if (encode_video or ext == "mp3") else (["-map", "0:v?"] + _audio_maps(g))
    if ext == "mp3":
        maps = _audio_maps(g)[:2]
    tail: list[str] = []
    if ext != "mp3" and not encode_video:
        tail += ["-c:v", "copy"]
    if g.a:
        audio_touched = bool(g.chains) and any(not lab.startswith("0:") for lab in g.a)
        if audio_touched or ranges or not convert.audio_copy_ok(info, ext) or ext == "mp3":
            tail += convert.audio_encoder(ext) if ext in {"webm", "avi", "mp3"} else ["-c:a", "aac", "-b:a", f"{audio_kbps}k"]
        else:
            tail += ["-c:a", "copy"]
        if not single_track:
            tail += audio_tools.disposition_args(audio_tools.default_position(at, tracks), len(g.a))
    if ext != "mp3" and not timeline_changed and not ingraph_merge:
        tail += sub_copy_args(info, ext)
    else:
        tail += ["-sn"]
    if "meta" in E:
        tail += metadata.args(ctx.stem if E["meta"].get("title") else None)
    tail += faststart(ext)
    if at and at.get("music") and at.get("music_loop"):
        tail += ["-t", ff_time(g.duration)]  # the music input loops forever

    steps: list[Step] = []
    c = E.get("compress")
    two_pass = (encode_video and c and c["preset"] == "target" and c.get("target") and ctx.two_pass
                and not ctx.hw and ext != "webm")
    if encode_video and ext != "mp3":
        if two_pass:
            p1 = _video_codec_args(E, ctx, ext, g.duration, audio_kbps, pass_no=1)
            p2 = _video_codec_args(E, ctx, ext, g.duration, audio_kbps, pass_no=2)
            steps.append(Step([*head, *maps, *p1, "-an", "-sn", "-f", "null", ctx.null_sink], g.duration, True))
            steps.append(Step([*head, *maps, *p2, *tail, out], g.duration, True))
        else:
            vargs = _video_codec_args(E, ctx, ext, g.duration, audio_kbps)
            steps.append(Step([*head, *maps, *vargs, *tail, out], g.duration, True))
    else:
        if ext == "mp3":
            tail = [x for x in tail if x not in ("-sn",)]
            steps.append(Step([*head, *maps, "-vn", *tail, out], g.duration, bool(g.chains)))
        else:
            steps.append(Step([*head, *maps, *tail, out], g.duration, bool(g.chains)))
    return MainBuild(steps, out, ext, g.duration, True)


def _audio_maps(g: Graph) -> list[str]:
    out: list[str] = []
    for lab in g.a:
        out += ["-map", lab if ":" in lab else f"[{lab}]"]
    return out


# ----------------------------------------------------------------------------
# 3. post
# ----------------------------------------------------------------------------
def split_args(p: dict, src: str, ext: str, duration: float) -> list[str]:
    return split.segment_args(src, f"part%02d.{ext}", p["by"], p["value"], duration, ext)


# ----------------------------------------------------------------------------
# runner
# ----------------------------------------------------------------------------
class EditorJob:
    """Runs one editor task inside `workdir` (ffmpeg's working directory)."""

    def __init__(self, workdir: str, edits: dict, ctx: Ctx, report: Report, set_stage: Callable[[str, float], None],
                 encode_slot: Callable[[], "asyncio.locks.Semaphore"] | None = None, title: str = "",
                 artist: str | None = None) -> None:
        self.workdir = workdir
        self.edits = edits
        self.ctx = ctx
        self.report = report
        self.set_stage = set_stage
        self.encode_slot = encode_slot
        self.title = title or ctx.stem
        self.artist = artist
        self.size_hint = 1.0

    def path(self, name: str) -> str:
        return os.path.join(self.workdir, name)

    async def _ffmpeg(self, step: Step) -> None:
        self.set_stage("Processing", self.size_hint)
        if step.encode and self.encode_slot is not None:
            async with self.encode_slot():
                await V.run_ffmpeg(step.args, step.duration, self.report, self.size_hint, cwd=self.workdir)
        else:
            await V.run_ffmpeg(step.args, step.duration, self.report, self.size_hint, cwd=self.workdir)

    async def _probe(self, name: str) -> V.MediaInfo:
        return await V.probe(self.path(name))

    async def run(self) -> EditResult:
        ctx = self.ctx
        self.size_hint = float(os.path.getsize(self.path(ctx.src)) or 1)
        result = EditResult()
        # 1. pre
        steps, new_src = build_pre(self.edits, ctx)
        if steps:
            Path(self.path("merge_list.txt")).write_text(merge_list_body(ctx), encoding="utf-8")
            for step in steps:
                await self._ffmpeg(step)
            ctx.src = new_src
            ctx.info = await self._probe(new_src)
        # 2. main
        build = build_main(self.edits, ctx)
        main_out, main_ext = ctx.src, ctx.src_ext
        if build is not None:
            for list_name, names in build.lists.items():
                Path(self.path(list_name)).write_text(merge.concat_list(names), encoding="utf-8")
            for step in build.steps:
                await self._ffmpeg(step)
            for leftover in ("passlog-0.log", "passlog-0.log.mbtree", "passlog.log", "passlog.log.cutree"):
                try:
                    os.remove(self.path(leftover))
                except OSError:
                    pass
            main_out, main_ext = build.output, build.ext
        main_info = await self._probe(main_out) if build is not None else ctx.info
        final_name = sanitize_filename(f"{ctx.stem}.{main_ext}")
        # 3. post
        sp = self.edits.get("split")
        if sp:
            parts = await self._split(sp, main_out, main_ext, main_info)
            result.outputs += [Output("audio" if main_ext == "mp3" else "video", p, "parts") for p in parts]
            result.album = bool(sp.get("album"))
        elif build is not None:
            final = self.path(os.path.join("final", final_name))
            os.makedirs(os.path.dirname(final), exist_ok=True)
            shutil.move(self.path(main_out), final)
            main_out = os.path.relpath(final, self.workdir)
            result.outputs.append(Output("audio" if main_ext == "mp3" else "video", final))
        src_for_post = main_out
        if "audio" in self.edits:
            result.outputs.append(await self._extract_audio(self.edits["audio"], src_for_post, main_info))
        if "gif" in self.edits:
            result.outputs.append(await self._gif(self.edits["gif"], src_for_post, main_info))
        if "ss" in self.edits:
            result.outputs += await self._screenshots(self.edits["ss"], src_for_post, main_info)
        s = self.edits.get("subs")
        if s and s.get("mode") == "extract":
            dst = self.path(os.path.join("final", sanitize_filename(f"{ctx.stem}.srt")))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            await self._ffmpeg(Step(subtitles.extract_args(src_for_post, int(s["track"]), main_info, "subs_out.srt"),
                                    main_info.duration))
            shutil.move(self.path("subs_out.srt"), dst)
            result.outputs.append(Output("document", dst))
        if not result.outputs:
            raise EditError("❌ Nothing to do: choose at least one edit.")
        return result

    async def _split(self, p: dict, src: str, ext: str, info: V.MediaInfo) -> list[str]:
        out_dir = self.path("final")
        os.makedirs(out_dir, exist_ok=True)
        produced: list[str] = []
        if p["by"] == "size":
            limit = int(p["value"])
            start, index = 0.0, 1
            while start < info.duration - 0.5 and index <= 999:
                name = f"part{index:02d}.{ext}"
                await self._ffmpeg(Step(split.size_part_args(src, start, limit, name), info.duration))
                part_info = await self._probe(name)
                if part_info.duration <= 0.2:
                    os.remove(self.path(name))
                    break
                produced.append(name)
                start += part_info.duration
                index += 1
        else:
            await self._ffmpeg(Step(split_args(p, src, ext, info.duration), info.duration))
            produced = sorted(n for n in os.listdir(self.workdir) if n.startswith("part") and n.endswith(f".{ext}"))
        outs = []
        for i, name in enumerate(produced, 1):
            dst = os.path.join(out_dir, sanitize_filename(split.part_name(self.ctx.stem, i, ext)))
            shutil.move(self.path(name), dst)
            outs.append(dst)
        if not outs:
            raise EditError("❌ Split produced no parts.")
        return outs

    async def _cover(self, src: str, info: V.MediaInfo) -> str | None:
        if not info.is_video:
            return None
        thumb = await V.make_thumbnail(self.path(src), info, self.path("cover.jpg"))
        return "cover.jpg" if thumb else None

    async def _extract_audio(self, p: dict, src: str, info: V.MediaInfo) -> Output:
        if not info.audio:
            raise EditError("❌ This video has no audio track.")
        ext = extract_audio.output_ext(p, info)
        cover = await self._cover(src, info)
        tmp = f"audio_out.{ext}"
        await self._ffmpeg(Step(extract_audio.args(src, tmp, p, info, self.title, self.artist, cover),
                                (p["range"][1] - p["range"][0]) if p.get("range") else info.duration))
        dst = self.path(os.path.join("final", sanitize_filename(f"{self.ctx.stem}.{ext}")))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.move(self.path(tmp), dst)
        return Output("audio", dst)

    async def _gif(self, p: dict, src: str, info: V.MediaInfo) -> Output:
        os.makedirs(self.path("final"), exist_ok=True)
        if p.get("sticker"):
            kbps = 600
            for _ in range(4):
                await self._ffmpeg(Step(gif.sticker_args(src, "sticker.webm", p, kbps), gif.STICKER_MAX_SECONDS, True))
                if os.path.getsize(self.path("sticker.webm")) <= gif.STICKER_MAX_BYTES:
                    break
                kbps = int(kbps * 0.6)
            dst = self.path(os.path.join("final", "sticker.webm"))
            shutil.move(self.path("sticker.webm"), dst)
            return Output("sticker", dst)
        await self._ffmpeg(Step(gif.gif_args(src, "anim.gif", p, info.duration),
                                (p["range"][1] - p["range"][0]) if p.get("range") else gif.DEFAULT_SECONDS, True))
        dst = self.path(os.path.join("final", sanitize_filename(f"{self.ctx.stem}.gif")))
        shutil.move(self.path("anim.gif"), dst)
        return Output("gif", dst)

    async def _screenshots(self, p: dict, src: str, info: V.MediaInfo) -> list[Output]:
        times = screenshots.timestamps(p, info.duration)
        if not times:
            raise EditError("❌ No screenshot timestamps inside the video.")
        names = []
        for i, t in enumerate(times, 1):
            name = f"shot_{i:02d}.jpg"
            await self._ffmpeg(Step(screenshots.shot_args(src, t, name), 1.0))
            if os.path.exists(self.path(name)):
                names.append((name, t))
        os.makedirs(self.path("final"), exist_ok=True)
        if p.get("grid"):
            dst = self.path(os.path.join("final", sanitize_filename(f"{self.ctx.stem} - Screenshots.jpg")))
            await asyncio.to_thread(screenshots.make_grid, [self.path(n) for n, _ in names], [t for _, t in names],
                                    dst, self.ctx.stem)
            return [Output("grid", dst)]
        return [Output("photo", self.path(n), "shots") for n, _ in names]
