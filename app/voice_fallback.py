"""Fallbacks for Telegram's VOICE_MESSAGES_FORBIDDEN restriction.

Telegram Premium users who restrict Privacy & Security -> Voice Messages cause Bot API
`sendVideoNote` and `sendVoice` calls to fail with `Bad Request: VOICE_MESSAGES_FORBIDDEN`.
Regular `sendVideo` and `sendAudio` are not restricted, so video notes are framed with the
Telegram circle overlay and sent as square videos, and voice notes are sent as audio.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile

from app.models import MediaItem
from app.renderers.circle import frame_video_note
from app.renderers.media import fetch_bytes


def is_voice_forbidden(exc: BaseException) -> bool:
    return isinstance(exc, TelegramBadRequest) and "voice_messages_forbidden" in str(exc).lower()


async def _chat_action(bot: Any, chat_id: int, action: str) -> None:
    fn = getattr(bot, "send_chat_action", None)
    if callable(fn):
        with contextlib.suppress(Exception):
            await fn(chat_id, action)


def _probe_video(src: Path, item: MediaItem) -> tuple[int, int, int | None]:
    width = item.width or 384
    height = item.height or 384
    duration = item.duration
    with contextlib.suppress(Exception):
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=width,height:format=duration",
                "-of",
                "json",
                str(src),
            ],
            text=True,
            timeout=15,
        )
        info = json.loads(out)
        streams = info.get("streams") or []
        if streams:
            width = int(streams[0].get("width") or width)
            height = int(streams[0].get("height") or height)
        dur = (info.get("format") or {}).get("duration")
        if dur is not None:
            duration = max(1, round(float(dur)))
    return width, height, duration


def _extract_thumb(src: Path, dst: Path) -> bytes | None:
    vf = "scale='min(320,iw)':'min(320,ih)':force_original_aspect_ratio=decrease"
    for seek in (["-ss", "0.1"], []):
        with contextlib.suppress(Exception):
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    *seek,
                    "-i",
                    str(src),
                    "-frames:v",
                    "1",
                    "-vf",
                    vf,
                    "-q:v",
                    "5",
                    str(dst),
                ],
                check=True,
                timeout=15,
            )
            if dst.exists() and 0 < dst.stat().st_size < 200 * 1024:
                return dst.read_bytes()
    return None


def _video_meta(data: bytes, item: MediaItem) -> tuple[int, int, int | None, bytes | None]:
    with tempfile.TemporaryDirectory(prefix="vmeta-") as tmp:
        src, thumb = Path(tmp) / "in.mp4", Path(tmp) / "thumb.jpg"
        src.write_bytes(data)
        width, height, duration = _probe_video(src, item)
        return width, height, duration, _extract_thumb(src, thumb)


def _ogg_to_m4a(data: bytes, fallback_name: str | None) -> tuple[bytes, str]:
    with tempfile.TemporaryDirectory(prefix="vvoice-") as tmp:
        src, dst = Path(tmp) / "in.ogg", Path(tmp) / "out.m4a"
        src.write_bytes(data)
        with contextlib.suppress(Exception):
            subprocess.run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-i",
                    str(src),
                    "-vn",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "96k",
                    "-movflags",
                    "+faststart",
                    str(dst),
                ],
                check=True,
                timeout=60,
            )
            if dst.exists() and dst.stat().st_size > 0:
                return dst.read_bytes(), "voice.m4a"
    return data, fallback_name or "voice.ogg"


async def send_video_note_as_video(bot: Any, chat_id: int, item: MediaItem) -> None:
    await _chat_action(bot, chat_id, "upload_video")
    raw = await fetch_bytes(item)
    if not raw:
        raise RuntimeError("Could not fetch video note bytes for fallback")
    framed = await frame_video_note(raw)
    width, height, duration, thumb = await asyncio.to_thread(_video_meta, framed, item)
    extra: dict[str, Any] = {"supports_streaming": True}
    if width and height:
        extra["width"] = width
        extra["height"] = height
    if duration:
        extra["duration"] = duration
    if thumb:
        extra["thumbnail"] = BufferedInputFile(thumb, filename="thumb.jpg")
    video_file = BufferedInputFile(framed, filename=item.file_name or "video_note.mp4")
    await bot.send_video(chat_id, video_file, **extra)


async def send_voice_as_audio(bot: Any, chat_id: int, item: MediaItem, **kw: Any) -> None:
    await _chat_action(bot, chat_id, "upload_voice")
    raw = await fetch_bytes(item)
    if not raw:
        raise RuntimeError("Could not fetch voice bytes for fallback")
    audio_bytes, filename = await asyncio.to_thread(_ogg_to_m4a, raw, item.file_name)
    extra = dict(kw)
    if item.duration:
        extra["duration"] = item.duration
    await bot.send_audio(
        chat_id,
        BufferedInputFile(audio_bytes, filename=filename),
        title="Voice message",
        **extra,
    )
