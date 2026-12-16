"""S0-SP9: Shining Smite -- a hit spell that is also a state.

The spell is four things at once: 2d6 Radiant on the hit, a five-foot light,
Advantage for anyone attacking the target, and "it can't benefit from the
Invisible condition".  Three of those are declared on the *condition*, not on
the spell, because they last exactly as long as the state does.

The fourth piece of this slice is not the spell: a hit spell is still a cast,
and until now the hit-triggered path never opened concentration.  A state
carrying ``concentration_owner`` for a caster who never started concentrating
is a state nothing can end, so the cases below pin that too.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.check_modes import attack_mode
from src.rulesets.dnd2024.combat.effect_items import (
    extra_damage_item,
    normalize_spell_effect,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_channel_control import (
    MELEE,
    _apply,
    _attack,
    _intent,
    _paladin_sheet,
    _setup,
    _start,
)

SPELL = "spell:shining_smite"
SHINING = "shining_smite_shining"


class Rolls:
    """Faces by die size: a d6 must not consume the d20 meant for the attack."""

    def __init__(self, d20: int = 3, d6: int = 5, d8: int = 3) -> None:
        self.d20 = d20
        self.d6 = d6
        self.d8 = d8
        self.calls: list[int] = []

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls.append(maximum)
        if maximum == 20:
            return self.d20
        if maximum == 8:
            return self.d8
        if maximum == 6:
            return self.d6
        return 1


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def sheet(bundle):
    # The prepared list is ``leveled_spells[:N]`` in catalog order and Shining
    # Smite is not in the first twelve, so the list is stated outright rather
    # than bought with levels: what this file tests is the spell, not the
    # preparation budget.
    sheet = _paladin_sheet(bundle, 15)
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"] = [
        "spell:blur", "spell:divine_smite", "spell:shining_smite",
    ]
    return sheet


def _combat(instance):
    return ruleset_runtime.state(instance)["combat"]


def _of_type(events, kind: str) -> list[dict]:
    return [row for row in events if row.get("type") == kind]


def _cast(engine, instance, rolls, *, slot_level: int = 2, target="enemy:goblin-1"):
    decision = next(
        row for row in _combat(instance).get("pending_decisions") or []
        if row.get("kind") == "hit_trigger" and row.get("target_id") == target
    )
    return _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="decision.resolve", decision_id=decision["decision_id"],
        option="choice", trigger={"trigger_id": SPELL, "slot_level": slot_level},
    ), rolls))


def _land_the_spell(sheet, rolls, *, dice=None, slot_level: int = 2):
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _attack(engine, instance, MELEE, dice=dice or [15, 3, 3, 3, 3], decline=False)
    return engine, instance, _cast(engine, instance, rolls, slot_level=slot_level)


def _end_turn(engine, instance, actor_id: str, rolls) -> list[dict]:
    return _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, actor_id=actor_id, type="end_turn",
    ), rolls))


def _advance_to(engine, instance, actor_id: str, rolls, limit: int = 16) -> list[dict]:
    """End turns until ``actor_id`` is current.  ``_end_turn`` alone leaves the
    engine on whoever happens to be next, and an attack from the wrong seat is
    rejected before it can produce the decision a hit spell needs."""

    events: list[dict] = []
    for _ in range(limit):
        current = str(_combat(instance)["economy"].get("actor_id") or "")
        if current == actor_id:
            return events
        events.extend(_end_turn(engine, instance, current, rolls))
    raise AssertionError(f"{actor_id} never got a turn")


def _the_smites_own_damage(events) -> list[dict]:
    """The radiant rows that are *this spell*, not Radiant Strikes."""

    return [
        row for row in _of_type(events, "resource.changed")
        if row.get("damage_type") == "radiant" and not row.get("feature_id")
    ]


def _view(engine, instance, actor_id: str) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


def _divine_smite_radiant(bundle, sheet, *, clear_restriction: bool) -> int:
    """Radiant damage of one Divine Smite against an Undead goblin.

    ``clear_restriction`` gives the engine a catalog whose type filter is empty.
    That has to be a *new* catalog, not a mutation of the loaded one: the loaded
    catalog lives in ``bundle.derived`` and every engine built from this
    module-scoped bundle shares it, so popping the key would quietly change what
    every case below this one measures.
    """

    engine, instance = _setup(sheet)
    if clear_restriction:
        engine.catalog = _mutated(
            bundle, "divine_smite", {"extra_damage_creature_types": []},
        )
    _start(engine, instance)
    _combat(instance)["enemies"]["goblin-1"]["creature_type"] = "undead"
    _attack(engine, instance, MELEE, dice=[15, 3, 3, 3, 3], decline=False)
    decision = next(
        row for row in _combat(instance).get("pending_decisions") or []
        if row.get("kind") == "hit_trigger"
    )
    events = _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="decision.resolve", decision_id=decision["decision_id"],
        option="choice",
        trigger={"trigger_id": "spell:divine_smite", "slot_level": 1},
    ), Rolls(d8=3)))
    return sum(int(row["amount"]) for row in _the_smites_own_damage(events))


def _attack_sources(engine, instance, attacker: str, defender: str) -> list[tuple]:
    combat = _combat(instance)
    view = attack_mode(
        engine, instance,
        _view(engine, instance, attacker), _view(engine, instance, defender),
        False, combat=combat,
    )
    return [(row["code"], row["mode"]) for row in view["sources"]]


def _mutated(bundle, spell_id: str, changes: dict, *, conditions=None):
    """A catalog with one spell's declaration changed, everything else equal."""

    entities = deepcopy(bundle.entities)
    catalog = entities["combat_catalog"]["srd_combat_core"]
    catalog["spell_effects"][spell_id].update(changes)
    if conditions:
        for code, entry in conditions.items():
            catalog["condition_effects"][code].update(entry)
    return Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


