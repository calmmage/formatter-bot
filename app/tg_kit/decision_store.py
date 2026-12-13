"""SQLite bindings for Telegram decision cards and pending write-in replies."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from typing import Any

from .memory import _db_path


def surface_token(qid: str) -> str:
    return hashlib.sha256(str(qid).encode("utf-8")).hexdigest()[:12]


def _db() -> sqlite3.Connection:
    path = _db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute(
        """CREATE TABLE IF NOT EXISTS decisions (
            bot TEXT NOT NULL,
            chat INTEGER NOT NULL,
            msg INTEGER NOT NULL,
            qid TEXT NOT NULL,
            token TEXT NOT NULL,
            prefix TEXT NOT NULL,
            where_label TEXT NOT NULL DEFAULT '',
            options_json TEXT NOT NULL DEFAULT '[]',
            closed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (bot, chat, msg)
        )"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS pending_write_in (
            bot TEXT NOT NULL,
            chat INTEGER NOT NULL,
            prompt_msg INTEGER NOT NULL,
            orig_msg INTEGER NOT NULL,
            qid TEXT NOT NULL,
            option_key TEXT NOT NULL,
            prefix TEXT NOT NULL,
            where_label TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (bot, chat, prompt_msg)
        )"""
    )
    return db


def _row_to_binding(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "bot": row["bot"],
        "chat": row["chat"],
        "msg": row["msg"],
        "qid": row["qid"],
        "token": row["token"],
        "prefix": row["prefix"],
        "where": row["where_label"],
        "options": json.loads(row["options_json"] or "[]"),
        "closed": bool(row["closed"]),
    }


def remember_decision(
    bot_id: str | int,
    chat_id: int,
    message_id: int,
    *,
    qid: str,
    prefix: str,
    where: str = "",
    options: list[dict[str, Any]] | None = None,
) -> None:
    tok = surface_token(qid)
    payload = json.dumps(options or [], ensure_ascii=False)
    with closing(_db()) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO decisions VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (str(bot_id), int(chat_id), int(message_id), qid, tok, prefix, where, payload),
        )


def recall_decision(bot_id: str | int, chat_id: int, message_id: int) -> dict[str, Any] | None:
    with closing(_db()) as db:
        row = db.execute(
            "SELECT * FROM decisions WHERE bot=? AND chat=? AND msg=?",
            (str(bot_id), int(chat_id), int(message_id)),
        ).fetchone()
    return _row_to_binding(row) if row else None


def recall_by_token(bot_id: str | int, chat_id: int, token: str, prefix: str = "") -> dict[str, Any] | None:
    with closing(_db()) as db:
        if prefix:
            row = db.execute(
                "SELECT * FROM decisions WHERE bot=? AND chat=? AND token=? AND prefix=? ORDER BY msg DESC LIMIT 1",
                (str(bot_id), int(chat_id), token, prefix),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT * FROM decisions WHERE bot=? AND chat=? AND token=? ORDER BY msg DESC LIMIT 1",
                (str(bot_id), int(chat_id), token),
            ).fetchone()
    return _row_to_binding(row) if row else None


def mark_binding_closed(bot_id: str | int, chat_id: int, message_id: int) -> None:
    with closing(_db()) as db, db:
        db.execute(
            "UPDATE decisions SET closed=1 WHERE bot=? AND chat=? AND msg=?",
            (str(bot_id), int(chat_id), int(message_id)),
        )
        db.execute(
            "DELETE FROM pending_write_in WHERE bot=? AND chat=? AND orig_msg=?",
            (str(bot_id), int(chat_id), int(message_id)),
        )


def save_write_in(
    bot_id: str | int,
    chat_id: int,
    prompt_msg: int,
    orig_msg: int,
    qid: str,
    option_key: str,
    prefix: str,
    where: str,
) -> None:
    with closing(_db()) as db, db:
        db.execute(
            "INSERT OR REPLACE INTO pending_write_in VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (str(bot_id), int(chat_id), int(prompt_msg), int(orig_msg), qid, option_key, prefix, where),
        )


def pop_write_in(bot_id: str | int, chat_id: int, prompt_msg: int) -> dict[str, Any] | None:
    with closing(_db()) as db, db:
        row = db.execute(
            "SELECT * FROM pending_write_in WHERE bot=? AND chat=? AND prompt_msg=?",
            (str(bot_id), int(chat_id), int(prompt_msg)),
        ).fetchone()
        if not row:
            return None
        db.execute(
            "DELETE FROM pending_write_in WHERE bot=? AND chat=? AND prompt_msg=?",
            (str(bot_id), int(chat_id), int(prompt_msg)),
        )
    return dict(row)
