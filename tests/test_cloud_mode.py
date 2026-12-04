"""USE_LOCAL_BOT_API=false: cloud Bot API for the UI, Pyrofork for every transfer."""
import asyncio
import os

import pytest

from bot.config import MB, Config
from bot.queue.task import Task
from bot.services import downloader, engine, uploader


def _cfg(monkeypatch, **env) -> Config:
    for key in ("USE_LOCAL_BOT_API", "BOT_API_URL"):
        monkeypatch.delenv(key, raising=False)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    return Config()


def test_mode_selection(monkeypatch):
    assert _cfg(monkeypatch).local_api_url == ""
    # BOT_API_URL alone keeps the old behaviour (local server)
    assert _cfg(monkeypatch, BOT_API_URL="http://bot-api:8081").local_api_url == "http://bot-api:8081"
    # explicit false wins even when a URL is left in .env
    off = _cfg(monkeypatch, BOT_API_URL="http://bot-api:8081", USE_LOCAL_BOT_API="false")
    assert off.local_api_url == "" and off.botapi_download_limit == 20 * MB and off.botapi_upload_limit == 50 * MB
    on = _cfg(monkeypatch, BOT_API_URL="http://bot-api:8081", USE_LOCAL_BOT_API="true")
    assert on.botapi_download_limit == on.botapi_upload_limit == 2000 * MB
    # true without a URL cannot use a local server
    assert _cfg(monkeypatch, USE_LOCAL_BOT_API="true").local_api_url == ""


def test_engine_label_cloud(monkeypatch):
    cfg = _cfg(monkeypatch, BOT_API_URL="http://bot-api:8081", USE_LOCAL_BOT_API="false", TDLIB_VERSION="1.8.0")
    monkeypatch.setattr(engine, "config", cfg)
    monkeypatch.setattr(engine, "_cached", None)
    assert engine.engine_label() == "Bot API"
    assert asyncio.run(engine.detect_engine()) == "Bot API"
    cfg = _cfg(monkeypatch, BOT_API_URL="http://bot-api:8081", TDLIB_VERSION="1.8.0")
    monkeypatch.setattr(engine, "config", cfg)
    assert asyncio.run(engine.detect_engine()) == "TDLib v1.8.0"


class _NoMtproto:
    async def bot(self):
        return None


def _task() -> Task:
    return Task(user_id=1, chat_id=1, first_name="T", source="tg", message_id=5, new_name="a.mkv",
                original_name="a.mkv", file_size=0, media_type="document")


def test_cloud_fallback_refuses_big_files(monkeypatch, tmp_path):
    cfg = _cfg(monkeypatch, USE_LOCAL_BOT_API="false")
    monkeypatch.setattr(downloader, "config", cfg)
    monkeypatch.setattr(downloader, "clients", _NoMtproto())
    monkeypatch.setattr(uploader, "config", cfg)
    monkeypatch.setattr(uploader, "clients", _NoMtproto())

    with pytest.raises(downloader.DownloadError, match="20MB"):
        asyncio.run(downloader.download_telegram(None, _task(), 1, 5, "FID", str(tmp_path / "x.bin"), 21 * MB))

    big = tmp_path / "big.bin"
    with open(big, "wb") as fh:
        fh.truncate(51 * MB)
    opts = uploader.TgOptions(caption="c", thumb=None, as_document=True, spoiler=False, caption_above=False,
                              upload_chat=None)
    with pytest.raises(uploader.UploadError, match="50MB"):
        asyncio.run(uploader.upload_telegram(None, _task(), str(big), opts))
    os.remove(big)
