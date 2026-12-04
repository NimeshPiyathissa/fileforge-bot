"""Fernet encryption for stored secrets (bot tokens, rclone.conf, token.pickle)."""
from __future__ import annotations

import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

from bot.config import config

log = logging.getLogger(__name__)


def _fernet() -> Fernet:
    key = config.encryption_key
    if not key:
        if not config.bot_token:
            raise RuntimeError("ENCRYPTION_KEY is not set")
        # deterministic fallback derived from the bot token; set ENCRYPTION_KEY in production
        log.warning("ENCRYPTION_KEY not set - deriving a key from BOT_TOKEN")
        key = base64.urlsafe_b64encode(hashlib.sha256(config.bot_token.encode()).digest()).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(data: bytes | str) -> bytes:
    if isinstance(data, str):
        data = data.encode()
    return _fernet().encrypt(data)


def decrypt(token: bytes | None) -> bytes | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(bytes(token))
    except InvalidToken:
        log.error("Could not decrypt a stored secret (ENCRYPTION_KEY changed?)")
        return None


def decrypt_str(token: bytes | None) -> str | None:
    raw = decrypt(token)
    return raw.decode() if raw is not None else None
