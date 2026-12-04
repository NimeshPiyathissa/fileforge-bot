"""Per-user task queue with a global concurrency limit and a live progress card per user."""
from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections import defaultdict
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from aiogram import Bot

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.queue.pipeline import Pipeline
from bot.queue.task import Task, TaskCancelled
from bot.services.engine import engine_label
from bot.services import user_limits
from bot.utils.helpers import mention, quote, safe_delete, safe_edit, spawn, with_flood_wait
from bot.utils.progress import TaskSnapshot, render_progress_card

log = logging.getLogger(__name__)


@dataclass
class Card:
    user_id: int
    chat_id: int
    reply_to: int
    max_tasks: int
    id: str = field(default_factory=lambda: secrets.token_hex(3))
    message_id: int | None = None
    last_edit: float = 0.0
    last_text: str = ""
    loop: asyncio.Task | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def _detail(t: Task) -> str | None:
    """Optional extra card line: live ffmpeg fps/speed while processing, HLS segments while downloading."""
    import html

    if t.stage == "Processing" and t.ff_stats:
        return f"<b>Encode:</b> {html.escape(t.ff_stats)}"
    if t.stage == "Download" and t.segments:
        return f"<b>Segments:</b> {t.segments[0]}/{t.segments[1]}"
    return None


