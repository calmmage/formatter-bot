"""Re-emit a captured doc as a Telegram post, in the order the messages were written.

Feedback this answers (Sasha, 27 Nov 2026): the bot said the text "didn't fit", put the video
note in the wrong place relative to the text, and sent the photos as a separate message.

Rules:
- Original order. Photos and videos between two "loose" items join one album; video notes,
  voice, audio and files cannot sit in an album, so they go out exactly where they were.
- Text rides on its album as the caption whenever it fits Telegram's 1024 visible chars
  (measured like Telegram does: tags dropped, UTF-16). No automatic title eating that budget.
- No questions. If the text still does not fit, it goes as its own message next to the album,
  in source order, and the caller offers "✂️ Fit into one post" (AI shortening, app/compress.py).
- More than 10 photos → several albums, nothing dropped.

Media is resent by file_id (no re-download).
"""

from dataclasses import dataclass, field
from typing import List, Optional

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InputMediaPhoto, InputMediaVideo
from botspot.utils import get_bot

from app.models import Block, CapturedDoc, MediaItem, MediaKind
from app.renderers.post import (
    join_units,
    pack_units,
    text_units,
    title_header,
    visible_len,
)
from app.renderers.util import html_to_text

MEDIAGROUP_MAX = 10
CAPTION_LIMIT = 1024
MESSAGE_LIMIT = 4096

_ALBUMABLE = {MediaKind.photo, MediaKind.video}
_INPUT = {MediaKind.photo: InputMediaPhoto, MediaKind.video: InputMediaVideo}


@dataclass
class Op:
    """One Telegram message (or one album) of the post."""

    kind: str  # "text" | "media"
    text: Optional[str] = None  # HTML, for kind == "text"
    items: List[MediaItem] = field(default_factory=list)
    caption: Optional[str] = None  # HTML


@dataclass
class PostPlan:
    ops: List[Op]
    overflow: bool = False  # some album text did not fit its caption
    text_len: int = 0  # longest caption that did not fit

    @property
    def n_messages(self) -> int:
        return len(self.ops)


@dataclass
class _Segment:
    blocks: List[Block] = field(default_factory=list)
    media: List[MediaItem] = field(default_factory=list)
    media_first: bool = False


@dataclass
class _Loose:
    item: MediaItem
    block: Optional[Block]  # its caption, if it had one


def _parts(doc: CapturedDoc) -> list:
    parts: list = []
    seg = _Segment()

    def flush():
        nonlocal seg
        if seg.blocks or seg.media:
            parts.append(seg)
        seg = _Segment()

    for b in doc.blocks:
        album = [m for m in b.media if m.kind in _ALBUMABLE]
        loose = [m for m in b.media if m.kind not in _ALBUMABLE]
        if loose:
            flush()
            for i, m in enumerate(loose):
                parts.append(_Loose(m, b if i == 0 and b.has_text else None))
            if album:  # Telegram never mixes these in one message; kept for safety
                seg.media.extend(album)
                seg.media_first = True
            continue
        if album and len(seg.media) + len(album) > MEDIAGROUP_MAX:
            flush()
        if album and not seg.media:
            seg.media_first = not seg.blocks
        if b.has_text:
            seg.blocks.append(b)
        seg.media.extend(album)
    flush()
    return parts


def _text_ops(units) -> List[Op]:
    return [Op("text", text=chunk) for chunk in pack_units(units, MESSAGE_LIMIT)]


def _album_ops(media: List[MediaItem], caption: Optional[str]) -> List[Op]:
    ops = []
    for i in range(0, len(media), MEDIAGROUP_MAX):
        ops.append(Op("media", items=media[i : i + MEDIAGROUP_MAX], caption=caption if i == 0 else None))
    return ops


