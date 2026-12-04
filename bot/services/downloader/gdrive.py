"""Google Drive downloads: file / folder / Docs links, Drive API with the user's (MY) or owner's (OWNER) token,
public-file fallback with the large-file confirm step, folder listing for the selection card."""
from __future__ import annotations

import asyncio
import html as htmllib
import io
import logging
import os
import re
from dataclasses import dataclass
from urllib.parse import urlencode, urljoin

import aiohttp

from bot.queue.task import Task
from bot.services import gdrive as G
from bot.services.downloader import DownloadError
from bot.services.downloader.detect import query_id
from bot.services.downloader.direct import UA, _request, filename_from
from bot.utils.filename import source_filename

log = logging.getLogger(__name__)
FOLDER_MIME = "application/vnd.google-apps.folder"
EXPORTS = {
    "application/vnd.google-apps.document": ("application/pdf", "pdf"),
    "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                                "xlsx"),
    "application/vnd.google-apps.presentation": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation", "pptx"),
    "application/vnd.google-apps.drawing": ("application/pdf", "pdf"),
}
DOC_KINDS = {"document": "application/vnd.google-apps.document",
             "spreadsheets": "application/vnd.google-apps.spreadsheet",
             "presentation": "application/vnd.google-apps.presentation"}
MAX_FOLDER_FILES = 500
PUBLIC_URL = "https://drive.usercontent.google.com/download"


class DriveError(DownloadError):
    pass


@dataclass
class DriveLink:
    kind: str  # file | folder | doc
    id: str
    mime: str | None = None  # Docs links know their type


@dataclass
class DriveFile:
    id: str
    name: str
    size: int
    mime: str
    path: str = ""  # folder path inside the shared folder ("Season 1/Extras")
    thumbnail: str | None = None  # Drive thumbnailLink, requested at 1280px

    @property
    def is_doc(self) -> bool:
        return self.mime in EXPORTS

    @property
    def final_name(self) -> str:
        if self.is_doc:
            return source_filename(f"{self.name}.{EXPORTS[self.mime][1]}")
        return source_filename(self.name)

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "size": self.size, "mime": self.mime, "path": self.path,
                "thumbnail": self.thumbnail}

    @classmethod
    def from_dict(cls, d: dict) -> "DriveFile":
        return cls(d["id"], d["name"], int(d.get("size") or 0), d.get("mime") or "", d.get("path") or "",
                   d.get("thumbnail"))


def large_thumbnail(link: str | None) -> str | None:
    """thumbnailLink ends with =s220; ask for the 1280px version instead."""
    if not link:
        return None
    return re.sub(r"=s\d+(-[a-z0-9-]+)?$", "=s1280", link) if re.search(r"=s\d+", link) else link + "=s1280"


_ID = r"([\w-]{10,})"


def parse_link(url: str) -> DriveLink | None:
    m = re.search(r"docs\.google\.com/(document|spreadsheets|presentation)/d/" + _ID, url)
    if m:
        return DriveLink("doc", m.group(2), DOC_KINDS[m.group(1)])
    m = re.search(r"/folders/" + _ID, url) or re.search(r"/drive/(?:u/\d+/)?folders/" + _ID, url)
    if m:
        return DriveLink("folder", m.group(1))
    m = re.search(r"/file/d/" + _ID, url)
    if m:
        return DriveLink("file", m.group(1))
    fid = query_id(url)
    if fid and re.fullmatch(_ID, fid):
        if "folderview" in url or "embeddedfolderview" in url:
            return DriveLink("folder", fid)
        return DriveLink("file", fid)
    return None


# ----------------------------------------------------------------------------
# credentials
# ----------------------------------------------------------------------------
def credentials(user_token: bytes | None, prefer_user: bool):
    """Ordered list of (label, credentials): MY token first when the user chose their own config."""
    out = []
    user = None
    if user_token:
        try:
            user = G.load_user_credentials(user_token)
        except Exception as exc:  # noqa: BLE001
            log.warning("user Drive token unusable: %s", exc)
    owner = None
    try:
        owner = G._owner_credentials()
    except Exception as exc:  # noqa: BLE001
        log.debug("owner Drive credentials unavailable: %s", exc)
    pairs = [("MY", user), ("OWNER", owner)] if prefer_user else [("OWNER", owner), ("MY", user)]
    for label, creds in pairs:
        if creds is not None:
            out.append((label, creds))
    return out


def _service(creds):
    from googleapiclient.discovery import build

    G._refresh(creds)
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _reason(exc: Exception) -> str:
    text = str(exc)
    for key in ("downloadQuotaExceeded", "userRateLimitExceeded", "rateLimitExceeded", "cannotDownloadFile",
                "notFound", "insufficientFilePermissions", "fileNotDownloadable"):
        if key in text:
            return key
    status = getattr(getattr(exc, "resp", None), "status", None)
    return f"http{status}" if status else exc.__class__.__name__


