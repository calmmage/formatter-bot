"""Build the text of the 'post' format.

Sender labels are bold, consecutive messages from one sender share a label. A title header is
added only when the user asked for one (🏷 Title → `title_override`): an automatic header just
repeated the first line and ate the 1024-char caption budget.

Lengths are measured the way Telegram counts them: visible text (tags stripped) in UTF-16 units.
"""

import html as _html
import re

from app.models import Block, CapturedDoc
from app.renderers.util import html_to_text

# (starts_new_sender_group, html)
Unit = tuple[bool, str]


def tg_len(text: str) -> int:
    """Length as Telegram counts it (UTF-16 code units)."""
    return len(text.encode("utf-16-le")) // 2


_TAG = re.compile(r"<[^>]+>")


def visible_len(html_text: str) -> int:
    """Caption/message length Telegram sees: tags dropped, link text kept, URLs not counted."""
    return tg_len(_html.unescape(_TAG.sub("", html_text or "")))


def _sender(block: Block) -> str | None:
    return block.sender.strip() if block.sender and block.sender.strip() else None


def text_units(blocks: list[Block], prev_sender: object = object()) -> list[Unit]:
    """One unit per text-bearing block; a new sender group carries its bold label."""
    units: list[Unit] = []
    prev = prev_sender
    for b in blocks:
        text = (b.text_html or _html.escape(b.text_plain or "")).strip()
        if not text:
            continue
        sender = _sender(b)
        if sender != prev:
            label = f"<b>{_html.escape(sender)}</b>:\n" if sender else ""
            units.append((True, label + text))
            prev = sender
        else:
            units.append((False, text))
    return units


def join_units(units: list[Unit]) -> str:
    out = ""
    for i, (new_group, html_text) in enumerate(units):
        if i:
            out += "\n\n" if new_group else "\n"
        out += html_text
    return out


def pack_units(units: list[Unit], limit: int) -> list[str]:
    """Pack units up to `limit` visible UTF-16 code units, preferring message boundaries.

    A single message longer than the limit is cut as plain text (its tags could not survive a
    cut), escaped so it still renders under HTML parse mode.
    """
    chunks: list[str] = []
    cur: list[Unit] = []
    for unit in units:
        trial = join_units([*cur, unit])
        if visible_len(trial) <= limit:
            cur.append(unit)
            continue
        if cur:
            chunks.append(join_units(cur))
            cur = []
        if visible_len(unit[1]) <= limit:
            cur = [unit]
            continue
        plain = html_to_text(unit[1])
        while plain:
            encoded = plain[:limit].encode("utf-16-le")
            # A partial surrogate pair is omitted here and picked up in the next chunk.
            piece = encoded[: limit * 2].decode("utf-16-le", errors="ignore")
            if not piece:
                raise ValueError("Chunk limit is too small for the next character")
            cut = piece.rfind("\n") if len(plain) > len(piece) else -1
            if cut > 0 and tg_len(piece[:cut]) > limit // 2:
                piece = piece[:cut]
            chunks.append(_html.escape(piece))
            plain = plain[len(piece) :].lstrip("\n")
    if cur:
        chunks.append(join_units(cur))
    return chunks


def title_header(doc: CapturedDoc) -> str | None:
    return f"<b>{_html.escape(doc.title_override)}</b>" if doc.title_override else None


def post_caption_html(doc: CapturedDoc) -> str:
    """Whole post body as HTML (title only if the user asked for one)."""
    body = join_units(text_units(doc.blocks))
    header = title_header(doc)
    if header:
        return f"{header}\n\n{body}".strip() if body else header
    return body


def post_plaintext(doc: CapturedDoc) -> str:
    """Whole post body as plain text."""
    return html_to_text(post_caption_html(doc))
