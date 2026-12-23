"""S3b: Goliath Giant Ancestry (six options on one shared pool).

Every assertion drives the real character chain, combat pipeline, reaction
decision handler or rest engine with a deterministic RNG:

* one ``giant_ancestry`` pool sized by Proficiency Bonus and refilled by a
  Long Rest is shared by all six options;
* Cloud stride teleports up to 30 feet (grid: free cell in range; theater:
  ``teleport_distance``), as a Bonus Action, spending one pool use;
* Fire / Frost / Hill Burn are optional on-hit riders: the pool use is never
  spent automatically (human choice, AI finishes the window without spending),
  each hit can pick the rider at most once, and an empty pool offers no row;
* Frost slows the target by 10 feet until the attacker's next turn starts,
  then expiry restores its Speed; Hill knocks Prone only a Large-or-smaller
  target; Fire deals 1d10 fire;
* Stone's endurance is a reaction reducing the hit by 1d12 + Constitution
  (floored at 0); Storm's thunder is a reaction dealing 1d8 thunder to the
  attacker within 60 feet; both spend the reaction and one shared pool use,
  and a defender dropped by the hit does not spend or retaliate.
"""

from __future__ import annotations

from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.player_control import set_control
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.combat.check_modes import effective_speed
from src.rulesets.dnd2024.combat.reaction_spells import HIT_REACTION_DECISION
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import (
    SequenceRng,
    advance,
    goblin,
    monk_instance,
    with_equipment,
)
from test_dnd2024_channel_control import (
    _apply,
    _canonical,
    _capability,
    _combat,
    _end_turn,
    _intent,
    _next_turn,
    _of_type,
    _setup,
    _start,
)
from test_dnd2024_grid_combat import BOARD
from test_dnd2024_species_trait_consumers import _sheet, _view

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")
_REST = Dnd2024RestEngine(_BUNDLE)

_PLAYER = "player:gm"
_ENEMY = "enemy:goblin-1"
_POOL = "giant_ancestry"
_OPTIONS = ("cloud", "fire", "frost", "hill", "stone", "storm")
_TRIGGERS = {
    option: f"species:goliath:{_POOL}_{option}" for option in _OPTIONS
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _goliath(option: str) -> dict:
    return _sheet("goliath", {"giant_ancestry": option})


def _started(sheet: dict, *, enemies: list[dict] | None = None):
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=enemies)
    return engine, instance


def _species(instance) -> dict:
    return _canonical(instance)["resources"].get("species") or {}


def _pool(instance) -> dict:
    return _species(instance)[_POOL]


def _offered(engine, instance, capability_id: str) -> dict | None:
    for action in engine.available_intents(instance, "gm"):
        if (
            action.get("type") == "class_capability"
            and action.get("capability_id") == capability_id
        ):
            return action
    return None


def _cost(entry: dict, kind: str) -> dict:
    for cost in entry.get("costs") or []:
        if cost.get("kind") == kind:
            return cost
    raise AssertionError(f"no {kind} cost in {entry.get('costs')}")


def _grid_start(sheet: dict, positions: dict):
    engine, instance = monk_instance(_RUNTIME, deepcopy(sheet), uid="gm")
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [goblin(position=5)],
        "player_positions": {"gm": 0},
        "board": {**deepcopy(BOARD), "walls": []},
        "spatial_positions": deepcopy(positions),
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _window(instance) -> dict | None:
    return next(
        (
            row for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
            if row.get("kind") == "hit_trigger"
        ),
        None,
    )


def _row(instance, trigger_id: str) -> dict | None:
    window = _window(instance)
    if window is None:
        return None
    return next(
        (
            row for row in window.get("triggers") or []
            if row.get("trigger_id") == trigger_id
        ),
        None,
    )


