"""Pure semver parsing and comparison shared by plugin host and composition."""
from __future__ import annotations

from typing import Any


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


__all__ = ["compare_plugin_versions", "parse_plugin_version_parts"]
