"""Publish a CapturedDoc to telegra.ph.

Telegraph gives anonymous accounts + instant shareable links and renders images by URL. Its own
upload endpoint (telegra.ph/upload) was discontinued and now 400s for every image, so photos and
videos are routed through a pluggable host (exporters/imagehost.py; the NAS one is
exporters/hosts/nas.py). Telegraph keeps an external <video src> and adds controls itself.
Video notes get the circle frame first. With no host configured, or anything it can't take (a
file over the Bot API's 20 MB download limit, audio, documents), media degrades to a text mention. Per-user `access_token` is optional — without one we mint a
throwaway anonymous account.
"""

import asyncio
import json

import httpx
from loguru import logger

from app.exporters.imagehost import get_image_host
from app.models import CapturedDoc, MediaItem, MediaKind
from app.renderers.circle import frame_video_note
from app.renderers.media import fetch_bytes, mime_for
from app.renderers.util import media_label

_API = "https://api.telegra.ph"


async def _get_token(client: httpx.AsyncClient, author: str) -> str:
    r = await client.get(
        f"{_API}/createAccount",
        params={"short_name": author, "author_name": author},
    )
    r.raise_for_status()
    return r.json()["result"]["access_token"]


def _embed_tag(item: MediaItem) -> str | None:
    """Which Telegraph node a media item becomes: 'img', 'video', or None (text mention)."""
    if item.kind == MediaKind.photo:
        return "img"
    if item.kind in (MediaKind.video, MediaKind.video_note):
        return "video"
    mime = item.mime_type or ""
    if item.kind == MediaKind.document and mime in ("image/jpeg", "image/png", "image/webp", "image/gif"):
        return "img"
    if item.kind == MediaKind.document and mime in ("video/mp4", "video/webm"):
        return "video"
    return None


async def _host_media(item: MediaItem) -> dict | None:
    """Upload a photo/video via the configured host; return its Telegraph node, or None."""
    host = get_image_host()
    tag = _embed_tag(item)
    if host is None or tag is None:
        return None
    data = await fetch_bytes(item)
    if not data:
        return None
    if item.kind == MediaKind.video_note:
        data = await frame_video_note(data)
    default_name = "photo.jpg" if tag == "img" else "video.mp4"
    src = await host.upload(data, filename=item.file_name or default_name, mime=mime_for(item))
    if not src:
        return None
    return {"tag": "figure", "children": [{"tag": tag, "attrs": {"src": src}}]}


async def publish_telegraph(
    doc: CapturedDoc,
    access_token: str | None = None,
    author_name: str = "formatter-bot",
) -> str:
    """Publish and return the page URL."""
    async with httpx.AsyncClient(timeout=60) as client:
        token = access_token or await _get_token(client, author_name)

        # Upload media up front, a few at a time, then lay the page out in message order.
        sem = asyncio.Semaphore(4)

        async def hosted(item: MediaItem) -> dict | None:
            async with sem:
                try:
                    return await _host_media(item)
                except Exception as e:  # one bad file never sinks the page
                    logger.warning(f"Telegraph media failed: {type(e).__name__}: {e}")
                    return None

        items = [item for b in doc.blocks for item in b.media]
        upload_results = await asyncio.gather(*(hosted(item) for item in items))
        hosted_nodes = dict(zip(map(id, items), upload_results, strict=True))

        nodes: list = []
        for b in doc.blocks:
            if b.text_plain and b.text_plain.strip():
                nodes.append({"tag": "p", "children": [b.text_plain.strip()]})
            for item in b.media:
                node = hosted_nodes.get(id(item))
                nodes.append(node or {"tag": "p", "children": [f"[{media_label(item)}]"]})

        if not nodes:
            nodes = [{"tag": "p", "children": ["(empty)"]}]

        r = await client.post(
            f"{_API}/createPage",
            data={
                "access_token": token,
                "title": (doc.display_title or "Captured messages")[:256],
                "author_name": author_name,
                "content": json.dumps(nodes),
                "return_content": "false",
            },
        )
        r.raise_for_status()
        j = r.json()
        if not j.get("ok"):
            raise RuntimeError(j.get("error", "telegraph error"))
        return j["result"]["url"]
