"""Every output must agree on who wrote what: names trimmed, consecutive messages grouped."""

import asyncio
import datetime
import re

from app.compress import source_text
from app.models import Block, CapturedDoc, MediaItem, MediaKind
from app.renderers import render_html, render_markdown, render_plaintext
from app.renderers.post import post_plaintext

BASE = datetime.datetime(2026, 1, 1, 9, 30)


def _doc() -> CapturedDoc:
    rows = [
        (" Alice ", "one"),
        ("Bob", None),  # nothing to show: must not split Alice's run
        ("Alice", "two"),
        ("   ", "anon"),
        (None, "anon too"),
        ("Alice", "three"),
    ]
    blocks = [
        Block(message_id=i, ts=BASE, sender=sender, text_html=text, text_plain=text)
        for i, (sender, text) in enumerate(rows)
    ]
    return CapturedDoc(user_id=1, created_at=BASE, title_override="T", blocks=blocks)


def test_plaintext_groups_by_trimmed_sender():
    assert render_plaintext(_doc()) == "Alice:\none\ntwo\n\nanon\nanon too\n\nAlice:\nthree"


def test_markdown_groups_by_trimmed_sender():
    assert render_markdown(_doc()) == (
        "# T\n\n**Alice:**\none\ntwo\n\nanon\nanon too\n\n**Alice:**\nthree\n"
    )


def test_html_groups_by_trimmed_sender():
    body = asyncio.run(render_html(_doc())).split("</h1>\n", 1)[1]
    assert re.findall(r'<div class="meta">(.*?)</div>', body) == ["Alice:", "Alice:"]
    assert body.count('<div class="block">') == 3


def test_post_and_compress_trim_senders_the_same_way():
    assert post_plaintext(_doc()) == "T\n\nAlice:\none\ntwo\n\nanon\nanon too\n\nAlice:\nthree"
    assert source_text(_doc()) == "Alice: one\ntwo\nanon\nanon too\n\nAlice: three"


def test_dropped_media_does_not_split_a_sender_run():
    photo = MediaItem(kind=MediaKind.photo, file_id="P")
    doc = CapturedDoc(
        user_id=1,
        created_at=BASE,
        blocks=[
            Block(message_id=1, ts=BASE, sender="Alice", text_plain="one"),
            Block(message_id=2, ts=BASE, sender="Bob", media=[photo]),
            Block(message_id=3, ts=BASE, sender="Alice", text_plain="two"),
        ],
    )
    assert render_plaintext(doc, drop_media=True) == "Alice:\none\ntwo"
    assert render_plaintext(doc) == "Alice:\none\n\nBob:\n[📷 photo]\n\nAlice:\ntwo"
