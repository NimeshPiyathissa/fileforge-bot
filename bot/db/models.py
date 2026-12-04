"""User settings schema with defaults, plus dotted-path helpers."""
from __future__ import annotations

import copy
from typing import Any

from bot.config import config

UPLOAD_CHOICES = ("Gdrive API", "Rclone", "Telegram")
VIDEO_SPEEDS = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)
WM_POSITIONS = ("top_left", "top_right", "bottom_left", "bottom_right", "center")
WM_OPACITIES = (30, 50, 70, 90, 100)
WM_SIZES = ("small", "medium", "large")
WM_TYPES = ("text", "image")
SAMPLE_DURATIONS = (30, 60, 90, 120, 180)
SAMPLE_PARTS = (1, 2, 3, 4, 5, 6)
SCREENSHOT_COUNTS = (2, 4, 6, 8, 10)
INTRO_DURATIONS = (3, 5, 7, 10, 15)
PDF_TOOLS = {
    "compress": "Compress PDF",
    "strip": "Strip Metadata",
    "merge": "Merge PDFs",
    "split": "Split PDF",
    "rmwm": "Remove Watermark",
}
PDF_SPLIT_PAGES = 10
FILE_MODES = ("Rename", "Editor", "Ask")
DL_QUALITIES = ("Best", "1080p", "720p", "480p", "Audio only")
DL_CONNECTIONS = (1, 2, 4, 8, 16)
DL_ARIA2 = ("Auto", "On", "Off")
BULK_MODES = ("One by one", "Parallel", "Zip all")


def default_settings() -> dict[str, Any]:
    upload = config.default_upload if config.default_upload in UPLOAD_CHOICES else "Telegram"
    return {
        "default_upload": upload,
        "tg": {
            "as_document": False,
            "thumb": None,
            "split_size": config.default_split_size,
            "split_duration": None,
            "equal_splits": False,
            "spoiler": False,
            "caption_above": False,
            "upload_chat": None,
            "upload_chat_title": None,
            "caption": None,
        },
        "extra": {
            "regex": None,
            "simple": None,
            "prefix": None,
            "suffix": None,
            "metadata": None,
            "attachment": None,
            "autorename": None,
            "movie_template": None,
            "excluded_ext": None,
            "included_ext": None,
            "file_mode": "Rename",
        },
        "pdf": {
            "enabled": False,
            "tools": [],
            "keywords": None,
            "pages": None,
            "watermark": None,
        },
        "video": {
            "enabled": False,
            "kept_audio": None,
            "kept_subs": None,
            "audio_swap": None,
            "sub_swap": None,
            "audio_split": False,
            "speed": 1.0,
        },
        "wm": {
            "enabled": False,
            "type": "text",
            "text": None,
            "image": None,
            "position": "bottom_right",
            "opacity": 70,
            "size": "medium",
            "auto_preset": False,
        },
        "cloud": {
            "use_own": False,
            "remote": None,
            "path": None,
            "gdrive_id": None,
            "index_url": None,
        },
        "sample": {"enabled": False, "duration": 60, "parts": 4},
        "ss": {"enabled": False, "count": 10},
        "isub": {"enabled": False, "text": None, "duration": 5},
        "iaud": {"enabled": False, "file_id": None, "name": None},
        "editor": {"wm_preset": None, "intro": None, "outro": None, "hw": False},
        "dl": {"quality": "Best", "connections": 8, "aria2": "Auto", "auto_rename": False, "caption": True,
               "bulk_mode": "One by one", "original_caption": True, "ask_filename": False,
               "pf_facebook": True, "pf_tiktok": True, "pf_pinterest": True, "pf_gdrive": True, "pf_direct": True},
        "fonts": {"selected": None},
    }


def deep_merge(base: dict, override: dict | None) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def merged_settings(stored: dict | None) -> dict:
    return deep_merge(default_settings(), stored)


def get_path(data: dict, path: str, default: Any = None) -> Any:
    cur: Any = data
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return default
        cur = cur[part]
    return cur


def set_path(data: dict, path: str, value: Any) -> None:
    parts = path.split(".")
    cur = data
    for part in parts[:-1]:
        cur = cur.setdefault(part, {})
    cur[parts[-1]] = value


def default_for(path: str) -> Any:
    return get_path(default_settings(), path)


def has_custom_settings(settings: dict, has_files: bool = False) -> bool:
    """True when anything differs from the defaults (controls the 'Reset All' button)."""
    return has_files or settings != default_settings()


def cycle(options: tuple, current: Any) -> Any:
    try:
        idx = options.index(current)
    except ValueError:
        return options[0]
    return options[(idx + 1) % len(options)]


def sanitize_import(data: dict) -> dict:
    """Keep only known keys with the right value types from an imported settings backup."""
    defaults = default_settings()

    def _clean(src: Any, ref: Any) -> Any:
        if isinstance(ref, dict):
            if not isinstance(src, dict):
                return copy.deepcopy(ref)
            return {k: _clean(src.get(k, v), v) for k, v in ref.items()}
        if ref is None:
            return src if isinstance(src, (str, int, float, dict, list)) or src is None else None
        if isinstance(ref, bool):
            return src if isinstance(src, bool) else ref
        if isinstance(ref, (int, float)):
            return src if isinstance(src, (int, float)) and not isinstance(src, bool) else ref
        if isinstance(ref, list):
            return [x for x in src if isinstance(x, str)] if isinstance(src, list) else []
        if isinstance(ref, str):
            return src if isinstance(src, str) else ref
        return ref

    cleaned = _clean(data, defaults)
    if cleaned.get("default_upload") not in UPLOAD_CHOICES:
        cleaned["default_upload"] = defaults["default_upload"]
    cleaned["pdf"]["tools"] = [t for t in cleaned["pdf"]["tools"] if t in PDF_TOOLS]
    choices = (("extra", "file_mode", FILE_MODES), ("dl", "quality", DL_QUALITIES), ("dl", "aria2", DL_ARIA2),
               ("dl", "bulk_mode", BULK_MODES), ("dl", "connections", DL_CONNECTIONS))
    for section, key, options in choices:
        if cleaned[section][key] not in options:
            cleaned[section][key] = defaults[section][key]
    for key in ("wm_preset", "intro", "outro"):
        if not isinstance(cleaned["editor"][key], dict):
            cleaned["editor"][key] = None
    return cleaned
