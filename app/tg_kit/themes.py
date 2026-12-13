"""Per-bot pleasant color schemes for tg-kit cards, icons, and buttons.

Lev & Petr, 13 Dec 2026: stop defaulting every bot's buttons to bright green
(`style="success"`), eliminate visual overload, and give every bot its own
harmonious color scheme automatically (including future bots).
"""
from __future__ import annotations

import os
import re
import zlib
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from . import icons
from ._theme_data import (
    BOT_THEMES,
    BRIGHT_STYLES,
    DEFAULT_THEME,
    FRAGMENT_SKY,
    ICONS_BLUE,
    ITMM_CYAN,
    MATERIUM_SLATE,
    MONO_BUTTON_ICONS,
    MONO_ICONS,
    NON_GREEN_POOL,
    STYLE_ON_COLOR,
)


def _lpm_family(names: tuple[str, ...]) -> dict[str, tuple[str, str]]:
    """Build a harmonious badge map: keep theme-family lpmicons, use adaptive mono for others."""
    base = dict(MONO_ICONS)
    for n in names:
        if n in icons.ICONS:
            base[n] = icons.ICONS[n]
    return base


@dataclass(frozen=True)
class BotTheme:
    """Visual color scheme for one Telegram bot."""

    name: str
    label: str
    accent_hex: str
    soft_hex: str
    bright_style: str
    badge_icons: dict[str, tuple[str, str]]
    button_icons: dict[str, str]


THEMES: dict[str, BotTheme] = {
    "sky": BotTheme(
        name="sky",
        label="Ocean Sky",
        accent_hex="#2B84EA",
        soft_hex="#EBF5FF",
        bright_style="primary",
        badge_icons={**MONO_ICONS, **FRAGMENT_SKY},
        button_icons={**MONO_BUTTON_ICONS, "play": FRAGMENT_SKY["play"][0], "search": FRAGMENT_SKY["search"][0]},
    ),
    "cobalt": BotTheme(
        name="cobalt",
        label="Royal Cobalt",
        accent_hex="#3B6EE8",
        soft_hex="#EEF2FF",
        bright_style="primary",
        badge_icons={**MONO_ICONS, **ICONS_BLUE},
        button_icons={**MONO_BUTTON_ICONS},
    ),
    "cyan": BotTheme(
        name="cyan",
        label="Nordic Cyan",
        accent_hex="#0D9488",
        soft_hex="#ECFEFF",
        bright_style="primary",
        badge_icons={**_lpm_family(("edit", "globe", "chart", "dome", "grid", "retry", "unlock")), **ITMM_CYAN},
        button_icons={**MONO_BUTTON_ICONS},
    ),
    "emerald": BotTheme(
        name="emerald",
        label="Calm Emerald",
        accent_hex="#1F7A5C",
        soft_hex="#ECFDF5",
        bright_style="success",
        badge_icons=_lpm_family(("check", "play", "chart", "dome", "grid", "retry", "unlock", "browser", "wand", "bug", "edit", "globe")),
        button_icons={**MONO_BUTTON_ICONS},
    ),
    "mono": BotTheme(
        name="mono",
        label="Adaptive Mono",
        accent_hex="#475569",
        soft_hex="#F1F5F9",
        bright_style="primary",
        badge_icons=dict(MONO_ICONS),
        button_icons={**MONO_BUTTON_ICONS},
    ),
    "slate": BotTheme(
        name="slate",
        label="Cool Slate",
        accent_hex="#5B7394",
        soft_hex="#F1F5F9",
        bright_style="primary",
        badge_icons={**_lpm_family(("camera", "clip", "court", "gear", "pause", "plug", "skip")), **MATERIUM_SLATE},
        button_icons={**MONO_BUTTON_ICONS},
    ),
    "plum": BotTheme(
        name="plum",
        label="Studio Plum",
        accent_hex="#7C3AED",
        soft_hex="#F5F3FF",
        bright_style="primary",
        badge_icons=_lpm_family(("rocket", "link", "book", "house", "flask", "mic", "question", "calendar", "clock")),
        button_icons={**MONO_BUTTON_ICONS},
    ),
    "amber": BotTheme(
        name="amber",
        label="Warm Amber",
        accent_hex="#D97706",
        soft_hex="#FFFBEB",
        bright_style="primary",
        badge_icons=_lpm_family(("bulb", "folder", "warn", "brush", "wait", "bell", "bolt", "star", "box", "fire", "mail", "target", "pin")),
        button_icons={**MONO_BUTTON_ICONS},
    ),
}

