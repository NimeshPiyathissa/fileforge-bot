"""MTProto clients (Pyrofork) used for large transfers with real progress.

* main bot client   - downloads every Telegram file and uploads files up to 2GB
* premium session   - uploads files between 2GB and 4GB (to DUMP_CHANNEL, then copied by the bot)
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from bot.config import config

log = logging.getLogger(__name__)


def _client_cls():
    try:
        from pyrogram import Client  # provided by the pyrofork package
    except ImportError:  # pragma: no cover
        return None
    return Client


class ClientPool:
    def __init__(self) -> None:
        self._bot: Any = None
        self._user: Any = None
        self._lock = asyncio.Lock()
        self.user_is_premium = False
        self._bot_failed = False

    @property
    def available(self) -> bool:
        return bool(_client_cls() and config.api_id and config.api_hash)

    def _make(self, name: str, **kwargs: Any) -> Any:
        Client = _client_cls()
        config.session_dir.mkdir(parents=True, exist_ok=True)
        return Client(
            name,
            api_id=config.api_id,
            api_hash=config.api_hash,
            workdir=str(config.session_dir),
            no_updates=True,
            sleep_threshold=120,
            **kwargs,
        )

    async def bot(self) -> Any:
        if not self.available or self._bot_failed:
            return None
        async with self._lock:
            if self._bot is None:
                try:
                    client = self._make("main_bot", bot_token=config.bot_token)
                    await client.start()
                    self._bot = client
                    log.info("MTProto bot client started")
                except Exception:  # noqa: BLE001
                    self._bot_failed = True
                    log.exception("Could not start MTProto bot client - falling back to Bot API transfers")
                    return None
            return self._bot

    async def user(self) -> Any:
        if not self.available or not config.premium_session:
            return None
        async with self._lock:
            if self._user is None:
                try:
                    client = self._make("premium_user", session_string=config.premium_session, in_memory=True)
                    await client.start()
                    me = await client.get_me()
                    self.user_is_premium = bool(getattr(me, "is_premium", False))
                    if not self.user_is_premium:
                        log.warning("PREMIUM_SESSION account is not Telegram Premium - 4GB uploads will fail")
                    # an in-memory session knows no peers yet: load dialogs so DUMP_CHANNEL (-100…) resolves
                    try:
                        async for _ in client.get_dialogs(limit=300):
                            pass
                        if config.dump_channel:
                            await client.get_chat(config.dump_channel)
                    except Exception as exc:  # noqa: BLE001
                        log.warning("Premium session cannot see DUMP_CHANNEL yet: %s", exc)
                    self._user = client
                    log.info("Premium user session started")
                except Exception:  # noqa: BLE001
                    log.exception("Could not start the premium user session")
                    return None
            return self._user

    @staticmethod
    async def _stop(client: Any) -> None:
        try:
            await client.stop()
        except Exception:  # noqa: BLE001
            pass

    async def stop_all(self) -> None:
        for client in [self._bot, self._user]:
            if client is not None:
                await self._stop(client)


clients = ClientPool()
