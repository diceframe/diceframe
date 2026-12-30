"""Long-rest settlement of condition-borne afflictions (S0-MM20).

Monster disease text ("While Poisoned, the target's Hit Point maximum doesn't
return to normal when finishing a Long Rest, and it repeats the save every 24
hours") rides on the applied condition as ``meta.affliction`` (validated by
:mod:`..combat.afflictions`).  Combat never ticks it: the save is a Long Rest
event, so this module is the one consumer.

The resting engine works on the canonical character directly, not through a
reducer; every change is reported as its own event so the sheet and the log
agree.  ``max_hp`` is the current ceiling while it is drained; the total
amount drained away is kept in the legacy ``resources.max_hp_reduction`` slot
(which the old long-rest code reset to zero without ever reading it).  A Long
Rest returns that debt only when no remaining condition asks to block it.
"""

from __future__ import annotations

from typing import Any

from src.engine.dice_rng import server_rng

from ..combat.afflictions import parse_affliction_dice
from ..combat.revive_penalty import penalized_total
from ..items.worn import worn_projection_fields, worn_save_bonus

AFFLICTION_SAVE_EVENT = "affliction_save"
AFFLICTION_ENDED_EVENT = "affliction_ended"
MAX_HP_REDUCED_EVENT = "max_hp_reduced"
RESTORE_MAX_HP_EVENT = "restore_max_hp"


def _condition_meta(character: dict[str, Any]) -> dict[str, Any]:
    conditions = character.get("conditions")
    return conditions if isinstance(conditions, dict) else {}


def _saving_throw_modifier(character: dict[str, Any], ability: str) -> int:
    derived = character.get("derived")
    saves = derived.get("saving_throws") if isinstance(derived, dict) else None
    if isinstance(saves, dict):
        value = saves.get(ability)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    abilities = character.get("abilities")
    score = abilities.get(ability) if isinstance(abilities, dict) else None
    if isinstance(score, int) and not isinstance(score, bool):
        return (score - 10) // 2
    return 0


def _roll_drain(dice: str, rng: Any) -> tuple[list[int], int]:
    parsed = parse_affliction_dice(dice)
    if parsed is None:
        return [], 0
    count, sides = parsed
    rolls = [int(rng.randint(1, sides)) for _ in range(count)]
    return rolls, sum(rolls)


def _worn_save_bonus(character: dict[str, Any], bundle: Any) -> int:
    if bundle is not None:
        return worn_save_bonus({"worn": worn_projection_fields(character, bundle)})
    return worn_save_bonus(character)


def resolve_long_rest_afflictions(
    character: dict[str, Any], rng: Any, *, bundle: Any = None,
) -> list[dict[str, Any]]:
    """Roll each affliction's save once and apply its failure drain."""

    conditions = _condition_meta(character)
    if not conditions:
        return []
    resources = character.setdefault("resources", {})
    item_bonus = _worn_save_bonus(character, bundle)
    events: list[dict[str, Any]] = []
    for code in sorted(list(conditions)):
        meta = conditions.get(code)
        if not isinstance(meta, dict):
            continue
        affliction = meta.get("affliction")
        if not isinstance(affliction, dict):
            continue
        save = affliction.get("save")
        if not isinstance(save, dict):
            continue
        ability = str(save.get("ability") or "")
        dc = int(save.get("dc") or 0)
        modifier = _saving_throw_modifier(character, ability)
        roll = int(rng.randint(1, 20))
        total = roll + modifier + item_bonus
        total, revive_penalty = penalized_total(character, total)
        success = total >= dc
        save_event = {
            "type": AFFLICTION_SAVE_EVENT,
            "condition": code,
            "ability": ability,
            "dc": dc,
            "roll": roll,
            "modifier": modifier,
            "total": total,
            "success": success,
        }
        if item_bonus:
            save_event["item_bonus"] = item_bonus
        if revive_penalty:
            save_event["revive_penalty"] = revive_penalty
        events.append(save_event)
        if success:
            if affliction.get("on_success") == "remove_condition":
                conditions.pop(code, None)
                events.append({
                    "type": AFFLICTION_ENDED_EVENT,
                    "condition": code,
                    "reason": "save_success",
                })
            continue
        rolls, amount = _roll_drain(
            str(affliction.get("hp_max_drain") or ""), rng,
        )
        if amount <= 0:
            continue
        before = int(resources.get("max_hp", 0) or 0)
        after = max(1, before - amount)
        lost = before - after
        resources["max_hp"] = after
        resources["max_hp_reduction"] = (
            int(resources.get("max_hp_reduction", 0) or 0) + lost
        )
        hp_before = int(resources.get("hp", 0) or 0)
        if hp_before > after:
            resources["hp"] = after
        events.append({
            "type": MAX_HP_REDUCED_EVENT,
            "condition": code,
            "before": before,
            "after": after,
            "rolls": rolls,
            "amount": lost,
            "hp_after": min(hp_before, after),
        })
    return events


def blocks_max_hp_recovery(character: dict[str, Any]) -> bool:
    for meta in _condition_meta(character).values():
        if not isinstance(meta, dict):
            continue
        affliction = meta.get("affliction")
        if isinstance(affliction, dict) and affliction.get("blocks_max_hp_recovery") is True:
            return True
    return False


def restore_max_hp_on_long_rest(character: dict[str, Any]) -> list[dict[str, Any]]:
    """Return drained Hit Point maximum once no condition blocks recovery."""

    if blocks_max_hp_recovery(character):
        return []
    resources = character.setdefault("resources", {})
    penalty = int(resources.get("max_hp_reduction", 0) or 0)
    if penalty <= 0:
        if "max_hp_reduction" in resources:
            resources["max_hp_reduction"] = 0
        return []
    before = int(resources.get("max_hp", 0) or 0)
    after = before + penalty
    resources["max_hp"] = after
    resources["max_hp_reduction"] = 0
    return [{
        "type": RESTORE_MAX_HP_EVENT,
        "before": before,
        "after": after,
    }]


def apply_long_rest_afflictions(
    character: dict[str, Any], *, rng: Any = None, bundle: Any = None,
) -> list[dict[str, Any]]:
    """Resolve every affliction save, then return any unblocked max-HP debt."""

    source = rng if rng is not None else server_rng()
    events = resolve_long_rest_afflictions(character, source, bundle=bundle)
    events.extend(restore_max_hp_on_long_rest(character))
    return events


__all__ = [
    "AFFLICTION_ENDED_EVENT",
    "AFFLICTION_SAVE_EVENT",
    "MAX_HP_REDUCED_EVENT",
    "RESTORE_MAX_HP_EVENT",
    "apply_long_rest_afflictions",
    "blocks_max_hp_recovery",
    "resolve_long_rest_afflictions",
    "restore_max_hp_on_long_rest",
]