def _attack(engine, instance, rolls=(15, 4), **extra) -> list[dict]:
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"attack-{ruleset_runtime.state(instance)['version']}",
        "expected_version": int(
            ruleset_runtime.state(instance).get("version", 0) or 0
        ),
        "submitted_by": "gm", "actor_id": _PLAYER,
        "type": "attack", "target_id": _ENEMY,
        "weapon_ref": "item:sickle", **extra,
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _choose(engine, instance, trigger: dict, rolls=()) -> list[dict]:
    window = _window(instance)
    assert window is not None
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"choose-{ruleset_runtime.state(instance)['version']}",
        "expected_version": int(
            ruleset_runtime.state(instance).get("version", 0) or 0
        ),
        "submitted_by": "gm",
        "type": "decision.resolve",
        "decision_id": window["decision_id"],
        "option": "choice", "trigger": trigger,
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    return _apply(engine, instance, resolved)


def _done(engine, instance) -> list[dict]:
    window = _window(instance)
    if window is None:
        return []
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"done-{ruleset_runtime.state(instance)['version']}",
        "expected_version": int(
            ruleset_runtime.state(instance).get("version", 0) or 0
        ),
        "submitted_by": "gm",
        "type": "decision.resolve",
        "decision_id": window["decision_id"], "option": "done",
    }, SequenceRng([]))
    assert resolved["ok"] is True, resolved
    return _apply(engine, instance, resolved)


def _hit_reaction(instance) -> dict:
    return next(
        row
        for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
        if row.get("kind") == HIT_REACTION_DECISION
    )


def _reaction_choices(engine, instance, *, amount: int = 6) -> list[dict]:
    combat = _combat(instance)
    defender = engine._actor_view(instance, combat, _PLAYER)
    attacker = engine._actor_view(instance, combat, _ENEMY)
    return engine._reaction_feature_choices(
        combat, defender, attacker, {"amount": amount}, None,
    )


def _enemy_attack(engine, instance, rolls=(15, 4)) -> list[dict]:
    return _apply(
        engine,
        instance,
        engine.resolve_intent(instance, _intent(
            instance, actor_id=_ENEMY, type="attack",
            target_id=_PLAYER, attack_id="scimitar",
        ), SequenceRng(list(rolls))),
    )


def _hit_player(engine, instance, rolls=(15, 4)) -> list[dict]:
    """End the player's turn, then let the goblin hit the goliath for 1d6+2."""

    _end_turn(engine, instance, _PLAYER)
    return _enemy_attack(engine, instance, rolls)


def _resolve_reaction(engine, instance, feature_id: str, rolls=()) -> list[dict]:
    decision = _hit_reaction(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"reaction-{ruleset_runtime.state(instance)['version']}",
        "expected_version": int(
            ruleset_runtime.state(instance).get("version", 0) or 0
        ),
        "submitted_by": "gm", "type": "decision.resolve",
        "decision_id": decision["decision_id"],
        "option": "feature", "feature_id": feature_id,
    }, SequenceRng(list(rolls)))
    assert resolved["ok"] is True, resolved
    return _apply(engine, instance, resolved)


def _hit_player_reaction_setup(option: str, *, enemy_hp: int = 40):
    sheet = _goliath(option)
    enemy = goblin(hp=enemy_hp)
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[enemy])
    ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] = 1
    return engine, instance


def _con_modifier(instance) -> int:
    return ability_modifier(int(_canonical(instance)["abilities"]["con"]))


def _enemy_hp(instance) -> int:
    return int(_combat(instance)["enemies"]["goblin-1"]["hp"])


# ---------------------------------------------------------------------------
# 1. One shared Proficiency Bonus / Long Rest pool
# ---------------------------------------------------------------------------


def test_all_six_options_share_one_proficiency_bonus_long_rest_pool() -> None:
    for option in _OPTIONS:
        sheet = advance(_RUNTIME, _goliath(option), 5)
        character = sheet["ruleset_character"]
        assert character["derived"]["proficiency_bonus"] == 3
        assert character["resources"]["species"] == {
            "large_form": {
                "current": 1,
                "maximum": 1,
                "source_ref": "species:goliath:large_form",
            },
            _POOL: {
                "current": 3,
                "maximum": 3,
                "source_ref": _TRIGGERS[option],
            },
        }, option


