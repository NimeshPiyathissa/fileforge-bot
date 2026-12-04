"""Persistence layer. MongoDB (motor) in production, an in-memory backend for tests / dev (MONGO_URI=memory://)."""
from __future__ import annotations

import copy
import datetime as dt
import logging
from typing import Any, AsyncIterator

from bot.db.models import merged_settings, sanitize_import

log = logging.getLogger(__name__)


def _today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


class BaseDatabase:
    """Interface shared by both backends."""

    # -- users ---------------------------------------------------------------
    async def connect(self) -> None: ...
    async def close(self) -> None: ...
    async def get_user(self, user_id: int) -> dict | None: raise NotImplementedError
    async def ensure_user(self, user_id: int, first_name: str | None) -> dict: raise NotImplementedError
    async def update_user(self, user_id: int, fields: dict) -> None: raise NotImplementedError
    async def unset_user(self, user_id: int, *fields: str) -> None: raise NotImplementedError
    async def iter_user_ids(self) -> AsyncIterator[int]: raise NotImplementedError
    async def count_users(self, query: dict | None = None) -> int: raise NotImplementedError
    async def find_users(self, query: dict) -> list[dict]: raise NotImplementedError

    # -- tasks ---------------------------------------------------------------
    async def save_task(self, task: dict) -> None: raise NotImplementedError
    async def update_task(self, task_id: str, fields: dict) -> None: raise NotImplementedError
    async def delete_task(self, task_id: str) -> None: raise NotImplementedError
    async def delete_user_tasks(self, user_id: int) -> None: raise NotImplementedError
    async def pending_tasks(self) -> list[dict]: raise NotImplementedError

    # -- kv ------------------------------------------------------------------
    async def get_kv(self, key: str, default: Any = None) -> Any: raise NotImplementedError
    async def set_kv(self, key: str, value: Any) -> None: raise NotImplementedError

    # -- derived helpers (backend independent) -------------------------------
    async def get_settings(self, user_id: int) -> dict:
        user = await self.get_user(user_id) or {}
        return merged_settings(user.get("settings"))

    async def set_setting(self, user_id: int, path: str, value: Any) -> None:
        await self.update_user(user_id, {f"settings.{path}": value})

    async def replace_settings(self, user_id: int, settings: dict) -> None:
        await self.update_user(user_id, {"settings": sanitize_import(settings)})

    async def reset_settings(self, user_id: int) -> None:
        await self.unset_user(user_id, "settings", "files")

    async def set_file(self, user_id: int, kind: str, data: bytes | None) -> None:
        if data is None:
            await self.unset_user(user_id, f"files.{kind}")
        else:
            await self.update_user(user_id, {f"files.{kind}": data})

    async def get_file(self, user_id: int, kind: str) -> bytes | None:
        user = await self.get_user(user_id) or {}
        return (user.get("files") or {}).get(kind)

    async def add_done(self, user_id: int) -> None:
        """A task finished: bump the user's and the bot's "done today" counters (shown on /start and /stats)."""
        user = await self.get_user(user_id) or {}
        stats = user.get("stats") or {}
        today = _today()
        done = stats.get("done", 0) if stats.get("date") == today else 0
        await self.update_user(user_id, {"stats": {"date": today, "done": done + 1,
                                                   "total": int(stats.get("total", 0)) + 1}})
        day = await self.get_kv("stats:today") or {}
        count = day.get("done", 0) if day.get("date") == today else 0
        await self.set_kv("stats:today", {"date": today, "done": count + 1})

    async def get_done_today(self, user_id: int) -> int:
        user = await self.get_user(user_id) or {}
        stats = user.get("stats") or {}
        return stats.get("done", 0) if stats.get("date") == _today() else 0

    async def bot_done_today(self) -> int:
        day = await self.get_kv("stats:today") or {}
        return day.get("done", 0) if day.get("date") == _today() else 0

    async def unset_all_users(self, *fields: str) -> int:
        """Remove fields from every user document (migrations). Returns how many users were changed."""
        raise NotImplementedError


