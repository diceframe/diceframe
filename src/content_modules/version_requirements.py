"""Pure version and requirement normalization shared by host and composition."""
from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any

_PLUGIN_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


def _positive_int(value: Any, error: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(error)
    return value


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
        minimum = _positive_int(entry.get("minimum_version", 1), "requires.rulesets minimum_version must be a positive integer")
        if runtime_id in seen:
            raise ValueError(f"requires.rulesets contains duplicate id: {runtime_id}")
        seen.add(runtime_id)
        requirement = {"id": runtime_id, "minimum_version": minimum}
        if "maximum_version" in entry:
            maximum = _positive_int(entry["maximum_version"], "requires.rulesets maximum_version must be a positive integer")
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


def parse_plugin_version_parts(
    value: Any,
) -> tuple[tuple[int, ...], tuple[tuple[int, int, str], ...]] | None:
    """Parse a bounded plugin version into numeric core (1..4 parts) + optional prerelease parts."""

    text = str(value or "").strip()
    if text[:1] in {"v", "V"}:
        text = text[1:]
    if not text:
        return None
    text = text.split("+", 1)[0]
    core_text, sep, pre_text = text.partition("-")
    raw_parts = core_text.split(".")
    if not 1 <= len(raw_parts) <= 4:
        return None
    parts: list[int] = []
    for raw in raw_parts:
        if not (raw.isascii() and raw.isdigit()):
            return None
        parts.append(int(raw))
    if not parts:
        return None
    prerelease: list[tuple[int, int, str]] = []
    if sep:
        if not pre_text:
            return None
        for seg in pre_text.split("."):
            if not seg:
                return None
            if seg.isascii() and seg.isdigit():
                prerelease.append((0, int(seg), ""))
            else:
                prerelease.append((1, 0, seg.lower()))
    return tuple(parts), tuple(prerelease)


def compare_plugin_versions(left: Any, right: Any) -> int | None:
    """Compare two plugin versions, returning -1, 0, 1, or None if unparseable."""

    parsed_left = parse_plugin_version_parts(left)
    parsed_right = parse_plugin_version_parts(right)
    if parsed_left is None or parsed_right is None:
        return None
    left_core, left_pre = parsed_left
    right_core, right_pre = parsed_right
    width = max(len(left_core), len(right_core))
    left_padded = left_core + (0,) * (width - len(left_core))
    right_padded = right_core + (0,) * (width - len(right_core))
    if left_padded != right_padded:
        return -1 if left_padded < right_padded else 1
    if not left_pre and not right_pre:
        return 0
    if not left_pre:
        return 1
    if not right_pre:
        return -1
    if left_pre != right_pre:
        return -1 if left_pre < right_pre else 1
    return 0


def version_tuple(value: Any) -> tuple[int, ...]:
    """Parse the bounded numeric part of a plugin version for preflight."""
    parsed = parse_plugin_version_parts(value)
    if parsed is None:
        raise ValueError("plugin version is invalid")
    return parsed[0]


def plugin_version_satisfies(minimum: str, current: str) -> bool:
    """Return whether ``current`` satisfies a semantic minimum version."""
    return compare_plugin_versions(current, minimum) in (0, 1)


__all__ = [
    "compare_plugin_versions", "normalize_plugin_requirements", "normalize_ruleset_requirements",
    "parse_plugin_version_parts", "plugin_version_satisfies", "ruleset_version_satisfies", "version_tuple",
]
