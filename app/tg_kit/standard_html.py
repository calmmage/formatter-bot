"""Downgrade tg-kit rich HTML into valid standard Bot API HTML + lint rich cards."""
from __future__ import annotations

import html as _html
import re

from . import themes

_DETAILS_RE = re.compile(r"<details\b[^>]*>(.*?)</details>", re.S | re.I)
_SUMMARY_RE = re.compile(r"<summary\b[^>]*>(.*?)</summary>", re.S | re.I)
_UL_RE = re.compile(r"<ul\b[^>]*>(.*?)</ul>", re.S | re.I)
_OL_RE = re.compile(r'<ol(?:\s+start=["\']?(\d+)["\']?)?[^>]*>(.*?)</ol>', re.S | re.I)
_LI_RE = re.compile(r"<li\b[^>]*>(.*?)</li>", re.S | re.I)
_FOOTER_RE = re.compile(r"<footer\b[^>]*>(.*?)</footer>", re.S | re.I)
_P_RE = re.compile(r"<p\b[^>]*>(.*?)</p>", re.S | re.I)
_HR_RE = re.compile(r"<hr\b[^>]*/?>", re.I)
_BR_RE = re.compile(r"<br\b[^>]*/?>", re.I)
_BTN_ROW_RE = re.compile(r"<tg-button-row\b[^>]*>.*?</tg-button-row>", re.S | re.I)
_BTN_TAG_RE = re.compile(r"<tg-button\b[^>]*>.*?</tg-button>", re.S | re.I)
_BTN_BLOCK_RE = re.compile(r"<(footer|p)\b[^>]*>(.*?)</\1>", re.S | re.I)
_FIGCAP_RE = re.compile(r"<figcaption\b[^>]*>(.*?)</figcaption>", re.S | re.I)
_FIGURE_RE = re.compile(r"</?figure\b[^>]*>|<tg-document\b[^>]*>(?:</tg-document>)?", re.I)
_H_TAG_RE = re.compile(r"<h[1-6]\b", re.I)
_TG_USER_BTN_RE = re.compile(r"tg://user\?id=", re.I)
_DETAILS_TAG_RE = re.compile(r"<(/?)details\b[^>]*>", re.I)
_BUTTON_RE = re.compile(r"<button\b|<tg-button\b|\"buttons\"", re.I)


def _strip_inner_blocks(body: str) -> str:
    text = _P_RE.sub(lambda m: f"{m.group(1).strip()}\n", body)
    text = _UL_RE.sub(lambda m: _render_ul(m.group(1)), text)
    text = _OL_RE.sub(lambda m: _render_ol(m.group(1), m.group(2)), text)
    text = _BR_RE.sub("\n", text)
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return "\n".join(lines)


def _render_ul(inner: str) -> str:
    items = [_strip_inline_p(m.group(1)) for m in _LI_RE.finditer(inner)]
    return "\n".join(f"• {item}" for item in items if item) + "\n"


def _render_ol(start_str: str | None, inner: str) -> str:
    start = int(start_str) if start_str else 1
    items = [_strip_inline_p(m.group(1)) for m in _LI_RE.finditer(inner)]
    return "\n".join(f"{start + idx}. {item}" for idx, item in enumerate(items) if item) + "\n"


def _strip_inline_p(text: str) -> str:
    return re.sub(r"</?p\b[^>]*>", "", text).strip()


def _convert_details(match: re.Match[str]) -> str:
    body = match.group(1)
    title = "Подробнее"
    sum_match = _SUMMARY_RE.search(body)
    if sum_match:
        title = _strip_inline_p(sum_match.group(1)) or title
        body = _SUMMARY_RE.sub("", body, count=1)
    content = _strip_inner_blocks(body)
    inner = f"<b>{title}</b>\n{content}" if content else f"<b>{title}</b>"
    return f"\n<blockquote expandable>{inner}</blockquote>\n"


def _strip_button_html(text: str) -> str:
    text = _BTN_ROW_RE.sub("", text)
    text = _BTN_BLOCK_RE.sub(
        lambda m: "" if "<tg-button" in m.group(2) and not re.sub(r"[·\s]+", "", _BTN_TAG_RE.sub("", m.group(2))) else m.group(0),
        text,
    )
    return _BTN_TAG_RE.sub("", text)