_ACTIVE_THEME: ContextVar[str | None] = ContextVar("tg_kit_theme", default=None)

_BASE_ID_TO_NAME: dict[str, str] = {v[0]: k for k, v in icons.ICONS.items()}
_ON_COLOR_TO_NAME: dict[str, str] = {v: k for k, v in icons.ON_COLOR.items()}
_ALL_KNOWN_FALLBACKS: dict[str, str] = (
    {v[0]: v[1] for v in icons.ICONS.values()}
    | {icons.ON_COLOR[k]: icons.ICONS[k][1] for k in icons.ON_COLOR}
    | {v[0]: v[1] for t in THEMES.values() for v in t.badge_icons.values()}
)

_TG_BUTTON_RE = re.compile(r"(<tg-button(?=\s|>)[^>]*>)(.*?)(</tg-button>)", re.S)
_TG_EMOJI_ID_RE = re.compile(r'<tg-emoji\s+emoji-id="(\d+)">(.*?)</tg-emoji>', re.S)
_STYLE_ATTR_RE = re.compile(r'\bstyle="(primary|success|danger|link)"')


def set_bot_theme(name: str | None) -> None:
    """Pin the active bot theme for the current context (`None` clears)."""
    if name is not None and name not in THEMES:
        raise ValueError(f"unknown tg_kit theme {name!r}; choose from {sorted(THEMES)}")
    _ACTIVE_THEME.set(name)


def _normalize_bot_key(raw: int | str | None) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    if ":" in s and s.split(":", 1)[0].isdigit():
        s = s.split(":", 1)[0]
    return s.lstrip("@").lower()


def _bot_key_from_api(api: Any) -> str:
    for target in (api, getattr(api, "__self__", None)):
        if target is None:
            continue
        for attr in ("bot_id", "username", "bot_username", "token"):
            val = getattr(target, attr, None)
            if val and (key := _normalize_bot_key(val)):
                return key
    return ""


def resolve_theme(
    theme: str | BotTheme | None = None,
    *,
    bot_id: int | str | None = None,
    api: Any = None,
) -> BotTheme:
    """Resolve the active `BotTheme` from explicit theme, context, env, `bot_id`, or `api`."""
    if isinstance(theme, BotTheme):
        return theme
    if isinstance(theme, str) and theme in THEMES:
        return THEMES[theme]
    if ctx := _ACTIVE_THEME.get():
        return THEMES[ctx]
    env = (os.environ.get("TG_KIT_THEME") or "").strip().lower()
    if env in THEMES:
        return THEMES[env]
    key = _normalize_bot_key(bot_id) or _bot_key_from_api(api)
    if key:
        if key in BOT_THEMES:
            return THEMES[BOT_THEMES[key]]
        idx = zlib.crc32(key.encode("utf-8")) % len(NON_GREEN_POOL)
        return THEMES[NON_GREEN_POOL[idx]]
    return THEMES[DEFAULT_THEME]


def badge_for(name: str, theme: str | BotTheme | None = None) -> tuple[str, str] | None:
    """Return `(custom_emoji_id, fallback)` for a heading/body badge under `theme`."""
    t = resolve_theme(theme)
    return t.badge_icons.get(name) or icons.ICONS.get(name)


def icon_fallback(emoji_id: str) -> str:
    """Return fallback unicode character for any known base or themed custom emoji ID."""
    return _ALL_KNOWN_FALLBACKS.get(emoji_id, "•")


