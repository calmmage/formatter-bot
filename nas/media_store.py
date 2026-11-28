"""formatter-media: public media store for formatter-bot's Telegraph pages (runs on home-nas).

Two listeners, one process:
- write (tailnet only, bearer token): PUT/HEAD /v1/media/<sha256>.<ext>, Drive login/status, /health
- read (127.0.0.1, published through Tailscale Funnel): GET /m/<key> (also /<key>), nothing else

Files are content-addressed, so a key is unguessable and immutable. Disk is capped
(FORMATTER_MEDIA_MAX_GB, default 500): when over the cap, or when the volume runs low, the least
recently viewed files go first, the biggest first among equals. Originals are also archived to
Petr's Google Drive once he signs in through the bot (OAuth device flow, scope drive.file).
"""

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import shutil
import sqlite3
import threading
import time
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

from aiohttp import ClientSession, ClientTimeout, web

LOG = logging.getLogger("formatter-media")
GB = 1024**3
MIME = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "mp4": "video/mp4",
    "webm": "video/webm",
}
KEY_RE = re.compile(r"^([0-9a-f]{64})\.(" + "|".join(MIME) + r")$")
TOUCH_EVERY = 3600  # seconds: don't write the index on every view
SESSION = web.AppKey("session", ClientSession)


class Store:
    def __init__(self, root: Path, max_bytes: int, min_free_bytes: int):
        self.root = root
        self.files = root / "files"
        self.files.mkdir(parents=True, exist_ok=True)
        self.max_bytes = max_bytes
        self.min_free_bytes = min_free_bytes
        self.lock = threading.Lock()
        self.db = sqlite3.connect(root / "index.sqlite", check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS media(key TEXT PRIMARY KEY, bytes INTEGER NOT NULL,"
            " name TEXT, created REAL NOT NULL, last_access REAL NOT NULL, drive_file_id TEXT)"
        )

    def path(self, key: str) -> Path:
        return self.files / key[:2] / key

    def get(self, key: str) -> Optional[sqlite3.Row]:
        with self.lock:
            return self.db.execute("SELECT * FROM media WHERE key=?", (key,)).fetchone()

    def put(self, key: str, data: bytes, name: Optional[str] = None) -> bool:
        """Store bytes under their key. Returns False if the key does not match the content."""
        m = KEY_RE.match(key)
        if not m or hashlib.sha256(data).hexdigest() != m.group(1):
            return False
        path = self.path(key)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".part")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        now = time.time()
        with self.lock:
            self.db.execute(
                "INSERT INTO media(key, bytes, name, created, last_access) VALUES(?,?,?,?,?)"
                " ON CONFLICT(key) DO UPDATE SET last_access=excluded.last_access",
                (key, len(data), name, now, now),
            )
        return True

    def touch(self, key: str, row: sqlite3.Row) -> None:
        now = time.time()
        if now - row["last_access"] > TOUCH_EVERY:
            with self.lock:
                self.db.execute("UPDATE media SET last_access=? WHERE key=?", (now, key))

    def stats(self) -> dict:
        with self.lock:
            n, total = self.db.execute("SELECT COUNT(*), COALESCE(SUM(bytes),0) FROM media").fetchone()
            archived = self.db.execute("SELECT COUNT(*) FROM media WHERE drive_file_id IS NOT NULL").fetchone()[0]
        return {"items": n, "bytes": total, "max_bytes": self.max_bytes, "archived": archived,
                "free_bytes": self.free_bytes()}

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.root).free

    def cleanup(self) -> list:
        """Evict until under 90% of the cap and above the free-space floor. Returns removed keys."""
        removed = []
        with self.lock:
            total = self.db.execute("SELECT COALESCE(SUM(bytes),0) FROM media").fetchone()[0]
            over_cap = total > self.max_bytes
            low_disk = self.free_bytes() < self.min_free_bytes
            if not (over_cap or low_disk):
                return removed
            target = int(self.max_bytes * 0.9)
            rows = self.db.execute("SELECT key, bytes FROM media ORDER BY last_access ASC, bytes DESC").fetchall()
            for row in rows:
                if total <= target and self.free_bytes() >= self.min_free_bytes:
                    break
                self.path(row["key"]).unlink(missing_ok=True)
                self.db.execute("DELETE FROM media WHERE key=?", (row["key"],))
                total -= row["bytes"]
                removed.append(row["key"])
        if removed:
            LOG.info("Evicted %d file(s) (over cap: %s, low disk: %s)", len(removed), over_cap, low_disk)
        return removed

    def unarchived(self, limit: int = 20) -> list:
        with self.lock:
            return self.db.execute(
                "SELECT * FROM media WHERE drive_file_id IS NULL ORDER BY created LIMIT ?", (limit,)
            ).fetchall()

    def set_drive_id(self, key: str, file_id: str) -> None:
        with self.lock:
            self.db.execute("UPDATE media SET drive_file_id=? WHERE key=?", (file_id, key))


