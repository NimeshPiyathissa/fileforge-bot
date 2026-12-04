"""Checks used by install.sh and `fileforge doctor`. Secrets come from environment variables (never argv, so they
don't show up in `ps`) and are never printed.

    FF_TOKEN=... python scripts/ff_check.py token          -> prints the bot's username
    FF_TOKEN=... FF_CHAT=-100... python scripts/ff_check.py admin
    FF_MONGO=... python scripts/ff_check.py mongo
    FF_TOKEN=... python scripts/ff_check.py logout          -> logOut from the cloud Bot API
    python scripts/ff_check.py fernet                       -> a new ENCRYPTION_KEY
    python scripts/ff_check.py imports                      -> the bot's Python packages load
    python scripts/ff_check.py ffmpeg                       -> ffmpeg has libass (Sinhala text, subtitles)

Exit code 0 = OK, 1 = failed (the reason is printed on stderr).
© Nimesh Piyathissa
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("FF_BOT_API", "https://api.telegram.org").rstrip("/")


def fail(msg: str) -> None:
    print(msg, file=sys.stderr)
    sys.exit(1)


def env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        fail(f"{name} is not set")
    return value


def call(method: str, **params: object) -> dict:
    token = env("FF_TOKEN")
    url = f"{API}/bot{token}/{method}"
    data = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None}).encode() or None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=20) as resp:
            body = json.load(resp)
    except urllib.error.HTTPError as exc:
        try:
            body = json.load(exc)
        except ValueError:
            fail(f"Telegram answered HTTP {exc.code}")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        fail(f"could not reach {API}: {getattr(exc, 'reason', exc)}")
    if not body.get("ok"):
        fail(body.get("description") or "Telegram refused the request")
    return body["result"]


def cmd_token() -> None:
    me = call("getMe")
    if not me.get("is_bot"):
        fail("this token does not belong to a bot")
    print(me.get("username", ""))


def cmd_admin() -> None:
    chat = env("FF_CHAT")
    me = call("getMe")
    member = call("getChatMember", chat_id=chat, user_id=me["id"])
    status = member.get("status")
    if status not in {"administrator", "creator"}:
        fail(f"the bot is '{status}' in {chat}, it must be an administrator")
    print(status)


def cmd_logout() -> None:
    call("logOut")
    print("logged out")


def cmd_mongo() -> None:
    uri = env("FF_MONGO")
    try:
        from pymongo import MongoClient
        from pymongo.errors import PyMongoError
    except ImportError:
        fail("pymongo is not installed (install requirements.txt first)")
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=10000, connectTimeoutMS=10000)
        client.admin.command("ping")
    except PyMongoError as exc:
        text = str(exc).split(", Timeout:")[0]
        # never echo the URI (it holds the password)
        fail(text.replace(uri, "<MONGO_URI>")[:400])
    print("ok")


def cmd_fernet() -> None:
    from cryptography.fernet import Fernet

    print(Fernet.generate_key().decode())


def cmd_imports() -> None:
    import warnings

    warnings.simplefilter("ignore")
    missing = []
    for mod in ("aiogram", "pyrogram", "yt_dlp", "fitz", "pikepdf", "motor", "PIL", "cryptography"):
        try:
            __import__(mod)
        except Exception as exc:  # noqa: BLE001 - report every broken package
            missing.append(f"{mod} ({exc.__class__.__name__}: {exc})")
    if missing:
        fail("cannot import: " + "; ".join(missing))
    print("ok")


def cmd_ffmpeg() -> None:
    ffmpeg = os.environ.get("FFMPEG_BIN") or shutil.which("ffmpeg")
    if not ffmpeg:
        fail("ffmpeg is not installed")
    out = subprocess.run([ffmpeg, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
    names = {line.split()[1] for line in out.splitlines() if len(line.split()) > 2}
    missing = [f for f in ("ass", "subtitles", "drawtext") if f not in names]
    if missing:
        fail("ffmpeg has no " + ", ".join(missing) + " filter (needs libass/libfreetype/libharfbuzz)")
    print("ok")


COMMANDS = {"token": cmd_token, "admin": cmd_admin, "logout": cmd_logout, "mongo": cmd_mongo,
            "fernet": cmd_fernet, "imports": cmd_imports, "ffmpeg": cmd_ffmpeg}

if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in COMMANDS:
        fail("usage: ff_check.py " + "|".join(COMMANDS))
    COMMANDS[sys.argv[1]]()
