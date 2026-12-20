"""S0-MV S1 tail: ``speed_reduction_immune``, ``auto_escape`` and Freedom of Movement.

The S1 slice shipped the speed vocabulary and ``fly``; this tail closes the
remaining vocabulary gap that Freedom of Movement needs:

* ``speed_reduction_immune`` keeps a held state's Speed from being lowered:
  a negative ``speed_modifier`` and ``speed_halved`` (condition or zone) do not
  apply, while ``speed_zero`` still wins (Grappled is not a reduction the
  spell undoes -- its text only offers a movement-priced escape);
* ``auto_escape`` declares that a carried state may end listed conditions for a
  fixed price in movement, with no check and no action; only nonmagical
  applications qualify (an instance stamped with ``source_spell_ref`` came from
  a spell and is not covered);
* ``freedom_of_movement`` is the first shipped user: difficult-terrain
  immunity, reduction immunity, a Swim Speed equal to Speed, immunity to
  Paralyzed / Restrained, and the 5-foot automatic escape from a nonmagical
  Grapple or Restrained.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.check_modes import condition_flags, effective_speed
from src.rulesets.dnd2024.combat.primitives import auto_escape_for
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng

from test_dnd2024_channel_control import (
    _apply,
    _conditions,
    _inject,
    _intent,
    _cleric_sheet,
    _move,
    _setup,
    _start,
)
from test_dnd2024_state_carriers import (
    Rolls,
    _advance_to,
    _cast,
    _combat,
    _end_turn,
)

PLAYER = "player:gm"


@pytest.fixture(scope="module")
def bundle():
    return Dnd2024Runtime().load_bundle("en")


@pytest.fixture(scope="module")
def catalog(bundle):
    return Dnd2024CombatCatalog.from_bundle(bundle)


@pytest.fixture(scope="module")
def sheet(bundle):
    sheet = _cleric_sheet(bundle, 7)
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"] = [
        "spell:freedom_of_movement",
    ]
    return sheet


def _with_condition(bundle, condition_id: str, entry: dict):
    class _Bundle:
        def get(self, kind, ident=None):
            if kind == "combat_catalog":
                raw = deepcopy(bundle.get(kind, ident))
                raw["condition_effects"][condition_id] = deepcopy(entry)
                return raw
            return bundle.get(kind, ident)

        def list(self, kind):
            return bundle.list(kind)

    return _Bundle()


def _view(engine, instance, actor_id: str = PLAYER) -> dict:
    return engine._actor_view(instance, _combat(instance), actor_id)


def _freedom_combat(sheet):
    engine, instance = _setup(sheet)
    _start(engine, instance)
    _cast(engine, instance, "spell:freedom_of_movement", Rolls(), slot_level=4)
    assert "freedom_of_movement" in _conditions(instance)
    return engine, instance


def _escape_action(engine, instance) -> dict:
    return next(
        item for item in engine.available_intents(instance, "gm")
        if item["type"] == "escape"
    )


def _gm_condition(engine, instance, condition: str) -> list[dict]:
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="gm_condition", submitted_by="gm",
        target_id=PLAYER, condition=condition, action="apply",
    ), SequenceRng([]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return applied["event_batch"]["events"]


# ---------------------------------------------------------------------------
# declarations and load-time validation
# ---------------------------------------------------------------------------

def test_freedom_of_movement_declares_its_mechanics(catalog) -> None:
    assert catalog.spell_effects["freedom_of_movement"] == {
        "mode": "buff", "range_kind": "touch", "range": 5,
        "target_count": 1, "upcast_target_count": 1,
        "condition": "freedom_of_movement", "condition_duration": "1_hour",
    }
    entry = catalog.effects["freedom_of_movement"]
    assert entry["kind"] == "effect"
    assert entry["source_ref"] == "spell:freedom_of_movement"
    assert entry["difficult_terrain_immune"] is True
    assert entry["speed_reduction_immune"] is True
    assert entry["speed_grants"] == [{"mode": "swim", "equal_to": "speed"}]
    assert entry["immune_conditions"] == ["paralyzed", "restrained"]
    assert entry["auto_escape"] == {
        "movement_ft": 5, "conditions": ["grappled", "restrained"],
    }


@pytest.mark.parametrize(("entry", "match"), [
    ({"speed_reduction_immune": "yes"}, "speed_reduction_immune is invalid"),
    ({"speed_reduction_immune": 1}, "speed_reduction_immune is invalid"),
    ({"auto_escape": []}, "auto_escape is invalid"),
    ({"auto_escape": "grappled"}, "auto_escape is invalid"),
    ({"auto_escape": {"movement_ft": 5}}, "auto_escape is invalid"),
    ({"auto_escape": {"conditions": ["grappled"]}}, "auto_escape is invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": ["grappled"], "x": 1}},
     "auto_escape is invalid"),
    ({"auto_escape": {"movement_ft": 0, "conditions": ["grappled"]}},
     "auto_escape movement_ft is invalid"),
    ({"auto_escape": {"movement_ft": -1, "conditions": ["grappled"]}},
     "auto_escape movement_ft is invalid"),
    ({"auto_escape": {"movement_ft": True, "conditions": ["grappled"]}},
     "auto_escape movement_ft is invalid"),
    ({"auto_escape": {"movement_ft": "5", "conditions": ["grappled"]}},
     "auto_escape movement_ft is invalid"),
    ({"auto_escape": {"movement_ft": 601, "conditions": ["grappled"]}},
     "auto_escape movement_ft is invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": []}},
     "auto_escape conditions are invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": "grappled"}},
     "auto_escape conditions are invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": [""]}},
     "auto_escape conditions are invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": [1]}},
     "auto_escape conditions are invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": ["grappled", "grappled"]}},
     "auto_escape conditions are invalid"),
    ({"auto_escape": {"movement_ft": 5, "conditions": ["grappld"]}},
     "auto_escape names an unknown condition"),
])
def test_the_s1_tail_vocabulary_is_validated_at_load(
    bundle, entry, match,
) -> None:
    payload = {"kind": "effect", "source_ref": "spell:slow", **entry}
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog.from_bundle(
            _with_condition(bundle, "probe_state", payload),
        )


def test_the_new_declarations_alone_make_an_effect(bundle) -> None:
    """No ``attack_modes``: both new keys must ride the fast path."""

    for entry in (
        {"speed_reduction_immune": True},
        {"auto_escape": {"movement_ft": 5, "conditions": ["grappled"]}},
        {"speed_reduction_immune": False},
    ):
        catalog = Dnd2024CombatCatalog.from_bundle(_with_condition(
            bundle, "probe_state",
            {"kind": "effect", "source_ref": "spell:slow", **entry},
        ))
        assert "probe_state" in catalog.effects


# ---------------------------------------------------------------------------
# speed reduction immunity
# ---------------------------------------------------------------------------

def test_speed_reduction_immunity_ignores_halving_and_penalties(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(_with_condition(
        bundle, "freedom_probe",
        {"kind": "effect", "source_ref": "spell:freedom_of_movement",
         "speed_reduction_immune": True},
    ))
    registry = catalog.conditions
    immune = {"freedom_probe": {}}

    assert effective_speed(registry, {"slowed": {}}, 30) == 15
    assert effective_speed(registry, {**immune, "slowed": {}}, 30) == 30
    # Zone-driven halving (area settlement) is the same reduction.
    assert effective_speed(
        registry, {**immune, "slowed": {}}, 30, zone_halved=True,
    ) == 30
    # Negative flat modifiers are reductions too; positive ones still apply.
    assert effective_speed(registry, {**immune, "slowed_10": {}}, 30) == 30
    assert effective_speed(registry, {**immune, "hamstrung": {}}, 30) == 30
    assert effective_speed(registry, {**immune, "long_strider": {}}, 30) == 40
    # Haste's doubling is not a reduction: with the halving gone it stands alone.
    assert effective_speed(
        registry, {**immune, "hasted": {}, "slowed": {}}, 30,
    ) == 60
    assert condition_flags(registry, immune)["speed_reduction_immune"] is True
    assert condition_flags(registry, {"slowed": {}})["speed_reduction_immune"] is False
    # Grappled's Speed 0 is not a reduction the grant undoes.
    assert effective_speed(registry, {**immune, "grappled": {}}, 30) == 0


# ---------------------------------------------------------------------------
# auto escape declaration
# ---------------------------------------------------------------------------

def test_auto_escape_for_is_scoped_to_nonmagical_applications(catalog) -> None:
    registry = catalog.conditions
    held = {"freedom_of_movement": {}}

    assert auto_escape_for(registry, held, "grappled", {"escape_dc": 12}) == {
        "condition": "freedom_of_movement", "movement_ft": 5,
    }
    assert auto_escape_for(registry, held, "restrained", {"escape_dc": 12}) == {
        "condition": "freedom_of_movement", "movement_ft": 5,
    }
    # Only the conditions the grant names.
    assert auto_escape_for(registry, held, "frightened", {"escape_dc": 12}) is None
    # An application that came from a spell is magical and is not covered.
    assert auto_escape_for(
        registry, held, "restrained",
        {"escape_dc": 12, "source_spell_ref": "spell:web"},
    ) is None
    # Without the granting state there is no grant.
    assert auto_escape_for(registry, {}, "grappled", {"escape_dc": 12}) is None


# ---------------------------------------------------------------------------
# Freedom of Movement end to end
# ---------------------------------------------------------------------------

def test_freedom_of_movement_grants_swim_speed_and_terrain_immunity(sheet) -> None:
    engine, instance = _setup(sheet)
    _start(engine, instance)
    before = _view(engine, instance)
    assert before["swim_speed"] == 0

    _cast(engine, instance, "spell:freedom_of_movement", Rolls(), slot_level=4)

    view = _view(engine, instance)
    assert view["swim_speed"] == view["speed"]
    assert view["fly_speed"] == 0

    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    economy = _combat(instance)["economy"]
    assert economy["difficult_terrain_immune"] is True
    assert economy["swim_speed"] == economy["speed"] == view["speed"]


def test_a_spell_cannot_halve_a_freedom_of_movement_holders_speed(sheet) -> None:
    engine, instance = _freedom_combat(sheet)
    base = int(_view(engine, instance)["speed"])
    before_ac = effective_armor_class(
        _view(engine, instance), engine.catalog.conditions,
    )

    # Slow's other penalties still land; only the Speed reduction is refused.
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "slowed", "source_spell_ref": "spell:slow",
        "source_actor_id": "enemy:goblin-1",
    }])

    conditions = _conditions(instance)
    assert condition_flags(
        engine.catalog.conditions, conditions,
    )["speed_halved"] is True
    assert effective_speed(engine.catalog.conditions, conditions, base) == base
    assert effective_armor_class(
        _view(engine, instance), engine.catalog.conditions,
    ) == before_ac - 2

    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    economy = _combat(instance)["economy"]
    assert economy["speed"] == base
    assert economy["movement"] == base
    assert economy["swim_speed"] == base


def test_paralyzed_and_restrained_are_blocked_as_an_immunity(sheet) -> None:
    engine, instance = _freedom_combat(sheet)

    for condition in ("paralyzed", "restrained"):
        events = _gm_condition(engine, instance, condition)
        assert {
            "type": "condition.blocked", "target_id": PLAYER,
            "condition": condition, "reason": "immune",
            "blocked_by": "freedom_of_movement",
            "source_actor_id": "",
        } in events
        assert condition not in _conditions(instance)

    # A condition the spell does not name still lands.
    _gm_condition(engine, instance, "poisoned")
    assert "poisoned" in _conditions(instance)


def test_freedom_of_movement_auto_escapes_a_nonmagical_grapple_for_five_feet(sheet) -> None:
    engine, instance = _freedom_combat(sheet)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "grappled", "escape_dc": 12, "source_actor_id": "enemy:goblin-1",
    }])

    action = _escape_action(engine, instance)
    assert action["condition"] == "grappled"
    assert action["cost"] == "movement"
    assert action["movement_cost"] == 5
    assert action["auto_escape"] == "freedom_of_movement"
    assert action["available"] is True

    before = _combat(instance)["economy"]
    assert before["movement"] == before["speed"]
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="escape", condition="grappled",
    ), SequenceRng([]))
    events = _apply(engine, instance, resolved)

    moved = next(
        row for row in events if row.get("type") == "dnd2024.position.changed"
    )
    assert moved["movement_cost"] == 5
    assert moved["reason"] == "auto_escape"
    removed = next(
        row for row in events if row.get("type") == "condition.removed"
    )
    assert removed["condition"] == "grappled"
    assert removed["reason"] == "auto_escape"
    assert not [row for row in events if row.get("type") == "check.resolved"]
    assert not [
        row for row in events if row.get("type") == "dnd2024.action.spent"
    ]
    economy = _combat(instance)["economy"]
    # The cast already spent this turn's action; the escape spends none of it.
    assert economy["action"] == before["action"] == 0
    assert economy["bonus_action"] == before["bonus_action"] == 1
    assert economy["movement"] == before["movement"] - 5
    assert "grappled" not in _conditions(instance)


def test_auto_escape_covers_a_restrained_that_predates_the_spell(sheet) -> None:
    """Immunity blocks new applications; a restraint already there stays.

    Restrained from a nonmagical source is covered by the 5-foot escape.
    """

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "restrained", "escape_dc": 12,
    }])
    _cast(engine, instance, "spell:freedom_of_movement", Rolls(), slot_level=4)
    assert "restrained" in _conditions(instance)

    action = _escape_action(engine, instance)
    assert action["cost"] == "movement"
    assert action["movement_cost"] == 5
    assert action["auto_escape"] == "freedom_of_movement"

    resolved = engine.resolve_intent(instance, _intent(
        instance, type="escape", condition="restrained",
    ), SequenceRng([]))
    assert resolved["ok"] is True, resolved
    _apply(engine, instance, resolved)
    assert "restrained" not in _conditions(instance)
    assert _combat(instance)["economy"]["movement"] == 25


def test_a_magical_restraint_is_not_auto_escaped(sheet) -> None:
    """Restrained stamped by a spell (Web, Entangle): the action path stays."""

    engine, instance = _setup(sheet)
    _start(engine, instance)
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "restrained", "escape_dc": 12,
        "source_spell_ref": "spell:web",
    }])
    _cast(engine, instance, "spell:freedom_of_movement", Rolls(), slot_level=4)

    action = _escape_action(engine, instance)
    assert action["cost"] == "action"
    assert "auto_escape" not in action

    blocked = engine.resolve_intent(instance, _intent(
        instance, type="escape", condition="restrained",
    ), SequenceRng([]))
    assert blocked["ok"] is False
    assert "escape check must be one of the declared abilities" in blocked["error"]
    assert "restrained" in _conditions(instance)

    # The ordinary check still frees it (spending the action, not movement);
    # the cast spent this turn's action, so wait for the next one.
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    assert _combat(instance)["economy"]["action"] == 1
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="escape", condition="restrained", check="str",
    ), SequenceRng([20]))
    assert resolved["ok"] is True, resolved
    _apply(engine, instance, resolved)
    assert "restrained" not in _conditions(instance)
    assert _combat(instance)["economy"]["action"] == 0


def test_auto_escape_is_offered_for_a_gm_applied_grapple_without_a_dc(sheet) -> None:
    """A nonmagical restraint need not carry an escape DC for the spell to free it."""

    engine, instance = _freedom_combat(sheet)
    _gm_condition(engine, instance, "grappled")
    assert "escape_dc" not in _conditions(instance)["grappled"]

    action = _escape_action(engine, instance)
    assert action["condition"] == "grappled"
    assert action["cost"] == "movement"
    assert action["movement_cost"] == 5
    assert action["auto_escape"] == "freedom_of_movement"
    assert "escape_dc" not in action

    before = _combat(instance)["economy"]["movement"]
    resolved = engine.resolve_intent(instance, _intent(
        instance, type="escape", condition="grappled",
    ), SequenceRng([]))
    assert resolved["ok"] is True, resolved
    _apply(engine, instance, resolved)
    assert "grappled" not in _conditions(instance)
    assert _combat(instance)["economy"]["movement"] == before - 5


def test_auto_escape_needs_the_movement_to_pay_it(sheet) -> None:
    engine, instance = _freedom_combat(sheet)
    assert _move(engine, instance, 30)["ok"] is True
    assert _combat(instance)["economy"]["movement"] == 0
    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": PLAYER,
        "condition": "grappled", "escape_dc": 12,
    }])
    action = _escape_action(engine, instance)
    assert action["available"] is False

    blocked = engine.resolve_intent(instance, _intent(
        instance, type="escape", condition="grappled",
    ), SequenceRng([]))
    assert blocked["ok"] is False
    assert "not enough movement left to escape" in blocked["error"]
    assert "grappled" in _conditions(instance)
