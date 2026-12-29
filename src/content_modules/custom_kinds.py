"""Author-defined content kinds for content packs (L2).

A content pack may declare its own record kinds in the manifest
``declared_contributions`` list (an entry with ``kind: "content"``).  Each
declaration names the kind, its top-level record shape (the same shape
language as :class:`KindContract`) and one data directory holding one JSON
object per record.

Validation is structural and fail closed.  Nothing here executes code, merges
catalogs across packages, defines variants/overrides or widens the built-in
``CONTENT_KINDS`` closed vocabulary.

Neutral layer: stdlib plus ``src.content_modules`` only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.content_modules.composition_manifest import (
    CONTENT_CONTRIBUTION_FIELDS,
    parse_custom_content_spec,
)
from src.content_modules.composition_types import CompositionTarget, SpecError
from src.content_modules.custom_variant_records import validate_variant_custom_record
from src.content_modules.version_requirements import normalize_ruleset_requirements
from src.content_modules.kind_contracts import (
    CompositionPolicy,
    KindContract,
    KindContractRegistry,
    VariantSchema,
)
from src.content_modules.content_paths import normalize_relative_content_directory
from src.content_modules.refs import (
    CONTENT_KINDS,
    RESERVED_CUSTOM_KIND_NAMES,
    ContentRefError,
    is_custom_kind_name,
    parse_content_ref,
    validate_content_record_id,
)

CONTRIBUTION_KIND = "content"
CONTRIBUTION_FIELDS = frozenset({
    "kind",
    "contribution_id",
    "content_kind",
    "schema_version",
    "record_id_field",
    "keys",
    "required_keys",
    "enums",
    "ref_fields",
    "directory",
})
CONTENT_EXTENSION_FIELDS = frozenset({"target", "variant", "composition"})
CONTRIBUTION_ID_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{1,63}$")
RESERVED_CONTRIBUTION_ID_PREFIX = "legacy-"
RECORD_KEY_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RESERVED_RECORD_KEYS = frozenset({"base", "overrides", "kind"})

#: Budgets (centralised so later slices only adjust these numbers).
MAX_RECORD_BYTES = 256 * 1024
MAX_RECORDS_PER_KIND = 1000
MAX_KEYS = 64
MAX_ENUM_VALUES = 32
MAX_ENUM_VALUE_CHARS = 64
MAX_REF_FIELDS = 8


class ContentKindError(ValueError):
    """One custom-kind declaration or record failed validation (stable token)."""

    def __init__(self, token: str) -> None:
        self.token = str(token)
        super().__init__(self.token)


@dataclass(frozen=True, slots=True)
class ContentKindDeclaration:
    """Validated author declaration of one custom content kind."""

    content_kind: str
    contribution_id: str
    record_id_field: str
    keys: tuple[str, ...]
    required_keys: tuple[str, ...]
    enums: tuple[tuple[str, tuple[str, ...]], ...] = ()
    ref_fields: tuple[str, ...] = ()
    schema_version: int = 1
    directory: str = ""
    variant: VariantSchema | None = None
    composition: CompositionPolicy | None = None
    target: CompositionTarget | None = None

    def to_summary(self, *, records: int) -> dict[str, Any]:
        summary = {
            "contribution_id": self.contribution_id,
            "kind": self.content_kind,
            "directory": self.directory,
            "records": records,
        }
        if self.variant is not None:
            summary["variant"] = True
        if self.composition is not None:
            summary["patchable"] = True
        if self.target is not None:
            summary["target"] = self.target.to_dict()
        return summary


@dataclass(frozen=True)
class ContentKindsValidation:
    """Validated records and their pack-relative source paths, indexed by kind and record ID."""

    declarations: tuple[ContentKindDeclaration, ...] = ()
    records: Mapping[str, Mapping[str, dict[str, Any]]] = field(default_factory=dict)
    blockers: tuple[str, ...] = ()
    record_sources: Mapping[str, Mapping[str, str]] = field(default_factory=dict)


def pack_owner_runtime(plugin_id: str) -> str:
    return f"pack:{plugin_id}"


def _detail(value: Any) -> str:
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return str(value)


def _string_tuple(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, (list, tuple)):
        return None
    if any(not isinstance(item, str) for item in value):
        return None
    return tuple(value)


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


def validate_content_contribution(
    entry: Mapping[str, Any],
    *,
    plugin_id: str,
    directory: Path | None = None,
    seen_content_kinds: Collection[str] = (),
    seen_directories: Collection[str] = (),
    allow_extensions: bool = True,
    manifest: Mapping[str, Any] | None = None,
) -> tuple[ContentKindDeclaration | None, tuple[str, ...]]:
    """Validate one explicit ``content`` contribution's declaration shape.

    ``directory`` is the pack root: when given, the declared data directory must
    exist inside it and not be a symlink; when ``None`` only the declaration
    shape (including path syntax) is checked. Entries without L5b extension
    fields run the exact legacy L2 path and tokens.
    """

    if not isinstance(entry, Mapping):
        return None, ("contributions_invalid",)
    raw_kind = entry.get("kind")
    if raw_kind != CONTRIBUTION_KIND:
        return None, (f"contribution_kind_incompatible:{_detail(raw_kind or 'missing')}",)
    if allow_extensions and set(entry) & CONTENT_EXTENSION_FIELDS:
        return _validate_extended_content_contribution(
            entry,
            plugin_id=plugin_id,
            directory=directory,
            seen_content_kinds=seen_content_kinds,
            seen_directories=seen_directories,
            manifest=manifest,
        )
    blockers: list[str] = []
    for field_name in sorted(str(key) for key in entry if str(key) not in CONTRIBUTION_FIELDS):
        blockers.append(f"contribution_field_unknown:content.{field_name}")

    raw_id = entry.get("contribution_id")
    contribution_id = raw_id.strip() if isinstance(raw_id, str) else ""
    if not isinstance(raw_id, str) or CONTRIBUTION_ID_PATTERN.fullmatch(contribution_id) is None:
        blockers.append(f"contribution_id_invalid:{contribution_id or 'missing'}")
    elif contribution_id.startswith(RESERVED_CONTRIBUTION_ID_PREFIX):
        blockers.append(f"contribution_id_reserved:{contribution_id}")

    raw_content_kind = entry.get("content_kind")
    content_kind = raw_content_kind.strip() if isinstance(raw_content_kind, str) else ""
    if not is_custom_kind_name(content_kind):
        blockers.append(f"content_kind_invalid:{content_kind or 'missing'}")
    elif content_kind in CONTENT_KINDS or content_kind in RESERVED_CUSTOM_KIND_NAMES:
        blockers.append(f"content_kind_reserved:{content_kind}")
    elif content_kind in seen_content_kinds:
        blockers.append(f"content_kind_duplicate:{content_kind}")
    kind_label = content_kind if is_custom_kind_name(content_kind) else "unknown"

    schema_version = entry.get("schema_version", 1)
    if isinstance(schema_version, bool) or not isinstance(schema_version, int) or schema_version != 1:
        blockers.append(
            f"content_kind_schema_version_unsupported:{_detail(schema_version)}"
        )

    fields_bad: list[str] = []
    raw_keys = entry.get("keys")
    keys_tuple = _string_tuple(raw_keys)
    if keys_tuple is None or not keys_tuple:
        fields_bad.append("keys")
    elif len(keys_tuple) > MAX_KEYS or len(set(keys_tuple)) != len(keys_tuple):
        fields_bad.append("keys")
    elif any(
        RECORD_KEY_PATTERN.fullmatch(key) is None or key in RESERVED_RECORD_KEYS
        for key in keys_tuple
    ):
        fields_bad.append("keys")

    raw_required = entry.get("required_keys")
    required_tuple = _string_tuple(raw_required)
    if required_tuple is None or len(set(required_tuple)) != len(required_tuple):
        fields_bad.append("required_keys")
    elif keys_tuple is not None and any(key not in keys_tuple for key in required_tuple):
        fields_bad.append("required_keys")

    raw_record_id = entry.get("record_id_field")
    if (
        not isinstance(raw_record_id, str)
        or RECORD_KEY_PATTERN.fullmatch(raw_record_id) is None
        or raw_record_id in RESERVED_RECORD_KEYS
        or keys_tuple is None
        or required_tuple is None
        or raw_record_id not in keys_tuple
        or raw_record_id not in required_tuple
    ):
        fields_bad.append("record_id_field")

    enums_pairs: tuple[tuple[str, tuple[str, ...]], ...] = ()
    if "enums" in entry:
        raw_enums = entry.get("enums")
        enums_ok = isinstance(raw_enums, Mapping)
        pairs: list[tuple[str, tuple[str, ...]]] = []
        if isinstance(raw_enums, Mapping):
            for field_name in sorted(raw_enums, key=str):
                values = _string_tuple(raw_enums[field_name])
                if not isinstance(field_name, str) or values is None:
                    enums_ok = False
                    break
                pairs.append((field_name, values))
        if not enums_ok:
            fields_bad.append("enums")
        else:
            seen_enum_fields: set[str] = set()
            for field_name, values in pairs:
                if (
                    field_name in seen_enum_fields
                    or keys_tuple is None
                    or field_name not in keys_tuple
                    or not values
                    or len(values) > MAX_ENUM_VALUES
                    or len(set(values)) != len(values)
                    or any(len(value) > MAX_ENUM_VALUE_CHARS for value in values)
                ):
                    fields_bad.append("enums")
                    break
                seen_enum_fields.add(field_name)
            enums_pairs = tuple(pairs)

    raw_ref_fields = entry.get("ref_fields", [])
    ref_fields_tuple = _string_tuple(raw_ref_fields)
    if ref_fields_tuple is None:
        fields_bad.append("ref_fields")
        ref_fields_tuple = ()
    elif (
        len(ref_fields_tuple) > MAX_REF_FIELDS
        or len(set(ref_fields_tuple)) != len(ref_fields_tuple)
        or keys_tuple is None
        or any(name not in keys_tuple for name in ref_fields_tuple)
    ):
        fields_bad.append("ref_fields")
        ref_fields_tuple = ()

    for field_name in fields_bad:
        blockers.append(f"content_kind_schema_invalid:{kind_label}.{field_name}")

    raw_directory = entry.get("directory")
    directory_rel = normalize_relative_content_directory(raw_directory)
    if directory_rel is None:
        blockers.append(
            "content_kind_directory_invalid:"
            + (_detail(raw_directory) if isinstance(raw_directory, str) and raw_directory else "missing")
        )
    elif directory_rel in seen_directories:
        blockers.append(f"content_kind_directory_duplicate:{directory_rel}")
    elif directory is not None:
        issue = _directory_disk_issue(directory, directory_rel)
        if issue is not None:
            blockers.append(issue)

    if blockers or directory_rel is None or keys_tuple is None or required_tuple is None:
        return None, tuple(blockers)
    declaration = ContentKindDeclaration(
        content_kind=content_kind,
        contribution_id=contribution_id,
        record_id_field=str(raw_record_id),
        keys=keys_tuple,
        required_keys=required_tuple,
        enums=enums_pairs,
        ref_fields=ref_fields_tuple,
        schema_version=schema_version,
        directory=directory_rel,
    )
    return declaration, ()


def _validate_extended_content_contribution(
    entry: Mapping[str, Any],
    *,
    plugin_id: str,
    directory: Path | None,
    seen_content_kinds: Collection[str],
    seen_directories: Collection[str],
    manifest: Mapping[str, Any] | None,
) -> tuple[ContentKindDeclaration | None, tuple[str, ...]]:
    unknown = sorted(set(entry) - CONTENT_CONTRIBUTION_FIELDS)
    if unknown:
        return None, (f"contribution_field_unknown:content.{unknown[0]}",)
    try:
        requires_rulesets = tuple(normalize_ruleset_requirements(manifest)) if manifest else ()
    except ValueError:
        requires_rulesets = ()
    try:
        spec = parse_custom_content_spec(
            entry,
            package_id=plugin_id,
            plugin_type="content-pack",
            requires_rulesets=requires_rulesets,
        )
    except SpecError as exc:
        return None, (exc.token,)
    blockers: list[str] = []
    if spec.content_kind in seen_content_kinds:
        blockers.append(f"content_kind_duplicate:{spec.content_kind}")
    if spec.directory in seen_directories:
        blockers.append(f"content_kind_directory_duplicate:{spec.directory}")
    elif directory is not None:
        issue = _directory_disk_issue(directory, spec.directory)
        if issue is not None:
            blockers.append(issue)
    if blockers:
        return None, tuple(blockers)
    return ContentKindDeclaration(
        content_kind=spec.content_kind,
        contribution_id=spec.contribution_id,
        record_id_field=spec.record_id_field,
        keys=spec.keys,
        required_keys=spec.required_keys,
        enums=spec.enums,
        ref_fields=spec.ref_fields,
        schema_version=spec.schema_version,
        directory=spec.directory,
        variant=spec.variant,
        composition=spec.composition,
        target=spec.target,
    ), ()


def _normalized_record(
    declaration: ContentKindDeclaration, record: Mapping[str, Any],
) -> dict[str, Any]:
    normalized: dict[str, Any] = {}
    for key in declaration.keys:
        if key in record:
            normalized[key] = deepcopy(record[key])
    return normalized


def _record_blockers(
    declaration: ContentKindDeclaration,
    record: Mapping[str, Any],
    *,
    extra_kinds: Collection[str],
    default_source: str,
    file_label: str,
) -> tuple[list[str], str]:
    kind = declaration.content_kind
    if declaration.variant is not None and ("base" in record or "overrides" in record):
        try:
            validate_variant_custom_record(declaration, record, default_source=default_source)
            return [], str(record.get(declaration.record_id_field) or "")
        except SpecError as exc:
            return [exc.token], ""
    blockers: list[str] = []
    declared_keys = set(declaration.keys)
    for field_name in sorted(str(key) for key in record):
        if field_name not in declared_keys:
            blockers.append(f"content_record_unknown_field:{kind}.{field_name}")
    for field_name in sorted(declaration.required_keys):
        if field_name not in record:
            blockers.append(f"content_record_missing_field:{kind}.{field_name}")
    record_id = ""
    try:
        record_id = validate_content_record_id(record.get(declaration.record_id_field))
    except ContentRefError:
        blockers.append(
            "content_record_id_invalid:"
            f"{kind}:{file_label or declaration.record_id_field}"
        )
    for field_name, allowed in declaration.enums:
        if field_name not in record:
            continue
        value = record[field_name]
        if not isinstance(value, str) or value not in allowed:
            blockers.append(f"content_record_enum_invalid:{kind}.{field_name}")
    for field_name in declaration.ref_fields:
        if field_name not in record:
            continue
        try:
            parse_content_ref(
                record[field_name],
                default_source=default_source,
                extra_kinds=extra_kinds,
            )
        except ContentRefError:
            blockers.append(f"content_record_ref_invalid:{kind}.{field_name}")
    return blockers, record_id


def validate_custom_record(
    declaration: ContentKindDeclaration,
    record: Any,
    *,
    extra_kinds: Collection[str] = (),
    default_source: str = "",
) -> dict[str, Any]:
    """Validate one record against a declaration; return a normalised copy.

    Raises :class:`ContentKindError` with the first stable token on failure.
    ``extra_kinds`` lists this pack's other custom kinds allowed as ref targets
    (built-in ``CONTENT_KINDS`` are always allowed).
    """

    if not isinstance(record, Mapping):
        raise ContentKindError("content_record_not_object")
    if declaration.variant is not None and ("base" in record or "overrides" in record):
        try:
            return validate_variant_custom_record(declaration, record, default_source=default_source)
        except SpecError as exc:
            raise ContentKindError(exc.token) from exc
    blockers, _ = _record_blockers(
        declaration,
        record,
        extra_kinds=extra_kinds,
        default_source=default_source,
        file_label="",
    )
    if blockers:
        raise ContentKindError(blockers[0])
    return _normalized_record(declaration, record)


def _load_kind_records(
    declaration: ContentKindDeclaration,
    *,
    directory: Path,
    plugin_id: str,
    extra_kinds: Collection[str],
) -> tuple[dict[str, dict[str, Any]] | None, dict[str, str], list[str]]:
    kind = declaration.content_kind
    base = directory.resolve()
    target = base / declaration.directory
    try:
        resolved = target.resolve()
    except OSError:
        return None, {}, [f"content_kind_directory_missing:{declaration.directory}"]
    if resolved == base or base not in resolved.parents or not target.is_dir():
        return None, {}, [f"content_kind_directory_missing:{declaration.directory}"]
    files = sorted(
        (path for path in target.rglob("*.json") if path.is_file() or path.is_symlink()),
        key=lambda path: path.relative_to(target).as_posix(),
    )
    if len(files) > MAX_RECORDS_PER_KIND:
        return None, {}, [f"content_record_limit_exceeded:{kind}"]

    blockers: list[str] = []
    records: dict[str, dict[str, Any]] = {}
    record_sources: dict[str, str] = {}
    seen_ids: set[str] = set()
    default_source = f"module:{plugin_id}"
    for path in files:
        relative = path.relative_to(target).as_posix()
        if path.is_symlink() or not path.resolve().is_relative_to(resolved):
            blockers.append(f"content_record_unsafe_file:{kind}:{relative}")
            continue
        try:
            if path.stat().st_size > MAX_RECORD_BYTES:
                blockers.append(f"content_record_too_large:{kind}:{relative}")
                continue
            payload = path.read_bytes()
        except OSError:
            blockers.append(f"content_record_unreadable:{kind}:{relative}")
            continue
        try:
            parsed = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            blockers.append(f"content_record_invalid_json:{kind}:{relative}")
            continue
        if not isinstance(parsed, Mapping):
            blockers.append(f"content_record_not_object:{kind}:{relative}")
            continue
        record_blockers, record_id = _record_blockers(
            declaration,
            parsed,
            extra_kinds=extra_kinds,
            default_source=default_source,
            file_label=relative,
        )
        blockers.extend(record_blockers)
        duplicate = False
        if record_id:
            if record_id in seen_ids:
                blockers.append(f"content_record_duplicate_id:{kind}.{record_id}")
                duplicate = True
            else:
                seen_ids.add(record_id)
        if not record_blockers and not duplicate and record_id:
            records[record_id] = _normalized_record(declaration, parsed)
            record_sources[record_id] = path.relative_to(base).as_posix()
    if blockers:
        return None, {}, blockers
    return records, record_sources, []


def parse_content_contributions(
    manifest: Mapping[str, Any],
    *,
    directory: Path | None = None,
) -> ContentKindsValidation:
    """Validate every explicit ``content`` contribution and (optionally) its records."""

    raw = manifest.get("declared_contributions") if isinstance(manifest, Mapping) else None
    if not isinstance(raw, list):
        return ContentKindsValidation()
    plugin_id = str(manifest.get("id") or "")
    declarations: list[ContentKindDeclaration] = []
    blockers: list[str] = []
    seen_kinds: set[str] = set()
    seen_dirs: set[str] = set()
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        raw_kind = entry.get("kind")
        if raw_kind != CONTRIBUTION_KIND:
            continue
        declaration, entry_blockers = validate_content_contribution(
            entry,
            plugin_id=plugin_id,
            directory=directory,
            seen_content_kinds=frozenset(seen_kinds),
            seen_directories=frozenset(seen_dirs),
            manifest=manifest,
        )
        blockers.extend(entry_blockers)
        raw_content_kind = entry.get("content_kind")
        if isinstance(raw_content_kind, str) and is_custom_kind_name(raw_content_kind.strip()):
            seen_kinds.add(raw_content_kind.strip())
        raw_directory = entry.get("directory")
        normalized = normalize_relative_content_directory(raw_directory)
        if normalized is not None:
            seen_dirs.add(normalized)
        if declaration is not None:
            declarations.append(declaration)

    records: dict[str, dict[str, dict[str, Any]]] = {}
    record_sources: dict[str, dict[str, str]] = {}
    if directory is not None:
        extra_kinds = tuple(item.content_kind for item in declarations)
        for declaration in declarations:
            loaded, sources, record_blockers = _load_kind_records(
                declaration,
                directory=directory,
                plugin_id=plugin_id,
                extra_kinds=extra_kinds,
            )
            blockers.extend(record_blockers)
            if loaded is not None:
                records[declaration.content_kind] = loaded
                record_sources[declaration.content_kind] = sources
    return ContentKindsValidation(
        declarations=tuple(declarations),
        records=records,
        blockers=tuple(blockers),
        record_sources=record_sources,
    )


def _record_validator(
    declaration: ContentKindDeclaration,
    *,
    extra_kinds: Collection[str],
    default_source: str,
) -> Callable[[Any], dict[str, Any]]:
    def validator(record: Any) -> dict[str, Any]:
        return validate_custom_record(
            declaration,
            record,
            extra_kinds=extra_kinds,
            default_source=default_source,
        )

    validator.__name__ = f"validate_{declaration.content_kind}_record"
    validator.__qualname__ = validator.__name__
    return validator


def build_pack_kind_contracts(
    plugin_id: str,
    declarations: Iterable[ContentKindDeclaration],
) -> KindContractRegistry:
    """Build a local registry with ``(pack:<plugin_id>, kind)`` contracts.

    The returned registry is fresh per call: nothing is written to
    ``DEFAULT_REGISTRY`` (no residue across uninstall/upgrade, no global
    pollution).
    """

    items = tuple(declarations)
    extra_kinds = tuple(item.content_kind for item in items)
    owner_runtime = pack_owner_runtime(plugin_id)
    default_source = f"module:{plugin_id}"
    registry = KindContractRegistry()
    for declaration in items:
        registry.register(
            KindContract(
                kind=declaration.content_kind,
                owner_runtime=owner_runtime,
                schema_version=declaration.schema_version,
                support_level="supported",
                record_id_field=declaration.record_id_field,
                keys=declaration.keys,
                required_keys=declaration.required_keys,
                enums=declaration.enums,
                base_allowed=declaration.variant is not None,
                variant=declaration.variant,
                validator=_record_validator(
                    declaration,
                    extra_kinds=extra_kinds,
                    default_source=default_source,
                ),
                composition=declaration.composition,
                ref_fields=declaration.ref_fields,
            )
        )
    return registry


__all__ = [
    "CONTRIBUTION_FIELDS",
    "CONTRIBUTION_ID_PATTERN",
    "CONTRIBUTION_KIND",
    "MAX_ENUM_VALUES",
    "MAX_ENUM_VALUE_CHARS",
    "MAX_KEYS",
    "MAX_RECORDS_PER_KIND",
    "MAX_RECORD_BYTES",
    "MAX_REF_FIELDS",
    "RESERVED_CONTRIBUTION_ID_PREFIX",
    "RESERVED_RECORD_KEYS",
    "ContentKindDeclaration",
    "ContentKindError",
    "ContentKindsValidation",
    "build_pack_kind_contracts",
    "normalize_relative_content_directory",
    "pack_owner_runtime",
    "parse_content_contributions",
    "validate_content_contribution",
    "validate_custom_record",
]