def is_clashing_button_icon(emoji_id: str, style: str | None) -> bool:
    """True when `emoji_id` is a colored-square or mismatched-color badge inside a colored button."""
    if style not in BRIGHT_STYLES:
        return False
    if emoji_id in _BASE_ID_TO_NAME:
        return True
    if name := _ON_COLOR_TO_NAME.get(emoji_id):
        return name not in STYLE_ON_COLOR.get(style, ())
    return False


def _remap_button(match: re.Match[str], theme: BotTheme) -> str:
    open_tag, inner, close_tag = match.group(1), match.group(2), match.group(3)
    sm = _STYLE_ATTR_RE.search(open_tag)
    style = sm.group(1) if sm else None
    if style == "primary" and theme.bright_style == "success":
        open_tag = _STYLE_ATTR_RE.sub(f'style="{theme.bright_style}"', open_tag, count=1)
        style = theme.bright_style
    if em := _TG_EMOJI_ID_RE.search(inner):
        old_id = em.group(1)
        name = _BASE_ID_TO_NAME.get(old_id) or _ON_COLOR_TO_NAME.get(old_id)
        if name:
            new_id = icons.button_icon(name, style, theme=theme.name)
            if new_id:
                fb = icon_fallback(new_id)
                inner = _TG_EMOJI_ID_RE.sub(f'<tg-emoji emoji-id="{new_id}">{fb}</tg-emoji>', inner, count=1)
            else:
                inner = re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji>\s*", "", inner, count=1)
    return f"{open_tag}{inner}{close_tag}"


def apply_theme_html(html_text: str, theme: BotTheme) -> str:
    """Apply `theme` to button styles and base `<tg-emoji>` tags inside prepared rich HTML."""
    if not html_text:
        return html_text
    slots: list[str] = []

    def _hold(m: re.Match[str]) -> str:
        slots.append(_remap_button(m, theme))
        return f"\x00BTN{len(slots) - 1}\x00"

    text = _TG_BUTTON_RE.sub(_hold, html_text)

    def _remap_badge(m: re.Match[str]) -> str:
        name = _BASE_ID_TO_NAME.get(m.group(1))
        if not name:
            return m.group(0)
        pair = badge_for(name, theme)
        return f'<tg-emoji emoji-id="{pair[0]}">{pair[1]}</tg-emoji>' if pair else m.group(0)

    text = _TG_EMOJI_ID_RE.sub(_remap_badge, text)
    for i, rendered in enumerate(slots):
        text = text.replace(f"\x00BTN{i}\x00", rendered)
    return text


def apply_theme_markup(markup: dict | None, theme: BotTheme) -> dict | None:
    """Apply `theme` button accent and style-safe button icons to an inline_keyboard dict."""
    if not isinstance(markup, dict) or not isinstance(markup.get("inline_keyboard"), list):
        return markup
    new_rows: list[list[dict]] = []
    for row in markup["inline_keyboard"]:
        if not isinstance(row, list):
            new_rows.append(row)
            continue
        out_row: list[dict] = []
        for btn in row:
            if not isinstance(btn, dict):
                out_row.append(btn)
                continue
            b = dict(btn)
            if b.get("style") == "primary" and theme.bright_style == "success":
                b["style"] = theme.bright_style
            if old_id := b.get("icon_custom_emoji_id"):
                name = _BASE_ID_TO_NAME.get(old_id) or _ON_COLOR_TO_NAME.get(old_id)
                if name:
                    if new_id := icons.button_icon(name, b.get("style"), theme=theme.name):
                        b["icon_custom_emoji_id"] = new_id
                    else:
                        b.pop("icon_custom_emoji_id", None)
            out_row.append(b)
        new_rows.append(out_row)
    return {**markup, "inline_keyboard": new_rows}


__all__ = [
    "BOT_THEMES",
    "BRIGHT_STYLES",
    "MONO_BUTTON_ICONS",
    "MONO_ICONS",
    "NON_GREEN_POOL",
    "STYLE_ON_COLOR",
    "THEMES",
    "BotTheme",
    "apply_theme_html",
    "apply_theme_markup",
    "badge_for",
    "icon_fallback",
    "is_clashing_button_icon",
    "resolve_theme",
    "set_bot_theme",
]
