"""Ability and skill checks the table asked for, with Advantage sources.

The GM names the check (skill or ability), the DC, and -- optionally -- why
the roll has Advantage or Disadvantage.  Sources are labels, not numbers: the
two lists cancel before any die is rolled (the same ``mode_from_sources`` as
every other d20 test), and both lists stay on the result so the table can see
why the roll came out the way it did.  A passive check rolls nothing: the
total is 10 + the derived modifier, compared with the DC like any other check.

This module is the single settlement for ``manual_rolls`` and the runtime;
neither re-derives the modifier or the cancellation.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .character.primitives import ABILITY_IDS, ability_modifier
from .combat.check_modes import check_disadvantage_sources, mode_from_sources
from .combat.revive_penalty import revive_penalty_of

MAX_SOURCE_LABELS = 8
MAX_SOURCE_LENGTH = 200


def _labels(raw: Any, name: str) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, (str, bytes)) or not isinstance(raw, (list, tuple)):
        raise ValueError(f"{name} must be a list of labels")
    if len(raw) > MAX_SOURCE_LABELS:
        raise ValueError(f"{name} accepts at most {MAX_SOURCE_LABELS} labels")
    labels: list[str] = []
    for item in raw:
        if (
            not isinstance(item, str)
            or not item.strip()
            or len(item.strip()) > MAX_SOURCE_LENGTH
        ):
            raise ValueError(
                f"{name} entries must be 1 to {MAX_SOURCE_LENGTH} characters"
            )
        labels.append(item.strip())
    return labels


def check_modifier(canonical: Mapping[str, Any], check: Mapping[str, Any]) -> int:
    """The modifier a check uses: derived skill value, else ability modifier."""

    skill = str(check.get("skill") or "")
    ability = str(check.get("ability") or "")
    if skill:
        values = (canonical.get("proficiencies") or {}).get("skill_values") or {}
        if skill not in values:
            raise ValueError(f"unknown skill: {skill}")
        return int(values[skill])
    if ability not in ABILITY_IDS:
        raise ValueError("ability must be one of " + ", ".join(ABILITY_IDS))
    return ability_modifier(
        int((canonical.get("abilities") or {}).get(ability, 10) or 10)
    )


def _source_result(advantage: list[str], disadvantage: list[str]) -> dict[str, Any]:
    mode = mode_from_sources(
        [{"mode": "advantage"} for _ in advantage]
        + [{"mode": "disadvantage"} for _ in disadvantage]
    )
    return {
        "advantage_sources": advantage,
        "disadvantage_sources": disadvantage,
        "advantage_mode": mode,
        "cancelled": bool(advantage and disadvantage),
    }


def _worn_check_bonus(
    canonical: Mapping[str, Any], bundle: Any, *, skill: str = "",
) -> int:
    """Worn check bonus from canonical gear: flat, plus ``skill`` rows (0 if none)."""

    if bundle is None:
        return 0
    from .character.reconciliation import character_worn_effects

    equipment = canonical.get("equipment")
    item_refs = (
        list(equipment.get("item_refs") or [])
        if isinstance(equipment, Mapping) else []
    )
    forms = canonical.get("forms")
    active_form = forms.get("active") if isinstance(forms, Mapping) else None
    if isinstance(active_form, Mapping) and item_refs:
        from .forms import FormState, FormStateError, inactive_refs_for

        try:
            state = FormState.from_payload(dict(active_form))
        except FormStateError:
            return 0
        inactive = set(inactive_refs_for(state, item_refs))
        item_refs = [ref for ref in item_refs if str(ref) not in inactive]
    effects = character_worn_effects(canonical, item_refs, bundle)
    extra = effects.skill_bonus.get(skill, 0) if skill else 0
    return int(effects.ability_check_bonus) + int(extra)


def settle_ability_check(
    canonical: Mapping[str, Any], check: Mapping[str, Any], rng: Any,
    *,
    condition_effects: Mapping[str, Mapping[str, Any]] | None = None,
    bundle: Any = None,
) -> dict[str, Any]:
    """Settle one ability or skill check the table asked for.

    ``rng`` is already resolved by the caller (only the roll itself needs it).
    ``condition_effects`` is the combat catalog's condition table: active
    conditions that impose Disadvantage on this kind of check (Resurrection
    Tax) join the same cancellation as the GM's labels. ``bundle`` supplies
    worn-item declarations: ``canonical`` itself carries no ``worn`` projection,
    so the flat ability-check bonus is derived here from canonical equipment
    and attunement, applied to both rolled and passive checks without changing
    the base ``modifier`` field.
    """

    skill = str(check.get("skill") or "")
    ability = str(check.get("ability") or "")
    modifier = check_modifier(canonical, check)
    ability_check_bonus = _worn_check_bonus(canonical, bundle, skill=skill)
    dc = int(check["dc"])
    advantage = _labels(check.get("advantage_sources"), "advantage_sources")
    disadvantage = _labels(check.get("disadvantage_sources"), "disadvantage_sources")
    if condition_effects:
        surface = "skill_check" if skill else "ability_check"
        for condition_id in check_disadvantage_sources(
            dict(condition_effects), canonical.get("conditions") or {},
            surface=surface, ability=ability,
        ):
            if condition_id not in disadvantage:
                disadvantage.append(condition_id)
    has_sources = (
        "advantage_sources" in check
        or "disadvantage_sources" in check
        or bool(disadvantage)
    )
    if bool(check.get("passive")):
        total = 10 + modifier + ability_check_bonus
        result: dict[str, Any] = {
            "rolls": [], "passive": True, "modifier": modifier,
            "ability": ability, "skill": skill, "total": total, "dc": dc,
            "success": total >= dc,
        }
        if ability_check_bonus:
            result["ability_check_bonus"] = ability_check_bonus
        if has_sources:
            result.update(_source_result(advantage, disadvantage))
        return result
    source_row = _source_result(advantage, disadvantage) if has_sources else {}
    mode = source_row.get("advantage_mode", "")
    rolls = [int(rng.randint(1, 20))]
    if mode:
        rolls.append(int(rng.randint(1, 20)))
    natural = rolls[0]
    if mode == "advantage":
        natural = max(rolls)
    elif mode == "disadvantage":
        natural = min(rolls)
    penalty = revive_penalty_of(canonical)
    total = natural + modifier + ability_check_bonus - penalty
    result = {
        "rolls": rolls if mode else [natural],
        "natural": natural, "modifier": modifier,
        "ability": ability, "skill": skill, "total": total, "dc": dc,
        "success": total >= dc,
    }
    if ability_check_bonus:
        result["ability_check_bonus"] = ability_check_bonus
    if penalty:
        result["revive_penalty"] = penalty
    if has_sources:
        result["advantage_mode"] = mode
        result["advantage_sources"] = advantage
        result["disadvantage_sources"] = disadvantage
        result["cancelled"] = bool(advantage and disadvantage)
    return result
