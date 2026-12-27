"""Structural validation for ``mechanics`` contributions (ADR-0019, ABI v1).

L1 only validates the declaration shape: field closure, ids, entry path,
digest format/match, api_version, hooks, capabilities, state version and
limits. It never imports ``wasmtime``, never parses the wasm binary and never
executes guest code; execution (and the host-dependency gate) belongs to L3.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path
from typing import Any, Mapping

MECHANICS_CONTRIBUTION_FIELDS = frozenset({
    "kind",
    "contribution_id",
    "entry",
    "sha256",
    "api_version",
    "hooks",
    "capabilities",
    "state_schema_version",
    "limits",
})
MECHANICS_HOOKS = frozenset({"derive", "available_actions", "resolve", "on_event"})
MECHANICS_CAPABILITIES = frozenset({"rng", "state"})
MECHANICS_LIMIT_FIELDS = frozenset({"fuel_per_call", "timeout_ms"})
FUEL_MIN = 10_000
FUEL_MAX = 10_000_000
TIMEOUT_MIN = 10
TIMEOUT_MAX = 250
_SHA256_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
# Characters that Windows rejects in path segments (also drive/ADS separators on
# other platforms) and control characters, so path shape does not depend on
# which OS happens to run validation.
_BAD_SEGMENT_CHARS = frozenset('<>:"|?*')


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _entry_relative(raw_entry: Any) -> str:
    """Normalise one relative ``.wasm`` entry path, or fail closed to ``""``."""

    if not isinstance(raw_entry, str) or not raw_entry.strip():
        return ""
    normalized = raw_entry.strip().replace("\\", "/")
    candidate = Path(normalized)
    if (
        candidate.is_absolute()
        or bool(candidate.anchor)
        or not normalized.lower().endswith(".wasm")
    ):
        return ""
    for part in candidate.parts:
        if part in ("..", "", ".", "/"):
            return ""
        if any(ch in _BAD_SEGMENT_CHARS or ord(ch) < 32 for ch in part):
            return ""
        if part != part.rstrip(" ."):
            return ""
    return normalized


def _safe_entry(path: Path, root: Path) -> bool:
    if path.is_symlink():
        return False
    try:
        resolved = path.resolve()
    except OSError:
        return False
    return resolved == root or root in resolved.parents


def _exact_case_parts(root: Path, parts: tuple[str, ...]) -> bool:
    """Require each segment to match the real on-disk name case-sensitively."""

    current = root
    for part in parts:
        try:
            names = {child.name for child in os.scandir(current)}
        except OSError:
            return False
        if part not in names:
            return False
        current = current / part
    return True


def mechanics_entry_path(directory: Path, raw_entry: Any) -> Path | None:
    """Resolve one declared entry path inside ``directory`` (safe, exact case).

    Returns ``None`` when the path is not a relative ``.wasm`` name, escapes
    the package root (including symlinks) or does not match the on-disk name
    case-sensitively.  File existence is not checked here.
    """

    relative = _entry_relative(raw_entry)
    if not relative:
        return None
    root = directory.resolve()
    target = root / relative
    if not _safe_entry(target, root):
        return None
    if not _exact_case_parts(root, Path(relative).parts):
        return None
    return target


def validate_mechanics_contribution(
    entry: Mapping[str, Any],
    *,
    directory: Path | None = None,
) -> tuple[str, ...]:
    """Return stable blockers for one explicit ``mechanics`` contribution."""

    blockers: list[str] = []
    for field in sorted(set(entry) - MECHANICS_CONTRIBUTION_FIELDS):
        blockers.append(f"contribution_field_unknown:mechanics.{field}")

    raw_entry = entry.get("entry")
    if not isinstance(raw_entry, str) or not raw_entry.strip():
        blockers.append("mechanics_entry_missing")
        relative = ""
    else:
        relative = _entry_relative(raw_entry)
        if not relative:
            blockers.append("mechanics_entry_invalid")

    raw_digest = entry.get("sha256")
    digest_text = raw_digest.strip() if isinstance(raw_digest, str) else ""
    digest_ok = _SHA256_RE.fullmatch(digest_text) is not None
    if not digest_ok:
        blockers.append("mechanics_digest_invalid")

    if not _is_int(entry.get("api_version")) or entry.get("api_version") != 1:
        blockers.append("mechanics_unsupported_api_version")

    hooks = entry.get("hooks")
    if (
        not isinstance(hooks, list)
        or not hooks
        or not all(isinstance(item, str) for item in hooks)
        or len(set(hooks)) != len(hooks)
    ):
        blockers.append("mechanics_hooks_invalid")
    elif not set(hooks) <= MECHANICS_HOOKS:
        blockers.append("mechanics_unknown_hook")

    capabilities = entry.get("capabilities")
    if (
        not isinstance(capabilities, list)
        or not all(isinstance(item, str) for item in capabilities)
        or len(set(capabilities)) != len(capabilities)
        or not set(capabilities) <= MECHANICS_CAPABILITIES
    ):
        blockers.append("mechanics_unknown_capability")

    state_version = entry.get("state_schema_version")
    if (
        isinstance(state_version, bool)
        or not isinstance(state_version, int)
        or state_version < 1
    ):
        blockers.append("mechanics_state_schema_version_invalid")

    limits = entry.get("limits")
    if limits is not None:
        if not isinstance(limits, Mapping):
            blockers.append("mechanics_limit_invalid")
        else:
            for field in sorted(set(limits) - MECHANICS_LIMIT_FIELDS):
                blockers.append(f"contribution_field_unknown:mechanics.limits.{field}")
            if "fuel_per_call" in limits:
                value = limits["fuel_per_call"]
                if not _is_int(value) or not FUEL_MIN <= value <= FUEL_MAX:
                    blockers.append("mechanics_limit_out_of_range:fuel_per_call")
            if "timeout_ms" in limits:
                value = limits["timeout_ms"]
                if not _is_int(value) or not TIMEOUT_MIN <= value <= TIMEOUT_MAX:
                    blockers.append("mechanics_limit_out_of_range:timeout_ms")

    if directory is not None and relative:
        root = directory.resolve()
        target = root / relative
        if not _safe_entry(target, root):
            blockers.append("mechanics_entry_invalid")
        elif not target.is_file():
            blockers.append("mechanics_entry_missing")
        elif not _exact_case_parts(root, Path(relative).parts):
            blockers.append("mechanics_entry_invalid")
        else:
            try:
                payload = target.read_bytes()
            except OSError:
                blockers.append("mechanics_entry_unreadable")
            else:
                if digest_ok:
                    actual = hashlib.sha256(payload).hexdigest()
                    if digest_text != f"sha256:{actual}":
                        blockers.append("mechanics_digest_mismatch")

    return tuple(blockers)


__all__ = [
    "MECHANICS_CAPABILITIES",
    "MECHANICS_CONTRIBUTION_FIELDS",
    "MECHANICS_HOOKS",
    "MECHANICS_LIMIT_FIELDS",
    "mechanics_entry_path",
    "validate_mechanics_contribution",
]
