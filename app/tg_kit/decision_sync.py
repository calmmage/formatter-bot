"""Dual-mode client for global Calm Questions and server-push Telegram surface sync.

Works identically from Main Mac (local `questions` module / 127.0.0.1:8796) and remote Macs
like Mac mini (over Tailscale HTTPS `https://questions.tail845ace.ts.net`), while staying
strictly offline inside pytest unless an explicit `api_url` or `api_factory` is passed.
"""
from __future__ import annotations

import json
import logging
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .memory import send_card
from .transport import Api, http_api

LOG = logging.getLogger("tg_kit.decision_sync")

CALM = Path.home() / "calm"
DEFAULT_API_URL = os.environ.get("CALM_QUESTIONS_API_URL", "https://questions.tail845ace.ts.net").rstrip("/")
LOCAL_QUESTIONS_DIR = CALM / "knowledge-base/questions"
QUESTIONS_TOOL_DIR = CALM / "framework/tools/questions"
REGISTRY_PATH = CALM / "projects/p-telegram-bots/registry.yaml"
VAULT_TOOL_DIR = CALM / "framework/tools/vault"
NOTIFY_STATE_DIR = CALM / "state/calm-notifications"
QID_RE = re.compile(r"^[a-z0-9-]{4,80}$")


def surface_key_of(bot_id: str | int, chat_id: int, message_id: int) -> str:
    return f"{bot_id}:{chat_id}:{message_id}"


def _load_local_questions() -> Any | None:
    if os.environ.get("PA_NODE") == "mini":
        return None
    if not (QUESTIONS_TOOL_DIR / "questions.py").is_file():
        return None
    if str(QUESTIONS_TOOL_DIR) not in sys.path:
        sys.path.insert(0, str(QUESTIONS_TOOL_DIR))
    import importlib
    return importlib.import_module("questions")


def _use_local(api_url: str | None, questions_mod: Any | None) -> Any | None:
    if questions_mod is not None:
        return questions_mod
    if api_url:
        return None
    if os.environ.get("PA_NODE") == "mini":
        return None
    return _load_local_questions()


def _http_json(url: str, payload: dict[str, Any] | None = None, *, timeout: float = 8.0) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _validate_qid(qid: str) -> str:
    clean = str(qid or "").strip()
    if not QID_RE.fullmatch(clean):
        raise ValueError(f"Invalid question id: {qid!r}")
    return clean


def publish_question(
    payload: dict[str, Any],
    *,
    api_url: str | None = None,
    questions_mod: Any | None = None,
    emit_notification: bool = True,
    urgency: str = "now",
) -> dict[str, Any]:
    """Create or upsert a bot/agent decision card in global Questions."""
    mod = _use_local(api_url, questions_mod)
    if mod is not None:
        if hasattr(mod, "upsert_bot_question"):
            kw: dict[str, Any] = {"emit_notification": emit_notification}
            if _accepts_kw(mod.upsert_bot_question, "urgency"):
                kw["urgency"] = urgency
            return mod.upsert_bot_question(payload, **kw)
        return mod.new_question(payload, emit_notification=emit_notification)
    if os.environ.get("PYTEST_CURRENT_TEST") and not api_url:
        raise RuntimeError("Refusing live Questions HTTP call inside pytest without api_url")
    base = (api_url or DEFAULT_API_URL).rstrip("/")
    body = {**payload, "emit_notification": emit_notification, "urgency": urgency}
    return _http_json(f"{base}/api/questions", body)


def get_question(qid: str, *, api_url: str | None = None, questions_mod: Any | None = None) -> dict[str, Any] | None:
    """Fetch a question card by ID, or None if missing."""
    clean = _validate_qid(qid)
    mod = _use_local(api_url, questions_mod)
    if mod is not None:
        try:
            return mod.load(clean)
        except FileNotFoundError:
            return None
    if os.environ.get("PYTEST_CURRENT_TEST") and not api_url:
        return None
    base = (api_url or DEFAULT_API_URL).rstrip("/")
    try:
        return _http_json(f"{base}/api/questions/{clean}")
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            return None
        raise


