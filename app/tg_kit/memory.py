"""Cards with buttons remember their HTML, so a working click can grey that button and light the next.

Petr, 1 Dec 2026: «IF I CLICK A BUTTON AND IT WORKS -> MAKE IT GREYED OUT DIM, SMALLER (still functional)
and some other button bright.»
Send: `send_card(api, bot_id, chat_id, html)` / `await asend_card(bot.token, chat_id, html)`.
Click worked: `mark_done(api, bot_id, chat_id, message_id, data)` / `await amark_done(bot.token, ...)`.
Store: one SQLite per host, `~/.local/state/tg-kit/cards.sqlite` (TG_KIT_CARDS overrides; under pytest a temp file).
"""
from __future__ import annotations

import asyncio
import os
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from .buttons import mark_done_html
from .rich_format import deliver
from .transport import Api, http_api


def _db_path() -> Path:
    if os.environ.get("TG_KIT_CARDS"):
        return Path(os.environ["TG_KIT_CARDS"])
    if os.environ.get("PYTEST_CURRENT_TEST"):  # 1 Dec 2026: bots' tests had left 300+ Mock/TEST/FIXTURE rows in the live store
        return Path(tempfile.gettempdir()) / f"tg-kit-test-cards-{os.getpid()}.sqlite"
    return Path.home() / ".local/state/tg-kit/cards.sqlite"


def _db() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS cards (bot TEXT, chat INTEGER, msg INTEGER, html TEXT,"
               " PRIMARY KEY (bot, chat, msg))")
    return db


def remember(bot_id: str | int, chat_id: int, message_id: int, html: str) -> None:
    with closing(_db()) as db, db:
        db.execute("INSERT OR REPLACE INTO cards VALUES (?, ?, ?, ?)", (str(bot_id), chat_id, message_id, html))


def recall(bot_id: str | int, chat_id: int, message_id: int) -> str | None:
    with closing(_db()) as db:
        row = db.execute("SELECT html FROM cards WHERE bot = ? AND chat = ? AND msg = ?",
                         (str(bot_id), chat_id, message_id)).fetchone()
    return row[0] if row else None


def send_card(api: Api, bot_id: str | int, chat_id: int, html: str, **kw) -> dict:
    """`deliver` + remember the card (sends and in-place edits alike)."""
    kw.setdefault("bot_id", bot_id)
    res = deliver(api, chat_id, html, **kw)
    msg = (res.get("result") or {}).get("message_id") if isinstance(res.get("result"), dict) else kw.get("message_id")
    if res.get("ok") and msg:
        remember(bot_id, chat_id, msg, html)
    return res


def mark_done(api: Api, bot_id: str | int, chat_id: int, message_id: int, data: str, **kw) -> dict:
    """The click on `data` worked: grey it (`link` style, still works), light the next, edit in place."""
    html = recall(bot_id, chat_id, message_id)
    if html is None:
        return {"ok": False, "description": "card not remembered: send it with send_card"}
    return send_card(api, bot_id, chat_id, mark_done_html(html, data), message_id=message_id, **kw)


def _bot_id(token: str) -> str:
    return token.split(":", 1)[0]


async def asend_card(token: str, chat_id: int, html: str, **kw) -> dict:
    return await asyncio.to_thread(send_card, http_api(token), _bot_id(token), chat_id, html, **kw)


async def amark_done(token: str, chat_id: int, message_id: int, data: str, **kw) -> dict:
    return await asyncio.to_thread(mark_done, http_api(token), _bot_id(token), chat_id, message_id, data, **kw)
