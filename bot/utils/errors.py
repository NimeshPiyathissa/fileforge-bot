"""Error reporting to LOG_CHANNEL with secrets redacted, plus a logging filter for tokens."""
from __future__ import annotations

import html
import logging
import re
import traceback

from aiogram import Bot

from bot.config import config

log = logging.getLogger(__name__)
_TOKEN_RE = re.compile(r"\b\d{6,12}:[A-Za-z0-9_-]{30,}\b")
_SESSION_RE = re.compile(r"\b[A-Za-z0-9_-]{200,}={0,2}")


def redact(text: str) -> str:
    text = _TOKEN_RE.sub("<bot-token>", text)
    text = _SESSION_RE.sub("<secret>", text)
    for secret in (config.bot_token, config.api_hash, config.premium_session, config.encryption_key):
        if secret and len(secret) > 6:
            text = text.replace(secret, "<secret>")
    return text


class RedactFilter(logging.Filter):
    """Never let tokens or session strings reach log files."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # noqa: BLE001
            return True
        clean = redact(msg)
        if clean != msg:
            record.msg = clean
            record.args = ()
        return True


async def report_error(bot: Bot, context: str, exc: BaseException) -> None:
    if not config.log_channel:
        return
    tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))[-3000:]
    text = f"<b>⚠️ Error</b> in <code>{html.escape(redact(context))}</code>\n\n<pre>{html.escape(redact(tb))}</pre>"
    try:
        await bot.send_message(config.log_channel, text[:4096])
    except Exception as err:  # noqa: BLE001
        log.debug("could not report error to LOG_CHANNEL: %s", err)