def register_surface(
    qid: str,
    surface: dict[str, Any],
    *,
    api_url: str | None = None,
    questions_mod: Any | None = None,
) -> dict[str, Any] | None:
    """Attach a Telegram bot message surface onto a Questions card for push-close sync."""
    clean = _validate_qid(qid)
    entry = {
        "sent_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "closed": False,
        **surface,
    }
    mod = _use_local(api_url, questions_mod)
    if mod is not None:
        if hasattr(mod, "register_surface"):
            return mod.register_surface(clean, entry)
        with mod.locked():
            card = mod.load(clean)
            _merge_surface(card, entry)
            mod.save(card)
            return card
    if os.environ.get("PYTEST_CURRENT_TEST") and not api_url:
        return None
    base = (api_url or DEFAULT_API_URL).rstrip("/")
    return _http_json(f"{base}/api/questions/{clean}/surface", entry)


def _merge_surface(card: dict[str, Any], surface: dict[str, Any]) -> None:
    surfaces = [s for s in (card.get("telegram_surfaces") or []) if isinstance(s, dict)]
    key = str(surface.get("surface_key") or "")
    if key:
        surfaces = [s for s in surfaces if str(s.get("surface_key") or "") != key]
    surfaces.append(surface)
    card["telegram_surfaces"] = surfaces[-20:]


def answer_question(
    qid: str,
    option: str | None = None,
    comment: str = "",
    *,
    channel: str = "telegram_bot",
    surface_key: str | None = None,
    action_digest: str | None = None,
    api_url: str | None = None,
    questions_mod: Any | None = None,
) -> dict[str, Any]:
    """Answer a question card in global Questions and sync other surfaces."""
    clean = _validate_qid(qid)
    mod = _use_local(api_url, questions_mod)
    if mod is not None:
        kwargs: dict[str, Any] = {"channel": channel}
        if action_digest is not None:
            kwargs["action_digest"] = action_digest
        if surface_key is not None and _accepts_kw(mod.answer, "surface_key"):
            kwargs["surface_key"] = surface_key
        return mod.answer(clean, option, comment, **kwargs)
    if os.environ.get("PYTEST_CURRENT_TEST") and not api_url:
        raise RuntimeError("Refusing live Questions HTTP call inside pytest without api_url")
    base = (api_url or DEFAULT_API_URL).rstrip("/")
    body: dict[str, Any] = {"option": option, "comment": comment, "channel": channel}
    if action_digest is not None:
        body["action_digest"] = action_digest
    if surface_key:
        body["surface_key"] = surface_key
    return _http_json(f"{base}/api/questions/{clean}/answer", body)


def drop_question(
    qid: str,
    reason: str,
    *,
    by: str = "telegram_bot",
    surface_key: str | None = None,
    api_url: str | None = None,
    questions_mod: Any | None = None,
) -> dict[str, Any] | None:
    """Drop an open question card in global Questions."""
    clean = _validate_qid(qid)
    mod = _use_local(api_url, questions_mod)
    if mod is not None:
        kwargs: dict[str, Any] = {"reason": reason, "by": by}
        if surface_key is not None and _accepts_kw(mod.set_status, "exclude_surface"):
            kwargs["exclude_surface"] = surface_key
        try:
            return mod.set_status(clean, "dropped", **kwargs)
        except FileNotFoundError:
            return None
    if os.environ.get("PYTEST_CURRENT_TEST") and not api_url:
        return None
    base = (api_url or DEFAULT_API_URL).rstrip("/")
    body: dict[str, Any] = {"status": "dropped", "reason": reason, "by": by}
    if surface_key:
        body["surface_key"] = surface_key
    try:
        return _http_json(f"{base}/api/questions/{clean}/status", body)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 404):
            return None
        raise


def _accepts_kw(fn: Callable[..., Any], name: str) -> bool:
    import inspect
    return name in inspect.signature(fn).parameters


def _registry_entry(bot_username: str) -> dict[str, str]:
    if not bot_username or not REGISTRY_PATH.is_file():
        return {}
    clean = bot_username.lstrip("@").strip()
    try:
        text = REGISTRY_PATH.read_text(encoding="utf-8")
    except OSError:
        return {}
    found = re.search(rf"(?m)^- username:\s*{re.escape(clean)}\s*$", text)
    if not found:
        return {}
    rest = text[found.end():]
    nxt = re.search(r"(?m)^- username:", rest)
    block = rest[: nxt.start()] if nxt else rest
    out: dict[str, str] = {}
    for field in ("token_key", "token_path", "token_scope", "bot_id"):
        m = re.search(rf"(?m)^  {field}:\s*(\S+)\s*$", block)
        if m:
            out[field] = m.group(1).strip("'\"")
    return out


