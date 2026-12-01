"""Petr's button rows, 1 Dec 2026: compact, one bright green per group of three, the rest dim.

A tap that worked greys the tapped button (still works) and makes the next one bright.
Live Bot API note: `<tg-button-row>` drops `style="link"`, while inline text blocks preserve it,
so clicked (`done`) callback buttons move into an adjacent `<footer>` as borderless link buttons.
"""
from __future__ import annotations

import html as _html
import re

from . import icons
from .rich_format import _button_html

BRIGHT = "success"
DONE = "link"
DONE_WRAP = "footer"
PER_ROW = 3


def spec(
    text: str,
    *,
    data: str | None = None,
    url: str | None = None,
    copy_text: str | None = None,
    icon: str | None = None,
) -> dict:
    """One button: exactly one of `data` (<=64 bytes), `url`, or `copy_text`; `icon` is a tg-kit icon."""
    provided = [(k, v) for k, v in (("callback_data", data), ("url", url), ("copy_text", copy_text)) if v]
    if len(provided) != 1:
        raise ValueError("give exactly one of data, url, or copy_text")
    if data and len(data.encode()) > 64:
        raise ValueError(f"callback data over 64 bytes: {data!r}")
    if icon and icon not in icons.ICONS:
        raise ValueError(f"unknown tg-kit icon {icon!r}; see tg_kit/icons.json")
    out: dict = {"text": text, "icon": icon}
    field, value = provided[0]
    out[field] = {"text": value} if field == "copy_text" else value
    return out


def key(button: dict) -> str:
    """Stable id of a button: its callback data, url, or copy_text."""
    if ct := button.get("copy_text"):
        return ct.get("text", "") if isinstance(ct, dict) else str(ct)
    return button.get("callback_data") or button.get("url") or ""


def _render(button: dict, state: str) -> dict:
    out = {k: v for k, v in button.items() if k != "icon"}
    if state == "done":
        if "callback_data" in out:
            out["style"] = DONE
        return out
    style = BRIGHT if state == "bright" else None
    if style:
        out["style"] = style
    icon_id = icons.button_icon(button["icon"], style) if button.get("icon") else None
    if icon_id:
        out["icon_custom_emoji_id"] = icon_id
    return out


def row(specs: list[dict], done: set[str] | frozenset[str] = frozenset(), bright: str | None = None) -> list[dict]:
    """Bot API buttons for one group: one bright (`bright` key, else first not done), done ones greyed."""
    open_keys = [key(b) for b in specs if key(b) not in done]
    lit = bright if bright in open_keys else (open_keys[0] if open_keys else None)
    states = ["done" if key(b) in done else "bright" if key(b) == lit else "dim" for b in specs]
    return [_render(b, s) for b, s in zip(specs, states, strict=True)]


def rows(specs: list[dict], done: set[str] | frozenset[str] = frozenset(), per_row: int = PER_ROW) -> list[list[dict]]:
    """Split into groups of ≤3, each with its own bright button."""
    return [row(specs[i : i + per_row], done) for i in range(0, len(specs), per_row)]


def row_html(buttons: list[dict], align: str = "left") -> str:
    """Compact `<tg-button-row align="left">` for active buttons + `<footer>` link line for done."""
    active = [b for b in buttons if b.get("style") != DONE]
    done_btns = [b for b in buttons if b.get("style") == DONE]
    out: list[str] = []
    if active:
        inner = "".join(_button_html(b) or "" for b in active)
        out.append(f'<tg-button-row align="{_html.escape(align)}">{inner}</tg-button-row>')
    if done_btns:
        links = " · ".join(tag for b in done_btns if (tag := _button_html(b)))
        if links:
            out.append(f"<{DONE_WRAP}>{links}</{DONE_WRAP}>")
    return "".join(out)


def markup(groups: list[list[dict]]) -> dict:
    """Standard inline keyboard for the plain-HTML fallback (no `link` style there)."""
    clean = [[{k: v for k, v in b.items() if not (k == "style" and v == DONE)} for b in g] for g in groups]
    return {"inline_keyboard": clean}


def advance(
    specs: list[dict],
    done: set[str] | frozenset[str],
    clicked: str,
    *,
    per_row: int = PER_ROW,
) -> tuple[list[list[dict]], set[str]]:
    """Mark `clicked` done and return `(updated_rows, new_done)` with the next button lit."""
    new_done = set(done) | {clicked}
    return rows(specs, new_done, per_row=per_row), new_done


_ROW_RE = re.compile(r"(<tg-button-row\b[^>]*>)(.*?)(</tg-button-row>)", re.S)
_TRAILING_DONE_RE = re.compile(rf"\s*<{DONE_WRAP}\b[^>]*>(.*?)</{DONE_WRAP}>", re.S | re.I)
_CONTAINER_RE = re.compile(r"<(tg-button-row|footer|p)\b[^>]*>(.*?)</\1>", re.S | re.I)
_BTN_RE = re.compile(r"<tg-button\b([^>]*)>(.*?)</tg-button>", re.S)
_ATTR_RE = re.compile(r'(\w[\w-]*)="([^"]*)"')
_EMOJI_RE = re.compile(r"<tg-emoji\b[^>]*>.*?</tg-emoji>\s*")
_KIND = {"callback_data": "callback_data", "url": "url", "copy_text": "copy_text"}


