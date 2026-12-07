"""S0-SP7: a spell can grant an action, and the concentration instance is its source.

*Vampiric Touch* is two rules in one spell: it deals damage now, and while it is
alive you may attack again with a Magic action on each of your turns.  The
second half is not a new capability channel -- it is the same one class features
use (``features/kinds.py::KIND_HANDLERS``), fed by a second source: the
concentration instance the reducer already writes.

What this pins, and nothing else:

* the cast heals half of the damage it dealt -- after critical doubling and
  after resistance, because the rule says "half the amount dealt", not "half
  the dice";
* a repeat costs one Action and nothing else: no spell slot, no new
  concentration instance, no second "spell cast";
* the same turn refuses a second repeat (the Action is spent), and the next
  turn allows it -- with the same target or a different one;
* a target out of the spell's reach is refused before the Action is paid;
* ending concentration takes the capability with it, because the capability is
  derived from the instance and not stored anywhere;
* the declaration is refused at load time when it could never work (a price
  outside the closed set, a mode whose result cannot be repeated, no
  concentration instance to live on, a heal with no damage to derive from).

The pre-existing boundary this slice does not cross: enemies have no
concentration instance (``reducer_conditions`` writes them for players and
companions only), so an enemy caster cannot own a repeat.  Recorded in the task
spec §6, not fixed here.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_draft, monk_instance

from test_dnd2024_combat import _companion, _seed_companion, _set_turn

RUNTIME = Dnd2024Runtime()
MIRA = "companion:mira"
GOBLIN = "enemy:goblin-1"
OTHER = "enemy:goblin-2"
FAR = "enemy:goblin-3"

BOARD = {
    "id": "scene:hall", "width": 20, "height": 20, "cell_size": 5,
    "distance_metric": "dnd2024", "walls": [],
}

CAPABILITY = "spell_repeat:spell:vampiric_touch"


class Rolls:
    """Deterministic d20 and d6 source that reports what it was asked for."""

    def __init__(self, d20: int = 15, d6: int = 3) -> None:
        self.d20 = d20
        self.d6 = d6
        self.calls: list[tuple[int, int]] = []

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls.append((minimum, maximum))
        if maximum == 20:
            return self.d20
        # A chosen face: 3d6 = 9 by default, 6d6 (critical) = 18.
        return min(self.d6, maximum)


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _combat(sheet: dict):
    """Mira at (1,10), one goblin adjacent at (2,10), one far away at (8,10)."""

    engine, instance = monk_instance(RUNTIME, deepcopy(sheet), uid="gm")
    companion = _companion(
        "mira", "Mira", hp=200, max_hp=400, slots={3: 3},
        prepared=["spell:vampiric_touch"],
    )
    _seed_companion(instance, companion)

    near = {**goblin(position=0), "id": "goblin-1", "hp": 400, "max_hp": 400}
    second = {**goblin(position=0), "id": "goblin-2", "hp": 400, "max_hp": 400}
    far = {**goblin(position=0), "id": "goblin-3", "hp": 400, "max_hp": 400}
    intent = {
        "intent_id": "start-repeat", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [near, second, far],
        "player_positions": {"gm": 0},
        "board": deepcopy(BOARD),
        "spatial_positions": {
            "player:gm": {"x": 5, "y": 5},
            MIRA: {"x": 1, "y": 10},
            GOBLIN: {"x": 2, "y": 10},
            OTHER: {"x": 1, "y": 11},
            FAR: {"x": 8, "y": 10},
        },
    }
    resolved = engine.resolve_intent(instance, intent, SequenceRng([20, 1, 15]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _cast(engine, instance, *, d20: int = 15, d6: int = 3, target: str = GOBLIN):
    _set_turn(engine, instance, MIRA)
    version = int(_state(instance)["version"])
    intent = {
        "intent_id": f"vt-{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm", "actor_id": MIRA,
        "spell_ref": "spell:vampiric_touch", "slot_level": 3,
        "target_ids": [target],
    }
    resolved = engine.resolve_intent(instance, intent, Rolls(d20, d6))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def _repeat_intent(instance, *, target: str = GOBLIN) -> dict:
    version = int(_state(instance)["version"])
    return {
        "intent_id": f"repeat-{version}", "type": "class_capability",
        "expected_version": version, "submitted_by": "gm", "actor_id": MIRA,
        "capability_id": CAPABILITY, "target_id": target,
    }


def _repeat_batch(engine, instance, *, d20: int = 15, target: str = GOBLIN) -> dict:
    resolved = engine.resolve_intent(instance, _repeat_intent(instance, target=target), Rolls(d20))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def _hp(batch: dict, target_id: str) -> int:
    rows = [
        event for event in batch["events"]
        if event["type"] == "resource.changed" and event["target_id"] == target_id
    ]
    assert len(rows) == 1, rows
    return int(rows[0]["delta"])


def _mira_hp(instance) -> int:
    companion = _state(instance)["party"]["companions"]["mira"]
    return int(companion["ruleset_character"]["resources"]["hp"])


# --- the heal is half of the damage actually dealt -------------------------


def test_the_cast_heals_half_of_the_damage_it_dealt(sheet) -> None:
    """3d6 = 9, no critical: the caster regains floor(9 / 2) = 4."""

    engine, instance = _combat(sheet)
    batch = _cast(engine, instance, d20=15)

    assert _hp(batch, GOBLIN) == -9
    assert _hp(batch, MIRA) == 4
    healed = [
        event for event in batch["events"]
        if event["type"] == "resource.changed" and event["target_id"] == MIRA
    ][0]
    assert healed["healing"] is True
    assert healed["heal_from_damage"] == 9
    assert _mira_hp(instance) == 204


def test_the_heal_follows_the_damage_after_a_critical(sheet) -> None:
    """A natural 20 doubles the dice (6d6 = 18), so the heal is 9, not 4."""

    engine, instance = _combat(sheet)
    batch = _cast(engine, instance, d20=20)

    assert _hp(batch, GOBLIN) == -18
    assert _hp(batch, MIRA) == 9
    assert _mira_hp(instance) == 209


# --- the repeat is one Action and nothing else -----------------------------


def test_the_repeat_costs_one_action_and_nothing_else(sheet) -> None:
    """No slot, no second concentration instance, no second "spell cast"."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)
    slots_before = dict(_state(instance)["party"]["companions"]["mira"]
                        ["ruleset_character"]["spellcasting"]["class"]["slots_current"])
    _set_turn(engine, instance, MIRA)

    batch = _repeat_batch(engine, instance)

    types = [event["type"] for event in batch["events"]]
    assert types.count("dnd2024.action.spent") == 1
    assert "dnd2024.spell.slot_spent" not in types
    assert "dnd2024.spell.cast" not in types
    assert "dnd2024.concentration.started" not in types
    assert "dnd2024.concentration.ended" not in types
    slots_after = dict(_state(instance)["party"]["companions"]["mira"]
                       ["ruleset_character"]["spellcasting"]["class"]["slots_current"])
    assert slots_after == slots_before, "a repeat is not a new cast"
    assert _hp(batch, GOBLIN) == -9
    assert _hp(batch, MIRA) == 4


