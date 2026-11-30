"""Telegraph media hosting: NAS host and Telegraph nodes. No network: transports are faked."""

import asyncio
import datetime
import hashlib

import httpx
import pytest

import app.exporters.telegraph as telegraph
from app.exporters.hosts.nas import NasMediaHost
from app.exporters.imagehost import set_image_host
from app.models import Block, CapturedDoc, MediaItem, MediaKind


def run(coro):
    return asyncio.run(coro)


class FakeNas:
    """Stands in for formatter-media's write API."""

    def __init__(self):
        self.objects, self.puts = {}, 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.headers.get("Authorization") != "Bearer tok":
            return httpx.Response(401)
        key = request.url.path.rsplit("/", 1)[1]
        if request.method == "HEAD":
            return httpx.Response(200 if key in self.objects else 404)
        self.puts += 1
        self.objects[key] = request.content
        return httpx.Response(201, json={"key": key})


@pytest.fixture
def nas(monkeypatch):
    fake = FakeNas()
    real = httpx.AsyncClient

    def client(*a, **kw):
        kw["transport"] = httpx.MockTransport(fake.handler)
        return real(*a, **kw)

    monkeypatch.setattr("app.exporters.hosts.nas.httpx.AsyncClient", client)
    return fake


def test_upload_is_content_addressed_and_deduplicated(nas):
    host = NasMediaHost("http://nas:8091", "https://pub.example/m/", "tok")
    data = b"jpeg"
    url = run(host.upload(data, filename="a.jpg", mime="image/jpeg"))
    assert url == f"https://pub.example/m/{hashlib.sha256(data).hexdigest()}.jpg"
    assert run(host.upload(data, filename="b.jpg", mime="image/jpeg")) == url
    assert nas.puts == 1  # second upload is a HEAD hit


def test_upload_failures_return_none(nas):
    assert run(NasMediaHost("http://nas:8091", "https://p/m", "wrong").upload(b"x", filename="a", mime="image/jpeg")) is None
    host = NasMediaHost("http://nas:8091", "https://p/m", "tok", max_bytes=3)
    assert run(host.upload(b"toolong", filename="a", mime="image/jpeg")) is None
    assert run(host.upload(b"x", filename="a.ogg", mime="audio/ogg")) is None  # not embeddable
    assert nas.puts == 0


def _doc(*media):
    block = Block(message_id=1, ts=datetime.datetime(2026, 11, 28), text_plain="hi", media=list(media))
    return CapturedDoc(user_id=1, created_at=datetime.datetime(2026, 11, 28), blocks=[block])


def _publish(monkeypatch, doc, host):
    """Run publish_telegraph against a fake Telegraph API; return the posted nodes."""
    import json

    set_image_host(host)
    posted = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("createAccount"):
            return httpx.Response(200, json={"ok": True, "result": {"access_token": "t"}})
        from urllib.parse import parse_qs

        posted["nodes"] = json.loads(parse_qs(request.content.decode())["content"][0])
        return httpx.Response(200, json={"ok": True, "result": {"url": "https://telegra.ph/x"}})

    real = httpx.AsyncClient
    monkeypatch.setattr(telegraph.httpx, "AsyncClient", lambda *a, **kw: real(*a, transport=httpx.MockTransport(handler), **kw))
    try:
        assert run(telegraph.publish_telegraph(doc)) == "https://telegra.ph/x"
    finally:
        set_image_host(None)
    return posted["nodes"]


class RecordingHost:
    def __init__(self):
        self.calls = []

    async def upload(self, data, *, filename, mime):
        self.calls.append((data, mime))
        return f"https://pub/m/{len(self.calls)}"


def test_telegraph_embeds_photo_video_and_framed_video_note(monkeypatch):
    async def fake_fetch(item):
        return item.file_id.encode()

    async def fake_frame(data):
        return b"framed:" + data

    monkeypatch.setattr(telegraph, "fetch_bytes", fake_fetch)
    monkeypatch.setattr(telegraph, "frame_video_note", fake_frame)
    host = RecordingHost()
    doc = _doc(
        MediaItem(kind=MediaKind.photo, file_id="p"),
        MediaItem(kind=MediaKind.video_note, file_id="c"),
        MediaItem(kind=MediaKind.video, file_id="v", mime_type="video/mp4"),
        MediaItem(kind=MediaKind.voice, file_id="a"),
    )
    nodes = _publish(monkeypatch, doc, host)
    assert nodes[0] == {"tag": "p", "children": ["hi"]}
    assert [n["children"][0]["tag"] if n["tag"] == "figure" else "p" for n in nodes[1:]] == ["img", "video", "video", "p"]
    assert (b"framed:c", "video/mp4") in host.calls and (b"c", "video/mp4") not in host.calls
    assert "voice" in nodes[-1]["children"][0]


def test_telegraph_without_host_keeps_text_mentions(monkeypatch):
    nodes = _publish(monkeypatch, _doc(MediaItem(kind=MediaKind.photo, file_id="p")), None)
    assert nodes[1] == {"tag": "p", "children": ["[📷 photo]"]}
