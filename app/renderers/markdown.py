"""Markdown renderer — entities preserved (bold/italic/links/code), media as references."""

from app.models import CapturedDoc
from app.renderers.util import group_by_sender, html_to_markdown, media_label


def render_markdown(doc: CapturedDoc) -> str:
    parts = [f"# {doc.display_title}", ""]
    blocks = (block for block in doc.blocks if block.text_html or block.media)
    for sender, group in group_by_sender(blocks):
        if sender:
            parts.append(f"**{sender}:**")
        for block in group:
            if block.text_html:
                parts.append(html_to_markdown(block.text_html))
            parts.extend(f"_{media_label(item)}_" for item in block.media)
        parts.append("")
    return "\n".join(parts).strip() + "\n"
