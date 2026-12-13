"""Instant Lev-formatted Telegram decision cards with inline buttons and global Questions sync.

Any Telegram bot or agent entering a «жду решения Пети» state sends a card immediately in
THAT bot via `send_decision_card(...)`. Taps (`handle_decision_callback`) and write-in replies
(`handle_write_in_reply`) immediately answer the global Questions card, clear buttons, and
close sibling surfaces; external answers in Questions/widget/terminal immediately edit the
Telegram card via `decision_sync.close_telegram_surfaces` and `sync_surface`.
"""
from __future__ import annotations

import contextlib
import html
from collections.abc import Callable
from typing import Any

from . import buttons as B
from .decision_store import (
    mark_binding_closed,
    pop_write_in,
    recall_by_token,
    recall_decision,
    remember_decision,
    save_write_in,
    surface_token,
)
from .decision_sync import (
    DEFAULT_API_URL,
    answer_question,
    drop_question,
    get_question,
    publish_question,
    register_surface,
    surface_key_of,
)
from .memory import send_card
from .rich_format import deliver
from .transport import Api

DEFAULT_OWNER = 291560340
QUESTIONS_WEB_URL = "https://questions.tail845ace.ts.net"
WRITE_IN_PROMPT_PREFIX = "Свой ответ на решение:"

CHANNEL_LABELS = {
    "telegram_bot": "Telegram",
    "telegram": "Calm Notifications",
    "telegram_urgent": "Telegram Urgent",
    "widget": "виджет",
    "web": "Questions",
    "cli": "терминал",
}


def _trim_label(text: str, limit: int = 44) -> str:
    clean = " ".join(str(text or "").split())
    return clean if len(clean) <= limit else clean[: limit - 1].rstrip() + "…"


def _format_context(context: str, extra: str = "") -> str:
    parts = [p.strip() for p in (context, extra) if p and p.strip()]
    if not parts:
        return ""
    body = "\n\n".join(parts)[:1800]
    if len(body) > 240 or body.count("\n") >= 4:
        return f"<blockquote expandable>{html.escape(body)}</blockquote>"
    return "".join(f"<p>{html.escape(line)}</p>" for line in body.splitlines() if line.strip())


def render_open_card(
    card: dict[str, Any],
    *,
    prefix: str = "dec",
    where: str = "",
    extra: str = "",
    link_url: str = "",
    show_link: bool = True,
) -> str:
    """Render an open decision card in Lev's Telegram HTML format with inline button rows."""
    title = html.escape(str(card.get("title") or "Нужно решение")[:180])
    pieces = [f"<p><b>{{question}} {title}</b></p>"]
    if where:
        pieces.append(f"<p><i>{html.escape(where[:120])}</i></p>")
    ctx_html = _format_context(str(card.get("context") or ""), extra)
    if ctx_html:
        pieces.append(ctx_html)
    tok = surface_token(str(card.get("id") or ""))
    specs = []
    for idx, opt in enumerate(card.get("options") or []):
        label = _trim_label(str(opt.get("label") or opt.get("key") or f"Вариант {idx + 1}"))
        icon = "edit" if opt.get("write_in") else ("check" if idx == 0 else None)
        specs.append(B.spec(label, data=f"{prefix}:{tok}:{idx}", icon=icon))
    if show_link and card.get("id"):
        url = link_url or f"{QUESTIONS_WEB_URL}/#{card['id']}"
        specs.append(B.spec("Открыть в Questions", url=url, icon="link"))
    if specs:
        pieces.append("<p>⠀</p>")
        pieces.append("".join(B.row_html(row) for row in B.rows(specs)))
    return "".join(pieces)


def _answer_summary(card: dict[str, Any]) -> tuple[str, str]:
    status = str(card.get("status") or "closed")
    if status == "answered":
        ans = card.get("answer") or {}
        opt_key = ans.get("option") or ""
        comment = (ans.get("comment") or "").strip()
        opts = card.get("options") or []
        picked = next((str(o.get("label") or opt_key) for o in opts if o.get("key") == opt_key), opt_key)
        text = f"{picked} — {comment}" if picked and comment else (picked or comment or "Принято")
        ch = CHANNEL_LABELS.get(str(ans.get("channel") or ""), "")
        suffix = f" ({ch})" if ch else ""
        return "check", f"<b>Ответ:</b> {html.escape(text[:280])}{html.escape(suffix)}"
    raw_meta = card.get(status)
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    reason = str(meta.get("reason") or ("Отложено" if status == "later" else "Вопрос закрыт"))
    return "info", f"<b>Закрыто:</b> {html.escape(reason[:280])}"