def test_spent_shared_pool_use_survives_advancement_and_refills_on_long_rest() -> None:
    sheet = deepcopy(_goliath("fire"))
    sheet["ruleset_character"]["resources"]["species"][_POOL]["current"] = 1
    advanced = advance(_RUNTIME, sheet, 5)
    assert advanced["ruleset_character"]["resources"]["species"][_POOL] == {
        "current": 2,
        "maximum": 3,
        "source_ref": _TRIGGERS["fire"],
    }

    canonical = deepcopy(advanced["ruleset_character"])
    canonical["resources"]["species"][_POOL]["current"] = 0
    rested = _REST.complete_long_rest(canonical)
    assert _of_type(rested["events"], "restore_species_resource") == [{
        "type": "restore_species_resource",
        "resource_id": _POOL, "before": 0, "after": 3,
    }]
    assert rested["character"]["resources"]["species"][_POOL]["current"] == 3


# ---------------------------------------------------------------------------
# 2. Cloud stride: 30-foot Bonus Action teleport, one pool use
# ---------------------------------------------------------------------------


def test_cloud_stride_teleports_within_thirty_feet_on_the_grid() -> None:
    engine, instance = _grid_start(_goliath("cloud"), {
        _PLAYER: {"x": 1, "y": 1},
        _ENEMY: {"x": 5, "y": 5},
    })
    entry = _offered(engine, instance, "giant_ancestry_cloud")
    assert entry is not None
    assert entry["label"] == "Cloud's Jaunt"
    assert entry["available"] is True
    assert _cost(entry, "bonus_action")["amount"] == 1
    assert _cost(entry, "resource") == {
        "kind": "resource", "name": "Giant Ancestry",
        "amount": 1, "current": 2, "maximum": 2,
    }
    assert _pool(instance)["current"] == 2

    resolved = _capability(
        engine, instance, "giant_ancestry_cloud",
        target_cell={"x": 1, "y": 4},
    )
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent", "actor_id": _PLAYER,
        "resource": "bonus_action", "amount": 1,
    }]
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent", "actor_id": _PLAYER,
        "resource_id": _POOL, "amount": 1,
    }]
    assert _of_type(events, "dnd2024.position.changed") == [{
        "type": "dnd2024.position.changed", "actor_id": _PLAYER,
        "target_cell": {"x": 1, "y": 4}, "forced": True,
    }]
    position = _combat(instance)["spatial_position"][_PLAYER]
    assert (position["x"], position["y"]) == (1, 4)
    assert _pool(instance)["current"] == 1
    # Teleportation is not movement: no opportunity attack decision opens.
    assert ruleset_runtime.state(instance)["combat"]["pending_decisions"] == []


@pytest.mark.parametrize(("target_cell", "code"), [
    ({"x": 11, "y": 8}, "GRID_TELEPORT_OUT_OF_RANGE"),
    ({"x": 5, "y": 5}, "GRID_TELEPORT_CELL_OCCUPIED"),
    ({"x": 1, "y": 1}, "GRID_TELEPORT_NO_DISTANCE"),
])
def test_cloud_stride_refuses_bad_grid_landings(
    target_cell: dict, code: str,
) -> None:
    engine, instance = _grid_start(_goliath("cloud"), {
        _PLAYER: {"x": 1, "y": 1},
        _ENEMY: {"x": 5, "y": 5},
    })
    resolved = _capability(
        engine, instance, "giant_ancestry_cloud", target_cell=target_cell,
    )
    assert resolved["ok"] is False
    assert code in str(resolved.get("error") or ""), resolved
    position = _combat(instance)["spatial_position"][_PLAYER]
    assert (position["x"], position["y"]) == (1, 1)
    assert _pool(instance)["current"] == 2
    assert _combat(instance)["economy"]["bonus_action"] == 1


