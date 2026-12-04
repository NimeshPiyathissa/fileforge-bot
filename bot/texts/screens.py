"""Pure screen renderer: (section, context) -> (text, keyboard). Used by handlers and snapshot tests."""
from __future__ import annotations

from dataclasses import dataclass, field

from aiogram.types import InlineKeyboardMarkup

from bot import keyboards as K
from bot import texts as T
from bot.db.models import has_custom_settings

# settings menu code -> settings namespace
SECTION_NS = {
    "tg": "tg",
    "ex": "extra",
    "rw": "extra",
    "pdf": "pdf",
    "vid": "video",
    "wm": "wm",
    "cl": "cloud",
    "smp": "sample",
    "ss": "ss",
    "isub": "isub",
    "iaud": "iaud",
    "dl": "dl",
}

# (section, input key) -> dotted settings path
INPUT_PATHS = {
    ("tg", "thumb"): "tg.thumb",
    ("ex", "attach_photo"): "extra.attachment",
    ("ex", "attach_url"): "extra.attachment",
    ("iaud", "audio"): "iaud.file_id",
}


def input_path(section: str, key: str) -> str | None:
    if section == "ie":
        return None
    return INPUT_PATHS.get((section, key), f"{SECTION_NS[section]}.{key}")


@dataclass
class ScreenContext:
    mention: str
    settings: dict
    has_rclone: bool = False
    has_token: bool = False
    remotes: list[str] = field(default_factory=list)
    home: bool = False  # opened from the /start home screen: Back goes home instead of Close
    platforms_off: frozenset = frozenset()  # platforms the owner turned off for everyone

    @property
    def using(self) -> str:
        return using_label(self.settings, self.has_rclone, self.has_token)


def using_label(settings: dict, has_rclone: bool, has_token: bool) -> str:
    if not settings["cloud"]["use_own"]:
        return "OWNER"
    upload = settings["default_upload"]
    if upload == "Rclone" and has_rclone:
        return "MY"
    if upload == "Gdrive API" and has_token:
        return "MY"
    if upload == "Telegram" and (has_rclone or has_token):
        return "MY"
    return "OWNER"


def render(section: str, ctx: ScreenContext) -> tuple[str, InlineKeyboardMarkup]:
    s, m = ctx.settings, ctx.mention
    if section == "main":
        show_reset = has_custom_settings(s, ctx.has_rclone or ctx.has_token)
        return T.main_settings(m, s, ctx.using), K.main_settings_kb(s, show_reset, ctx.home)
    if section == "tg":
        return T.tg_settings(m, s), K.tg_kb(s)
    if section == "ex":
        return T.extra_settings(m, s), K.extra_kb(s)
    if section == "rw":
        return T.words_settings(m, s), K.words_kb()
    if section == "pdf":
        return T.pdf_settings(m, s), K.pdf_kb(s)
    if section == "vid":
        return T.video_settings(m, s), K.video_kb(s)
    if section == "wm":
        return T.watermark_settings(m, s), K.watermark_kb(s)
    if section == "cl":
        return T.cloud_settings(m, s, ctx.using, ctx.has_rclone, ctx.has_token), K.cloud_kb(s)
    if section == "clr":
        return T.remote_picker(m, ctx.remotes), K.remote_picker_kb(ctx.remotes, s["cloud"]["remote"])
    if section == "smp":
        return T.sample_settings(m, s), K.sample_kb(s)
    if section == "ss":
        return T.screenshot_settings(m, s), K.screenshot_kb(s)
    if section == "ie":
        return T.import_export_settings(m, ctx.has_rclone, ctx.has_token, ctx.using), K.import_export_kb()
    if section == "isub":
        return T.intro_subs_settings(m, s), K.intro_subs_kb(s)
    if section == "iaud":
        return T.intro_audio_settings(m, s), K.intro_audio_kb()
    if section == "dl":
        from bot.keyboards.downloader import settings_kb
        from bot.texts.downloader import settings_screen

        from bot.services.platforms import KEYS

        on = {k: bool(s["dl"].get(f"pf_{k}", True)) and k not in ctx.platforms_off for k in KEYS}
        return settings_screen(m, s["dl"], ctx.platforms_off), settings_kb(on)
    if section == "reset":
        return T.reset_confirm(m), K.reset_confirm_kb()
    raise KeyError(section)


def current_value_text(section: str, key: str, ctx: ScreenContext) -> str:
    """Human readable current value for an input prompt."""
    from bot.db.models import get_path
    from bot.utils.progress import format_size, format_time

    s = ctx.settings
    if section == "ie":
        has = {"rclone": ctx.has_rclone, "token": ctx.has_token}.get(key)
        if key == "settings":
            return "<b>Current settings</b>"
        return f"<b>{'Uploaded' if has else 'None'}</b>"
    path = input_path(section, key)
    value = get_path(s, path)
    if key == "split_size":
        return f"<b>{format_size(value)}</b>"
    if key == "split_duration":
        return f"<b>{format_time(value) if value else 'None'}</b>"
    if key in {"thumb", "image", "attach_photo", "audio"}:
        if key == "attach_photo":
            return f"<b>{'Set' if isinstance(value, dict) and value.get('type') == 'photo' else 'None'}</b>"
        return f"<b>{'Set' if value else 'None'}</b>"
    if key == "attach_url":
        url = value.get("value") if isinstance(value, dict) and value.get("type") == "url" else None
        return f"<b>{T.v(url)}</b>"
    if key == "upload_chat":
        title = s["tg"].get("upload_chat_title")
        return f"<b>{T.v(f'{title} ({value})' if value and title else value)}</b>"
    if isinstance(value, str) and ("\n" in value or len(value) > 40):
        return f"\n<code>{T.html.escape(value[:900])}</code>"
    return f"<b>{T.v(value)}</b>"
