"""✂️ Fit into one post: shorten the captured text so it fits under the photos (1024 chars).

Sasha shortened his post by hand to fit, and the readers noticed what got lost: the link and
the fact that it was free. So the model is told to keep every link, name, number, date, price
and free/paid fact, and only cut filler. Hidden links (text links) are shown to the model as
[text](url) so they survive.
"""

import html as _html
import os
import re
from typing import List

from botspot.components.new.llm_provider import aquery_llm_text

from app.models import CapturedDoc
from app.renderers.post import visible_len
from app.renderers.util import html_to_markdown

COMPRESS_MODEL = "gpt-4.1-mini"
COMPRESS_MODEL_ENV = "FORMATTER_BOT_COMPRESS_MODEL"
TARGET = 900  # leaves room under Telegram's 1024
HARD_LIMIT = 1024

_MD_LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")


def _senders(doc: CapturedDoc) -> List[str]:
    seen: List[str] = []
    for b in doc.blocks:
        s = (b.sender or "").strip()
        if s and s not in seen:
            seen.append(s)
    return seen


def source_text(doc: CapturedDoc) -> str:
    """The conversation as the model sees it: 'Name: text' lines, links as [text](url)."""
    lines: List[str] = []
    prev = object()
    for b in doc.blocks:
        text = html_to_markdown(b.text_html) if b.text_html else (b.text_plain or "")
        text = text.strip()
        if not text:
            continue
        sender = (b.sender or "").strip() or None
        if sender != prev and sender:
            lines.append(f"\n{sender}: {text}")
        else:
            lines.append(text)
        prev = sender
    return "\n".join(lines).strip()


def to_html(text: str, senders: List[str]) -> str:
    """Model output → Telegram HTML: escaped, [text](url) → links, sender names bold."""
    out = _html.escape(text.strip(), quote=False)
    out = _MD_LINK.sub(lambda m: f'<a href="{m.group(2).replace(chr(34), "%22")}">{m.group(1)}</a>', out)
    for name in sorted(senders, key=len, reverse=True):
        esc = re.escape(_html.escape(name, quote=False))
        out = re.sub(rf"(?m)^{esc}:", f"<b>{_html.escape(name, quote=False)}</b>:", out)
    return out


def hard_fit(html_text: str, limit: int = HARD_LIMIT) -> str:
    """Last resort: drop whole trailing lines until it fits, then mark the cut."""
    lines = html_text.split("\n")
    while lines and visible_len("\n".join(lines) + " …") > limit:
        lines.pop()
    return ("\n".join(lines) + " …") if lines else html_text[: limit - 1] + "…"


def _prompt(source: str, n_senders: int, limit: int) -> str:
    who = (
        "Keep the 'Name:' prefix at the start of each speaker's lines."
        if n_senders > 1
        else "One speaker: write it as their text, no name prefix."
    )
    return (
        f"Shorten this Telegram conversation to at most {limit} characters so it fits as one "
        "photo caption.\n"
        "Rules:\n"
        "- Same language as the source. Same voice; do not add facts, opinions or emoji.\n"
        "- Keep EVERY link exactly, written as [text](url) or a bare URL.\n"
        "- Keep names, numbers, dates, deadlines, prices, and whether something is free or paid.\n"
        "- Cut repetition, filler and explanations the reader can live without.\n"
        f"- {who}\n"
        "- Return only the shortened text.\n\n"
        f"---\n{source}\n---"
    )


async def compress_post(doc: CapturedDoc) -> str:
    """Shortened post body as Telegram HTML, guaranteed ≤ 1024 visible chars."""
    source = source_text(doc)
    senders = _senders(doc)
    model = os.getenv(COMPRESS_MODEL_ENV, COMPRESS_MODEL)
    limit = TARGET
    html_text = ""
    for _ in range(2):
        text = await aquery_llm_text(
            _prompt(source, len(senders), limit),
            system_message="You shorten chat excerpts faithfully. You never drop links or key facts.",
            model=model,
            max_tokens=900,
        )
        html_text = to_html(text or "", senders)
        if html_text and visible_len(html_text) <= HARD_LIMIT:
            return html_text
        limit = int(limit * 0.75)
    return hard_fit(html_text)