def test_the_same_turn_refuses_a_second_repeat(sheet) -> None:
    """The Action is spent; availability and the commit check agree on that."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)

    refused = engine.resolve_intent(instance, _repeat_intent(instance), Rolls())

    assert refused["ok"] is False
    assert "no action left this turn" in refused["error"]


def test_the_next_turn_repeats_against_the_same_or_another_creature(sheet) -> None:
    """The spell says "the same creature or a different one"; both must work."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)

    _set_turn(engine, instance, MIRA)
    first = _repeat_batch(engine, instance, target=GOBLIN)
    assert _hp(first, GOBLIN) == -9

    _set_turn(engine, instance, MIRA)
    second = _repeat_batch(engine, instance, target=OTHER)
    assert _hp(second, OTHER) == -9
    assert _hp(second, MIRA) == 4


def test_a_target_beyond_the_spells_reach_is_refused_before_the_action(sheet) -> None:
    """Reach is the declaration's 5 feet, checked before payment."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)
    _set_turn(engine, instance, MIRA)
    action_before = int(_state(instance)["combat"]["economy"]["action"])

    refused = engine.resolve_intent(instance, _repeat_intent(instance, target=FAR), Rolls())

    assert refused["ok"] is False
    assert "reaches 5 feet" in refused["error"]
    assert int(_state(instance)["combat"]["economy"]["action"]) == action_before


# --- the capability lives and dies with the instance -----------------------


def test_ending_concentration_takes_the_capability_with_it(sheet) -> None:
    """Nothing about the repeat is stored: remove the instance and it is gone."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)
    _set_turn(engine, instance, MIRA)
    assert engine._declared_capability(
        engine._actor_view(instance, _state(instance)["combat"], MIRA), CAPABILITY,
    ) is not None

    # Fixture surgery, not a product path: the point is that the declaration is
    # *derived* from the instance, so removing the instance is enough to remove
    # the capability.  A real end (a failed save, a replacement spell) writes
    # the same field through the reducer.
    _state(instance)["party"]["companions"]["mira"]["ruleset_character"][
        "spellcasting"
    ]["class"].pop("concentration")

    assert engine._declared_capability(
        engine._actor_view(instance, _state(instance)["combat"], MIRA), CAPABILITY,
    ) is None
    refused = engine.resolve_intent(instance, _repeat_intent(instance), Rolls())
    assert refused["ok"] is False


