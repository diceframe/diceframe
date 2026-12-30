"""Stable diagnostic codes and helpers for L5b definition composition."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_CODES = (
    "definition_target_invalid",
    "definition_target_ambiguous",
    "definition_target_not_required",
    "definition_target_capability_invalid",
    "definition_runtime_unavailable",
    "definition_runtime_capability_unsupported",
    "definition_target_package_disabled",
    "definition_package_dependency_missing",
    "definition_package_dependency_version",
    "definition_source_not_declared",
    "definition_context_unavailable",
    "definition_variant_invalid",
    "definition_variant_kind_mismatch",
    "variant_self_reference",
    "variant_cycle",
    "variant_chain_too_deep",
    "variant_base_source_missing",
    "variant_base_unresolved",
    "invalid_variant_base",
    "definition_duplicate_ref",
    "definition_kind_unsupported",
    "definition_record_invalid",
    "definition_ref_unresolved",
    "definition_ref_digest_mismatch",
    "definition_patch_entry_invalid",
    "definition_patch_id_invalid",
    "definition_patch_id_duplicate",
    "definition_patch_operations_invalid",
    "definition_patch_operation_unknown",
    "definition_patch_operation_invalid",
    "definition_patch_priority_invalid",
    "definition_patch_after_invalid",
    "definition_patch_after_missing",
    "definition_patch_after_self",
    "definition_patch_after_optional",
    "definition_patch_order_cycle",
    "definition_patch_policy_missing",
    "definition_patch_target_invalid",
    "definition_patch_target_missing",
    "definition_patch_target_scope_mismatch",
    "definition_patch_target_version_mismatch",
    "definition_patch_target_digest_mismatch",
    "definition_patch_expected_missing",
    "definition_patch_field_forbidden",
    "definition_patch_unset_required",
    "definition_patch_merge_type",
    "definition_patch_record_invalid",
    "definition_patch_tombstone_forbidden",
    "definition_patch_tombstone_referenced",
    "definition_patch_tombstone_operation_invalid",
    "composition_dependency_cycle",
    "composition_budget_exceeded",
    "composition_post_validate_failed",
    "snapshot_nonfinite_number",
    "snapshot_number_out_of_range",
    "snapshot_depth_exceeded",
    "snapshot_digest_mismatch",
    "snapshot_schema_unsupported",
)

DEFINITION_DIAGNOSTICS: dict[str, str] = {
    code: "Definition composition contract: " + code.replace("_", " ")
    for code in _CODES
}
DEFINITION_DIAGNOSTIC_CODES = frozenset(DEFINITION_DIAGNOSTICS)
DIAGNOSTIC_CODES = DEFINITION_DIAGNOSTIC_CODES


def diagnostic(
    code: str,
    *,
    severity: str = "error",
    stage: str = "compose",
    params: Mapping[str, Any] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Build one structured diagnostic with a registered machine code."""
    if code not in DEFINITION_DIAGNOSTIC_CODES:
        raise ValueError(f"unregistered composition diagnostic code: {code}")
    clean_params = {
        str(key): value
        for key, value in (params or {}).items()
        if value is not None and value != ""
    }
    clean_fields = {
        key: value
        for key, value in fields.items()
        if value is not None and value != "" and key != "params"
    }
    return {
        "code": code,
        "severity": severity,
        "stage": stage,
        **clean_fields,
        "params": clean_params,
    }


def blocker_token(code: str, detail: str = "") -> str:
    """Format a validation blocker token without localized prose or newlines."""
    clean = " ".join(str(detail or "").split())
    return f"{code}:{clean}" if clean else code


__all__ = [
    "DEFINITION_DIAGNOSTICS",
    "DEFINITION_DIAGNOSTIC_CODES",
    "DIAGNOSTIC_CODES",
    "blocker_token",
    "diagnostic",
]
