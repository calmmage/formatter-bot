"""/drive — admin-only Google Drive sign-in for the media archive.

The Drive token lives on the NAS (formatter-media), which archives every hosted photo and video
into Drive folder formatter-bot/<YYYY-MM>/. The bot only walks the admin through Google's device
sign-in: it shows the code, waits, and reports the connected account and free space.
"""

import asyncio
import os
import time

import httpx
from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message
from botspot.commands_menu import add_admin_command
from botspot.utils import send_safe
from botspot.utils.admin_filter import AdminFilter

router = Router()


def _nas() -> tuple:
    url, token = os.getenv("NAS_MEDIA_UPLOAD_URL"), os.getenv("NAS_MEDIA_TOKEN")
    return (url.rstrip("/"), {"Authorization": f"Bearer {token}"}) if url and token else (None, None)


def _tb(n) -> str:
    return f"{int(n) / 1024**4:.1f} TB"


def _status_text(s: dict) -> str:
    if not s.get("configured"):
        return "Drive: the Google sign-in client isn't set up on the NAS yet."
    if not s.get("connected"):
        return "Drive: not connected. /drive login to sign in."
    text = f"Drive: connected as <b>{s.get('email') or 'unknown account'}</b>."
    q = s.get("quota") or {}
    if q.get("limit"):
        text += f"\nFree: {_tb(int(q['limit']) - int(q.get('usage', 0)))} of {_tb(q['limit'])}."
    text += "\nEvery hosted photo and video is archived to formatter-bot/&lt;month&gt;/."
    return text


async def _call(method: str, path: str) -> dict:
    url, headers = _nas()
    async with httpx.AsyncClient(timeout=30) as client:
        r = await client.request(method, url + path, headers=headers)
        r.raise_for_status()
        return r.json()


@add_admin_command("drive", "Google Drive archive: status, login, logout")
@router.message(Command("drive"), AdminFilter())
async def drive_handler(message: Message, command: CommandObject) -> None:
    chat = message.chat.id
    if _nas()[0] is None:
        await send_safe(chat, "Media hosting isn't configured (NAS_MEDIA_UPLOAD_URL / NAS_MEDIA_TOKEN).")
        return
    arg = (command.args or "").strip().lower()
    try:
        if arg == "logout":
            await _call("POST", "/v1/drive/logout")
            await send_safe(chat, "Drive disconnected. Hosting on the NAS keeps working.")
            return
        if arg != "login":
            await send_safe(chat, _status_text(await _call("GET", "/v1/drive/status")))
            return
        login = await _call("POST", "/v1/drive/login")
    except httpx.HTTPError as e:
        await send_safe(chat, f"Drive: the NAS didn't answer ({type(e).__name__}).")
        return
    await send_safe(
        chat,
        f"Open {login['verification_url']} and enter the code <code>{login['user_code']}</code>.\n"
        "Sign in with the Google account that should keep the archive. I'll report back here.",
    )
    deadline = min(login["expires_at"], time.time() + 1800)
    while time.time() < deadline:
        await asyncio.sleep(5)
        try:
            s = await _call("GET", "/v1/drive/status")
        except httpx.HTTPError:
            continue
        if s.get("connected") and not s.get("pending"):
            await send_safe(chat, _status_text(s))
            return
        if not s.get("pending"):
            await send_safe(chat, f"Drive sign-in stopped: {s.get('error') or 'cancelled'}. /drive login to retry.")
            return
    await send_safe(chat, "Drive sign-in timed out. /drive login to retry.")
