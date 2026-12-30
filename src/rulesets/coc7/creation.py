"""Formal CoC 7e investigator creation, age modifiers, occupations, and legacy import diff.

Pure rule-domain logic with zero side effects on live game instances:
- Computes 7e derived stats (HP, MP, SAN, MOV, Damage Bonus, Build, Dodge, Living Standard).
- Evaluates age-bracket adjustments (15-89) with deterministic EDU improvement rolls.
- Validates occupational & personal interest skill point budgets and Credit Rating bounds.
- Diffs legacy/freeform investigator sheets without guessing unknown history or budgets.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Mapping

CORE_ATTRIBUTES: tuple[str, ...] = ("STR", "CON", "SIZ", "DEX", "APP", "INT", "POW", "EDU")


def read_attribute(attrs: Mapping[str, Any] | None, key: str, default: Any = None) -> Any:
    """Read an investigator attribute with exact, upper/lower, then casefold fallback."""
    if not isinstance(attrs, Mapping):
        return default
    if key in attrs:
        return attrs[key]
    upper = key.upper()
    if upper in attrs:
        return attrs[upper]
    lower = key.lower()
    if lower in attrs:
        return attrs[lower]
    folded = key.casefold()
    for raw_k, raw_v in attrs.items():
        if isinstance(raw_k, str) and raw_k.casefold() == folded:
            return raw_v
    return default

# Canonical non-copyrighted archetype catalog (keys are locale-independent IDs).
OCCUPATIONS: dict[str, dict[str, Any]] = {
    "investigator": {
        "id": "investigator",
        "formula": "edu2_dex_or_str2",
        "credit_rating": (9, 30),
        "skills": ("art_craft_photography", "disguise", "law", "library_use", "listen", "psychology", "spot_hidden"),
        "contact_domains": ("police", "local_press", "underworld"),
    },
    "journalist": {
        "id": "journalist",
        "formula": "edu4",
        "credit_rating": (9, 30),
        "skills": ("art_craft_photography", "history", "library_use", "own_language", "persuade", "psychology", "spot_hidden"),
        "contact_domains": ("press", "city_hall", "archives"),
    },
    "doctor": {
        "id": "doctor",
        "formula": "edu4",
        "credit_rating": (30, 80),
        "skills": ("first_aid", "medicine", "other_language", "psychology", "science_biology", "science_pharmacy"),
        "contact_domains": ("hospitals", "coroner", "medical_society"),
    },
    "professor": {
        "id": "professor",
        "formula": "edu4",
        "credit_rating": (20, 70),
        "skills": ("library_use", "other_language", "own_language", "psychology", "history", "science_general"),
        "contact_domains": ("university", "archives", "museums"),
    },
    "antiquarian": {
        "id": "antiquarian",
        "formula": "edu4",
        "credit_rating": (30, 70),
        "skills": ("appraise", "art_craft", "history", "library_use", "other_language", "spot_hidden"),
        "contact_domains": ("museums", "collectors", "auction_houses"),
    },
    "police_detective": {
        "id": "police_detective",
        "formula": "edu2_dex_or_str2",
        "credit_rating": (20, 50),
        "skills": ("art_craft_acting", "disguise", "firearms_handgun", "law", "listen", "psychology", "spot_hidden"),
        "contact_domains": ("police", "courts", "coroner"),
    },
    "engineer": {
        "id": "engineer",
        "formula": "edu4",
        "credit_rating": (30, 60),
        "skills": ("art_craft_technical", "electrical_repair", "library_use", "mechanical_repair", "operate_heavy_machinery", "science_physics"),
        "contact_domains": ("docks", "industry", "municipal_works"),
    },
    "sailor": {
        "id": "sailor",
        "formula": "edu2_dex_or_str2",
        "credit_rating": (10, 40),
        "skills": ("climb", "fighting_brawl", "first_aid", "mechanical_repair", "navigate", "pilot_boat", "spot_hidden", "swim"),
        "contact_domains": ("docks", "harbor_master", "shipping"),
    },
    "attorney": {
        "id": "attorney",
        "formula": "edu4",
        "credit_rating": (30, 80),
        "skills": ("accounting", "law", "library_use", "charm", "intimidate", "persuade", "psychology"),
        "contact_domains": ("courts", "police", "finance"),
    },
    "clergy": {
        "id": "clergy",
        "formula": "edu4",
        "credit_rating": (9, 60),
        "skills": ("accounting", "history", "library_use", "listen", "other_language", "persuade", "psychology"),
        "contact_domains": ("parish", "charities", "local_elders"),
    },
}

DEFAULT_SKILL_BASES: dict[str, int] = {
    "accounting": 5,
    "appraise": 5,
    "art_craft": 5,
    "art_craft_acting": 5,
    "art_craft_photography": 5,
    "art_craft_technical": 5,
    "charm": 15,
    "climb": 20,
    "credit_rating": 0,
    "cthulhu_mythos": 0,
    "disguise": 5,
    "drive_auto": 20,
    "electrical_repair": 10,
    "fast_talk": 5,
    "fighting_brawl": 25,
    "firearms_handgun": 20,
    "firearms_rifle": 25,
    "first_aid": 30,
    "history": 5,
    "intimidate": 15,
    "law": 5,
    "library_use": 20,
    "listen": 20,
    "locksmith": 1,
    "mechanical_repair": 10,
    "medicine": 1,
    "navigate": 10,
    "occult": 5,
    "operate_heavy_machinery": 1,
    "other_language": 1,
    "persuade": 10,
    "pilot_boat": 1,
    "psychology": 10,
    "science_biology": 1,
    "science_general": 1,
    "science_pharmacy": 1,
    "science_physics": 1,
    "sleight_of_hand": 10,
    "spot_hidden": 25,
    "stealth": 20,
    "swim": 20,
    "track": 10,
}

AGE_BRACKETS: tuple[dict[str, Any], ...] = (
    {"min": 15, "max": 19, "edu_delta": -5, "edu_checks": 0, "physical_penalty": 5, "physical_attrs": ("STR", "SIZ"), "app_penalty": 0, "mov_penalty": 0, "luck_roll_twice": True},
    {"min": 20, "max": 39, "edu_delta": 0, "edu_checks": 1, "physical_penalty": 0, "physical_attrs": (), "app_penalty": 0, "mov_penalty": 0, "luck_roll_twice": False},
    {"min": 40, "max": 49, "edu_delta": 0, "edu_checks": 2, "physical_penalty": 5, "physical_attrs": ("STR", "CON", "DEX"), "app_penalty": 5, "mov_penalty": 1, "luck_roll_twice": False},
    {"min": 50, "max": 59, "edu_delta": 0, "edu_checks": 3, "physical_penalty": 10, "physical_attrs": ("STR", "CON", "DEX"), "app_penalty": 10, "mov_penalty": 2, "luck_roll_twice": False},
    {"min": 60, "max": 69, "edu_delta": 0, "edu_checks": 4, "physical_penalty": 20, "physical_attrs": ("STR", "CON", "DEX"), "app_penalty": 15, "mov_penalty": 3, "luck_roll_twice": False},
    {"min": 70, "max": 79, "edu_delta": 0, "edu_checks": 4, "physical_penalty": 40, "physical_attrs": ("STR", "CON", "DEX"), "app_penalty": 20, "mov_penalty": 4, "luck_roll_twice": False},
    {"min": 80, "max": 89, "edu_delta": 0, "edu_checks": 4, "physical_penalty": 80, "physical_attrs": ("STR", "CON", "DEX"), "app_penalty": 25, "mov_penalty": 5, "luck_roll_twice": False},
)


def age_bracket_for(age: int) -> dict[str, Any]:
    for bracket in AGE_BRACKETS:
        if bracket["min"] <= age <= bracket["max"]:
            return dict(bracket)
    raise ValueError(f"age must be between 15 and 89, got {age}")


def damage_bonus_and_build(strength: int, size: int) -> tuple[str, int]:
    total = int(strength) + int(size)
    if total <= 64:
        return "-2", -2
    if total <= 84:
        return "-1", -1
    if total <= 124:
        return "0", 0
    if total <= 164:
        return "+1d4", 1
    if total <= 204:
        return "+1d6", 2
    extra = (total - 205) // 80
    return f"+{2 + extra}d6", 3 + extra


def compute_mov(strength: int, dex: int, size: int, age: int = 25) -> int:
    if dex < size and strength < size:
        base = 7
    elif dex > size and strength > size:
        base = 9
    else:
        base = 8
    bracket = age_bracket_for(max(15, min(89, int(age))))
    return max(1, base - int(bracket["mov_penalty"]))


def living_standard_for_credit_rating(cr: int) -> str:
    val = int(cr)
    if val <= 0:
        return "penniless"
    if val <= 9:
        return "poor"
    if val <= 49:
        return "average"
    if val <= 89:
        return "wealthy"
    if val <= 98:
        return "rich"
    return "super_rich"


def occupation_skill_points(occupation_id: str, attrs: Mapping[str, Any]) -> int:
    occ = OCCUPATIONS.get(str(occupation_id or "").strip().casefold())
    if occ is None:
        raise ValueError(f"unknown occupation: {occupation_id!r}")
    edu = int(read_attribute(attrs, "EDU", 0) or 0)
    formula = occ["formula"]
    if formula == "edu4":
        return edu * 4
    if formula == "edu2_dex_or_str2":
        return edu * 2 + max(int(read_attribute(attrs, "DEX", 0) or 0), int(read_attribute(attrs, "STR", 0) or 0)) * 2
    if formula == "edu2_app2":
        return edu * 2 + int(read_attribute(attrs, "APP", 0) or 0) * 2
    return edu * 4


def personal_interest_points(attrs: Mapping[str, Any]) -> int:
    return max(0, int(read_attribute(attrs, "INT", 0) or 0) * 2)


def apply_age_modifiers(
    attrs: Mapping[str, int],
    *,
    age: int,
    physical_deductions: Mapping[str, int] | None = None,
    edu_improvement_rolls: list[tuple[int, int]] | None = None,
    d100_fn: Callable[[], int] | None = None,
    d10_fn: Callable[[], int] | None = None,
) -> dict[str, Any]:
    """Deterministically apply CoC 7e age adjustments and return modified stats + audit log."""
    bracket = age_bracket_for(int(age))
    out = {k: int(read_attribute(attrs, k, 0) or 0) for k in CORE_ATTRIBUTES}
    audit: list[dict[str, Any]] = []

    if bracket["edu_delta"]:
        before = out["EDU"]
        out["EDU"] = max(15, out["EDU"] + int(bracket["edu_delta"]))
        audit.append({"kind": "edu_age_delta", "before": before, "after": out["EDU"]})

    if bracket["app_penalty"]:
        before = out["APP"]
        out["APP"] = max(1, out["APP"] - int(bracket["app_penalty"]))
        audit.append({"kind": "app_age_penalty", "before": before, "after": out["APP"]})

    req_pen = int(bracket["physical_penalty"])
    if req_pen > 0:
        allowed_attrs = tuple(bracket["physical_attrs"])
        ded = dict(physical_deductions or {})
        if not ded:
            # Deterministic default split across allowed attributes if caller did not specify split.
            remaining = req_pen
            for idx, attr in enumerate(allowed_attrs):
                share = remaining if idx == len(allowed_attrs) - 1 else remaining // (len(allowed_attrs) - idx)
                ded[attr] = share
                remaining -= share
        total_ded = sum(int(v) for v in ded.values())
        if total_ded != req_pen:
            raise ValueError(f"age {age} requires exactly {req_pen} physical penalty points, got {total_ded}")
        for attr, val in ded.items():
            if attr not in allowed_attrs or int(val) < 0:
                raise ValueError(f"invalid physical deduction {attr}={val} for age {age}")
            before = out[attr]
            out[attr] = max(1, before - int(val))
            audit.append({"kind": "physical_penalty", "attr": attr, "deducted": int(val), "before": before, "after": out[attr]})

    checks_count = int(bracket["edu_checks"])
    provided_rolls = list(edu_improvement_rolls or [])
    for idx in range(checks_count):
        if idx < len(provided_rolls):
            check_roll, gain_roll = int(provided_rolls[idx][0]), int(provided_rolls[idx][1])
        elif d100_fn is not None and d10_fn is not None:
            check_roll, gain_roll = int(d100_fn()), int(d10_fn())
        else:
            break
        before = out["EDU"]
        improved = check_roll > before
        if improved:
            out["EDU"] = min(99, before + max(1, min(10, gain_roll)))
        audit.append({
            "kind": "edu_improvement_check",
            "index": idx + 1,
            "check_roll": check_roll,
            "gain_roll": gain_roll if improved else 0,
            "improved": improved,
            "before": before,
            "after": out["EDU"],
        })

    return {"attributes": out, "bracket": bracket, "audit": audit}


def _allocated_values(draft: Mapping[str, Any], attrs: Mapping[str, Any]) -> dict[str, int]:
    """One canonical total for both draft validation and materialization."""
    bases = {**DEFAULT_SKILL_BASES, "dodge": int(read_attribute(attrs, "DEX", 0)) // 2,
             "own_language": int(read_attribute(attrs, "EDU", 0))}
    totals: dict[str, int] = {}
    for field in ("occupation_allocations", "personal_allocations"):
        allocations = draft.get(field, {})
        if not isinstance(allocations, Mapping):
            raise ValueError("invalid_allocation")
        for raw, amount in allocations.items():
            key = str(raw).strip().casefold()
            if not key or type(amount) is not int or amount < 0:
                raise ValueError("invalid_allocation")
            if not amount:
                continue
            if key not in bases:
                raise ValueError(f"unknown_skill:{key}")
            totals[key] = totals.get(key, bases[key]) + amount
            if totals[key] > 99:
                raise ValueError(f"skill_limit_exceeded:{key}")
    return totals


def derive_investigator(draft: Mapping[str, Any], *, legacy: bool = False) -> dict[str, Any]:
    """Compute canonical CoC 7e derived stats onto a copy of ``draft``."""
    out = deepcopy(dict(draft))
    attrs = out.get("attributes") if isinstance(out.get("attributes"), Mapping) else {}
    strength = int(read_attribute(attrs, "STR", 50) or 50)
    con = int(read_attribute(attrs, "CON", 50) or 50)
    siz = int(read_attribute(attrs, "SIZ", 50) or 50)
    dex = int(read_attribute(attrs, "DEX", 50) or 50)
    pow_val = int(read_attribute(attrs, "POW", 50) or 50)
    edu = int(read_attribute(attrs, "EDU", 50) or 50)
    age = int(out.get("age", 25) or 25)
    age_clamped = max(15, min(89, age))

    if not legacy and ("occupation_allocations" in out or "personal_allocations" in out):
        totals = _allocated_values(out, attrs)
        rows = out.setdefault("skills", [])
        indexed = {str(row.get("key") or row.get("id") or "").strip().casefold(): row for row in rows}
        for key, value in totals.items():
            if key in indexed:
                indexed[key]["value"] = value
            else:
                rows.append({"key": key, "value": value})

    max_hp = max(1, (con + siz) // 10)
    max_mp = max(1, pow_val // 5)
    mythos = _read_skill_value(out, "cthulhu_mythos", 0)
    max_san = max(0, 99 - mythos)
    start_san = min(max_san, int(out.get("sanity", pow_val) if out.get("sanity") is not None else pow_val))
    db, build = damage_bonus_and_build(strength, siz)
    mov = compute_mov(strength, dex, siz, age_clamped)
    dodge_base = dex // 2
    own_lang_base = edu
    cr = _read_skill_value(out, "credit_rating", int(out.get("credit_rating", 0) or 0))

    out["max_hp"] = max_hp
    out["hp"] = min(max_hp, int(out.get("hp", max_hp) if out.get("hp") is not None else max_hp))
    out["max_mp"] = max_mp
    out["mp"] = min(max_mp, int(out.get("mp", max_mp) if out.get("mp") is not None else max_mp))
    out["max_sanity"] = max_san
    out["sanity"] = start_san
    out["derived"] = {
        "max_hp": max_hp,
        "major_wound_threshold": max_hp // 2,
        "max_mp": max_mp,
        "max_sanity": max_san,
        "damage_bonus": db,
        "build": build,
        "mov": mov,
        "dodge_base": dodge_base,
        "own_language_base": own_lang_base,
        "credit_rating": cr,
        "living_standard": living_standard_for_credit_rating(cr),
        "personal_interest_points": personal_interest_points(attrs),
    }
    occ_id = str(out.get("occupation_id") or "").strip().casefold()
    if occ_id in OCCUPATIONS:
        out["derived"]["occupation_skill_points"] = occupation_skill_points(occ_id, attrs)
        out["derived"]["credit_rating_range"] = list(OCCUPATIONS[occ_id]["credit_rating"])
    return out


def _read_skill_value(sheet: Mapping[str, Any], skill_key: str, default: int = 0) -> int:
    target = skill_key.casefold()
    for row in sheet.get("skills") or ():
        if isinstance(row, Mapping):
            key = str(row.get("key") or row.get("id") or "").strip().casefold()
            if key == target:
                try:
                    return int(row.get("value", default))
                except (TypeError, ValueError):
                    return default
    return default


def validate_investigator(draft: Mapping[str, Any]) -> list[str]:
    """Validate a formal CoC 7e investigator draft and return error codes/messages."""
    errors: list[str] = []
    attrs = draft.get("attributes")
    if not isinstance(attrs, Mapping):
        return ["missing_attributes"]

    for attr in CORE_ATTRIBUTES:
        val = read_attribute(attrs, attr)
        if not isinstance(val, int) or isinstance(val, bool) or not 1 <= val <= 99:
            errors.append(f"invalid_attribute:{attr}")

    age = draft.get("age", 25)
    if not isinstance(age, int) or isinstance(age, bool) or not 15 <= age <= 89:
        errors.append("invalid_age")

    luck = draft.get("luck")
    if luck is not None and (not isinstance(luck, int) or isinstance(luck, bool) or not 0 <= luck <= 99):
        errors.append("invalid_luck")

    occ_id = str(draft.get("occupation_id") or "").strip().casefold()
    valid_attrs = all(
        isinstance(read_attribute(attrs, a), int)
        and not isinstance(read_attribute(attrs, a), bool)
        and 1 <= read_attribute(attrs, a) <= 99
        for a in CORE_ATTRIBUTES
    )
    totals: dict[str, int] = {}
    if valid_attrs:
        try:
            totals = _allocated_values(draft, attrs)
        except ValueError as exc:
            errors.append(str(exc))
    if not occ_id:
        errors.append("missing_occupation")
    if not isinstance(draft.get("skills", []), list):
        return [*errors, "invalid_skills"]
    pers_alloc = draft.get("personal_allocations")
    if isinstance(pers_alloc, Mapping):
        if any((not isinstance(v, int) or isinstance(v, bool) or v < 0) for v in pers_alloc.values()):
            errors.append("invalid_personal_allocation")
        else:
            for sk, pts in pers_alloc.items():
                if str(sk).strip().casefold() == "cthulhu_mythos" and pts > 0:
                    errors.append("mythos_allocation_forbidden")
            if valid_attrs:
                pers_budget = personal_interest_points(attrs)
                spent_pers = sum(int(v) for v in pers_alloc.values())
                if spent_pers > pers_budget:
                    errors.append(f"personal_points_exceeded:{spent_pers}>{pers_budget}")

    if occ_id:
        occ = OCCUPATIONS.get(occ_id)
        if occ is None:
            errors.append(f"unknown_occupation:{occ_id}")
        else:
            raw_cr = draft.get("credit_rating", -1)
            fallback_cr = raw_cr if (isinstance(raw_cr, int) and not isinstance(raw_cr, bool)) else -1
            cr = _read_skill_value(draft, "credit_rating", totals.get("credit_rating", fallback_cr))
            if fallback_cr >= 0 and fallback_cr != cr:
                errors.append("credit_rating_mismatch")
            if cr != totals.get("credit_rating", 0):
                errors.append("credit_rating_allocation_mismatch")
            lo, hi = occ["credit_rating"]
            if not lo <= cr <= hi:
                errors.append(f"credit_rating_out_of_range:{cr}:{lo}-{hi}")
            occ_alloc = draft.get("occupation_allocations")
            if isinstance(occ_alloc, Mapping):
                allowed_occ_skills = set(occ["skills"]) | {"credit_rating"}
                if any((not isinstance(v, int) or isinstance(v, bool) or v < 0) for v in occ_alloc.values()):
                    errors.append("invalid_occupation_allocation")
                else:
                    for sk, pts in occ_alloc.items():
                        ck = str(sk).strip().casefold()
                        if ck == "cthulhu_mythos" and pts > 0:
                            errors.append("mythos_allocation_forbidden")
                        elif pts > 0 and ck not in allowed_occ_skills:
                            errors.append(f"non_occupation_skill_allocated:{ck}")
                    if valid_attrs:
                        occ_budget = occupation_skill_points(occ_id, attrs)
                        spent_occ = sum(int(v) for v in occ_alloc.values())
                        if spent_occ > occ_budget:
                            errors.append(f"occupation_points_exceeded:{spent_occ}>{occ_budget}")

    seen: set[str] = set()
    for row in draft.get("skills") or ():
        if not isinstance(row, Mapping):
            errors.append("invalid_skill")
            continue
        canonical = str(row.get("key") or row.get("id") or "").strip().casefold()
        if not canonical or canonical in seen:
            errors.append("missing_or_duplicate_skill")
        seen.add(canonical)
        if valid_attrs:
            base = {
                "dodge": int(read_attribute(attrs, "DEX", 0)) // 2,
                "own_language": int(read_attribute(attrs, "EDU", 0)),
            }.get(canonical, DEFAULT_SKILL_BASES.get(canonical))
            if base is None or row.get("value") != totals.get(canonical, base):
                errors.append(f"skill_allocation_mismatch:{canonical}")
        val = row.get("value")
        key = str(row.get("key") or row.get("id") or row.get("name") or "")
        if not isinstance(val, int) or isinstance(val, bool) or not 0 <= val <= 99:
            errors.append(f"invalid_skill_value:{key}")

    return errors


def builder_options() -> dict[str, Any]:
    """Return declarative CoC 7e character builder metadata (no hardcoded UI prose)."""
    return {
        "core_attributes": list(CORE_ATTRIBUTES),
        "age_brackets": [dict(b) for b in AGE_BRACKETS],
        "occupations": [deepcopy(occ) for occ in OCCUPATIONS.values()],
        "default_skill_bases": dict(DEFAULT_SKILL_BASES),
    }


def diff_and_import_legacy_character(legacy_sheet: Mapping[str, Any]) -> dict[str, Any]:
    """Inspect a legacy/freeform investigator sheet and create a non-destructive 7e copy.

    Per 02-Roadmap.md §8: never guess unknown occupational point allocations,
    daily SAN loss, or historical skill growth. Surface every gap explicitly.
    """
    source = deepcopy(dict(legacy_sheet))
    diffs: list[dict[str, Any]] = []
    unknown_fields: list[str] = []

    raw_attrs = source.get("attributes") if isinstance(source.get("attributes"), Mapping) else {}
    normalized_attrs: dict[str, int] = {}
    for attr in CORE_ATTRIBUTES:
        raw_val = read_attribute(raw_attrs, attr)
        if isinstance(raw_val, int) and not isinstance(raw_val, bool) and 1 <= raw_val <= 99:
            normalized_attrs[attr] = raw_val
        else:
            unknown_fields.append(f"attributes.{attr}")
            normalized_attrs[attr] = 50
            diffs.append({"field": f"attributes.{attr}", "before": raw_val, "after": 50, "reason": "defaulted_missing_core_attribute"})

    if not str(source.get("occupation_id") or "").strip():
        unknown_fields.append("occupation_id")
    if "occupation_allocations" not in source:
        unknown_fields.append("occupation_allocations")
    if "daily_san_loss" not in source:
        unknown_fields.append("daily_san_loss")
    if "growth_history" not in source:
        unknown_fields.append("growth_history")

    copied = deepcopy(source)
    copied["attributes"] = normalized_attrs
    copied["imported_from_legacy"] = True
    derived = derive_investigator(copied, legacy=True)

    for stat in ("max_hp", "max_mp", "max_sanity"):
        if source.get(stat) != derived.get(stat):
            diffs.append({"field": stat, "before": source.get(stat), "after": derived.get(stat), "reason": "coc7_derived_formula"})

    return {
        "ok": True,
        "imported_sheet": derived,
        "diffs": diffs,
        "unknown_fields": unknown_fields,
        "validation_errors": validate_investigator(derived),
    }
