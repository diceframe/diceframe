"""Pure custom-kind composition policy and variant record helpers."""
from __future__ import annotations

from collections.abc import Collection, Mapping
from copy import deepcopy
from typing import Any

from src.content_modules.composition_types import (
    ParsedCustomKind,
    SpecError,
    parse_definition_ref,
)
from src.content_modules.kind_contracts import (
    CompositionPolicy,
    KindContract,
    VariantSchema,
)
from src.content_modules.refs import (
    ContentRefError,
    is_custom_kind_name,
    parse_content_ref,
    validate_content_record_id,
)


def _unique_strings(value: Any, label: str) -> tuple[str, ...]:
    if (
        not isinstance(value, list)
        or any(not isinstance(item, str) for item in value)
        or len(set(value)) != len(value)
    ):
        raise SpecError("definition_variant_invalid", label)
    return tuple(value)


def build_variant_schema(
    raw: Any,
    *,
    keys: tuple[str, ...],
    record_id_field: str,
) -> VariantSchema:
    """Validate the wire ``variant`` block and build VariantSchema."""
    if not isinstance(raw, Mapping):
        raise SpecError("definition_variant_invalid", "object_required")
    allowed_fields = {
        "base_key", "overrides_key", "allowed_keys", "required_keys", "override_keys",
    }
    unknown = sorted(set(raw) - allowed_fields)
    if unknown:
        raise SpecError("definition_variant_invalid", str(unknown[0]))
    if raw.get("base_key", "base") != "base" or raw.get("overrides_key", "overrides") != "overrides":
        raise SpecError("definition_variant_invalid", "author_keys")
    if "allowed_keys" not in raw or "override_keys" not in raw:
        raise SpecError("definition_variant_invalid", "allowed_or_override_keys")
    allowed = _unique_strings(raw["allowed_keys"], "allowed_keys")
    override_keys = _unique_strings(raw["override_keys"], "override_keys")
    required = (record_id_field, "base")
    if "required_keys" in raw:
        if not isinstance(raw["required_keys"], list) or tuple(raw["required_keys"]) != required:
            raise SpecError("definition_variant_invalid", "required_keys")
    if record_id_field not in allowed or "base" not in allowed or "overrides" not in allowed:
        raise SpecError("definition_variant_invalid", "author_keys_not_allowed")
    if set(allowed) - set(keys):
        raise SpecError("definition_variant_invalid", "allowed_outside_keys")
    protected = {record_id_field, "base", "overrides"}
    if not override_keys or set(override_keys) - (set(keys) - protected):
        raise SpecError("definition_variant_invalid", "override_keys")
    try:
        return VariantSchema(
            base_key="base",
            overrides_key="overrides",
            allowed_keys=allowed,
            required_keys=required,
            override_keys=override_keys,
        )
    except ValueError as exc:
        raise SpecError("definition_variant_invalid", str(exc)) from exc


