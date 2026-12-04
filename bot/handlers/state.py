"""In-memory registry of prompts waiting for user input, each with its own timeout."""
from __future__ import annotations

import asyncio
import secrets
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

from bot.utils.helpers import spawn

TimeoutCb = Callable[[], Awaitable[None]]


@dataclass
class Pending:
    kind: str  # "setting" | "rename" | "merge" | "edit" | "font" | "dl" | "cookies" | "platform"
    user_id: int
    chat_id: int
    message_id: int | None  # the prompt / menu message
    data: dict[str, Any] = field(default_factory=dict)
    token: str = field(default_factory=lambda: secrets.token_hex(4))
    timer: asyncio.Task | None = None

    def cancel_timer(self) -> None:
        if self.timer and not self.timer.done() and self.timer is not asyncio.current_task():
            self.timer.cancel()


class PendingRegistry:
    """Separate slots so a settings prompt and a rename prompt can coexist."""

    def __init__(self) -> None:
        self.inputs: dict[int, Pending] = {}  # settings / editor / downloader / font prompts
        self.renames: dict[int, Pending] = {}  # Manual Rename Mode
        self.merges: dict[int, Pending] = {}  # PDF merge sessions

    def _arm(self, slot: dict, key: Any, pending: Pending, timeout: float, on_timeout: TimeoutCb) -> Pending:
        old = slot.get(key)
        if old is not None:
            old.cancel_timer()
        slot[key] = pending

        async def _wait() -> None:
            await asyncio.sleep(timeout)
            if slot.get(key) is pending:
                slot.pop(key, None)
                await on_timeout()

        pending.timer = spawn(_wait(), f"timeout-{pending.kind}")
        return pending

    def restart(self, slot: dict, key: Any, timeout: float, on_timeout: TimeoutCb) -> None:
        pending = slot.get(key)
        if pending is not None:
            pending.cancel_timer()
            self._arm(slot, key, pending, timeout, on_timeout)

    def set_input(self, p: Pending, timeout: float, on_timeout: TimeoutCb) -> Pending:
        return self._arm(self.inputs, p.user_id, p, timeout, on_timeout)

    def set_rename(self, p: Pending, timeout: float, on_timeout: TimeoutCb) -> Pending:
        return self._arm(self.renames, p.user_id, p, timeout, on_timeout)

    def set_merge(self, p: Pending, timeout: float, on_timeout: TimeoutCb) -> Pending:
        return self._arm(self.merges, p.user_id, p, timeout, on_timeout)

    @staticmethod
    def pop(slot: dict, key: Any) -> Pending | None:
        p = slot.pop(key, None)
        if p is not None:
            p.cancel_timer()
        return p

    def clear_user(self, user_id: int) -> list[Pending]:
        removed = []
        for slot in (self.inputs, self.renames, self.merges):
            p = self.pop(slot, user_id)
            if p:
                removed.append(p)
        return [p for p in removed if p]


pending = PendingRegistry()
