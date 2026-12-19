"""S0-MV S1: the speed vocabulary a carried state can declare, and where it lands.

Two carriers, one question.  A condition now says what it does to the holder's
legs (``speed_doubled``, ``speed_grants``, ``difficult_terrain_immune``) and to
the holder's AC (``armor_class_bonus``); the turn's economy snapshot and the
actor view carry the answer to every reader (``effective_speed``, terrain
pricing, the fly speed the table shows).  ``fly`` is the first shipped user of
the vocabulary, and ``shield_of_faith`` is the first AC bonus that comes from a
declaration instead of a condition name checked by hand.

What is pinned beyond the happy path:

* invalid declarations are refused at load time, not silently ignored;
* a speed grant without ``attack_modes`` still counts as an effect (the fast
  path in the catalog must know every new key);
* multipliers follow the D&D multiplier rule -- doubled and halved cancel once
  rather than multiplying; ``speed_zero`` still overrides everything;
* a player's turn snapshot carries the speed types terrain prices
  (``fly_speed`` / ``swim_speed`` / ``difficult_terrain_immune``), old snapshots
  without the new keys still read as walking, and another actor's economy is
  never this actor's legs;
* Fly changes the view and the next turn's budget, not the turn it was cast in,
  and ends when concentration moves on.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.rulesets.dnd2024.combat import terrain as terrain_rules
from src.rulesets.dnd2024.combat.catalog import (
    CombatCatalogError,
    Dnd2024CombatCatalog,
)
from src.rulesets.dnd2024.combat.check_modes import (
    condition_flags,
    condition_granted_speed,
    condition_speed_grants,
    effective_speed,
    economy_speed_fields,
)
from src.rulesets.dnd2024.combat.reaction_spells import effective_armor_class
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from test_dnd2024_channel_control import (
    _conditions,
    _paladin_sheet,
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


def _caster_sheet(bundle, prepared: list[str]) -> dict:
    sheet = _paladin_sheet(bundle, 9)
    sheet["ruleset_character"]["spellcasting"]["class"]["prepared_spell_refs"] = list(prepared)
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


def _economy(**overrides) -> dict:
    return {
        "actor_id": PLAYER, "speed": 30, "fly_speed": 0, "swim_speed": 0,
        "difficult_terrain_immune": False, **overrides,
    }


# --- declarations and load-time validation ---------------------------------

def test_fly_and_shield_of_faith_are_declared_as_condition_effects(bundle) -> None:
    catalog = Dnd2024CombatCatalog.from_bundle(bundle)
    assert catalog.spell_effects["fly"]["condition"] == "fly"
    assert catalog.effects["fly"]["speed_grants"] == [{"mode": "fly", "feet": 60}]
    assert catalog.effects["shield_of_faith"]["armor_class_bonus"] == 2


@pytest.mark.parametrize(("entry", "match"), [
    ({"speed_grants": []}, "speed_grants must be a non-empty array"),
    ({"speed_grants": [{"mode": "fly", "feet": 60, "hover": True}]}, "speed_grant has unknown fields"),
    ({"speed_grants": [{"mode": "climb", "feet": 30}]}, "speed_grant mode is invalid"),
    ({"speed_grants": [{"mode": "fly", "feet": 60}, {"mode": "fly", "feet": 30}]}, "speed_grant mode is duplicated"),
    ({"speed_grants": [{"mode": "fly"}]}, "needs exactly one of feet or equal_to"),
    ({"speed_grants": [{"mode": "fly", "feet": 60, "equal_to": "speed"}]}, "needs exactly one of feet or equal_to"),
    ({"speed_grants": [{"mode": "fly", "feet": 0}]}, "speed_grant feet is invalid"),
    ({"speed_grants": [{"mode": "fly", "feet": True}]}, "speed_grant feet is invalid"),
    ({"speed_grants": [{"mode": "swim", "equal_to": "walk"}]}, "speed_grant equal_to is invalid"),
    ({"armor_class_bonus": 0}, "armor class bonus is invalid"),
    ({"armor_class_bonus": 11}, "armor class bonus is invalid"),
    ({"armor_class_bonus": True}, "armor class bonus is invalid"),
    ({"speed_doubled": "yes"}, "condition flag must be a boolean"),
    ({"difficult_terrain_immune": 1}, "condition flag must be a boolean"),
])
def test_the_speed_vocabulary_is_validated_at_load(bundle, entry, match) -> None:
    payload = {"kind": "effect", "source_ref": "spell:fly", **entry}
    with pytest.raises(CombatCatalogError, match=match):
        Dnd2024CombatCatalog.from_bundle(
            _with_condition(bundle, "probe_state", payload),
        )


def test_speed_or_armour_declarations_alone_make_an_effect(bundle) -> None:
    """No ``attack_modes``: the fast path must accept every new declaration key."""

    catalog = Dnd2024CombatCatalog.from_bundle(_with_condition(bundle, "probe_state", {
        "kind": "effect", "source_ref": "spell:fly",
        "speed_grants": [{"mode": "swim", "equal_to": "speed"}],
        "speed_doubled": True,
        "difficult_terrain_immune": True,
        "armor_class_bonus": 2,
    }))
    entry = catalog.effects["probe_state"]
    assert entry["speed_grants"] == [{"mode": "swim", "equal_to": "speed"}]
    assert entry["speed_doubled"] is True


# --- the interpreter -------------------------------------------------------

def test_speed_multipliers_follow_the_multiplier_rule() -> None:
    registry = {
        "longstrider": {"speed_modifier": 10},
        "slowed": {"speed_modifier": -10},
        "hasted": {"speed_doubled": True},
        "halved": {"speed_halved": True},
        "paralyzed": {"speed_zero": True},
    }
    assert effective_speed(registry, {"longstrider": {}}, 30) == 40
    assert effective_speed(registry, {"longstrider": {}, "hasted": {}}, 30) == 80
    # 翻倍与减半各作用一次、彼此抵消，不相乘回原值。
    assert effective_speed(registry, {"hasted": {}, "halved": {}}, 30) == 30
    assert effective_speed(registry, {"hasted": {}}, 30, zone_halved=True) == 30
    # 多个减半来源仍只折半一次；speed_zero 压倒乘数。
    assert effective_speed(registry, {"halved": {}}, 30, zone_halved=True) == 15
    assert effective_speed(registry, {"hasted": {}, "paralyzed": {}}, 30) == 0


def test_condition_flags_surface_the_new_speed_facts() -> None:
    registry = {
        "hasted": {"speed_doubled": True},
        "freedom": {"difficult_terrain_immune": True},
    }
    flags = condition_flags(registry, {"hasted": {}})
    assert flags["speed_doubled"] is True
    assert flags["difficult_terrain_immune"] is False
    flags = condition_flags(registry, {"freedom": {}})
    assert flags["difficult_terrain_immune"] is True
    assert flags["speed_doubled"] is False


def test_speed_grants_resolve_equal_to_speed_and_take_the_highest() -> None:
    registry = {
        "swimmer": {"speed_grants": [{"mode": "swim", "equal_to": "speed"}]},
        "flyer": {"speed_grants": [{"mode": "fly", "feet": 60}]},
        "slower_wings": {"speed_grants": [{"mode": "fly", "feet": 30}]},
        "longstrider": {"speed_modifier": 10},
    }
    grants = condition_speed_grants(
        registry, {"swimmer": {}, "flyer": {}, "slower_wings": {}}, speed=40,
    )
    assert grants == {"swim": 40, "fly": 60}
    assert condition_granted_speed(
        registry, {"swimmer": {}, "longstrider": {}}, 30, "swim",
    ) == 40
    assert condition_granted_speed(
        registry, {"flyer": {}, "slower_wings": {}}, 30, "fly",
    ) == 60


def test_economy_speed_fields_snapshot_the_turn_facts() -> None:
    registry = {
        "swimmer": {"speed_grants": [{"mode": "swim", "equal_to": "speed"}]},
        "flyer": {"speed_grants": [{"mode": "fly", "feet": 60}]},
        "freedom": {"difficult_terrain_immune": True},
    }
    player = {"actor_id": PLAYER, "speed": 30, "swim_speed": 10, "fly_speed": 0}
    fields = economy_speed_fields(registry, {"swimmer": {}}, speed=30, actor=player)
    assert fields == {
        "swim_speed": 30, "fly_speed": 0, "difficult_terrain_immune": False,
    }
    fields = economy_speed_fields(
        registry, {"flyer": {}, "freedom": {}}, speed=30, actor=player,
    )
    assert fields["fly_speed"] == 60
    assert fields["difficult_terrain_immune"] is True
    enemy = {"actor_id": "enemy:x", "speeds": {"walk": 10, "fly": 40, "swim": 20}}
    fields = economy_speed_fields(registry, {"swimmer": {}}, speed=30, actor=enemy)
    assert fields["fly_speed"] == 40
    assert fields["swim_speed"] == 30


# --- terrain reads the turn snapshot, not a guess --------------------------

def test_a_player_flies_only_when_the_snapshot_says_so() -> None:
    def state(economy):
        return {"economy": economy, "enemies": {}}

    assert terrain_rules.movement_mode_of(state(_economy()), PLAYER) == "walk"
    assert terrain_rules.movement_mode_of(state(_economy(fly_speed=30)), PLAYER) == "fly"
    # 慢于步行的飞行不资助预算（statblock.movement_mode 的同一规则）。
    assert terrain_rules.movement_mode_of(state(_economy(fly_speed=20)), PLAYER) == "walk"
    assert terrain_rules.movement_mode_of(
        state(_economy(actor_id="player:other", fly_speed=60)), PLAYER,
    ) == "walk"


def test_an_old_snapshot_without_the_new_fields_is_still_landbound() -> None:
    combat = {
        "economy": {"actor_id": PLAYER, "speed": 30},
        "enemies": {},
    }
    assert terrain_rules.movement_mode_of(combat, PLAYER) == "walk"
    assert terrain_rules.swim_speed_of(combat, PLAYER) == 0
    assert terrain_rules.difficult_terrain_immune(combat, PLAYER) is False


def test_another_actors_snapshot_is_not_this_actors_legs() -> None:
    combat = {
        "economy": _economy(
            actor_id="player:other", fly_speed=60, swim_speed=40,
            difficult_terrain_immune=True,
        ),
        "enemies": {},
    }
    assert terrain_rules.movement_mode_of(combat, PLAYER) == "walk"
    assert terrain_rules.swim_speed_of(combat, PLAYER) == 0
    assert terrain_rules.difficult_terrain_immune(combat, PLAYER) is False
    assert terrain_rules.movement_mode_of(combat, "player:other") == "fly"
    assert terrain_rules.swim_speed_of(combat, "player:other") == 40


def test_a_muddy_turn_snapshot_prices_a_flying_player_as_flying() -> None:
    """The gate and the event price the same economy snapshot terrain reads."""

    from test_dnd2024_combat import _set_turn
    from test_dnd2024_difficult_terrain import (
        _charged, _combat as terrain_combat, _combat_state, _grease,
        _walk_ok, RUNTIME,
    )
    from dnd2024_monk_common import monk_draft

    sheet = RUNTIME.finalize_character(None, monk_draft(RUNTIME))
    engine, instance = terrain_combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)
    combat = _combat_state(instance)
    combat["economy"]["fly_speed"] = int(combat["economy"]["speed"])
    assert terrain_rules.movement_mode_of(combat, PLAYER) == "fly"

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 20


def test_a_mover_immune_to_difficult_terrain_pays_the_flat_price() -> None:
    from test_dnd2024_combat import _set_turn
    from test_dnd2024_difficult_terrain import (
        _charged, _combat as terrain_combat, _combat_state, _grease,
        _walk_ok, RUNTIME,
    )
    from dnd2024_monk_common import monk_draft

    sheet = RUNTIME.finalize_character(None, monk_draft(RUNTIME))
    engine, instance = terrain_combat(sheet, player_cell=(3, 4))
    _grease(engine, instance)
    _set_turn(engine, instance, PLAYER)
    combat = _combat_state(instance)
    combat["economy"]["difficult_terrain_immune"] = True
    assert terrain_rules.difficult_terrain_extra_ft(
        combat, PLAYER, {"x": 7, "y": 4},
    ) == 0

    batch = _walk_ok(engine, instance, PLAYER, (7, 4))

    assert _charged(batch) == 20


def test_a_shaped_druids_flying_form_projects_its_fly_speed() -> None:
    """The legs a form wears replace the character's: flight funds the budget."""

    from src.engine.modules import ruleset_runtime
    from test_dnd2024_form_panel import (
        _druid_combat, _wolf_entry, wild_shape_state,
    )

    engine, instance, _rng = _druid_combat(2)
    character = instance.get_character_sheet("gm")["ruleset_character"]
    payload = wild_shape_state(_wolf_entry(), druid_level=2, beast_spells=False).as_payload()
    payload["form_ref"] = "eagle"
    character.setdefault("forms", {})["active"] = payload
    combat = ruleset_runtime.state(instance)["combat"]

    view = engine._actor_view(instance, combat, PLAYER)

    assert view["form_ref"] == "eagle"
    assert int(view["speed"]) == 10
    assert view["fly_speed"] == 60
    economy = engine._fresh_economy(view)
    assert economy["fly_speed"] == 60
    assert economy["speed"] == 60, "飞行形态的预算由更快的飞行速度出资"
    assert economy["movement"] == 60
    assert terrain_rules.movement_mode_of(
        {"economy": economy, "enemies": {}}, PLAYER,
    ) == "fly"


