"""Minimalism validator for Telegram rich-card upgrades."""
from __future__ import annotations

import html
import re
from dataclasses import asdict, dataclass

from .rich_format import icons_off, prepare
from .standard_html import lint_rich_html, rich_to_standard_html

GENERIC_SUMMARIES = frozenset(
    {"подробнее", "детали", "ещё", "еще", "details", "more", "info", "show more"}
)
TAG_CHECK_NAMES = ("b", "i", "code", "pre", "a", "blockquote")
_DETAILS_RE = re.compile(r"<details\b[^>]*>(.*?)</details>", re.I | re.S)
_SUMMARY_RE = re.compile(r"<summary\b[^>]*>(.*?)</summary>", re.I | re.S)
_LI_RE = re.compile(r"<li\b[^>]*>(.*?)</li>", re.I | re.S)
_BLOCK_BREAK_RE = re.compile(r"</(?:p|div|li|tr|blockquote|summary|details|pre)>|<br\s*/?>|<hr\s*/?>", re.I)
_TAG_RE = re.compile(r"<[^>]+>")


@dataclass(frozen=True)
class ValidationResult:
    """Measured before/after surface metrics and minimalism policy violations."""

    ok: bool
    before_chars: int
    after_visible_chars: int
    before_lines: int
    after_visible_lines: int
    details_count: int
    issues: list[str]

    def to_dict(self) -> dict:
        return asdict(self)


def _collapse_details(html_text: str) -> tuple[str, list[str]]:
    summaries: list[str] = []

    def _keep_summary(match: re.Match[str]) -> str:
        inner = match.group(1)
        sum_match = _SUMMARY_RE.search(inner)
        if not sum_match:
            return ""
        label = icons_off(_clean_plain(sum_match.group(1))).strip()
        if label:
            summaries.append(label)
        return f"\n{label}\n"

    return _DETAILS_RE.sub(_keep_summary, html_text), summaries


def _clean_plain(fragment: str) -> str:
    text = re.sub(r"<tg-button-row\b[^>]*>.*?</tg-button-row>", "", fragment, flags=re.I | re.S)
    text = _BLOCK_BREAK_RE.sub("\n", text)
    text = _TAG_RE.sub("", text).replace("\u2800", "")
    text = html.unescape(icons_off(text))
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln)


def _measure(text: str, *, fold_details: bool) -> tuple[int, int, list[str], int]:
    details_count = len(_DETAILS_RE.findall(text)) if fold_details else 0
    summaries: list[str] = []
    source = text
    if fold_details:
        source, summaries = _collapse_details(text)
    plain = _clean_plain(source)
    lines = [ln for ln in plain.splitlines() if ln]
    return len(plain), len(lines), summaries, details_count


def _html_balance_issues(std_html: str) -> list[str]:
    issues: list[str] = []
    for tag in TAG_CHECK_NAMES:
        opens = len(re.findall(rf"<{tag}(?:\s|>)", std_html, re.I))
        closes = len(re.findall(rf"</{tag}>", std_html, re.I))
        if opens != closes:
            issues.append(f"unbalanced <{tag}> tags ({opens} open vs {closes} close)")
    return issues


def _format_issues(after_rich_html: str, std_html: str, max_bullet_words: int) -> list[str]:
    issues = list(_html_balance_issues(std_html))
    plain_std = _clean_plain(std_html)
    if re.search(r"\*\*[^\s*][^*]*?\*\*", plain_std):
        issues.append("raw markdown **bold** found after HTML conversion")
    if re.search(r"^#{1,6}\s+\S", plain_std, re.M):
        issues.append("raw markdown heading '#' found in message")
    if re.search(r"^-{3,}$", plain_std, re.M):
        issues.append("raw markdown '---' divider found instead of <hr/> or spacing")
    for item in _LI_RE.findall(after_rich_html):
        words = _clean_plain(item).split()
        if len(words) > max_bullet_words:
            issues.append(f"bullet too long ({len(words)} words > {max_bullet_words}): {' '.join(words[:5])}...")
    return issues


def validate_upgrade(
    before_text: str,
    after_rich_html: str,
    *,
    max_visible: int = 600,
    max_bullet_words: int = 18,
) -> ValidationResult:
    """Validate that an upgraded Telegram message preserves or improves minimalism."""
    prepared = prepare(after_rich_html, limit=max_visible)
    b_chars, b_lines, _, _ = _measure(before_text, fold_details=False)
    a_chars, a_lines, summaries, details_count = _measure(after_rich_html, fold_details=True)

    issues = list(lint_rich_html(after_rich_html, max_visible=max_visible))
    std_html = rich_to_standard_html(prepared)
    issues.extend(_format_issues(after_rich_html, std_html, max_bullet_words))

    for label in summaries:
        if label.strip().lower() in GENERIC_SUMMARIES:
            issues.append(f"generic <summary> label {label!r}; name the specific topic instead")

    if b_lines <= 3 and b_chars <= 180:
        if details_count > 0 or re.search(r"<hr\b", after_rich_html, re.I):
            issues.append("short reply bloated into card with <details> or <hr>")
        if a_chars > b_chars + 40:
            issues.append(f"short reply grew too much ({a_chars} > {b_chars + 40} visible chars)")
        if a_lines > b_lines + 1:
            issues.append(f"short reply gained extra lines ({a_lines} > {b_lines + 1})")
    else:
        if a_chars > b_chars:
            issues.append(f"surface visible chars regressed ({a_chars} > {b_chars})")
        if a_lines > b_lines:
            issues.append(f"surface visible lines regressed ({a_lines} > {b_lines})")
        if a_chars > max_visible:
            issues.append(f"surface visible chars exceed limit ({a_chars} > {max_visible})")

    return ValidationResult(
        ok=not issues,
        before_chars=b_chars,
        after_visible_chars=a_chars,
        before_lines=b_lines,
        after_visible_lines=a_lines,
        details_count=details_count,
        issues=issues,
    )
