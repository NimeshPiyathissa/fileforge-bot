"""Bulk download jobs: feed links into the queue (each link is its own task), gate them one-by-one or in parallel,
and post a summary card with the failed links and a Retry button when everything has finished."""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from bot.services.downloader.detect import Link
from bot.utils.helpers import mention, quote, with_flood_wait

if TYPE_CHECKING:
    from bot.db.database import BaseDatabase
    from bot.queue.manager import QueueManager
    from bot.queue.task import Task

log = logging.getLogger(__name__)
KEEP_SECONDS = 24 * 3600


@dataclass
class BulkJob:
    user_id: int
    chat_id: int
    first_name: str
    message_id: int  # the user's message (quoted by every reply)
    links: list[Link]
    quality: str = "Best"
    mode: str = "One by one"
    id: str = field(default_factory=lambda: secrets.token_hex(4))
    card_id: int | None = None
    started: bool = False
    position: int = 0
    running: set[str] = field(default_factory=set)
    done: int = 0
    failed: list[str] = field(default_factory=list)
    sem: asyncio.Semaphore | None = None
    created: float = field(default_factory=time.time)
    summary_sent: bool = False
    extras: dict[str, dict] = field(default_factory=dict)  # per-URL job additions (Drive file metadata, caption)

    @property
    def finished(self) -> bool:
        return self.started and self.position >= len(self.links) and not self.running


class BulkRegistry:
    def __init__(self) -> None:
        self.jobs: dict[str, BulkJob] = {}
        self.queue: "QueueManager | None" = None
        self.db: "BaseDatabase | None" = None

    def attach(self, queue: "QueueManager", db: "BaseDatabase") -> None:
        self.queue, self.db = queue, db
        queue.gate = self.gate
        if self.on_finish not in queue.listeners:
            queue.listeners.append(self.on_finish)

    def create(self, **kwargs) -> BulkJob:
        self._gc()
        job = BulkJob(**kwargs)
        self.jobs[job.id] = job
        return job

    def get(self, bid: str, user_id: int) -> BulkJob | None:
        job = self.jobs.get(bid)
        return job if job and job.user_id == user_id else None

    def _gc(self) -> None:
        now = time.time()
        for bid in [k for k, j in self.jobs.items() if now - j.created > KEEP_SECONDS and not j.running]:
            self.jobs.pop(bid, None)

    def gate(self, task: "Task") -> asyncio.Semaphore | None:
        job = self.jobs.get((task.job or {}).get("bulk") or "")
        return job.sem if job else None

    async def start(self, job: BulkJob, parallel: int, max_tasks: int) -> int:
        """Queue the first links; the rest follow as tasks finish. Returns how many were queued now."""
        job.started = True
        if job.mode == "Zip all":
            from bot.queue.task import Task

            task = Task(user_id=job.user_id, chat_id=job.chat_id, first_name=job.first_name, source="bulkzip",
                        message_id=job.message_id, new_name="", original_name="Bulk Download.zip",
                        job={"links": [link.to_dict() for link in job.links], "quality": job.quality,
                             "bulk": job.id, "zip_name": f"Bulk Download {time.strftime('%Y-%m-%d %H-%M')}.zip"})
            job.position = len(job.links)
            job.running.add(task.id)
            await self.queue.add(task)
            return 1
        job.sem = asyncio.Semaphore(1 if job.mode == "One by one" else max(1, parallel))
        return await self.feed(job, max_tasks)

    async def feed(self, job: BulkJob, max_tasks: int | None = None) -> int:
        from bot.queue.task import Task
        from bot.services import user_limits

        if max_tasks is None:
            max_tasks = user_limits.current().max_tasks
        added = 0
        while job.position < len(job.links) and self.queue.count(job.user_id) < max_tasks:
            link = job.links[job.position]
            job.position += 1
            extra = dict(job.extras.get(link.url) or {})
            name = extra.pop("display_name", None) or _display_name(link)
            task = Task(user_id=job.user_id, chat_id=job.chat_id, first_name=job.first_name, source="dl",
                        message_id=job.message_id, new_name="", original_name=name, link=link.url, auto_name=True,
                        job={"link": link.to_dict(), "quality": job.quality, "bulk": job.id, **extra})
            job.running.add(task.id)
            await self.queue.add(task)
            added += 1
        return added

    async def on_finish(self, task: "Task", error: str | None) -> None:
        bid = (task.job or {}).get("bulk")
        job = self.jobs.get(bid or "")
        if job is None or task.id not in job.running:
            return
        job.running.discard(task.id)
        if task.source == "bulkzip":
            if task.status == "done":
                job.failed += list(task.job.get("failed") or [])
                job.done += len(job.links) - len(task.job.get("failed") or [])
            else:
                job.failed += [link.url for link in job.links]
        elif task.status == "done":
            job.done += 1
        else:
            job.failed.append(task.link or "")
        try:
            await self.feed(job)
        except Exception:  # noqa: BLE001
            log.exception("bulk feed failed")
        if job.finished and not job.summary_sent:
            job.summary_sent = True
            await self._summary(job)

    async def _summary(self, job: BulkJob) -> None:
        from bot.keyboards.downloader import bulk_summary_kb
        from bot.texts.downloader import bulk_summary

        bot = self.queue.bot
        await with_flood_wait(lambda: bot.send_message(
            job.chat_id, bulk_summary(mention(job.user_id, job.first_name), job.done, job.failed),
            reply_markup=bulk_summary_kb(job.id, bool(job.failed)), reply_parameters=quote(job.message_id)))


def _display_name(link: Link) -> str:
    from urllib.parse import unquote, urlparse

    if link.kind == "hls":
        from bot.services.downloader.hls import file_name

        return file_name(link.url)
    path = unquote(urlparse(link.url).path).rstrip("/")
    tail = path.rsplit("/", 1)[-1] if path else ""
    return (tail or urlparse(link.url).hostname or "download")[:100]


bulk_jobs = BulkRegistry()