def friendly(reason: str) -> str:
    return {
        "downloadQuotaExceeded": "Google's download quota for this file is exceeded (too many people downloaded "
                                 "it in the last 24 hours). Try again later, or import your own token.pickle in "
                                 "/settings → Import/Export so the bot downloads it with your account.",
        "notFound": "The file was not found, or it is not shared with the account the bot uses.",
        "insufficientFilePermissions": "The file is not shared with the account the bot uses.",
        "cannotDownloadFile": "The owner disabled downloading for this file.",
        "fileNotDownloadable": "This Google file type can't be downloaded.",
    }.get(reason, f"Google Drive error ({reason}).")


def _meta_sync(creds, file_id: str) -> DriveFile:
    svc = _service(creds)
    f = svc.files().get(fileId=file_id, fields="id,name,size,mimeType,thumbnailLink",
                        supportsAllDrives=True).execute()
    return DriveFile(f["id"], f["name"], int(f.get("size") or 0), f["mimeType"],
                     thumbnail=large_thumbnail(f.get("thumbnailLink")))


def _list_sync(creds, folder_id: str) -> tuple[str, list[DriveFile]]:
    svc = _service(creds)
    root = svc.files().get(fileId=folder_id, fields="id,name,mimeType", supportsAllDrives=True).execute()
    if root.get("mimeType") != FOLDER_MIME:
        raise DriveError("This link is not a folder.")
    files: list[DriveFile] = []
    stack = [(folder_id, "")]
    while stack and len(files) < MAX_FOLDER_FILES:
        fid, path = stack.pop(0)
        token = None
        while True:
            resp = svc.files().list(
                q=f"'{fid}' in parents and trashed=false", pageSize=1000, pageToken=token,
                fields="nextPageToken, files(id,name,size,mimeType,thumbnailLink)", supportsAllDrives=True,
                includeItemsFromAllDrives=True, orderBy="folder,name").execute()
            for f in resp.get("files", []):
                if f["mimeType"] == FOLDER_MIME:
                    stack.append((f["id"], f"{path}/{f['name']}".strip("/")))
                elif f["mimeType"].startswith("application/vnd.google-apps.") and f["mimeType"] not in EXPORTS:
                    continue  # forms, sites, shortcuts...
                else:
                    files.append(DriveFile(f["id"], f["name"], int(f.get("size") or 0), f["mimeType"], path,
                                           large_thumbnail(f.get("thumbnailLink"))))
            token = resp.get("nextPageToken")
            if not token:
                break
    return root.get("name") or "Folder", files[:MAX_FOLDER_FILES]


def _download_sync(task: Task, creds, f: DriveFile, dest: str) -> str:
    from googleapiclient.http import MediaIoBaseDownload

    svc = _service(creds)
    if f.is_doc:
        request = svc.files().export_media(fileId=f.id, mimeType=EXPORTS[f.mime][0])
    else:
        request = svc.files().get_media(fileId=f.id, supportsAllDrives=True)
    with io.FileIO(dest, "wb") as fh:
        downloader = MediaIoBaseDownload(fh, request, chunksize=32 * 1024 * 1024)
        done = False
        while not done:
            status, done = downloader.next_chunk(num_retries=3)
            if status:
                task.report(status.resumable_progress, status.total_size or f.size or status.resumable_progress)
    return dest


async def metadata(link: DriveLink, user_token: bytes | None, prefer_user: bool) -> DriveFile:
    errors = []
    for label, creds in credentials(user_token, prefer_user):
        try:
            return await asyncio.to_thread(_meta_sync, creds, link.id)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{label}: {_reason(exc)}")
    # public file without API access: read the name/size from the download endpoint
    return await public_metadata(link)


async def list_folder(link: DriveLink, user_token: bytes | None, prefer_user: bool) -> tuple[str, list[DriveFile]]:
    creds_list = credentials(user_token, prefer_user)
    if not creds_list:
        raise DriveError("Folder links need Google Drive API access. Ask the owner to configure Google Drive, or "
                         "import your own token.pickle in /settings → Import/Export.")
    last = "notFound"
    for _label, creds in creds_list:
        try:
            return await asyncio.to_thread(_list_sync, creds, link.id)
        except DriveError:
            raise
        except Exception as exc:  # noqa: BLE001
            last = _reason(exc)
    raise DriveError(friendly(last))


