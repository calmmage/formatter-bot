"""Quiet feeds: a Telegram channel per area, one post a week, everything else a silent comment under it.

Petr, 8 Dec 2026: «instead of sending the reports through Calmmage bot … create a new channel. To the
channel, send only one post a week, and then everything else, notifications and stuff, are comments to
that post» · «have channels be the source of information, and like don't ever have the stuff that's
piling up … make sure it's only like rarely that I get, so that it's discoverable if I need to, but
non-intrusive otherwise».

A feed = channel + its linked comments group, ids in ``~/calm/config/tg-feeds.json`` (no secrets; the
bot token is named by ``token_key``). The week starts Monday 08:00 local: the first report after that
posts this week's channel post (the only one that may notify), Telegram copies it into the comments
group, and every report that week replies to that copy silently. Old weeks go by the chats' own
auto-delete timer (set at creation, ``scripts/feeds_setup.py``).

    target = feeds.target("ai-quotas", token)            # None: feed not configured → old route
    api("sendMessage", {**target.fields(), "text": html, "parse_mode": "HTML"})
"""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .transport import http_api

CONFIG = Path(os.environ.get("CALM_TG_FEEDS_CONFIG") or Path.home() / "calm/config/tg-feeds.json")
STATE = Path(os.environ.get("CALM_TG_FEEDS_STATE") or Path.home() / ".local/state/tg-feeds")
WEEK_STARTS = (0, 8)  # Monday 08:00 local: a Monday-night alert still joins last week's thread
FIND_TRIES = 12  # ~12 s for Telegram to copy the channel post into the comments group

# (caption HTML, PNG bytes or None, notify?) for this week's channel post.
Anchor = Callable[[datetime], tuple[str, bytes | None, bool]]


@dataclass(frozen=True)
class Target:
    token: str
    chat_id: int  # the comments group
    reply_to: int  # this week's post, as copied into the group

    def fields(self) -> dict:
        """Extra Bot API fields: send into the group, as a comment, without a sound."""
        return {"chat_id": self.chat_id, "disable_notification": True,
                "reply_parameters": {"message_id": self.reply_to, "allow_sending_without_reply": True}}

    def form_fields(self) -> dict[str, str]:
        """The same for urlencoded / multipart senders (nested values as JSON strings)."""
        return {k: json.dumps(v) if isinstance(v, (dict, bool)) else str(v) for k, v in self.fields().items()}


def feed(name: str) -> dict | None:
    """The feed's config, or None when absent (callers keep their old route)."""
    try:
        doc = json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return None
    found = (doc.get("feeds") or {}).get(name)
    return found if isinstance(found, dict) and found.get("channel") and found.get("group") else None


def token_for(name: str) -> str:
    """The feed bot's token: the environment, else the keys store when this interpreter has it."""
    conf = feed(name) or {}
    key = conf.get("token_key") or "CALM_FEEDS_BOT_TOKEN"
    if os.environ.get(key):
        return os.environ[key].strip()
    with contextlib.suppress(Exception):
        from keys.compat import resolve  # type: ignore[import-not-found]  # owner Macs only

        return (resolve(key) or "").strip()
    return ""


def week_start(now: datetime | None = None) -> datetime:
    local = (now or datetime.now()).astimezone()
    day, hour = WEEK_STARTS
    start = (local - timedelta(days=(local.weekday() - day) % 7)).replace(hour=hour, minute=0, second=0, microsecond=0)
    return start if start <= local else start - timedelta(days=7)


def default_anchor(title: str) -> Anchor:
    """A quiet text post for feeds without their own weekly snapshot."""
    return lambda start: (f"<b>{title}</b> · week of {start:%-d %b}\nReports this week are in the comments.", None, False)


def _state(name: str) -> Path:
    return STATE / f"{name}.json"


def _cached(name: str, start: datetime) -> int | None:
    with contextlib.suppress(OSError, ValueError):
        doc = json.loads(_state(name).read_text())
        if doc.get("week") == start.date().isoformat():
            return int(doc["group_msg"])
    return None


def _pinned(api, group: int, start: datetime) -> int | None:
    """This week's post from the group's pin (set below): works for a process on another Mac too."""
    pin = (api("getChat", {"chat_id": group}).get("result") or {}).get("pinned_message") or {}
    if pin.get("is_automatic_forward") and pin.get("date", 0) >= start.timestamp():
        return int(pin["message_id"])
    return None


def _copy_in_group(api, group: int, channel_msg: int) -> int | None:
    """Telegram's automatic copy of the channel post in the comments group (never confirms updates)."""
    for _ in range(FIND_TRIES):
        for upd in api("getUpdates", {"allowed_updates": ["message"], "timeout": 0}).get("result") or []:
            msg = upd.get("message") or {}
            origin = msg.get("forward_origin") or {}
            same = origin.get("message_id") or msg.get("forward_from_message_id")
            if msg.get("chat", {}).get("id") == group and msg.get("is_automatic_forward") and same == channel_msg:
                return int(msg["message_id"])
        time.sleep(1)
    return None


def send_photo(token: str, fields: dict, png: bytes) -> dict:
    """sendPhoto with multipart upload; ``fields`` as for http_api (nested values JSON-encoded)."""
    boundary = "feed" + os.urandom(12).hex()
    body = bytearray()
    for key, value in fields.items():
        text = json.dumps(value) if isinstance(value, (dict, list, bool)) else str(value)
        body += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{text}\r\n'.encode()
    body += (f'--{boundary}\r\nContent-Disposition: form-data; name="photo"; filename="week.png"\r\n'
             "Content-Type: image/png\r\n\r\n").encode() + png + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendPhoto", data=bytes(body),
                                 headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read() or b"{}")
    except (OSError, ValueError) as exc:
        return {"ok": False, "description": f"network: {type(exc).__name__}"}


def _post_anchor(api, token: str, conf: dict, start: datetime, anchor: Anchor) -> int | None:
    caption, png, notify = anchor(start)
    fields = {"chat_id": conf["channel"], "parse_mode": "HTML", "disable_notification": not notify}
    sent = (send_photo(token, {**fields, "caption": caption[:1024]}, png) if png
            else api("sendMessage", {**fields, "text": caption[:4096], "link_preview_options": {"is_disabled": True}}))
    if not sent.get("ok"):
        return None
    copy = _copy_in_group(api, conf["group"], sent["result"]["message_id"])
    if copy:
        api("pinChatMessage", {"chat_id": conf["group"], "message_id": copy, "disable_notification": True})
    return copy


def target(name: str, token: str = "", *, anchor: Anchor | None = None, now: datetime | None = None) -> Target | None:
    """Where this report goes: a silent comment under this week's post. None → use the old route."""
    conf = feed(name)
    token = token or token_for(name)
    if not conf or not token:
        return None
    start, group = week_start(now), int(conf["group"])
    found = _cached(name, start)
    if found is None:
        STATE.mkdir(parents=True, exist_ok=True)
        with open(_state(name).with_suffix(".lock"), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # two reports at 08:00 Monday make one post, not two
            api = http_api(token)
            found = _cached(name, start) or _pinned(api, group, start)
            if found is None:
                found = _post_anchor(api, token, conf, start, anchor or default_anchor(conf.get("title") or name))
            if found is not None:
                _state(name).write_text(json.dumps({"week": start.date().isoformat(), "group_msg": found}))
    return Target(token, group, found) if found is not None else None
