"""Telegram post layout, from Sasha's feedback (27 Nov 2026).

He forwarded text + a video note + photos and got: "didn't fit", the video note and the text in
the wrong order, and the photos as a separate message. These pin the new behaviour: source
order, text under its album when it fits, no questions, nothing dropped.
"""

import asyncio
import datetime
from types import SimpleNamespace

from app.models import Block, CapturedDoc, MediaItem, MediaKind
from app.post import CAPTION_LIMIT, MESSAGE_LIMIT, plan_compact, plan_post, send_plan
from app.renderers.post import visible_len

BASE = datetime.datetime(2026, 11, 27, 19, 18)


def _b(i, text=None, *media, sender="Саша"):
    return Block(
        message_id=i,
        ts=BASE,
        sender=sender,
        text_html=text,
        text_plain=text,
        media=[MediaItem(kind=k, file_id=f"{k.value}{i}") for k in media],
    )


def _doc(*blocks):
    return CapturedDoc(user_id=1, created_at=BASE, blocks=list(blocks))


def _shape(plan):
    out = []
    for op in plan.ops:
        if op.kind == "text":
            out.append("text")
        else:
            kinds = "+".join(m.kind.value for m in op.items)
            out.append(f"{kinds}{'|cap' if op.caption else ''}")
    return out


def test_text_and_photos_become_one_album_with_caption():
    doc = _doc(
        _b(1, "подарите своей женщине"),
        _b(2, "миссия NASA на Титан"),
        _b(3, None, MediaKind.photo),
        _b(4, None, MediaKind.photo),
    )
    plan = plan_post(doc)
    assert _shape(plan) == ["photo+photo|cap"]
    assert not plan.overflow
    assert plan.ops[0].caption == "<b>Саша</b>:\nподарите своей женщине\nмиссия NASA на Титан"


def test_video_note_keeps_its_place_between_texts():
    doc = _doc(
        _b(1, "смотри"),
        _b(2, None, MediaKind.video_note),
        _b(3, "вот билеты"),
        _b(4, None, MediaKind.photo),
        _b(5, None, MediaKind.photo),
    )
    plan = plan_post(doc)
    assert _shape(plan) == ["text", "video_note", "photo+photo|cap"]
    assert "смотри" in plan.ops[0].text
    assert "вот билеты" in plan.ops[2].caption


def test_no_auto_title_in_post():
    doc = _doc(_b(1, "first line"), _b(2, None, MediaKind.photo))
    doc.auto_title = "Generated Title"
    plan = plan_post(doc)
    assert "Generated Title" not in plan.ops[0].caption


def test_user_title_is_kept():
    doc = _doc(_b(1, "first line"), _b(2, None, MediaKind.photo))
    doc.title_override = "My Title"
    assert plan_post(doc).ops[0].caption.startswith("<b>My Title</b>")


def test_caption_length_counts_visible_text_not_tags():
    # ~1000 visible chars with a long hidden link: fits, though the HTML is much longer.
    text = "a" * 990 + ' <a href="https://example.com/' + "x" * 300 + '">link</a>'
    doc = _doc(_b(1, text, MediaKind.photo, sender=None))
    plan = plan_post(doc)
    assert _shape(plan) == ["photo|cap"]
    assert visible_len(plan.ops[0].caption) <= CAPTION_LIMIT


def test_long_text_goes_next_to_album_in_source_order_without_asking():
    long = "слово " * 300  # 1800 chars
    text_first = plan_post(_doc(_b(1, long), _b(2, None, MediaKind.photo)))
    assert _shape(text_first) == ["text", "photo"]
    assert text_first.overflow and text_first.text_len > CAPTION_LIMIT

    photo_first = plan_post(_doc(_b(1, long, MediaKind.photo)))
    assert _shape(photo_first) == ["photo", "text"]


def test_very_long_text_is_split_between_messages():
    blocks = [_b(i, f"{i} " + "x" * 900) for i in range(1, 11)]  # ~9000 chars
    plan = plan_post(_doc(*blocks))
    assert all(op.kind == "text" for op in plan.ops)
    assert len(plan.ops) == 3
    assert all(visible_len(op.text) <= MESSAGE_LIMIT for op in plan.ops)
    joined = "\n".join(op.text for op in plan.ops)
    assert all(f"{i} " in joined for i in range(1, 11))


