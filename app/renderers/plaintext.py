"""Plaintext renderer — formatting stripped, media mentioned (or dropped)."""

from app.models import CapturedDoc
from app.renderers.util import group_by_sender, media_label


def render_plaintext(doc: CapturedDoc, drop_media: bool = False) -> str:
    blocks = (block for block in doc.blocks if block.has_text or (block.media and not drop_media))
    parts = []
    for sender, group in group_by_sender(blocks):
        lines = [f"{sender}:"] if sender else []
        for block in group:
            text = (block.text_plain or "").strip()
            if text:
                lines.append(text)
            if not drop_media:
                lines.extend(f"[{media_label(item)}]" for item in block.media)
        parts.append("\n".join(lines))
    return "\n\n".join(parts)
