"""View locale string tables (L4): closed ``locales/views/<lang>.json`` files.

View text never ships raw HTML and never runs through the content overlay
``apply_locale_overlay`` (that table only allows display fields on records).
Each locale file is a closed object ``{locale_schema_version, locale,
strings}`` with bounded keys and values; the server resolves strings before
projection so the browser never reads package locale files.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .diagnostics import view_code
from .limits import (
    MAX_VIEW_LOCALE_BYTES,
    MAX_VIEW_LOCALE_KEYS,
    MAX_VIEW_LOCALE_VALUE_CHARS,
)
from .vocabulary import I18N_KEY_RE, LOCALE_TAG_RE

VIEW_LOCALE_SCHEMA_VERSION = 1
VIEW_LOCALE_FIELDS = frozenset({"locale_schema_version", "locale", "strings"})
VIEW_LOCALE_DIR_PARTS = ("locales", "views")
#: Same forbidden set as declarative theme copy: markup, interpolation, plural
#: and control characters never appear in a plain view string (guard test pins
#: this pattern to ``theme_contract``'s copy pattern).
VIEW_TEXT_FORBIDDEN_PATTERN = re.compile(r"[<>{}\[\]|@$\\\x00-\x1f\x7f]")
_SCRIPT_SCHEME_PATTERN = re.compile(r"javascript:", re.IGNORECASE)


def _base_locale(locale: str) -> str:
    return str(locale or "").replace("_", "-").split("-", 1)[0].lower()


def validate_view_locale_payload(payload: Any, *, label: str) -> tuple[str, ...]:
    """Validate one parsed ``locales/views/<lang>.json`` payload."""

    blockers: list[str] = []
    if not isinstance(payload, Mapping):
        return (view_code("views_locale_invalid", f"{label}:not_object"),)
    for field_name in sorted(set(payload) - VIEW_LOCALE_FIELDS, key=str):
        blockers.append(view_code("views_locale_invalid", f"{label}:field:{field_name}"))
    version = payload.get("locale_schema_version")
    if isinstance(version, bool) or not isinstance(version, int) or version != VIEW_LOCALE_SCHEMA_VERSION:
        blockers.append(view_code("views_locale_invalid", f"{label}:schema_version"))
    locale = payload.get("locale")
    if not isinstance(locale, str) or LOCALE_TAG_RE.fullmatch(locale) is None:
        blockers.append(view_code("views_locale_invalid", f"{label}:locale"))
    strings = payload.get("strings")
    if not isinstance(strings, Mapping):
        blockers.append(view_code("views_locale_invalid", f"{label}:strings"))
        return tuple(blockers)
    if len(strings) > MAX_VIEW_LOCALE_KEYS:
        blockers.append(view_code("views_locale_invalid", f"{label}:limit"))
    for raw_key, raw_value in strings.items():
        if not isinstance(raw_key, str) or I18N_KEY_RE.fullmatch(raw_key) is None:
            blockers.append(view_code("views_locale_invalid", f"{label}:key:{raw_key}"))
            continue
        if not isinstance(raw_value, str):
            blockers.append(view_code("views_locale_invalid", f"{label}:value:{raw_key}"))
            continue
        if len(raw_value) > MAX_VIEW_LOCALE_VALUE_CHARS:
            blockers.append(view_code("views_locale_invalid", f"{label}:too_long:{raw_key}"))
        if VIEW_TEXT_FORBIDDEN_PATTERN.search(raw_value) or _SCRIPT_SCHEME_PATTERN.search(raw_value):
            blockers.append(view_code("views_locale_invalid", f"{label}:forbidden:{raw_key}"))
    return tuple(blockers)


def load_view_locales(directory: Path) -> tuple[dict[str, dict[str, str]], tuple[str, ...]]:
    """Load and validate every ``locales/views/*.json`` file inside a package."""

    base = Path(directory).resolve()
    locales_dir = base / VIEW_LOCALE_DIR_PARTS[0]
    root = locales_dir / VIEW_LOCALE_DIR_PARTS[1]
    if not root.exists() and not locales_dir.is_symlink():
        return {}, ()
    if locales_dir.is_symlink() or root.is_symlink() or not root.is_dir():
        return {}, (view_code("views_locale_invalid", "locales/views"),)
    try:
        within = root.resolve().is_relative_to(base)
    except OSError:
        within = False
    if not within:
        return {}, (view_code("views_locale_invalid", "locales/views:escape"),)
    locales: dict[str, dict[str, str]] = {}
    blockers: list[str] = []
    for path in sorted(root.iterdir(), key=lambda item: item.name):
        name = path.name
        if name.startswith("."):
            continue
        if path.is_symlink() or not path.is_file() or path.suffix.lower() != ".json":
            blockers.append(view_code("views_locale_invalid", name))
            continue
        try:
            if not path.resolve().is_relative_to(root.resolve()):
                blockers.append(view_code("views_locale_invalid", f"{name}:escape"))
                continue
        except OSError:
            blockers.append(view_code("views_locale_invalid", f"{name}:unreadable"))
            continue
        try:
            if path.stat().st_size > MAX_VIEW_LOCALE_BYTES:
                blockers.append(view_code("views_locale_invalid", f"{name}:too_large"))
                continue
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            blockers.append(view_code("views_locale_invalid", f"{name}:unreadable"))
            continue
        file_blockers = validate_view_locale_payload(payload, label=name)
        blockers.extend(file_blockers)
        if file_blockers or not isinstance(payload, Mapping):
            continue
        locale = str(payload.get("locale") or "")
        if locale != path.stem:
            blockers.append(view_code("views_locale_invalid", f"{name}:name_mismatch"))
            continue
        strings = payload.get("strings")
        if isinstance(strings, Mapping):
            locales[locale] = {
                str(key): str(value) for key, value in strings.items()
            }
    return locales, tuple(dict.fromkeys(blockers))


def language_candidates(language: str, default_locale: str = "zh-CN") -> tuple[str, ...]:
    """Ordered locale fallback: requested -> base -> en -> default -> default base."""

    raw = str(language or "").strip()
    requested = raw or str(default_locale or "zh-CN")
    candidates: list[str] = [requested]
    base = _base_locale(requested)
    if base and base not in candidates:
        candidates.append(base)
    if "en" not in candidates:
        candidates.append("en")
    for fallback in (str(default_locale or ""), _base_locale(default_locale)):
        if fallback and fallback not in candidates:
            candidates.append(fallback)
    return tuple(candidates)


def _match_locale(locales: Mapping[str, Mapping[str, str]], candidate: str) -> str | None:
    folded = candidate.casefold()
    if folded in {key.casefold() for key in locales}:
        return next(key for key in sorted(locales) if key.casefold() == folded)
    base = _base_locale(candidate)
    for key in sorted(locales):
        if _base_locale(key) == base:
            return key
    return None


def resolve_view_string(
    locales: Mapping[str, Mapping[str, str]],
    language: str,
    default_locale: str,
    key: str,
) -> tuple[str, bool]:
    """Resolve one i18n key through the fallback chain; return ``(text, found)``."""

    if not locales:
        return key, False
    for candidate in language_candidates(language, default_locale):
        actual = _match_locale(locales, candidate)
        if actual is None:
            continue
        strings = locales.get(actual) or {}
        if key in strings:
            return str(strings[key]), True
    return key, False


__all__ = [
    "VIEW_LOCALE_DIR_PARTS",
    "VIEW_LOCALE_FIELDS",
    "VIEW_LOCALE_SCHEMA_VERSION",
    "language_candidates",
    "load_view_locales",
    "resolve_view_string",
    "validate_view_locale_payload",
]
