"""Settlement for ``healing`` spells: dice, flat, full, condition removal and
the reaction stand-up rider (Heal and Power Word Heal).

Kept out of ``spell_resolution`` so the main dispatch stays inside its size
budget; this module is a leaf that reads the declaration and the target view
and emits the same ``resource.changed`` / ``condition.removed`` events the
dice-only branch always emitted.
"""

from __future__ import annotations

import re
from typing import Any

from .action_adapter import (
    heal_ability_modifier_node,
    maximize_dice_nodes,
    roll_damage_node,
    spell_formula_node,
)
from .effect_items import render_effect
from .healing_declarations import FULL_HEALING

_FLAT_HEALING_RE = re.compile(r"^[1-9]\d*$")
_PRONE = "prone"
_STAND_REASON = "power_word_heal"


def healing_spell_events(
    engine: Any, *, combat: dict[str, Any], actor: dict[str, Any],
    actor_id: str, target_id: str, target: dict[str, Any],
    effect: dict[str, Any], effect_items: list[dict[str, Any]],
    spell: dict[str, Any], slot_level: int, rng: Any,
) -> tuple[list[dict[str, Any]], bool]:
    """Settle one healing spell against one target.

    Returns the events and whether Hit Points were actually restored (the
    caller uses the second value for the healing riders).  ``cannot_regain_hp``
    only blocks the Hit Point change: the condition-ending sentence still
    applies, which is why removal lives after the blocked check.
    """

    formula = str(effect["healing"])
    events: list[dict[str, Any]] = []
    maximized = False
    rolls: list[int] = []
    if formula == FULL_HEALING:
        maximum = int(target.get("max_hp", 0) or 0)
        current = int(target.get("hp", 0) or 0)
        amount = max(0, maximum - current) if maximum > 0 else 0
    else:
        uses_dice = _FLAT_HEALING_RE.fullmatch(formula) is None
        if uses_dice:
            node = spell_formula_node(
                formula, effect.get("upcast_healing"), spell, slot_level, actor,
            )
        else:
            node = {"op": "constant", "value": int(formula)}
            levels = int(slot_level) - int(spell["level"])
            per_level = int(effect.get("upcast_flat", 0) or 0)
            if per_level and levels > 0:
                node = {"op": "add", "args": [
                    node, {"op": "constant", "value": per_level * levels},
                ]}
        if effect.get("add_spell_ability"):
            node = heal_ability_modifier_node(node, actor)
        if uses_dice:
            # Owner-scoped on purpose: the short id alone would let any future
            # class that declares a same-named feature turn this heal into a
            # maximized one.
            maximized = bool(engine.features.has_feature(
                engine._feature_character(actor),
                "supreme_healing",
                owner="subclass:life_domain",
            ))
        if maximized:
            node = maximize_dice_nodes(node)
        amount, rolls = roll_damage_node(node, rng)
        amount = max(1, amount)
    # 颤栗之触：目标在施法者回合结束前无法恢复生命值。
    conditions = target.get("conditions") or {}
    blocked = "cannot_regain_hp" in conditions
    delta = 0 if blocked else amount
    events.append({
        "type": "resource.changed", "resource": "hp", "target_id": target_id,
        "delta": delta, "amount": delta,
        "healing": True, "rolls": rolls,
        **({"maximized": True} if maximized else {}),
        **({"blocked_by": "cannot_regain_hp"} if blocked else {}),
    })
    for item in effect_items:
        if "remove_condition" not in item:
            continue
        events.extend(render_effect(
            item, target_id=target_id, source_actor_id=actor_id,
            present_conditions=conditions,
        ))
    if effect.get("prone_reaction_stand") and _PRONE in conditions:
        events.extend(_prone_reaction_stand_events(
            engine, combat=combat, target_id=target_id, target=target,
            effect=effect, blocked=blocked, delta=delta,
        ))
    return events, (not blocked and amount > 0)


def _prone_reaction_stand_events(
    engine: Any, *, combat: dict[str, Any], target_id: str,
    target: dict[str, Any], effect: dict[str, Any],
    blocked: bool, delta: int,
) -> list[dict[str, Any]]:
    """Let a healed prone target spend its Reaction to stand up.

    Eligibility is judged on the state *after* the heal and the ended
    conditions: a paralyzed or stunned creature that Power Word Heal just
    freed is not still incapacitated for this check.  The engine's reaction
    predicate is reused unchanged so HP, reaction budget, ``dead`` /
    ``reaction_blocked`` and the flag-only stop list stay one rule.
    """

    removed = {str(code) for code in effect.get("removes_conditions") or ()}
    conditions = target.get("conditions") or {}
    after = {
        key: value for key, value in conditions.items() if str(key) not in removed
    }
    if not blocked and delta > 0:
        # The HP reducer clears these when positive healing lands.
        after.pop("unconscious", None)
        after.pop("stable", None)
    maximum = int(target.get("max_hp", 0) or 0)
    hp_after = int(target.get("hp", 0) or 0) + int(delta)
    if maximum > 0:
        hp_after = min(maximum, hp_after)
    if not engine._reaction_eligible(combat, {
        "actor_id": target_id, "hp": hp_after, "conditions": after,
    }):
        return []
    return [
        {"type": "dnd2024.reaction.spent", "actor_id": target_id},
        {
            "type": "condition.removed", "target_id": target_id,
            "condition": _PRONE, "reason": _STAND_REASON,
        },
    ]
