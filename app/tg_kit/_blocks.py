"""HTML normalization, block splitting, auto-folding, and plain-text extraction for tg-kit."""
from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser

from . import icons, themes

FOLD_LIMIT = 600
FOLD_LABEL = "Подробнее"

ICON_RE = re.compile(r"\{([a-z][a-z0-9_]*)\}")   # tier1–tier4 have digits
TG_EMOJI_RE = re.compile(r"<tg-emoji\b[^>]*>.*?</tg-emoji>", re.S)
RAW_RE = re.compile(r"(<(code|pre)\b[^>]*>.*?</\2>)", re.S)
NEW_FORMAT_RE = re.compile(r"<(h[1-6]|p|ul|ol|details|table|hr|footer)\b", re.I)
HEADING_RE = re.compile(r"<h[1-6]\b[^>]*>(.*?)</h[1-6]>", re.I | re.S)
HEAD_BLOCK_RE = re.compile(r"^(?:<h[1-6]\b|<p><b>(?:(?!</b>).)*</b></p>$)", re.S)
BLOCK_SPLIT_RE = re.compile(r"(<blockquote(?: expandable)?>.*?</blockquote>|<pre\b[^>]*>.*?</pre>)", re.S)
BULLET_RE = re.compile(r"^[•\-–]\s+")
VOID = {"br", "hr", "img", "input", "tg-map"}
BLOCK_END = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "tr", "summary", "blockquote", "pre", "footer", "details", "ul", "ol", "table", "div", "hr", "br"}


def _outside_raw(text: str, fn) -> str:
    parts = RAW_RE.split(text)
    out, i = [], 0
    while i < len(parts):
        out.append(fn(parts[i]))
        if i + 1 < len(parts):
            out.append(parts[i + 1])
        i += 3
    return "".join(out)


def icons_on(html_text: str, *, theme: str | themes.BotTheme | None = None) -> str:
    """Replace `{name}` placeholders outside `<code>`/`<pre>` with `<tg-emoji>`."""
    return _outside_raw(html_text, lambda s: ICON_RE.sub(lambda m: icons.tag(m.group(1), theme=theme), s))


def icons_off(html_text: str) -> str:
    """Strip `{name}` placeholders and `<tg-emoji>` tags outside code blocks."""
    def off(chunk: str) -> str:
        chunk = TG_EMOJI_RE.sub("{x}", chunk)
        return re.sub(r"\{[a-z][a-z0-9_]*\} ?", "", chunk)

    return _outside_raw(html_text, off)


def sans_headings(html_text: str) -> str:
    """Rewrite serif `<h1>`–`<h6>` tags into bold `<p><b>...</b></p>` paragraphs."""
    return HEADING_RE.sub(lambda m: f"<p><b>{re.sub(r'</?b>', '', m[1])}</b></p>", html_text)


def _normalize_plain_part(part: str, is_first: bool) -> list[str]:
    out: list[str] = []
    items: list[str] = []
    for raw in part.splitlines():
        line = raw.strip()
        if not line:
            continue
        if BULLET_RE.match(line):
            items.append(BULLET_RE.sub("", line))
            is_first = False
            continue
        if items:
            out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            items = []
        bold = re.match(r"^<b>(.*)</b>\s*$", line, re.S) if is_first else None
        inner = bold.group(1) if bold and "<b>" not in bold.group(1) else None
        out.append(f"<p><b>{inner}</b></p>" if inner is not None else f"<p>{line}</p>")
        is_first = False
    if items:
        out.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
    return out


def normalize(text: str) -> str:
    """Upgrade legacy HTML/bullet messages into tg-kit HTML blocks."""
    text = sans_headings((text or "").strip())
    if not text or NEW_FORMAT_RE.search(text):
        return text
    out: list[str] = []
    first = True
    for part in BLOCK_SPLIT_RE.split(text):
        if not part.strip():
            continue
        quote_m = re.match(r"^<blockquote( expandable)?>(.*)</blockquote>$", part.strip(), re.S)
        if quote_m:
            lines = [ln.strip() for ln in quote_m.group(2).strip().splitlines() if ln.strip()]
            if quote_m.group(1):
                out.append(f"<details><summary>{FOLD_LABEL}</summary>" + "".join(f"<p>{ln}</p>" for ln in lines) + "</details>")
            else:
                out.append("<blockquote>" + "<br>".join(lines) + "</blockquote>")
        elif part.lstrip().startswith("<pre"):
            out.append(part.strip())
        else:
            out.extend(_normalize_plain_part(part, first))
        first = False
    return "".join(out)


