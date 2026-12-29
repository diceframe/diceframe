"""Action-economy cost and payment contract shared by trigger windows.

The existing combat state keeps two pools: ``combat["economy"]`` for the
current turn's actor and ``combat["reactions"]`` for every actor.  This module
is the single reader/writer contract for "may this actor pay this cost right
now?" and "what events pay it?".  It does not move state: payment is returned
as the existing authoritative events so the reducer remains the only writer.

Only costs carrying ``slot == "reaction"`` pass through the reaction gate;
costs without it never read the reaction pool or ``reaction_blocked``.  That
keeps the reaction/non-reaction boundary explicit while sharing the cost
vocabulary with the capability parser.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .check_modes import condition_flags
from ..features.capability_costs import (
    CapabilityCost,
    ChosenSpellSlotCost,
    ResourceCost,
    SpellSlotCost,
    parse_capability_cost,
)


def parse_trigger_cost(raw: Any, label: str) -> CapabilityCost:
    """Parse an offer cost with the reaction slot allowed.

    Active capabilities keep calling :func:`parse_capability_cost` without
    ``trigger_context=True`` and therefore still refuse a reaction cost.
    """

    return parse_capability_cost(raw, label, trigger_context=True)


def reaction_gate_reason(
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    condition_registry: Mapping[str, dict[str, Any]], *,
    opportunity: bool = False, require_budget: bool = True,
) -> str | None:
    """Why ``actor`` may not spend a reaction now, or ``None`` when allowed.

    The check order matches the historical ``_reaction_eligible`` boundary so
    replacing its callers cannot silently change behaviour.
    """

    if int(actor.get("hp", 0) or 0) <= 0:
        return "no_hp"
    actor_id = str(actor.get("actor_id") or "")
    if require_budget and int(
        (combat.get("reactions") or {}).get(actor_id, 0) or 0
    ) < 1:
        return "no_reaction_budget"
    conditions = actor.get("conditions") or {}
    if "dead" in conditions:
        return "dead"
    if "reaction_blocked" in conditions:
        return "reaction_blocked"
    if opportunity and "opportunity_attack_blocked" in conditions:
        return "opportunity_attack_blocked"
    flags = condition_flags(condition_registry, conditions)
    if flags["incapacitated"]:
        return "incapacitated"
    if flags["cannot_take_reactions"]:
        return "cannot_take_reactions"
    return None


def _resource_pool(actor: Mapping[str, Any], resource_id: str) -> int:
    """Remaining uses of a resource pool exposed on an actor view."""

    species = actor.get("species_resources")
    if isinstance(species, Mapping):
        entry = species.get(resource_id)
        if isinstance(entry, Mapping):
            return int(entry.get("current", 0) or 0)
    class_resources = actor.get("class_resources")
    if isinstance(class_resources, list):
        for entry in class_resources:
            if isinstance(entry, Mapping) and str(entry.get("id") or "") == resource_id:
                return int(entry.get("current", 0) or 0)
    resources = actor.get("resources")
    if isinstance(resources, Mapping):
        for key in ("species", "class"):
            block = resources.get(key)
            if not isinstance(block, Mapping):
                continue
            entry = block.get(resource_id)
            if isinstance(entry, Mapping):
                return int(entry.get("current", 0) or 0)
    return 0


def _slot_available(actor: Mapping[str, Any], level: int) -> bool:
    for key in ("slots", "font_slots"):
        block = actor.get(key)
        if isinstance(block, Mapping) and int(block.get(str(level), 0) or 0) > 0:
            return True
    return False


def can_pay_action_cost(
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    condition_registry: Mapping[str, dict[str, Any]], cost: CapabilityCost, *,
    opportunity: bool = False,
) -> bool:
    """Whether ``actor`` currently holds every pool named by ``cost``.

    A reaction slot is gated by :func:`reaction_gate_reason`; any other cost
    never reads the reaction pool or ``reaction_blocked``.
    """

    if cost.reaction and reaction_gate_reason(
        combat, actor, condition_registry, opportunity=opportunity,
    ) is not None:
        return False
    for resource in cost.resources:
        if isinstance(resource, ResourceCost):
            if _resource_pool(actor, resource.resource_id) < resource.amount:
                return False
        elif isinstance(resource, SpellSlotCost):
            if not _slot_available(actor, resource.level):
                return False
        elif isinstance(resource, ChosenSpellSlotCost):
            if not any(_slot_available(actor, level) for level in range(1, 10)):
                return False
    return True


def payment_events(
    actor: Mapping[str, Any], cost: CapabilityCost, *, reason: str,
    spell: Mapping[str, Any] | None = None, slot_level: int = 0,
    engine: Any = None,
) -> list[dict[str, Any]]:
    """Authoritative events that pay ``cost``; never mutates state directly.

    Event shapes are the existing ones (``dnd2024.reaction.spent``,
    ``dnd2024.class_resource.spent`` and the spell slot / free-cast events
    emitted by ``spell_cost_events``), so reducers and ledgers stay compatible.
    """

    actor_id = str(actor.get("actor_id") or "")
    events: list[dict[str, Any]] = []
    if cost.reaction:
        events.append({
            "type": "dnd2024.reaction.spent", "actor_id": actor_id,
            "reason": reason,
        })
    for resource in cost.resources:
        if isinstance(resource, ResourceCost):
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
                "resource_id": resource.resource_id, "amount": resource.amount,
            })
        elif isinstance(resource, SpellSlotCost):
            events.append({
                "type": "dnd2024.spell.slot_spent", "actor_id": actor_id,
                "slot_level": resource.level, "amount": 1,
            })
        elif isinstance(resource, ChosenSpellSlotCost):
            level = int(slot_level)
            if level > 0:
                events.append({
                    "type": "dnd2024.spell.slot_spent", "actor_id": actor_id,
                    "slot_level": level, "amount": 1,
                })
    if spell is not None:
        if engine is not None:
            events.extend(engine._spell_cost_events(
                dict(actor), dict(spell), int(slot_level), spend_action=False,
            ))
        else:
            from ..spells.casting import spell_cost_events

            events.extend(spell_cost_events(
                dict(actor), dict(spell), int(slot_level),
            ))
    return events
