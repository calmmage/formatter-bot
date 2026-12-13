"""Bot API adapters for `deliver`: any bot (aiogram, raw HTTP, scripts) sends Lev's card the same way.

`http_api(token)` is the sync `api(method, payload)` that `deliver` takes (stdlib only, one wait on 429).
`adeliver(token, ...)` runs `deliver` off the event loop for async bots (aiogram: `bot.token`).
"""
from __future__ import annotations

import asyncio
import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable

from .rich_format import deliver

Api = Callable[[str, dict], dict]


def _post(token: str, method: str, payload: dict, timeout: float) -> dict:
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:  # Telegram answers errors with a JSON body
        try:
            return json.loads(exc.read() or b"{}")
        except ValueError:
            return {"ok": False, "description": f"http {exc.code}"}


class _HttpApi:
    def __init__(self, token: str, timeout: float = 40) -> None:
        self._token = token
        self._timeout = timeout
        self.bot_id = token.split(":", 1)[0]

    def __call__(self, method: str, payload: dict | None = None) -> dict:
        data: dict = {}
        for _ in range(2):
            try:
                data = _post(self._token, method, payload or {}, self._timeout)
            except (OSError, ValueError) as exc:
                return {"ok": False, "description": f"network: {type(exc).__name__}"}
            pause = (data.get("parameters") or {}).get("retry_after")
            if data.get("ok") or not pause or pause > 30:
                break
            time.sleep(pause + 0.5)
        if not data.get("ok"):
            data["description"] = str(data.get("description") or "").replace(self._token, "[token]")
        return data


def http_api(token: str, timeout: float = 40) -> Api:
    """-> `api(method, payload)` returning Telegram's own answer; network failures read the same way."""
    return _HttpApi(token, timeout)


async def adeliver(token: str, chat_id: int | None, text: str, **kw) -> dict:
    """`deliver` for async bots: `await adeliver(bot.token, chat_id, html, message_id=...)`."""
    kw.setdefault("bot_id", token.split(":", 1)[0])
    return await asyncio.to_thread(deliver, http_api(token), chat_id, text, **kw)
