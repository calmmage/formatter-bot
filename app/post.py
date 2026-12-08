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

import re
from dataclasses import dataclass, field
from typing import List, Optional

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InputMediaPhoto, InputMediaVideo
from botspot.utils import get_bot
from tg_kit import adeliver, icons_off, plain as card_plain, rich_to_standard_html

from app.models import Block, CapturedDoc, MediaItem, MediaKind
from app.renderers.post import (
    join_units,
    pack_units,
    text_units,
    title_header,
    visible_len,
)
from app.voice_fallback import (
    is_voice_forbidden,
    send_video_note_as_video,
    send_voice_as_audio,
)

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

_LINK_PARTS = re.compile(r"<(a|code|pre)\b[^>]*>.*?</\1>|<[^>]+>", re.S)
_URL = re.compile(r'https?://(?:(?!&(?:quot|lt|gt|#x27);)[^\s<>"])+')
_RAW_ANCHOR = re.compile(r"(<a\b[^>]*>)(https?://[^\s<>]+)(</a>)")
_BLOCK_PARTS = re.compile(r"(<(pre|blockquote)\b[^>]*>.*?</\2>)", re.S)
_LEADING_HEADING = re.compile(r"^(<b>[^<>\n]+</b>:?)\n+")


def _word_link(match: re.Match[str]) -> str:
    matched = match.group()
    url = matched.rstrip(".,!?")
    for opening, closing in (("(", ")"), ("[", "]")):
        while url.endswith(closing) and url.count(closing) > url.count(opening):
            url = url[:-1]
    return f'<a href="{url}">Link</a>{matched[len(url):]}'


def link_words(text: str) -> str:
    """Give visible web URLs a link label while keeping existing markup and code."""
    parts = []
    end = 0
    for match in _LINK_PARTS.finditer(text):
        parts.append(_URL.sub(_word_link, text[end:match.start()]))
        tag = match.group()
        parts.append(_RAW_ANCHOR.sub(r"\1Link\3", tag) if match[1] == "a" else tag)
        end = match.end()
    parts.append(_URL.sub(_word_link, text[end:]))
    return "".join(parts)


def _post_card(text: str) -> str:
    blocks = []
    for i, part in enumerate(_BLOCK_PARTS.split(link_words(text))):
        if i % 3 == 1:
            blocks.append(part)
        elif i % 3 == 0 and (body := part.strip()):
            if heading := _LEADING_HEADING.match(body):
                blocks.append(f"<p>{heading[1]}</p>")
                body = body[heading.end():]
            body = body.replace("\n", "<br>")
            if body:
                blocks.append(f"<p>{body}</p>")
    return "".join(blocks)


def caption_html(card: str) -> str:
    """Render a card as a standard HTML caption for the native media methods."""
    return rich_to_standard_html(icons_off(card))


async def _send_voice_or_note(
    bot, chat_id: int, m: MediaItem, kw: dict, voice_forbidden: set[int] | None,
) -> None:
    is_note = m.kind == MediaKind.video_note
    if voice_forbidden is not None and chat_id in voice_forbidden:
        if is_note:
            await send_video_note_as_video(bot, chat_id, m)
        else:
            await send_voice_as_audio(bot, chat_id, m, **kw)
        return
    try:
        if is_note:
            await bot.send_video_note(chat_id, m.file_id)  # no caption support
        else:
            await bot.send_voice(chat_id, m.file_id, **kw)
    except TelegramBadRequest as e:
        if not is_voice_forbidden(e):
            raise
        if voice_forbidden is not None:
            voice_forbidden.add(chat_id)
        if is_note:
            await send_video_note_as_video(bot, chat_id, m)
        else:
            await send_voice_as_audio(bot, chat_id, m, **kw)


async def _send_single(
    bot,
    chat_id: int,
    m: MediaItem,
    caption: str | None,
    parse_mode,
    voice_forbidden: set[int] | None = None,
):
    kw = dict(caption=caption, parse_mode=parse_mode) if caption else {}
    if m.kind == MediaKind.photo:
        await bot.send_photo(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.video:
        await bot.send_video(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.document:
        await bot.send_document(chat_id, m.file_id, **kw)
    elif m.kind == MediaKind.audio:
        await bot.send_audio(chat_id, m.file_id, **kw)
    elif m.kind in (MediaKind.voice, MediaKind.video_note):
        await _send_voice_or_note(bot, chat_id, m, kw, voice_forbidden)


async def _send_op_once(
    bot, chat_id: int, op: Op, plain: bool, voice_forbidden: set[int] | None = None,
) -> None:
    parse_mode = None if plain else "HTML"
    if op.kind == "text":
        card = _post_card(op.text or "")
        result = await adeliver(
            bot.token, chat_id, card, limit=MESSAGE_LIMIT, auto_icons=False,
        )
        if not result.get("ok"):
            raise RuntimeError(result.get("description") or "Post text delivery failed")
        return
    caption = link_words(op.caption) if op.caption else None
    if caption and plain:
        caption = card_plain(caption)[:CAPTION_LIMIT]
    if len(op.items) == 1:
        await _send_single(bot, chat_id, op.items[0], caption, parse_mode, voice_forbidden)
        return
    inputs = []
    for i, m in enumerate(op.items):
        cls = _INPUT[m.kind]
        if i == 0 and caption:
            inputs.append(cls(media=m.file_id, caption=caption, parse_mode=parse_mode))
        else:
            inputs.append(cls(media=m.file_id))
    await bot.send_media_group(chat_id, inputs)


async def send_op(bot, chat_id: int, op: Op, voice_forbidden: set[int] | None = None) -> None:
    """Send one op; if Telegram rejects the HTML, resend it as plain text."""
    try:
        await _send_op_once(bot, chat_id, op, plain=False, voice_forbidden=voice_forbidden)
    except TelegramBadRequest as e:
        if op.kind != "media" or ("parse" not in str(e).lower() and "entit" not in str(e).lower()):
            raise
        await _send_op_once(bot, chat_id, op, plain=True, voice_forbidden=voice_forbidden)


async def send_plan(chat_id: int, plan: PostPlan) -> None:
    bot = get_bot()
    forbidden: set[int] = set()
    for op in plan.ops:
        await send_op(bot, chat_id, op, voice_forbidden=forbidden)


async def send_as_post(message, doc: CapturedDoc) -> PostPlan:
    plan = plan_post(doc)
    await send_plan(message.chat.id, plan)
    return plan
