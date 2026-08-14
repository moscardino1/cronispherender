from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

EDITORIAL_DIR = Path(__file__).parent.parent / "editorial"
SLOTS_PATH = EDITORIAL_DIR / "slots.json"
FORMATS_PATH = EDITORIAL_DIR / "formats.json"
PROMPTS_DIR = EDITORIAL_DIR / "prompts"


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


@lru_cache(maxsize=1)
def editorial_slots() -> dict[str, dict[str, Any]]:
    slots = _read_json(SLOTS_PATH).get("slots", {})
    if not isinstance(slots, dict):
        return {}
    return {
        str(name): {str(key): value for key, value in config.items() if value is not None}
        for name, config in slots.items()
        if isinstance(config, dict)
    }


@lru_cache(maxsize=1)
def editorial_formats() -> dict[str, dict[str, Any]]:
    formats = _read_json(FORMATS_PATH).get("formats", {})
    if not isinstance(formats, dict):
        return {}
    return {str(name): config for name, config in formats.items() if isinstance(config, dict)}


@lru_cache(maxsize=32)
def editorial_prompt(format_name: str) -> str:
    safe_name = "".join(ch for ch in format_name if ch.isalnum() or ch in {"_", "-"}).strip()
    if not safe_name:
        return ""
    return _read_text(PROMPTS_DIR / f"{safe_name}.md")


def slot_config(slot: str) -> dict[str, Any]:
    return dict(editorial_slots().get(slot, {}))


def title_rules_for(slot: str = "", editorial_format: str = "", visual_style: str = "") -> dict[str, int]:
    config = slot_config(slot)
    raw_rules = config.get("title_rules") if isinstance(config, dict) else None
    if not isinstance(raw_rules, dict):
        raw_rules = {}

    defaults = {
        "min_words": 2,
        "max_words": 8,
        "min_chars": 10,
        "max_chars": 56,
    }
    if visual_style == "dossier":
        defaults.update({"min_words": 3, "max_words": 6, "min_chars": 12, "max_chars": 42})
    elif visual_style == "signal":
        defaults.update({"min_words": 3, "max_words": 7, "min_chars": 14, "max_chars": 50})
    elif visual_style == "news_cut":
        defaults.update({"min_words": 3, "max_words": 7, "min_chars": 14, "max_chars": 48})
    elif visual_style == "clean_editorial":
        defaults.update({"min_words": 3, "max_words": 7, "min_chars": 14, "max_chars": 50})
    elif visual_style == "studio_magazine":
        defaults.update({"min_words": 3, "max_words": 7, "min_chars": 14, "max_chars": 50})
    if editorial_format == "daily_editorial":
        defaults.update({"min_words": 3, "max_words": 6, "min_chars": 12, "max_chars": 40})

    for key in ("min_words", "max_words", "min_chars", "max_chars"):
        try:
            defaults[key] = int(raw_rules.get(key, defaults[key]))
        except (TypeError, ValueError):
            pass
    defaults["min_words"] = max(1, defaults["min_words"])
    defaults["max_words"] = max(defaults["min_words"], defaults["max_words"])
    defaults["min_chars"] = max(1, defaults["min_chars"])
    defaults["max_chars"] = max(defaults["min_chars"], defaults["max_chars"])
    return defaults


def slot_label(slot: str, default: str = "") -> str:
    config = slot_config(slot)
    return config.get("schedule_label") or config.get("label") or default


def style_metadata(style: str) -> tuple[str, str] | None:
    config = editorial_formats().get(style, {})
    label = config.get("label")
    signal = config.get("signal")
    if label and signal:
        return str(label), str(signal)
    return None


def style_palette(style: str) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int, int]] | None:
    config = editorial_formats().get(style, {})
    palette = config.get("palette")
    if not isinstance(palette, dict):
        return None
    bg = _rgb_tuple(palette.get("background"), 3)
    accent = _rgb_tuple(palette.get("accent"), 3)
    secondary = _rgb_tuple(palette.get("secondary"), 4)
    if bg and accent and secondary:
        return bg, accent, secondary
    return None


def _rgb_tuple(value: Any, length: int) -> tuple | None:
    if not isinstance(value, list) or len(value) != length:
        return None
    try:
        return tuple(int(channel) for channel in value)
    except (TypeError, ValueError):
        return None