def rich_to_standard_html(rich_html: str) -> str:
    """Translate tg-kit rich HTML into Bot API standard HTML (`parse_mode=HTML`).

    Preserves `<b>`, `<i>`, `<u>`, `<s>`, `<code>`, `<pre>`, `<a>`, `<tg-emoji>`,
    and translates `<details>`, `<ul>`, `<ol>`, `<p>`, `<footer>`, `<hr>`.
    """
    if not rich_html:
        return ""
    text = _strip_button_html(rich_html)
    text = _FIGCAP_RE.sub(lambda m: f"\n<i>{_strip_inline_p(m.group(1))}</i>\n", text)
    text = _FIGURE_RE.sub("", text)
    text = _DETAILS_RE.sub(_convert_details, text)
    text = _UL_RE.sub(lambda m: "\n" + _render_ul(m.group(1)), text)
    text = _OL_RE.sub(lambda m: "\n" + _render_ol(m.group(1), m.group(2)), text)
    text = _FOOTER_RE.sub(lambda m: f"\n<i>{_strip_inline_p(m.group(1))}</i>\n", text)
    text = _HR_RE.sub("\n———\n", text)
    text = _P_RE.sub(lambda m: f"\n{m.group(1).strip()}\n", text)
    text = _BR_RE.sub("\n", text)
    text = text.replace("\u2800", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def visible_text(html_text: str) -> str:
    """Extract visible text excluding `<details>` content, button rows/links, and HTML tags."""
    without_details = _DETAILS_RE.sub("", html_text or "")
    without_buttons = _strip_button_html(without_details)
    stripped = re.sub(r"<tg-emoji\b[^>]*>.*?</tg-emoji>", "", without_buttons, flags=re.S)
    stripped = re.sub(r"<[^>]+>", "", stripped).replace("\u2800", "")
    return _html.unescape(re.sub(r"\s+", " ", stripped)).strip()


def _has_button_in_details(text: str) -> bool:
    """True when a button sits inside a `<details>` block, at any nesting depth."""
    depth = start = 0
    for tag in _DETAILS_TAG_RE.finditer(text):
        if not tag.group(1):
            if depth == 0:
                start = tag.end()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0 and _BUTTON_RE.search(text, start, tag.start()):
                return True
    return False


_TG_BUTTON_OPEN_RE = re.compile(r"<tg-button(?=\s|>)([^>]*)>(.*?)</tg-button>", re.S | re.I)
_STYLE_ATTR_RE = re.compile(r'\bstyle="(primary|success|danger)"')
_EMOJI_ID_RE = re.compile(r'emoji-id="(\d+)"')


def _has_clashing_button_icon(html_text: str) -> bool:
    for m in _TG_BUTTON_OPEN_RE.finditer(html_text):
        sm = _STYLE_ATTR_RE.search(m.group(1))
        if not sm:
            continue
        em = _EMOJI_ID_RE.search(m.group(2))
        if em and themes.is_clashing_button_icon(em.group(1), sm.group(1)):
            return True
    return False


def lint_rich_html(html_text: str, max_visible: int = 600) -> list[str]:
    """Validate Lev's card rules against prepared rich HTML."""
    issues: list[str] = []
    if not html_text or not html_text.strip():
        return ["empty message"]
    if _H_TAG_RE.search(html_text):
        issues.append("serif h1-h6 heading found; use <p><b>...</b></p>")
    if _has_button_in_details(html_text):
        issues.append("interactive buttons inside <details> are forbidden")
    if _TG_USER_BTN_RE.search(html_text):
        issues.append("tg://user?id= links fail on fresh devices")
    if html_text.count("<details") != html_text.count("</details>"):
        issues.append("unbalanced <details> tags")
    if _has_clashing_button_icon(html_text):
        issues.append("clashing colored icon inside colored <tg-button>")
    vlen = len(visible_text(html_text))
    if vlen > max_visible:
        issues.append(f"visible text {vlen} > {max_visible} chars")
    return issues
