"""Icons for tg-kit. Single source of truth: icons.json (colored badge + white button glyph)."""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
_path = HERE / "icons.json" if (HERE / "icons.json").exists() else HERE.parents[1] / "icons.json"
_data = json.loads(_path.read_text(encoding="utf8"))

ICONS: dict[str, tuple[str, str]] = {name: (v["id"], v["fallback"]) for name, v in _data["icons"].items()}
ON_COLOR: dict[str, str] = {name: v["on_color"] for name, v in _data["icons"].items() if v.get("on_color")}
BY_EMOJI: dict[str, str] = _data["by_emoji"]
STATUS: set[str] = set(_data["status"])
BUTTON_STYLE: dict[str, str] = _data["button_style"]


def tag(name: str) -> str:
    """Return `<tg-emoji>` tag for an icon name, or empty string if unknown."""
    if name not in ICONS:
        return ""
    icon_id, fallback = ICONS[name]
    return f'<tg-emoji emoji-id="{icon_id}">{fallback}</tg-emoji>'


def on_color_tag(name: str) -> str:
    """Return white `<tg-emoji>` variant suitable for colored buttons."""
    if name not in ON_COLOR:
        return ""
    return f'<tg-emoji emoji-id="{ON_COLOR[name]}">{ICONS[name][1]}</tg-emoji>'


ON_COLOR_TAG = on_color_tag


def button_icon(name: str, style: str | None = None) -> str | None:
    """Return icon id for a Bot API button (`on_color` preferred when `style` sets background)."""
    if name not in ICONS:
        return None
    return (ON_COLOR.get(name) or ICONS[name][0]) if style else ICONS[name][0]
