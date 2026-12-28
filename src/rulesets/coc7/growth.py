"""CoC 7e Skill Growth Eligibility Reasons & Cross-Campaign Carryover (Stage B).

Implements 02-Roadmap.md §4 & §8:
- Explains explicitly WHY each skill check is or is not eligible for an improvement tick.
- Exports an investigator for a subsequent campaign using a strict allowlist so stats,
  skills, scars, phobias/manias, habituation, and growth history carry over while
  scenario-local secrets and investigation evidence grants are completely stripped.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

DEFAULT_EXCLUDED_SKILL_IDS: frozenset[str] = frozenset({"cthulhu_mythos", "credit_rating", "luck"})

CARRYOVER_SHEET_ALLOWLIST: tuple[str, ...] = (
    "character_id",
    "character_name",
    "age",
    "occupation_id",
    "attributes",
    "skills",
    "hp",
    "max_hp",
    "mp",
    "max_mp",
    "sanity",
    "max_sanity",
    "luck",
    "credit_rating",
    "derived",
    "scars",
    "backstory",
    "portrait",
)

STRIPPED_SCENARIO_CATEGORIES: tuple[str, ...] = (
    "investigation_grants",
    "private_notes",
    "hypotheses",
    "scenario_flags",
    "scenario_inventory_secrets",
    "active_round_state",
)


def evaluate_skill_growth_eligibility(
    check: Mapping[str, Any],
    sheet: Mapping[str, Any],
    *,
    excluded_skill_ids: Sequence[str] = (),
    already_marked_ids: Sequence[str] = (),
) -> dict[str, Any]:
    """Return deterministic eligibility + reason code for a settled d100 skill check."""
    excluded = set(DEFAULT_EXCLUDED_SKILL_IDS) | {str(s).strip().casefold() for s in excluded_skill_ids}
    already = {str(s).strip().casefold() for s in already_marked_ids}

    skill_key = str(check.get("skill_key") or check.get("skill") or "").strip().casefold()
    if check.get("dice") not in {None, "", "d100"}:
        return {"eligible": False, "skill_key": skill_key, "reason_code": "non_d100_check"}
    if check.get("attribute_key"):
        return {"eligible": False, "skill_key": skill_key, "reason_code": "attribute_check_not_skill"}
    if not skill_key:
        return {"eligible": False, "skill_key": "", "reason_code": "missing_skill_identity"}
    if skill_key in excluded:
        return {"eligible": False, "skill_key": skill_key, "reason_code": "excluded_skill_id"}
    if check.get("luck_decision") == "spent":
        return {"eligible": False, "skill_key": skill_key, "reason_code": "luck_spent_excluded"}
    if check.get("is_fumble"):
        return {"eligible": False, "skill_key": skill_key, "reason_code": "fumble_excluded"}

    roll = check.get("roll")
    threshold = check.get("threshold")
    if (
        not isinstance(roll, int) or isinstance(roll, bool)
        or not isinstance(threshold, int) or isinstance(threshold, bool)
        or not 1 <= roll <= 100
    ):
        return {"eligible": False, "skill_key": skill_key, "reason_code": "invalid_roll_or_threshold"}
    if check.get("success") is False:
        return {"eligible": False, "skill_key": skill_key, "reason_code": "check_failed"}
    from src.engine import check_verdict

    verdict_code = check_verdict.normalize(check.get("verdict_code")) or check_verdict.percentile_code(roll, threshold)
    if check_verdict.is_fumble(verdict_code):
        return {"eligible": False, "skill_key": skill_key, "reason_code": "fumble_excluded"}
    difficulty = str(check.get("difficulty") or "regular").strip().casefold()
    required_rank = check_verdict.REQUIRED_RANK.get(difficulty, 1)
    got_rank = check_verdict.rank(verdict_code)
    if got_rank is None or got_rank < required_rank:
        return {"eligible": False, "skill_key": skill_key, "reason_code": "check_failed"}

    matched = None
    for row in sheet.get("skills") or ():
        if not isinstance(row, Mapping):
            continue
        k = str(row.get("key") or row.get("id") or "").strip().casefold()
        n = str(row.get("name") or "").strip().casefold()
        if skill_key in {k, n}:
            matched = row
            break
    if matched is None:
        return {"eligible": False, "skill_key": skill_key, "reason_code": "skill_not_on_sheet"}
    if matched.get("improvable") is False:
        return {"eligible": False, "skill_key": skill_key, "reason_code": "improvable_false"}
    canonical_id = str(matched.get("id") or matched.get("key") or skill_key).strip().casefold()
    if canonical_id in excluded:
        return {"eligible": False, "skill_key": canonical_id, "reason_code": "excluded_skill_id"}
    if canonical_id in already:
        return {"eligible": False, "skill_key": canonical_id, "reason_code": "already_marked"}

    return {
        "eligible": True,
        "skill_key": canonical_id,
        "reason_code": "eligible_success",
    }


def build_carryover_investigator(
    instance: Any,
    coc_state: Mapping[str, Any],
    uid: str,
    *,
    target_campaign_id: str = "",
) -> dict[str, Any]:
    """Export an investigator for a new adventure via a strict allowlist (zero scenario secrets)."""
    players = getattr(instance, "players", None) or {}
    if uid not in players:
        raise ValueError(f"unknown actor_uid: {uid}")

    player = players[uid]
    raw_sheet = instance.get_character_sheet(uid)
    carried_sheet: dict[str, Any] = {}
    for field in CARRYOVER_SHEET_ALLOWLIST:
        if field in raw_sheet:
            carried_sheet[field] = deepcopy(raw_sheet[field])
    carried_sheet.setdefault("character_name", str(player.get("character_name") or uid))
    carried_sheet.setdefault("character_id", str(raw_sheet.get("character_id") or uid))

    # Carry forward persistent CoC psychological history (phobias, manias, habituation) without scenario secrets.
    san_states = coc_state.get("sanity_states") if isinstance(coc_state.get("sanity_states"), Mapping) else {}
    san_state = san_states.get(uid) if isinstance(san_states.get(uid), Mapping) else {}
    carried_coc7 = {
        "phobias": list(san_state.get("phobias") or []),
        "manias": list(san_state.get("manias") or []),
        "mythos_habituation": dict(san_state.get("mythos_habituation") or {}),
        "permanent_insanity": bool(san_state.get("permanent_insanity", False)),
        "madness_state": str(san_state.get("madness_state") or "sane"),
        "therapy_sessions": len(san_state.get("therapy_history") or []),
    }

    # Include settled skill growth history from skill_growth module if present (names/deltas only, no scenario text).
    growth_slot = getattr(instance, "modules", {}).get("skill_growth")
    growth_receipts: list[dict[str, Any]] = []
    if isinstance(growth_slot, Mapping):
        for receipt in (growth_slot.get("receipts") or {}).values():
            if not isinstance(receipt, Mapping):
                continue
            actor_changes = [
                {
                    "skill_id": ch.get("skill_id"),
                    "label": ch.get("label"),
                    "before": ch.get("before"),
                    "after": ch.get("after"),
                }
                for ch in (receipt.get("changes") or [])
                if isinstance(ch, Mapping) and ch.get("actor_uid") == uid
            ]
            if actor_changes:
                growth_receipts.append({
                    "receipt_id": receipt.get("id"),
                    "changes": actor_changes,
                })

    return {
        "schema_version": 1,
        "source_run_id": str(getattr(instance, "run_id", "") or ""),
        "target_campaign_id": str(target_campaign_id or ""),
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "investigator": carried_sheet,
        "coc7_carryover": carried_coc7,
        "growth_history": growth_receipts,
        "stripped_categories": list(STRIPPED_SCENARIO_CATEGORIES),
    }
