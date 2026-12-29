"""Pure version and requirement normalization shared by host and composition.

All errors raised here use ASCII machine tokens; the host wrapper maps them back
to its established Chinese ``ValueError`` messages so plugin_host text stays exact.
"""
from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def normalize_ruleset_requirements(manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Validate and normalize ``requires.rulesets`` (ASCII error tokens)."""
    requires = manifest.get("requires")
    if requires is None:
        return []
    if not isinstance(requires, dict):
        raise ValueError("requires_not_object")
    rulesets = requires.get("rulesets")
    if rulesets is None:
        return []
    if not isinstance(rulesets, list):
        raise ValueError("rulesets_not_array")
    if len(rulesets) > 32:
        raise ValueError("rulesets_over_32")
    parsed: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in rulesets:
        if not isinstance(entry, dict):
            raise ValueError("rulesets_entry_not_object")
        extra = sorted(set(entry) - {"id", "minimum_version", "maximum_version"})
        if extra:
            raise ValueError(f"requires.rulesets entry has unknown field: {extra[0]!r}")
        runtime_id = str(entry.get("id") or "").strip()
        if not runtime_id:
            raise ValueError("requires.rulesets entry id is required")
        if len(runtime_id) > 160:
            raise ValueError("requires.rulesets entry id is too long")
        minimum = entry.get("minimum_version", 1)
        if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1:
            raise ValueError("requires.rulesets minimum_version must be a positive integer")
        if runtime_id in seen:
            raise ValueError(f"requires.rulesets contains duplicate id: {runtime_id}")
        seen.add(runtime_id)
        requirement = {"id": runtime_id, "minimum_version": minimum}
        if "maximum_version" in entry:
            maximum = entry["maximum_version"]
            if isinstance(maximum, bool) or not isinstance(maximum, int) or maximum < 1:
                raise ValueError("requires.rulesets maximum_version must be a positive integer")
            if maximum < minimum:
                raise ValueError("requires.rulesets maximum_version must be >= minimum_version")
            requirement["maximum_version"] = maximum
        parsed.append(requirement)
    return parsed


def ruleset_version_satisfies(requirement: Mapping[str, Any], current_version: int) -> bool:
    """Check the inclusive bounds of a normalized runtime requirement."""
    minimum = requirement.get("minimum_version", 1)
    if type(minimum) is not int or current_version < minimum:
        return False
    if "maximum_version" not in requirement:
        return True
    maximum = requirement["maximum_version"]
    return type(maximum) is int and current_version <= maximum


def normalize_plugin_requirements(manifest: Mapping[str, Any]) -> list[dict[str, str]]:
    """Validate and normalize ``requires.plugins`` (ASCII error tokens)."""
    requires = manifest.get("requires")
    if requires is None:
        return []
    if not isinstance(requires, dict):
        raise ValueError("requires_not_object")
    declared = requires.get("plugins")
    if declared is None:
        return []
    if not isinstance(declared, list) or len(declared) > 32:
        raise ValueError("plugins_array_or_limit_invalid")
    parsed: list[dict[str, str]] = []
    seen: set[str] = set()
    for entry in declared:
        if not isinstance(entry, dict) or set(entry) - {"id", "minimum_version"}:
            raise ValueError("requires.plugins entry fields are invalid")
        plugin_id = str(entry.get("id") or "").strip()
        if not _PLUGIN_ID_RE.fullmatch(plugin_id):
            raise ValueError("requires.plugins entry id is invalid")
        minimum = str(entry.get("minimum_version") or "").strip()
        if not minimum or len(minimum) > 64:
            raise ValueError("requires.plugins minimum_version is invalid")
        if plugin_id in seen:
            raise ValueError(f"requires.plugins contains duplicate id: {plugin_id}")
        seen.add(plugin_id)
        parsed.append({"id": plugin_id, "minimum_version": minimum})
    return parsed


def version_tuple(value: Any) -> tuple[int, ...]:
    """Parse the bounded numeric part of a plugin version for preflight."""
    text = str(value or "").strip().lstrip("vV")
    if not text:
        raise ValueError("plugin version is empty")
    raw_parts = text.split(".")
    if not 1 <= len(raw_parts) <= 4:
        raise ValueError("plugin version is invalid")
    parts: list[int] = []
    for raw in raw_parts:
        number = raw.split("-", 1)[0]
        if not number.isdigit():
            raise ValueError("plugin version is not numeric")
        parts.append(int(number))
    if not parts:
        raise ValueError("plugin version is invalid")
    return tuple(parts)


def plugin_version_satisfies(minimum: str, current: str) -> bool:
    """Return whether ``current`` satisfies a numeric minimum version."""
    try:
        left, right = version_tuple(minimum), version_tuple(current)
    except ValueError:
        return False
    width = max(len(left), len(right))
    return right + (0,) * (width - len(right)) >= left + (0,) * (width - len(left))


__all__ = [
    "normalize_plugin_requirements",
    "normalize_ruleset_requirements",
    "plugin_version_satisfies",
    "ruleset_version_satisfies",
    "version_tuple",
]
