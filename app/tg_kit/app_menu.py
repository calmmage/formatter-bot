"""Reusable /telegram-format Stateful Application Menu built on Lev's card + tg_kit.buttons.

Core principle: zero dead buttons in any state. Every action carries a `when(ctx)` guard
and optional `done_when(ctx)` state so each screen renders ONLY the actions meaningful for
the live state, with 1 bright primary button + up to 2 dim secondary buttons per row.
"""
from __future__ import annotations

import html as _html
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import buttons as B
from . import memory
from .standard_html import lint_rich_html
from .transport import Api, adeliver

Ctx = Any
Predicate = Callable[[Ctx], bool]
TextFn = str | Callable[[Ctx], str]
SPACER = "<p>⠀</p>"


def _eval_text(val: TextFn | None, ctx: Ctx) -> str:
    if val is None:
        return ""
    return str(val(ctx) if callable(val) else val)


def _visible(pred: Predicate | None, ctx: Ctx) -> bool:
    return True if pred is None else bool(pred(ctx))


@dataclass(frozen=True)
class MenuAction:
    """One state-aware button in an application menu row."""

    label: TextFn
    data: TextFn | None = None
    url: TextFn | None = None
    copy_text: TextFn | None = None
    icon: TextFn | None = None
    when: Predicate | None = None
    done_when: Predicate | None = None
    primary: bool = False

    def to_spec(self, ctx: Ctx) -> tuple[dict, bool, bool] | None:
        """Resolve action for `ctx` -> `(button_spec, is_done, is_primary)` or None if hidden."""
        if not _visible(self.when, ctx):
            return None
        label = _eval_text(self.label, ctx).strip()
        if not label:
            return None
        data = _eval_text(self.data, ctx).strip() or None
        url = _eval_text(self.url, ctx).strip() or None
        copy_text = _eval_text(self.copy_text, ctx).strip() or None
        if sum(bool(x) for x in (data, url, copy_text)) != 1:
            return None
        icon = _eval_text(self.icon, ctx).strip() or None
        spec = B.spec(label, data=data, url=url, copy_text=copy_text, icon=icon)
        is_done = bool(self.done_when and self.done_when(ctx))
        return spec, is_done, bool(self.primary and not is_done)


@dataclass(frozen=True)
class MenuSection:
    """Optional card section rendered only when `when(ctx)` holds."""

    heading: TextFn = ""
    icon: TextFn | None = None
    body_html: TextFn = ""
    rows: tuple[tuple[MenuAction, ...], ...] = ()
    when: Predicate | None = None


@dataclass(frozen=True)
class MenuScreen:
    """Declarative Lev's card screen for one application state or view."""

    id: str
    title: TextFn
    icon: TextFn | None = None
    summary_html: TextFn = ""
    body_html: TextFn = ""
    details: Callable[[Ctx], list[tuple[str, str]]] | None = None
    rows: tuple[tuple[MenuAction, ...], ...] = ()
    sections: tuple[MenuSection, ...] = ()
    footer_html: TextFn = ""


def _render_action_row(actions: tuple[MenuAction, ...], ctx: Ctx, *, per_row: int = B.PER_ROW) -> str:
    resolved = [r for a in actions if (r := a.to_spec(ctx)) is not None]
    if not resolved:
        return ""
    out: list[str] = []
    for i in range(0, len(resolved), per_row):
        chunk = resolved[i : i + per_row]
        specs = [c[0] for c in chunk]
        done = {B.key(c[0]) for c in chunk if c[1]}
        bright = next((B.key(c[0]) for c in chunk if c[2]), "")
        out.append(B.row_html(B.row(specs, done=done, bright=bright)))
    return "".join(out)


def _render_heading(title: str, icon: str | None) -> str:
    prefix = f"{{{icon}}} " if icon else ""
    return f"<p><b>{prefix}{_html.escape(title)}</b></p>"


def _render_details(blocks: list[tuple[str, str]]) -> list[str]:
    parts: list[str] = []
    for summary, inner in blocks:
        clean_sum = (summary or "").strip()
        clean_in = (inner or "").strip()
        if clean_sum and clean_in:
            parts.append(f"<details><summary>{_html.escape(clean_sum)}</summary>{clean_in}</details>")
    return parts


def _render_section(sec: MenuSection, ctx: Ctx) -> list[str]:
    if not _visible(sec.when, ctx):
        return []
    sec_parts: list[str] = []
    if heading := _eval_text(sec.heading, ctx).strip():
        sec_parts.append(_render_heading(heading, _eval_text(sec.icon, ctx) or None))
    if sec_body := _eval_text(sec.body_html, ctx).strip():
        sec_parts.append(sec_body)
    for row_actions in sec.rows:
        if row_html := _render_action_row(row_actions, ctx):
            sec_parts.append(row_html)
    return sec_parts


