"""Rule-neutral authoritative check resolution references.

Downstream consumers (such as the generic investigation module) never read
translated prose labels or raw dice arrays to decide whether a check unlocked
something.  They consume a :func:`build_check_resolution_ref` record issued
only after all pending post-roll choices (Luck / Push) have closed, bound to
the current run, round, and monotonic ``branch_epoch`` so rewound or aborted
branches can never replay stale outcomes.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from src.engine import check_verdict

RESOLUTION_SCHEMA_VERSION = 1
_OPEN_PUSH_STATUSES = frozenset({"pending", "requested", "offered"})


def is_check_finalized(check: Mapping[str, Any] | None) -> bool:
    """Return True only when all pending post-roll choices are closed."""
    if not isinstance(check, Mapping):
        return False
    if str(check.get("luck_decision") or "") == "pending":
        return False
    push = check.get("push")
    if isinstance(push, Mapping) and str(push.get("status") or "") in _OPEN_PUSH_STATUSES:
        return False
    return bool(check_verdict.code_of(check))


def _character_id_for(instance: Any, actor_uid: str) -> str:
    player = getattr(instance, "players", {}).get(actor_uid)
    if isinstance(player, Mapping):
        sheet = player.get("character_sheet")
        if isinstance(sheet, Mapping):
            cid = str(sheet.get("character_id") or "").strip()
            if cid:
                return cid
    return actor_uid


def _stable_resolution_id(
    *,
    run_id: str,
    branch_epoch: int,
    round_number: int,
    check_id: str,
    actor_uid: str,
    action_id: str,
    target_ref: str,
    verdict_code: str,
    luck_spent: int,
    push_status: str,
) -> str:
    canonical = json.dumps(
        {
            "run_id": run_id,
            "branch_epoch": branch_epoch,
            "round": round_number,
            "check_id": check_id,
            "actor_uid": actor_uid,
            "action_id": action_id,
            "target_ref": target_ref,
            "verdict_code": verdict_code,
            "luck_spent": luck_spent,
            "push_status": push_status,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"chkres:{branch_epoch}:{round_number}:{digest}"


def build_check_resolution_ref(
    instance: Any,
    check: Mapping[str, Any],
    *,
    action_id: str = "",
    target_ref: str = "",
    round_number: int | None = None,
    branch_epoch: int | None = None,
) -> dict[str, Any]:
    """Build a JSON-safe, locale-independent check resolution reference."""
    from src.engine.modules.checks import branch_epoch as _branch_epoch
    from src.engine.modules.progression_state import round_value as _round_value

    actor_uid = str(check.get("actor_uid") or "").strip()
    check_id = str(check.get("check_id") or "").strip()
    run_id = str(getattr(instance, "run_id", "") or "").strip()
    resolved_round = (
        int(round_number)
        if round_number is not None
        else int(_round_value(instance))
    )
    resolved_epoch = (
        int(branch_epoch)
        if branch_epoch is not None
        else int(_branch_epoch(instance))
    )
    push = check.get("push") if isinstance(check.get("push"), Mapping) else {}
    push_status = str(push.get("status") or "")
    push_original = push.get("original") if isinstance(push.get("original"), Mapping) else None
    original_roll = (
        int(push_original.get("roll"))
        if push_original and isinstance(push_original.get("roll"), int)
        else (int(check["roll"]) if isinstance(check.get("roll"), int) else None)
    )
    final_roll = int(check["roll"]) if isinstance(check.get("roll"), int) else None
    verdict_code = check_verdict.code_of(check)
    verdict_rank = check_verdict.rank(verdict_code)
    luck_spent = int(check.get("luck_spent") or 0)
    luck_decision = str(check.get("luck_decision") or "")
    finalized = is_check_finalized(check)
    clean_action_id = str(action_id or check.get("action_id") or "").strip()
    clean_target_ref = str(target_ref or check.get("target_ref") or "").strip()
    skill_key = str(check.get("skill_key") or check.get("skill") or "").strip().casefold()
    difficulty = str(check.get("difficulty") or "regular").strip().casefold()

    resolution_id = _stable_resolution_id(
        run_id=run_id,
        branch_epoch=resolved_epoch,
        round_number=resolved_round,
        check_id=check_id,
        actor_uid=actor_uid,
        action_id=clean_action_id,
        target_ref=clean_target_ref,
        verdict_code=verdict_code,
        luck_spent=luck_spent,
        push_status=push_status,
    )
    return {
        "schema_version": RESOLUTION_SCHEMA_VERSION,
        "resolution_id": resolution_id,
        "run_id": run_id,
        "branch_epoch": resolved_epoch,
        "round": resolved_round,
        "check_id": check_id,
        "actor_uid": actor_uid,
        "character_id": _character_id_for(instance, actor_uid),
        "action_id": clean_action_id,
        "target_ref": clean_target_ref,
        "skill_key": skill_key,
        "difficulty": difficulty,
        "threshold": int(check.get("threshold") or 0),
        "required_threshold": int(check.get("required_threshold") or check.get("threshold") or 0),
        "original_roll": original_roll,
        "final_roll": final_roll,
        "verdict_code": verdict_code,
        "verdict_rank": int(verdict_rank) if verdict_rank is not None else 0,
        "passed": check_verdict.is_success(verdict_code),
        "luck_spent": luck_spent,
        "luck_decision": luck_decision,
        "push_status": push_status,
        "finalized": finalized,
    }


def target_ref_matches_expected(bound_target: str, expected_target: str) -> bool:
    """Return True only when a non-empty bound target matches the expected target.

    Accepts either an exact ``item:facet`` match or an item-level binding
    (``item`` without ``:`` matching ``item:facet``). Empty targets NEVER match.
    """
    got = str(bound_target or "").strip().casefold()
    exp = str(expected_target or "").strip().casefold()
    if not got or not exp:
        return False
    if got == exp:
        return True
    if ":" not in got and ":" in exp and exp.startswith(f"{got}:"):
        return True
    return False


def validate_resolution_for_instance(
    instance: Any,
    ref: Mapping[str, Any] | None,
    *,
    expected_actor_uid: str = "",
    expected_character_id: str = "",
    expected_target_ref: str = "",
    expected_action_id: str = "",
    allowed_target_refs: tuple[str, ...] = (),
) -> tuple[bool, str]:
    """Verify a resolution reference belongs to the live run & active branch."""
    from src.engine.modules.checks import branch_epoch as _branch_epoch

    if (
        not isinstance(ref, Mapping)
        or isinstance(ref.get("schema_version"), bool)
        or ref.get("schema_version") != RESOLUTION_SCHEMA_VERSION
    ):
        return False, "invalid_resolution_ref"
    if not bool(ref.get("finalized")):
        return False, "check_not_finalized"
    if str(ref.get("run_id") or "") != str(getattr(instance, "run_id", "") or ""):
        return False, "run_mismatch"
    raw_epoch = ref.get("branch_epoch")
    if isinstance(raw_epoch, bool) or not isinstance(raw_epoch, int):
        return False, "invalid_resolution_ref"
    if raw_epoch != int(_branch_epoch(instance)):
        return False, "branch_expired"
    if not str(ref.get("resolution_id") or "").strip() or not str(ref.get("check_id") or "").strip():
        return False, "missing_resolution_identity"
    if expected_actor_uid and str(ref.get("actor_uid") or "") != expected_actor_uid:
        return False, "actor_mismatch"
    if expected_character_id and str(ref.get("character_id") or "") != expected_character_id:
        return False, "character_mismatch"
    if expected_target_ref or allowed_target_refs:
        got_target = str(ref.get("target_ref") or "").strip()
        candidates = [expected_target_ref, *allowed_target_refs]
        matched = any(
            target_ref_matches_expected(got_target, candidate)
            for candidate in candidates
            if str(candidate or "").strip()
        )
        if not matched:
            return False, "target_mismatch"
    if expected_action_id and str(ref.get("action_id") or "").strip() != expected_action_id:
        return False, "action_mismatch"
    return True, ""


def resolution_meets_requirement(
    ref: Mapping[str, Any],
    *,
    required_skill: str = "",
    required_difficulty: str = "",
    required_verdict_rank: int = 1,
) -> tuple[bool, str]:
    """Check whether a finalized resolution satisfies an evidence gate."""
    if not bool(ref.get("finalized")):
        return False, "check_not_finalized"
    if not bool(ref.get("passed")):
        return False, "check_failed"
    req_skill = str(required_skill or "").strip().casefold()
    if req_skill:
        got_skill = str(ref.get("skill_key") or "").strip().casefold()
        if got_skill != req_skill:
            return False, "skill_mismatch"
    needed_rank = max(1, int(required_verdict_rank or 1))
    req_diff = str(required_difficulty or "").strip().casefold()
    if req_diff:
        needed_rank = max(needed_rank, check_verdict.REQUIRED_RANK.get(req_diff, 1))
    actual_rank = int(ref.get("verdict_rank") or 0)
    if actual_rank < needed_rank:
        return False, "verdict_rank_insufficient"
    return True, ""


__all__ = [
    "RESOLUTION_SCHEMA_VERSION",
    "build_check_resolution_ref",
    "is_check_finalized",
    "resolution_meets_requirement",
    "target_ref_matches_expected",
    "validate_resolution_for_instance",
]