class _Blocks(HTMLParser):
    def __init__(self, html_text: str):
        super().__init__(convert_charrefs=False)
        self.src, self.blocks, self.start, self.ok = html_text, [], None, True
        self.stack: list[str] = []
        self.line_at = [0, *(m.end() for m in re.finditer("\n", html_text))]

    def _pos(self) -> int:
        ln, col = self.getpos()
        return self.line_at[ln - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if not self.stack:
                self.blocks.append((tag, self._pos(), self._pos() + len(self.get_starttag_text() or "")))
            return
        if not self.stack:
            self.start = self._pos()
        self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if not self.stack:
            self.blocks.append((tag, self._pos(), self._pos() + len(self.get_starttag_text() or "")))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.ok = False
            return
        self.stack.pop()
        if not self.stack and self.start is not None:
            self.blocks.append((tag, self.start, self.src.find(">", self._pos()) + 1))

    def handle_data(self, data):
        if not self.stack and data.strip():
            pos = self._pos()
            self.blocks.append(("#text", pos, pos + len(data)))


def split_blocks(html_text: str) -> list[tuple[str, str]] | None:
    """Return top-level `[(tag, slice)]` or None on unbalanced HTML."""
    parser = _Blocks(html_text)
    parser.feed(html_text)
    parser.close()
    if not parser.ok or parser.stack:
        return None
    return [(tag, html_text[a:b]) for tag, a, b in parser.blocks]


def text_len(chunk: str) -> int:
    """Visible length of one HTML fragment excluding tags and icons."""
    return len(_html.unescape(re.sub(r"<[^>]+>", "", icons_off(chunk))))


def visible_len(html_text: str) -> int:
    """Visible character count excluding `<details>` content."""
    blocks = split_blocks(html_text)
    if blocks is None:
        return text_len(html_text)
    return sum(text_len(chunk) for tag, chunk in blocks if tag != "details")


def _split_list(chunk: str, room: int) -> tuple[str, str] | None:
    match = re.match(r'^<(ul|ol)(?:\s+start="(\d+)")?>(.*)</\1>$', chunk, re.S)
    if not match or re.search(r"<(ul|ol)\b", match.group(3)):
        return None
    items = re.findall(r"<li\b[^>]*>.*?</li>", match.group(3), re.S)
    keep, used = [], 0
    for item in items:
        item_len = text_len(item)
        if keep and used + item_len > room:
            break
        keep.append(item)
        used += item_len
    if not keep or len(keep) == len(items):
        return None
    tag, first = match.group(1), int(match.group(2) or 1)
    opening = f'<ol start="{first}">' if match.group(2) else f"<{tag}>"
    rest = f'<ol start="{first + len(keep)}">' if tag == "ol" else f"<{tag}>"
    return f"{opening}{''.join(keep)}</{tag}>", f"{rest}{''.join(items[len(keep):])}</{tag}>"


def _is_question(chunk: str) -> bool:
    if not HEAD_BLOCK_RE.match(chunk):
        return False
    if "{question}" in chunk or icons.ICONS["question"][0] in chunk:
        return True
    return any(t.badge_icons.get("question", ("",))[0] in chunk for t in themes.THEMES.values() if "question" in t.badge_icons)


def _partition_blocks(blocks: list[tuple[str, str]], room: int) -> tuple[list[str], list[str], list[str]]:
    head, hidden, kept_details, used, overflow = [], [], [], 0, False
    for tag, chunk in blocks:
        if tag == "details":
            kept_details.append(chunk)
            continue
        size = text_len(chunk)
        wrapped = chunk if tag != "#text" else f"<p>{chunk.strip()}</p>"
        if overflow:
            hidden.append(wrapped)
        elif used + size <= room or not head:
            if used + size > room and tag in ("ul", "ol") and (parts := _split_list(chunk, max(room - used, 1))):
                head.append(parts[0])
                hidden.append(parts[1])
                overflow = True
            else:
                head.append(chunk)
                used += size
        elif tag in ("ul", "ol") and room - used > 0 and (parts := _split_list(chunk, room - used)):
            head.append(parts[0])
            hidden.append(parts[1])
            overflow = True
        else:
            overflow = True
            hidden.append(wrapped)
    return head, hidden, kept_details


def fold(html_text: str, limit: int = FOLD_LIMIT) -> str:
    """Move overflow beyond `limit` visible characters into `<details>`, keeping question & footer visible."""
    blocks = split_blocks(html_text)
    if not blocks or (len(blocks) == 1 and blocks[0][0] not in ("ul", "ol")):
        return html_text
    if sum(text_len(c) for t, c in blocks if t != "details") <= limit:
        return html_text
    tail: list[tuple[str, str]] = []
    while blocks and (blocks[-1][0] in ("footer", "tg-button-row") or (blocks[-1][0] == "p" and "<tg-button" in blocks[-1][1])):
        tail.insert(0, blocks.pop())
    q_idx = next((i for i in range(len(blocks) - 1, -1, -1) if _is_question(blocks[i][1])), None)
    if q_idx is not None and q_idx > 0:
        tail = blocks[q_idx:] + tail
        blocks = blocks[:q_idx]
    tail_len = sum(text_len(c) for t, c in tail if t not in ("details", "tg-button-row") and "<tg-button" not in c)
    room = limit - tail_len
    head, hidden, kept_details = _partition_blocks(blocks, room)
    if not hidden:
        return html_text
    if len(head) > 1 and HEAD_BLOCK_RE.match(head[-1]):
        hidden.insert(0, head.pop())
    box = f"<details><summary>{FOLD_LABEL}</summary>{''.join(hidden)}</details>"
    return "".join(head) + box + "".join(kept_details) + "".join(c for _, c in tail)


def squeeze(html_text: str) -> str:
    """Remove inter-tag newlines outside `<pre>` so Telegram does not render blank lines."""
    parts = re.split(r"(<pre\b[^>]*>.*?</pre>)", html_text, flags=re.S)
    return "".join(p if p.startswith("<pre") else re.sub(r">\s*\n\s*", ">", re.sub(r"\s*\n\s*<", "<", p)) for p in parts).strip()


class _Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.td = 0

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.out.append("• ")
        elif tag in ("td", "th"):
            if self.td:
                self.out.append(" | ")
            self.td += 1
        elif tag == "tr":
            self.td = 0
        elif tag in ("br", "hr"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in BLOCK_END:
            self.out.append("\n")

    def handle_data(self, data):
        self.out.append(data)


def plain(html_text: str) -> str:
    """Convert tg-kit HTML to clean plain text."""
    parser = _Plain()
    parser.feed(icons_off(html_text or ""))
    parser.close()
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in "".join(parser.out).splitlines()]
    return "\n".join(ln for ln in lines if ln)
