"""/start home screen. Every button opens its screen by editing the home message; Back returns home.

Messages that are home screens are remembered (`hm:` buttons mark them again after a restart), so the shared
screens (Settings, Downloader, Fonts, queue, status) show "⬅️ Back" to home instead of Close there.
"""
from __future__ import annotations

from collections import OrderedDict

from aiogram import Bot, F, Router
from aiogram.types import CallbackQuery, Message, User

from bot import keyboards as K
from bot import texts as T
from bot.db.database import BaseDatabase
from bot.handlers.state import pending
from bot.queue.manager import QueueManager
from bot.services import user_limits
from bot.utils.helpers import mention, quote, safe_edit
from bot.utils.progress import format_size

router = Router(name="home")
_home: OrderedDict[tuple[int, int], None] = OrderedDict()
MAX_TRACKED = 20000


def mark_home(chat_id: int, message_id: int) -> None:
    _home[(chat_id, message_id)] = None
    _home.move_to_end((chat_id, message_id))
    while len(_home) > MAX_TRACKED:
        _home.popitem(last=False)


def is_home(chat_id: int, message_id: int) -> bool:
    return (chat_id, message_id) in _home


async def home_text(db: BaseDatabase, queue: QueueManager, user: User) -> str:
    return T.home(mention(user.id, user.first_name), format_size(user_limits.current().max_size),
                  await db.get_done_today(user.id), queue.count(user.id))


async def send_home(message: Message, db: BaseDatabase, queue: QueueManager) -> Message:
    msg = await message.answer(await home_text(db, queue, message.from_user), reply_markup=K.home_kb(),
                               reply_parameters=quote(message.message_id))
    mark_home(msg.chat.id, msg.message_id)
    return msg


async def show_home(bot: Bot, db: BaseDatabase, queue: QueueManager, user: User, chat_id: int, mid: int) -> None:
    mark_home(chat_id, mid)
    await safe_edit(bot, chat_id, mid, await home_text(db, queue, user), K.home_kb())


def status_kb(home: bool):
    last = [K.back_home_btn()] if home else [K.close_btn()]
    return K.kb([K.btn("♻️ Refresh", "st:rf", style=K.BLUE)], last)


@router.callback_query(F.data.startswith("hm:"))
async def cb_home(cb: CallbackQuery, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    await cb.answer()
    if cb.message is None:
        return
    action = cb.data.split(":", 1)[1]
    uid = cb.from_user.id
    chat_id, mid = cb.message.chat.id, cb.message.message_id
    mark_home(chat_id, mid)
    pending.pop(pending.inputs, uid)  # leaving a prompt cancels it
    m = mention(uid, cb.from_user.first_name)
    if action == "main":
        await show_home(bot, db, queue, cb.from_user, chat_id, mid)
    elif action == "edit":
        from bot.texts.editor import EDITOR_HOME

        await safe_edit(bot, chat_id, mid, EDITOR_HOME, K.back_home_kb())
    elif action == "dl":
        from bot.handlers.downloader import home_screen

        text, markup = await home_screen(db, cb.from_user, home=True)
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action == "soc":
        from bot.handlers.downloader import social_screen

        text, markup = await social_screen(db, cb.from_user, home=True)
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action in {"gd", "bulk"}:
        from bot.handlers.downloader import open_prompt

        await open_prompt(bot, db, cb.from_user, chat_id, mid, "gdrive" if action == "gd" else "bulk", "hm:main")
    elif action == "fonts":
        from bot.handlers.fonts import main_screen

        text, markup = await main_screen(db, uid, cb.from_user.first_name, home=True)
        await safe_edit(bot, chat_id, mid, text, markup)
    elif action == "set":
        from bot.handlers.common import show_section

        await show_section(bot, db, cb.from_user, chat_id, mid, "main")
    elif action == "q":
        from bot.handlers.tasks import queue_rows

        rows = queue_rows(queue, uid)
        await safe_edit(bot, chat_id, mid, T.queue_list(m, rows), K.queue_kb(rows, home=True))
    elif action == "help":
        await safe_edit(bot, chat_id, mid, T.HELP, K.back_home_kb())
    elif action == "st":
        from bot.handlers.tasks import status_data

        await safe_edit(bot, chat_id, mid, T.status_text(status_data(queue)), status_kb(True))