# ---------------------------------------------------------------------------
# the hit
# ---------------------------------------------------------------------------


def test_the_hit_deals_two_d6_radiant_and_one_more_per_slot(sheet) -> None:
    """2d6 at 2nd level, 3d6 at 3rd -- one damage instance, not two.

    The spell text says "an extra 2d6 Radiant damage", which is this strike's
    whole addition; it is not layered on top of another 2d6 the way Divine
    Smite's 2d8 and its 1d8 against Fiends are.
    """

    _engine, _instance, events = _land_the_spell(sheet, Rolls(d6=5))
    assert [row["amount"] for row in _the_smites_own_damage(events)] == [10]

    _engine, _instance, events = _land_the_spell(sheet, Rolls(d6=5), slot_level=3)
    assert [row["amount"] for row in _the_smites_own_damage(events)] == [15]


def test_the_state_carries_the_light_and_the_concentration(sheet) -> None:
    """The light is a fact on the state, and the caster owns the upkeep.

    ``bright_light_radius`` follows Sacred Weapon: reported, never consulted by
    a rule.  ``concentration_owner`` is the part that needed the cast frame --
    without ``concentration.started`` this would name a caster who never
    started concentrating.
    """

    _engine, _instance, events = _land_the_spell(sheet, Rolls())

    applied = [
        row for row in _of_type(events, "condition.applied")
        if row.get("condition") == SHINING
    ]
    assert len(applied) == 1
    row = applied[0]
    assert row["source_spell_ref"] == SPELL
    assert row["source_spell_level"] == 2
    assert row["concentration_owner"] == "player:gm"
    assert row["duration"] == "concentration"
    assert row["bright_light_radius"] == 5


# ---------------------------------------------------------------------------
# what the state does to attacks
# ---------------------------------------------------------------------------


def test_attacks_against_the_target_have_advantage(sheet) -> None:
    _engine, instance, _events = _land_the_spell(sheet, Rolls())
    assert ("shining_smite_shining", "advantage") in _attack_sources(
        _engine, instance, "player:gm", "enemy:goblin-1",
    )


def test_an_invisible_target_gains_nothing_from_it(sheet) -> None:
    """`can't benefit from Invisible` means its two modes stop applying.

    Disadvantage for attackers and Advantage for the invisible one are both
    declared on the Invisible condition itself; suppressing it is not removing
    it, so the canonical state still carries the entry and the log still says
    it was applied.  Only the mechanics go quiet.
    """

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    combat = _combat(instance)
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["invisible"] = {
        "duration": "combat", "source_actor_id": "",
    }

    target = _view(engine, instance, "enemy:goblin-1")
    assert {"invisible", SHINING} <= set(target["conditions"])
    assert engine._suppressed_condition_codes(instance, combat, target) == frozenset(
        {"invisible"}
    )
    # Attacking it: Advantage comes from the smite, not from the target's
    # invisible giving its own disadvantage (which is now inert).
    offered = _attack_sources(engine, instance, "player:gm", "enemy:goblin-1")
    assert ("invisible", "disadvantage") not in offered
    assert ("shining_smite_shining", "advantage") in offered


def test_an_invisible_target_does_not_attack_with_advantage(sheet) -> None:
    engine, instance, _events = _land_the_spell(sheet, Rolls())
    combat = _combat(instance)
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["invisible"] = {
        "duration": "combat", "source_actor_id": "",
    }
    offered = _attack_sources(engine, instance, "enemy:goblin-1", "player:gm")
    assert ("invisible", "advantage") not in offered


