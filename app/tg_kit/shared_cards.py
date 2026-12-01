"""Owner-selected, immutable rich cards shared through Telegram Guest Mode."""
from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path

STORE = Path(__file__).resolve().parents[1] / "state" / "shared_cards"
ID = re.compile(r"[1-9][0-9]{0,19}")
CONTROL_KEYS = (
    "callback_data",
    "web_app",
    "switch_inline_query",
    "copy_text",
    "request_contact",
    "request_location",
)


def match(text: str) -> str | None:
    """Extract numeric registered card ID from a Guest Mode mention message."""
    value = re.sub(r"^\s*@\w+\s+", "", text or "").strip()
    return value if ID.fullmatch(value) else None


def share_button(card_id: str) -> str:
    """Build `<tg-button-row>` Guest Mode share button for owner preview cards."""
    if not ID.fullmatch(str(card_id)):
        raise ValueError("Invalid card ID")
    return (
        '<tg-button-row align="left"><tg-button type="switch_inline_query_chosen_chat" '
        f'query="{card_id}" allow-user-chats allow-group-chats>Поделиться</tg-button></tg-button-row>'
    )


def _controls(rich: dict) -> bool:
    raw = json.dumps(rich, ensure_ascii=False)
    return any(key in raw for key in CONTROL_KEYS)


def register(card_id: str, rich: dict, title: str, store: Path = STORE) -> None:
    """Persist sanitized recipient card payload atomically for owner sharing."""
    if not ID.fullmatch(str(card_id)):
        raise ValueError("Invalid card ID")
    if not (rich.get("html") or rich.get("blocks")) or _controls(rich):
        raise ValueError("Register recipient content without private share controls")
    for item in rich.get("media", []):
        media = item.get("media", {}).get("media", "")
        if not media or media.startswith(("attach://", "/", "http:", "https:")):
            raise ValueError("Store reusable Telegram file IDs, not uploads or URLs")
    store.mkdir(parents=True, exist_ok=True)
    path = store / f"{card_id}.json"
    tmp = store / f".{card_id}.{uuid.uuid4().hex}.tmp"
    tmp.write_text(json.dumps({"title": title, "rich_message": rich}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def guest_result(card_id: str, caller: int | None, owner: int, store: Path = STORE) -> dict:
    """Return InlineQueryResultArticle for answerGuestQuery (uniform refusal, no existence oracle)."""
    card = None
    if caller == owner and ID.fullmatch(str(card_id)):
        try:
            card = json.loads((store / f"{card_id}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            card = None
    if card:
        content: dict = {"rich_message": copy.deepcopy(card["rich_message"])}
        title = card["title"]
    else:
        content = {
            "message_text": "Эта карточка недоступна для отправки. Открой актуальный образец в личке с ботом."
        }
        title = "Карточка недоступна"
    return {"type": "article", "id": uuid.uuid4().hex, "title": title, "input_message_content": content}


def deliver(api, query: str, card_id: str, caller: int | None, owner: int, store: Path = STORE) -> dict:
    """Answer one Telegram guest query with owner-only shared card lookup."""
    return api(
        "answerGuestQuery",
        {"guest_query_id": query, "result": guest_result(card_id, caller, owner, store)},
    )


def _walk(value):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from _walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from _walk(child)


def _reusable(value, result: dict, files: dict | None):
    if isinstance(value, str) and value.startswith("attach://"):
        path = (files or {}).get(value.removeprefix("attach://"))
        docs = [x for x in _walk(result) if isinstance(x, dict) and x.get("file_id")]
        named = [x for x in docs if path and x.get("file_name") == Path(path).name]
        if named:
            return named[0]["file_id"]
        if len(files or {}) == 1:
            photos = [
                x
                for x in _walk(result)
                if isinstance(x, dict) and x.get("type") == "photo" and isinstance(x.get("photo"), list)
            ]
            if len(photos) == 1 and photos[0]["photo"]:
                return photos[0]["photo"][-1]["file_id"]
        raise ValueError("Cannot resolve attachment file_id safely")
    if isinstance(value, dict):
        return {k: _reusable(v, result, files) for k, v in value.items()}
    if isinstance(value, list):
        return [_reusable(v, result, files) for v in value]
    return value


def with_button(rich: dict, card_id: str) -> dict:
    """Append Guest Mode `Поделиться` button to an owner preview rich_message dict."""
    preview = copy.deepcopy(rich)
    if "html" in preview:
        preview["html"] += share_button(card_id)
    else:
        preview["blocks"].append(
            {
                "type": "buttons",
                "align": "left",
                "buttons": [
                    {
                        "text": "Поделиться",
                        "switch_inline_query_chosen_chat": {
                            "query": str(card_id),
                            "allow_user_chats": True,
                            "allow_group_chats": True,
                        },
                    }
                ],
            }
        )
    return preview


def after_send(
    api,
    method: str,
    payload: dict,
    response: dict,
    owner: int,
    files: dict | None = None,
    store: Path = STORE,
) -> None:
    """Register owner card after send/edit and attach `Поделиться` without recursion."""
    if method not in ("sendRichMessage", "editMessageText") or not response.get("ok"):
        return
    if str(payload.get("chat_id")) != str(owner) or payload.get("business_connection_id") or payload.get("reply_markup"):
        return
    rich = payload.get("rich_message")
    if isinstance(rich, str):
        rich = json.loads(rich)
    if not isinstance(rich, dict) or not (rich.get("html") or rich.get("blocks")) or _controls(rich):
        return
    result = response.get("result")
    result = result if isinstance(result, dict) else {}
    card_id = str(payload.get("message_id") or result.get("message_id") or "")
    if not ID.fullmatch(card_id):
        return
    clean_rich = _reusable(rich, result, files)
    register(card_id, clean_rich, "Карточка", store)
    edited = api(
        "editMessageText",
        {"chat_id": owner, "message_id": int(card_id), "rich_message": with_button(clean_rich, card_id)},
    )
    if not edited.get("ok"):
        raise RuntimeError("Share button: " + str(edited.get("description")))
