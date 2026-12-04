"""/start (home screen, cancel deep link), /help, /features, /privacy."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message

from bot import keyboards as K
from bot import texts as T
from bot.config import config
from bot.db.database import BaseDatabase
from bot.handlers.home import send_home
from bot.queue.manager import QueueManager
from bot.utils.helpers import quote, safe_delete, send_temp

router = Router(name="start")
router.message.filter(F.chat.type == ChatType.PRIVATE)


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, bot: Bot, db: BaseDatabase, queue: QueueManager) -> None:
    arg = (command.args or "").strip()
    if arg.startswith("cancel_"):
        task_id = arg.removeprefix("cancel_")
        ok = await queue.cancel(task_id, message.from_user.id)
        await safe_delete(bot, message.chat.id, message.message_id)
        if not ok:
            await send_temp(bot, message.chat.id, T.TASK_NOT_FOUND, delay=5)
        return
    await send_home(message, db, queue)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    # Back turns this message into the home screen
    await message.answer(T.HELP, reply_markup=K.back_home_kb(), reply_parameters=quote(message.message_id))


@router.message(Command("features"))
async def cmd_features(message: Message) -> None:
    await message.answer(T.FEATURES, reply_markup=K.kb([K.close_btn()]), reply_parameters=quote(message.message_id))


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    text = T.PRIVACY
    if config.privacy_contact:
        text += f"\n\n<b>Contact:</b> {T.html.escape(config.privacy_contact)}"
    await message.answer(text, reply_markup=K.kb([K.close_btn()]), reply_parameters=quote(message.message_id))
