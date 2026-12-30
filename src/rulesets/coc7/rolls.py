"""Combined Skill Rolls and Group Luck Rolls for Advanced CoC 7e (Stage B).

Strictly separated from sequential multi-step checks (02-Roadmap.md §4):
- Combined Roll: ONE d100 evaluated simultaneously against 2+ skills.
- Group Luck: selects the present investigator with the lowest current Luck
  (deterministic tie-break) and rolls once against that threshold.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.engine import check_verdict
from src.engine.dice_rules_coc import check_coc, coc_success_level
from src.engine.modules import checks, progression_state


def _meets_difficulty(verdict: str, difficulty: str) -> bool:
    got = check_verdict.rank(verdict)
    req = check_verdict.REQUIRED_RANK.get(str(difficulty or "regular").strip().casefold(), 1)
    return got is not None and got >= req


def _find_skill(sheet: Mapping[str, Any], skill_key: str) -> dict[str, Any]:
    target = str(skill_key or "").strip().casefold()
    for row in sheet.get("skills") or ():
        if not isinstance(row, Mapping):
            continue
        key = str(row.get("key") or row.get("id") or "").strip().casefold()
        if target == key:
            raw_val = row.get("value")
            if type(raw_val) is not int or not 0 <= raw_val <= 99:
                raise ValueError("invalid skill rating")
            threshold = raw_val
            return {
                "skill_key": key or target,
                "skill_name": str(row.get("name") or skill_key),
                "threshold": threshold,
            }
    from src.rulesets.coc7.creation import DEFAULT_SKILL_BASES, read_attribute

    attrs = sheet.get("attributes") or {}
    base = DEFAULT_SKILL_BASES.get(target)
    if target == "own_language":
        base = read_attribute(attrs, "EDU")
    elif target == "dodge":
        dex = read_attribute(attrs, "DEX")
        if type(dex) is int:
            base = dex // 2
    if type(base) is not int:
        raise ValueError("unknown skill")
    return {"skill_key": target, "skill_name": target, "threshold": base}


def resolve_combined_roll(
    instance: Any,
    coc_state: dict[str, Any],
    *,
    actor_uid: str,
    skill_keys: Sequence[str],
    mode: str = "all",
    difficulty: str = "regular",
    roll_value: int | None = None,
    label: str = "",
) -> dict[str, Any]:
    """Roll ONE d100 and evaluate it simultaneously against 2+ skills."""
    if actor_uid not in (getattr(instance, "players", None) or {}):
        raise ValueError(f"unknown actor_uid: {actor_uid}")
    clean_keys = [str(k or "").strip() for k in skill_keys if str(k or "").strip()]
    if len(clean_keys) < 2 or len(set(k.casefold() for k in clean_keys)) != len(clean_keys):
        raise ValueError("combined roll requires at least 2 distinct skills")
    clean_mode = str(mode or "all").strip().casefold()
    if clean_mode not in {"all", "any", "primary_secondary"}:
        raise ValueError(f"unsupported combined roll mode: {mode!r}")

    sheet = instance.get_character_sheet(actor_uid)
    skills = [_find_skill(sheet, key) for key in clean_keys]

    if roll_value is None:
        rolled, _ = check_coc(skills[0]["threshold"])
        natural = int(rolled.natural)
    else:
        natural = int(roll_value)
        if not 1 <= natural <= 100:
            raise ValueError("d100 roll must be between 1 and 100")

    evaluations: list[dict[str, Any]] = []
    for sk in skills:
        verdict = coc_success_level(natural, sk["threshold"])
        passed = _meets_difficulty(verdict, difficulty)
        evaluations.append({
            "skill_key": sk["skill_key"],
            "skill_name": sk["skill_name"],
            "threshold": sk["threshold"],
            "verdict": verdict,
            "passed": passed,
        })

    if clean_mode == "all":
        overall_passed = all(e["passed"] for e in evaluations)
    elif clean_mode == "any":
        overall_passed = any(e["passed"] for e in evaluations)
    else:
        overall_passed = bool(evaluations[0]["passed"])

    record = {
        "roll_id": f"comb_{uuid.uuid4().hex[:14]}",
        "kind": "combined_roll",
        "actor_uid": actor_uid,
        "mode": clean_mode,
        "difficulty": difficulty,
        "label": str(label or ""),
        "natural": natural,
        "evaluations": evaluations,
        "overall_passed": overall_passed,
        "secondary_passed": bool(evaluations[1]["passed"]) if len(evaluations) > 1 else False,
        "round": progression_state.round_value(instance),
        "branch_epoch": checks.branch_epoch(instance),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    bucket = coc_state.setdefault("combined_rolls", [])
    if not isinstance(bucket, list):
        bucket = []
        coc_state["combined_rolls"] = bucket
    bucket.append(record)
    return deepcopy(record)


def resolve_group_luck(
    instance: Any,
    coc_state: dict[str, Any],
    *,
    present_uids: Sequence[str],
    difficulty: str = "regular",
    roll_value: int | None = None,
    label: str = "",
) -> dict[str, Any]:
    """Select the present investigator with lowest current Luck and evaluate one Group Luck roll."""
    players = getattr(instance, "players", None) or {}
    candidates = [str(u).strip() for u in present_uids if str(u).strip() in players]
    # Deduplicate while preserving deterministic ordering on tie-break.
    unique_uids = sorted(set(candidates))
    if not unique_uids:
        raise ValueError("group luck requires at least one valid present actor_uid")

    luck_table: list[tuple[int, str, str]] = []
    for uid in unique_uids:
        sheet = instance.get_character_sheet(uid)
        luck_val = int(sheet.get("luck", 50) if sheet.get("luck") is not None else 50)
        name = str(players[uid].get("character_name") or uid)
        luck_table.append((luck_val, uid, name))
    luck_table.sort(key=lambda item: (item[0], item[1]))
    lowest_luck, lowest_uid, lowest_name = luck_table[0]

    if roll_value is None:
        rolled, _ = check_coc(lowest_luck)
        natural = int(rolled.natural)
    else:
        natural = int(roll_value)
        if not 1 <= natural <= 100:
            raise ValueError("d100 roll must be between 1 and 100")

    verdict = coc_success_level(natural, lowest_luck)
    passed = _meets_difficulty(verdict, difficulty)

    record = {
        "roll_id": f"gluck_{uuid.uuid4().hex[:14]}",
        "kind": "group_luck",
        "label": str(label or ""),
        "present_uids": unique_uids,
        "selected_uid": lowest_uid,
        "selected_name": lowest_name,
        "selected_luck": lowest_luck,
        "difficulty": difficulty,
        "natural": natural,
        "verdict": verdict,
        "passed": passed,
        "round": progression_state.round_value(instance),
        "branch_epoch": checks.branch_epoch(instance),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    bucket = coc_state.setdefault("group_luck_rolls", [])
    if not isinstance(bucket, list):
        bucket = []
        coc_state["group_luck_rolls"] = bucket
    bucket.append(record)
    return deepcopy(record)
