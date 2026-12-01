"""Shared tg-kit formatting, semantic heading icons, and Telegram HTML helpers."""
from __future__ import annotations

from . import buttons, heading_icons, icons, memory, no_emoji, rich_format, shared_cards, standard_html, transport
from .heading_icons import auto_first_icon, ensure_heading_icons, infer_heading_icon
from .memory import amark_done, asend_card, mark_done, send_card
from .minimalism import ValidationResult, validate_upgrade
from .rich_format import (
    deliver,
    deliver_guest,
    deliver_private,
    draft,
    fold,
    icons_off,
    icons_on,
    keyboard_html,
    normalize,
    plain,
    prepare,
    prose,
    visible_len,
)
from .standard_html import lint_rich_html, rich_to_standard_html
from .transport import adeliver, http_api

__all__ = [
    "ValidationResult",
    "adeliver",
    "amark_done",
    "asend_card",
    "auto_first_icon",
    "buttons",
    "deliver",
    "deliver_guest",
    "deliver_private",
    "draft",
    "ensure_heading_icons",
    "fold",
    "heading_icons",
    "http_api",
    "icons",
    "icons_off",
    "icons_on",
    "infer_heading_icon",
    "keyboard_html",
    "lint_rich_html",
    "mark_done",
    "memory",
    "no_emoji",
    "normalize",
    "plain",
    "prepare",
    "prose",
    "rich_format",
    "rich_to_standard_html",
    "send_card",
    "shared_cards",
    "standard_html",
    "transport",
    "validate_upgrade",
    "visible_len",
]
