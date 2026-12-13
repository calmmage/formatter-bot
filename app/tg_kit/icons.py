"""Icons for tg-kit. Single source of truth: icons.json + per-bot themes."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
_path = HERE / "icons.json" if (HERE / "icons.json").exists() else HERE.parents[1] / "icons.json"
_data = json.loads(_path.read_text(encoding="utf8"))

ICONS: dict[str, tuple[str, str]] = {name: (v["id"], v["fallback"]) for name, v in _data["icons"].items()}
ON_COLOR: dict[str, str] = {name: v["on_color"] for name, v in _data["icons"].items() if v.get("on_color")}
BY_EMOJI: dict[str, str] = _data["by_emoji"]
STATUS: set[str] = set(_data["status"])
BUTTON_STYLE: dict[str, str] = _data["button_style"]


def tag(name: str, *, theme: Any = None) -> str:
    """Return `<tg-emoji>` tag for an icon name (themed when `theme` is set), or empty string."""
    if name not in ICONS:
        return ""
    if theme is not None:
        from .themes import badge_for

        pair = badge_for(name, theme)
        if pair:
            return f'<tg-emoji emoji-id="{pair[0]}">{pair[1]}</tg-emoji>'
    icon_id, fallback = ICONS[name]
    return f'<tg-emoji emoji-id="{icon_id}">{fallback}</tg-emoji>'


def on_color_tag(name: str) -> str:
    """Return white `<tg-emoji>` variant suitable for colored buttons."""
    if name not in ON_COLOR:
        return ""
    return f'<tg-emoji emoji-id="{ON_COLOR[name]}">{ICONS[name][1]}</tg-emoji>'


ON_COLOR_TAG = on_color_tag


def button_icon(name: str, style: str | None = None, *, theme: Any = None) -> str | None:
    """Return style-safe icon id for a Bot API button.

    Never places a clashing colored square badge or wrong-color `on_color` badge
    inside a colored (`primary` / `success` / `danger`) button.
    """
    if name not in ICONS:
        return None
    from .themes import BRIGHT_STYLES, MONO_BUTTON_ICONS, STYLE_ON_COLOR, resolve_theme

    if style in BRIGHT_STYLES:
        if name in STYLE_ON_COLOR.get(style, ()) and name in ON_COLOR:
            return ON_COLOR[name]
        if name in MONO_BUTTON_ICONS:
            return MONO_BUTTON_ICONS[name]
        return None
    resolved = resolve_theme(theme) if theme is not None else None
    if resolved and name in resolved.button_icons:
        return resolved.button_icons[name]
    if name in MONO_BUTTON_ICONS:
        return MONO_BUTTON_ICONS[name]
    if resolved and name in resolved.badge_icons:
        return resolved.badge_icons[name][0]
    return ICONS[name][0]
