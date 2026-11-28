"""formatter-media store and HTTP API. Run: uv run --with pytest --with aiohttp pytest -q nas"""

import asyncio
import hashlib
import time

from aiohttp.test_utils import TestClient, TestServer

import media_store
from media_store import Drive, Store, create_read_app, create_write_app

TOKEN = "t0ken"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def key_for(data: bytes, ext: str = "jpg") -> str:
    return f"{hashlib.sha256(data).hexdigest()}.{ext}"


def make_store(tmp_path, max_bytes=10**9, min_free=0) -> Store:
    return Store(tmp_path, max_bytes, min_free)


def run(coro):
    return asyncio.run(coro)


async def _clients(store):
    drive = Drive(store.root, "", "")
    write = TestClient(TestServer(create_write_app(store, drive, TOKEN, archive=False)))
    read = TestClient(TestServer(create_read_app(store)))
    await write.start_server()
    await read.start_server()
    return write, read


def test_put_then_public_get_with_range(tmp_path):
    async def go():
        store = make_store(tmp_path)
        write, read = await _clients(store)
        data = b"\xff\xd8 fake jpeg bytes" * 10
        key = key_for(data)
        assert (await write.head(f"/v1/media/{key}", headers=AUTH)).status == 404
        r = await write.put(f"/v1/media/{key}", data=data, headers={**AUTH, "X-File-Name": "IMG 1.jpg"})
        assert r.status == 201
        assert (await write.head(f"/v1/media/{key}", headers=AUTH)).status == 200
        for path in (f"/m/{key}", f"/{key}"):
            r = await read.get(path)
            assert r.status == 200 and await r.read() == data
            assert r.headers["Content-Type"] == "image/jpeg"
            assert "immutable" in r.headers["Cache-Control"]
        r = await read.get(f"/m/{key}", headers={"Range": "bytes=0-3"})
        assert r.status == 206 and await r.read() == data[:4]
        assert store.get(key)["name"] == "IMG 1.jpg"
        await write.close()
        await read.close()

    run(go())


def test_auth_and_key_checks(tmp_path):
    async def go():
        store = make_store(tmp_path)
        write, read = await _clients(store)
        data = b"video"
        key = key_for(data, "mp4")
        assert (await write.put(f"/v1/media/{key}", data=data)).status == 401
        assert (await write.put(f"/v1/media/{key}", data=data, headers={"Authorization": "Bearer nope"})).status == 401
        # content must match the key
        assert (await write.put(f"/v1/media/{key_for(b'other', 'mp4')}", data=data, headers=AUTH)).status == 400
        assert (await write.put("/v1/media/notakey.mp4", data=data, headers=AUTH)).status == 400
        # the public listener has no write routes and no listing
        assert (await read.put(f"/m/{key}", data=data)).status == 405
        assert (await read.get("/m/")).status == 404
        assert (await read.get(f"/m/{key}")).status == 404
        await write.close()
        await read.close()

    run(go())


def test_cleanup_evicts_least_recently_viewed_then_biggest(tmp_path):
    store = make_store(tmp_path, max_bytes=250)
    old_small, old_big, new = b"a" * 50, b"b" * 100, b"c" * 100
    for data in (old_small, old_big, new):
        assert store.put(key_for(data), data)
    now = time.time()
    store.db.execute("UPDATE media SET last_access=? WHERE key IN (?,?)", (now - 9000, key_for(old_small), key_for(old_big)))
    store.db.execute("UPDATE media SET last_access=? WHERE key=?", (now, key_for(new)))
    # 250 is not over the cap
    assert store.cleanup() == []
    extra = b"d" * 60
    store.put(key_for(extra), extra)  # 310 > 250 -> down to <= 225
    removed = store.cleanup()
    assert removed == [key_for(old_big)]  # same age: the bigger one goes first
    assert not store.path(key_for(old_big)).exists()
    assert store.get(key_for(new)) and store.get(key_for(old_small))


def test_low_disk_evicts_even_under_cap(tmp_path, monkeypatch):
    store = make_store(tmp_path, max_bytes=10**9, min_free=10**18)  # floor no disk can meet
    data = b"x" * 10
    store.put(key_for(data), data)
    assert store.cleanup() == [key_for(data)]
    assert store.stats()["items"] == 0


def test_drive_email_from_id_token():
    import base64
    import json

    payload = base64.urlsafe_b64encode(json.dumps({"email": "a@b.c"}).encode()).decode().rstrip("=")
    assert Drive._email(f"h.{payload}.s") == "a@b.c"
    assert Drive._email(None) is None


def test_safe_name():
    assert media_store._safe_name("../../etc/passwd") == ".._.._etc_passwd"
    assert media_store._safe_name("") is None
