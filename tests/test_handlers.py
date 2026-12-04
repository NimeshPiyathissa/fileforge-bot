"""Drive real aiogram updates through the dispatcher with a fake Telegram session."""
import asyncio
import datetime as dt
from typing import Any

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery, CopyMessage, DeleteMessage, EditMessageText, GetMe, SendMediaGroup, SendMessage,
    TelegramMethod,
)
from aiogram.types import CallbackQuery, Chat, Document, Message, MessageId, Update, User

from bot.db.database import MemoryDatabase
from bot.handlers import build_router
from bot.handlers.middlewares import UserMiddleware
from bot.handlers.state import pending
from bot.queue.manager import QueueManager

USER = User(id=1, is_bot=False, first_name="THESH")
CHAT = Chat(id=1, type="private")
NOW = dt.datetime.now(dt.timezone.utc)


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[TelegramMethod] = []
        self.next_id = 1000
        self.sent_ids: dict[int, int] = {}

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None) -> Any:
        self.requests.append(method)
        if isinstance(method, GetMe):
            return User(id=999, is_bot=True, first_name="Bot", username="renamebot")
        if isinstance(method, SendMediaGroup):
            out = []
            for _ in method.media:
                self.next_id += 1
                out.append(Message(message_id=self.next_id, date=NOW, chat=CHAT))
            return out
        if isinstance(method, CopyMessage):
            self.next_id += 1
            return MessageId(message_id=self.next_id)
        if isinstance(method, (SendMessage, EditMessageText)):
            self.next_id += 1
            mid = getattr(method, "message_id", None) or self.next_id
            self.sent_ids[id(method)] = mid
            return Message(message_id=mid, date=NOW, chat=CHAT, text=method.text)
        return True

    async def close(self) -> None:
        pass

    async def stream_content(self, *args, **kwargs):  # pragma: no cover
        yield b""

    def of(self, kind):
        return [r for r in self.requests if isinstance(r, kind)]


_DP: tuple | None = None


def _dispatcher() -> tuple[Dispatcher, UserMiddleware]:
    """Routers are module singletons, so the dispatcher is built once per test session.

    It is cached on bot.handlers (imported once) because this module may be imported under two names when other
    test modules reuse Env.
    """
    import bot.handlers as handlers_pkg

    cached = getattr(handlers_pkg, "_test_dispatcher", None)
    if cached is None:
        dp = Dispatcher()
        mw = UserMiddleware(MemoryDatabase())
        dp["users_mw"] = mw
        dp.message.outer_middleware(mw)
        dp.callback_query.outer_middleware(mw)
        dp.include_router(build_router())
        cached = (dp, mw)
        handlers_pkg._test_dispatcher = cached
    return cached


class Env:
    def __init__(self) -> None:
        self.session = FakeSession()
        self.bot = Bot("123456:TEST_TOKEN_FOR_UNIT_TESTS_ONLY_xxxxxxxx", session=self.session)
        self.db = MemoryDatabase()
        self.queue = QueueManager(self.bot, self.db)
        self.queue.bot_username = "renamebot"
        self.started: list = []

        async def fake_add(task, persist=True):
            self.started.append(task)

        self.queue.add = fake_add
        self.dp, mw = _dispatcher()
        mw.db = self.db
        mw._seen.clear()
        self.dp["db"] = self.db
        self.dp["queue"] = self.queue
        self.uid = 0

    async def message(self, text=None, mid=None, **kw) -> Message:
        self.uid += 1
        msg = Message(message_id=mid or self.uid, date=NOW, chat=CHAT, from_user=USER, text=text, **kw)
        if text and text.startswith("/"):
            from aiogram.types import MessageEntity

            msg = msg.model_copy(update={"entities": [
                MessageEntity(type="bot_command", offset=0, length=len(text.split()[0]))]})
        await self.dp.feed_update(self.bot, Update(update_id=self.uid, message=msg))
        return msg

    async def press(self, data: str, message_id: int, reply_to: Message | None = None) -> None:
        self.uid += 1
        menu = Message(message_id=message_id, date=NOW, chat=CHAT, from_user=User(id=999, is_bot=True, first_name="B"),
                       text="menu", reply_to_message=reply_to)
        cb = CallbackQuery(id=str(self.uid), from_user=USER, chat_instance="ci", data=data, message=menu)
        await self.dp.feed_update(self.bot, Update(update_id=self.uid, callback_query=cb))


@pytest.fixture
def env():
    pending.__init__()
    return Env()


def run(coro):
    return asyncio.run(coro)


def test_start(env):
    async def go():
        await env.message("/start")
        sent = env.session.of(SendMessage)[-1]
        assert sent.text.startswith('👋 Hi <a href="tg://user?id=1">THESH</a>!')
        assert "<b>Your stats:</b> 0 done today · 0 in queue" in sent.text
        assert sent.reply_parameters.message_id == 1
        assert [b.text for b in sent.reply_markup.inline_keyboard[0]] == ["🎬 Video Editor", "📥 Downloader"]

    run(go())


