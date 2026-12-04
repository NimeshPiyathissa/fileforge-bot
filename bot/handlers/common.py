"""Helpers shared by handler modules."""
from __future__ import annotations

from aiogram import Bot
from aiogram.types import CallbackQuery, Message, User

from bot.db.database import BaseDatabase
from bot.services import crypto, rclone
from bot.texts.screens import ScreenContext, render
from bot.utils.helpers import mention, safe_delete, safe_edit


async def screen_ctx(db: BaseDatabase, user: User, with_remotes: bool = False) -> ScreenContext:
    doc = await db.get_user(user.id) or {}
    settings = await db.get_settings(user.id)
    files = doc.get("files") or {}
    ctx = ScreenContext(
        mention=mention(user.id, user.first_name),
        settings=settings,
        has_rclone=bool(files.get("rclone")),
        has_token=bool(files.get("token")),
    )
    if with_remotes:
        if settings["cloud"]["use_own"] and files.get("rclone"):
            text = (crypto.decrypt(files["rclone"]) or b"").decode("utf-8", "ignore")
        else:
            text = rclone.owner_conf_text()
        ctx.remotes = rclone.list_remotes(text)
    return ctx


async def show_section(bot: Bot, db: BaseDatabase, user: User, chat_id: int, message_id: int, section: str) -> None:
    from bot.handlers import home

    ctx = await screen_ctx(db, user, with_remotes=section == "clr")
    ctx.home = home.is_home(chat_id, message_id)
    if section == "dl":
        from bot.services.platforms import admin_off

        ctx.platforms_off = frozenset(await admin_off(db))
    text, markup = render(section, ctx)
    await safe_edit(bot, chat_id, message_id, text, markup)


async def close_message(bot: Bot, message: Message | None) -> None:
    """Delete a bot menu and, when it quotes a /command, that command message too."""
    if message is None:
        return
    from bot.handlers import home

    if home.is_home(message.chat.id, message.message_id):
        return  # the home screen is never deleted; callers show it again instead
    reply = message.reply_to_message
    await safe_delete(bot, message.chat.id, message.message_id)
    if reply is not None and (reply.text or "").startswith("/"):
        await safe_delete(bot, message.chat.id, reply.message_id)


def cb_user_ok(cb: CallbackQuery) -> bool:
    """Menus are private-chat only, so the presser is always the owner of the menu."""
    return cb.message is not None and cb.message.chat.type == "private"
