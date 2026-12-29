"""Action economy contract: cost vocabulary, reaction gate, payment events."""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.combat.action_economy import (
    can_pay_action_cost,
    parse_trigger_cost,
    payment_events,
    reaction_gate_reason,
)
from src.rulesets.dnd2024.combat.spell_shapes import Window
from src.rulesets.dnd2024.features.capability_costs import (
    CapabilityCost,
    ResourceCost,
    SpellSlotCost,
    parse_capability_cost,
)
from src.rulesets.dnd2024.features.errors import ClassFeatureError


_GATE_REGISTRY = {
    "stunned": {"implies_incapacitated": True},
    "silenced": {"cannot_take_reactions": True},
}


def test_trigger_cost_accepts_reaction_slot_but_active_capability_still_rejects_it() -> None:
    cost = parse_trigger_cost(
        {"slot": "reaction", "resources": [{"id": "giant_ancestry", "amount": 1}]},
        "offer",
    )
    assert cost.reaction is True
    assert cost.slot == "reaction"
    assert cost.resources == (ResourceCost("giant_ancestry", 1),)

    with pytest.raises(ClassFeatureError):
        parse_capability_cost({"slot": "reaction"}, "capability")
    with pytest.raises(ClassFeatureError):
        parse_trigger_cost({"slot": "reaction", "unknown": True}, "offer")
    # Active capabilities keep their existing slots.
    active = parse_capability_cost({"slot": "bonus_action"}, "capability")
    assert active.slot == "bonus_action"
    assert active.reaction is False


def test_reaction_gate_reason_matches_each_boundary_in_order() -> None:
    registry = _GATE_REGISTRY
    combat = {"reactions": {"p": 1}}
    actor = {"actor_id": "p", "hp": 10, "conditions": {}}
    assert reaction_gate_reason(combat, actor, registry) is None

    assert reaction_gate_reason(
        combat, {**actor, "hp": 0}, registry,
    ) == "no_hp"
    assert reaction_gate_reason(
        {"reactions": {"p": 0}}, actor, registry,
    ) == "no_reaction_budget"
    assert reaction_gate_reason(
        combat, {**actor, "conditions": {"dead": {}}}, registry,
    ) == "dead"
    assert reaction_gate_reason(
        combat, {**actor, "conditions": {"reaction_blocked": {}}}, registry,
    ) == "reaction_blocked"
    assert reaction_gate_reason(
        combat, {**actor, "conditions": {"opportunity_attack_blocked": {}}},
        registry,
    ) is None
    assert reaction_gate_reason(
        combat, {**actor, "conditions": {"opportunity_attack_blocked": {}}},
        registry, opportunity=True,
    ) == "opportunity_attack_blocked"
    assert reaction_gate_reason(
        combat, {**actor, "conditions": {"stunned": {}}}, registry,
    ) == "incapacitated"
    assert reaction_gate_reason(
        combat, {**actor, "conditions": {"silenced": {}}}, registry,
    ) == "cannot_take_reactions"

    no_budget = {"reactions": {}}
    actor_with_conditions = {**actor, "conditions": {"stunned": {}}}
    assert reaction_gate_reason(
        no_budget, actor, registry, require_budget=False,
    ) is None
    # Even without a budget, inability still blocks.
    assert reaction_gate_reason(
        no_budget, actor_with_conditions, registry, require_budget=False,
    ) == "incapacitated"


def test_can_pay_checks_reaction_resources_and_slots() -> None:
    registry = _GATE_REGISTRY
    combat = {"reactions": {"p": 1}}
    actor = {
        "actor_id": "p", "hp": 10, "conditions": {},
        "species_resources": {"giant_ancestry": {"current": 1, "maximum": 2}},
        "class_resources": [{"id": "focus_points", "current": 0, "maximum": 3}],
        "slots": {"2": 1},
        "font_slots": {},
    }
    reaction_cost = CapabilityCost(slot="reaction")
    assert can_pay_action_cost(combat, actor, registry, reaction_cost)
    assert not can_pay_action_cost(
        {"reactions": {"p": 0}}, actor, registry, reaction_cost,
    )

    resource_cost = CapabilityCost(
        slot="reaction", resources=(ResourceCost("giant_ancestry", 1),),
    )
    assert can_pay_action_cost(combat, actor, registry, resource_cost)
    spent = {**actor, "species_resources": {"giant_ancestry": {"current": 0}}}
    assert not can_pay_action_cost(combat, spent, registry, resource_cost)

    slot_cost = CapabilityCost(
        slot="reaction", resources=(SpellSlotCost(2),),
    )
    assert can_pay_action_cost(combat, actor, registry, slot_cost)
    assert not can_pay_action_cost(
        combat, {**actor, "slots": {"2": 0}}, registry, slot_cost,
    )

    # A non-reaction cost never reads the reaction pool or reaction_blocked.
    non_reaction = CapabilityCost(slot="bonus_action")
    blocked = {**actor, "conditions": {"reaction_blocked": {}}}
    no_budget = {"reactions": {}}
    assert can_pay_action_cost(no_budget, blocked, registry, non_reaction)
    assert can_pay_action_cost(no_budget, blocked, registry, CapabilityCost())


def test_payment_events_return_existing_event_shapes_without_mutating_inputs() -> None:
    actor = {
        "actor_id": "p", "hp": 10, "conditions": {},
        "species_resources": {"giant_ancestry": {"current": 2, "maximum": 2}},
        "slots": {"1": 2, "2": 1},
        "font_slots": {},
    }
    before = deepcopy(actor)
    cost = CapabilityCost(
        slot="reaction", resources=(ResourceCost("giant_ancestry", 1),),
    )
    events = payment_events(actor, cost, reason="reaction_feature")
    assert events == [
        {"type": "dnd2024.reaction.spent", "actor_id": "p", "reason": "reaction_feature"},
        {
            "type": "dnd2024.class_resource.spent", "actor_id": "p",
            "resource_id": "giant_ancestry", "amount": 1,
        },
    ]
    assert actor == before

    spell = {"id": "hellish_rebuke", "level": 1, "casting_time": "Reaction"}
    spell_events = payment_events(
        actor, CapabilityCost(slot="reaction"), reason="reaction_spell",
        spell=spell, slot_level=1,
    )
    assert spell_events == [
        {"type": "dnd2024.reaction.spent", "actor_id": "p", "reason": "reaction_spell"},
        {
            "type": "dnd2024.spell.slot_spent", "actor_id": "p",
            "slot_level": 1, "amount": 1,
        },
    ]
    assert actor == before


def test_hellish_rebuke_is_declared_only_in_after_damage_window() -> None:
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
    from src.rulesets.dnd2024.runtime import Dnd2024Runtime
    from src.rulesets.dnd2024.combat.spell_shapes import shape_of

    bundle = Dnd2024Runtime().load_bundle("en")
    catalog = Dnd2024CombatCatalog.from_bundle(bundle, validate_items=False)
    effect = catalog.spell_effects["hellish_rebuke"]
    shape = shape_of(effect)
    assert effect["mode"] == "damage_reaction"
    assert effect["trigger"] == "after_damage"
    assert effect["range"] == 60
    assert effect["save"] == "dex"
    assert effect["damage"] == "2d10"
    assert effect["damage_type"] == "fire"
    assert effect["half_on_success"] is True
    assert effect["upcast_damage"] == "1d10"
    assert shape.window is Window.AFTER_DAMAGE
