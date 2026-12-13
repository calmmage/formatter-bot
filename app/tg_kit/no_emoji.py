"""Replace unicode emojis with tg-kit custom icons or strip them safely."""
from __future__ import annotations

import contextlib
import html
import logging
import re

from . import icons

log = logging.getLogger("tg-kit")

EMOJI = re.compile(
    "(?:[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u3030\u303D\u3297\u3299]"
    "[\uFE0F\u20E3\U0001F3FB-\U0001F3FF]*(?:\u200D[^\\s])*)+ ?"
)
ONE = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\u2300-\u23FF\u3030\u303D\u3297\u3299]"
    "[\uFE0F\u20E3\U0001F3FB-\U0001F3FF]*(?:\u200D[^\\s])*"
)
TG_EMOJI = re.compile(r"(<tg-emoji\b[^>]*>.*?</tg-emoji>)", re.S)
KEEP = re.compile(r"(<tg-emoji\b[^>]*>.*?</tg-emoji>|<code\b[^>]*>.*?</code>|<pre\b[^>]*>.*?</pre>|<[^>]+>)", re.S)
TEXT_KEYS = ("text", "caption", "title", "question", "html", "summary", "label")
HTML_ONLY = ("html",)
RICH_TEXT_KEYS = ("text", "summary", "caption")
NOT_ABOUT_ICONS_RE = re.compile(
    r"not modified|message to edit not found|chat not found|message can't be|DOCUMENT_INVALID|too long",
    re.I,
)
_unknown: set[str] = set()


def strip(text: str) -> str:
    """Strip raw emojis while preserving `<tg-emoji>` tags and emoji-only strings."""
    if not isinstance(text, str) or not text:
        return text
    out = "".join(p if p.startswith("<tg-emoji") else EMOJI.sub("", p) for p in TG_EMOJI.split(text))
    return out if out.strip() else text


def name_of(emoji: str) -> str | None:
    """Resolve an icon name for one emoji character, logging unmapped emojis once."""
    key = emoji.replace("\uFE0F", "").strip()
    name = icons.BY_EMOJI.get(key) or icons.BY_EMOJI.get(re.sub("[\U0001F3FB-\U0001F3FF]", "", key))
    if not name and key not in _unknown:
        _unknown.add(key)
        log.info("no_emoji: unmapped emoji %s", key)
    return name


def _swap(chunk: str, used: list[bool], make) -> str:
    def one(match: re.Match[str]) -> str:
        one_match = ONE.match(match.group(0))
        name = name_of(one_match.group(0)) if one_match else None
        keep = bool(name) and (not used[0] or name in icons.STATUS)
        used[0] = True
        if not keep:
            return ""
        tail = " " if match.group(0).endswith(" ") else ""
        return make(name) + tail

    return EMOJI.sub(one, chunk)


def plain_len(html_text: str) -> int:
    """Visible character count ignoring HTML tags and `<tg-emoji>` tags."""
    return len(re.sub(r"<[^>]+>", "", TG_EMOJI.sub("", html_text)).strip())


def convert(text: str) -> str:
    """Replace emojis in HTML with `<tg-emoji>` tags (first emoji + status badges only)."""
    if not isinstance(text, str) or not text or not EMOJI.search(text):
        return text
    used = [bool(TG_EMOJI.search(text))]
    out = "".join(p if KEEP.fullmatch(p) else _swap(p, used, icons.tag) for p in KEEP.split(text))
    return out if plain_len(out) else text


def _spans(text: str) -> list | str:
    if not EMOJI.search(text):
        return text
    used, out, pos = [False], [], 0
    for m in EMOJI.finditer(text):
        if m.start() > pos:
            out.append(text[pos : m.start()])
        one = ONE.match(m.group(0))
        name = name_of(one.group(0)) if one else None
        if name and (not used[0] or name in icons.STATUS):
            icon_id, fallback = icons.ICONS[name]
            out.append({"type": "custom_emoji", "custom_emoji_id": icon_id, "alternative_text": fallback})
            if m.group(0).endswith(" "):
                out.append(" ")
        used[0] = True
        pos = m.end()
    if pos < len(text):
        out.append(text[pos:])
    return out if any(isinstance(x, str) and x.strip() for x in out) else text


def button_dict(button: dict, *, auto_style: bool = False) -> dict:
    """Upgrade a button dict's leading emoji into `icon_custom_emoji_id` without auto-coloring."""
    text = button.get("text")
    if not isinstance(text, str) or not text or button.get("icon_custom_emoji_id"):
        return button
    out = dict(button)
    matched = ONE.match(text)
    name = name_of(matched.group(0)) if matched else None
    rest = strip(text)
    if name and rest != text and rest.strip():
        style = out.get("style") or (icons.BUTTON_STYLE.get(name) if auto_style else None)
        if style:
            out["style"] = style
        icon_id = icons.button_icon(name, style)
        if icon_id:
            out["icon_custom_emoji_id"] = icon_id
    out["text"] = rest
    return out