def render_closed_card(card: dict[str, Any], *, where: str = "", chosen_line: str = "") -> str:
    """Render the resolved Telegram decision card (no buttons, clean status summary)."""
    icon, default_line = _answer_summary(card)
    title = html.escape(str(card.get("title") or "Решение")[:180])
    pieces = [f"<p><b>{{{icon}}} {title}</b></p>"]
    if where:
        pieces.append(f"<p><i>{html.escape(where[:120])}</i></p>")
    line = f"<b>{html.escape(chosen_line[:280])}</b>" if chosen_line else default_line
    pieces.append(f"<p>{line}</p>")
    return "".join(pieces)


def is_decision_reply_message(message: dict[str, Any], prefixes: tuple[str, ...] = ("dec:", "bdec:", "goal:")) -> bool:
    """Stateless check for cross-host relays: is `message` replying to a Telegram decision card or write-in prompt?"""
    replied = message.get("reply_to_message") or {}
    if not replied:
        return False
    text = str(replied.get("text") or replied.get("caption") or "")
    if text.startswith(WRITE_IN_PROMPT_PREFIX):
        return True
    kb = (replied.get("reply_markup") or {}).get("inline_keyboard") or []
    for row in kb:
        for btn in row:
            cb = str((btn or {}).get("callback_data") or "")
            if any(cb.startswith(p) for p in prefixes):
                return True
    return False


def send_decision_card(
    api: Api,
    bot_id: str | int,
    chat_id: int,
    card: dict[str, Any],
    *,
    prefix: str = "dec",
    where: str = "",
    extra: str = "",
    reply_to: int | None = None,
    message_id: int | None = None,
    token_key: str = "",
    bot_username: str = "",
    link_url: str = "",
    show_link: bool = True,
    api_url: str | None = None,
    questions_mod: Any | None = None,
    register: bool = True,
) -> dict[str, Any]:
    """Send an instant Lev-formatted inline-button decision card and bind it to global Questions."""
    card_html = render_open_card(card, prefix=prefix, where=where, extra=extra, link_url=link_url, show_link=show_link)
    res = send_card(api, bot_id, chat_id, card_html, reply_to=reply_to, message_id=message_id, buttons_inside=True)
    result_obj = res.get("result")
    mid = result_obj.get("message_id") if isinstance(result_obj, dict) else message_id
    qid = str(card.get("id") or "")
    skey = surface_key_of(bot_id, chat_id, int(mid or 0))
    if res.get("ok") and mid and qid:
        remember_decision(bot_id, chat_id, int(mid), qid=qid, prefix=prefix, where=where, options=card.get("options"))
        if register:
            surface = {
                "surface_key": skey,
                "bot_id": str(bot_id),
                "bot_username": bot_username.lstrip("@"),
                "token_key": token_key,
                "chat_id": int(chat_id),
                "message_id": int(mid),
                "prefix": prefix,
                "token": surface_token(qid),
                "where": where,
            }
            with contextlib.suppress(Exception):
                register_surface(qid, surface, api_url=api_url, questions_mod=questions_mod)
    return {"ok": bool(res.get("ok")), "message_id": mid, "qid": qid, "surface_key": skey, "token": surface_token(qid), "raw": res}


def _answer_cb(api: Api, cb_id: str, text: str = "") -> None:
    if not cb_id:
        return
    payload: dict[str, Any] = {"callback_query_id": cb_id}
    if text:
        payload["text"] = text[:180]
    with contextlib.suppress(Exception):
        api("answerCallbackQuery", payload)


