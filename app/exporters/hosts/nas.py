"""NAS-backed media host: formatter-media on home-nas (see nas/media_store.py).

Upload goes over the tailnet (bearer token); the returned URL is the public Tailscale Funnel
address, so any telegra.ph reader can load it. Content-addressed: the same bytes always map to
the same URL, and an existing object is never sent twice. Any failure returns None, so the
Telegraph page falls back to a text mention instead of failing.
"""

import hashlib
import os
from typing import Optional
from urllib.parse import quote

import httpx
from loguru import logger

from app.exporters.imagehost import set_image_host

_EXT = {
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/gif": "gif",
    "video/mp4": "mp4",
    "video/webm": "webm",
}


class NasMediaHost:
    def __init__(self, upload_url: str, public_base: str, token: str, max_bytes: int = 200 * 1024**2,
                 timeout: float = 120):
        self.upload_url = upload_url.rstrip("/")
        self.public_base = public_base.rstrip("/")
        self.token = token
        self.max_bytes = max_bytes
        self.timeout = timeout

    @staticmethod
    def key_for(data: bytes, mime: str) -> Optional[str]:
        ext = _EXT.get(mime)
        return f"{hashlib.sha256(data).hexdigest()}.{ext}" if ext else None

    async def upload(self, data: bytes, *, filename: str, mime: str) -> Optional[str]:
        key = self.key_for(data, mime)
        if key is None or not data or len(data) > self.max_bytes:
            logger.info(f"NAS host skips {filename} ({mime}, {len(data)} bytes)")
            return None
        url = f"{self.upload_url}/v1/media/{key}"
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                if (await client.head(url, headers=headers)).status_code != 200:
                    r = await client.put(url, content=data, headers={
                        **headers, "Content-Type": mime, "X-File-Name": quote(filename or key)})
                    r.raise_for_status()
        except Exception as e:
            logger.warning(f"NAS upload failed for {filename}: {type(e).__name__}: {e}")
            return None
        return f"{self.public_base}/{key}"


def configure_from_env() -> Optional[NasMediaHost]:
    """Register the NAS host when NAS_MEDIA_UPLOAD_URL / _PUBLIC_BASE / _TOKEN are all set."""
    upload, public, token = (os.getenv(f"NAS_MEDIA_{k}") for k in ("UPLOAD_URL", "PUBLIC_BASE", "TOKEN"))
    if not (upload and public and token):
        logger.info("Media host: none (Telegraph media fall back to text mentions)")
        return None
    host = NasMediaHost(upload, public, token, max_bytes=int(os.getenv("NAS_MEDIA_MAX_MB", "200")) * 1024**2)
    set_image_host(host)
    logger.info(f"Media host: NAS, public base {public}")
    return host
