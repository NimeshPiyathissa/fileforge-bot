"""rclone uploads with live progress parsed from rclone's JSON stats log."""
from __future__ import annotations

import configparser
import json
import logging
import os

from bot.config import config
from bot.queue.task import Task
from bot.utils import proc

log = logging.getLogger(__name__)
RCLONE = os.getenv("RCLONE_BIN", "rclone")


class RcloneError(RuntimeError):
    pass


def list_remotes(conf_text: str | None) -> list[str]:
    if not conf_text:
        return []
    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read_string(conf_text)
    except configparser.Error:
        return []
    return parser.sections()


def validate_conf(data: bytes) -> list[str]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RcloneError("rclone.conf must be a UTF-8 text file") from exc
    remotes = list_remotes(text)
    if not remotes:
        raise RcloneError("No remotes found in rclone.conf")
    return remotes


def owner_conf_text() -> str | None:
    if config.rclone_config and os.path.exists(config.rclone_config):
        with open(config.rclone_config, encoding="utf-8", errors="ignore") as fh:
            return fh.read()
    return None


def owner_configured() -> bool:
    return bool(owner_conf_text())


def parse_stats(line: str) -> tuple[float, float] | None:
    try:
        data = json.loads(line)
    except (json.JSONDecodeError, TypeError):
        return None
    stats = data.get("stats") if isinstance(data, dict) else None
    if not stats:
        return None
    return float(stats.get("bytes") or 0), float(stats.get("totalBytes") or 0)


async def upload(task: Task, path: str, name: str, conf_path: str, remote: str, folder: str | None) -> str | None:
    """Upload and return a share link when the remote supports `rclone link`."""
    if not remote:
        raise RcloneError("No rclone remote selected. Choose one in Cloud Tools.")
    folder = (folder or "").strip("/")
    target = f"{remote}:{folder + '/' if folder else ''}{name}"
    total = os.path.getsize(path)

    def on_line(line: str) -> None:
        parsed = parse_stats(line)
        if parsed:
            done, tot = parsed
            try:
                task.report(done, tot or total)
            except Exception:  # noqa: BLE001
                pass

    await proc.run(
        [RCLONE, "copyto", path, target, "--config", conf_path, "--use-json-log", "--stats", "2s",
         "--stats-log-level", "NOTICE", "--log-level", "NOTICE", "--retries", "3"],
        on_stderr=on_line,
    )
    task.report(total, total)
    try:
        _, out, _ = await proc.run([RCLONE, "link", target, "--config", conf_path])
        link = out.strip().splitlines()[-1] if out.strip() else None
        return link if link and link.startswith("http") else None
    except proc.ProcessError:
        return None