def test_cloud_stride_theater_teleport_range_and_pool_depletion() -> None:
    engine, instance = _started(_goliath("cloud"))
    combat = _combat(instance)
    base = int(combat["positions"].get(_PLAYER, 0) or 0)

    too_far = _capability(
        engine, instance, "giant_ancestry_cloud", teleport_distance=35,
    )
    assert too_far["ok"] is False
    assert "teleport distance exceeds the spell range" in str(
        too_far.get("error") or ""
    )
    assert int(combat["positions"].get(_PLAYER, 0) or 0) == base
    assert _pool(instance)["current"] == 2

    first = _capability(
        engine, instance, "giant_ancestry_cloud", teleport_distance=15,
    )
    assert first["ok"] is True, first
    events = _apply(engine, instance, first)
    assert _of_type(events, "dnd2024.position.changed") == [{
        "type": "dnd2024.position.changed", "actor_id": _PLAYER,
        "distance": 15, "forced": True,
    }]
    assert int(_combat(instance)["positions"][_PLAYER]) == base + 15
    assert _pool(instance)["current"] == 1

    # 第二次使用在下一回合（附赠动作每回合一次）。
    _next_turn(engine, instance, _PLAYER)
    second = _capability(
        engine, instance, "giant_ancestry_cloud", teleport_distance=-10,
    )
    assert second["ok"] is True, second
    _apply(engine, instance, second)
    assert _pool(instance)["current"] == 0

    _next_turn(engine, instance, _PLAYER)
    assert _offered(engine, instance, "giant_ancestry_cloud") is None
    exhausted = _capability(
        engine, instance, "giant_ancestry_cloud", teleport_distance=5,
    )
    assert exhausted["ok"] is False


# ---------------------------------------------------------------------------
# 3. On-hit riders: Fire, Frost, Hill
# ---------------------------------------------------------------------------


def _rider_setup(option: str, *, enemy: dict | None = None):
    sheet = with_equipment(_RUNTIME, _goliath(option), "item:sickle")
    enemy = enemy or goblin(hp=40)
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[enemy])
    return engine, instance


def test_fire_rider_offers_one_pool_priced_row_and_lands_one_d10_fire() -> None:
    engine, instance = _rider_setup("fire")
    before = _enemy_hp(instance)

    _attack(engine, instance, rolls=(15, 2))
    row = _row(instance, _TRIGGERS["fire"])
    assert row is not None
    assert row["source"] == "species"
    assert row["damage_dice"] == "1d10"
    assert row["damage_types"] == ["fire"]
    assert row["cost"]["resources"] == [{
        "resource_id": _POOL, "amount": 1,
    }]
    # 可选触发：未选择前不扣共享池。
    assert _pool(instance)["current"] == 2

    events = _choose(
        engine, instance, {"trigger_id": _TRIGGERS["fire"]}, rolls=[7],
    )
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent", "actor_id": _PLAYER,
        "resource_id": _POOL, "amount": 1,
    }]
    fire = [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("damage_type") == "fire"
    ]
    assert len(fire) == 1
    assert fire[0]["amount"] == 7
    assert fire[0]["feature_id"] == _TRIGGERS["fire"]
    assert fire[0]["target_id"] == _ENEMY
    slashing = [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
        and event.get("damage_type") == "slashing"
    ]
    base_damage = sum(int(event.get("amount") or 0) for event in slashing)
    assert base_damage > 0
    assert _enemy_hp(instance) == before - base_damage - 7
    assert _pool(instance)["current"] == 1
    # 同一击只结算一次：窗口关闭，没有第二次触发机会。
    assert _window(instance) is None
    assert not any(
        event["type"] == "dnd2024.decision.pending" for event in events
    )


