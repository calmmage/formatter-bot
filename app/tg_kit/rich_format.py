"""Unified rich message preparation and 5-step resilient Telegram delivery."""
from __future__ import annotations

import html as _html
import re
import uuid

from . import icons, no_emoji, themes
from ._blocks import FOLD_LIMIT, fold, icons_off, icons_on, normalize, plain, squeeze, visible_len
from .heading_icons import ensure_heading_icons
from .standard_html import rich_to_standard_html

NO_RETRY_RE = re.compile(
    r"chat not found|bot was blocked|not modified|message to edit not found|deactivated|kicked|Too Many Requests|network",
    re.I,
)
PLAIN_CUT = 3900
SENTENCE_RE = re.compile(r"(?<=[.!?…])\s+(?=[А-ЯЁA-Z«\d])")
INLINE_NUM_RE = re.compile(r"(?:^|(?<=\s))(\d{1,2})[).]\s+")
BULLET_RE = re.compile(r"^[•\-–]\s+")
LONG_PARAGRAPH = 240

__all__ = [
    "FOLD_LIMIT",
    "deliver",
    "deliver_guest",
    "deliver_private",
    "draft",
    "fold",
    "icons",
    "icons_off",
    "icons_on",
    "keyboard_html",
    "normalize",
    "plain",
    "prepare",
    "prose",
    "visible_len",
]


def _paragraphs(line: str) -> list[str]:
    if len(line) <= LONG_PARAGRAPH:
        return [f"<p>{line}</p>"] if line else []
    out, cur = [], ""
    for sent in SENTENCE_RE.split(line):
        if cur and len(cur) + len(sent) > LONG_PARAGRAPH:
            out.append(f"<p>{cur}</p>")
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    return out + ([f"<p>{cur}</p>"] if cur else [])


def _inline_list(line: str) -> list[str] | None:
    nums = [m for m in INLINE_NUM_RE.finditer(line)]
    seq = [m for i, m in enumerate(nums) if int(m.group(1)) == i + 1]
    if len(seq) < 2 or len(seq) != len(nums):
        return None
    items = [line[m.end() : seq[i + 1].start()].strip() for i, m in enumerate(seq[:-1])]
    last = SENTENCE_RE.split(line[seq[-1].end() :].strip(), maxsplit=1)
    items.append(last[0])
    tail = last[1] if len(last) > 1 else ""
    return [
        *_paragraphs(line[: seq[0].start()].strip()),
        "<ol>" + "".join(f"<li>{x}</li>" for x in items) + "</ol>",
        *_paragraphs(tail),
    ]


def prose(text: str) -> str:
    """Convert plain prose with bullets into structured tg-kit HTML."""
    text = (text or "").strip()
    if re.search(r"<(h[1-6]|p|ul|ol|details|table|hr|footer)\b", text, re.I):
        return text
    out, bullets, numbered = [], [], []

    def flush() -> None:
        if bullets:
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in bullets) + "</ul>")
            bullets.clear()
        if numbered:
            out.append("<ol>" + "".join(f"<li>{x}</li>" for x in numbered) + "</ol>")
            numbered.clear()

    for raw in _html.escape(text, quote=False).splitlines():
        line = raw.strip()
        if BULLET_RE.match(line):
            numbered and flush()
            bullets.append(BULLET_RE.sub("", line))
        elif (m := re.match(r"^\d{1,2}[).]\s+", line)) and not _inline_list(line):
            bullets and flush()
            numbered.append(line[m.end() :])
        else:
            flush()
            out.extend(_inline_list(line) or _paragraphs(line))
    flush()
    return "".join(out)


def prepare(text: str, limit: int = FOLD_LIMIT, *, auto_icons: bool | str = "first") -> str:
    """Normalize, attach semantic heading icons (`'first'` default, `True`, or `False`), and auto-fold overflow."""
    normalized = squeeze(normalize(text))
    if normalized and auto_icons:
        normalized = ensure_heading_icons(normalized, first_only=(auto_icons == "first"))
    return fold(normalized, limit)


