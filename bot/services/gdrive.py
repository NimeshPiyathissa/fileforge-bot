"""Google Drive uploads (service account JSON, OAuth token.json or token.pickle)."""
from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import pickle
from urllib.parse import quote

from bot.config import config
from bot.queue.task import Task, TaskCancelled

log = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/drive"]
CHUNK = 50 * 1024 * 1024


class GdriveError(RuntimeError):
    pass


class _SafeUnpickler(pickle.Unpickler):
    """token.pickle files come from users: only allow the Google credentials class graph."""

    ALLOWED = {
        ("google.oauth2.credentials", "Credentials"),
        ("datetime", "datetime"),
        ("datetime", "timezone"),
        ("datetime", "timedelta"),
        ("builtins", "set"),
        ("builtins", "frozenset"),
        ("copyreg", "_reconstructor"),
        ("builtins", "object"),
    }

    def find_class(self, module: str, name: str):  # noqa: ANN201
        if (module, name) in self.ALLOWED:
            return super().find_class(module, name)
        raise pickle.UnpicklingError(f"forbidden class {module}.{name}")


def load_user_credentials(data: bytes):
    """Accept token.pickle (restricted unpickling) or an authorized-user token.json."""
    from google.oauth2.credentials import Credentials

    try:
        info = json.loads(data.decode("utf-8"))
        return Credentials.from_authorized_user_info(info, SCOPES)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        pass
    try:
        creds = _SafeUnpickler(io.BytesIO(data)).load()
    except Exception as exc:  # noqa: BLE001
        raise GdriveError(f"Invalid token.pickle: {exc}") from exc
    if not isinstance(creds, Credentials):
        raise GdriveError("token.pickle does not contain Google OAuth credentials")
    return creds


def validate_token_file(data: bytes) -> None:
    load_user_credentials(data)


def _owner_credentials():
    path = config.gdrive_credentials
    if not path or not os.path.exists(path):
        return None
    with open(path, "rb") as fh:
        data = fh.read()
    if path.endswith(".json"):
        info = json.loads(data)
        if info.get("type") == "service_account":
            from google.oauth2 import service_account

            return service_account.Credentials.from_service_account_info(info, scopes=SCOPES)
    return load_user_credentials(data)


def owner_configured() -> bool:
    return bool(config.gdrive_credentials and os.path.exists(config.gdrive_credentials))


def _refresh(creds) -> None:
    from google.auth.transport.requests import Request

    if not creds.valid:
        creds.refresh(Request())


def _upload_sync(task: Task, path: str, name: str, folder_id: str | None, creds) -> str:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    _refresh(creds)
    service = build("drive", "v3", credentials=creds, cache_discovery=False)
    meta = {"name": name}
    if folder_id:
        meta["parents"] = [folder_id]
    media = MediaFileUpload(path, resumable=True, chunksize=CHUNK)
    request = service.files().create(body=meta, media_body=media, fields="id", supportsAllDrives=True)
    total = os.path.getsize(path)
    response = None
    while response is None:
        if task.cancelled:
            raise TaskCancelled()
        status, response = request.next_chunk(num_retries=5)
        if status:
            task.report(status.resumable_progress, total)
    task.report(total, total)
    return response["id"]


async def upload(task: Task, path: str, name: str, folder_id: str | None, user_token: bytes | None,
                 index_url: str | None) -> tuple[str, str | None]:
    """Returns (drive link, index link)."""
    creds = load_user_credentials(user_token) if user_token else _owner_credentials()
    if creds is None:
        raise GdriveError("Google Drive is not configured. Upload your token.pickle in Import/Export.")
    folder = folder_id or (None if user_token else config.gdrive_folder_id) or None
    file_id = await asyncio.to_thread(_upload_sync, task, path, name, folder, creds)
    link = f"https://drive.google.com/file/d/{file_id}/view?usp=drivesdk"
    index = (index_url or ("" if user_token else config.gdrive_index_url)).rstrip("/")
    index_link = f"{index}/{quote(name)}" if index else None
    return link, index_link
