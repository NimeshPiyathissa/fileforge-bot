"""Video Editor and /fonts keyboards (green = tools, blue = main action, red = Close / Remove / Cancel)."""
from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.keyboards import BLUE, RED, btn, close_btn, kb
from bot.services.editor import menus as M
from bot.services.editor import spec as S

GRID_ROWS = (("tl", "t", "tr"), ("l", "c", "r"), ("bl", "b", "br"))
FONTS_PER_PAGE = 8


def _tick(on: bool, label: str) -> str:
    return f"✅ {label}" if on else label


def main_kb(sid: str) -> InlineKeyboardMarkup:
    tools = list(S.TOOLS.items())
    rows = []
    for i in range(0, len(tools), 2):
        rows.append([btn(label, f"e:{sid}:o:{key}") for key, label in tools[i:i + 2]])
    rows.append([btn("▶️ Process Now", f"e:{sid}:go", style=BLUE)])
    rows.append([btn("🗑 Clear Edits", f"e:{sid}:clr"), btn("Close", f"e:{sid}:x", style=RED)])
    return kb(*rows)


def tool_kb(sid: str, tool: str, p: dict, active: bool, extra: dict | None = None) -> InlineKeyboardMarkup:
    extra = extra or {}
    rows: list[list[InlineKeyboardButton]] = []
    for layout_row in M.LAYOUT[tool]:
        row: list[InlineKeyboardButton] = []
        for item in layout_row:
            kind = item[0]
            if kind == "grid":
                field = item[1]
                options = [v for v, _ in M.CHOICES[(tool, field)]]
                for grid_row in GRID_ROWS:
                    rows.append([btn(_tick(p.get(field) == key, S.POSITIONS[key]),
                                     f"e:{sid}:s:{tool}:{field}:{options.index(key)}") for key in grid_row])
                continue
            if kind == "c":
                _, field, idx = item
                value, label = M.CHOICES[(tool, field)][idx]
                row.append(btn(_tick(p.get(field) == value and active, label), f"e:{sid}:s:{tool}:{field}:{idx}"))
            elif kind == "t":
                _, field, label = item
                row.append(btn(_tick(bool(p.get(field)), label), f"e:{sid}:t:{tool}:{field}"))
            elif kind == "i":
                _, field, label = item
                row.append(btn(label, f"e:{sid}:i:{tool}:{field}"))
            elif kind == "a":
                _, action, label = item
                on = bool(extra.get("hw")) if action == "hw" else False
                row.append(btn(_tick(on, label), f"e:{sid}:a:{tool}:{action}"))
            elif kind == "font":
                row.append(btn(item[1], f"e:{sid}:fp:{tool}:0"))
        if row:
            rows.append(row)
    if active:
        rows.append([btn("🗑 Remove This Edit", f"e:{sid}:r:{tool}", style=RED)])
    elif tool not in {"reverse", "meta"}:
        rows.append([btn("✅ Add To Edits", f"e:{sid}:a:{tool}:add", style=BLUE)])
    rows.append([btn("Back", f"e:{sid}:m"), btn("Close", f"e:{sid}:x", style=RED)])
    return kb(*rows)


def input_kb(sid: str, tool: str, field: str) -> InlineKeyboardMarkup:
    return kb([btn("Back", f"e:{sid}:o:{tool}"), btn("Remove", f"e:{sid}:rf:{tool}:{field}", style=RED)])


def merge_kb(sid: str, count: int) -> InlineKeyboardMarkup:
    rows = []
    for i in range(count):
        n = i + 2
        rows.append([btn(f"⬆ {n}", f"e:{sid}:mv:{i}:u"), btn(f"⬇ {n}", f"e:{sid}:mv:{i}:d"),
                     btn(f"❌ {n}", f"e:{sid}:mv:{i}:x", style=RED)])
    rows.append([btn("Merge Now", f"e:{sid}:mg:go", style=BLUE)])
    rows.append([btn("Cancel", f"e:{sid}:mg:x", style=RED)])
    return kb(*rows)


