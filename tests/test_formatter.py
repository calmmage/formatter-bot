"""Capture + renderer tests. Run with the project venv (needs botspot + pydantic)."""

import asyncio
import datetime
from types import SimpleNamespace

from app.capture import capture_batch
from app.models import Block, CapturedDoc, MediaItem, MediaKind
from app.renderers import render_html, render_markdown, render_plaintext
from app.renderers.util import html_to_markdown, html_to_text


def _fake_msg(mid, text, html=None):
    return SimpleNamespace(
        message_id=mid,
        date=datetime.datetime(2026, 1, 1, 9, 30),
        text=text,
        caption=None,
        html_text=html or text,
        from_user=SimpleNamespace(id=1, full_name="Alice"),
        forward_origin=None,
        photo=None,
        document=None,
        video=None,
        audio=None,
        voice=None,
        video_note=None,
    )


def test_capture_builds_ordered_blocks():
    doc = capture_batch([_fake_msg(1, "hello"), _fake_msg(2, "world")])
    assert isinstance(doc, CapturedDoc)
    assert [b.text_plain for b in doc.blocks] == ["hello", "world"]
    assert doc.user_id == 1
    assert doc.title == "hello"


def test_html_to_markdown_converts_entities():
    md = html_to_markdown('a <b>bold</b> <i>it</i> <a href="http://x.com">link</a> <code>c</code>')
    assert "**bold**" in md and "*it*" in md and "[link](http://x.com)" in md and "`c`" in md


def test_html_to_text_strips_tags():
    assert html_to_text("<b>hi</b> there") == "hi there"


def _doc_with_media():
    base = datetime.datetime(2026, 1, 1, 9, 30)
    return CapturedDoc(
        user_id=1,
        created_at=base,
        blocks=[
            Block(message_id=1, ts=base, sender="Alice", text_html="hi", text_plain="hi"),
            Block(
                message_id=2,
                ts=base,
                sender="Alice",
                media=[MediaItem(kind=MediaKind.document, file_id="D1", file_name="a.pdf")],
            ),
        ],
    )


def test_plaintext_media_mention_vs_drop():
    doc = _doc_with_media()
    assert "a.pdf" in render_plaintext(doc)
    assert "a.pdf" not in render_plaintext(doc, drop_media=True)


def test_markdown_includes_media_reference_and_title():
    out = render_markdown(_doc_with_media())
    assert out.startswith("# ")
    assert "a.pdf" in out


# --- title override / display_title ---


def test_display_title_prefers_override():
    doc = _doc_with_media()
    assert doc.display_title == doc.title  # heuristic before generation
    doc.title_override = "A Snappy Headline"
    assert doc.display_title == "A Snappy Headline"
    assert render_markdown(doc).startswith("# A Snappy Headline")


def test_text_excerpt_joins_blocks():
    base = datetime.datetime(2026, 1, 1, 9, 30)
    doc = CapturedDoc(
        user_id=1,
        created_at=base,
        blocks=[
            Block(message_id=1, ts=base, text_plain="first"),
            Block(message_id=2, ts=base, text_plain="second"),
        ],
    )
    assert doc.text_excerpt == "first\n\nsecond"


# --- post text builder ---


def test_post_caption_html_leads_with_bold_title():
    from app.renderers.post import post_caption_html, post_plaintext

    doc = _doc_with_media()
    doc.title_override = "My Title"
    html = post_caption_html(doc)
    assert html.startswith("<b>My Title</b>")
    assert "hi" in html
    assert post_plaintext(doc).startswith("My Title")


def test_post_text_groups_consecutive_blocks_by_sender():
    from app.renderers.post import post_caption_html, post_plaintext

    base = datetime.datetime(2026, 1, 1, 9, 30)
    doc = CapturedDoc(
        user_id=1,
        created_at=base,
        title_override="My Title",
        blocks=[
            Block(message_id=1, ts=base, sender="Alice", text_html="first", text_plain="first"),
            Block(message_id=2, ts=base, sender="Alice", text_html="second", text_plain="second"),
            Block(message_id=3, ts=base, sender="Bob", text_html="third", text_plain="third"),
        ],
    )

    assert post_plaintext(doc) == "My Title\n\nAlice:\nfirst\nsecond\n\nBob:\nthird"
    assert post_caption_html(doc) == "<b>My Title</b>\n\n<b>Alice</b>:\nfirst\nsecond\n\n<b>Bob</b>:\nthird"


def test_plaintext_groups_consecutive_blocks_by_sender():
    base = datetime.datetime(2026, 1, 1, 9, 30)
    doc = CapturedDoc(
        user_id=1,
        created_at=base,
        blocks=[
            Block(message_id=1, ts=base, sender="Alice", text_plain="first"),
            Block(message_id=2, ts=base, sender="Alice", text_plain="second"),
            Block(message_id=3, ts=base, sender="Bob", text_plain="third"),
        ],
    )

    assert render_plaintext(doc) == "Alice:\nfirst\nsecond\n\nBob:\nthird"


def test_file_exports_group_consecutive_visible_blocks_by_sender():
    base = datetime.datetime(2026, 1, 1, 9, 30)
    messages = [
        (" Alice ", "first"),
        ("Bob", None),
        ("Alice", "second"),
        (" ", "third"),
        (None, "fourth"),
        ("Alice", "last"),
    ]
    doc = CapturedDoc(
        user_id=1,
        created_at=base,
        title_override="Capture",
        blocks=[
            Block(message_id=i, ts=base, sender=sender, text_plain=text, text_html=text)
            for i, (sender, text) in enumerate(messages, start=1)
        ],
    )

    assert render_plaintext(doc) == "Alice:\nfirst\nsecond\n\nthird\nfourth\n\nAlice:\nlast"
    assert render_markdown(doc) == "# Capture\n\n**Alice:**\nfirst\nsecond\n\nthird\nfourth\n\n**Alice:**\nlast\n"
    html = asyncio.run(render_html(doc))
    assert [line for line in html.splitlines() if line.startswith('<div class="block">')] == [
        '<div class="block"><div class="meta">Alice:</div><div>first</div><div>second</div></div>',
        '<div class="block"><div>third</div><div>fourth</div></div>',
        '<div class="block"><div class="meta">Alice:</div><div>last</div></div>',
    ]


def test_title_generation_uses_cheap_model(monkeypatch):
    from app import titler

    captured = {}

    async def fake_query(prompt, **kwargs):
        captured["prompt"] = prompt
        captured.update(kwargs)
        return "Generated Title"

    monkeypatch.setattr(titler, "aquery_llm_text", fake_query)

    title = asyncio.run(titler.generate_title(_doc_with_media(), "concise"))

    assert title == "Generated Title"
    assert captured["model"] == titler.TITLE_MODEL


def test_ensure_title_sets_generated_title(monkeypatch):
    from app import titler

    async def fake_generate_title(doc, style):
        return "Generated Title"

    doc = _doc_with_media()
    monkeypatch.setattr(titler, "generate_title", fake_generate_title)

    asyncio.run(titler.ensure_title(doc))

    # files / Telegraph use it; the Telegram post does not (it ate the caption budget)
    assert doc.auto_title == "Generated Title"
    assert doc.title_override is None
    assert doc.display_title == "Generated Title"


# --- post media partitioning ---


# --- telegraph image host seam ---
