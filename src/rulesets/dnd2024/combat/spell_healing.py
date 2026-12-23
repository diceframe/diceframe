"""Settlement for ``healing`` spells: dice, flat, full, condition removal and
the reaction stand-up rider (Heal and Power Word Heal).

Kept out of ``spell_resolution`` so the main dispatch stays inside its size
budget; this module is a leaf that reads the declaration and the target view
and emits the same ``resource.changed`` / ``condition.removed`` events the
dice-only branch always emitted.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any

from src.engine.player_control import is_ai_controlled
from .action_adapter import (
    heal_ability_modifier_node,
    maximize_dice_nodes,
    roll_damage_node,
    spell_formula_node,
)
from .effect_items import render_effect
from .healing_declarations import FULL_HEALING
from .primitives import CombatIntentError, actor_kind

_FLAT_HEALING_RE = re.compile(r"^[1-9]\d*$")
_PRONE = "prone"
_STAND_REASON = "power_word_heal"
POWER_WORD_HEAL_DECISION = "power_word_heal_stand"


def healing_spell_events(
    engine: Any, *, instance: Any, combat: dict[str, Any],
    actor: dict[str, Any], actor_id: str, target_id: str,
    target: dict[str, Any], effect: dict[str, Any],
    effect_items: list[dict[str, Any]], spell: dict[str, Any],
    slot_level: int, rng: Any, intent_id: str = "",
    remaining_target_ids: list[str] | None = None,
    heroic_blocked: bool = False,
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
        raw_amount = int(amount)
        amount = max(1, amount)
    # 颤栗之触：目标在施法者回合结束前无法恢复生命值。
    conditions = target.get("conditions") or {}
    blocked = "cannot_regain_hp" in conditions
    if (
        formula != FULL_HEALING and rolls and not maximized and not heroic_blocked
    ):
        window = engine._heroic_reroll_offer(
            instance,
            owner_actor_id=actor_id,
            rolls=rolls,
            die_sides=engine._heroic_node_dice_sides(node),
            roll_id=f"heal:{intent_id or target_id}:{target_id}",
            surface="spell_heal",
            settlement={
                "surface": "spell_heal",
                "target_id": target_id,
                "actor_id": actor_id,
                "raw_amount": raw_amount,
                "blocked": blocked,
                "maximized": maximized,
                "effect": deepcopy(effect),
                "effect_items": deepcopy(effect_items),
                "spell": deepcopy(spell),
                "slot_level": int(slot_level),
                "intent_id": intent_id,
                "remaining_target_ids": [
                    str(item) for item in (remaining_target_ids or [])
                ],
            },
            target_id=target_id,
        )
        if window is not None:
            return [{"type": "dnd2024.decision.pending", **window}], False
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
            engine, instance=instance, combat=combat, target_id=target_id,
            target=target, effect=effect, blocked=blocked, delta=delta,
            intent_id=intent_id,
        ))
    return events, (not blocked and amount > 0)


def _prone_reaction_stand_events(
    engine: Any, *, instance: Any, combat: dict[str, Any], target_id: str,
    target: dict[str, Any], effect: dict[str, Any],
    blocked: bool, delta: int, intent_id: str,
) -> list[dict[str, Any]]:
    """Let a healed prone target stand up by its own choice.

    Eligibility is judged on the state *after* the heal and the ended
    conditions: a paralyzed or stunned creature that Power Word Heal just
    freed is not still incapacitated for this check.  The engine's reaction
    predicate is reused unchanged so HP, reaction budget, ``dead`` /
    ``reaction_blocked`` and the flag-only stop list stay one rule.

    In combat this opens a pending decision on the target -- spending another
    character's Reaction is never automatic.  Out of combat there is no turn
    economy to spend, so the rider stands the target immediately while still
    honouring the remaining eligibility gates.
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
    combat_active = str(combat.get("status") or "") == "active"
    if not engine._reaction_eligible(combat, {
        "actor_id": target_id, "hp": hp_after, "conditions": after,
    }, require_budget=combat_active):
        return []
    if not combat_active:
        return [{
            "type": "condition.removed", "target_id": target_id,
            "condition": _PRONE, "reason": _STAND_REASON,
        }]
    return [_power_word_heal_decision_event(
        instance, combat, target_id=target_id, intent_id=intent_id,
    )]


def _power_word_heal_decision_event(
    instance: Any, combat: dict[str, Any], *, target_id: str, intent_id: str,
) -> dict[str, Any]:
    """The target's optional Reaction choice, assigned to its controller."""

    kind, raw_id = actor_kind(target_id)
    human = kind == "player" and not is_ai_controlled(instance, raw_id)
    assigned_to = raw_id if human else str(getattr(instance, "gm_uid", "") or "")
    token = intent_id or (
        f"{int(combat.get('round', 0) or 0)}:"
        f"{int(combat.get('turn_index', 0) or 0)}"
    )
    return {
        "type": "dnd2024.decision.pending",
        "decision_id": f"power-word-heal:{token}:{target_id}",
        "kind": POWER_WORD_HEAL_DECISION,
        "actor_id": target_id,
        "target_id": target_id,
        "assigned_to": assigned_to,
        "options": ["resolve", "decline"],
    }


def power_word_heal_decision_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    decision: dict[str, Any], option: str,
) -> list[dict[str, Any]]:
    """Resolve the prone stand-up decision; a stale window fails closed.

    The decision may have sat in the ledger while the table moved on (reaction
    already spent, condition gone, target gone).  Re-checking eligibility here
    means "resolve" can never spend a reaction that no longer exists.
    """

    events: list[dict[str, Any]] = [{
        "type": "dnd2024.decision.cleared",
        "decision_id": decision["decision_id"],
        "option": option,
    }]
    if option != "resolve":
        return events
    target_id = str(decision.get("actor_id") or "")
    try:
        target = engine._actor_view(instance, combat, target_id)
    except CombatIntentError:
        return events
    if _PRONE not in (target.get("conditions") or {}):
        return events
    if not engine._reaction_eligible(combat, target):
        return events
    events.append({
        "type": "dnd2024.reaction.spent", "actor_id": target_id,
    })
    events.append({
        "type": "condition.removed", "target_id": target_id,
        "condition": _PRONE, "reason": _STAND_REASON,
    })
    return events


def automatic_power_word_heal_intent(
    engine: Any, instance: Any, combat: dict[str, Any],
    decision: dict[str, Any], version: int,
) -> dict[str, Any] | None:
    """Server-owned seats decide for themselves; human seats never do."""

    target_id = str(decision.get("actor_id") or "")
    kind, raw_id = actor_kind(target_id)
    if kind == "player" and not is_ai_controlled(instance, raw_id):
        return None
    option = "decline"
    try:
        target = engine._actor_view(instance, combat, target_id)
    except CombatIntentError:
        target = None
    if (
        isinstance(target, dict)
        and _PRONE in (target.get("conditions") or {})
        and engine._reaction_eligible(combat, target)
    ):
        option = "resolve"
    return {
        "intent_id": (
            f"auto:power-word-heal:{version}:{decision.get('decision_id', '')}"
        ),
        "type": "decision.resolve",
        "expected_version": version,
        "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
        "decision_id": str(decision.get("decision_id") or ""),
        "option": option,
    }