async def download(task: Task, f: DriveFile, dest_dir: str, user_token: bytes | None, prefer_user: bool,
                   max_bytes: int = 0) -> tuple[str, str | None]:
    """Download with the API (trying MY then OWNER, or the other way round), then the public endpoint.

    Returns (path, notice) - notice explains a quota fallback to the user.
    """
    os.makedirs(dest_dir, exist_ok=True)
    if max_bytes and f.size and f.size > max_bytes:
        raise DriveError("The file is larger than your plan allows")
    dest = os.path.join(dest_dir, f.final_name)
    task.set_stage("Download", f.size)
    reasons = []
    for label, creds in credentials(user_token, prefer_user):
        try:
            await asyncio.to_thread(_download_sync, task, creds, f, dest)
            notice = None
            if reasons and reasons[0][1] == "downloadQuotaExceeded":
                notice = f"Google's quota was exceeded for the {reasons[0][0]} token, so the {label} token was used."
            return dest, notice
        except Exception as exc:  # noqa: BLE001
            if task.cancelled:
                raise
            reasons.append((label, _reason(exc)))
            log.info("Drive API download with %s token failed: %s", label, reasons[-1][1])
    if f.is_doc:
        raise DriveError(friendly(reasons[-1][1]) if reasons else "Google Docs need Drive API access.")
    try:
        path = await public_download(task, f.id, dest_dir, max_bytes)
        return path, None
    except DriveError as exc:
        if reasons:
            quota = [r for r in reasons if r[1] == "downloadQuotaExceeded"]
            raise DriveError(friendly("downloadQuotaExceeded" if quota else reasons[-1][1])) from exc
        raise


# ----------------------------------------------------------------------------
# public endpoint (no API)
# ----------------------------------------------------------------------------
def _public_url(file_id: str, extra: dict | None = None) -> str:
    return PUBLIC_URL + "?" + urlencode({"id": file_id, "export": "download", **(extra or {})})


def parse_confirm_form(page: str, base: str) -> str | None:
    """The 'can't scan for viruses' page: rebuild the form's GET URL (id, export, confirm, uuid...)."""
    form = re.search(r'<form[^>]+id="download-form"[^>]+action="([^"]+)"(.*?)</form>', page, re.S)
    if not form:
        form = re.search(r'<form[^>]+action="([^"]+)"(.*?)</form>', page, re.S)
    if not form:
        m = re.search(r'href="(/uc\?export=download[^"]+confirm=[^"]+)"', page)
        return urljoin(base, htmllib.unescape(m.group(1))) if m else None
    action = htmllib.unescape(form.group(1))
    fields = dict(re.findall(r'<input[^>]+name="([^"]+)"[^>]+value="([^"]*)"', form.group(2)))
    return urljoin(base, action) + "?" + urlencode(fields)


def _quota_page(page: str) -> bool:
    low = page.lower()
    return "too many users have viewed or downloaded this file" in low or "quota exceeded" in low


async def public_metadata(link: DriveLink) -> DriveFile:
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as session:
        url = _public_url(link.id, {"confirm": "t"})
        resp = await _request(session, "GET", url, {"User-Agent": UA})
        try:
            ctype = resp.headers.get("Content-Type", "")
            if resp.status >= 400:
                raise DriveError(friendly("notFound"))
            if ctype.startswith("text/html"):
                page = (await resp.content.read(400_000)).decode("utf-8", "replace")
                if _quota_page(page):
                    raise DriveError(friendly("downloadQuotaExceeded"))
                m = re.search(r'<a href="/open\?id=[^"]+">([^<]+)</a>', page) or re.search(
                    r"<span class=\"uc-name-size\"><a[^>]*>([^<]+)</a>", page)
                size = re.search(r"\(([\d.]+[KMGT]?)\)</span>", page)
                name = htmllib.unescape(m.group(1)) if m else f"{link.id}.bin"
                from bot.utils.filename import parse_size

                return DriveFile(link.id, name, parse_size(size.group(1) + "B") if size else 0, "")
            name = filename_from(str(resp.url), resp.headers.get("Content-Disposition"), ctype)
            return DriveFile(link.id, name, int(resp.headers.get("Content-Length") or 0), ctype)
        finally:
            resp.release()


async def public_download(task: Task, file_id: str, dest_dir: str, max_bytes: int = 0) -> str:
    url = _public_url(file_id, {"confirm": "t"})
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None, sock_read=120)) as session:
        for _ in range(3):
            resp = await _request(session, "GET", url, {"User-Agent": UA})
            try:
                if resp.status >= 400:
                    raise DriveError(friendly("notFound"))
                ctype = resp.headers.get("Content-Type", "")
                if ctype.startswith("text/html"):
                    page = (await resp.content.read(400_000)).decode("utf-8", "replace")
                    if _quota_page(page):
                        raise DriveError(friendly("downloadQuotaExceeded"))
                    nxt = parse_confirm_form(page, str(resp.url))
                    if not nxt or nxt == url:
                        raise DriveError("The file is not public (share it as 'Anyone with the link').")
                    url = nxt
                    continue
                name = filename_from(str(resp.url), resp.headers.get("Content-Disposition"), ctype)
                total = int(resp.headers.get("Content-Length") or 0)
                if max_bytes and total > max_bytes:
                    raise DriveError("The file is larger than your plan allows")
                path = os.path.join(dest_dir, name)
                done = 0
                with open(path, "wb") as fh:
                    async for chunk in resp.content.iter_chunked(1024 * 1024):
                        fh.write(chunk)
                        done += len(chunk)
                        if max_bytes and done > max_bytes:
                            raise DriveError("The file is larger than your plan allows")
                        task.report(done, total or done)
                return path
            finally:
                resp.release()
    raise DriveError("Google Drive kept returning a confirmation page.")