def _apply_set(doc: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    cur = doc
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = copy.deepcopy(value)


def _apply_unset(doc: dict, path: str) -> None:
    parts = path.split(".")
    cur = doc
    for part in parts[:-1]:
        cur = cur.get(part)
        if not isinstance(cur, dict):
            return
    cur.pop(parts[-1], None)


def _match(doc: dict, query: dict) -> bool:
    for key, cond in query.items():
        value: Any = doc
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        if isinstance(cond, dict):
            for op, arg in cond.items():
                if op == "$gt" and not (value is not None and value > arg):
                    return False
                if op == "$exists" and (value is not None) != bool(arg):
                    return False
                if op == "$ne" and value == arg:
                    return False
        elif value != cond:
            return False
    return True


class MemoryDatabase(BaseDatabase):
    def __init__(self) -> None:
        self.users: dict[int, dict] = {}
        self.tasks: dict[str, dict] = {}
        self.kv: dict[str, Any] = {}

    async def get_user(self, user_id: int) -> dict | None:
        user = self.users.get(user_id)
        return copy.deepcopy(user) if user else None

    async def ensure_user(self, user_id: int, first_name: str | None) -> dict:
        user = self.users.setdefault(user_id, {"_id": user_id, "created_at": utcnow()})
        if first_name:
            user["first_name"] = first_name
        return copy.deepcopy(user)

    async def update_user(self, user_id: int, fields: dict) -> None:
        user = self.users.setdefault(user_id, {"_id": user_id, "created_at": utcnow()})
        for path, value in fields.items():
            _apply_set(user, path, value)

    async def unset_user(self, user_id: int, *fields: str) -> None:
        user = self.users.get(user_id)
        if user:
            for path in fields:
                _apply_unset(user, path)

    async def iter_user_ids(self) -> AsyncIterator[int]:
        for uid in list(self.users):
            yield uid

    async def unset_all_users(self, *fields: str) -> int:
        changed = 0
        for user in self.users.values():
            before = copy.deepcopy(user)
            for path in fields:
                _apply_unset(user, path)
            changed += before != user
        return changed

    async def count_users(self, query: dict | None = None) -> int:
        return sum(1 for u in self.users.values() if _match(u, query or {}))

    async def find_users(self, query: dict) -> list[dict]:
        return [copy.deepcopy(u) for u in self.users.values() if _match(u, query)]

    async def save_task(self, task: dict) -> None:
        self.tasks[task["_id"]] = copy.deepcopy(task)

    async def update_task(self, task_id: str, fields: dict) -> None:
        if task_id in self.tasks:
            self.tasks[task_id].update(copy.deepcopy(fields))

    async def delete_task(self, task_id: str) -> None:
        self.tasks.pop(task_id, None)

    async def delete_user_tasks(self, user_id: int) -> None:
        for tid in [k for k, v in self.tasks.items() if v.get("user_id") == user_id]:
            self.tasks.pop(tid, None)

    async def pending_tasks(self) -> list[dict]:
        return [copy.deepcopy(t) for t in self.tasks.values()]

    async def get_kv(self, key: str, default: Any = None) -> Any:
        return copy.deepcopy(self.kv.get(key, default))

    async def set_kv(self, key: str, value: Any) -> None:
        self.kv[key] = copy.deepcopy(value)


class MongoDatabase(BaseDatabase):
    def __init__(self, uri: str, name: str) -> None:
        self.uri = uri
        self.name = name
        self.client = None
        self.db = None

    async def connect(self) -> None:
        from motor.motor_asyncio import AsyncIOMotorClient

        self.client = AsyncIOMotorClient(self.uri, tz_aware=True)
        self.db = self.client[self.name]
        await self.db.command("ping")
        await self.db.tasks.create_index("user_id")
        log.info("Connected to MongoDB %s", self.name)

    async def close(self) -> None:
        if self.client:
            self.client.close()

    async def get_user(self, user_id: int) -> dict | None:
        return await self.db.users.find_one({"_id": user_id})

    async def ensure_user(self, user_id: int, first_name: str | None) -> dict:
        update: dict = {"$setOnInsert": {"created_at": utcnow()}}
        if first_name:
            update["$set"] = {"first_name": first_name}
        return await self.db.users.find_one_and_update(
            {"_id": user_id}, update, upsert=True, return_document=True
        )

    async def update_user(self, user_id: int, fields: dict) -> None:
        await self.db.users.update_one({"_id": user_id}, {"$set": fields}, upsert=True)

    async def unset_user(self, user_id: int, *fields: str) -> None:
        if fields:
            await self.db.users.update_one({"_id": user_id}, {"$unset": {f: "" for f in fields}})

    async def iter_user_ids(self) -> AsyncIterator[int]:
        async for doc in self.db.users.find({}, {"_id": 1}):
            yield doc["_id"]

    async def count_users(self, query: dict | None = None) -> int:
        return await self.db.users.count_documents(query or {})

    async def unset_all_users(self, *fields: str) -> int:
        query = {"$or": [{f: {"$exists": True}} for f in fields]}
        result = await self.db.users.update_many(query, {"$unset": {f: "" for f in fields}})
        return result.modified_count

    async def find_users(self, query: dict) -> list[dict]:
        return [doc async for doc in self.db.users.find(query)]

    async def save_task(self, task: dict) -> None:
        await self.db.tasks.replace_one({"_id": task["_id"]}, task, upsert=True)

    async def update_task(self, task_id: str, fields: dict) -> None:
        await self.db.tasks.update_one({"_id": task_id}, {"$set": fields})

    async def delete_task(self, task_id: str) -> None:
        await self.db.tasks.delete_one({"_id": task_id})

    async def delete_user_tasks(self, user_id: int) -> None:
        await self.db.tasks.delete_many({"user_id": user_id})

    async def pending_tasks(self) -> list[dict]:
        return [doc async for doc in self.db.tasks.find({}).sort("created_at", 1)]

    async def get_kv(self, key: str, default: Any = None) -> Any:
        doc = await self.db.kv.find_one({"_id": key})
        return doc["value"] if doc else default

    async def set_kv(self, key: str, value: Any) -> None:
        await self.db.kv.replace_one({"_id": key}, {"_id": key, "value": value}, upsert=True)


def create_database(uri: str, name: str) -> BaseDatabase:
    if uri.startswith("memory://"):
        log.warning("Using in-memory database: data is lost on restart")
        return MemoryDatabase()
    return MongoDatabase(uri, name)