def test_fire_rider_is_never_spent_by_an_ai_hosted_seat() -> None:
    engine, instance = _rider_setup("fire")
    _attack(engine, instance, rolls=(15, 2))
    assert _row(instance, _TRIGGERS["fire"]) is not None

    assert engine.next_automatic_intent(instance) is None
    set_control(instance, "gm", "ai")
    auto = engine.next_automatic_intent(instance)
    assert auto is not None and auto["type"] == "decision.resolve"
    assert auto["option"] == "done"

    resolved = engine.resolve_intent(instance, auto, SequenceRng([]))
    events = _apply(engine, instance, resolved)
    assert _pool(instance)["current"] == 2
    assert not any(
        event["type"] == "dnd2024.class_resource.spent" for event in events
    )
    assert _window(instance) is None


def test_fire_rider_disappears_when_the_shared_pool_is_empty() -> None:
    loadout = deepcopy(with_equipment(_RUNTIME, _goliath("fire"), "item:sickle"))
    loadout["ruleset_character"]["resources"]["species"][_POOL]["current"] = 0
    engine, instance = _setup(loadout)
    _start(engine, instance, enemies=[goblin(hp=40)])

    _attack(engine, instance, rolls=(15, 2))
    assert _window(instance) is None
    assert _pool(instance)["current"] == 0


def test_frost_rider_slows_ten_feet_until_the_attacker_next_turn_starts() -> None:
    engine, instance = _rider_setup("frost")
    enemy = _combat(instance)["enemies"]["goblin-1"]
    base_speed = int(enemy["speed"])

    _attack(engine, instance, rolls=(15, 2))
    row = _row(instance, _TRIGGERS["frost"])
    assert row is not None
    assert row["damage_dice"] == "1d6"
    assert row["damage_types"] == ["cold"]
    assert row["speed_penalty"] == {
        "condition": "goliath_frost_chill",
        "until": "start_of_your_next_turn",
    }

    events = _choose(
        engine, instance, {"trigger_id": _TRIGGERS["frost"]}, rolls=[4],
    )
    cold = [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("damage_type") == "cold"
    ]
    assert len(cold) == 1 and cold[0]["amount"] == 4
    applied = _of_type(events, "condition.applied")
    assert len(applied) == 1
    assert applied[0]["condition"] == "goliath_frost_chill"
    assert applied[0]["duration"] == "attacker_next_turn_start"
    assert applied[0]["source_actor_id"] == _PLAYER

    conditions = _combat(instance)["enemies"]["goblin-1"]["conditions"]
    assert conditions["goliath_frost_chill"]["duration"] == "attacker_next_turn_start"
    assert effective_speed(engine.catalog.conditions, conditions, base_speed) == (
        base_speed - 10
    )
    assert _pool(instance)["current"] == 1

    # 敌人的回合里减速仍在，回到进攻者回合开始才到期并恢复速度。
    _end_turn(engine, instance, _PLAYER)
    assert "goliath_frost_chill" in _combat(instance)["enemies"]["goblin-1"]["conditions"]
    _end_turn(engine, instance, _ENEMY)
    conditions = _combat(instance)["enemies"]["goblin-1"]["conditions"]
    assert "goliath_frost_chill" not in conditions
    assert effective_speed(engine.catalog.conditions, conditions, base_speed) == (
        base_speed
    )


def test_hill_rider_knocks_large_or_smaller_prone_only() -> None:
    large = goblin(hp=40)
    large["size"] = "large"
    engine, instance = _rider_setup("hill", enemy=large)
    _attack(engine, instance, rolls=(15, 2))
    row = _row(instance, _TRIGGERS["hill"])
    assert row is not None
    assert row["damage_dice"] == ""
    assert row["damage_types"] == []
    assert row["condition"] == {
        "code": "prone", "optional": False, "size_at_most": "large",
    }

    events = _choose(engine, instance, {"trigger_id": _TRIGGERS["hill"]})
    applied = _of_type(events, "condition.applied")
    assert len(applied) == 1
    assert applied[0]["condition"] == "prone"
    assert applied[0]["duration"] == "until_stand"
    assert applied[0]["target_id"] == _ENEMY
    assert "prone" in _combat(instance)["enemies"]["goblin-1"]["conditions"]
    assert _pool(instance)["current"] == 1


