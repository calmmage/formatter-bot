"""Plaintext renderer — formatting stripped, media mentioned (or dropped)."""

from app.models import CapturedDoc
from app.renderers.util import group_by_sender, media_label


def render_plaintext(doc: CapturedDoc, drop_media: bool = False) -> str:
    entries = []
    for b in doc.blocks:
        chunk: list[str] = []
        if b.text_plain and b.text_plain.strip():
            chunk.append(b.text_plain.strip())
        if not drop_media:
            for item in b.media:
                chunk.append(f"[{media_label(item)}]")
        entries.append((b, chunk))

    parts = []
    for sender, lines in group_by_sender(entries):
        parts.append(f"{sender}:\n" + "\n".join(lines) if sender else "\n".join(lines))
    return "\n\n".join(parts)