def _calm_key_get(key_name: str, scope: str = "") -> str | None:
    if not key_name:
        return None
    if os.environ.get(key_name):
        return os.environ[key_name].strip()
    if str(VAULT_TOOL_DIR) not in sys.path:
        sys.path.insert(0, str(VAULT_TOOL_DIR))
    try:
        import importlib
        keys_mod = importlib.import_module("keys")
        val = (
            keys_mod.resolve(key_name, scope=scope, consumer="tg-kit:decision-sync")
            if scope
            else keys_mod.resolve(key_name, consumer="tg-kit:decision-sync")
        )
        if val:
            return str(val).strip()
        if scope:
            val = keys_mod.resolve(key_name, consumer="tg-kit:decision-sync")
            return str(val).strip() if val else None
    except Exception:
        return None
    return None


def resolve_bot_token(token_key: str = "", bot_username: str = "", token_path: str = "") -> str | None:
    """Resolve a Telegram bot token safely from env, calm-keys, or token_path without logging it."""
    reg = _registry_entry(bot_username) if bot_username else {}
    key = token_key or reg.get("token_key", "")
    scope = reg.get("token_scope", "")
    if key:
        val = _calm_key_get(key, scope=scope)
        if val:
            return val
    raw_path = token_path or reg.get("token_path", "")
    if raw_path:
        p = Path(raw_path).expanduser()
        if p.is_file():
            text = p.read_text(encoding="utf-8", errors="replace").strip()
            if ":" in text and "\n" not in text:
                return text
            if key:
                m = re.search(rf"(?m)^{re.escape(key)}\s*=\s*['\"]?([^\s'\"]+)", text)
                if m:
                    return m.group(1)
    return None


def _is_not_modified(res: dict[str, Any]) -> bool:
    desc = str(res.get("description") or "").lower()
    return "message is not modified" in desc or "message to edit not found" in desc


def close_telegram_surfaces(
    card: dict[str, Any],
    *,
    exclude_surface: str | None = None,
    token_resolver: Callable[[dict[str, Any]], str | None] | None = None,
    api_factory: Callable[[dict[str, Any], str], Api] | None = None,
) -> list[str]:
    """Push-edit every open Telegram bot card attached to `card` once it leaves status 'open'."""
    if card.get("status") == "open":
        return []
    if os.environ.get("PYTEST_CURRENT_TEST") and api_factory is None and os.environ.get("TG_KIT_TEST_SYNC") != "1":
        return []
    from .decision_store import mark_binding_closed
    from .decisions import render_closed_card

    closed_keys: list[str] = []
    for surface in card.get("telegram_surfaces") or []:
        if not isinstance(surface, dict) or surface.get("closed"):
            continue
        chat_id = int(surface.get("chat_id") or 0)
        message_id = int(surface.get("message_id") or 0)
        bot_id = str(surface.get("bot_id") or surface.get("bot_username") or "")
        skey = str(surface.get("surface_key") or surface_key_of(bot_id, chat_id, message_id))
        if not chat_id or not message_id:
            continue
        if exclude_surface and skey == exclude_surface:
            surface["closed"] = True
            mark_binding_closed(bot_id, chat_id, message_id)
            continue
        token = (
            token_resolver(surface)
            if token_resolver is not None
            else resolve_bot_token(
                str(surface.get("token_key") or ""),
                str(surface.get("bot_username") or ""),
                str(surface.get("token_path") or ""),
            )
        )
        if not token and api_factory is None:
            continue
        api = api_factory(surface, token or "") if api_factory is not None else http_api(token or "")
        closed_html = render_closed_card(card, where=str(surface.get("where") or ""))
        try:
            res = send_card(api, bot_id, chat_id, closed_html, message_id=message_id, markup={"inline_keyboard": []})
        except Exception as exc:
            LOG.warning("Failed to close Telegram surface %s for %s: %s", skey, card.get("id"), type(exc).__name__)
            continue
        if res.get("ok") or _is_not_modified(res):
            surface["closed"] = True
            mark_binding_closed(bot_id, chat_id, message_id)
            closed_keys.append(skey)
    return closed_keys