def _button_html(button: dict) -> str | None:
    btn = no_emoji.button_dict(button)
    esc = lambda s: _html.escape(str(s), quote=True)  # noqa: E731
    if "callback_data" in btn:
        kind = f'type="callback_data" data="{esc(btn["callback_data"])}"'
    elif "url" in btn:
        kind = f'type="url" url="{esc(btn["url"])}"'
    elif isinstance(btn.get("copy_text"), dict):
        kind = f'type="copy_text" text="{esc(btn["copy_text"].get("text", ""))}"'
    else:
        return None
    style = f' style="{esc(btn["style"])}"' if btn.get("style") else ""
    icon_id = btn.get("icon_custom_emoji_id")
    mark = f'<tg-emoji emoji-id="{esc(icon_id)}">{themes.icon_fallback(icon_id)}</tg-emoji> ' if icon_id else ""
    return f"<tg-button {kind}{style}>{mark}{_html.escape(btn.get('text') or '')}</tg-button>"


def keyboard_html(markup: dict | None) -> str | None:
    """Convert Bot API `inline_keyboard` dict into `<tg-button-row>` rich HTML, or None if unsupported."""
    rows = (markup or {}).get("inline_keyboard") or []
    out = []
    for row in rows:
        btns = [_button_html(b) for b in row if isinstance(b, dict)]
        if None in btns:
            return None
        if btns:
            out.append('<tg-button-row align="left">' + "".join(btns) + "</tg-button-row>")
    return "".join(out) or None


def _chunks(text: str, size: int = PLAIN_CUT) -> list[str]:
    out = []
    while text:
        cut = text.rfind("\n", 0, size) if len(text) > size else len(text)
        cut = cut if cut > 0 else size
        out.append(text[:cut])
        text = text[cut:].lstrip()
    return out


