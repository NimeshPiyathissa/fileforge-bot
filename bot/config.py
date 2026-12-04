"""Runtime configuration loaded from environment variables / .env file."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

if not os.getenv("BOT_NO_DOTENV"):  # tests set this so a real .env never leaks in
    try:  # python-dotenv is optional at import time
        from dotenv import load_dotenv

        load_dotenv(interpolate=False)  # literal values, the same as systemd EnvironmentFile
    except Exception:  # pragma: no cover
        pass


def _int(name: str, default: int = 0) -> int:
    raw = os.getenv(name, "").strip()
    try:
        return int(raw) if raw else default
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _ids(name: str) -> list[int]:
    out: list[int] = []
    for part in os.getenv(name, "").replace(",", " ").split():
        try:
            out.append(int(part))
        except ValueError:
            continue
    return out


def _chat(name: str) -> int | str | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        return int(raw)
    except ValueError:
        return raw if raw.startswith("@") else f"@{raw}"


GB = 1024 ** 3
MB = 1024 ** 2


@dataclass
class Config:
    # --- Telegram -----------------------------------------------------------
    bot_token: str = field(default_factory=lambda: os.getenv("BOT_TOKEN", "").strip())
    api_id: int = field(default_factory=lambda: _int("API_ID"))
    api_hash: str = field(default_factory=lambda: os.getenv("API_HASH", "").strip())
    bot_api_url: str = field(default_factory=lambda: os.getenv("BOT_API_URL", "").strip().rstrip("/"))
    # false = cloud Bot API (api.telegram.org) for the UI; Pyrofork (MTProto) then moves every file.
    # Unset = use the local server whenever BOT_API_URL is set.
    use_local_bot_api: bool = field(
        default_factory=lambda: _bool("USE_LOCAL_BOT_API", bool(os.getenv("BOT_API_URL", "").strip())))
    bot_api_stat_url: str = field(default_factory=lambda: os.getenv("BOT_API_STAT_URL", "").strip())
    tdlib_version: str = field(default_factory=lambda: os.getenv("TDLIB_VERSION", "").strip())
    premium_session: str = field(default_factory=lambda: os.getenv("PREMIUM_SESSION", "").strip())
    dump_channel: int | str | None = field(default_factory=lambda: _chat("DUMP_CHANNEL"))
    owner_ids: list[int] = field(default_factory=lambda: _ids("OWNER_IDS"))
    log_channel: int | str | None = field(default_factory=lambda: _chat("LOG_CHANNEL"))
    fsub_channel: int | str | None = field(default_factory=lambda: _chat("FSUB_CHANNEL"))

    # --- UI -------------------------------------------------------------------
    privacy_contact: str = field(default_factory=lambda: os.getenv("PRIVACY_CONTACT", "").strip())

    # --- Storage ------------------------------------------------------------
    mongo_uri: str = field(default_factory=lambda: os.getenv("MONGO_URI", "mongodb://localhost:27017").strip())
    mongo_db: str = field(default_factory=lambda: os.getenv("MONGO_DB", "file_rename_bot").strip())
    redis_url: str = field(default_factory=lambda: os.getenv("REDIS_URL", "").strip())
    encryption_key: str = field(default_factory=lambda: os.getenv("ENCRYPTION_KEY", "").strip())
    download_dir: Path = field(default_factory=lambda: Path(os.getenv("DOWNLOAD_DIR", "downloads")).resolve())
    session_dir: Path = field(default_factory=lambda: Path(os.getenv("SESSION_DIR", "sessions")).resolve())
    log_file: Path = field(default_factory=lambda: Path(os.getenv("LOG_FILE", "logs/bot.log")).resolve())
    temp_dir: Path = field(default_factory=lambda: Path(os.getenv("TEMP_DIR", "temp")).resolve())

    # --- Disk housekeeping ---------------------------------------------------
    # files in DOWNLOAD_DIR / TEMP_DIR older than this that no task needs are deleted (every 30 minutes)
    cleanup_max_age: float = field(default_factory=lambda: max(0.25, _float("CLEANUP_MAX_AGE_HOURS", 6.0)) * 3600)
    # below this much free space new tasks are refused and the owners are told (0 = off)
    min_free_disk: int = field(default_factory=lambda: int(max(0.0, _float("MIN_FREE_DISK_GB", 3.0)) * GB))

    # --- Uploads ------------------------------------------------------------
    default_upload: str = field(default_factory=lambda: os.getenv("DEFAULT_UPLOAD", "Telegram").strip())
    gdrive_folder_id: str = field(default_factory=lambda: os.getenv("GDRIVE_FOLDER_ID", "").strip())
    gdrive_credentials: str = field(default_factory=lambda: os.getenv("GDRIVE_CREDENTIALS", "").strip())
    gdrive_index_url: str = field(default_factory=lambda: os.getenv("GDRIVE_INDEX_URL", "").strip().rstrip("/"))
    rclone_config: str = field(default_factory=lambda: os.getenv("RCLONE_CONFIG", "").strip())
    rclone_remote: str = field(default_factory=lambda: os.getenv("RCLONE_REMOTE", "").strip())
    rclone_path: str = field(default_factory=lambda: os.getenv("RCLONE_PATH", "").strip())

    # --- Limits -------------------------------------------------------------
    # One set of limits for every user (the bot is free; there are no plans)
    max_tasks_per_user: int = field(default_factory=lambda: _int("MAX_TASKS_PER_USER", 20))
    max_file_size_raw: str = field(default_factory=lambda: os.getenv("MAX_FILE_SIZE", "").strip())
    max_bulk_links: int = field(default_factory=lambda: _int("MAX_BULK_LINKS", 200))
    max_parallel_downloads: int = field(default_factory=lambda: _int("MAX_PARALLEL_DOWNLOADS", 3))
    max_video_duration_raw: str = field(default_factory=lambda: os.getenv("MAX_VIDEO_DURATION", "6h").strip())
    global_concurrency: int = field(default_factory=lambda: _int("GLOBAL_CONCURRENCY", 4))
    resume_tasks: bool = field(default_factory=lambda: _bool("RESUME_TASKS", True))
    rate_limit_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MINUTE", 40))
    progress_interval: float = field(default_factory=lambda: _float("PROGRESS_INTERVAL", 3.0))
    bot_version: str = field(default_factory=lambda: os.getenv("BOT_VERSION", "1.0.1").strip())

    # --- Video editor ---------------------------------------------------------
    max_encodes: int = field(default_factory=lambda: _int("MAX_ENCODES", 1))
    fonts_dir: Path = field(default_factory=lambda: Path(os.getenv("FONTS_DIR", "fonts")).resolve())
    font_cache_dir: Path = field(default_factory=lambda: Path(os.getenv("FONT_CACHE_DIR", "font_cache")).resolve())

    @property
    def max_file_size(self) -> int:
        """MAX_FILE_SIZE, default 4GB with a PREMIUM_SESSION (Premium account uploads) and 2GB without."""
        from bot.utils.filename import parse_size

        size = parse_size(self.max_file_size_raw) if self.max_file_size_raw else None
        if size:
            return size
        return 4 * GB if self.has_premium_session else 2 * GB

    @property
    def max_video_duration(self) -> int:
        """MAX_VIDEO_DURATION for the editor in seconds (default 6h)."""
        from bot.utils.filename import parse_duration

        return parse_duration(self.max_video_duration_raw) or 6 * 3600

    @property
    def local_api_url(self) -> str:
        """Base URL of the local Bot API server, or "" when the cloud Bot API is used."""
        return self.bot_api_url if self.use_local_bot_api and self.bot_api_url else ""

    @property
    def botapi_download_limit(self) -> int:
        """Largest file the Bot API itself can download (used only when MTProto is unavailable)."""
        return 2000 * MB if self.local_api_url else 20 * MB

    @property
    def botapi_upload_limit(self) -> int:
        """Largest file the Bot API itself can upload (used only when MTProto is unavailable)."""
        return 2000 * MB if self.local_api_url else 50 * MB

    @property
    def has_premium_session(self) -> bool:
        return bool(self.premium_session)

    @property
    def max_split_size(self) -> int:
        """Largest allowed Telegram part size."""
        return 4 * GB if self.has_premium_session else int(1.95 * GB)

    @property
    def default_split_size(self) -> int:
        return int(1.95 * GB)

    def is_owner(self, user_id: int | None) -> bool:
        return bool(user_id) and user_id in self.owner_ids


config = Config()
