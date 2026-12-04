"""Catch-all for buttons no handler accepted: menus from before a restart, removed features (payments, custom
bots), or state that already expired. Answers right away so the button never spins, and never raises."""
from __future__ import annotations

from aiogram import Router
from aiogram.types import CallbackQuery

from bot import texts as T

router = Router(name="expired")


@router.callback_query()
async def cb_expired(cb: CallbackQuery) -> None:
    try:
        await cb.answer(T.MENU_EXPIRED, show_alert=True)
    except Exception:  # noqa: BLE001 - the query may already be too old to answer
        pass