def _base_payload(
    chat_id: int | None,
    reply_to: int | None,
    markup: dict | None,
    thread: int | None,
    silent: bool,
    message_id: int | None,
    extra: dict | None = None,
) -> dict:
    base: dict = {} if chat_id is None else {"chat_id": chat_id}
    if extra:
        base.update(extra)
    if message_id:
        base["message_id"] = message_id
    else:
        if silent:
            base["disable_notification"] = True
        if thread:
            base["message_thread_id"] = thread
        if reply_to:
            base["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
    if markup:
        base["reply_markup"] = markup
    return base


def _try_rich_variants(safe_api, method: str, base: dict, rich_with_icons: str, log) -> dict | None:
    rich_bare = icons_off(rich_with_icons)
    variants = [rich_with_icons] + ([rich_bare] if rich_bare != rich_with_icons else [])
    for variant in variants:
        res = safe_api(method, {**base, "rich_message": {"html": variant}})
        if res.get("ok") or NO_RETRY_RE.search(str(res.get("description") or "")):
            return res
        if log:
            log.warning("format_fallback_rich chat=%s: %s", base.get("chat_id"), str(res.get("description"))[:200])
    return None


def _try_standard_html(safe_api, base: dict, message_id: int | None, rich_with_icons: str, log) -> dict | None:
    std_icons = rich_to_standard_html(rich_with_icons)
    std_bare = rich_to_standard_html(icons_off(rich_with_icons))
    variants = [std_icons] + ([std_bare] if std_bare != std_icons else [])
    method = "editMessageText" if message_id else "sendMessage"
    for variant in variants:
        if len(variant) > PLAIN_CUT:
            continue
        payload = {**base, "text": variant, "parse_mode": "HTML", "link_preview_options": {"is_disabled": True}}
        res = safe_api(method, payload)
        if res.get("ok") or NO_RETRY_RE.search(str(res.get("description") or "")):
            return res
        if log:
            log.warning("format_fallback_html chat=%s: %s", base.get("chat_id"), str(res.get("description"))[:200])
    return None


def deliver(
    api,
    chat_id: int | None,
    text: str,
    reply_to: int | None = None,
    markup: dict | None = None,
    thread: int | None = None,
    silent: bool = False,
    message_id: int | None = None,
    log=None,
    limit: int = FOLD_LIMIT,
    auto_icons: bool | str = "first",
    extra: dict | None = None,
    buttons_inside: bool = False,
    theme: str | themes.BotTheme | None = None,
    bot_id: int | str | None = None,
) -> dict:
    """Deliver message via 5-step fallback: rich(icons) -> rich(bare) -> HTML(icons) -> HTML(bare) -> plain."""
    html_text = prepare(text, limit, auto_icons=auto_icons)
    if not html_text:
        return {"ok": False, "description": "empty message"}
    bot_theme = themes.resolve_theme(theme, bot_id=bot_id, api=api)
    themed_markup = themes.apply_theme_markup(markup, bot_theme) if markup else None

    def safe_api(method: str, payload: dict) -> dict:
        try:
            return api(method, payload)
        except OSError as exc:
            return {"ok": False, "description": f"network: {exc}"}

    kb = keyboard_html(themed_markup) if themed_markup and buttons_inside else None
    base = _base_payload(chat_id, reply_to, None if kb else themed_markup, thread, silent, message_id, extra)
    fallback_base = {**base, "reply_markup": themed_markup} if kb else base
    themed_body = themes.apply_theme_html(icons_on(html_text, theme=bot_theme), bot_theme)
    if not themed_markup:
        from .buttons import extract  # lazy: buttons imports rich_format

        if inside := extract(themed_body):
            fallback_base = {**base, "reply_markup": inside}
    rich_icons = themed_body + (kb or "")
    if (res := _try_rich_variants(safe_api, "editMessageText" if message_id else "sendRichMessage", base, rich_icons, log)) is not None:
        return res
    if (res := _try_standard_html(safe_api, fallback_base, message_id, themed_body, log)) is not None:
        return res

    first = None
    parts = _chunks(plain(html_text))
    for idx, part in enumerate(parts):
        payload = {**fallback_base, "text": part}
        if message_id and idx:
            payload.pop("message_id", None)
        if idx < len(parts) - 1:
            payload.pop("reply_markup", None)
        res = safe_api("editMessageText" if message_id and not idx else "sendMessage", payload)
        first = first or res
    return first or {"ok": False, "description": "delivery failed"}


def deliver_guest(
    api,
    query_id: str,
    text: str,
    log=None,
    auto_icons: bool | str = "first",
    theme: str | themes.BotTheme | None = None,
    bot_id: int | str | None = None,
) -> dict:
    """Deliver answerGuestQuery using the same rich-then-plain fallback chain."""
    html_text = prepare(text, auto_icons=auto_icons)
    bot_theme = themes.resolve_theme(theme, bot_id=bot_id, api=api)
    rich_icons = themes.apply_theme_html(icons_on(html_text, theme=bot_theme), bot_theme)
    bare = icons_off(rich_icons)
    variants: list[dict] = [{"rich_message": {"html": rich_icons}}]
    if bare != rich_icons:
        variants.append({"rich_message": {"html": bare}})
    variants.append({"message_text": plain(html_text)[:4000] or "…"})
    res: dict = {"ok": False}
    for content in variants:
        res = api(
            "answerGuestQuery",
            {"guest_query_id": query_id, "result": {"type": "article", "id": uuid.uuid4().hex, "title": "Ответ", "input_message_content": content}},
        )
        if res.get("ok"):
            return res
        if log:
            log.warning("format_fallback_guest: %s", str(res.get("description"))[:200])
    return res


def deliver_private(api, callback_query_id: str, text: str, in_place: bool = False, log=None) -> dict:
    """Deliver ephemeral callback reply visible only to the caller (Bot API 10.4+)."""
    params: dict = {"callback_query_id": callback_query_id}
    if in_place:
        params["replace_callback_query_message"] = True
    return deliver(api, None, text, log=log, auto_icons="first", extra={"ephemeral_message_parameters": params})


def draft(buf: str) -> str:
    """Render partial streaming buffer safely as plain text."""
    trimmed = re.sub(r"<[^<>]*$", "", buf or "")
    trimmed = re.sub(r"\{[a-z_]*$", "", trimmed)
    return plain(trimmed)
