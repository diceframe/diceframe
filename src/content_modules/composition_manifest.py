"""Pure manifest and record parsing for L5b composition (not wired to host by default)."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
import json
from pathlib import Path
import re
from typing import Any

from src.content_modules.composition_diagnostics import (
    DEFINITION_DIAGNOSTIC_CODES,
    diagnostic,
)
from src.content_modules.composition_types import (
    CONTRIBUTION_ID_RE,
    PATCH_ID_RE,
    SHA256_RE,
    CompositionManifestValidation,
    DefinitionPatch,
    ParsedCustomKind,
    SpecError,
    format_patch_ref,
    parse_definition_ref,
    parse_patch_ref,
    parse_target_spec,
    resolve_target_declaration,
)
from src.content_modules.content_paths import normalize_relative_content_directory
from src.content_modules.custom_variant_records import (
    build_composition_policy,
    build_variant_schema,
    validate_plain_custom_record,
    validate_variant_custom_record,
)
from src.content_modules.refs import (
    CONTENT_KINDS,
    RESERVED_CUSTOM_KIND_NAMES,
    is_custom_kind_name,
)
from src.content_modules.version_requirements import (
    normalize_ruleset_requirements,
)

RECORD_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
LEGACY_CONTENT_FIELDS = frozenset({
    "kind", "contribution_id", "content_kind", "schema_version", "record_id_field",
    "keys", "required_keys", "enums", "ref_fields", "directory",
})
EXTENSION_CONTENT_FIELDS = frozenset({"target", "variant", "composition"})
CONTENT_CONTRIBUTION_FIELDS = LEGACY_CONTENT_FIELDS | EXTENSION_CONTENT_FIELDS
PATCH_CONTRIBUTION_FIELDS = frozenset({
    "kind", "contribution_id", "target", "patches",
})
PATCH_FIELDS = frozenset({
    "patch_id", "target_ref", "expected", "suggested_priority", "after", "optional", "operations",
})
PATCH_OPERATIONS = frozenset({
    "set", "unset", "append_unique", "remove_value", "replace_whole", "tombstone",
})
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORDS_PER_KIND = 1000
MAX_KEYS = 64
MAX_ENUM_VALUES = 32
MAX_ENUM_VALUE_CHARS = 64
MAX_REF_FIELDS = 8
MAX_PATCHES_PER_CONTRIBUTION = 128
MAX_PATCH_CONTRIBUTION_BYTES = 512 * 1024
MAX_OPERATIONS_PER_PATCH = 32
MAX_OPERATIONS_PER_COMPOSITION = 8192
RESERVED_CONTRIBUTION_ID_PREFIX = "legacy-"


def _string_tuple(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, (list, tuple)) or any(not isinstance(item, str) for item in value):
        return None
    return tuple(value)


def _contribution_id(entry: Mapping[str, Any]) -> str:
    raw = entry.get("contribution_id")
    value = raw.strip() if isinstance(raw, str) else ""
    if not isinstance(raw, str) or CONTRIBUTION_ID_RE.fullmatch(value) is None:
        raise SpecError("contribution_id_invalid", value or "missing")
    if value.startswith(RESERVED_CONTRIBUTION_ID_PREFIX):
        raise SpecError("contribution_id_reserved", value)
    return value


def _directory_disk_issue(directory: Path, relative: str) -> str | None:
    base = directory.resolve()
    current = base
    for part in relative.split("/"):
        current = current / part
        if current.is_symlink():
            return f"content_kind_directory_invalid:{relative}"
    try:
        resolved = current.resolve()
    except OSError:
        return f"content_kind_directory_missing:{relative}"
    if resolved == base or base not in resolved.parents:
        return f"content_kind_directory_invalid:{relative}"
    if not current.exists() or not current.is_dir():
        return f"content_kind_directory_missing:{relative}"
    return None


def parse_custom_content_spec(
    entry: Mapping[str, Any],
    *,
    package_id: str,
    plugin_type: str,
    requires_rulesets: tuple[Mapping[str, Any], ...],
    self_runtime_id: str = "",
    self_runtime_version: int = 1,
) -> ParsedCustomKind:
    """Validate an L2 + optional L5b custom kind declaration."""
    del package_id
    if not isinstance(entry, Mapping):
        raise SpecError("contributions_invalid", "entry_object")
    unknown = sorted(set(entry) - CONTENT_CONTRIBUTION_FIELDS)
    if unknown:
        raise SpecError("contribution_field_unknown", f"content.{unknown[0]}")
    contribution_id = _contribution_id(entry)

    raw_kind = entry.get("content_kind")
    kind = raw_kind.strip() if isinstance(raw_kind, str) else ""
    if not is_custom_kind_name(kind):
        raise SpecError("content_kind_invalid", kind or "missing")
    if kind in CONTENT_KINDS or kind in RESERVED_CUSTOM_KIND_NAMES:
        raise SpecError("content_kind_reserved", kind)

    schema_version = entry.get("schema_version", 1)
    if isinstance(schema_version, bool) or schema_version != 1:
        raise SpecError("content_kind_schema_version_unsupported", str(schema_version))

    has_variant = "variant" in entry
    keys = _string_tuple(entry.get("keys"))
    reserved = {"kind"} if has_variant else {"kind", "base", "overrides"}
    if (
        not keys or len(keys) > MAX_KEYS or len(set(keys)) != len(keys)
        or any(not RECORD_KEY_RE.fullmatch(key) or key in reserved for key in keys)
    ):
        raise SpecError("content_kind_schema_invalid", f"{kind}.keys")
    required = _string_tuple(entry.get("required_keys"))
    if required is None or len(set(required)) != len(required) or any(key not in keys for key in required):
        raise SpecError("content_kind_schema_invalid", f"{kind}.required_keys")
    record_id_field = entry.get("record_id_field")
    if (
        not isinstance(record_id_field, str)
        or RECORD_KEY_RE.fullmatch(record_id_field) is None
        or record_id_field in {"base", "overrides", "kind"}
        or record_id_field not in keys
        or record_id_field not in required
    ):
        raise SpecError("content_kind_schema_invalid", f"{kind}.record_id_field")

    enums_pairs: list[tuple[str, tuple[str, ...]]] = []
    if "enums" in entry:
        raw_enums = entry.get("enums")
        if not isinstance(raw_enums, Mapping):
            raise SpecError("content_kind_schema_invalid", f"{kind}.enums")
        for field_name, values in sorted(raw_enums.items(), key=lambda item: str(item[0])):
            value_tuple = _string_tuple(values)
            if (
                not isinstance(field_name, str)
                or field_name not in keys
                or value_tuple is None
                or not value_tuple
                or len(value_tuple) > MAX_ENUM_VALUES
                or len(set(value_tuple)) != len(value_tuple)
                or any(len(value) > MAX_ENUM_VALUE_CHARS for value in value_tuple)
            ):
                raise SpecError("content_kind_schema_invalid", f"{kind}.enums")
            enums_pairs.append((field_name, value_tuple))

    ref_fields = _string_tuple(entry.get("ref_fields", ()))
    if (
        ref_fields is None or len(ref_fields) > MAX_REF_FIELDS or len(set(ref_fields)) != len(ref_fields)
        or any(key not in keys for key in ref_fields)
    ):
        raise SpecError("content_kind_schema_invalid", f"{kind}.ref_fields")

    raw_directory = entry.get("directory")
    directory = normalize_relative_content_directory(raw_directory)
    if directory is None:
        detail = raw_directory if isinstance(raw_directory, str) and raw_directory else "missing"
        raise SpecError("content_kind_directory_invalid", detail)

    target = resolve_target_declaration(
        entry.get("target"),
        requires_rulesets=requires_rulesets,
        plugin_type=plugin_type,
        self_runtime_id=self_runtime_id,
        self_runtime_version=self_runtime_version,
        explicit="target" in entry,
    )
    variant = None
    if has_variant:
        variant = build_variant_schema(
            entry.get("variant"), keys=keys, record_id_field=record_id_field,
        )
    composition = None
    if "composition" in entry:
        composition = build_composition_policy(
            entry.get("composition"), keys=keys, record_id_field=record_id_field,
        )
    return ParsedCustomKind(
        content_kind=kind,
        contribution_id=contribution_id,
        record_id_field=record_id_field,
        keys=keys,
        required_keys=required,
        enums=tuple(enums_pairs),
        ref_fields=ref_fields,
        schema_version=int(schema_version),
        directory=directory,
        variant=variant,
        composition=composition,
        target=target,
        target_explicit="target" in entry,
    )


def _load_kind_records(
    spec: ParsedCustomKind,
    *,
    directory: Path,
    package_id: str,
    local_custom_kinds: tuple[str, ...],
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    kind = spec.content_kind
    issue = _directory_disk_issue(directory, spec.directory)
    if issue is not None:
        return {}, [issue]
    target = directory / spec.directory
    resolved = target.resolve()
    base = directory.resolve()
    files = sorted(
        (path for path in target.rglob("*.json") if path.is_file() or path.is_symlink()),
        key=lambda path: path.relative_to(target).as_posix(),
    )
    if len(files) > MAX_RECORDS_PER_KIND:
        return {}, [f"content_record_limit_exceeded:{kind}"]
    records: dict[str, dict[str, Any]] = {}
    seen_ids: set[str] = set()
    blockers: list[str] = []
    default_source = f"module:{package_id}"
    for path in files:
        label = path.relative_to(target).as_posix()
        try:
            if path.is_symlink() or not path.resolve().is_relative_to(resolved):
                blockers.append(f"content_record_unsafe_file:{kind}:{label}")
                continue
            if path.stat().st_size > MAX_RECORD_BYTES:
                blockers.append(f"content_record_too_large:{kind}:{label}")
                continue
            payload = path.read_bytes()
        except OSError:
            blockers.append(f"content_record_unreadable:{kind}:{label}")
            continue
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            blockers.append(f"content_record_invalid_json:{kind}:{label}")
            continue
        if not isinstance(parsed, Mapping):
            blockers.append(f"content_record_not_object:{kind}:{label}")
            continue
        try:
            if spec.variant is not None and ("base" in parsed or "overrides" in parsed):
                normalized = validate_variant_custom_record(spec, parsed, default_source=default_source)
            else:
                normalized = validate_plain_custom_record(
                    spec,
                    parsed,
                    default_source=default_source,
                    extra_kinds=local_custom_kinds,
                    file_label=label,
                )
        except SpecError as exc:
            if exc.code == "content_record_id_invalid":
                blockers.append(f"content_record_id_invalid:{kind}:{label}")
            else:
                blockers.append(exc.token)
            continue
        record_id = str(normalized[spec.record_id_field])
        if record_id in seen_ids:
            blockers.append(f"content_record_duplicate_id:{kind}.{record_id}")
            continue
        seen_ids.add(record_id)
        records[record_id] = normalized
    return ({} if blockers else records), blockers


def _parse_patch_operation(operation: Any, patch_id: str) -> dict[str, Any]:
    if not isinstance(operation, Mapping):
        raise SpecError("definition_patch_operations_invalid", "object_required")
    op = operation.get("op")
    if op not in PATCH_OPERATIONS:
        raise SpecError("definition_patch_operation_unknown", str(op or "missing"))
    if op in {"set", "append_unique", "remove_value"}:
        if set(operation) != {"op", "field", "value"} or not RECORD_KEY_RE.fullmatch(str(operation.get("field") or "")):
            raise SpecError("definition_patch_operation_invalid", str(op))
    elif op == "unset":
        if set(operation) != {"op", "field"} or not RECORD_KEY_RE.fullmatch(str(operation.get("field") or "")):
            raise SpecError("definition_patch_operation_invalid", "unset")
    elif op == "replace_whole":
        if set(operation) != {"op", "record"} or not isinstance(operation.get("record"), Mapping):
            raise SpecError("definition_patch_operation_invalid", "replace_whole")
    elif set(operation) != {"op"}:
        raise SpecError("definition_patch_operation_invalid", "tombstone")
    return deepcopy(dict(operation))


def parse_definition_patch_contribution(
    entry: Mapping[str, Any],
    *,
    package_id: str,
) -> list[DefinitionPatch]:
    """Validate one ``definition_patch`` contribution into typed patches."""
    if not isinstance(entry, Mapping):
        raise SpecError("definition_patch_entry_invalid", "object_required")
    unknown = sorted(set(entry) - PATCH_CONTRIBUTION_FIELDS)
    if unknown:
        raise SpecError("definition_patch_entry_invalid", f"unknown:{unknown[0]}")
    try:
        encoded = json.dumps(
            entry, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise SpecError("definition_patch_entry_invalid", "json") from exc
    if len(encoded) > MAX_PATCH_CONTRIBUTION_BYTES:
        raise SpecError("composition_budget_exceeded", "patch_contribution_bytes")
    contribution_id = _contribution_id(entry)
    target = parse_target_spec(entry.get("target"))
    if target.scope != "ruleset":
        raise SpecError("definition_target_invalid", "patch_requires_ruleset_target")
    raw_patches = entry.get("patches")
    if not isinstance(raw_patches, list) or not raw_patches or len(raw_patches) > MAX_PATCHES_PER_CONTRIBUTION:
        raise SpecError("definition_patch_entry_invalid", "patches_count")
    result: list[DefinitionPatch] = []
    seen_ids: set[str] = set()
    for raw in raw_patches:
        if not isinstance(raw, Mapping):
            raise SpecError("definition_patch_entry_invalid", "patch_object")
        unknown_patch = sorted(set(raw) - PATCH_FIELDS)
        if unknown_patch:
            raise SpecError("definition_patch_entry_invalid", f"unknown:{unknown_patch[0]}")
        patch_id = raw.get("patch_id")
        if not isinstance(patch_id, str) or not PATCH_ID_RE.fullmatch(patch_id):
            raise SpecError("definition_patch_id_invalid", str(patch_id or "missing"))
        if patch_id in seen_ids:
            raise SpecError("definition_patch_id_duplicate", patch_id)
        seen_ids.add(patch_id)
        raw_ref = raw.get("target_ref")
        if isinstance(raw_ref, Mapping) and "digest" in raw_ref:
            raise SpecError("definition_patch_target_invalid", "digest_belongs_in_expected")
        target_ref = parse_definition_ref(
            raw_ref, default_source="", require_explicit=True,
            error_code="definition_patch_target_invalid",
        )
        expected = raw.get("expected", {})
        if not isinstance(expected, Mapping) or set(expected) - {"schema_version", "digest"}:
            raise SpecError("definition_patch_entry_invalid", "expected_fields")
        expected_schema = expected.get("schema_version")
        expected_digest = expected.get("digest", "")
        if expected:
            if expected_schema is None and not expected_digest:
                raise SpecError("definition_patch_entry_invalid", "expected_empty")
            if expected_schema is not None and (
                isinstance(expected_schema, bool) or not isinstance(expected_schema, int) or expected_schema < 1
            ):
                raise SpecError("definition_patch_entry_invalid", "expected_schema_version")
            if expected_digest and (not isinstance(expected_digest, str) or not SHA256_RE.fullmatch(expected_digest)):
                raise SpecError("definition_patch_entry_invalid", "expected_digest")
        if not isinstance(expected_digest, str):
            raise SpecError("definition_patch_entry_invalid", "expected_digest")
        priority = raw.get("suggested_priority", 0)
        if isinstance(priority, bool) or not isinstance(priority, int) or not -10000 <= priority <= 10000:
            raise SpecError("definition_patch_priority_invalid", str(priority))
        optional = raw.get("optional", False)
        if not isinstance(optional, bool):
            raise SpecError("definition_patch_entry_invalid", "optional_bool")
        raw_after = raw.get("after", [])
        if (
            not isinstance(raw_after, list) or len(raw_after) > 64
            or len(set(item for item in raw_after if isinstance(item, str))) != len(raw_after)
        ):
            raise SpecError("definition_patch_after_invalid", "after_list")
        self_ref = format_patch_ref(package_id, contribution_id, patch_id)
        after: list[str] = []
        for item in raw_after:
            parse_patch_ref(item)
            if item == self_ref:
                raise SpecError("definition_patch_after_self", self_ref)
            after.append(item)
        raw_ops = raw.get("operations")
        if not isinstance(raw_ops, list) or not raw_ops or len(raw_ops) > MAX_OPERATIONS_PER_PATCH:
            raise SpecError("definition_patch_operations_invalid", patch_id)
        if len(raw_ops) != 1 and any(isinstance(op, Mapping) and op.get("op") == "tombstone" for op in raw_ops):
            raise SpecError("definition_patch_tombstone_operation_invalid", patch_id)
        operations = tuple(_parse_patch_operation(operation, patch_id) for operation in raw_ops)
        result.append(DefinitionPatch(
            patch_id=patch_id,
            contribution_id=contribution_id,
            package_id=package_id,
            target=target,
            target_ref=target_ref,
            expected_schema_version=expected_schema,
            expected_digest=expected_digest,
            priority=priority,
            after=tuple(sorted(after)),
            optional=optional,
            operations=operations,
        ))
    return result


def parse_composition_package(
    manifest: Mapping[str, Any],
    *,
    directory: Path | None = None,
    allow_extensions: bool = False,
) -> CompositionManifestValidation:
    """Parse L2/L5b declarations for one package without changing host behavior.

    ``allow_extensions=False`` mirrors the L5b1 host boundary: new fields and
    the new contribution kind are rejected with their stable unknown tokens.
    """
    manifest = dict(manifest or {})
    package_id = str(manifest.get("id") or "").strip()
    plugin_type = str(manifest.get("plugin_type") or "").strip()
    if not package_id:
        return CompositionManifestValidation(blockers=("definition_target_invalid:package_id",))
    raw_contributions = manifest.get("declared_contributions")
    entries = raw_contributions if isinstance(raw_contributions, list) else []

    if not allow_extensions:
        legacy_blockers: list[str] = []
        for entry in entries:
            if not isinstance(entry, Mapping):
                continue
            kind = entry.get("kind")
            if kind == "content" and set(entry) - LEGACY_CONTENT_FIELDS:
                field_name = sorted(set(entry) - LEGACY_CONTENT_FIELDS)[0]
                legacy_blockers.append(f"contribution_field_unknown:content.{field_name}")
            elif kind == "definition_patch":
                legacy_blockers.append("contribution_kind_unknown:definition_patch")
        if legacy_blockers:
            return CompositionManifestValidation(
                package_id=package_id,
                blockers=tuple(sorted(set(legacy_blockers))),
            )

    try:
        ruleset_reqs = tuple(normalize_ruleset_requirements(manifest))
    except ValueError as exc:
        return CompositionManifestValidation(
            package_id=package_id,
            blockers=(f"definition_target_invalid:{str(exc)}",),
        )
    self_runtime = manifest.get("ruleset_runtime")
    self_runtime_id = str(self_runtime.get("runtime_id") or "") if isinstance(self_runtime, Mapping) else ""
    raw_self_version = self_runtime.get("runtime_version", 1) if isinstance(self_runtime, Mapping) else 1
    self_runtime_version = (
        raw_self_version
        if isinstance(raw_self_version, int) and not isinstance(raw_self_version, bool) and raw_self_version >= 1
        else 1
    )

    blockers: list[str] = []
    diagnostics: list[dict[str, Any]] = []
    declarations: list[ParsedCustomKind] = []
    patches: list[DefinitionPatch] = []
    seen_contributions: set[str] = set()
    seen_kinds: set[str] = set()
    seen_directories: set[str] = set()
    operation_count = 0

    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        kind = entry.get("kind")
        if kind not in {"content", "definition_patch"}:
            continue
        if kind == "content" and plugin_type != "content-pack":
            blockers.append(f"contributions_plugin_type_unsupported:{plugin_type or 'missing'}")
            continue
        if kind == "definition_patch" and plugin_type not in {"content-pack", "ruleset-runtime"}:
            blockers.append(f"contributions_plugin_type_unsupported:{plugin_type or 'missing'}")
            continue
        try:
            contribution_id = _contribution_id(entry)
            if contribution_id in seen_contributions:
                raise SpecError("contribution_id_duplicate", contribution_id)
            seen_contributions.add(contribution_id)
            if kind == "content":
                spec = parse_custom_content_spec(
                    entry,
                    package_id=package_id,
                    plugin_type=plugin_type,
                    requires_rulesets=ruleset_reqs,
                    self_runtime_id=self_runtime_id,
                    self_runtime_version=self_runtime_version,
                )
                if spec.content_kind in seen_kinds:
                    raise SpecError("content_kind_duplicate", spec.content_kind)
                if spec.directory in seen_directories:
                    raise SpecError("content_kind_directory_duplicate", spec.directory)
                seen_kinds.add(spec.content_kind)
                seen_directories.add(spec.directory)
                declarations.append(spec)
            else:
                parsed_patches = parse_definition_patch_contribution(entry, package_id=package_id)
                for patch in parsed_patches:
                    matching = [
                        req for req in ruleset_reqs if req["id"] == patch.target.runtime_id
                    ]
                    self_ok = bool(
                        self_runtime_id
                        and patch.target.runtime_id == self_runtime_id
                        and patch.target.minimum_runtime_version <= self_runtime_version
                    )
                    if not self_ok and (
                        not matching
                        or patch.target.minimum_runtime_version < int(matching[0].get("minimum_version", 1))
                    ):
                        raise SpecError("definition_target_not_required", patch.target.runtime_id)
                operation_count += sum(len(patch.operations) for patch in parsed_patches)
                if operation_count > MAX_OPERATIONS_PER_COMPOSITION:
                    raise SpecError("composition_budget_exceeded", "operations_per_composition")
                patches.extend(parsed_patches)
        except SpecError as exc:
            blockers.append(exc.token)
            code = exc.code if exc.code in DEFINITION_DIAGNOSTIC_CODES else "definition_patch_entry_invalid"
            diagnostics.append(diagnostic(code, stage="validate", package_id=package_id, params={"detail": exc.detail}))

    records: dict[str, dict[str, dict[str, Any]]] = {}
    if directory is not None and not blockers:
        local_kinds = tuple(spec.content_kind for spec in declarations)
        for spec in declarations:
            loaded, record_blockers = _load_kind_records(
                spec,
                directory=directory,
                package_id=package_id,
                local_custom_kinds=local_kinds,
            )
            blockers.extend(record_blockers)
            if loaded:
                records[spec.content_kind] = loaded

    return CompositionManifestValidation(
        package_id=package_id,
        declarations=tuple(declarations),
        patches=tuple(patches),
        records=records,
        blockers=tuple(dict.fromkeys(sorted(set(blockers)))),
        diagnostics=tuple(diagnostics),
    )


__all__ = [
    "CONTENT_CONTRIBUTION_FIELDS",
    "LEGACY_CONTENT_FIELDS",
    "parse_composition_package",
    "parse_custom_content_spec",
    "parse_definition_patch_contribution",
]