@pytest.mark.parametrize("size", ["huge", "gargantuan"])
def test_hill_rider_is_absent_against_too_large_targets(size: str) -> None:
    enemy = goblin(hp=40)
    enemy["size"] = size
    engine, instance = _rider_setup("hill", enemy=enemy)
    _attack(engine, instance, rolls=(15, 2))

    assert _row(instance, _TRIGGERS["hill"]) is None
    assert _window(instance) is None
    assert "prone" not in _combat(instance)["enemies"]["goblin-1"].get(
        "conditions", {},
    )
    assert _pool(instance)["current"] == 2


# ---------------------------------------------------------------------------
# 4. Stone endurance and Storm's thunder: on-damaged reactions
# ---------------------------------------------------------------------------


def test_stone_endurance_reduces_the_hit_by_d12_plus_constitution() -> None:
    engine, instance = _hit_player_reaction_setup("stone", enemy_hp=40)
    con_mod = _con_modifier(instance)
    before_hp = int(_canonical(instance)["resources"]["hp"])

    _hit_player(engine, instance, rolls=(15, 4))
    decision = _hit_reaction(instance)
    choice = next(
        row for row in decision["features"]
        if row["feature_id"] == _TRIGGERS["stone"]
    )
    assert choice["effect_kind"] == "damage_reduction"
    assert choice["reduction_dice"] == "1d12"
    assert choice["reduction_ability"] == "con"
    assert choice["resource_id"] == _POOL
    assert choice["source_kind"] == "species"
    assert _pool(instance)["current"] == 2

    events = _resolve_reaction(
        engine, instance, _TRIGGERS["stone"], rolls=[7],
    )
    reduced = next(
        event for event in events if event["type"] == "dnd2024.damage.reduced"
    )
    assert reduced["rolls"] == [7]
    assert reduced["original_amount"] == 6
    assert reduced["reduction"] == max(0, 7 + con_mod)
    assert reduced["final_amount"] == max(0, 6 - (7 + con_mod))
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent", "actor_id": _PLAYER,
        "resource_id": _POOL, "amount": 1,
    }]
    assert any(
        event["type"] == "dnd2024.reaction.spent" and event["actor_id"] == _PLAYER
        for event in events
    )
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0
    assert _pool(instance)["current"] == 1
    assert int(_canonical(instance)["resources"]["hp"]) == (
        before_hp - reduced["final_amount"]
    )


def test_stone_endurance_floors_a_negative_total_at_zero() -> None:
    sheet = deepcopy(_goliath("stone"))
    sheet["ruleset_character"]["abilities"]["con"] = 1
    engine, instance = _setup(sheet)
    _start(engine, instance, enemies=[goblin(hp=40)])
    ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] = 1
    assert _con_modifier(instance) == -5
    before_hp = int(_canonical(instance)["resources"]["hp"])

    _hit_player(engine, instance, rolls=(15, 4))
    events = _resolve_reaction(
        engine, instance, _TRIGGERS["stone"], rolls=[1],
    )
    reduced = next(
        event for event in events if event["type"] == "dnd2024.damage.reduced"
    )
    assert reduced["reduction"] == 0
    assert reduced["final_amount"] == 6
    assert int(_canonical(instance)["resources"]["hp"]) == before_hp - 6
    assert _pool(instance)["current"] == 1


def test_stone_endurance_full_reduction_leaves_no_redirect_window() -> None:
    engine, instance = _hit_player_reaction_setup("stone", enemy_hp=40)
    _hit_player(engine, instance, rolls=(15, 4))
    events = _resolve_reaction(
        engine, instance, _TRIGGERS["stone"], rolls=[12],
    )
    reduced = next(
        event for event in events if event["type"] == "dnd2024.damage.reduced"
    )
    assert reduced["final_amount"] == 0
    assert not any(
        event["type"] == "dnd2024.decision.pending" for event in events
    )
    assert _window(instance) is None
    assert _hit_reactions(instance) == []