def test_a_repeat_id_the_spell_does_not_declare_is_unknown(sheet) -> None:
    """A forged id gets the same ``None`` from validation and resolution."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)
    view = engine._actor_view(instance, _state(instance)["combat"], MIRA)

    assert engine._declared_capability(view, "spell_repeat:spell:fire_bolt") is None
    assert engine._declared_capability(view, "spell_repeat:spell:vampiric_touch") is not None


# --- the projection --------------------------------------------------------


def test_the_projection_offers_the_repeat_with_its_price(sheet) -> None:
    """It appears beside the class capabilities, priced as one Action."""

    engine, instance = _combat(sheet)
    _cast(engine, instance)
    view = engine._actor_view(instance, _state(instance)["combat"], MIRA)

    offered = {
        row.id: row for row in engine._available_class_capabilities(
            view, _state(instance)["combat"]["economy"], include_unavailable=True,
        )
    }
    assert CAPABILITY in offered
    row = offered[CAPABILITY]
    assert row.available is False
    assert row.blocked_reason == "no action left this turn"
    assert [(cost.kind, cost.amount) for cost in row.costs] == [("action", 1)]
    # "Needs a target" and "needs a hostile target" are two questions, and the
    # panel answers only the first one: it sends ``target_id`` when a target is
    # needed at all.  This spell may target any creature, so the pair must read
    # (True, False) -- while both were one field the button reached the client
    # with no target list and could not be used.
    assert row.requires_target is True
    assert row.requires_hostile_target is False
    assert row.to_dict()["requires_target"] is True

    _set_turn(engine, instance, MIRA)
    refreshed = {
        item.id: item for item in engine._available_class_capabilities(
            engine._actor_view(instance, _state(instance)["combat"], MIRA),
            _state(instance)["combat"]["economy"], include_unavailable=True,
        )
    }
    assert refreshed[CAPABILITY].available is True
    assert refreshed[CAPABILITY].blocked_reason == ""

    # The row alone is not enough: the panel picks a target from ``targets``,
    # and the projection used to hand that list out only when the row asked for
    # a *hostile* target -- so a row with (requires_target, not hostile) reached
    # the client asking for a target and offering none.  Reach is deliberately
    # not filtered (the commit check is authoritative); the actor and the dead
    # are, which is exactly what the validator refuses.
    combat = _state(instance)["combat"]
    offered = {
        target["actor_id"]
        for target in engine._capability_targets(
            refreshed[CAPABILITY], instance, combat, MIRA,
        )
    }
    assert offered == {GOBLIN, OTHER, FAR, "player:gm"}  # any creature, not just foes
    assert refreshed[CAPABILITY].requires_hostile_target is False


def test_a_spent_action_hides_the_row_unless_the_reason_is_asked_for(sheet) -> None:
    """The panel is not offered a button the server would then refuse.

    ``include_unavailable`` is the caller's question.  Without it the row is
    omitted entirely; with it the row is present and says why.  Before the fix
    the flag was ignored and the row always appeared, blocked, after the Action
    was already gone.
    """

    engine, instance = _combat(sheet)
    _cast(engine, instance)
    view = engine._actor_view(instance, _state(instance)["combat"], MIRA)
    economy = _state(instance)["combat"]["economy"]

    assert CAPABILITY not in {
        row.id for row in engine._available_class_capabilities(view, economy)
    }

    _set_turn(engine, instance, MIRA)
    view = engine._actor_view(instance, _state(instance)["combat"], MIRA)
    assert CAPABILITY in {
        row.id for row in engine._available_class_capabilities(
            view, _state(instance)["combat"]["economy"],
        )
    }


# --- load-time refusals ----------------------------------------------------


def test_the_declaration_is_refused_at_load_time() -> None:
    """Every way a repeat could load and do nothing is refused here."""

    Dnd2024CombatCatalog._validate_repeat(
        {"mode": "spell_attack", "concentration": True, "range": 5,
         "repeat": {"cost": "action"}},
        "vampiric_touch",
    )
    with pytest.raises(CombatCatalogError, match="must be {cost}"):
        Dnd2024CombatCatalog._validate_repeat(
            {"mode": "spell_attack", "concentration": True, "range": 5,
             "repeat": {"cost": "action", "range": 5}},
            "x",
        )
    with pytest.raises(CombatCatalogError, match="cost is invalid"):
        Dnd2024CombatCatalog._validate_repeat(
            {"mode": "spell_attack", "concentration": True, "range": 5,
             "repeat": {"cost": "reaction"}},
            "x",
        )
    with pytest.raises(CombatCatalogError, match="only implemented for spell_attack"):
        Dnd2024CombatCatalog._validate_repeat(
            {"mode": "saving_throw", "concentration": True, "range": 60,
             "repeat": {"cost": "action"}},
            "x",
        )
    with pytest.raises(CombatCatalogError, match="needs a range"):
        Dnd2024CombatCatalog._validate_repeat(
            {"mode": "spell_attack", "concentration": True, "repeat": {"cost": "action"}},
            "x",
        )
    with pytest.raises(CombatCatalogError, match="needs a concentration instance"):
        Dnd2024CombatCatalog._validate_repeat(
            {"mode": "spell_attack", "range": 5, "repeat": {"cost": "action"}},
            "x",
        )

    with pytest.raises(CombatCatalogError, match="needs damage"):
        Dnd2024CombatCatalog._validate_heal_self_fraction(
            {"mode": "spell_attack", "heal_self_fraction": 0.5}, "x",
        )
    with pytest.raises(CombatCatalogError, match=r"in \(0, 1\]"):
        Dnd2024CombatCatalog._validate_heal_self_fraction(
            {"mode": "spell_attack", "damage": "1d6", "heal_self_fraction": 1.5}, "x",
        )
    with pytest.raises(CombatCatalogError, match="only implemented for"):
        Dnd2024CombatCatalog._validate_heal_self_fraction(
            {"mode": "saving_throw", "damage": "1d6", "heal_self_fraction": 0.5}, "x",
        )


def test_the_shipped_spell_declares_both_halves(sheet) -> None:
    """The one spell this slice lights up, as loaded -- not as written."""

    engine, _instance = _combat(sheet)
    effect = engine.catalog.spell_effects["vampiric_touch"]

    assert effect["mode"] == "spell_attack"
    assert effect["damage"] == "3d6"
    assert effect["upcast_damage"] == "1d6"
    assert effect["range"] == 5
    assert effect["concentration"] is True
    assert effect["heal_self_fraction"] == 0.5
    assert effect["repeat"] == {"cost": "action"}
