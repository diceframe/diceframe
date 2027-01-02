"""Pack-scoped read-only shared libraries and save content closure (R1-6).

A content pack explicitly declares its shared libraries in ``plugin.json`` and
each adventure declares the libraries it actually uses in ``manifest.json``.
Directory presence never loads a library.  Local short refs resolve only inside
the selected adventure; explicit ``shared_library:<id>`` refs carry ContentRef
source identity and digest and are composed into a read-only view without
merging another adventure's progress or world state.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import re
from pathlib import Path
from typing import Any


SHARED_LIBRARY_SOURCE = "shared_library"
SHARED_LIBRARY_SCHEMA = 1
SHARED_LIBRARY_KEYS = frozenset({"schema_version", "kind", "library_id", "version", "entities"})
CLOSURE_KEY = "content_closure"


class SharedLibraryError(ValueError):
    """Fail-closed shared library or content-closure error with stable code."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code


@dataclass(frozen=True)
class SharedLibrarySpec:
    """One explicitly declared, digest-verified, read-only library."""

    library_id: str
    version: str
    path: Path
    digest: str
    entities: dict[str, dict[str, dict[str, Any]]]


def canonical_entities_digest(entities: Mapping[str, Any]) -> str:
    """Canonical sha256 over one library's entity definitions."""

    raw = json.dumps(dict(entities), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _canonical_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _require_text(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SharedLibraryError("shared_library_invalid", f"{label} must be a non-empty string")
    return value.strip()


def _validate_entities(raw: Any) -> dict[str, dict[str, dict[str, Any]]]:
    if not isinstance(raw, dict):
        raise SharedLibraryError("shared_library_invalid", "entities must be an object")
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for kind, group in raw.items():
        if not isinstance(kind, str) or not kind or not isinstance(group, dict):
            raise SharedLibraryError("shared_library_invalid", "entity groups must be objects")
        rows: dict[str, dict[str, Any]] = {}
        for entity_id, entity in group.items():
            if not isinstance(entity_id, str) or not entity_id or not isinstance(entity, dict):
                raise SharedLibraryError("shared_library_invalid", "entities must be objects")
            rows[entity_id] = deepcopy(entity)
        out[kind] = rows
    return out


def parse_declared_libraries(plugin_manifest: Mapping[str, Any], *, plugin_dir: Path) -> dict[str, dict[str, str]]:
    """Read explicit ``shared_libraries`` declarations; never scan directories."""

    declared = plugin_manifest.get("shared_libraries")
    if declared is None:
        return {}
    if not isinstance(declared, list):
        raise SharedLibraryError("shared_library_declaration_invalid", "shared_libraries must be an array")
    base = plugin_dir.resolve()
    out: dict[str, dict[str, str]] = {}
    for row in declared:
        if not isinstance(row, dict):
            raise SharedLibraryError("shared_library_declaration_invalid", "shared library entry must be an object")
        library_id = _require_text(row.get("library_id"), "library_id")
        version = _require_text(row.get("version"), "version")
        digest = _require_text(row.get("digest"), "digest")
        raw_path = _require_text(row.get("path"), "path").replace("\\", "/")
        candidate = Path(raw_path)
        if (
            candidate.is_absolute()
            or candidate.drive
            or any(part in {"", ".", ".."} for part in raw_path.split("/"))
        ):
            raise SharedLibraryError("shared_library_path_unsafe", "library path must stay inside the plugin")
        unresolved = base / candidate
        current = base
        for part in candidate.parts:
            current = current / part
            if current.is_symlink():
                raise SharedLibraryError("shared_library_path_unsafe", "library path must not traverse symlinks")
        resolved = unresolved.resolve()
        if resolved != base and base not in resolved.parents:
            raise SharedLibraryError("shared_library_path_unsafe", "library path escapes the plugin")
        if not resolved.is_dir() or not (resolved / "library.json").is_file():
            raise SharedLibraryError("shared_library_missing", "declared library.json is missing")
        if library_id in out:
            raise SharedLibraryError("shared_library_declaration_invalid", "duplicate library_id")
        out[library_id] = {
            "library_id": library_id, "version": version, "digest": digest,
            "path": str(resolved),
        }
    return out


def parse_declared_dependencies(adventure_manifest: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    """Read explicit ``shared_dependencies`` from one adventure manifest."""

    declared = adventure_manifest.get("shared_dependencies")
    if declared is None:
        return {}
    if not isinstance(declared, list):
        raise SharedLibraryError("shared_dependency_invalid", "shared_dependencies must be an array")
    out: dict[str, dict[str, str]] = {}
    for row in declared:
        if not isinstance(row, dict):
            raise SharedLibraryError("shared_dependency_invalid", "dependency entry must be an object")
        library_id = _require_text(row.get("library_id"), "library_id")
        version = _require_text(row.get("version"), "version")
        digest = _require_text(row.get("digest"), "digest")
        if library_id in out:
            raise SharedLibraryError("shared_dependency_invalid", "duplicate dependency")
        out[library_id] = {"library_id": library_id, "version": version, "digest": digest}
    return out


def load_shared_library(declaration: Mapping[str, str]) -> SharedLibrarySpec:
    """Load and digest-verify one declared library from its immutable definition."""

    library_id = _require_text(declaration.get("library_id"), "library_id")
    version = _require_text(declaration.get("version"), "version")
    expected_digest = _require_text(declaration.get("digest"), "digest")
    root = Path(_require_text(declaration.get("path"), "path"))
    if root.is_symlink() or not root.is_dir():
        raise SharedLibraryError("shared_library_missing", "library directory is missing")
    try:
        payload = json.loads((root / "library.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SharedLibraryError("shared_library_invalid", "library.json is unreadable") from exc
    if not isinstance(payload, dict) or set(payload) - SHARED_LIBRARY_KEYS:
        raise SharedLibraryError("shared_library_invalid", "library.json has unknown fields")
    if payload.get("schema_version") != SHARED_LIBRARY_SCHEMA or payload.get("kind") != "shared_library":
        raise SharedLibraryError("shared_library_invalid", "library.json identity is invalid")
    if payload.get("library_id") != library_id or payload.get("version") != version:
        raise SharedLibraryError("shared_library_identity_mismatch", "library identity does not match declaration")
    entities = _validate_entities(payload.get("entities"))
    actual_digest = canonical_entities_digest(entities)
    if actual_digest != expected_digest:
        raise SharedLibraryError("shared_library_digest_mismatch", "library content digest changed")
    return SharedLibrarySpec(
        library_id=library_id, version=version, path=root, digest=actual_digest, entities=entities,
    )


def compose_content_view(
    bundle_entities: Mapping[str, Mapping[str, Any]],
    libraries: Mapping[str, SharedLibrarySpec],
) -> dict[tuple[str, str], dict[str, dict[str, Any]]]:
    """Compose selected adventure + explicitly declared libraries into a read-only view."""

    view: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for kind, group in bundle_entities.items():
        if isinstance(group, dict):
            view[("adventure_local", kind)] = deepcopy(dict(group))
    for library_id, spec in libraries.items():
        for kind, group in spec.entities.items():
            key = (f"{SHARED_LIBRARY_SOURCE}:{library_id}", kind)
            bucket = view.setdefault(key, {})
            for entity_id, entity in group.items():
                if entity_id in bucket:
                    raise SharedLibraryError("shared_library_conflict", "duplicate shared entity identity")
                bucket[entity_id] = deepcopy(entity)
    return view


def _source_bucket(source: str) -> str:
    kind, _, owner = source.partition(":")
    if kind == "adventure":
        return "adventure_local"
    if kind == SHARED_LIBRARY_SOURCE:
        return f"{SHARED_LIBRARY_SOURCE}:{owner}"
    return ""


_REF_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")


def _valid_part(value: Any) -> bool:
    return isinstance(value, str) and _REF_ID_RE.fullmatch(value.strip()) is not None


def _parse_ref(raw: Any, default_source: str) -> tuple[str, str, str, str]:
    """Parse a ContentRef v2 dict or a bare ``kind:id`` string without guessing source."""

    if isinstance(raw, dict):
        source = str(raw.get("source") or default_source).strip()
        kind = raw.get("kind")
        ref_id = raw.get("id")
        digest = raw.get("digest", "")
        if not isinstance(digest, str):
            raise SharedLibraryError("shared_ref_invalid", "reference digest must be a string")
    elif isinstance(raw, str) and ":" in raw:
        source = str(default_source or "").strip()
        kind, _, ref_id = (part.strip() for part in raw.strip().partition(":"))
        digest = ""
    else:
        raise SharedLibraryError("shared_ref_invalid", "reference must be a kind:id string or ContentRef object")
    if not source or ":" not in source or not _valid_part(kind) or not _valid_part(ref_id):
        raise SharedLibraryError("shared_ref_invalid", "reference fields are malformed")
    return source, str(kind).strip(), str(ref_id).strip(), digest.strip()


def resolve_explicit_ref(
    raw: Any,
    view: Mapping[tuple[str, str], dict[str, dict[str, Any]]],
    *,
    declared_libraries: Mapping[str, Mapping[str, str]],
    default_source: str = "adventure:local",
) -> dict[str, Any]:
    """Resolve one ContentRef without any silent local/shared/global fallback."""

    source, kind, ref_id, digest = _parse_ref(raw, default_source)
    bucket = _source_bucket(source)
    if not bucket:
        raise SharedLibraryError("shared_ref_source_unsupported", "reference source is not an adventure or shared library")
    if bucket != "adventure_local":
        library_id = bucket.partition(":")[2]
        declared = declared_libraries.get(library_id)
        if declared is None:
            raise SharedLibraryError("shared_library_undeclared", "shared library is not declared by this adventure")
        if digest and digest != declared.get("digest"):
            raise SharedLibraryError("shared_ref_digest_mismatch", "shared ref digest does not match declared library")
    bucket_rows = view.get((bucket, kind)) or {}
    entity = bucket_rows.get(ref_id)
    if entity is None:
        raise SharedLibraryError("shared_ref_unresolved", "reference does not resolve in its declared source")
    return deepcopy(entity)


def content_closure(
    adventure_digest: str,
    libraries: Mapping[str, SharedLibrarySpec],
) -> dict[str, Any]:
    """Stable dependency lock saved with the run binding."""

    items = [
        {"library_id": spec.library_id, "version": spec.version, "digest": spec.digest}
        for spec in sorted(libraries.values(), key=lambda item: item.library_id)
    ]
    payload = {"adventure_digest": str(adventure_digest), "libraries": items}
    encoded = _canonical_json(payload)
    return {
        "digest": "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "adventure_digest": payload["adventure_digest"],
        "libraries": items,
    }


def collect_shared_library_sources(entities: Mapping[str, Any]) -> set[str]:
    """Return every shared library id referenced by explicit ContentRef v2 dicts."""

    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            source = node.get("source")
            if (
                isinstance(source, str)
                and source.startswith(f"{SHARED_LIBRARY_SOURCE}:")
                and node.get("kind") is not None
                and node.get("id") is not None
            ):
                library_id = source.partition(":")[2].strip()
                if library_id:
                    found.add(library_id)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(entities)
    return found


def _closure_from(value: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    nested = value.get(CLOSURE_KEY)
    if isinstance(nested, Mapping):
        return nested
    if "libraries" in value and "digest" in value:
        return value
    return None


def compare_closure(
    binding: Mapping[str, Any] | None,
    expected: Mapping[str, Any] | None,
    *,
    available_libraries: Mapping[str, SharedLibrarySpec] | None = None,
) -> list[str]:
    """Return specific recoverable reasons for a changed/missing content closure.

    ``binding`` may be a persisted binding or a saved closure dict; ``expected``
    is the currently resolved closure (or ``None`` when dependencies vanished).
    """

    saved = _closure_from(binding)
    if saved is None:
        return []
    target = _closure_from(expected) if expected is not None else None
    reasons: list[str] = []
    if target is not None and str(saved.get("adventure_digest") or "") != str(target.get("adventure_digest") or ""):
        reasons.append("adventure_changed")
    saved_libs = {
        str(item.get("library_id") or ""): item
        for item in (saved.get("libraries") or []) if isinstance(item, dict) and item.get("library_id")
    }
    expected_libs = {
        str(item.get("library_id") or ""): item
        for item in ((target or {}).get("libraries") or []) if isinstance(item, dict) and item.get("library_id")
    }
    available = available_libraries or {}
    for library_id in sorted(set(saved_libs) | set(expected_libs)):
        saved_row = saved_libs.get(library_id)
        expected_row = expected_libs.get(library_id)
        if (saved_row is None) != (expected_row is None):
            reasons.append(f"dependency_missing:{library_id}")
        actual = available.get(library_id)
        if actual is None:
            if saved_row is not None:
                reasons.append(f"missing_library:{library_id}")
            continue
        baseline = saved_row or expected_row or {}
        if str(actual.version) != str(baseline.get("version") or ""):
            reasons.append(f"version_changed:{library_id}")
        if str(actual.digest) != str(baseline.get("digest") or ""):
            reasons.append(f"digest_changed:{library_id}")
        if saved_row is not None and expected_row is not None:
            if str(saved_row.get("version") or "") != str(expected_row.get("version") or ""):
                reasons.append(f"version_changed:{library_id}")
            if str(saved_row.get("digest") or "") != str(expected_row.get("digest") or ""):
                reasons.append(f"digest_changed:{library_id}")
    return sorted(set(reasons))

__all__ = [
    "CLOSURE_KEY",
    "SHARED_LIBRARY_SOURCE",
    "SharedLibraryError",
    "SharedLibrarySpec",
    "canonical_entities_digest",
    "collect_shared_library_sources",
    "collect_shared_library_sources",
    "compare_closure",
    "compose_content_view",
    "content_closure",
    "load_shared_library",
    "parse_declared_dependencies",
    "parse_declared_libraries",
    "resolve_explicit_ref",
]
