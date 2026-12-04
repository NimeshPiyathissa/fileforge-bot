"""Outer middlewares: user registration + ban check, rate limit, force-subscribe."""
from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.utils.helpers import mention, quote

log = logging.getLogger(__name__)
Handler = Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]]


def _user_of(event: TelegramObject):
    return getattr(event, "from_user", None)


class UserMiddleware(BaseMiddleware):
    """Registers users (cached), blocks banned users."""

    def __init__(self, db: BaseDatabase) -> None:
        self.db = db
        self._seen: dict[int, tuple[float, dict]] = {}

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        user = _user_of(event)
        if user is None or user.is_bot:
            return await handler(event, data)
        cached = self._seen.get(user.id)
        if cached and time.monotonic() - cached[0] < 300:
            doc = cached[1]
        else:
            doc = await self.db.ensure_user(user.id, user.first_name)
            self._seen[user.id] = (time.monotonic(), doc)
        if doc.get("banned") and not config.is_owner(user.id):
            if isinstance(event, CallbackQuery):
                await event.answer(T.BANNED, show_alert=True)
            elif isinstance(event, Message) and event.chat.type == "private":
                await event.answer(T.BANNED)
            return None
        return await handler(event, data)

    def forget(self, user_id: int) -> None:
        self._seen.pop(user_id, None)


class RateLimitMiddleware(BaseMiddleware):
    """Sliding-window limit per user. Uses Redis when REDIS_URL is set, memory otherwise."""

    def __init__(self, per_minute: int) -> None:
        self.per_minute = per_minute
        self.hits: dict[int, deque] = defaultdict(deque)
        self.redis = None
        if config.redis_url:
            try:
                from redis.asyncio import Redis

                self.redis = Redis.from_url(config.redis_url)
            except Exception:  # noqa: BLE001
                log.warning("Redis unavailable, using in-memory rate limiting")

    async def _limited(self, user_id: int) -> bool:
        if self.per_minute <= 0 or config.is_owner(user_id):
            return False
        if self.redis is not None:
            try:
                key = f"rl:{user_id}:{int(time.time() // 60)}"
                count = await self.redis.incr(key)
                if count == 1:
                    await self.redis.expire(key, 70)
                return count > self.per_minute
            except Exception:  # noqa: BLE001
                log.debug("redis rate limit failed", exc_info=True)
        now = time.monotonic()
        window = self.hits[user_id]
        while window and now - window[0] > 60:
            window.popleft()
        window.append(now)
        return len(window) > self.per_minute

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        user = _user_of(event)
        if user and isinstance(event, (Message, CallbackQuery)) and await self._limited(user.id):
            if isinstance(event, CallbackQuery):
                await event.answer("Slow down ⏳", show_alert=False)
            return None
        return await handler(event, data)


class ForceSubMiddleware(BaseMiddleware):
    """Requires membership of FSUB_CHANNEL before using the bot."""

    def __init__(self) -> None:
        self.ok: dict[int, float] = {}
        self.invite: str | None = None

    async def _is_member(self, bot: Bot, user_id: int) -> bool:
        if not config.fsub_channel or config.is_owner(user_id):
            return True
        last = self.ok.get(user_id)
        if last and time.monotonic() - last < 600:
            return True
        try:
            member = await bot.get_chat_member(config.fsub_channel, user_id)
            joined = member.status in {"creator", "administrator", "member", "restricted"}
        except Exception as exc:  # noqa: BLE001
            log.warning("fsub check failed (is the bot admin in FSUB_CHANNEL?): %s", exc)
            return True
        if joined:
            self.ok[user_id] = time.monotonic()
        return joined

    async def _invite(self, bot: Bot) -> str:
        if self.invite:
            return self.invite
        chat = config.fsub_channel
        if isinstance(chat, str) and chat.startswith("@"):
            self.invite = f"https://t.me/{chat[1:]}"
        else:
            try:
                self.invite = (await bot.get_chat(chat)).invite_link or await bot.export_chat_invite_link(chat)
            except Exception:  # noqa: BLE001
                chat_id = str(chat)
                # private channel the bot can't create a link for: the t.me/c link opens it for members
                self.invite = f"https://t.me/c/{chat_id[4:]}" if chat_id.startswith("-100") else "https://t.me"
        return self.invite

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        if not config.fsub_channel:
            return await handler(event, data)
        user = _user_of(event)
        bot: Bot = data["bot"]
        if user is None:
            return await handler(event, data)
        if isinstance(event, CallbackQuery) and event.data == "fs:chk":
            self.ok.pop(user.id, None)
            if await self._is_member(bot, user.id):
                await event.answer("Thanks for joining ✅")
                try:
                    await event.message.delete()
                except Exception:  # noqa: BLE001
                    pass
            else:
                await event.answer("You haven't joined yet.", show_alert=True)
            return None
        if await self._is_member(bot, user.id):
            return await handler(event, data)
        if isinstance(event, CallbackQuery):
            await event.answer("Join the channel first.", show_alert=True)
            return None
        if isinstance(event, Message) and event.chat.type == "private":
            await event.answer(T.FSUB_TEXT.format(mention=mention(user.id, user.first_name)),
                               reply_markup=K.fsub_kb(await self._invite(bot)),
                               reply_parameters=quote(event.message_id))
        return None


class CallbackDebounceMiddleware(BaseMiddleware):
    """Drops a second identical tap on a button that starts work (Process Now, quality pick, Start All, Merge Now,
    Download Selected, Retry) within `window` seconds. The handlers also guard their own state; this stops the
    second update before it does any work."""

    PREFIXES = ("e:", "dq:", "gd:", "bk:", "mg:now", "qa:")
    STARTERS = (":go", ":rt", "mg:now")

    def __init__(self, window: float = 1.5) -> None:
        self.window = window
        self.last: dict[tuple[int, str], float] = {}

    def _starts_work(self, data: str) -> bool:
        return data.startswith(self.PREFIXES) and (data.endswith(self.STARTERS) or data.startswith(("dq:", "qa:")))

    async def __call__(self, handler: Handler, event: TelegramObject, data: dict[str, Any]) -> Any:
        if isinstance(event, CallbackQuery) and event.data and event.from_user and self._starts_work(event.data):
            key = (event.from_user.id, event.data)
            now = time.monotonic()
            if now - self.last.get(key, 0.0) < self.window:
                try:
                    await event.answer(T.PLEASE_WAIT)
                except Exception:  # noqa: BLE001
                    pass
                return None
            self.last[key] = now
            if len(self.last) > 5000:
                for k in [k for k, t in self.last.items() if now - t > self.window]:
                    self.last.pop(k, None)
        return await handler(event, data)