def test_long_emoji_message_splits_at_utf16_boundary():
    text = "🙂" * (MESSAGE_LIMIT // 2 - 1) + "ok"
    plan = plan_post(_doc(_b(1, text, sender="Alice")))

    assert _shape(plan) == ["text", "text"]
    assert all(visible_len(op.text) <= MESSAGE_LIMIT for op in plan.ops)
    assert "".join(op.text for op in plan.ops) == f"Alice:\n{text}"


def test_more_than_ten_photos_are_all_sent():
    blocks = [_b(1, "альбом")] + [_b(i, None, MediaKind.photo) for i in range(2, 15)]
    plan = plan_post(_doc(*blocks))
    assert sum(len(op.items) for op in plan.ops) == 13
    assert all(len(op.items) <= 10 for op in plan.ops)


def test_voice_keeps_its_caption_when_it_fits():
    plan = plan_post(_doc(_b(1, "послушай", MediaKind.voice)))
    assert _shape(plan) == ["voice|cap"]


def test_compact_plan_is_one_album_with_loose_items_on_their_side():
    doc = _doc(
        _b(1, None, MediaKind.video_note),
        _b(2, "текст " * 300),
        _b(3, None, MediaKind.photo),
        _b(4, None, MediaKind.photo),
        _b(5, None, MediaKind.voice),
    )
    plan = plan_compact(doc, "<b>Саша</b>: коротко")
    assert _shape(plan) == ["video_note", "photo+photo|cap", "voice"]


def test_send_plan_sends_in_order_and_never_a_file(monkeypatch):
    from tg_kit import transport

    import app.post as post

    calls = []

    def api(method, payload):
        calls.append((method, payload))
        return {"ok": True, "result": {"message_id": 1}}

    class Bot:
        token = "123:test"

        async def send_video_note(self, chat_id, file_id):
            calls.append(("sendVideoNote", {"chat_id": chat_id, "video_note": file_id}))

        async def send_media_group(self, chat_id, media):
            calls.append(("sendMediaGroup", {"chat_id": chat_id, "media": media}))

        async def send_document(self, *args, **kwargs):
            raise AssertionError("a post never turns into a file")

    monkeypatch.setattr(transport, "http_api", lambda token: api)
    monkeypatch.setattr(post, "get_bot", Bot)
    doc = _doc(_b(1, "смотри"), _b(2, None, MediaKind.video_note), _b(3, "билеты"),
               _b(4, None, MediaKind.photo), _b(5, None, MediaKind.photo))
    asyncio.run(send_plan(42, plan_post(doc)))

    assert [method for method, _ in calls] == ["sendRichMessage", "sendVideoNote", "sendMediaGroup"]
    assert [payload["chat_id"] for _, payload in calls] == [42, 42, 42]
    assert "<p>смотри</p>" in calls[0][1]["rich_message"]["html"]
    assert calls[1][1]["video_note"] == "video_note2"
    album = calls[2][1]["media"]
    assert [photo.media for photo in album] == ["photo4", "photo5"]
    assert "билеты" in album[0].caption


# --- ✂️ Fit into one post ---


def test_compress_keeps_links_and_bolds_senders(monkeypatch):
    import app.compress as compress

    doc = _doc(
        _b(1, 'Записаться <a href="https://science.nasa.gov/dragonfly/?a=1&b=2">тут</a>, бесплатно'),
        _b(2, "круто", sender="Костя"),
    )
    src = compress.source_text(doc)
    assert "[тут](https://science.nasa.gov/dragonfly/?a=1&b=2)" in src

    async def fake_llm(prompt, **kw):
        assert "free or paid" in prompt
        return "Саша: записаться [тут](https://science.nasa.gov/dragonfly/?a=1&b=2), бесплатно\nКостя: круто"

    monkeypatch.setattr(compress, "aquery_llm_text", fake_llm)
    html = asyncio.run(compress.compress_post(doc))
    assert '<a href="https://science.nasa.gov/dragonfly/?a=1&amp;b=2">тут</a>' in html
    assert html.startswith("<b>Саша</b>:")
    assert "<b>Костя</b>:" in html


def test_compress_hard_fits_when_model_overshoots(monkeypatch):
    import app.compress as compress

    async def fake_llm(prompt, **kw):
        return "\n".join(["строка " * 20] * 20)  # ~2800 chars

    monkeypatch.setattr(compress, "aquery_llm_text", fake_llm)
    html = asyncio.run(compress.compress_post(_doc(_b(1, "x"))))
    assert visible_len(html) <= CAPTION_LIMIT


def test_capture_orders_by_message_id():
    from app.capture import capture_batch

    def msg(mid, text):
        return SimpleNamespace(
            message_id=mid, date=BASE, text=text, caption=None, html_text=text,
            forward_origin=None, from_user=SimpleNamespace(id=1, full_name="Саша"),
            chat=SimpleNamespace(id=1), photo=None, document=None, video=None, audio=None,
            voice=None, video_note=None,
        )

    doc = capture_batch([msg(3, "c"), msg(1, "a"), msg(2, "b")])
    assert [b.text_plain for b in doc.blocks] == ["a", "b", "c"]


def test_video_note_voice_forbidden_falls_back_to_framed_video(monkeypatch):
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import SendVideoNote
    from aiogram.types import BufferedInputFile

    import app.post as post
    import app.voice_fallback as vf

    calls = []

    async def fake_fetch(item):
        return f"raw:{item.file_id}".encode()

    async def fake_frame(data):
        return b"framed:" + data

    monkeypatch.setattr(vf, "fetch_bytes", fake_fetch)
    monkeypatch.setattr(vf, "frame_video_note", fake_frame)

    class Bot:
        token = "123:test"

        async def send_chat_action(self, chat_id, action):
            calls.append(("action", action))

        async def send_video_note(self, chat_id, file_id):
            calls.append(("sendVideoNote", file_id))
            raise TelegramBadRequest(
                method=SendVideoNote(chat_id=chat_id, video_note=file_id),
                message="Bad Request: VOICE_MESSAGES_FORBIDDEN",
            )

        async def send_video(self, chat_id, video, **kwargs):
            assert isinstance(video, BufferedInputFile)
            calls.append(("sendVideo", video.data, kwargs))

        async def send_photo(self, chat_id, file_id, **kwargs):
            calls.append(("sendPhoto", file_id, kwargs))

    monkeypatch.setattr(post, "get_bot", Bot)
    doc = _doc(
        _b(1, None, MediaKind.video_note, sender="Petr Lavrov"),
        _b(2, None, MediaKind.video_note, sender="Petr Lavrov"),
        _b(3, "Ты уверен что ты не хочешь себе такой же дашборд?)", MediaKind.photo, sender="Petr Lavrov"),
    )
    asyncio.run(send_plan(291560340, plan_post(doc)))

    methods = [c[0] for c in calls if c[0] != "action"]
    # send_video_note fails once on the first note; the second skips straight to send_video.
    assert methods == ["sendVideoNote", "sendVideo", "sendVideo", "sendPhoto"]
    video_calls = [c for c in calls if c[0] == "sendVideo"]
    assert [c[1] for c in video_calls] == [b"framed:raw:video_note1", b"framed:raw:video_note2"]
    assert all(c[2]["supports_streaming"] is True and c[2]["width"] == 384 for c in video_calls)
    photo_call = next(c for c in calls if c[0] == "sendPhoto")
    assert photo_call[1] == "photo3" and "дашборд" in photo_call[2]["caption"]


def test_voice_forbidden_falls_back_to_audio_with_caption(monkeypatch):
    from aiogram.exceptions import TelegramBadRequest
    from aiogram.methods import SendVoice
    from aiogram.types import BufferedInputFile

    import app.post as post
    import app.voice_fallback as vf

    calls = []

    async def fake_fetch(item):
        return b"ogg-bytes"

    monkeypatch.setattr(vf, "fetch_bytes", fake_fetch)

    class Bot:
        token = "123:test"

        async def send_voice(self, chat_id, file_id, **kwargs):
            raise TelegramBadRequest(
                method=SendVoice(chat_id=chat_id, voice=file_id),
                message="Bad Request: VOICE_MESSAGES_FORBIDDEN",
            )

        async def send_audio(self, chat_id, audio, **kwargs):
            assert isinstance(audio, BufferedInputFile)
            calls.append((audio.data, kwargs))

    monkeypatch.setattr(post, "get_bot", Bot)
    asyncio.run(send_plan(42, plan_post(_doc(_b(1, "послушай", MediaKind.voice)))))

    assert len(calls) == 1
    assert calls[0][0] == b"ogg-bytes"
    assert "послушай" in calls[0][1]["caption"]
    assert calls[0][1]["parse_mode"] == "HTML"


def test_dispatch_post_failure_still_offers_export_buttons(monkeypatch):
    import app.router as router_mod

    sent = []

    async def boom(message, doc):
        raise RuntimeError("telegram error")

    async def fake_card(token, chat_id, html):
        sent.append((chat_id, html))
        return {"ok": True}

    monkeypatch.setattr(router_mod, "send_as_post", boom)
    monkeypatch.setattr(router_mod, "asend_card", fake_card)
    msg = SimpleNamespace(bot=SimpleNamespace(token="123:t"), chat=SimpleNamespace(id=77))
    ok = asyncio.run(router_mod._dispatch(msg, "post", _doc(_b(1, "hi")), {}, None))

    assert ok is False
    assert len(sent) == 1
    assert "Couldn’t build the post" in sent[0][1]
    assert "fmt:telegraph" in sent[0][1] and "fmt:markdown" in sent[0][1]
