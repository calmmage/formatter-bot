"""Markdown renderer — entities preserved (bold/italic/links/code), media as references."""

from app.models import CapturedDoc
from app.renderers.util import group_by_sender, html_to_markdown, media_label


def render_markdown(doc: CapturedDoc) -> str:
    parts = [f"# {doc.display_title}", ""]
    entries = []
    for b in doc.blocks:
        chunk: list[str] = []
        if b.text_html:
            chunk.append(html_to_markdown(b.text_html))
        for item in b.media:
            chunk.append(f"_{media_label(item)}_")
        entries.append((b, chunk))
    for sender, lines in group_by_sender(entries):
        if sender:
            parts.append(f"**{sender}:**")
        parts.extend(lines)
        parts.append("")
    return "\n".join(parts).strip() + "\n"