def plan_post(doc: CapturedDoc) -> PostPlan:
    """Lay the doc out as Telegram messages, source order, fewest messages possible."""
    plan = PostPlan(ops=[])
    header = title_header(doc)
    for part in _parts(doc):
        if isinstance(part, _Loose):
            cap = join_units(text_units([part.block])) if part.block else None
            caption_ok = (
                cap is not None
                and part.item.kind != MediaKind.video_note
                and visible_len(cap) <= CAPTION_LIMIT
            )
            plan.ops.append(Op("media", items=[part.item], caption=cap if caption_ok else None))
            if cap and not caption_ok:
                plan.ops.extend(_text_ops(text_units([part.block])))
            continue

        units = text_units(part.blocks)
        if header:
            units.insert(0, (True, header))
            header = None
        if not part.media:
            plan.ops.extend(_text_ops(units))
            continue
        cap = join_units(units) if units else None
        if cap is None or visible_len(cap) <= CAPTION_LIMIT:
            plan.ops.extend(_album_ops(part.media, cap))
            continue
        plan.overflow = True
        plan.text_len = max(plan.text_len, visible_len(cap))
        albums, texts = _album_ops(part.media, None), _text_ops(units)
        plan.ops.extend(albums + texts if part.media_first else texts + albums)
    return plan


def plan_compact(doc: CapturedDoc, caption_html: str) -> PostPlan:
    """One post: all photos/videos as one album under `caption_html` (already shortened).

    Loose items (video notes, voice, files) keep their side: those written before any text or
    photo go first, the rest after the post.
    """
    media = [m for b in doc.blocks for m in b.media if m.kind in _ALBUMABLE]
    before: List[Op] = []
    after: List[Op] = []
    seen_main = False
    for b in doc.blocks:
        loose = [m for m in b.media if m.kind not in _ALBUMABLE]
        if not loose:
            if b.has_text or b.media:
                seen_main = True
            continue
        target = after if seen_main else before
        target.extend(Op("media", items=[m]) for m in loose)
    if media:
        main = _album_ops(media, caption_html)
    else:
        main = [Op("text", text=caption_html)]
    return PostPlan(ops=before + main + after)


# --- sending ---


async def _send_single(bot, chat_id: int, m: MediaItem, caption: Optional[str], parse_mode):
    kw = dict(caption=caption, parse_mode=parse_mode) if caption else {}
    if m.kind == MediaKind.photo:
        await bot.send_photo(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.video:
        await bot.send_video(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.document:
        await bot.send_document(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.audio:
        await bot.send_audio(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.voice:
        await bot.send_voice(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.video_note:
        await bot.send_video_note(chat_id, m.file_id)  # no caption support


async def _send_op_once(bot, chat_id: int, op: Op, plain: bool) -> None:
    parse_mode = None if plain else "HTML"
    if op.kind == "text":
        text = html_to_text(op.text) if plain else op.text
        await bot.send_message(chat_id, text, parse_mode=parse_mode)
        return
    caption = op.caption
    if caption and plain:
        caption = html_to_text(caption)[:CAPTION_LIMIT]
    if len(op.items) == 1:
        await _send_single(bot, chat_id, op.items[0], caption, parse_mode)
        return
    inputs = []
    for i, m in enumerate(op.items):
        cls = _INPUT[m.kind]
        if i == 0 and caption:
            inputs.append(cls(media=m.file_id, caption=caption, parse_mode=parse_mode))
        else:
            inputs.append(cls(media=m.file_id))
    await bot.send_media_group(chat_id, inputs)


async def send_op(bot, chat_id: int, op: Op) -> None:
    """Send one op; if Telegram rejects the HTML, resend it as plain text."""
    try:
        await _send_op_once(bot, chat_id, op, plain=False)
    except TelegramBadRequest as e:
        if "parse" not in str(e).lower() and "entit" not in str(e).lower():
            raise
        await _send_op_once(bot, chat_id, op, plain=True)


async def send_plan(chat_id: int, plan: PostPlan) -> None:
    bot = get_bot()
    for op in plan.ops:
        await send_op(bot, chat_id, op)


async def send_as_post(message, doc: CapturedDoc) -> PostPlan:
    plan = plan_post(doc)
    await send_plan(message.chat.id, plan)
    return plan