def test_an_enemy_never_gets_the_party_aura(sheet) -> None:
    """Aura of Devotion protects allies; it says nothing about enemies.

    The effect-driven branch is side-blind on purpose, so the aura half has
    to keep its own gate -- otherwise "a Paladin of this oath is on the
    field" would scrub Charmed off the monster the Paladin is fighting.
    """

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    combat = _combat(instance)
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["charmed"] = {
        "duration": "combat", "source_actor_id": "",
    }
    view = _view(engine, instance, "enemy:goblin-1")
    assert engine._suppressed_condition_codes(instance, combat, view) == frozenset()


def test_the_light_leaves_unrelated_conditions_alone(sheet) -> None:
    """Only the codes the state names go inert.

    ``prone`` is the control: suppressing Invisible must not become "suppress
    everything except oneself", which would read as a green test suite and a
    very wrong table.
    """

    engine, instance, _events = _land_the_spell(sheet, Rolls())
    combat = _combat(instance)
    target = combat["enemies"]["goblin-1"]
    target.setdefault("conditions", {})["prone"] = {
        "duration": "combat", "source_actor_id": "",
    }
    view = _view(engine, instance, "enemy:goblin-1")
    assert engine._suppressed_condition_codes(instance, combat, view) == frozenset()
    assert ("prone", "advantage") in _attack_sources(
        engine, instance, "player:gm", "enemy:goblin-1",
    )


# ---------------------------------------------------------------------------
# the cast frame (S0-SP9b)
# ---------------------------------------------------------------------------


def test_a_hit_spell_opens_concentration_before_it_reports_the_cast(sheet) -> None:
    """A hit spell is a cast: same frame, same order.

    The order is not cosmetic -- a client that reads ``spell.cast`` and then
    looks for the concentration instance must find it.
    """

    _engine, _instance, events = _land_the_spell(sheet, Rolls())
    started = _of_type(events, "dnd2024.concentration.started")
    cast = _of_type(events, "dnd2024.spell.cast")
    assert len(started) == 1 and len(cast) == 1
    assert started[0]["spell_ref"] == SPELL
    assert events.index(started[0]) < events.index(cast[0])


def test_a_hit_spell_takes_over_an_existing_concentration(sheet) -> None:
    """Blur first, then a smite: the old concentration ends, once."""

    engine, instance = _setup(sheet)
    _start(engine, instance)
    blur = _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref="spell:blur",
        target_id="player:gm", slot_level=2,
    ), Rolls()))
    assert _of_type(blur, "dnd2024.concentration.started"), blur

    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())

    _attack(engine, instance, MELEE, dice=[15, 3, 3, 3, 3], decline=False)
    events = _cast(engine, instance, Rolls())

    ended = [
        row for row in _of_type(events, "dnd2024.concentration.ended")
        if row.get("actor_id") == "player:gm"
    ]
    assert len(ended) == 1
    assert ended[0]["reason"] == "new_concentration_spell"


def test_casting_a_smite_ends_the_old_spell_once(sheet) -> None:
    """An "ends on spell cast" spell is ended by one trigger, not two.

    Both halves can reach the same spell: the frame ends what *the cast*
    ends, and the hit path used to end it again from the same trigger.  Twice
    is not idempotent here -- the second ending lands after the frame has
    already opened the smite's own concentration, so it drops the thing it
    was meant to replace.  ``blur`` is given the trigger because no shipped
    spell declares it alone; the point is the double call, not the spell.
    """

    engine, instance = _setup(sheet)
    engine.catalog.spell_effects["blur"]["ends_on"] = ["spell_cast"]
    _start(engine, instance)
    blur = _apply(engine, instance, engine.resolve_intent(instance, _intent(
        instance, type="cast_spell", spell_ref="spell:blur",
        target_id="player:gm", slot_level=2,
    ), Rolls()))
    assert _of_type(blur, "dnd2024.concentration.started"), blur

    _end_turn(engine, instance, "player:gm", Rolls())
    _advance_to(engine, instance, "player:gm", Rolls())
    _attack(engine, instance, MELEE, dice=[15, 3, 3, 3, 3], decline=False)
    events = _cast(engine, instance, Rolls())

    ended = [
        row for row in _of_type(events, "dnd2024.concentration.ended")
        if row.get("actor_id") == "player:gm"
    ]
    assert len(ended) == 1, ended
    started = _of_type(events, "dnd2024.concentration.started")
    assert started and started[-1]["spell_ref"] == SPELL


# ---------------------------------------------------------------------------
# the declarations that would load and do nothing
# ---------------------------------------------------------------------------


def test_a_condition_cannot_suppress_itself(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="suppresses_conditions is invalid"):
        _mutated(
            bundle, "shining_smite", {},
            conditions={SHINING: {"suppresses_conditions": [SHINING]}},
        )


