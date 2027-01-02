"""Declarative v3 theme extensions: copy overrides and whitelisted layout regions.

Themes never run script in the app origin. Copy overrides must target existing
decorative i18n keys; layout changes are limited to the regions registered here,
so the host can apply them through generated CSS instead of arbitrary DOM edits.
Stylesheet/SVG asset boundaries live in ``theme_assets``.
"""

from __future__ import annotations

import re
from typing import Any

THEME_COPY_LOCALES = frozenset({"zh-CN", "en", "ja", "de", "ru"})
# Host-owned opt-in list. Decorations only: never consent, security, destructive,
# install/permission, account, payment or error copy. Every key must exist in
# frontend-v3/src/i18n/locales/{en,zh-CN}.json; tests/test_plugin_content_pack.py enforces it.
THEME_COPY_KEYS = frozenset({
    "overviewTitle",
    "overviewSubtitle",
    "archiveStats",
})
THEME_LAYOUT_REGION_CAPABILITIES: dict[str, dict[str, bool]] = {
    # Core entry points (new game, join, retry, save management) stay reachable.
    "overview.hero": {"hide": False, "order": True},
    "overview.guide": {"hide": True, "order": True},
    "overview.featured": {"hide": True, "order": True},
    "overview.stats": {"hide": True, "order": True},
    "overview.library": {"hide": False, "order": True},
}
THEME_LAYOUT_REGIONS = frozenset(THEME_LAYOUT_REGION_CAPABILITIES)
MAX_THEME_COPY_ENTRIES = 200
MAX_THEME_COPY_TEXT = 300
MAX_THEME_COPY_KEY = 120
MAX_THEME_LAYOUT_ENTRIES = 16
THEME_LAYOUT_ORDER_MIN = -100
THEME_LAYOUT_ORDER_MAX = 100

_THEME_COPY_KEY_PATTERN = re.compile(r"^[a-zA-Z0-9_]+(?:\.[a-zA-Z0-9_]+)*$")
# Vue-i18n interpolation/linked/plural syntax, markup and control characters are
# not plain decorative copy. Escape characters are rejected so a value cannot
# smuggle braces past the check.
_THEME_COPY_FORBIDDEN_PATTERN = re.compile(r"[<>{}\[\]|@$\\\x00-\x1f\x7f]")


def sanitize_theme_copy(data: dict[str, Any]) -> dict[str, dict[str, str]]:
    """Return only allowlisted decorative copy; invalid entries are dropped."""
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
            if not isinstance(raw_value, str):
                continue
            value = raw_value.strip()
            if not _is_copy_key_valid(key) or not _is_copy_value_valid(value):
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
        capabilities = THEME_LAYOUT_REGION_CAPABILITIES.get(region)
        if capabilities is None or region in seen:
            continue
        directive: dict[str, Any] = {"region": region}
        hide = entry.get("hide")
        if capabilities["hide"] and isinstance(hide, bool):
            directive["hide"] = hide
        order = entry.get("order")
        if (
            capabilities["order"]
            and isinstance(order, int)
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
                if not _is_copy_key_valid(key):
                    return f"unknown or reserved copy key: {key or '<empty>'}"
                if not isinstance(raw_value, str):
                    return f"copy text for {key} must be a string"
                if not _is_copy_value_valid(raw_value.strip()):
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
            capabilities = THEME_LAYOUT_REGION_CAPABILITIES.get(region)
            if capabilities is None:
                return f"unsupported layout region: {region or '<empty>'}"
            if region in seen:
                return f"duplicate layout region: {region}"
            seen.add(region)
            hide = entry.get("hide")
            if hide is not None and not isinstance(hide, bool):
                return f"layout hide must be boolean: {region}"
            if hide is not None and not capabilities["hide"]:
                return f"layout region cannot be hidden: {region}"
            order = entry.get("order")
            if order is not None and (
                not isinstance(order, int)
                or isinstance(order, bool)
                or not THEME_LAYOUT_ORDER_MIN <= order <= THEME_LAYOUT_ORDER_MAX
            ):
                return f"layout order out of range: {region}"
            if order is not None and not capabilities["order"]:
                return f"layout region cannot be reordered: {region}"
            if hide is None and order is None:
                return f"layout entry has no effect: {region}"
    return ""


def _is_copy_key_valid(key: str) -> bool:
    if not key or len(key) > MAX_THEME_COPY_KEY or not _THEME_COPY_KEY_PATTERN.fullmatch(key):
        return False
    return key in THEME_COPY_KEYS


def _is_copy_value_valid(value: str) -> bool:
    return bool(value) and len(value) <= MAX_THEME_COPY_TEXT and not _THEME_COPY_FORBIDDEN_PATTERN.search(value)