def font_picker_kb(sid: str, tool: str, fonts: list, selected_ref: str | None, page: int) -> InlineKeyboardMarkup:
    pages = max(1, (len(fonts) + FONTS_PER_PAGE - 1) // FONTS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    rows = []
    start = page * FONTS_PER_PAGE
    chunk = fonts[start:start + FONTS_PER_PAGE]
    for i in range(0, len(chunk), 2):
        row = []
        for j, f in enumerate(chunk[i:i + 2]):
            n = start + i + j
            label = ("සි " if f.sinhala else "") + f.name[:28]
            row.append(btn(_tick(f.ref == selected_ref, label), f"e:{sid}:fs:{tool}:{n}"))
        rows.append(row)
    if pages > 1:
        rows.append(_pager(f"e:{sid}:fp:{tool}:", page, pages))
    rows.append([btn("➕ Upload Font", "fo:upn")])
    rows.append([btn("Back", f"e:{sid}:o:{tool}"), btn("Close", f"e:{sid}:x", style=RED)])
    return kb(*rows)


def _pager(prefix: str, page: int, pages: int) -> list[InlineKeyboardButton]:
    return [btn("◀", f"{prefix}{(page - 1) % pages}"), btn(f"{page + 1}/{pages}", f"{prefix}{page}"),
            btn("▶", f"{prefix}{(page + 1) % pages}")]


def quick_kb(sid: str) -> InlineKeyboardMarkup:
    return kb(
        [btn("✏️ Rename", f"qa:{sid}:r"), btn("🎬 Video Editor", f"qa:{sid}:e")],
        [btn("🎵 Extract Audio", f"qa:{sid}:a"), btn("✂️ Split", f"qa:{sid}:s")],
        [close_btn(f"qa:{sid}:x")],
    )


# ----------------------------------------------------------------------------
# /fonts
# ----------------------------------------------------------------------------
def fonts_main_kb(home: bool = False) -> InlineKeyboardMarkup:
    return kb(
        [btn("➕ Upload Font", "fo:up"), btn("👁 Preview", "fo:pv")],
        [btn("📚 Bot Fonts", "fo:b:0"), btn("🗂 My Fonts", "fo:m:0")],
        [btn("⬅️ Back", "hm:main")] if home else [btn("Back", "fo:back"), close_btn()],
    )


def fonts_list_kb(fonts: list, kind: str, page: int, selected_ref: str | None) -> InlineKeyboardMarkup:
    pages = max(1, (len(fonts) + FONTS_PER_PAGE - 1) // FONTS_PER_PAGE)
    page = max(0, min(page, pages - 1))
    start = page * FONTS_PER_PAGE
    rows = []
    chunk = fonts[start:start + FONTS_PER_PAGE]
    for i in range(0, len(chunk), 2):
        row = []
        for j, f in enumerate(chunk[i:i + 2]):
            ref = f"pb:{start + i + j}" if kind == "b" else f"pu:{f.ref.split(':', 1)[1]}"
            label = ("සි " if f.sinhala else "") + f.name[:28]
            row.append(btn(_tick(f.ref == selected_ref, label), f"fo:{ref}"))
        rows.append(row)
    if pages > 1:
        rows.append(_pager(f"fo:{kind}:", page, pages))
    rows.append([btn("Back", "fo:main"), close_btn()])
    return kb(*rows)


def font_preview_kb(use_cb: str, delete_cb: str | None) -> InlineKeyboardMarkup:
    rows = [[btn("✅ Use This Font", use_cb, style=BLUE)]]
    if delete_cb:
        rows.append([btn("🗑 Delete", delete_cb, style=RED)])
    rows.append([close_btn("fo:xp")])
    return kb(*rows)


def font_prompt_kb() -> InlineKeyboardMarkup:
    return kb([btn("Back", "fo:main"), close_btn()])
