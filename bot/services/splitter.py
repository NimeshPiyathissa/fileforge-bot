"""Split files for Telegram's size limit: videos by time (playable parts), other files by bytes (.001, .002…)."""
from __future__ import annotations

import asyncio
import math
import os

from bot.queue.task import Task
from bot.services import video as V

BUF = 8 * 1024 * 1024


def plan_parts(size: int, limit: int, equal: bool) -> list[int]:
    """Byte sizes of every part. Equal splits divide the file evenly instead of filling each part to the limit."""
    if size <= limit:
        return [size]
    count = math.ceil(size / limit)
    if equal:
        base = math.ceil(size / count)
        sizes = [base] * (count - 1)
        sizes.append(size - base * (count - 1))
        return sizes
    sizes = [limit] * (count - 1)
    sizes.append(size - limit * (count - 1))
    return sizes


def _split_bytes_sync(task: Task, path: str, out_dir: str, name: str, sizes: list[int]) -> list[str]:
    outs = []
    done = 0
    total = sum(sizes)
    with open(path, "rb") as src:
        for idx, part_size in enumerate(sizes, 1):
            dst = os.path.join(out_dir, f"{name}.{idx:03d}")
            remaining = part_size
            with open(dst, "wb") as out:
                while remaining > 0:
                    chunk = src.read(min(BUF, remaining))
                    if not chunk:
                        break
                    out.write(chunk)
                    remaining -= len(chunk)
                    done += len(chunk)
                    task.report(done, total)
            outs.append(dst)
    return outs


async def split_for_upload(task: Task, path: str, out_dir: str, name: str, limit: int, equal: bool,
                           split_duration: int | None) -> list[str]:
    size = os.path.getsize(path)
    info = await V.probe(path) if V.is_video_file(path) else V.MediaInfo({})
    if info.is_video and (size > limit or (split_duration and info.duration > split_duration)):
        segment = info.duration
        if split_duration and info.duration > split_duration:
            segment = float(split_duration)
        if size > limit:
            parts = math.ceil(size / limit)
            by_size = info.duration / parts
            # keyframe-aligned cuts can overshoot: leave 5% headroom unless equal splits were requested
            segment = min(segment, by_size if equal else by_size * 0.95)
        task.set_stage("Processing", size)
        os.makedirs(out_dir, exist_ok=True)
        outs = await V.split_by_time(path, segment, out_dir, name, task.report, info)
        if outs and all(os.path.getsize(p) <= limit for p in outs):
            return outs
        for p in outs:
            os.remove(p)
    if size <= limit:
        return [path]
    task.set_stage("Processing", size)
    os.makedirs(out_dir, exist_ok=True)
    return await asyncio.to_thread(_split_bytes_sync, task, path, out_dir, name, plan_parts(size, limit, equal))