def build_composition_policy(
    raw: Any,
    *,
    keys: tuple[str, ...],
    record_id_field: str,
) -> CompositionPolicy:
    """Validate the custom kind ``composition`` wire block."""
    if not isinstance(raw, Mapping):
        raise SpecError("definition_patch_entry_invalid", "composition_object")
    allowed = {"patch_fields", "patch_operations", "allow_tombstone"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise SpecError("definition_patch_entry_invalid", f"composition.{unknown[0]}")
    raw_fields = raw.get("patch_fields", [])
    raw_ops = raw.get("patch_operations", ["set"])
    tombstone = raw.get("allow_tombstone", False)
    if (
        not isinstance(raw_fields, list) or any(not isinstance(item, str) for item in raw_fields)
        or not isinstance(raw_ops, list) or any(not isinstance(item, str) for item in raw_ops)
        or not isinstance(tombstone, bool)
    ):
        raise SpecError("definition_patch_entry_invalid", "composition_types")
    try:
        policy = CompositionPolicy(
            patch_fields=tuple(raw_fields),
            patch_operations=tuple(raw_ops),
            allow_tombstone=tombstone,
        )
    except ValueError as exc:
        raise SpecError("definition_patch_entry_invalid", str(exc)) from exc
    protected = {record_id_field, "base", "overrides"}
    if set(policy.patch_fields) - (set(keys) - protected):
        raise SpecError("definition_patch_entry_invalid", "composition_fields")
    return policy


def _ref_extra_kinds(raw_ref: Any, extra_kinds: Collection[str]) -> tuple[str, ...]:
    candidates = set(extra_kinds)
    if isinstance(raw_ref, Mapping) and (raw_ref.get("source") or raw_ref.get("source_kind")):
        raw_kind = raw_ref.get("kind")
        if isinstance(raw_kind, str) and is_custom_kind_name(raw_kind):
            candidates.add(raw_kind)
    return tuple(sorted(candidates))


def validate_plain_custom_record(
    spec: ParsedCustomKind,
    record: Any,
    *,
    default_source: str,
    extra_kinds: Collection[str] = (),
    file_label: str = "",
) -> dict[str, Any]:
    """Validate one non-variant custom record with L2-compatible tokens."""
    if not isinstance(record, Mapping):
        raise SpecError("content_record_not_object", spec.content_kind)
    kind = spec.content_kind
    declared = set(spec.keys)
    unknown = sorted(str(key) for key in record if key not in declared)
    if unknown:
        raise SpecError("content_record_unknown_field", f"{kind}.{unknown[0]}")
    for field_name in sorted(spec.required_keys):
        if field_name not in record:
            raise SpecError("content_record_missing_field", f"{kind}.{field_name}")
    try:
        validate_content_record_id(record.get(spec.record_id_field))
    except ContentRefError as exc:
        raise SpecError(
            "content_record_id_invalid", f"{kind}:{file_label or spec.record_id_field}",
        ) from exc
    for field_name, options in spec.enums:
        if field_name in record and (
            not isinstance(record[field_name], str) or record[field_name] not in options
        ):
            raise SpecError("content_record_enum_invalid", f"{kind}.{field_name}")
    for field_name in spec.ref_fields:
        if field_name not in record:
            continue
        raw_ref = record[field_name]
        try:
            parse_content_ref(
                raw_ref,
                default_source=default_source,
                extra_kinds=_ref_extra_kinds(raw_ref, extra_kinds),
            )
        except ContentRefError as exc:
            raise SpecError("content_record_ref_invalid", f"{kind}.{field_name}") from exc
    return {
        key: deepcopy(record[key])
        for key in spec.keys
        if key in record and key not in {"base", "overrides"}
    }


def validate_variant_custom_record(
    spec: ParsedCustomKind,
    record: Any,
    *,
    default_source: str = "",
) -> dict[str, Any]:
    """Validate the unexpanded author variant branch."""
    if not isinstance(record, Mapping):
        raise SpecError("definition_variant_invalid", "record_object")
    schema = spec.variant
    if schema is None:
        raise SpecError("definition_variant_invalid", "not_enabled")
    keys = set(record)
    unknown = sorted(keys - set(schema.allowed_keys))
    if unknown:
        raise SpecError("definition_variant_invalid", f"unknown:{unknown[0]}")
    missing = [key for key in schema.required_keys if key not in record]
    if missing:
        raise SpecError("definition_variant_invalid", f"missing:{missing[0]}")
    try:
        validate_content_record_id(record.get(spec.record_id_field))
    except ContentRefError as exc:
        raise SpecError("content_record_id_invalid", spec.content_kind) from exc
    raw_base = record.get("base")
    ref = parse_definition_ref(
        raw_base,
        default_source=default_source if isinstance(raw_base, str) else "",
        require_explicit=isinstance(raw_base, Mapping),
        error_code="invalid_variant_base",
    )
    if ref["kind"] != spec.content_kind:
        raise SpecError("definition_variant_kind_mismatch", f"{ref['kind']}!={spec.content_kind}")
    overrides = record.get("overrides", {})
    if not isinstance(overrides, Mapping):
        raise SpecError("definition_variant_invalid", "overrides_object")
    unknown_override = set(overrides) - set(schema.override_keys)
    if unknown_override:
        raise SpecError(
            "definition_variant_invalid",
            f"override_field:{sorted(unknown_override)[0]}",
        )
    return deepcopy(dict(record))


def merge_custom_variant(
    spec: ParsedCustomKind,
    base: Mapping[str, Any],
    variant: Mapping[str, Any],
    *,
    default_source: str,
    extra_kinds: Collection[str] = (),
) -> dict[str, Any]:
    """Merge a validated custom variant over an already resolved plain base."""
    merged = deepcopy(dict(base))
    merged.pop("base", None)
    merged.pop("overrides", None)
    schema = spec.variant
    if schema is None:
        raise SpecError("definition_variant_invalid", "not_enabled")
    for key in schema.allowed_keys:
        if key not in {"base", "overrides"} and key in variant:
            merged[key] = deepcopy(variant[key])
    for key, value in dict(variant.get("overrides", {})).items():
        merged[key] = deepcopy(value)
    merged[spec.record_id_field] = variant[spec.record_id_field]
    return validate_plain_custom_record(
        spec, merged, default_source=default_source, extra_kinds=extra_kinds,
    )


def build_custom_kind_contract(
    spec: ParsedCustomKind,
    plugin_id: str,
    *,
    extra_kinds: tuple[str, ...] = (),
) -> KindContract:
    """Build a per-composition KindContract without touching global registries."""
    plain_extra = tuple(sorted(set(extra_kinds) | {spec.content_kind}))

    def _validate(record: Any, owner_source: str = "") -> dict[str, Any]:
        source = owner_source or f"module:{plugin_id}"
        if isinstance(record, Mapping) and spec.variant is not None and (
            "base" in record or "overrides" in record
        ):
            return validate_variant_custom_record(spec, record, default_source=source)
        return validate_plain_custom_record(
            spec,
            record,
            default_source=source,
            extra_kinds=plain_extra,
        )

    return KindContract(
        kind=spec.content_kind,
        owner_runtime=f"pack:{plugin_id}",
        schema_version=spec.schema_version,
        support_level="supported",
        record_id_field=spec.record_id_field,
        keys=spec.keys,
        required_keys=spec.required_keys,
        enums=spec.enums,
        base_allowed=spec.variant is not None,
        variant=spec.variant,
        validator=_validate,
        composition=spec.composition,
        ref_fields=spec.ref_fields,
    )


__all__ = [
    "build_composition_policy",
    "build_custom_kind_contract",
    "build_variant_schema",
    "merge_custom_variant",
    "validate_plain_custom_record",
    "validate_variant_custom_record",
]
