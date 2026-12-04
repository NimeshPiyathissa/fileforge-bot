"""Encode concurrency: a global limit (MAX_ENCODES) and a per-user limit from the plan."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from typing import AsyncIterator

from bot.config import config

_global: asyncio.Semaphore | None = None
_users: dict[int, tuple[int, asyncio.Semaphore]] = {}


def global_sem() -> asyncio.Semaphore:
    global _global
    if _global is None:
        _global = asyncio.Semaphore(max(1, config.max_encodes))
    return _global


def user_sem(user_id: int, limit: int) -> asyncio.Semaphore:
    current = _users.get(user_id)
    if current is None or current[0] != limit:
        current = (limit, asyncio.Semaphore(max(1, limit)))
        _users[user_id] = current
    return current[1]


@asynccontextmanager
async def encode_slot(user_id: int, per_user: int) -> AsyncIterator[None]:
    async with user_sem(user_id, per_user):
        async with global_sem():
            yield


def reset() -> None:
    """Tests: forget semaphores bound to a closed event loop."""
    global _global
    _global = None
    _users.clear()