def _prompt_write_in(api: Api, bot_id: str | int, chat_id: int, mid: int, card: dict[str, Any], opt: dict[str, Any], prefix: str, where: str) -> None:
    prompt_text = f"{WRITE_IN_PROMPT_PREFIX} {card.get('title', '')[:80]}\nОтветь на это сообщение своим текстом."
    sent = api("sendMessage", {
        "chat_id": chat_id,
        "text": prompt_text,
        "reply_parameters": {"message_id": mid, "allow_sending_without_reply": True},
        "reply_markup": {"force_reply": True, "selective": True},
    })
    res_obj = sent.get("result") if isinstance(sent, dict) else None
    prompt_mid = res_obj.get("message_id") if isinstance(res_obj, dict) else None
    if prompt_mid:
        save_write_in(bot_id, chat_id, int(prompt_mid), mid, str(card["id"]), str(opt["key"]), prefix, where)


def _parse_decision_cb(callback_query: dict[str, Any], prefix: str, owner_id: int) -> tuple[int, int, str, int, str] | None:
    parts = str(callback_query.get("data") or "").split(":")
    if len(parts) != 3 or parts[0] != prefix or not parts[2].isdigit():
        return None
    actor = int((callback_query.get("from") or {}).get("id") or 0)
    msg = callback_query.get("message") or {}
    chat_id, mid = int((msg.get("chat") or {}).get("id") or 0), int(msg.get("message_id") or 0)
    if actor != owner_id or chat_id != owner_id or not mid:
        return None
    return chat_id, mid, parts[1], int(parts[2]), str(callback_query.get("id") or "")


def _resolve_cb_target(
    api: Api, bot_id: str | int, chat_id: int, mid: int, tok: str, idx: int, prefix: str, cb_id: str,
    api_url: str | None, questions_mod: Any | None, answer_cb: bool,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None, str, dict[str, Any] | None]:
    binding = recall_decision(bot_id, chat_id, mid) or recall_by_token(bot_id, chat_id, tok, prefix=prefix)
    if not binding:
        if answer_cb:
            _answer_cb(api, cb_id, "Этот запрос уже устарел")
        return None, None, "", {"handled": True, "missing": True}
    qid, where = binding["qid"], binding["where"]
    card = get_question(qid, api_url=api_url, questions_mod=questions_mod)
    if not card:
        if answer_cb:
            _answer_cb(api, cb_id, "Карточка не найдена")
        return None, None, where, {"handled": True, "missing": True, "qid": qid}
    if card.get("status") != "open":
        sync_surface(api, bot_id, chat_id, mid, card, where=where)
        if answer_cb:
            _answer_cb(api, cb_id, "Вопрос уже закрыт")
        return None, None, where, {"handled": True, "already_closed": True, "qid": qid, "card": card}
    options = card.get("options") or []
    if not 0 <= idx < len(options):
        if answer_cb:
            _answer_cb(api, cb_id, "Неверный вариант")
        return None, None, where, {"handled": True, "invalid": True, "qid": qid}
    return card, options[idx], where, None


def handle_decision_callback(
    api: Api,
    bot_id: str | int,
    callback_query: dict[str, Any],
    *,
    prefix: str = "dec",
    owner_id: int = DEFAULT_OWNER,
    api_url: str | None = None,
    questions_mod: Any | None = None,
    on_answer: Callable[[dict[str, Any], dict[str, Any], str], None] | None = None,
    answer_cb: bool = True,
) -> dict[str, Any] | None:
    """Handle `prefix:token:idx` button click: answer global Questions, close card, trigger callback."""
    parsed = _parse_decision_cb(callback_query, prefix, owner_id)
    if parsed is None:
        return None
    chat_id, mid, tok, idx, cb_id = parsed
    card, opt, where, early = _resolve_cb_target(
        api, bot_id, chat_id, mid, tok, idx, prefix, cb_id, api_url, questions_mod, answer_cb,
    )
    if early is not None or card is None or opt is None:
        return early
    qid = str(card["id"])
    if opt.get("write_in"):
        if answer_cb:
            _answer_cb(api, cb_id, "Напиши ответ реплаем")
        _prompt_write_in(api, bot_id, chat_id, mid, card, opt, prefix, where)
        return {"handled": True, "awaiting_write_in": True, "qid": qid, "option": opt}
    skey = surface_key_of(bot_id, chat_id, mid)
    updated = answer_question(
        qid,
        option=str(opt["key"]),
        channel="telegram_bot",
        surface_key=skey,
        action_digest=(opt.get("action") or {}).get("digest"),
        api_url=api_url,
        questions_mod=questions_mod,
    )
    if answer_cb:
        _answer_cb(api, cb_id, f"Принято: {opt.get('label', opt['key'])}")
    sync_surface(api, bot_id, chat_id, mid, updated, where=where)
    if on_answer is not None:
        on_answer(updated, opt, "")
    return {"handled": True, "answered": True, "qid": qid, "card": updated, "option": opt}


