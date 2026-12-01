"""Automatic semantic icon assignment for tg-kit bold paragraph headings (RU + EN)."""
from __future__ import annotations

import html as _html
import re

from . import icons

_HEADING_P_RE = re.compile(r"(<p\b[^>]*>\s*<b>)(.*?)(</b>\s*</p>)", re.S | re.I)
_RAW_SPAN_RE = re.compile(r"(<(?:code|pre|details)\b[^>]*>.*?</(?:code|pre|details)>)", re.S | re.I)
_EXISTING_ICON_RE = re.compile(r"^(?:\{[a-z_0-9]+\}|<tg-emoji\b)", re.I)

# Ordered from more specific categories to broader summaries so combined headings pick accurately.
_HEADING_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("question", ("вопрос", "решен", "ждёт", "ждет", "нужен ответ", "question", "decision", "clarif", "choose")),
    ("bug", ("причин", "баг", "фикс", "исправ", "починил", "ошибк", "сбой", "отказ", "bug", "fix", "root cause", "error", "incident")),
    ("warn", ("блокер", "риск", "вниман", "осторож", "огранич", "предупреж", "warn", "alert", "blocked", "risk")),
    ("play", ("демо", "видео", "gif", "ролик", "скринкаст", "показ", "клип", "demo", "video", "screencast", "clip")),
    ("rocket", ("релиз", "запуск", "выкат", "старт", "новинк", "launch", "release", "ship", "rollout")),
    ("brush", ("дизайн", "визуал", "интерфейс", "экран", "стиль", "ux", "ui", "design", "layout", "visual")),
    ("gear", ("под капотом", "инфра", "инструмент", "рефактор", "систем", "движок", "настрой", "infra", "refactor", "engine", "tooling", "setup", "build")),
    ("chart", ("эксперимент", "метрик", "охват", "реакц", "статист", "аналит", "цифр", "reach", "metric", "experiment", "stats", "analytics", "reaction")),
    ("chat", ("чат", "бот", "обсужд", "коммент", "спросить", "agent bot", "chat", "bot", "discuss", "feedback")),
    ("bulb", ("идея", "план", "дальше", "предлож", "гипотез", "next", "idea", "plan", "proposal", "hypothesis")),
    ("check", ("готово", "иконки готовы", "выполнен", "сделан", "заверш", "успех", "принят", "одобр", "done", "ready", "completed", "approved")),
    ("grid", ("за день", "итог", "дайджест", "недел", "сводк", "обзор", "главное", "daily", "weekly", "summary", "digest", "highlights", "overview")),
)


def infer_heading_icon(heading_text: str) -> str:
    """Return a valid icon name from `icons.ICONS` matching heading semantics."""
    plain = _html.unescape(re.sub(r"<[^>]+>", "", heading_text or "")).lower().strip()
    if not plain:
        return "target"
    for icon_name, keywords in _HEADING_RULES:
        if icon_name in icons.ICONS and any(kw in plain for kw in keywords):
            return icon_name
    return "target"


def _add_icon_to_match(match: re.Match[str]) -> str:
    prefix, inner, suffix = match.group(1), match.group(2), match.group(3)
    stripped = inner.lstrip()
    if _EXISTING_ICON_RE.match(stripped):
        return match.group(0)
    lead = re.sub(r"<[^>]+>", "", stripped).lstrip()[:1]
    if not lead or (not lead.isalnum() and lead not in '«"('):
        return match.group(0)
    icon_name = infer_heading_icon(inner)
    return f"{prefix}{{{icon_name}}} {stripped}{suffix}"


def ensure_heading_icons(html_text: str, *, first_only: bool = False) -> str:
    """Prepend `{icon}` to `<p><b>...</b></p>` headings outside `<code>`/`<pre>`/`<details>`."""
    if not html_text:
        return html_text or ""
    parts = _RAW_SPAN_RE.split(html_text)
    out: list[str] = []
    done = False
    for idx, part in enumerate(parts):
        if idx % 2 == 1 or (first_only and done):
            out.append(part)
            continue
        if first_only:
            updated, count = _HEADING_P_RE.subn(_add_icon_to_match, part, count=1)
            done = bool(count)
            out.append(updated)
        else:
            out.append(_HEADING_P_RE.sub(_add_icon_to_match, part))
    return "".join(out)


def auto_first_icon(html_text: str) -> str:
    """Attach a semantic icon only to the first card heading (Lev 30 Nov selective mode)."""
    return ensure_heading_icons(html_text, first_only=True)
