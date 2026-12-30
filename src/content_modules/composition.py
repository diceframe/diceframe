"""Deterministic pure definition, prototype and Patch composition for L5b."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
import hashlib
from typing import Any

from src.content_modules.version_requirements import ruleset_version_satisfies
from src.content_modules.composition_diagnostics import (
    DEFINITION_DIAGNOSTIC_CODES,
    blocker_token,
    diagnostic,
)
from src.content_modules.composition_graph import (
    check_package_dependency,
    check_target_runtime,
    merge_sources,
    ref_dict_from_label,
    target_ref_string,
    targets_same_domain,
    topological_packages,
    topological_patches,
)
from src.content_modules.composition_types import (
    CompositionFailure,
    CompositionPackage,
    CompositionRequest,
    CompositionResult,
    CompositionTarget,
    DefinitionPatch,
    DefinitionSource,
    SourceRecord,
    SpecError,
    parse_definition_ref,
    ref_source,
)
from src.content_modules.kind_contracts import KindContract
from src.content_modules.refs import CONTENT_KIND_REGISTRY, parse_content_ref
from src.content_modules.snapshot import (
    canonical_record_bytes,
    finalize_snapshot,
    record_digest,
)

MAX_VARIANT_CHAIN_DEPTH = 8
MAX_OPERATIONS_PER_COMPOSITION = 8192
_OPTIONAL_SKIP_CODES = frozenset({
    "definition_patch_target_missing",
    "definition_patch_target_version_mismatch",
    "definition_patch_target_digest_mismatch",
})


def _exception_code(exc: Exception, fallback: str) -> tuple[str, str]:
    token = str(getattr(exc, "token", "") or "")
    raw_code = getattr(exc, "code", None) or (token.split(":", 1)[0] if token else "")
    detail = token or str(exc)
    if isinstance(exc, SpecError):
        return (exc.code if exc.code in DEFINITION_DIAGNOSTIC_CODES else fallback, exc.detail or exc.code)
    return (str(raw_code) if raw_code in DEFINITION_DIAGNOSTIC_CODES else fallback, detail[:200])


def _is_variant_raw(contract: KindContract, raw: Mapping[str, Any]) -> bool:
    variant = contract.variant
    return (
        contract.base_allowed
        and variant is not None
        and (variant.base_key in raw or variant.overrides_key in raw)
    )


def _validate_plain(contract: KindContract, value: Any, source_label: str) -> dict[str, Any]:
    try:
        return contract.validate(value, owner_source=source_label)
    except Exception as exc:
        code, detail = _exception_code(exc, "definition_record_invalid")
        raise CompositionFailure(code, detail) from exc


def _validate_author_variant(
    contract: KindContract, raw: Mapping[str, Any], source_label: str,
) -> dict[str, Any]:
    schema = contract.variant
    validator = (
        contract.composition.variant_author_validator
        if contract.composition is not None else None
    )
    if validator is not None:
        try:
            return validator(raw, owner_source=source_label)
        except Exception as exc:
            code, detail = _exception_code(exc, "definition_variant_invalid")
            raise CompositionFailure(code, detail) from exc
    if schema is None:
        raise CompositionFailure("definition_variant_invalid", contract.kind)
    unknown = sorted(set(raw) - set(schema.allowed_keys))
    if unknown:
        raise CompositionFailure("definition_variant_invalid", f"unknown:{unknown[0]}")
    missing = [key for key in schema.required_keys if key not in raw]
    if missing:
        raise CompositionFailure("definition_variant_invalid", f"missing:{missing[0]}")
    overrides = raw.get(schema.overrides_key, {})
    if not isinstance(overrides, Mapping):
        raise CompositionFailure("definition_variant_invalid", "overrides_object")
    bad_override = sorted(set(overrides) - set(schema.override_keys))
    if bad_override:
        raise CompositionFailure("definition_variant_invalid", f"override:{bad_override[0]}")
    return deepcopy(dict(raw))


def _generic_variant_merge(
    contract: KindContract, base: Mapping[str, Any], variant: Mapping[str, Any],
) -> dict[str, Any]:
    schema = contract.variant
    if schema is None:
        raise CompositionFailure("definition_variant_invalid", contract.kind)
    merged = deepcopy(dict(base))
    merged.pop(schema.base_key, None)
    merged.pop(schema.overrides_key, None)
    for key in schema.allowed_keys:
        if key not in {schema.base_key, schema.overrides_key} and key in variant:
            merged[key] = deepcopy(variant[key])
    for key, value in dict(variant.get(schema.overrides_key, {})).items():
        merged[key] = deepcopy(value)
    merged[contract.record_id_field] = variant[contract.record_id_field]
    return merged


def _base_ref_for(raw_base: Any, source_label: str, kind: str) -> dict[str, str]:
    try:
        ref = parse_definition_ref(
            raw_base,
            default_source=source_label if isinstance(raw_base, str) else "",
            require_explicit=isinstance(raw_base, Mapping),
            error_code="invalid_variant_base",
        )
    except SpecError as exc:
        raise CompositionFailure("invalid_variant_base", exc.detail) from exc
    if ref["kind"] != kind:
        raise CompositionFailure("definition_variant_kind_mismatch", f"{ref['kind']}!={kind}")
    return ref


def _json_values_equal(left: Any, right: Any) -> bool:
    return canonical_record_bytes(left) == canonical_record_bytes(right)


def _run_operations(
    current: Mapping[str, Any],
    patch: DefinitionPatch,
    contract: KindContract,
) -> tuple[dict[str, Any] | None, list[str]]:
    policy = contract.composition
    if policy is None:
        raise CompositionFailure("definition_patch_policy_missing", contract.kind)
    candidate = deepcopy(dict(current))
    touched: list[str] = []
    if any(item.get("op") == "tombstone" for item in patch.operations):
        if len(patch.operations) != 1:
            raise CompositionFailure("definition_patch_tombstone_operation_invalid", patch.patch_ref)
        if not policy.allow_tombstone:
            raise CompositionFailure("definition_patch_tombstone_forbidden", contract.kind)
        return None, ["<record>"]

    for operation in patch.operations:
        op = operation.get("op")
        field_name = operation.get("field") if isinstance(operation.get("field"), str) else None
        if op in {"set", "unset", "append_unique", "remove_value"}:
            if op not in policy.patch_operations or field_name not in policy.patch_fields:
                raise CompositionFailure("definition_patch_field_forbidden", f"{field_name}:{op}")
        if op == "set":
            candidate[str(field_name)] = deepcopy(operation["value"])
        elif op == "unset":
            if field_name in contract.required_keys:
                raise CompositionFailure("definition_patch_unset_required", str(field_name))
            candidate.pop(str(field_name), None)
        elif op in {"append_unique", "remove_value"}:
            values = candidate.get(str(field_name))
            if not isinstance(values, list):
                raise CompositionFailure("definition_patch_merge_type", str(field_name))
            values = deepcopy(values)
            value = operation["value"]
            if op == "append_unique":
                if not any(_json_values_equal(item, value) for item in values):
                    values.append(deepcopy(value))
            else:
                values = [item for item in values if not _json_values_equal(item, value)]
            candidate[str(field_name)] = values
        elif op == "replace_whole":
            if "replace_whole" not in policy.patch_operations:
                raise CompositionFailure("definition_patch_field_forbidden", "replace_whole")
            record = operation.get("record")
            if (
                not isinstance(record, Mapping)
                or record.get(contract.record_id_field) != patch.target_ref["id"]
                or "base" in record
                or "overrides" in record
            ):
                raise CompositionFailure("definition_patch_operation_invalid", "replace_whole_identity")
            candidate = deepcopy(dict(record))
        else:
            raise CompositionFailure("definition_patch_operation_unknown", str(op))
        touched.append(str(field_name) if field_name is not None else "replace_whole")
    return candidate, sorted(set(touched))


def _build_lineage(
    raw_records: Mapping[tuple[str, str, str], Mapping[str, Any]],
    record_source: Mapping[tuple[str, str, str], DefinitionSource],
    contract_for: Any,
) -> dict[tuple[str, str, str], tuple[dict[str, str] | None, list[dict[str, str]]]]:
    lineage: dict[tuple[str, str, str], tuple[dict[str, str] | None, list[dict[str, str]]]] = {}
    for key in sorted(raw_records):
        contract = contract_for(record_source[key], key[1])
        chain: list[dict[str, str]] = []
        direct_base: dict[str, str] | None = None
        if _is_variant_raw(contract, raw_records[key]):
            cursor = key
            while cursor in raw_records:
                cursor_raw = raw_records[cursor]
                cursor_contract = contract_for(record_source[cursor], cursor[1])
                if not _is_variant_raw(cursor_contract, cursor_raw):
                    break
                base_info = _base_ref_for(cursor_raw["base"], record_source[cursor].label, cursor[1])
                if direct_base is None:
                    direct_base = base_info
                chain.append(base_info)
                cursor = (ref_source(base_info), base_info["kind"], base_info["id"])
        lineage[key] = (direct_base, list(reversed(chain)))
    return lineage


def _snapshot_sources(
    out_sources: list[DefinitionSource],
    contracts: Mapping[tuple[str, str], KindContract],
    default_runtime_id: str,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for source in out_sources:
        records_payload = []
        for item in sorted(source.records, key=lambda record: (record.kind, record.record_id)):
            value = deepcopy(dict(item.value))
            contract = contracts.get((_owner_for_kind(source, item.kind, default_runtime_id), item.kind))
            schema_version = int(item.schema_version or (contract.schema_version if contract else 1))
            records_payload.append({
                "kind": item.kind,
                "id": item.record_id,
                "schema_version": schema_version,
                "digest": record_digest(value),
                "value": value,
            })
        kinds_here = {item.kind for item in source.records}
        result.append({
            "source": source.label,
            "kind_owners": {
                kind: _owner_for_kind(source, kind, default_runtime_id)
                for kind in sorted(kinds_here)
            },
            "records": records_payload,
        })
    return result


def _owner_for_kind(source: DefinitionSource, kind: str, default_runtime_id: str) -> str:
    if kind in source.kind_owners:
        return source.kind_owners[kind]
    if CONTENT_KIND_REGISTRY.supports(kind):
        return default_runtime_id
    return f"pack:{source.package_id}"


def _apply_patches(
    request: CompositionRequest,
    working: dict[tuple[str, str, str], dict[str, Any]],
    working_schema: dict[tuple[str, str, str], int],
    ordered_patches: list[DefinitionPatch],
    record_source: Mapping[tuple[str, str, str], DefinitionSource],
    record_target_map: Mapping[tuple[str, str, str], Any],
    contracts: Mapping[tuple[str, str], KindContract],
    packages: Mapping[str, CompositionPackage],
    all_packages: list[CompositionPackage],
    initial_records: Mapping[tuple[str, str, str], Mapping[str, Any]],
    provenance_patches: dict[tuple[str, str, str], list[str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str], list[str], dict[str, dict[str, Any]], list[dict[str, Any]]]:
    conflicts: list[dict[str, Any]] = []
    slot_history: dict[tuple[str, str], list[str]] = {}
    excluded_optional: list[dict[str, Any]] = []
    applied_order: list[str] = []
    skipped_order: list[str] = []
    tombstones: dict[str, dict[str, Any]] = {}
    warnings: list[dict[str, Any]] = []
    patch_meta: dict[str, dict[str, Any]] = {}

    def validate_patch_record(contract: KindContract, candidate: dict[str, Any], label: str) -> dict[str, Any]:
        try:
            return contract.validate(candidate, owner_source=label)
        except Exception as exc:
            _, detail = _exception_code(exc, "definition_patch_record_invalid")
            raise CompositionFailure("definition_patch_record_invalid", detail) from exc

    for patch in ordered_patches:
        try:
            if patch.expected_schema_version is None and not patch.expected_digest:
                if request.strategy.require_expected:
                    raise CompositionFailure("definition_patch_expected_missing", patch.patch_ref)
                warnings.append(diagnostic(
                    "definition_patch_expected_missing",
                    severity="warning",
                    stage="compose",
                    package_id=patch.package_id,
                    params={"patch_ref": patch.patch_ref},
                ))
            target_label = ref_source(patch.target_ref)
            target_key = (target_label, patch.target_ref["kind"], patch.target_ref["id"])
            if target_key not in working:
                owner_runtime = (
                    request.runtime.id
                    if CONTENT_KIND_REGISTRY.supports(patch.target_ref["kind"])
                    else f"pack:{target_key[0].partition(':')[2]}"
                )
                known = contracts.get((owner_runtime, patch.target_ref["kind"]))
                if known is not None and known.support_level != "supported":
                    raise CompositionFailure(
                        "definition_kind_unsupported", f"{owner_runtime}:{patch.target_ref['kind']}",
                    )
                raise CompositionFailure(
                    "definition_patch_target_missing", target_ref_string(patch.target_ref),
                    target_ref=patch.target_ref,
                )
            target_source = record_source[target_key]
            target_package = packages.get(target_source.package_id) or next(
                (p for p in all_packages if p.package_id == target_source.package_id), None,
            )
            owner_package = packages.get(patch.package_id)
            declared_edge = target_package is not None and any(
                str(item.get("id") or "") == target_package.package_id
                for item in (owner_package.requires_plugins if owner_package else ())
            )
            if not patch.optional or declared_edge:
                check_package_dependency(
                    owner_package, target_package,
                    source_label=target_label, package_id=patch.package_id,
                )
            source_target = record_target_map.get(target_key, request.target)
            if not targets_same_domain(source_target, patch.target):
                raise CompositionFailure(
                    "definition_patch_target_scope_mismatch", target_ref_string(patch.target_ref),
                )
            owner_runtime = _owner_for_kind(target_source, target_key[1], request.runtime.id)
            contract = contracts.get((owner_runtime, target_key[1]))
            if contract is None or contract.support_level != "supported":
                raise CompositionFailure(
                    "definition_kind_unsupported", f"{owner_runtime}:{target_key[1]}",
                )
            current = working[target_key]
            before_digest = record_digest(current)
            base_digest = record_digest(initial_records[target_key])
            if patch.expected_schema_version is not None and working_schema.get(target_key) != patch.expected_schema_version:
                raise CompositionFailure(
                    "definition_patch_target_version_mismatch", patch.patch_ref, target_ref=patch.target_ref,
                )
            if patch.expected_digest and patch.expected_digest != before_digest:
                raise CompositionFailure(
                    "definition_patch_target_digest_mismatch", patch.patch_ref, target_ref=patch.target_ref,
                )

            candidate, touched_fields = _run_operations(current, patch, contract)
            if candidate is None:
                working.pop(target_key, None)
                tombstones[target_ref_string(patch.target_ref)] = {
                    "ref": dict(patch.target_ref),
                    "patch_ref": patch.patch_ref,
                    "before_digest": before_digest,
                }
                after_digest = ""
                provenance_patches.pop(target_key, None)
            else:
                validated = validate_patch_record(contract, candidate, target_label)
                working[target_key] = validated
                after_digest = record_digest(validated)
                provenance_patches.setdefault(target_key, []).append(patch.patch_ref)
            patch_meta[patch.patch_ref] = {
                "target_ref": dict(patch.target_ref),
                "base_digest": base_digest,
                "before_digest": before_digest,
                "after_digest": after_digest,
                "changed_fields": touched_fields,
            }
            applied_order.append(patch.patch_ref)
            ref_string = target_ref_string(patch.target_ref)
            for slot in touched_fields:
                prior = slot_history.setdefault((ref_string, slot), [])
                for prior_ref in prior:
                    if prior_ref != patch.patch_ref:
                        conflicts.append({
                            "target_ref": dict(patch.target_ref),
                            "field": slot,
                            "patch_refs": [prior_ref, patch.patch_ref],
                            "before_digest": before_digest,
                            "after_digest": after_digest,
                            "winner_patch_ref": patch.patch_ref,
                        })
                prior.append(patch.patch_ref)
        except CompositionFailure as exc:
            exc.package_id = exc.package_id or patch.package_id
            if patch.optional and exc.code in _OPTIONAL_SKIP_CODES:
                skipped_order.append(patch.patch_ref)
                excluded_optional.append({
                    "patch_ref": patch.patch_ref,
                    "code": exc.code,
                    "target_ref": dict(patch.target_ref),
                })
                continue
            raise
    patch_rows = [{"patch_ref": ref, **patch_meta[ref]} for ref in applied_order]
    return conflicts, excluded_optional, warnings, patch_rows, applied_order, skipped_order, tombstones, sorted(tombstones.values(), key=lambda row: target_ref_string(row["ref"]))


def _compose_strict(request: CompositionRequest) -> CompositionResult:
    try:
        check_target_runtime(request.target, request)
        packages: dict[str, CompositionPackage] = {}
        all_patches: list[DefinitionPatch] = []
        for package in request.packages:
            if not package.package_id or package.package_id in packages:
                raise CompositionFailure(
                    "definition_duplicate_ref", f"package:{package.package_id}", package_id=package.package_id,
                )
            packages[package.package_id] = package
            all_patches.extend(package.patches)
        seen_patch_refs: set[str] = set()
        for patch in all_patches:
            if patch.patch_ref in seen_patch_refs:
                raise CompositionFailure(
                    "definition_patch_id_duplicate", patch.patch_ref, package_id=patch.package_id,
                )
            seen_patch_refs.add(patch.patch_ref)

        merged_sources = merge_sources([
            *request.base_sources,
            *(source for package in request.packages for source in package.sources),
        ])
        kept_by_label: dict[str, list[SourceRecord]] = {source.label: [] for source in merged_sources}
        record_target_map: dict[tuple[str, str, str], CompositionTarget] = {}
        participating: set[str] = set()
        for source in merged_sources:
            if source.package_id and source.package_id in packages and not packages[source.package_id].enabled:
                continue
            for record in source.records:
                effective_target = record.target if record.target is not None else request.target
                if not targets_same_domain(effective_target, request.target):
                    continue
                if record.target is None and request.target.scope == "host" and source.package_id == "":
                    continue
                check_target_runtime(effective_target, request)
                kept_by_label[source.label].append(replace(record, target=effective_target))
                record_target_map[(source.label, record.kind, record.record_id)] = effective_target
                if source.package_id:
                    participating.add(source.package_id)
        for package in request.packages:
            if not package.enabled:
                continue
            for patch in package.patches:
                if targets_same_domain(patch.target, request.target):
                    participating.add(package.package_id)

        package_order, _ = topological_packages(packages, participating)
        if request.target.scope == "ruleset":
            for package_id in package_order:
                for requirement in packages[package_id].requires_rulesets:
                    if requirement.get("id") == request.runtime.id and not ruleset_version_satisfies(
                        requirement, request.runtime.version,
                    ):
                        raise CompositionFailure(
                            "definition_runtime_unavailable",
                            request.runtime.id,
                            package_id=package_id,
                        )
        selected_ids = set(package_order)
        for package_id in package_order:
            if not packages[package_id].enabled:
                raise CompositionFailure(
                    "definition_target_package_disabled", package_id, package_id=package_id,
                )

        contracts: dict[tuple[str, str], KindContract] = {}
        for contract in request.base_kind_contracts:
            contract_key = (contract.owner_runtime, contract.kind)
            if contract_key in contracts and contracts[contract_key] != contract:
                raise CompositionFailure("definition_kind_unsupported", f"contract_conflict:{contract.kind}")
            contracts[contract_key] = contract
        for package_id in package_order:
            for contract in packages[package_id].contracts:
                contract_key = (contract.owner_runtime, contract.kind)
                if contract_key in contracts and contracts[contract_key] != contract:
                    raise CompositionFailure(
                        "definition_kind_unsupported", f"contract_conflict:{contract.kind}", package_id=package_id,
                    )
                contracts[contract_key] = contract

        active_sources: list[DefinitionSource] = []
        for source in merged_sources:
            if source.package_id and source.package_id in packages and source.package_id not in selected_ids:
                continue
            records = tuple(kept_by_label[source.label])
            if records:
                active_sources.append(replace(source, records=records))
        active_sources.sort(key=lambda source: source.label)
        source_by_label = {source.label: source for source in active_sources}

        record_source: dict[tuple[str, str, str], DefinitionSource] = {}
        raw_records: dict[tuple[str, str, str], Mapping[str, Any]] = {}
        source_schema: dict[tuple[str, str, str], int] = {}
        for source in active_sources:
            for record in source.records:
                key = (source.label, record.kind, record.record_id)
                raw_records[key] = record.value
                record_source[key] = source
                if record.schema_version is not None:
                    source_schema[key] = int(record.schema_version)
        if len(raw_records) > request.strategy.max_total_definitions:
            raise CompositionFailure("composition_budget_exceeded", "total_definitions")

        def contract_for_source(source: DefinitionSource, kind: str) -> KindContract:
            owner_runtime = _owner_for_kind(source, kind, request.runtime.id)
            contract = contracts.get((owner_runtime, kind))
            if contract is None or contract.support_level != "supported":
                raise CompositionFailure(
                    "definition_kind_unsupported", f"{owner_runtime}:{kind}", package_id=source.package_id,
                )
            return contract

        resolved_records: dict[tuple[str, str, str], dict[str, Any]] = {}
        variant_cache: dict[tuple[tuple[str, str, str], int], dict[str, Any]] = {}

        def resolve_variant(
            key: tuple[str, str, str], stack: tuple[tuple[str, str, str], ...], depth: int,
        ) -> dict[str, Any]:
            if depth > MAX_VARIANT_CHAIN_DEPTH:
                raise CompositionFailure("variant_chain_too_deep", str(depth))
            if key in stack:
                cycle = " -> ".join(item[2] for item in (*stack, key))
                raise CompositionFailure("variant_cycle", cycle)
            cache_key = (key, depth)
            if cache_key in variant_cache:
                return deepcopy(variant_cache[cache_key])
            source = record_source[key]
            raw = raw_records[key]
            contract = contract_for_source(source, key[1])
            if not _is_variant_raw(contract, raw):
                result = _validate_plain(contract, raw, source.label)
                variant_cache[cache_key] = deepcopy(result)
                return result
            validated_author = _validate_author_variant(contract, raw, source.label)
            base_ref = _base_ref_for(validated_author.get("base"), source.label, key[1])
            if not isinstance(validated_author.get(contract.record_id_field), str) or not validated_author[contract.record_id_field]:
                raise CompositionFailure("definition_variant_invalid", "record_id_invalid", package_id=source.package_id)
            base_key = (ref_source(base_ref), base_ref["kind"], base_ref["id"])
            if base_key == key:
                raise CompositionFailure("variant_self_reference", key[2], package_id=source.package_id)
            if base_key[0] not in source_by_label:
                raise CompositionFailure(
                    "variant_base_source_missing", base_key[0], package_id=source.package_id,
                )
            if base_key not in raw_records:
                raise CompositionFailure(
                    "variant_base_unresolved", f"{base_key[1]}:{base_key[2]}", package_id=source.package_id,
                )
            check_package_dependency(
                packages.get(source.package_id),
                packages.get(record_source[base_key].package_id),
                source_label=base_key[0],
                package_id=source.package_id,
            )
            base_resolved = resolve_variant(base_key, (*stack, key), depth + 1)
            builder = (
                contract.composition.variant_builder
                if contract.composition and contract.composition.variant_builder
                else None
            )
            try:
                merged = (
                    builder(base_resolved, validated_author)
                    if builder else _generic_variant_merge(contract, base_resolved, validated_author)
                )
            except Exception as exc:
                code, detail = _exception_code(exc, "definition_variant_invalid")
                raise CompositionFailure(code, detail, package_id=source.package_id) from exc
            result = _validate_plain(contract, merged, source.label)
            variant_cache[cache_key] = deepcopy(result)
            return result

        for key in sorted(raw_records):
            try:
                resolved_records[key] = resolve_variant(key, (), 0)
            except CompositionFailure as exc:
                exc.package_id = exc.package_id or record_source[key].package_id
                raise
        lineage = _build_lineage(raw_records, record_source, contract_for_source)

        domain_patches = [
            patch for package in request.packages for patch in package.patches
            if targets_same_domain(patch.target, request.target)
        ]
        candidate_patches = [
            patch for package_id in package_order for patch in packages[package_id].patches
            if packages[package_id].enabled and targets_same_domain(patch.target, request.target)
        ]
        for patch in candidate_patches:
            check_target_runtime(patch.target, request)
        total_ops = sum(len(patch.operations) for patch in candidate_patches)
        if total_ops > MAX_OPERATIONS_PER_COMPOSITION:
            raise CompositionFailure("composition_budget_exceeded", "patch_operations_total")
        ordered_patches = topological_patches(
            candidate_patches, domain_patches, package_order, packages,
            request.strategy.priority_overrides,
        )

        working = {key: deepcopy(value) for key, value in resolved_records.items()}
        working_schema = {
            key: source_schema.get(key, contract_for_source(record_source[key], key[1]).schema_version)
            for key in working
        }
        provenance_patches: dict[tuple[str, str, str], list[str]] = {key: [] for key in working}
        (
            conflicts, excluded_optional, warnings, patch_rows,
            applied_order, skipped_order, tombstones, tombstone_rows,
        ) = _apply_patches(
            request, working, working_schema, ordered_patches, record_source,
            record_target_map, contracts, packages, list(request.packages), resolved_records, provenance_patches,
        )
        all_custom_kinds = {
            kind for (owner, kind) in contracts
            if owner.startswith("pack:") and not CONTENT_KIND_REGISTRY.supports(kind)
        }
        managed_kinds = {kind for (_, kind) in contracts}
        for key in sorted(working):
            source = record_source[key]
            contract = contract_for_source(source, key[1])
            record = working[key]
            for field_name in contract.ref_fields:
                if field_name not in record:
                    continue
                try:
                    ref = parse_content_ref(
                        record[field_name], default_source=source.label,
                        extra_kinds=tuple(sorted(all_custom_kinds)),
                    )
                except Exception as exc:
                    raise CompositionFailure(
                        "definition_ref_unresolved", f"{key[1]}.{field_name}", package_id=source.package_id,
                    ) from exc
                if ref.kind not in managed_kinds and ref.kind not in all_custom_kinds:
                    continue
                ref_key = (ref.source, ref.kind, ref.id)
                ref_dict = {
                    "source_kind": ref.source_kind, "source_id": ref.source_id,
                    "kind": ref.kind, "id": ref.id,
                }
                ref_label = target_ref_string(ref_dict)
                if ref_key not in working:
                    code = "definition_patch_tombstone_referenced" if ref_label in tombstones else "definition_ref_unresolved"
                    raise CompositionFailure(code, ref_label, package_id=source.package_id)
                check_package_dependency(
                    packages.get(source.package_id),
                    packages.get(record_source[ref_key].package_id),
                    source_label=ref.source,
                    package_id=source.package_id,
                )
                if ref.digest and ref.digest != record_digest(working[ref_key]):
                    raise CompositionFailure(
                        "definition_ref_digest_mismatch", target_ref_string(ref_dict), package_id=source.package_id,
                    )

        if request.post_validate is not None:
            grouped: dict[str, dict[str, dict[str, Any]]] = {}
            for (label, kind, record_id), value in working.items():
                grouped.setdefault(label, {}).setdefault(kind, {})[record_id] = deepcopy(value)
            try:
                request.post_validate(grouped)
            except Exception as exc:
                applied_refs = set(applied_order)
                patch_packages = sorted({
                    package.package_id for package in request.packages
                    for patch in package.patches if patch.patch_ref in applied_refs
                })
                raise CompositionFailure(
                    "composition_post_validate_failed", "catalog_cross_check", extra={"package_ids": patch_packages},
                ) from exc

        out_sources: list[DefinitionSource] = []
        for source in active_sources:
            source_records = tuple(
                replace(item, value=working[(source.label, item.kind, item.record_id)], schema_version=working_schema.get((source.label, item.kind, item.record_id)))
                for item in source.records
                if (source.label, item.kind, item.record_id) in working
            )
            if source_records:
                out_sources.append(replace(source, records=source_records))
        out_sources.sort(key=lambda source: source.label)
        snapshot_sources = _snapshot_sources(out_sources, contracts, request.runtime.id)

        provenance_rows: list[dict[str, Any]] = []
        for key in sorted(working):
            source = record_source[key]
            base_ref, parents = lineage.get(key, (None, []))
            row: dict[str, Any] = {
                "ref": ref_dict_from_label(source.label, key[1], key[2]),
                "origin_package_id": source.package_id,
                "parents": deepcopy(parents),
                "applied_patches": list(provenance_patches.get(key, [])),
            }
            if base_ref is not None:
                row["base_ref"] = dict(base_ref)
            provenance_rows.append(row)
        provenance_rows.sort(key=lambda row: target_ref_string(row["ref"]))

        dependency_rows = sorted([
            {"package_id": package_id, "requires_package_id": str(req["id"]), "minimum_version": str(req.get("minimum_version") or "")}
            for package_id in package_order
            for req in packages[package_id].requires_plugins
        ], key=lambda row: (row["package_id"], row["requires_package_id"]))
        package_rows: list[dict[str, Any]] = []
        for package_id in package_order:
            package = packages[package_id]
            pkg_row: dict[str, Any] = {
                "package_id": package_id,
                "package_version": package.package_version,
                "package_digest": package.package_digest,
                "target_scope": request.target.scope,
            }
            if package.artifact_digest:
                pkg_row["artifact_digest"] = package.artifact_digest
            package_rows.append(pkg_row)

        runtime_payload: dict[str, Any] = {
            "id": request.runtime.id,
            "version": request.runtime.version,
            "capabilities_digest": "sha256:" + hashlib.sha256(canonical_record_bytes(dict(request.runtime.capabilities))).hexdigest(),
        }
        if request.runtime.contract_version is not None:
            runtime_payload["contract_version"] = request.runtime.contract_version

        order_payload = {
            "package_order": list(package_order),
            "candidate_patch_order": [patch.patch_ref for patch in ordered_patches],
            "applied_patch_order": list(applied_order),
            "skipped_optional_patch_order": sorted(skipped_order),
        }
        payload = {
            "snapshot_schema_version": 1,
            "canonicalization_version": "record-json-python-v1",
            "strategy": {
                "strategy_version": request.strategy.strategy_version,
                "priority_policy": "explicit_override_then_suggested",
                "priority_overrides": dict(request.strategy.priority_overrides),
                "optional_failure_policy": "context_only",
                "require_expected": bool(request.strategy.require_expected),
                "max_total_definitions": request.strategy.max_total_definitions,
            },
            "runtime": runtime_payload,
            "target": request.target.to_dict(),
            "packages": package_rows,
            "dependencies": dependency_rows,
            "sources": snapshot_sources,
            "tombstones": tombstone_rows,
            "patches": patch_rows,
            "provenance": provenance_rows,
            "order": order_payload,
            "excluded_optional_patches": sorted(excluded_optional, key=lambda item: item["patch_ref"]),
            "excluded_packages": [],
            "warnings": sorted(warnings, key=lambda item: (item["code"], canonical_record_bytes(item))),
        }
        snapshot = finalize_snapshot(payload)
        if len(canonical_record_bytes(snapshot)) > request.strategy.max_snapshot_bytes:
            raise CompositionFailure("composition_budget_exceeded", "snapshot_bytes")
        order_view: dict[str, Any] = dict(order_payload)
        order_view["priority_overrides"] = dict(request.strategy.priority_overrides)
        return CompositionResult(
            ok=True,
            snapshot=snapshot,
            diagnostics=tuple(warnings),
            conflicts=tuple(conflicts),
            order=order_view,
            resolved_sources=tuple(out_sources),
            excluded_optional_patches=tuple(payload["excluded_optional_patches"]),
        )
    except CompositionFailure as exc:
        row = diagnostic(
            exc.code,
            stage="compose",
            package_id=exc.package_id,
            target_ref=exc.target_ref or None,
            params={**exc.extra, "detail": exc.detail} if exc.detail else dict(exc.extra),
        )
        return CompositionResult(
            ok=False,
            snapshot=None,
            blockers=(blocker_token(exc.code, exc.detail),),
            diagnostics=(row,),
        )


def compose_definitions(request: CompositionRequest) -> CompositionResult:
    """Run one strict composition without mutating inputs or global registries."""
    return _compose_strict(request)


def _isolate_candidates(result: CompositionResult, known_ids: set[str]) -> list[str]:
    candidates: set[str] = set()
    for row in result.diagnostics:
        owner = row.get("package_id")
        if owner and str(owner) in known_ids:
            candidates.add(str(owner))
        params = row.get("params")
        extra_ids = params.get("package_ids", []) if isinstance(params, Mapping) else []
        for extra_id in extra_ids:
            if str(extra_id) in known_ids:
                candidates.add(str(extra_id))
    return sorted(candidates)


def _stamp_excluded(snapshot: Mapping[str, Any] | None, removed: Mapping[str, str]) -> Mapping[str, Any] | None:
    if not removed or snapshot is None:
        return snapshot
    updated = dict(snapshot)
    updated.pop("snapshot_digest", None)
    updated["excluded_packages"] = [
        {"package_id": package_id, "code": removed[package_id]} for package_id in sorted(removed)
    ]
    return finalize_snapshot(updated)


def compose_definitions_isolated(request: CompositionRequest) -> CompositionResult:
    """Recompute strict composition after removing failing packages as whole units."""
    removed: dict[str, str] = {}
    current = request
    for _ in range(len(request.packages) + 2):
        result = _compose_strict(current)
        if result.ok:
            return replace(
                result,
                snapshot=_stamp_excluded(result.snapshot, removed),
                isolated_packages=tuple(sorted(removed)),
            )
        known_ids = {package.package_id for package in current.packages}
        first_code = result.blockers[0].split(":", 1)[0] if result.blockers else ""
        candidate_ids = (
            [] if first_code == "composition_budget_exceeded"
            else _isolate_candidates(result, known_ids)
        )
        if not candidate_ids:
            fallback_base = list(request.base_sources) + [
                source for package in request.packages for source in package.sources
                if package.package_id not in removed
            ]
            fallback = _compose_strict(replace(request, packages=(), base_sources=tuple(fallback_base)))
            if fallback.ok:
                return replace(
                    fallback,
                    snapshot=_stamp_excluded(fallback.snapshot, removed),
                    isolated_packages=tuple(sorted(removed)),
                    fallback_to_base=True,
                    diagnostics=(*fallback.diagnostics, *result.diagnostics),
                    blockers=result.blockers,
                )
            return replace(result, isolated_packages=tuple(sorted(removed)), fallback_to_base=True)
        for package_id in candidate_ids:
            removed[package_id] = first_code
        remaining_packages = tuple(
            package for package in current.packages if package.package_id not in candidate_ids
        )
        remaining_base_sources = tuple(
            source for source in current.base_sources if source.package_id not in candidate_ids
        )
        current = replace(current, packages=remaining_packages, base_sources=remaining_base_sources)
    return CompositionResult(ok=False, blockers=("composition_dependency_cycle:isolation",), fallback_to_base=True)


__all__ = ["compose_definitions", "compose_definitions_isolated"]