def render_screen(screen: MenuScreen, ctx: Ctx) -> str:
    """Render one `MenuScreen` for live context `ctx` into Lev's card rich HTML."""
    parts: list[str] = [_render_heading(_eval_text(screen.title, ctx), _eval_text(screen.icon, ctx) or None)]
    for raw in (screen.summary_html, screen.body_html):
        if txt := _eval_text(raw, ctx).strip():
            parts.append(txt)
    for row_actions in screen.rows:
        if row_html := _render_action_row(row_actions, ctx):
            parts.append(row_html)
    for sec in screen.sections:
        if sec_parts := _render_section(sec, ctx):
            parts.append(SPACER)
            parts.extend(sec_parts)
    if screen.details and (det_parts := _render_details(screen.details(ctx))):
        parts.append(SPACER)
        parts.extend(det_parts)
    if footer := _eval_text(screen.footer_html, ctx).strip():
        parts.append(f"<footer>{footer}</footer>")
    return "\n".join(parts)


@dataclass
class AppMenu:
    """Registry of state-driven `/telegram-format` application screens."""

    screens: dict[str, MenuScreen] = field(default_factory=dict)

    def register(self, screen: MenuScreen) -> MenuScreen:
        self.screens[screen.id] = screen
        return screen

    def render(self, screen_id: str, ctx: Ctx) -> str:
        if screen_id not in self.screens:
            raise KeyError(f"Unknown app menu screen: {screen_id!r}")
        return render_screen(self.screens[screen_id], ctx)

    def send_or_edit(
        self,
        api: Api,
        bot_id: str,
        chat_id: int,
        screen_id: str,
        ctx: Ctx,
        *,
        message_id: int | None = None,
        **deliver_kw: Any,
    ) -> dict:
        """Send a fresh Lev's card menu or edit `message_id` cleanly in place."""
        html_body = self.render(screen_id, ctx)
        return memory.send_card(api, bot_id, chat_id, html_body, message_id=message_id, **deliver_kw)

    async def asend_or_edit(
        self,
        token: str,
        chat_id: int,
        screen_id: str,
        ctx: Ctx,
        *,
        message_id: int | None = None,
        **deliver_kw: Any,
    ) -> dict:
        """Async send-or-edit for aiogram/asyncio bots using `tg_kit`."""
        html_body = self.render(screen_id, ctx)
        res = await adeliver(token, chat_id, html_body, message_id=message_id, buttons_inside=True, **deliver_kw)
        if res.get("ok") and (mid := (res.get("result") or {}).get("message_id")):
            memory.remember(token.split(":", 1)[0], chat_id, int(mid), html_body)
        return res


def _audit_screen_primaries(screen: MenuScreen, ctx: Ctx, label: str) -> list[str]:
    issues: list[str] = []
    declared = 0
    for row_actions in screen.rows:
        prim = [a for a in row_actions if a.primary and a.to_spec(ctx) is not None]
        declared += len(prim)
    for sec in screen.sections:
        if _visible(sec.when, ctx):
            for row_actions in sec.rows:
                declared += sum(1 for a in row_actions if a.primary and a.to_spec(ctx) is not None)
    if declared > 1:
        issues.append(f"{label}: {declared} primary actions active simultaneously (max 1)")
    return issues


def validate_state_matrix(menu: AppMenu, cases: list[tuple[str, str, Ctx]]) -> list[str]:
    """Audit `(label, screen_id, ctx)` cases for lint errors, duplicate keys, bright count, or dead rows."""
    issues: list[str] = []
    for label, screen_id, ctx in cases:
        rendered = menu.render(screen_id, ctx)
        issues.extend(_audit_screen_primaries(menu.screens[screen_id], ctx, label))
        for err in lint_rich_html(rendered):
            issues.append(f"{label}: lint: {err}")
        extracted = B.extract(rendered) or {}
        groups = extracted.get("inline_keyboard") or []
        if not groups:
            issues.append(f"{label}: screen has zero buttons")
        seen: set[str] = set()
        total_bright = 0
        for idx, grp in enumerate(groups):
            if len(grp) > B.PER_ROW:
                issues.append(f"{label}: row {idx} has {len(grp)} buttons (max {B.PER_ROW})")
            brights = [b for b in grp if b.get("style") in B.BRIGHT_STYLES]
            total_bright += len(brights)
            if len(brights) > 1:
                issues.append(f"{label}: row {idx} has {len(brights)} bright buttons (max 1)")
            for b in grp:
                k = B.key(b)
                if k in seen:
                    issues.append(f"{label}: duplicate button key {k!r}")
                seen.add(k)
        if groups and total_bright > 1:
            issues.append(f"{label}: screen has {total_bright} bright buttons total (max 1)")
    return issues