def _from_tag(attrs: str, inner: str) -> dict | None:
    a = {k: _html.unescape(v) for k, v in _ATTR_RE.findall(attrs)}
    field = _KIND.get(a.get("type", ""))
    if field == "callback_data":
        value = a.get("data")
    elif field == "url":
        value = a.get("url")
    elif field == "copy_text":
        value = a.get("text")
    else:
        return None
    if not value:
        return None
    val: dict | str = {"text": value} if field == "copy_text" else value
    clean_text = re.sub(r"<[^>]+>", "", _EMOJI_RE.sub("", inner))
    out: dict = {"text": _html.unescape(clean_text).strip(), field: val}
    if a.get("style") and a["style"] != DONE:
        out["style"] = a["style"]
    if m := re.search(r'emoji-id="(\d+)"', inner):
        out["icon_custom_emoji_id"] = m.group(1)
    return out


def _attrs_of(attrs_str: str) -> dict[str, str]:
    return {k: _html.unescape(v) for k, v in _ATTR_RE.findall(attrs_str)}


def _plain_label(inner: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", _EMOJI_RE.sub("", inner))).strip()


def _render_btn_tag(attrs_str: str, inner: str, new_style: str) -> str:
    pairs = [(k, v) for k, v in _ATTR_RE.findall(attrs_str) if k != "style"]
    if new_style:
        pairs.append(("style", new_style))
    attr_out = "".join(f' {k}="{_html.escape(_html.unescape(v), quote=True)}"' for k, v in pairs)   # raw match: once
    return f"<tg-button{attr_out}>{inner}</tg-button>"


def _is_already_done_link(html_text: str, clicked_data: str) -> bool:
    stripped = _ROW_RE.sub("", html_text)
    for m in _BTN_RE.finditer(stripped):
        a = _attrs_of(m.group(1))
        if a.get("type") == "callback_data" and a.get("data") == clicked_data and a.get("style") == DONE:
            return True
    return False


def _update_active_row(open_tag: str, row_inner: str, close_tag: str, hit: int, matches: list[re.Match[str]]) -> tuple[str, str]:
    parsed = [_attrs_of(bm.group(1)) for bm in matches]
    was_bright = parsed[hit].get("style") == BRIGHT
    other_bright = any(i != hit and a.get("style") == BRIGHT for i, a in enumerate(parsed))
    order = list(range(hit + 1, len(parsed))) + list(range(0, hit))
    promote = next((i for i in order if parsed[i].get("style") != DONE), None) if (was_bright or not other_bright) else None
    kept = [
        _render_btn_tag(bm.group(1), bm.group(2), BRIGHT) if i == promote else bm.group(0)
        for i, bm in enumerate(matches)
        if i != hit
    ]
    data_val = _html.escape(parsed[hit].get("data", ""), quote=True)
    label = _html.escape(_plain_label(matches[hit].group(2)))
    done_tag = f'<tg-button type="callback_data" data="{data_val}" style="{DONE}">{label}</tg-button>'
    row_html_out = f"{open_tag}{''.join(kept)}{close_tag}" if kept else ""
    return row_html_out, done_tag


def mark_done_html(html_text: str, clicked_data: str) -> str:
    """Move clicked button from `<tg-button-row>` to a done `<footer>` link and light the next button."""
    if not html_text or _is_already_done_link(html_text, clicked_data):
        return html_text
    for rm in _ROW_RE.finditer(html_text):
        matches = list(_BTN_RE.finditer(rm.group(2)))
        hit = next(
            (i for i, bm in enumerate(matches) if _attrs_of(bm.group(1)).get("type") == "callback_data" and _attrs_of(bm.group(1)).get("data") == clicked_data),
            None,
        )
        if hit is None:
            continue
        row_out, done_tag = _update_active_row(rm.group(1), rm.group(2), rm.group(3), hit, matches)
        after = html_text[rm.end() :]
        fm = _TRAILING_DONE_RE.match(after)
        if fm and "<tg-button" in fm.group(1):
            body = fm.group(1).strip()
            footer_out = f"<{DONE_WRAP}>{body} · {done_tag}</{DONE_WRAP}>"
            rest = after[fm.end() :]
        else:
            footer_out = f"<{DONE_WRAP}>{done_tag}</{DONE_WRAP}>"
            rest = after
        return html_text[: rm.start()] + row_out + footer_out + rest
    return html_text


def extract(html: str) -> dict | None:
    """Buttons written inside a rich card (active rows and done link footers), as an inline keyboard."""
    groups: list[list[dict]] = []
    for m in _CONTAINER_RE.finditer(html or ""):
        if m.group(1).lower() != "tg-button-row" and "<tg-button" not in m.group(2):
            continue
        row_btns = [b for b in (_from_tag(*bm) for bm in _BTN_RE.findall(m.group(2))) if b]
        if row_btns:
            groups.append(row_btns)
    return {"inline_keyboard": groups} if groups else None