def test_a_light_radius_must_be_a_positive_number(bundle) -> None:
    for bad in (0, -5, "5", True):
        with pytest.raises(CombatCatalogError, match="bright light radius is invalid"):
            _mutated(
                bundle, "shining_smite", {},
                conditions={SHINING: {"bright_light_radius": bad}},
            )


def test_a_suppressed_condition_must_exist(bundle) -> None:
    """A typo is not a rule: ``invizible`` would load and never match.

    The single entry looks right on its own, so only the merged registry can
    tell it from a code -- which is why the check is a cross-check and not a
    field check.
    """

    with pytest.raises(CombatCatalogError, match="suppresses an unknown condition"):
        _mutated(
            bundle, "shining_smite", {},
            conditions={SHINING: {"suppresses_conditions": ["invizible"]}},
        )


# ---------------------------------------------------------------------------
# S0-SP9a: the extra die follows the effect item
# ---------------------------------------------------------------------------


def test_the_extra_die_is_a_normalized_item(bundle) -> None:
    """Divine Smite's "1d8 against Fiends and Undead" has one representation.

    Before this slice the settlement read ``effect["extra_damage"]`` directly
    while the normalizer wrote the same two facts into an effect item nobody
    read; changing one side left the other silently stale.  The item is now
    the only thing the settlement consumes, and this case pins what it
    contains.
    """

    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    _, items = normalize_spell_effect(
        catalog.spell_effects["divine_smite"]
    )
    extra = extra_damage_item(items, "divine_smite")
    assert extra is not None
    assert extra["extra_damage"]["dice"] == "1d8"
    assert extra["extra_damage"]["vs_creature_types"] == ["fiend", "undead"]


def test_an_empty_restriction_list_leaves_no_filter(bundle) -> None:
    """Emptying the declaration leaves the die and drops the filter.

    A creature-type list is a filter, not a second damage instance: with no
    types listed the extra die is still declared but never applies, and the
    item must not invent an empty ``vs_creature_types`` that a reader would
    have to interpret.  (That it stops applying is the next case's job --
    this one is about what the loader writes.)
    """

    catalog = _mutated(bundle, "divine_smite", {"extra_damage_creature_types": []})
    _, items = normalize_spell_effect(catalog.spell_effects["divine_smite"])
    extra = extra_damage_item(items, "divine_smite")
    assert extra is not None
    assert extra["extra_damage"]["dice"] == "1d8"
    assert "vs_creature_types" not in extra["extra_damage"]


def test_a_creature_type_outside_the_fourteen_is_refused(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="combat spell creature types are invalid"):
        _mutated(bundle, "divine_smite", {"extra_damage_creature_types": ["goblin"]})


def test_a_creature_type_from_the_fourteen_loads(bundle) -> None:
    """The closure is the rules' own list, not "the two types one spell names".

    The refusal above cannot tell the two apart: ``{"fiend","undead"}``
    rejects "goblin" just as well.  A type no spell names today has to be
    accepted, or the closure is still whatever Divine Smite happens to say.
    """

    catalog = _mutated(bundle, "divine_smite", {"extra_damage_creature_types": ["beast"]})
    _, items = normalize_spell_effect(catalog.spell_effects["divine_smite"])
    extra = extra_damage_item(items, "divine_smite")
    assert extra is not None
    assert extra["extra_damage"]["vs_creature_types"] == ["beast"]


def test_clearing_the_restriction_list_stops_the_extra_die(bundle, sheet) -> None:
    """The strike consumes the item, not the declaration beside it.

    Against an Undead the smite deals 2d8 + 1d8; with the restriction list
    emptied it deals 2d8, because no creature type is in the (now empty)
    filter.  The cases above pin what the item contains; this one pins that
    the settlement actually reads it.
    """

    assert _divine_smite_radiant(bundle, sheet, clear_restriction=False) == 9
    assert _divine_smite_radiant(bundle, sheet, clear_restriction=True) == 6


def test_a_marked_spell_cannot_declare_a_second_target(bundle) -> None:
    """The frame writes one mark, so the catalogue refuses a spell that asks for
    two.

    ``concentration.started`` carries ``mark_target_id`` taken from
    ``target_ids[0]``.  A ``marks_target`` spell that also declared two targets
    would mark the first and silently drop the rest -- the "loads, stores, does
    nothing" shape.  Upcast targets count too: the frame writes one mark whether
    or not the slot widened the list.
    """

    for changes in ({"target_count": 2}, {"upcast_target_count": 2}):
        with pytest.raises(CombatCatalogError, match="marks exactly one target"):
            _mutated(bundle, "hunter_s_mark", changes)