def _hit_reactions(instance) -> list[dict]:
    return [
        row for row in ruleset_runtime.state(instance)["combat"]["pending_decisions"]
        if row.get("kind") == HIT_REACTION_DECISION
    ]


def test_storm_retaliates_with_d8_thunder_within_sixty_feet() -> None:
    engine, instance = _hit_player_reaction_setup("storm", enemy_hp=40)
    enemy_before = _enemy_hp(instance)

    _hit_player(engine, instance, rolls=(15, 4))
    decision = _hit_reaction(instance)
    choice = next(
        row for row in decision["features"]
        if row["feature_id"] == _TRIGGERS["storm"]
    )
    assert choice["effect_kind"] == "retaliate_damage"
    assert choice["retaliate_dice"] == "1d8"
    assert choice["retaliate_damage_type"] == "thunder"
    assert choice["resource_id"] == _POOL
    assert choice["source_kind"] == "species"

    events = _resolve_reaction(
        engine, instance, _TRIGGERS["storm"], rolls=[5],
    )
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent", "actor_id": _PLAYER,
        "resource_id": _POOL, "amount": 1,
    }]
    assert any(
        event["type"] == "dnd2024.reaction.spent" and event["actor_id"] == _PLAYER
        for event in events
    )
    thunder = [
        event for event in events
        if event["type"] == "resource.changed"
        and event.get("target_id") == _ENEMY
        and event.get("damage_type") == "thunder"
    ]
    assert len(thunder) == 1
    assert thunder[0]["amount"] == 5
    assert thunder[0]["feature_id"] == _TRIGGERS["storm"]
    assert thunder[0]["source_actor_id"] == _PLAYER
    assert _enemy_hp(instance) == enemy_before - 5
    assert _pool(instance)["current"] == 1
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 0


def test_storm_is_offered_only_within_sixty_feet() -> None:
    engine, instance = _hit_player_reaction_setup("storm", enemy_hp=40)
    combat = _combat(instance)

    def storm_options(distance: int) -> list[dict]:
        combat["positions"][_ENEMY] = distance
        combat["positions"][_PLAYER] = 0
        return [
            row for row in _reaction_choices(engine, instance)
            if row["feature_id"] == _TRIGGERS["storm"]
        ]

    assert len(storm_options(60)) == 1
    assert storm_options(65) == []


def test_storm_reaction_does_not_auto_spend_on_an_ai_hosted_seat() -> None:
    engine, instance = _hit_player_reaction_setup("storm", enemy_hp=40)
    _hit_player(engine, instance, rolls=(15, 4))
    assert _hit_reaction(instance)["features"]

    set_control(instance, "gm", "ai")
    auto = engine.next_automatic_intent(instance)
    assert auto is not None and auto["type"] == "decision.resolve"
    assert auto["option"] == "decline"
    resolved = engine.resolve_intent(instance, auto, SequenceRng([]))
    _apply(engine, instance, resolved)
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1


def test_storm_does_not_spend_or_retaliate_when_the_hit_drops_the_defender() -> None:
    engine, instance = _hit_player_reaction_setup("storm", enemy_hp=40)
    _canonical(instance)["resources"]["hp"] = 3
    enemy_before = _enemy_hp(instance)

    _hit_player(engine, instance, rolls=(15, 4))
    assert _hit_reaction(instance)["features"]
    events = _resolve_reaction(
        engine, instance, _TRIGGERS["storm"], rolls=[5],
    )
    assert not any(
        event["type"] == "dnd2024.reaction.spent" for event in events
    )
    assert not any(
        event["type"] == "dnd2024.class_resource.spent" for event in events
    )
    assert int(_canonical(instance)["resources"]["hp"]) == 0
    assert _enemy_hp(instance) == enemy_before
    assert _pool(instance)["current"] == 2
    assert ruleset_runtime.state(instance)["combat"]["reactions"][_PLAYER] == 1
