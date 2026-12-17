"""S0-SP-MM: Magic Missile fires independent darts, one 1d4+1 each.

No new mode or resolution branch: the spell declares ``target_count: 3``,
``upcast_target_count: 1`` and ``repeat_targets: true`` on
``automatic_damage`` with the per-dart formula ``1d4+1``; the existing
per-target loop resolves each dart as its own automatic damage event
(no attack roll, no save), while the target-limit formula and the
available-spells projection already understand the three keys.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
    _check_mode_shape,
)
from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_die_manipulation import (
    WIZARD_ABILITIES,
    WIZARD_SKILLS,
    _build_sheet,
    canonical,
    cast_result,
    enemy,
    events_of,
    grant,
    new_combat,
    prime_overchannel,
    reject,
    wizard14,
)

LOCALE = "en"
MISSILE = "spell:magic_missile"
G1 = "enemy:goblin-1"
G2 = "enemy:goblin-2"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def wizard(runtime: Dnd2024Runtime) -> dict:
    return _build_sheet(
        runtime, "class:wizard", WIZARD_SKILLS, "equipment_package:wizard_a",
        WIZARD_ABILITIES, 5,
    )


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle(LOCALE)


def _combat(runtime, wizard, enemies=None):
    engine, instance = new_combat(
        runtime, wizard,
        enemies=enemies or [enemy("goblin-1", hp=100), enemy("goblin-2", hp=100)],
    )
    grant(instance, MISSILE)
    return engine, instance


def _cast(engine, instance, targets, *, slot: int = 1, rolls=(), **extra):
    result, rng = cast_result(
        engine, instance, MISSILE, slot, list(targets), rolls=rolls, **extra,
    )
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    return result, rng


def _reject(engine, instance, targets, *, slot: int = 1, **extra) -> str:
    return reject(engine, instance, MISSILE, slot, list(targets), **extra)


def _damages(result: dict, target_id: str | None = None) -> list[dict]:
    return [
        event for event in events_of(result)
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and not event.get("healing")
        and (target_id is None or event.get("target_id") == target_id)
    ]


def _enemy_hp(instance, enemy_id: str = "goblin-1") -> int:
    return int(ruleset_runtime.state(instance)["combat"]["enemies"][enemy_id]["hp"])


def _version(instance) -> int:
    return int(ruleset_runtime.state(instance)["version"])


# ---------------------------------------------------------------------------
# D1–D2: data, shape, loader guards
# ---------------------------------------------------------------------------


def test_magic_missile_loads_as_three_repeatable_darts(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    effect = catalog.spell_effects["magic_missile"]
    assert effect == {
        "mode": "automatic_damage",
        "damage": "1d4+1",
        "damage_type": "force",
        "range_kind": "feet",
        "range": 120,
        "target_count": 3,
        "upcast_target_count": 1,
        "repeat_targets": True,
    }
    _check_mode_shape(effect, "magic_missile")
    assert {"repeat_targets", "upcast_target_count"} <= SPELL_MODE_SHAPES["automatic_damage"].keys


def test_catalog_accepts_the_shipped_magic_missile_shape(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    assert catalog.spell_effects["magic_missile"]["damage"] == "1d4+1"


def _with_missile(bundle, **override):
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["spell_effects"]
    effects["magic_missile"] = {**effects["magic_missile"], **override}
    return replace(bundle, entities=entities)


def test_catalog_still_rejects_non_boolean_repeat_targets(bundle) -> None:
    with pytest.raises(CombatCatalogError, match="magic_missile"):
        Dnd2024CombatCatalog.from_bundle(_with_missile(bundle, repeat_targets="yes"))


def test_automatic_damage_shape_still_refuses_a_foreign_key(bundle) -> None:
    entities = deepcopy(bundle.entities)
    effects = entities["combat_catalog"]["srd_combat_core"]["spell_effects"]
    effects["magic_missile"] = {**effects["magic_missile"], "save": "dex"}
    with pytest.raises(CombatCatalogError, match="magic_missile"):
        Dnd2024CombatCatalog.from_bundle(replace(bundle, entities=entities))


# ---------------------------------------------------------------------------
# T1: target count / upcast / repeat validation
# ---------------------------------------------------------------------------


def test_first_level_accepts_one_to_three_darts_on_any_split(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    # One, two or three entries are legal; duplicates need repeat_targets.
    assert engine.validate_intent(instance, {
        "intent_id": "mm-v1", "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": MISSILE, "slot_level": 1, "target_ids": [G1],
    })["ok"] is True
    assert engine.validate_intent(instance, {
        "intent_id": "mm-v2", "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": MISSILE, "slot_level": 1, "target_ids": [G1, G1, G2],
    })["ok"] is True
    assert _reject(engine, instance, [G1] * 4) == "spell requires 1 to 3 unique targets"
    assert _reject(engine, instance, []) == "spell requires 1 to 3 unique targets"


def test_upcast_slot_adds_one_dart_and_caps_the_list(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    assert _reject(engine, instance, [G1] * 5, slot=2) == "spell requires 1 to 4 unique targets"
    assert engine.validate_intent(instance, {
        "intent_id": "mm-slot2", "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": MISSILE, "slot_level": 2, "target_ids": [G1] * 4,
    })["ok"] is True
    assert _reject(engine, instance, [G1] * 6, slot=3) == "spell requires 1 to 5 unique targets"
    assert engine.validate_intent(instance, {
        "intent_id": "mm-slot3", "type": "cast_spell", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": MISSILE, "slot_level": 3, "target_ids": [G1] * 5,
    })["ok"] is True


def test_duplicate_targets_are_only_allowed_by_repeat_targets(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    grant(instance, "spell:hold_person")
    # 2nd-level hold_person with upcast_target_count:1 in a 3rd-level slot
    # caps at two targets, yet still refuses the same target twice.
    refused = reject(
        engine, instance, "spell:hold_person", 3, [G1, G1],
    )
    assert refused == "spell requires 1 to 2 unique targets"


# ---------------------------------------------------------------------------
# T7 control: item activation repeats only spells that declare repeat_targets
# ---------------------------------------------------------------------------


def test_item_cast_repeats_the_dart_only_for_repeat_targets() -> None:
    from src.rulesets.dnd2024.combat.item_cast import item_cast_events

    calls: list[tuple[dict, bool]] = []

    class _Settler:
        class _Catalog:
            spell_effects = {
                "magic_missile": {"target_count": 3, "repeat_targets": True},
                "bless": {"target_count": 3},
            }

        catalog = _Catalog()

        def _spell_events(self, instance, combat, intent, rng, *, pay_cost):
            calls.append((intent, pay_cost))
            return []

    settler = _Settler()
    item_cast_events(
        settler, None, {}, "player:gm",
        {"spell": "magic_missile"}, "enemy:goblin-1", None,
    )
    item_cast_events(
        settler, None, {}, "player:gm",
        {"spell": "bless"}, "player:ally", None,
    )
    assert calls[0][0]["spell_ref"] == "spell:magic_missile"
    assert calls[0][0]["target_ids"] == ["enemy:goblin-1"] * 3
    assert calls[1][0]["spell_ref"] == "spell:bless"
    assert calls[1][0]["target_ids"] == ["player:ally"]
    assert all(pay_cost is False for _, pay_cost in calls)


# ---------------------------------------------------------------------------
# T2–T4: each dart is its own 1d4+1 automatic damage event
# ---------------------------------------------------------------------------


def test_three_darts_on_one_target_each_roll_their_own_die(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    result, _rng = _cast(engine, instance, [G1, G1, G1], rolls=[1, 4, 2])

    kinds = [event["type"] for event in events_of(result)]
    assert "dnd2024.attack.roll" not in kinds
    assert "dnd2024.save.roll" not in kinds
    cast = next(event for event in events_of(result) if event["type"] == "dnd2024.spell.cast")
    assert cast["target_ids"] == [G1, G1, G1]
    assert cast["slot_level"] == 1

    damages = _damages(result)
    assert len(damages) == 3
    assert [event["amount"] for event in damages] == [2, 5, 3]
    assert [event["rolls"] for event in damages] == [[1], [4], [2]]
    assert all(event["target_id"] == G1 for event in damages)
    assert all(event["damage_type"] == "force" for event in damages)
    assert all(event["critical"] is False for event in damages)
    assert _enemy_hp(instance) == 90


def test_darts_can_be_split_across_targets(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    result, _rng = _cast(
        engine, instance, [G1, G1, G2], rolls=[4, 1, 3],
    )
    damages = _damages(result)
    assert [(event["target_id"], event["amount"]) for event in damages] == [
        (G1, 5), (G1, 2), (G2, 4),
    ]
    assert [event["rolls"] for event in damages] == [[4], [1], [3]]
    assert _enemy_hp(instance, "goblin-1") == 93
    assert _enemy_hp(instance, "goblin-2") == 96


def test_upcast_darts_keep_the_single_dart_formula(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    result, _rng = _cast(engine, instance, [G1] * 4, slot=2, rolls=[1, 2, 3, 4])
    assert [event["amount"] for event in _damages(result)] == [2, 3, 4, 5]
    assert [event["rolls"] for event in _damages(result)] == [[1], [2], [3], [4]]

    engine, instance = _combat(runtime, wizard)
    result, _rng = _cast(engine, instance, [G1] * 5, slot=3, rolls=[4, 3, 2, 1, 4])
    assert [event["amount"] for event in _damages(result)] == [5, 4, 3, 2, 5]


def test_resistance_halves_each_dart_on_its_own(runtime, wizard) -> None:
    resistant = enemy("goblin-1", hp=100)
    resistant["resist_damage_types"] = ["force"]
    engine, instance = _combat(runtime, wizard, enemies=[resistant])
    result, _rng = _cast(engine, instance, [G1, G1, G1], rolls=[4, 3, 2])
    damages = _damages(result)
    # 5 -> 2, 4 -> 2, 3 -> 1: each dart floors on its own, not after summing.
    assert [event["amount"] for event in damages] == [2, 2, 1]
    assert all(event.get("resisted") is True for event in damages)
    assert _enemy_hp(instance) == 95


def test_darts_accumulate_to_defeat_and_victory_once(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard, enemies=[enemy("goblin-1", hp=10)])
    result, _rng = _cast(engine, instance, [G1, G1, G1], rolls=[4, 4, 4])
    damages = _damages(result)
    assert [event["amount"] for event in damages] == [5, 5, 5]
    assert _enemy_hp(instance) == 0
    ended = [
        event for event in events_of(result)
        if event["type"] == "dnd2024.combat.ended" and event.get("reason") == "victory"
    ]
    assert len(ended) == 1
    assert ruleset_runtime.state(instance)["combat"]["status"] == "ended"


# ---------------------------------------------------------------------------
# T8: Overchannel maximizes every dart
# ---------------------------------------------------------------------------


def _usage_events(result: dict) -> list[dict]:
    return [
        event for event in events_of(result)
        if event["type"] == "dnd2024.feature_usage.changed"
    ]


def test_overchannel_maximizes_each_dart(runtime, wizard14) -> None:
    engine, instance = new_combat(
        runtime, wizard14, enemies=[enemy("goblin-1", hp=200)],
    )
    grant(instance, MISSILE)
    result, _rng = _cast(
        engine, instance, [G1, G1, G1], rolls=[1, 2, 3], overchannel=True,
    )
    damages = _damages(result)
    assert [event["amount"] for event in damages] == [5, 5, 5]
    assert all(event["rolls"] == [] for event in damages)
    assert all(event.get("overchannel") is True for event in damages)
    assert not any(event.get("overchannel_cost") for event in events_of(result))
    assert len(_usage_events(result)) == 1


def test_overchannel_maximizes_upcast_darts(runtime, wizard14) -> None:
    engine, instance = new_combat(
        runtime, wizard14, enemies=[enemy("goblin-1", hp=200)],
    )
    grant(instance, MISSILE)
    result, _rng = _cast(
        engine, instance, [G1] * 4, slot=2, rolls=[1, 1, 1, 1], overchannel=True,
    )
    damages = _damages(result)
    assert [event["amount"] for event in damages] == [5, 5, 5, 5]
    assert all(event["rolls"] == [] for event in damages)
    assert len(_usage_events(result)) == 1


def test_overchannel_late_use_still_pays_one_self_damage_cost(runtime, wizard14) -> None:
    engine, instance = new_combat(
        runtime, wizard14, enemies=[enemy("goblin-1", hp=200)],
    )
    grant(instance, MISSILE)
    prime_overchannel(instance)
    before = int(canonical(instance)["resources"]["hp"])
    result, _rng = _cast(
        engine, instance, [G1, G1, G1], rolls=[3, 4], overchannel=True,
    )
    costs = [event for event in events_of(result) if event.get("overchannel_cost")]
    assert len(costs) == 1
    assert costs[0]["amount"] == 7  # 2d12 for a 1st-level cast, once per cast
    assert int(canonical(instance)["resources"]["hp"]) == before - 7


# ---------------------------------------------------------------------------
# T11: available-spells projection
# ---------------------------------------------------------------------------


def test_projection_declares_three_darts_and_one_more_per_slot(runtime, wizard) -> None:
    engine, instance = _combat(runtime, wizard)
    action = next(
        row for row in engine.available_intents(instance, "gm")
        if row["type"] == "cast_spell"
    )
    row = next(item for item in action["spells"] if item["spell_ref"] == MISSILE)
    assert row["mode"] == "automatic_damage"
    assert row["target_count"] == 3
    assert row["upcast_target_count"] == 1
    assert row["repeat_targets"] is True
    assert row["target_side"] == "enemy"
    assert row["available_slot_levels"] == [1, 2, 3]


# ---------------------------------------------------------------------------
# Twinned Spell: upcast adds a dart, so Twinned increases the effective level
# ---------------------------------------------------------------------------


def test_twinned_spell_adds_a_fourth_dart_at_first_level() -> None:
    from test_dnd2024_metamagic import _cast as metamagic_cast, _sorcerer, _state

    engine, instance = _sorcerer(
        level=10, known=("twinned_spell",), extra_spells=(MISSILE,),
    )
    result = metamagic_cast(engine, instance, {
        "intent_id": "mm-twinned", "type": "cast_spell", "spell_ref": MISSILE,
        "slot_level": 1, "target_ids": [G1] * 4,
        "metamagic": [{"option_id": "twinned_spell"}],
    }, rolls=[1, 2, 3, 4])
    assert result["ok"] is True, result
    damages = _damages(result)
    assert [event["amount"] for event in damages] == [2, 3, 4, 5]
    assert any(
        event["type"] == "dnd2024.spell.slot_spent"
        for event in events_of(result)
    )