def handle_write_in_reply(
    api: Api,
    bot_id: str | int,
    message: dict[str, Any],
    *,
    owner_id: int = DEFAULT_OWNER,
    api_url: str | None = None,
    questions_mod: Any | None = None,
    on_answer: Callable[[dict[str, Any], dict[str, Any] | None, str], None] | None = None,
) -> dict[str, Any] | None:
    """Handle Petr's text reply to a write-in prompt or directly to an open decision card."""
    actor = int((message.get("from") or {}).get("id") or 0)
    chat_id = int((message.get("chat") or {}).get("id") or 0)
    text = (message.get("text") or "").strip()
    replied_mid = int(((message.get("reply_to_message") or {}).get("message_id")) or 0)
    if actor != owner_id or chat_id != owner_id or not text or not replied_mid:
        return None
    pending = pop_write_in(bot_id, chat_id, replied_mid)
    if pending:
        qid, orig_mid, opt_key, where = pending["qid"], pending["orig_msg"], pending["option_key"], pending["where_label"]
    else:
        binding = recall_decision(bot_id, chat_id, replied_mid)
        if not binding or binding["closed"]:
            return None
        qid, orig_mid, opt_key, where = binding["qid"], binding["msg"], None, binding["where"]
    card = get_question(qid, api_url=api_url, questions_mod=questions_mod)
    if not card:
        return None
    if card.get("status") != "open":
        sync_surface(api, bot_id, chat_id, orig_mid, card, where=where)
        return {"handled": True, "already_closed": True, "qid": qid, "card": card}
    skey = surface_key_of(bot_id, chat_id, orig_mid)
    updated = answer_question(
        qid,
        option=opt_key,
        comment=text,
        channel="telegram_bot",
        surface_key=skey,
        api_url=api_url,
        questions_mod=questions_mod,
    )
    sync_surface(api, bot_id, chat_id, orig_mid, updated, where=where)
    deliver(api, chat_id, f"<p><b>{{check}} Ответ записан:</b> {html.escape(text[:240])}</p>", reply_to=message.get("message_id"))
    chosen_opt = next((o for o in (updated.get("options") or []) if o.get("key") == (updated.get("answer") or {}).get("option")), None)
    if on_answer is not None:
        on_answer(updated, chosen_opt, text)
    return {"handled": True, "answered": True, "qid": qid, "card": updated, "option": chosen_opt, "comment": text}


def sync_surface(
    api: Api,
    bot_id: str | int,
    chat_id: int,
    message_id: int,
    card: dict[str, Any],
    *,
    where: str = "",
) -> bool:
    """If `card` is no longer open, edit the Telegram message to closed state and remove buttons."""
    if not card or card.get("status") == "open" or not message_id:
        return False
    closed_html = render_closed_card(card, where=where)
    res = send_card(api, bot_id, chat_id, closed_html, message_id=message_id, markup={"inline_keyboard": []})
    mark_binding_closed(bot_id, chat_id, message_id)
    return bool(res.get("ok")) or "message is not modified" in str(res.get("description") or "").lower()


__all__ = [
    "DEFAULT_API_URL",
    "DEFAULT_OWNER",
    "WRITE_IN_PROMPT_PREFIX",
    "answer_question",
    "drop_question",
    "get_question",
    "handle_decision_callback",
    "handle_write_in_reply",
    "is_decision_reply_message",
    "mark_binding_closed",
    "publish_question",
    "recall_by_token",
    "recall_decision",
    "register_surface",
    "remember_decision",
    "render_closed_card",
    "render_open_card",
    "send_decision_card",
    "surface_key_of",
    "surface_token",
    "sync_surface",
]