class QueueManager:
    def __init__(self, bot: Bot, db: BaseDatabase) -> None:
        self.bot = bot
        self.db = db
        self.pipeline = Pipeline(bot, db)
        self.tasks: dict[str, Task] = {}
        self.by_user: dict[int, list[str]] = defaultdict(list)
        self.cards: dict[int, Card] = {}
        self.sem = asyncio.Semaphore(max(1, config.global_concurrency))
        self.bot_username = ""
        # bulk downloads: an optional per-task gate (taken before the global slot) and finish listeners
        self.gate: Callable[[Task], asyncio.Semaphore | None] | None = None
        self.listeners: list[Callable[[Task, str | None], Awaitable[None]]] = []

    # ------------------------------------------------------------------ queries
    def user_tasks(self, user_id: int) -> list[Task]:
        return [self.tasks[t] for t in self.by_user.get(user_id, []) if t in self.tasks]

    def count(self, user_id: int) -> int:
        return len(self.user_tasks(user_id))

    @property
    def active(self) -> list[Task]:
        return [t for t in self.tasks.values() if t.status == "running"]

    @property
    def queued(self) -> list[Task]:
        return [t for t in self.tasks.values() if t.status == "queued"]

    def speeds(self) -> tuple[float, float]:
        dl = sum(t.speed for t in self.active if t.stage == "Download")
        ul = sum(t.speed for t in self.active if t.stage == "Upload")
        return dl, ul

    # ------------------------------------------------------------------ actions
    async def add(self, task: Task, persist: bool = True) -> None:
        self.tasks[task.id] = task
        self.by_user[task.user_id].append(task.id)
        if persist:
            await self.db.save_task(task.to_doc())
        await self._ensure_card(task)
        task.runner = spawn(self._run(task), f"task-{task.id}")

    async def _run(self, task: Task) -> None:
        error: str | None = None
        try:
            async with AsyncExitStack() as stack:
                gate = self.gate(task) if self.gate else None
                if gate is not None:
                    await stack.enter_async_context(gate)
                await stack.enter_async_context(self.sem)
                task.check_cancelled()
                task.status = "running"
                task.started_at = time.time()
                await self.pipeline.run(task)
            task.status = "done"
        except (asyncio.CancelledError, TaskCancelled):
            task.status = "cancelled"
        except Exception as exc:  # noqa: BLE001
            task.status = "failed"
            error = (str(exc) or exc.__class__.__name__).removeprefix("❌ ")
            log.exception("task %s failed", task.id)
            from bot.utils.errors import report_error

            spawn(report_error(self.bot, f"task {task.id} user {task.user_id}", exc), "report")
        finally:
            await self._finish(task, error)

    async def _finish(self, task: Task, error: str | None) -> None:
        try:
            await self._finish_card(task, error)
        finally:
            for listener in list(self.listeners):
                spawn(listener(task, error), "task-listener")

    async def _finish_card(self, task: Task, error: str | None) -> None:
        self.tasks.pop(task.id, None)
        ids = self.by_user.get(task.user_id, [])
        if task.id in ids:
            ids.remove(task.id)
        if not ids:
            self.by_user.pop(task.user_id, None)
        try:
            await self.db.delete_task(task.id)
        except Exception:  # noqa: BLE001
            log.debug("delete_task failed", exc_info=True)

        card = self.cards.get(task.user_id)
        remaining = self.count(task.user_id)
        if task.status == "cancelled":
            await with_flood_wait(lambda: self.bot.send_message(
                task.chat_id, T.task_cancelled(task.display_name), reply_parameters=quote(task.message_id)))
        if error is not None:
            if card and remaining == 0 and card.message_id:
                await self._stop_card(task.user_id, delete=False)
                await safe_edit(self.bot, card.chat_id, card.message_id, T.task_failed(error), K.failed_kb())
                return
            await with_flood_wait(lambda: self.bot.send_message(
                task.chat_id, T.task_failed(error), reply_markup=K.failed_kb(),
                reply_parameters=quote(task.message_id)))
        if remaining == 0:
            await self._stop_card(task.user_id, delete=True)
        elif card:
            await self.render_card(task.user_id, force=True)

    async def cancel(self, task_id: str, user_id: int | None = None) -> bool:
        task = self.tasks.get(task_id)
        if not task or (user_id is not None and task.user_id != user_id and not config.is_owner(user_id)):
            return False
        task.cancel_event.set()
        if task.runner and not task.runner.done():
            task.runner.cancel()
        return True

    async def cancel_all(self, user_id: int) -> int:
        tasks = self.user_tasks(user_id)
        for task in tasks:
            await self.cancel(task.id)
        return len(tasks)

    async def clear(self, user_id: int) -> None:
        await self.cancel_all(user_id)
        await self.db.delete_user_tasks(user_id)
        await self._stop_card(user_id, delete=True)

    async def resume(self) -> None:
        docs = await self.db.pending_tasks()
        if not docs:
            return
        if not config.resume_tasks:
            for doc in docs:
                await self.db.delete_task(doc["_id"])
            log.info("Cleared %d unfinished tasks", len(docs))
            return
        for doc in docs:
            try:
                task = Task.from_doc(doc)
            except TypeError:
                await self.db.delete_task(doc.get("_id"))
                continue
            await self.add(task, persist=False)
        log.info("Resumed %d unfinished tasks", len(docs))

    async def shutdown(self) -> None:
        for task in list(self.tasks.values()):
            if task.runner and not task.runner.done():
                task.runner.cancel()

    # -------------------------------------------------------------------- cards
    async def _ensure_card(self, task: Task) -> None:
        card = self.cards.get(task.user_id)
        if card is None:
            plan = user_limits.current()
            card = Card(user_id=task.user_id, chat_id=task.chat_id, reply_to=task.message_id,
                        max_tasks=plan.max_tasks)
            self.cards[task.user_id] = card
            text = self._render(card)
            msg = await with_flood_wait(lambda: self.bot.send_message(
                task.chat_id, text, reply_markup=K.progress_kb(card.id), reply_parameters=quote(task.message_id)))
            if msg:
                card.message_id = msg.message_id
                card.last_text = text
                card.last_edit = time.monotonic()
            card.loop = spawn(self._card_loop(card), f"card-{card.id}")
        else:
            await self.render_card(task.user_id, force=True)

    def _render(self, card: Card) -> str:
        snaps = []
        for i, t in enumerate(self.user_tasks(card.user_id), 1):
            snaps.append(TaskSnapshot(
                index=i,
                stage=t.stage,
                filename=t.display_name,
                processed=t.processed,
                size=t.total or t.file_size,
                speed=t.speed if t.stage != "Queued" else 0.0,
                eta=t.eta,
                elapsed=t.elapsed,
                upload=t.upload_dest,
                engine=engine_label(),
                user_mention=mention(t.user_id, t.first_name),
                user_id=t.user_id,
                cancel_url=f"https://t.me/{self.bot_username}?start=cancel_{t.id}",
                detail=_detail(t),
            ))
        return render_progress_card(snaps, card.max_tasks)

    async def render_card(self, user_id: int, force: bool = False) -> bool:
        """Edit the card; never more than once per PROGRESS_INTERVAL. Returns False when throttled."""
        card = self.cards.get(user_id)
        if not card or not card.message_id:
            return False
        async with card.lock:
            now = time.monotonic()
            if now - card.last_edit < config.progress_interval:
                return False
            if not self.user_tasks(user_id):
                return True
            text = self._render(card)
            if text == card.last_text and not force:
                return True
            card.last_edit = now
            ok = await safe_edit(self.bot, card.chat_id, card.message_id, text, K.progress_kb(card.id))
            if ok:
                card.last_text = text
            return True

    async def refresh(self, user_id: int, card_id: str) -> bool:
        card = self.cards.get(user_id)
        if not card or card.id != card_id:
            return True
        return await self.render_card(user_id, force=True)

    async def _card_loop(self, card: Card) -> None:
        try:
            while self.cards.get(card.user_id) is card:
                await asyncio.sleep(config.progress_interval)
                if self.cards.get(card.user_id) is not card:
                    break
                await self.render_card(card.user_id)
        except asyncio.CancelledError:
            pass

    async def _stop_card(self, user_id: int, delete: bool) -> None:
        card = self.cards.pop(user_id, None)
        if not card:
            return
        if card.loop and not card.loop.done() and card.loop is not asyncio.current_task():
            card.loop.cancel()
        if delete and card.message_id:
            await safe_delete(self.bot, card.chat_id, card.message_id)