# --- Fly end to end --------------------------------------------------------

def test_fly_grants_flight_on_the_next_turn_and_ends_with_concentration(bundle) -> None:
    sheet = _caster_sheet(bundle, ["spell:fly", "spell:blur"])
    engine, instance = _setup(sheet)
    _start(engine, instance)
    start = _combat(instance)["economy"]
    assert start["speed"] > 0
    assert start["fly_speed"] == 0

    _cast(engine, instance, "spell:fly", Rolls(), slot_level=3)

    assert "fly" in _conditions(instance)
    assert _view(engine, instance)["fly_speed"] == 60
    # 与 longstrider 同一条快照规则：施法当回合的预算不变。
    current = _combat(instance)["economy"]
    assert current["speed"] == start["speed"]
    assert current["movement"] == start["movement"]
    assert current["fly_speed"] == 0

    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())

    next_turn = _combat(instance)["economy"]
    assert next_turn["actor_id"] == PLAYER
    assert next_turn["fly_speed"] == 60
    # 飞行速度 60 资助这一回合的移动预算（与怪物 statblock 的 max(walk, fly) 同口径）。
    assert next_turn["speed"] == max(start["speed"], 60)
    assert next_turn["movement"] == next_turn["speed"]
    assert terrain_rules.movement_mode_of(_combat(instance), PLAYER) == "fly"

    # 换一个专注法术：旧专注的 Fly 随之结束，下一回合回到步行。
    _cast(engine, instance, "spell:blur", Rolls(), slot_level=2)
    assert "fly" not in _conditions(instance)
    assert _view(engine, instance)["fly_speed"] == 0
    _end_turn(engine, instance, PLAYER, Rolls())
    _advance_to(engine, instance, PLAYER, Rolls())
    after = _combat(instance)["economy"]
    assert after["fly_speed"] == 0
    assert after["speed"] == start["speed"]
    assert after["movement"] == after["speed"]
    assert terrain_rules.movement_mode_of(_combat(instance), PLAYER) == "walk"


# --- Shield of Faith is a declaration, not a condition name ----------------

def test_shield_of_faith_stamps_its_ac_bonus_from_the_catalog(bundle) -> None:
    sheet = _caster_sheet(bundle, ["spell:shield_of_faith"])
    engine, instance = _setup(sheet)
    _start(engine, instance)
    before = effective_armor_class(_view(engine, instance), engine.catalog.conditions)

    _cast(engine, instance, "spell:shield_of_faith", Rolls(), slot_level=1)

    applied = _conditions(instance)["shield_of_faith"]
    assert applied["armor_class_bonus"] == 2
    after = effective_armor_class(_view(engine, instance), engine.catalog.conditions)
    assert after == before + 2
    # 旧存档空实例靠目录声明补回；新实例自带数字，不再回查目录。
    old = {
        "actor_id": "old", "armor_class": 12,
        "conditions": {"shield_of_faith": {}},
    }
    assert effective_armor_class(old) == 12
    assert effective_armor_class(old, engine.catalog.conditions) == 14
    old["conditions"]["shield_of_faith"] = {"armor_class_bonus": 2}
    assert effective_armor_class(old) == 14