class Drive:
    """Petr's Google Drive as the archive. Token lives in <state>/drive-token.json (mode 600)."""

    DEVICE_URL = "https://oauth2.googleapis.com/device/code"
    TOKEN_URL = "https://oauth2.googleapis.com/token"
    API = "https://www.googleapis.com/drive/v3"
    UPLOAD = "https://www.googleapis.com/upload/drive/v3/files"
    SCOPE = "openid email https://www.googleapis.com/auth/drive.file"

    def __init__(self, state: Path, client_id: str, client_secret: str, folder: str = "formatter-bot"):
        self.token_path = state / "drive-token.json"
        self.client_id, self.client_secret, self.folder = client_id, client_secret, folder
        self.pending: Optional[dict] = None
        self.last_error: Optional[str] = None
        self._access: Optional[tuple] = None  # (token, expires_at)
        self._folders: dict = {}

    @property
    def configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def _saved(self) -> Optional[dict]:
        try:
            return json.loads(self.token_path.read_text())
        except (OSError, ValueError):
            return None

    def _save(self, data: dict) -> None:
        tmp = self.token_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, self.token_path)

    @staticmethod
    def _email(id_token: Optional[str]) -> Optional[str]:
        try:
            part = id_token.split(".")[1]
            return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))).get("email")
        except Exception:
            return None

    async def start_login(self, session: ClientSession) -> dict:
        if not self.configured:
            raise web.HTTPServiceUnavailable(reason="Google OAuth client is not configured")
        async with session.post(self.DEVICE_URL, data={"client_id": self.client_id, "scope": self.SCOPE}) as r:
            body = await r.json()
            if r.status != 200:
                raise web.HTTPBadGateway(reason=body.get("error", "device code request failed"))
        self.pending = {
            "user_code": body["user_code"],
            "verification_url": body.get("verification_url") or body.get("verification_uri"),
            "expires_at": time.time() + body["expires_in"],
        }
        asyncio.create_task(self._poll(session, body["device_code"], body.get("interval", 5)))
        return dict(self.pending)

    async def _poll(self, session: ClientSession, device_code: str, interval: int) -> None:
        data = {"client_id": self.client_id, "client_secret": self.client_secret, "device_code": device_code,
                "grant_type": "urn:ietf:params:oauth:grant-type:device_code"}
        while self.pending and time.time() < self.pending["expires_at"]:
            await asyncio.sleep(interval)
            async with session.post(self.TOKEN_URL, data=data) as r:
                body = await r.json()
            err = body.get("error")
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval += 5
                continue
            if err:
                self.last_error, self.pending = err, None
                return
            self._save({"refresh_token": body["refresh_token"], "email": self._email(body.get("id_token")),
                        "connected_at": time.time()})
            self._access = (body["access_token"], time.time() + body.get("expires_in", 3600) - 60)
            self.pending, self.last_error = None, None
            LOG.info("Drive connected")
            return
        if self.pending:
            self.pending, self.last_error = None, "expired"

    def logout(self) -> None:
        self.token_path.unlink(missing_ok=True)
        self._access, self._folders = None, {}

    async def access_token(self, session: ClientSession) -> Optional[str]:
        if self._access and time.time() < self._access[1]:
            return self._access[0]
        saved = self._saved()
        if not saved or not self.configured:
            return None
        async with session.post(self.TOKEN_URL, data={
            "client_id": self.client_id, "client_secret": self.client_secret,
            "refresh_token": saved["refresh_token"], "grant_type": "refresh_token"}) as r:
            body = await r.json()
        if "access_token" not in body:
            self.last_error = body.get("error", "refresh failed")
            return None
        self._access = (body["access_token"], time.time() + body.get("expires_in", 3600) - 60)
        return self._access[0]

    async def status(self, session: ClientSession) -> dict:
        saved = self._saved()
        out = {"configured": self.configured, "connected": bool(saved), "email": (saved or {}).get("email"),
               "pending": dict(self.pending) if self.pending else None, "error": self.last_error}
        token = await self.access_token(session) if saved else None
        if token:
            async with session.get(f"{self.API}/about", params={"fields": "storageQuota"},
                                   headers={"Authorization": f"Bearer {token}"}) as r:
                if r.status == 200:
                    out["quota"] = (await r.json()).get("storageQuota")
        return out

    async def _folder(self, session: ClientSession, token: str, name: str, parent: Optional[str]) -> str:
        cache_key = (parent, name)
        if cache_key in self._folders:
            return self._folders[cache_key]
        q = f"name='{name}' and mimeType='application/vnd.google-apps.folder' and trashed=false"
        if parent:
            q += f" and '{parent}' in parents"
        auth = {"Authorization": f"Bearer {token}"}
        async with session.get(f"{self.API}/files", params={"q": q, "fields": "files(id)"}, headers=auth) as r:
            r.raise_for_status()
            found = (await r.json()).get("files") or []
        if found:
            fid = found[0]["id"]
        else:
            meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
            if parent:
                meta["parents"] = [parent]
            async with session.post(f"{self.API}/files", json=meta, params={"fields": "id"}, headers=auth) as r:
                r.raise_for_status()
                fid = (await r.json())["id"]
        self._folders[cache_key] = fid
        return fid

    async def upload(self, session: ClientSession, path: Path, name: str, mime: str, created: float) -> Optional[str]:
        token = await self.access_token(session)
        if not token:
            return None
        root = await self._folder(session, token, self.folder, None)
        month = await self._folder(session, token, time.strftime("%Y-%m", time.gmtime(created)), root)
        size = path.stat().st_size
        auth = {"Authorization": f"Bearer {token}"}
        async with session.post(self.UPLOAD, params={"uploadType": "resumable", "fields": "id"},
                                json={"name": name, "parents": [month]},
                                headers={**auth, "X-Upload-Content-Type": mime,
                                         "X-Upload-Content-Length": str(size)}) as r:
            r.raise_for_status()
            location = r.headers["Location"]
        with path.open("rb") as f:
            async with session.put(location, data=f, headers={"Content-Type": mime,
                                                              "Content-Length": str(size)}) as r:
                r.raise_for_status()
                return (await r.json())["id"]


