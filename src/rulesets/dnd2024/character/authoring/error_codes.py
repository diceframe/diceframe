"""Frozen error and issue code tables for the character workbench protocol."""

from __future__ import annotations

WORKBENCH_HTTP_ERROR_CODES: tuple[str, ...] = (
    "invalid_json",
    "invalid_request",
    "request_too_large",
    "rule_not_found",
    "target_not_found",
    "ruleset_workbench_unavailable",
    "plan_stale",
    "content_version_mismatch",
    "stale_revision",
    "operation_id_reused",
    "draft_not_ready",
    "workbench_not_implemented",
)

WORKBENCH_HTTP_STATUS: dict[str, int] = {
    "invalid_json": 400,
    "invalid_request": 400,
    "request_too_large": 413,
    "rule_not_found": 404,
    "target_not_found": 404,
    "ruleset_workbench_unavailable": 422,
    "plan_stale": 409,
    "content_version_mismatch": 409,
    "stale_revision": 409,
    "operation_id_reused": 409,
    "draft_not_ready": 422,
    "workbench_not_implemented": 501,
}

ABILITY_ISSUE_CODES: tuple[str, ...] = (
    "ability_roll_required",
    "ability_roll_mismatch",
    "ability_roll_invalid",
)

ISSUE_CODE_PATTERN = r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$"
