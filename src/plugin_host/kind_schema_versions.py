"""Per-kind schema version declaration and support checks for manifests (C3).

Shape errors raise ASCII ``ValueError`` messages so strict callers can surface
stable machine-readable tokens without changing localized text. Untrusted
marketplace index data uses ``marketplace_kind_schema_versions`` (tolerant).
"""
from __future__ import annotations

from collections.abc import Callable, Mapping
import re
from typing import Any

KIND_SCHEMA_VERSIONS_FIELD = "kind_schema_versions"
MAX_KIND_SCHEMA_VERSIONS = 32
_KIND_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _valid_kind_key(key: Any) -> bool:
    return isinstance(key, str) and _KIND_KEY_RE.fullmatch(key) is not None


def _valid_version(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def parse_kind_schema_versions(manifest: Mapping[str, Any]) -> dict[str, int]:
    """Validate and normalize manifest ``kind_schema_versions`` (sorted keys)."""
    manifest = manifest or {}
    raw = manifest.get(KIND_SCHEMA_VERSIONS_FIELD)
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("kind_schema_versions must be an object")
    if len(raw) > MAX_KIND_SCHEMA_VERSIONS:
        raise ValueError(
            f"kind_schema_versions supports at most {MAX_KIND_SCHEMA_VERSIONS} entries"
        )
    parsed: dict[str, int] = {}
    for key in sorted(raw, key=lambda item: str(item)):
        if not _valid_kind_key(key):
            raise ValueError(f"kind_schema_versions kind key is invalid: {key!r}")
        value = raw[key]
        if not _valid_version(value):
            raise ValueError(f"kind_schema_versions version for {key} must be a positive integer")
        parsed[key] = int(value)
    return parsed


def marketplace_kind_schema_versions(manifest: Mapping[str, Any]) -> dict[str, int]:
    """Tolerant bounded subset read of ``kind_schema_versions`` from a remote index."""
    if not isinstance(manifest, Mapping):
        return {}
    raw = manifest.get(KIND_SCHEMA_VERSIONS_FIELD)
    if not isinstance(raw, dict):
        return {}
    result: dict[str, int] = {}
    for key in sorted(raw, key=lambda item: str(item)):
        if not _valid_kind_key(key) or not _valid_version(raw[key]):
            continue
        result[key] = int(raw[key])
        if len(result) >= MAX_KIND_SCHEMA_VERSIONS:
            break
    return result


def kind_schema_version_issues(
    versions: Mapping[str, int],
    *,
    custom_kind_schemas: Mapping[str, int],
    contract_lookup: Callable[[str], Any | None],
) -> list[str]:
    """Return stable blockers for per-kind schema versions unsupported by host.

    Custom kinds declared by this package compare against their own declared
    schema version; other kinds compare against the target ruleset's supported
    ``KindContract.schema_version``. ``declared_only`` kinds cannot be claimed.
    """
    issues: list[str] = []
    for kind in sorted(versions):
        version = int(versions[kind])
        if kind in custom_kind_schemas:
            if int(custom_kind_schemas[kind]) != version:
                issues.append(f"kind_schema_version_conflict:{kind}")
            continue
        contract = contract_lookup(kind)
        if contract is None:
            issues.append(f"kind_schema_version_kind_unknown:{kind}")
            continue
        if str(getattr(contract, "support_level", "")) != "supported":
            issues.append(f"kind_schema_version_kind_unsupported:{kind}")
            continue
        if int(getattr(contract, "schema_version", 0) or 0) != version:
            issues.append(f"kind_schema_version_unsupported:{kind}:{version}")
    return issues


__all__ = [
    "KIND_SCHEMA_VERSIONS_FIELD",
    "MAX_KIND_SCHEMA_VERSIONS",
    "kind_schema_version_issues",
    "marketplace_kind_schema_versions",
    "parse_kind_schema_versions",
]