def _mime(key: str) -> str:
    return MIME[key.rsplit(".", 1)[1]]


def _safe_name(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    name = re.sub(r"[^\w .()\-]+", "_", raw)[:120].strip()
    return name or None


def create_write_app(store: Store, drive: Drive, token: str, archive: bool = True) -> web.Application:
    if not token:
        raise ValueError("FORMATTER_MEDIA_TOKEN is required")

    @web.middleware
    async def auth(request, handler):
        if not hmac.compare_digest(request.headers.get("Authorization", ""), "Bearer " + token):
            return web.json_response({"error": "unauthorized"}, status=401)
        return await handler(request)

    app = web.Application(middlewares=[auth], client_max_size=int(os.getenv("FORMATTER_MEDIA_MAX_UPLOAD_MB", "200")) * 1024**2)

    def key_of(request) -> str:
        key = request.match_info["key"]
        if not KEY_RE.match(key):
            raise web.HTTPBadRequest(reason="key must be <sha256>.<ext>")
        return key

    async def head(request):
        return web.Response(status=200 if await asyncio.to_thread(store.get, key_of(request)) else 404)

    async def put(request):
        key = key_of(request)
        if await asyncio.to_thread(store.get, key):
            return web.json_response({"key": key, "stored": False})
        data = await request.read()
        name = _safe_name(unquote(request.headers.get("X-File-Name", "")))
        if not await asyncio.to_thread(store.put, key, data, name):
            raise web.HTTPBadRequest(reason="content does not match key")
        await asyncio.to_thread(store.cleanup)
        return web.json_response({"key": key, "stored": True}, status=201)

    async def health(request):
        return web.json_response({"ok": True, "store": await asyncio.to_thread(store.stats),
                                  "drive": {"configured": drive.configured, "connected": bool(drive._saved())}})

    async def drive_login(request):
        return web.json_response(await drive.start_login(app[SESSION]))

    async def drive_status(request):
        return web.json_response(await drive.status(app[SESSION]))

    async def drive_logout(request):
        drive.logout()
        return web.json_response({"connected": False})

    async def lifecycle(app):
        app[SESSION] = ClientSession(timeout=ClientTimeout(total=3600))

        async def maintain():
            last_cleanup = 0.0
            while True:
                try:
                    if time.time() - last_cleanup > 3600:
                        await asyncio.to_thread(store.cleanup)
                        last_cleanup = time.time()
                    if archive and drive._saved():
                        for row in await asyncio.to_thread(store.unarchived):
                            path = store.path(row["key"])
                            if not path.exists():
                                continue
                            day = time.strftime("%Y-%m-%d", time.gmtime(row["created"]))
                            name = f"{day} {row['name'] or row['key'][:12]}"
                            if not name.lower().endswith("." + row["key"].rsplit(".", 1)[1]):
                                name += "." + row["key"].rsplit(".", 1)[1]
                            fid = await drive.upload(app[SESSION], path, name, _mime(row["key"]), row["created"])
                            if not fid:
                                break
                            await asyncio.to_thread(store.set_drive_id, row["key"], fid)
                except Exception:
                    LOG.exception("Maintenance failed")
                await asyncio.sleep(60)

        task = asyncio.create_task(maintain())
        yield
        task.cancel()
        await app[SESSION].close()

    app.cleanup_ctx.append(lifecycle)
    app.router.add_route("HEAD", "/v1/media/{key}", head)
    app.router.add_put("/v1/media/{key}", put)
    app.router.add_get("/health", health)
    app.router.add_post("/v1/drive/login", drive_login)
    app.router.add_get("/v1/drive/status", drive_status)
    app.router.add_post("/v1/drive/logout", drive_logout)
    return app


def create_read_app(store: Store) -> web.Application:
    async def serve(request):
        key = request.match_info["key"]
        if not KEY_RE.match(key):
            raise web.HTTPNotFound()
        row = await asyncio.to_thread(store.get, key)
        path = store.path(key)
        if not row or not path.exists():
            raise web.HTTPNotFound()
        await asyncio.to_thread(store.touch, key, row)
        return web.FileResponse(path, headers={
            "Content-Type": _mime(key),
            "Cache-Control": "public, max-age=31536000, immutable",
            "Access-Control-Allow-Origin": "*",
            "X-Content-Type-Options": "nosniff",
        })

    app = web.Application()
    # Funnel may or may not strip its /m mount prefix; serve both shapes.
    app.router.add_get("/m/{key}", serve)
    app.router.add_get("/{key}", serve)
    return app


async def serve_forever() -> None:
    root = Path(os.getenv("FORMATTER_MEDIA_DIR", "/data"))
    store = Store(root, int(float(os.getenv("FORMATTER_MEDIA_MAX_GB", "500")) * GB),
                  int(float(os.getenv("FORMATTER_MEDIA_MIN_FREE_GB", "200")) * GB))
    drive = Drive(root, os.getenv("GOOGLE_CLIENT_ID", ""), os.getenv("GOOGLE_CLIENT_SECRET", ""),
                  os.getenv("FORMATTER_MEDIA_DRIVE_FOLDER", "formatter-bot"))
    runners = []
    for app, port in ((create_write_app(store, drive, os.getenv("FORMATTER_MEDIA_TOKEN", "")), 8091),
                      (create_read_app(store), 8092)):
        runner = web.AppRunner(app)
        await runner.setup()
        await web.TCPSite(runner, "0.0.0.0", port).start()
        runners.append(runner)
    LOG.info("formatter-media up: write :8091, read :8092, store %s", store.stats())
    await asyncio.Event().wait()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(serve_forever())