def test_settings_navigation_edits_in_place(env):
    async def go():
        cmd = await env.message("/settings")
        sent = env.session.of(SendMessage)[-1]
        assert sent.text.startswith('Settings for <a href="tg://user?id=1">THESH</a>')
        assert sent.reply_parameters.message_id == cmd.message_id

        n = len(env.session.requests)
        await env.press("m:tg", 500, cmd)
        new = env.session.requests[n:]
        assert isinstance(new[0], AnswerCallbackQuery)  # spinner cleared first
        edit = [r for r in new if isinstance(r, EditMessageText)][-1]
        assert edit.message_id == 500 and edit.text.startswith("TG Upload Settings for")

        await env.press("t:tg:spoiler", 500, cmd)
        assert "Spoiler Effect is <b>True</b>" in env.session.of(EditMessageText)[-1].text
        assert env.session.of(AnswerCallbackQuery)[-1].text == "Updated ✅"

        await env.press("m:main", 500, cmd)
        main = env.session.of(EditMessageText)[-1]
        assert any(b.text == "Reset All" for row in main.reply_markup.inline_keyboard for b in row)

        # Close deletes the menu and the /settings command
        await env.press("x", 500, cmd)
        deleted = {r.message_id for r in env.session.of(DeleteMessage)}
        assert {500, cmd.message_id} <= deleted

    run(go())


def test_value_input_flow(env):
    async def go():
        cmd = await env.message("/settings")
        await env.press("i:tg:split_size", 500, cmd)
        prompt = env.session.of(EditMessageText)[-1]
        assert prompt.text.startswith("Send <b>Split Size</b> for") and prompt.text.endswith("Timeout: 60 Seconds")
        assert [b.text for b in prompt.reply_markup.inline_keyboard[0]] == ["Back", "Remove"]

        bad = await env.message("99999GB")
        assert bad.message_id in {r.message_id for r in env.session.of(DeleteMessage)}
        assert 1 in pending.inputs  # still waiting

        good = await env.message("1GB")
        assert good.message_id in {r.message_id for r in env.session.of(DeleteMessage)}
        back = env.session.of(EditMessageText)[-1]
        assert back.message_id == 500 and "Split Size is <b>1GB</b>" in back.text
        assert 1 not in pending.inputs
        assert (await env.db.get_settings(1))["tg"]["split_size"] == 1024 ** 3

        await env.press("i:tg:split_size", 500, cmd)
        await env.press("r:tg:split_size", 500, cmd)
        assert "Split Size is <b>1.95GB</b>" in env.session.of(EditMessageText)[-1].text

    run(go())


def test_rename_flow_starts_task_immediately(env):
    async def go():
        doc = Document(file_id="F1", file_unique_id="U1", file_name="Inorganic RB 1 EM.pdf", file_size=688_876)
        file_msg = await env.message(document=doc)
        prompt = env.session.of(SendMessage)[-1]
        assert "<b>Manual Rename Mode</b>" in prompt.text
        assert "<code>Inorganic RB 1 EM.pdf</code>" in prompt.text
        assert prompt.reply_markup is None and prompt.reply_parameters.message_id == file_msg.message_id

        await env.message("no extension")
        assert env.session.of(SendMessage)[-1].text == "❌ Invalid filename. Please include a valid extension."
        assert 1 in pending.renames

        sends_before = len(env.session.of(SendMessage))
        await env.message("Chemistry Notes.pdf")
        # no custom-bot question: the task starts right after the name
        assert len(env.session.of(SendMessage)) == sends_before
        assert prompt_id(env) in {r.message_id for r in env.session.of(DeleteMessage)}
        assert len(env.started) == 1
        task = env.started[0]
        assert task.new_name == "Chemistry Notes.pdf" and task.file_id == "F1"
        assert 1 not in pending.renames
        await env.message("Another.pdf")  # a late second reply must not start a second task
        assert len(env.started) == 1

    run(go())


def test_autorename_skips_prompt(env):
    async def go():
        await env.db.set_setting(1, "extra.autorename", "{title} S{season}E{episode}.{ext}")
        doc = Document(file_id="F2", file_unique_id="U2", file_name="The.Show.S01E02.720p.mkv", file_size=1000)
        await env.message(document=doc)
        assert env.started and env.started[0].new_name == "The Show S01E02.mkv"

    run(go())


def test_pdf_merge_collects_until_merge_now(env):
    async def go():
        await env.db.set_setting(1, "pdf.enabled", True)
        await env.db.set_setting(1, "pdf.tools", ["merge"])
        a = await env.message(document=Document(file_id="A", file_unique_id="UA", file_name="Part A.pdf", file_size=10))
        status = env.session.of(SendMessage)[-1]
        assert status.text.startswith("<b>Merge PDFs</b>") and "Files added: <b>1</b>" in status.text
        await env.message(document=Document(file_id="B", file_unique_id="UB", file_name="Part B.pdf", file_size=20))
        assert "Files added: <b>2</b>" in env.session.of(EditMessageText)[-1].text
        await env.press("mg:now", 1001)
        prompt = env.session.of(SendMessage)[-1]
        assert "<code>Part A_merged.pdf</code>" in prompt.text and prompt.reply_parameters.message_id == a.message_id
        await env.message("Merged Notes.pdf")
        task = env.started[-1]
        assert task.source == "merge" and task.merge_ids == [a.message_id, a.message_id + 1]
        assert task.new_name == "Merged Notes.pdf" and task.file_size == 30

    run(go())


def prompt_id(env) -> int:
    """Message id the fake session gave to the Manual Rename Mode prompt."""
    for r in reversed(env.session.of(SendMessage)):
        if "<b>Manual Rename Mode</b>" in r.text:
            return env.session.sent_ids[id(r)]
    raise AssertionError("no rename prompt")


def test_list_and_clearall(env):
    async def go():
        await env.message("/list")
        assert "No tasks in the queue." in env.session.of(SendMessage)[-1].text
        await env.message("/clearall")
        assert env.session.of(SendMessage)[-1].text == "✅ Cleared. You can send files again."

    run(go())