def _clean_rich(obj):
    if isinstance(obj, list):
        return [_clean_rich(x) for x in obj]
    if not isinstance(obj, dict) or "custom_emoji_id" in obj:
        return obj
    out = {}
    for k, v in obj.items():
        if k == "html" and isinstance(v, str):
            out[k] = convert(v)
        elif k in RICH_TEXT_KEYS and isinstance(v, str) and obj.get("type") not in ("pre",):
            out[k] = _spans(v)
        elif k == "buttons" and isinstance(v, list):
            out[k] = [
                [button_dict(b) if isinstance(b, dict) else b for b in row] if isinstance(row, list) else row
                for row in v
            ]
        else:
            out[k] = _clean_rich(v)
    return out


def _clean_markup_dict(markup):
    if not isinstance(markup, dict):
        return markup
    out = dict(markup)
    for key in ("inline_keyboard", "keyboard"):
        rows = out.get(key)
        if isinstance(rows, list):
            out[key] = [[button_dict(b) if isinstance(b, dict) else b for b in row] for row in rows]
    return out


def clean_payload(obj):
    """Sanitize Bot API JSON payload: HTML uses custom icons, plain strings strip emojis."""
    if isinstance(obj, list):
        return [clean_payload(x) for x in obj]
    if not isinstance(obj, dict) or "custom_emoji_id" in obj:
        return obj
    has_entities = bool(obj.get("entities") or obj.get("caption_entities"))
    is_html = obj.get("parse_mode") == "HTML"
    out = {}
    for k, v in obj.items():
        if k == "rich_message" and isinstance(v, (dict, list)):
            out[k] = _clean_rich(v)
        elif k == "reply_markup":
            out[k] = _clean_markup_dict(v)
        elif k in TEXT_KEYS and isinstance(v, str):
            out[k] = v if has_entities else (convert(v) if is_html or k in HTML_ONLY else strip(v))
        else:
            out[k] = clean_payload(v)
    return out


def icons_off_payload(payload: dict) -> dict:
    """Return payload with custom emojis removed for fallback delivery."""
    def bare(val):
        if isinstance(val, list):
            return [x for x in (bare(i) for i in val) if x is not None]
        if isinstance(val, dict):
            if val.get("type") == "custom_emoji":
                return None
            return {k: bare(x) for k, x in val.items() if k != "icon_custom_emoji_id"}
        if isinstance(val, str):
            return re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji> ?", "", val, flags=re.S)
        return val

    return bare(payload)


def icons_refused(description: str) -> bool:
    """Return True when Telegram likely rejected custom emoji rendering."""
    return bool(re.search(r"bad request", description, re.I)) and not NOT_ABOUT_ICONS_RE.search(description)


def _clean_text_fields(method) -> None:
    if getattr(method, "entities", None) or getattr(method, "caption_entities", None):
        return
    if type(method).__name__ in ("AnswerCallbackQuery", "SendPoll"):
        for field in ("text", "question"):
            val = getattr(method, field, None)
            if isinstance(val, str):
                setattr(method, field, strip(val))
        return
    for field in ("text", "caption"):
        val = getattr(method, field, None)
        if not isinstance(val, str) or not EMOJI.search(val):
            continue
        if getattr(method, "parse_mode", None) == "HTML":
            setattr(method, field, convert(val))
        else:
            setattr(method, field, convert(html.escape(val, quote=False)))
            method.parse_mode = "HTML"


def _clean_media_and_markup(method) -> None:
    for item in getattr(method, "media", None) or []:
        cap = getattr(item, "caption", None)
        if isinstance(cap, str) and not getattr(item, "caption_entities", None):
            item.caption = convert(cap) if getattr(item, "parse_mode", None) == "HTML" else strip(cap)
    markup = getattr(method, "reply_markup", None)
    for row in getattr(markup, "inline_keyboard", None) or getattr(markup, "keyboard", None) or []:
        for b in row:
            text = getattr(b, "text", None)
            if isinstance(text, str) and not getattr(b, "icon_custom_emoji_id", None):
                upgraded = button_dict({"text": text, "style": getattr(b, "style", None)})
                b.text = upgraded["text"]
                for attr in ("icon_custom_emoji_id", "style"):
                    if upgraded.get(attr):
                        setattr(b, attr, upgraded[attr])


def clean_method(method) -> None:
    """Sanitize aiogram request objects in place before sending."""
    _clean_text_fields(method)
    if isinstance(getattr(method, "options", None), list):
        for opt in method.options:
            if hasattr(opt, "text"):
                opt.text = strip(opt.text)
        method.options = [strip(o) if isinstance(o, str) else o for o in method.options]
    _clean_media_and_markup(method)


def _has_icons(method) -> bool:
    if any("<tg-emoji" in (getattr(method, f, None) or "") for f in ("text", "caption") if isinstance(getattr(method, f, None), (str, type(None)))):
        return True
    markup = getattr(method, "reply_markup", None)
    return any(getattr(b, "icon_custom_emoji_id", None) for row in (getattr(markup, "inline_keyboard", None) or []) for b in row)


async def middleware(make_request, bot, method):
    """Aiogram middleware enforcing custom icons with clean stripped-emoji fallback."""
    with contextlib.suppress(Exception):
        clean_method(method)
    try:
        return await make_request(bot, method)
    except Exception as exc:
        if not _has_icons(method) or not icons_refused(str(exc)):
            raise
        log.warning("format_fallback icons rejected: %s", str(exc)[:200])
        for f in ("text", "caption"):
            if isinstance(getattr(method, f, None), str):
                setattr(method, f, re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji> ?", "", getattr(method, f), flags=re.S))
        return await make_request(bot, method)
