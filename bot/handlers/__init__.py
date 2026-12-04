"""Router assembly. Order matters: commands first, then waiting prompts, then new files/links."""
from __future__ import annotations

from aiogram import Router

from bot.handlers import (
    downloader, editor, expired, files, fonts, home, inputs, misc, owner, settings, start, tasks,
)


def build_router() -> Router:
    root = Router(name="root")
    root.include_routers(
        owner.router,
        start.router,
        home.router,
        settings.router,
        tasks.router,
        misc.router,
        inputs.router,
        editor.router,
        fonts.router,
        downloader.router,  # before files: http(s) links and link lists go to the downloader
        files.router,
        expired.router,  # last: buttons nobody handles (old menus, removed features) answer "expired"
    )
    return root
