"""Declarative v3 theme extensions: copy overrides and whitelisted layout regions.

Themes never run script in the app origin. Copy overrides must target existing
i18n keys and may not touch consent/security/destructive labels; layout changes
are limited to the regions registered here, so the host can apply them through
generated CSS instead of arbitrary DOM edits.
"""

from __future__ import annotations

import re
from typing import Any

THEME_COPY_LOCALES = frozenset({"zh-CN", "en", "ja", "de", "ru"})
THEME_LAYOUT_REGIONS = frozenset({
    "overview.hero",
    "overview.guide",
    "overview.featured",
    "overview.stats",
    "overview.library",
})
MAX_THEME_COPY_ENTRIES = 200
MAX_THEME_COPY_TEXT = 300
MAX_THEME_COPY_KEY = 120
MAX_THEME_LAYOUT_ENTRIES = 16
THEME_LAYOUT_ORDER_MIN = -100
THEME_LAYOUT_ORDER_MAX = 100

_THEME_COPY_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)*$")
_THEME_COPY_BLOCKED_SEGMENTS = frozenset({"__proto__", "prototype", "constructor"})
# Copy that could disguise consent, security, or destructive actions stays host-owned.
_THEME_COPY_BLOCKED_WORDS = (
    "password", "secret", "token", "permission", "privacy", "legal", "terms",
    "consent", "confirm", "delete", "remove", "danger", "warning", "login",
)


def sanitize_theme_copy(data: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Return only valid copy overrides; invalid entries are dropped."""
    raw = data.get("copy")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    for raw_locale, entries in raw.items():
        locale = str(raw_locale).strip()
        if locale not in THEME_COPY_LOCALES or not isinstance(entries, dict):
            continue
        clean: dict[str, str] = {}
        for index, (raw_key, raw_value) in enumerate(entries.items()):
            if index >= MAX_THEME_COPY_ENTRIES:
                break
            key = str(raw_key).strip()
            value = str(raw_value).strip()
            if not _is_copy_key_valid(key) or not value or len(value) > MAX_THEME_COPY_TEXT:
                continue
            clean[key] = value
        if clean:
            result[locale] = clean
    return result


def sanitize_theme_layout(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return only whitelisted layout directives; invalid entries are dropped."""
    raw = data.get("layout")
    if not isinstance(raw, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw[:MAX_THEME_LAYOUT_ENTRIES]:
        if not isinstance(entry, dict):
            continue
        region = str(entry.get("region") or "").strip()
        if region not in THEME_LAYOUT_REGIONS or region in seen:
            continue
        directive: dict[str, Any] = {"region": region}
        hide = entry.get("hide")
        if isinstance(hide, bool):
            directive["hide"] = hide
        order = entry.get("order")
        if (
            isinstance(order, int)
            and not isinstance(order, bool)
            and THEME_LAYOUT_ORDER_MIN <= order <= THEME_LAYOUT_ORDER_MAX
        ):
            directive["order"] = order
        if len(directive) == 1:
            continue
        seen.add(region)
        result.append(directive)
    return result


def validate_theme_extensions(data: dict[str, Any]) -> str:
    """Validate strict author input at install time; returns an error detail or ''."""
    raw_copy = data.get("copy")
    if raw_copy is not None:
        if not isinstance(raw_copy, dict):
            return "copy must be an object keyed by locale"
        for raw_locale, entries in raw_copy.items():
            locale = str(raw_locale).strip()
            if locale not in THEME_COPY_LOCALES:
                return f"unsupported copy locale: {locale or '<empty>'}"
            if not isinstance(entries, dict):
                return f"copy locale {locale} must be an object"
            if len(entries) > MAX_THEME_COPY_ENTRIES:
                return f"copy locale {locale} exceeds {MAX_THEME_COPY_ENTRIES} entries"
            for raw_key, raw_value in entries.items():
                key = str(raw_key).strip()
                value = str(raw_value).strip()
                if not _is_copy_key_valid(key):
                    return f"invalid or reserved copy key: {key or '<empty>'}"
                if not value or len(value) > MAX_THEME_COPY_TEXT:
                    return f"invalid copy text for {key}"
    raw_layout = data.get("layout")
    if raw_layout is not None:
        if not isinstance(raw_layout, list):
            return "layout must be an array"
        if len(raw_layout) > MAX_THEME_LAYOUT_ENTRIES:
            return f"layout exceeds {MAX_THEME_LAYOUT_ENTRIES} entries"
        seen: set[str] = set()
        for entry in raw_layout:
            if not isinstance(entry, dict):
                return "layout entry must be an object"
            region = str(entry.get("region") or "").strip()
            if region not in THEME_LAYOUT_REGIONS:
                return f"unsupported layout region: {region or '<empty>'}"
            if region in seen:
                return f"duplicate layout region: {region}"
            seen.add(region)
            hide = entry.get("hide")
            if hide is not None and not isinstance(hide, bool):
                return f"layout hide must be boolean: {region}"
            order = entry.get("order")
            if order is not None and (
                not isinstance(order, int)
                or isinstance(order, bool)
                or not THEME_LAYOUT_ORDER_MIN <= order <= THEME_LAYOUT_ORDER_MAX
            ):
                return f"layout order out of range: {region}"
            if hide is None and order is None:
                return f"layout entry has no effect: {region}"
    return ""


def _is_copy_key_valid(key: str) -> bool:
    if not key or len(key) > MAX_THEME_COPY_KEY or not _THEME_COPY_KEY_PATTERN.fullmatch(key):
        return False
    if any(segment in _THEME_COPY_BLOCKED_SEGMENTS for segment in key.split(".")):
        return False
    lowered = key.lower()
    if lowered.startswith("apierrors."):
        return False
    return not any(word in lowered for word in _THEME_COPY_BLOCKED_WORDS)