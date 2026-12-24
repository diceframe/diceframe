"""S5 Dragonborn Breath Weapon and Halfling Luck.

Breath Weapon replaces exactly one attack of the Attack action with a 15-foot
Cone or 30-foot Line (5 feet wide) of the ancestry's damage type: DEX save vs
8 + CON + PB, 1d10 at level 1 and 2d10/3d10/4d10 at 5/11/17, half damage on a
success, and a Proficiency Bonus pool restored on a Long Rest.

Halfling Luck reuses the S2-HI post-roll window pipeline: a natural 1 on a
D20 Test may reroll the die and must use the new face, without spending Heroic
Inspiration.  Heroic Inspiration and Luck windows for the same roll are
mutually exclusive; resolving either clears the other and the new face never
chains another window.
"""

from __future__ import annotations

from copy import deepcopy

from src.engine.modules import ruleset_runtime
from src.localization.messages import t
from src.engine.player_control import set_control
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.species_rules import (
    SpeciesTraitResolver,
    breath_weapon_dice,
)
from src.rulesets.dnd2024.combat.check_windows import CHECK_WINDOW_DECISION
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, advance, goblin, with_equipment
from test_dnd2024_combat import _companion, _instance_with_sheet, _seed_companion
from test_dnd2024_save_actions import _action, _enemy as _save_enemy
from test_dnd2024_species_trait_consumers import _sheet

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")
_REST = Dnd2024RestEngine(_BUNDLE)

_PLAYER = "player:gm"
_ENEMY = "enemy:goblin-1"

_ANCESTRY_TYPES = {
    "black": "acid",
    "blue": "lightning",
    "brass": "fire",
    "bronze": "lightning",
    "copper": "acid",
    "gold": "fire",
    "green": "poison",
    "red": "fire",
    "silver": "cold",
    "white": "cold",
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _canon(instance, uid: str = "gm") -> dict:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _state(instance) -> dict:
    return ruleset_runtime.state(instance)


def _submit(engine, instance, intent: dict, rng) -> dict:
    resolved = engine.resolve_intent(instance, intent, rng)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]


def _reject(engine, instance, intent: dict) -> str:
    resolved = engine.resolve_intent(instance, intent, SequenceRng([]))
    assert resolved["ok"] is False, resolved
    return str(resolved.get("error") or "")


def _of_type(events: list[dict] | dict, event_type: str) -> list[dict]:
    rows = events["events"] if isinstance(events, dict) else events
    return [event for event in rows if event.get("type") == event_type]


def _pending_events(events: list[dict] | dict) -> list[dict]:
    rows = events["events"] if isinstance(events, dict) else events
    return [event for event in rows if event.get("type") == "dnd2024.decision.pending"]


def _pending(events: list[dict] | dict) -> dict | None:
    rows = _pending_events(events)
    return rows[0] if rows else None


def _started(sheet: dict, *, enemies: list[dict] | None = None,
             rolls: tuple[int, ...] = (20, 1)):
    engine, instance = _instance_with_sheet(deepcopy(sheet))
    batch = _submit(engine, instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": enemies if enemies is not None else [goblin(hp=40)],
    }, SequenceRng(list(rolls)))
    return engine, instance, batch


def _capability_intent(
    instance, capability_id: str, *, shape: str | None = "cone_15",
    direction_deg: float | None = 0.0, area_origin: dict | None = None,
    target_ids: list[str] | None = None, target_id: str | None = None,
    actor_id: str = _PLAYER, submitted_by: str = "gm",
    intent_id: str = "cap-intent-1",
) -> dict:
    intent: dict = {
        "intent_id": intent_id, "type": "class_capability",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": submitted_by, "actor_id": actor_id,
        "capability_id": capability_id,
    }
    if shape is not None:
        intent["shape"] = shape
    if direction_deg is not None:
        intent["direction_deg"] = direction_deg
    if area_origin is not None:
        intent["area_origin"] = dict(area_origin)
    if target_ids is not None:
        intent["target_ids"] = list(target_ids)
    if target_id is not None:
        intent["target_id"] = target_id
    return intent


def _grid_started(
    sheet: dict, enemy_cells: list[tuple[int, int]], *,
    caster_cell: tuple[int, int] = (6, 10),
    ally_cells: list[tuple[int, int]] | None = None,
    rolls: tuple[int, ...] = (20, 1),
):
    """The same sheet in a grid fight with player and enemies on cells."""

    engine, instance = _instance_with_sheet(deepcopy(sheet))
    ally_cells = list(ally_cells or [])
    if ally_cells:
        _seed_companion(instance, _companion("mira", "Mira", hp=20))
    _submit(engine, instance, {
        "intent_id": "start-grid", "type": "combat.start",
        "expected_version": 0, "submitted_by": "gm",
        "enemies": [
            {**goblin(hp=40), "id": f"goblin-{index + 1}", "name": f"Goblin {index + 1}"}
            for index in range(len(enemy_cells))
        ],
    }, SequenceRng(list(rolls)))
    combat = _state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:breath", "width": 30, "height": 24, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    positions = {
        _PLAYER: caster_cell,
        **{
            f"enemy:goblin-{index + 1}": cell
            for index, cell in enumerate(enemy_cells)
        },
        **{
            f"companion:mira-{index + 1}" if len(ally_cells) > 1 else "companion:mira": cell
            for index, cell in enumerate(ally_cells)
        },
    }
    combat["spatial_position"] = {
        actor_id: {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}
        for actor_id, (x, y) in positions.items()
    }
    return engine, instance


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


def _dragon(option: str = "red", level: int = 1) -> dict:
    sheet = _sheet("dragonborn", {"draconic_ancestry": option})
    if level > 1:
        sheet = advance(_RUNTIME, sheet, level)
    return sheet


def _halfling_sheet(*items: str) -> dict:
    sheet = _sheet("halfling")
    if items:
        sheet = with_equipment(_RUNTIME, sheet, *items)
    return sheet


def _attack_intent(instance, *, weapon_ref: str = "item:shortsword",
                   actor_id: str = _PLAYER, target_id: str = _ENEMY,
                   intent_id: str = "attack-1") -> dict:
    return {
        "intent_id": intent_id, "type": "attack",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm", "actor_id": actor_id, "target_id": target_id,
        "weapon_ref": weapon_ref,
    }


def _decision_intent(
    instance, decision: dict, option: str, *, die_index: int | None = None,
    submitted_by: str = "gm", intent_id: str | None = None,
) -> dict:
    intent = {
        "intent_id": intent_id or f"decide-{option}-{decision['decision_id']}",
        "type": "decision.resolve",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": submitted_by,
        "decision_id": decision["decision_id"],
        "option": option,
    }
    if die_index is not None:
        intent["die_index"] = die_index
    return intent


def _grant_hi(instance, uid: str = "gm", source: str = "heroic_warrior") -> None:
    sheet = instance.get_character_sheet(uid)
    sheet["ruleset_character"]["heroic_inspiration"] = {
        "granted": True, "source": source,
    }
    instance.set_character_sheet(uid, sheet)


def _goblin_pair() -> list[dict]:
    first = goblin(hp=40, position=5)
    second = {**deepcopy(first), "id": "goblin-2", "name": "Goblin 2", "position": 8}
    return [first, second]


# ---------------------------------------------------------------------------
# 1. Breath Weapon: projection, ancestry binding, level scaling
# ---------------------------------------------------------------------------


def test_breath_weapon_capability_projects_shape_payload_and_pool() -> None:
    engine, instance, _ = _started(_dragon("red"))
    entry = _offered(engine, instance, "breath_weapon_red")
    assert entry is not None
    assert entry["label"] == "Breath Weapon"
    assert entry["target_kind"] == "none"
    assert entry["requires_target"] is False
    assert "targets" not in entry
    assert entry["payload"] == {
        "kind": "shape", "field": "shape",
        "options": ["cone_15", "line_30"],
        "shapes": {
            "cone_15": {"shape": "cone", "size_ft": 15},
            "line_30": {"shape": "line", "length_ft": 30, "width_ft": 5},
        },
    }
    assert _cost(entry, "resource") == {
        "kind": "resource", "name": "Breath Weapon",
        "amount": 1, "current": 2, "maximum": 2,
    }


def test_every_ancestry_binds_its_own_breath_damage_type_and_shapes() -> None:
    resolver = SpeciesTraitResolver(_BUNDLE)
    for option, expected in _ANCESTRY_TYPES.items():
        sheet = _sheet("dragonborn", {"draconic_ancestry": option})
        profile = resolver.breath_weapon_profile(sheet["ruleset_character"])
        assert profile is not None, option
        assert profile["source_ref"] == f"species:dragonborn:breath_weapon_{option}"
        assert profile["damage_type"] == expected, option
        assert profile["shapes"] == ["cone_15", "line_30"]
        assert profile["dice"] == "1d10"
        assert profile["uses"] == {
            "resource_id": "breath_weapon",
            "maximum": "proficiency_bonus",
            "recovery": "long_rest",
        }


def test_breath_dice_follow_total_level_including_multiclass() -> None:
    resolver = SpeciesTraitResolver(_BUNDLE)
    expected = {1: "1d10", 4: "1d10", 5: "2d10", 10: "2d10",
                11: "3d10", 16: "3d10", 17: "4d10", 20: "4d10"}
    for level, dice in expected.items():
        assert breath_weapon_dice(level) == dice
        character = {
            "identity": {"species_ref": "species:dragonborn"},
            "build": {
                "level": level,
                "species_choice_answers": {"draconic_ancestry": "gold"},
            },
        }
        profile = resolver.breath_weapon_profile(character)
        assert profile is not None and profile["dice"] == dice, level
    multiclass = {
        "identity": {"species_ref": "species:dragonborn"},
        "build": {
            "class_levels": [
                {"class_ref": "class:monk", "level": 6},
                {"class_ref": "class:fighter", "level": 5},
            ],
            "species_choice_answers": {"draconic_ancestry": "gold"},
        },
    }
    profile = resolver.breath_weapon_profile(multiclass)
    assert profile is not None
    assert profile["dice"] == "3d10"
    assert profile["damage_type"] == "fire"


# ---------------------------------------------------------------------------
# 2. Breath Weapon: attack replacement, save, damage, pool
# ---------------------------------------------------------------------------


def test_breath_weapon_replaces_one_attack_not_the_whole_action() -> None:
    engine, instance, _ = _started(_dragon("red", level=5))
    canonical = _canon(instance)
    expected_dc = 8 + ability_modifier(int(canonical["abilities"]["con"])) + 3

    batch = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15",
    ), SequenceRng([1, 7, 8]))
    checks = _of_type(batch, "check.resolved")
    assert len(checks) == 1
    check = checks[0]
    assert check["kind"] == "saving_throw"
    assert check["actor_id"] == _ENEMY
    assert check["source_actor_id"] == _PLAYER
    assert check["ability"] == "dex"
    assert check["target"] == expected_dc
    assert check["success"] is False
    assert check["breath_weapon_shape"] == "cone_15"
    area = check["breath_weapon_area"]
    assert area["shape"] == "cone"
    assert area["size_ft"] == 15
    assert area["origin_mode"] == "center"
    assert area["projection"] == "theater_1d"
    assert area["direction_deg"] == 0.0
    assert check["breath_weapon_damage_type"] == "fire"
    assert check["breath_weapon_dice"] == "2d10"
    assert check["breath_weapon_dc"] == expected_dc
    assert check["source_action"] == "breath_weapon"
    assert check["feature_id"] == "species:dragonborn:breath_weapon_red"
    assert check["rule_id"] == "breath_weapon_red"

    damage = _of_type(batch, "resource.changed")[-1]
    assert damage["target_id"] == _ENEMY
    assert damage["damage_type"] == "fire"
    assert damage["rolls"] == [7, 8]
    assert damage["amount"] == 15
    assert damage["delta"] == -15
    assert damage["source_actor_id"] == _PLAYER
    assert damage["feature_id"] == "species:dragonborn:breath_weapon_red"
    assert damage["rule_id"] == "breath_weapon_red"

    combat = _state(instance)["combat"]
    assert combat["enemies"]["goblin-1"]["hp"] == 40 - 15
    assert combat["economy"]["action"] == 0
    # Extra Attack's second attack is still available; breath replaced one.
    assert combat["economy"]["attacks_remaining"] == 1
    assert any(
        action.get("type") == "attack"
        for action in engine.available_intents(instance, "gm")
    )
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 2

    # The second attack can be another breath with the other shape; a save
    # halves the rolled dice (2d10 -> 10 -> 5).
    second = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="line_30",
        intent_id="cap-intent-2",
    ), SequenceRng([20, 5, 5]))
    second_check = _of_type(second, "check.resolved")[0]
    assert second_check["success"] is True
    assert second_check["breath_weapon_shape"] == "line_30"
    line_area = second_check["breath_weapon_area"]
    assert line_area["shape"] == "line"
    assert line_area["length_ft"] == 30
    assert line_area["width_ft"] == 5
    assert line_area["projection"] == "theater_1d"
    second_damage = _of_type(second, "resource.changed")[-1]
    assert second_damage["rolls"] == [5, 5]
    assert second_damage["amount"] == 5
    combat = _state(instance)["combat"]
    assert combat["enemies"]["goblin-1"]["hp"] == 25 - 5
    assert combat["economy"]["attacks_remaining"] == 0
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 1

    # No attacks left in the Attack action: a third breath is refused and
    # spends nothing.
    error = _reject(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15",
        intent_id="cap-intent-3",
    ))
    assert error == t("rulesets.dnd2024.combat.engine.breath_weapon_attack_unavailable")
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 1


def test_breath_weapon_multi_target_saves_and_half_damage_round_down() -> None:
    engine, instance, _ = _started(_dragon("red"), enemies=_goblin_pair(),
                                   rolls=(20, 1, 2))
    batch = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="line_30",
    ), SequenceRng([1, 6, 20, 5]))
    checks = _of_type(batch, "check.resolved")
    assert len(checks) == 2
    assert [check["actor_id"] for check in checks] == [
        "enemy:goblin-1", "enemy:goblin-2",
    ]
    assert [check["success"] for check in checks] == [False, True]
    hits = [
        event for event in _of_type(batch, "resource.changed")
        if event.get("resource") == "hp"
    ]
    assert [(hit["target_id"], hit["amount"]) for hit in hits] == [
        ("enemy:goblin-1", 6), ("enemy:goblin-2", 2),
    ]
    enemies = _state(instance)["combat"]["enemies"]
    assert enemies["goblin-1"]["hp"] == 40 - 6
    assert enemies["goblin-2"]["hp"] == 40 - 2
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 1


def test_breath_weapon_rejects_client_named_targets() -> None:
    engine, instance, _ = _started(_dragon("red"), enemies=_goblin_pair())
    for intent_id, extra in (
        ("named-list", {"target_ids": ["enemy:goblin-1"]}),
        ("named-one", {"target_id": "enemy:goblin-1"}),
    ):
        error = _reject(engine, instance, _capability_intent(
            instance, "breath_weapon_red", shape="line_30",
            intent_id=intent_id, **extra,
        ))
        assert error == t(
            "rulesets.dnd2024.combat.engine.breath_weapon_targets_not_taken"
        )
    assert _state(instance)["combat"]["economy"]["action"] == 1
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 2


def test_breath_weapon_killing_the_last_enemy_ends_combat_in_victory() -> None:
    engine, instance, _ = _started(_dragon("red"), enemies=[goblin(hp=6)])
    batch = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15",
    ), SequenceRng([1, 6]))
    assert _state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 0
    ended = _of_type(batch, "dnd2024.combat.ended")
    assert ended == [{"type": "dnd2024.combat.ended", "reason": "victory"}]


def test_breath_weapon_pact_only_remainder_is_refused_before_settlement() -> None:
    from src.rulesets.dnd2024.features.combat import CombatContext

    pact_only = CombatContext.from_economy({
        "action": 1, "attacks_remaining": 1, "pact_attacks_remaining": 1,
    }, _PLAYER)
    assert pact_only.attack_action_available is False
    assert CombatContext.from_economy({"action": 1}, _PLAYER).attack_action_available is True

    engine, instance, _ = _started(_dragon("red"))
    economy = _state(instance)["combat"]["economy"]
    economy["attacks_remaining"] = 1
    economy["pact_attacks_remaining"] = 1
    error = _reject(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15",
        intent_id="pact-only",
    ))
    assert error == t("rulesets.dnd2024.combat.engine.breath_weapon_pact_only")
    assert economy["action"] == 1
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 2


def test_breath_weapon_requires_shape_and_attack_action() -> None:
    engine, instance, _ = _started(_dragon("black"))

    missing_shape = _capability_intent(
        instance, "breath_weapon_black", shape=None, intent_id="no-shape",
    )
    assert "shape" in _reject(engine, instance, missing_shape).lower()

    invalid_shape = _capability_intent(
        instance, "breath_weapon_black", shape="cube", intent_id="bad-shape",
    )
    assert _reject(engine, instance, invalid_shape) == t(
        "rulesets.dnd2024.combat.engine.breath_weapon_shape_invalid"
    )

    # A fresh character: spending the action on Dash leaves no attack to
    # replace, so the breath is refused before it can spend a pool charge.
    engine2, instance2, _ = _started(_dragon("red"))
    version = int(_state(instance2)["version"])
    _submit(engine2, instance2, {
        "intent_id": "dash-1", "type": "dash", "expected_version": version,
        "submitted_by": "gm", "actor_id": _PLAYER,
    }, SequenceRng([]))
    error = _reject(engine2, instance2, _capability_intent(
        instance2, "breath_weapon_red", shape="cone_15",
        intent_id="after-dash",
    ))
    assert error == t("rulesets.dnd2024.combat.engine.breath_weapon_attack_unavailable")
    assert _canon(instance2)["resources"]["species"]["breath_weapon"]["current"] == 2


def test_breath_weapon_theater_fallback_uses_printed_shape_reach() -> None:
    # 20 feet away: outside a 15-foot Cone's reach, inside a 30-foot Line.
    engine, instance, _ = _started(
        _dragon("black"), enemies=[goblin(hp=40, position=20)],
    )
    empty = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_black", shape="cone_15",
        intent_id="cone-short",
    ), SequenceRng([1, 1, 1]))
    assert _of_type(empty, "check.resolved") == []
    assert _of_type(empty, "resource.changed") == _of_type(empty, "resource.changed")[:0]
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 1

    engine2, instance2, _ = _started(
        _dragon("black"), enemies=[goblin(hp=40, position=20)],
    )
    accepted = _submit(engine2, instance2, _capability_intent(
        instance2, "breath_weapon_black", shape="line_30",
        intent_id="line-ok",
    ), SequenceRng([1, 9]))
    check = _of_type(accepted, "check.resolved")[0]
    assert check["actor_id"] == _ENEMY
    assert check["breath_weapon_damage_type"] == "acid"
    assert check["breath_weapon_area"]["shape"] == "line"
    assert check["breath_weapon_area"]["projection"] == "theater_1d"


def _hp_hits(batch: dict) -> list[tuple[str, int]]:
    return [
        (event["target_id"], int(event["amount"]))
        for event in _of_type(batch, "resource.changed")
        if event.get("resource") == "hp" and int(event.get("delta", 0)) < 0
    ]


def test_breath_weapon_grid_cone_and_line_follow_aoe_geometry() -> None:
    # Direction 0 opens east from the caster's east footprint midpoint.
    engine, instance = _grid_started(
        _dragon("red"), [(8, 10), (12, 10), (8, 12)],
    )
    cone = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15", direction_deg=0.0,
        intent_id="grid-cone",
    ), SequenceRng([1, 1, 1, 1, 1]))
    checks = _of_type(cone, "check.resolved")
    assert [check["actor_id"] for check in checks] == ["enemy:goblin-1"]
    area = checks[0]["breath_weapon_area"]
    assert area["shape"] == "cone"
    assert area["size_ft"] == 15
    assert area["direction_deg"] == 0.0
    assert area["origin_point"] == {"x": 7.0, "y": 10.5}
    assert area["projection"] == "grid_2d"
    assert [hit[0] for hit in _hp_hits(cone)] == ["enemy:goblin-1"]

    # A 30-foot line reaches the creature 30 feet east (cell 12) but not the
    # off-row one or the one beyond the far end (cell 14).
    engine2, instance2 = _grid_started(
        _dragon("red"), [(12, 10), (8, 12), (14, 10)],
    )
    line = _submit(engine2, instance2, _capability_intent(
        instance2, "breath_weapon_red", shape="line_30", direction_deg=0.0,
        intent_id="grid-line",
    ), SequenceRng([1, 6, 1, 6]))
    line_checks = _of_type(line, "check.resolved")
    assert [check["actor_id"] for check in line_checks] == ["enemy:goblin-1"]
    line_area = line_checks[0]["breath_weapon_area"]
    assert line_area["shape"] == "line"
    assert line_area["length_ft"] == 30
    assert line_area["width_ft"] == 5
    assert line_area["origin_point"] == {"x": 7.0, "y": 10.5}
    assert [hit[0] for hit in _hp_hits(line)] == ["enemy:goblin-1"]


def test_breath_weapon_grid_area_includes_allies_and_excludes_caster() -> None:
    engine, instance = _grid_started(
        _dragon("red"), [(8, 10)], ally_cells=[(9, 10)],
    )
    batch = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15", direction_deg=0.0,
        intent_id="cone-ally",
    ), SequenceRng([1, 2, 1, 2, 1]))
    checks = _of_type(batch, "check.resolved")
    assert [check["actor_id"] for check in checks] == [
        "companion:mira", "enemy:goblin-1",
    ]
    assert _PLAYER not in [check["actor_id"] for check in checks]
    assert [hit[0] for hit in _hp_hits(batch)] == [
        "companion:mira", "enemy:goblin-1",
    ]


def test_breath_weapon_grid_aim_turns_and_apex_placement_is_gated() -> None:
    engine, instance = _grid_started(_dragon("red"), [(8, 10), (5, 10)])
    missing_aim = _reject(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15", direction_deg=None,
        intent_id="no-aim",
    ))
    assert missing_aim == "an area that turns needs direction_deg on a board"

    bad_apex = _reject(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15",
        area_origin={"x": 0, "y": 0}, intent_id="bad-apex",
    ))
    assert (
        "a cone or line opens from an edge midpoint or corner of the "
        "caster's footprint"
    ) in bad_apex

    # Facing west hits the west goblin (cell 5), not the east one (cell 8).
    west = _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15", direction_deg=180.0,
        intent_id="face-west",
    ), SequenceRng([1, 4, 1, 4]))
    assert [check["actor_id"] for check in _of_type(west, "check.resolved")] == [
        "enemy:goblin-2",
    ]
    assert _of_type(west, "check.resolved")[0]["breath_weapon_area"][
        "origin_point"
    ] == {"x": 6.0, "y": 10.5}

    # An explicit legal apex point is accepted just like a spell cone.
    engine2, instance2 = _grid_started(_dragon("red"), [(8, 10)])
    explicit = _submit(engine2, instance2, _capability_intent(
        instance2, "breath_weapon_red", shape="cone_15",
        area_origin={"x": 7.0, "y": 10.5}, direction_deg=0.0,
        intent_id="explicit-apex",
    ), SequenceRng([1, 3]))
    assert [check["actor_id"] for check in _of_type(explicit, "check.resolved")] == [
        "enemy:goblin-1",
    ]


def test_breath_weapon_pool_is_pb_charged_and_refilled_by_long_rest() -> None:
    engine, instance, _ = _started(_dragon("red", level=5))
    assert _canon(instance)["resources"]["species"]["breath_weapon"] == {
        "current": 3, "maximum": 3,
        "source_ref": "species:dragonborn:breath_weapon_red",
    }
    _submit(engine, instance, _capability_intent(
        instance, "breath_weapon_red", shape="cone_15",
    ), SequenceRng([1, 3, 4]))
    assert _canon(instance)["resources"]["species"]["breath_weapon"]["current"] == 2

    canonical = deepcopy(_canon(instance))
    canonical["resources"]["species"]["breath_weapon"]["current"] = 0
    rested = _REST.complete_long_rest(canonical)
    assert _of_type(rested["events"], "restore_species_resource") == [{
        "type": "restore_species_resource", "resource_id": "breath_weapon",
        "before": 0, "after": 3,
    }]
    assert rested["character"]["resources"]["species"]["breath_weapon"]["current"] == 3

    # An empty pool is not offered and a forged submission is refused.
    engine2, instance2, _ = _started(_dragon("red"))
    sheet = instance2.get_character_sheet("gm")
    sheet["ruleset_character"]["resources"]["species"]["breath_weapon"]["current"] = 0
    instance2.set_character_sheet("gm", sheet)
    assert _offered(engine2, instance2, "breath_weapon_red") is None
    error = _reject(engine2, instance2, _capability_intent(
        instance2, "breath_weapon_red", shape="cone_15",
        intent_id="empty-pool",
    ))
    assert error


# ---------------------------------------------------------------------------
# 3. Halfling Luck: natural-1 window, uses new face, never chains
# ---------------------------------------------------------------------------


def _halfling_attack_natural_one(engine, instance) -> dict:
    batch = _submit(
        engine, instance,
        _attack_intent(instance, intent_id="attack-nat1"), SequenceRng([1]),
    )
    return batch


def test_halfling_luck_attack_natural_one_rerolls_and_uses_the_new_face() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    batch = _halfling_attack_natural_one(engine, instance)
    pending = _pending_events(batch)
    assert len(pending) == 1
    window = pending[0]
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "halfling_luck"
    assert window["surface"] == "attack_check"
    assert window["rolls"] == [1]
    assert window["die_sides"] == [20]
    assert window["selectable_indexes"] == [0]
    assert window["options"] == ["spend", "decline"]
    assert window["source"] == "species:halfling:luck"
    assert window["assigned_to"] == "gm"
    assert _state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 40
    # The pending window locks ordinary actions until it is answered, and a
    # non-GM owner still receives the rolled faces (never the settlement).
    from src.rulesets.dnd2024.combat.visibility import public_pending_decisions
    projected = public_pending_decisions(
        _state(instance)["combat"]["pending_decisions"],
        viewer_id="gm", viewer_is_gm=False,
    )
    assert len(projected) == 1
    assert projected[0]["kind"] == CHECK_WINDOW_DECISION
    assert projected[0]["window_code"] == "halfling_luck"
    assert projected[0]["rolls"] == [1]
    assert projected[0]["selectable_indexes"] == [0]
    assert "settlement" not in projected[0]
    assert _reject(engine, instance, _attack_intent(
        instance, intent_id="attack-locked",
    )) == "resolve the pending check window first"

    decided = _submit(
        engine, instance,
        _decision_intent(instance, window, "spend", die_index=0),
        SequenceRng([15, 3]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 15
    assert check["total"] == 15 + 2
    assert check["success"] is True
    assert check["roll_id"] == "attack:player:gm:0-lk"
    assert check["rerolled_from"] == window["roll_id"]
    assert check["rerolled_rolls"] == [1]
    assert check["rerolled_die_index"] == 0
    assert check["rerolled_window_id"] == window["window_id"]
    assert check["rerolled_by"] == "species:halfling:luck"
    cleared = _of_type(decided, "dnd2024.decision.cleared")
    assert [event["decision_id"] for event in cleared] == [window["decision_id"]]
    assert _of_type(decided, "dnd2024.heroic_inspiration.spent") == []
    assert _pending_events(decided) == []
    assert _state(instance)["combat"]["pending_decisions"] == []
    assert _state(instance)["combat"]["enemies"]["goblin-1"]["hp"] < 40
    assert (_canon(instance).get("heroic_inspiration") or {}).get("granted") is not True


def test_halfling_luck_decline_keeps_the_natural_one() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    window = _pending(_halfling_attack_natural_one(engine, instance))
    assert window is not None
    decided = _submit(
        engine, instance,
        _decision_intent(instance, window, "decline"), SequenceRng([]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 1
    assert check["success"] is False
    assert "rerolled_rolls" not in check
    assert _state(instance)["combat"]["enemies"]["goblin-1"]["hp"] == 40
    cleared = _of_type(decided, "dnd2024.decision.cleared")
    assert [event["decision_id"] for event in cleared] == [window["decision_id"]]


def test_halfling_luck_new_face_never_chains_a_second_window() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    window = _pending(_halfling_attack_natural_one(engine, instance))
    assert window is not None
    decided = _submit(
        engine, instance,
        _decision_intent(instance, window, "spend", die_index=0),
        SequenceRng([1, 3]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 1
    assert check["success"] is False
    assert _pending_events(decided) == []
    assert _state(instance)["combat"]["pending_decisions"] == []


def test_halfling_luck_is_not_offered_when_the_roll_is_not_a_one() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    batch = _submit(
        engine, instance, _attack_intent(instance, intent_id="attack-15"),
        SequenceRng([15, 3]),
    )
    assert _pending_events(batch) == []
    check = _of_type(batch, "check.resolved")[0]
    assert check["natural"] == 15 and check["success"] is True


def test_halfling_luck_never_prompts_for_enemy_ai_or_non_d20_rolls() -> None:
    # AI-controlled player: the window is not offered; the natural 1 settles.
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    set_control(instance, "gm", "ai")
    batch = _submit(
        engine, instance, _attack_intent(instance, intent_id="attack-ai"),
        SequenceRng([1]),
    )
    assert _pending_events(batch) == []
    assert _of_type(batch, "check.resolved")[0]["natural"] == 1

    # A damage die showing 1 is not a D20 Test and opens no Luck window.
    engine2, instance2, _ = _started(_halfling_sheet("item:shortsword"))
    batch2 = _submit(
        engine2, instance2, _attack_intent(instance2, intent_id="attack-dmg"),
        SequenceRng([15, 1]),
    )
    assert _pending_events(batch2) == []
    damage = _of_type(batch2, "resource.changed")[-1]
    assert damage["rolls"] == [1]
    assert _of_type(batch2, "check.resolved")[0]["natural"] == 15


# ---------------------------------------------------------------------------
# 4. Halfling Luck across the remaining D20 surfaces
# ---------------------------------------------------------------------------


def test_halfling_luck_on_ability_check_and_disadvantage_attack() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    batch = _submit(engine, instance, {
        "intent_id": "ac-1", "type": "ability_check",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm", "actor_id": _PLAYER,
        "ability": "str", "dc": 12, "check_cost": "none",
    }, SequenceRng([1]))
    window = _pending(batch)
    assert window is not None
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "halfling_luck"
    assert window["surface"] == "ability_check"
    decided = _submit(
        engine, instance,
        _decision_intent(instance, window, "spend", die_index=0),
        SequenceRng([15]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 15
    assert check["total"] == 15 + int(check["modifier"])
    assert check["success"] is True
    assert check["rerolled_rolls"] == [1]
    assert check["rerolled_by"] == "species:halfling:luck"

    # Poisoned imposes Disadvantage on the attack: rolls [15, 1] keep the 1;
    # only that kept die is selectable and the group is recomputed after it.
    engine2, instance2, _ = _started(_halfling_sheet("item:shortsword"))
    _submit(engine2, instance2, {
        "intent_id": "poison-1", "type": "gm_condition",
        "expected_version": int(_state(instance2)["version"]),
        "submitted_by": "gm", "target_id": _PLAYER,
        "condition": "poisoned", "action": "apply",
    }, SequenceRng([]))
    attack = _submit(
        engine2, instance2, _attack_intent(instance2, intent_id="attack-dis"),
        SequenceRng([15, 1]),
    )
    window2 = _pending(attack)
    assert window2 is not None
    assert window2["rolls"] == [15, 1]
    assert window2["selectable_indexes"] == [1]
    decided2 = _submit(
        engine2, instance2,
        _decision_intent(instance2, window2, "spend", die_index=1),
        SequenceRng([20, 3]),
    )
    check2 = _of_type(decided2, "check.resolved")[0]
    assert check2["rolls"] == [15, 20]
    assert check2["natural"] == 15
    assert check2["success"] is True
    assert check2["rerolled_rolls"] == [15, 1]
    assert check2["rerolled_die_index"] == 1


def test_halfling_luck_on_saving_throw_and_death_save() -> None:
    engine, instance, _ = _started(
        _halfling_sheet(),
        enemies=[_save_enemy(_action(dc=16))],
        rolls=(2, 20),
    )
    batch = _submit(engine, instance, {
        "intent_id": "breath-1", "type": "save_action",
        "expected_version": int(_state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:wyrmling-1",
        "target_id": _PLAYER, "action_id": "save-0",
    }, SequenceRng([1]))
    window = _pending(batch)
    assert window is not None
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "halfling_luck"
    assert window["surface"] == "save_action"
    decided = _submit(
        engine, instance,
        _decision_intent(instance, window, "spend", die_index=0),
        SequenceRng([20]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 20 and check["success"] is True
    assert check["rerolled_rolls"] == [1]
    assert check["rerolled_by"] == "species:halfling:luck"
    assert _of_type(decided, "resource.changed") == []

    engine2, instance2, _ = _started(_halfling_sheet())
    _canon(instance2)["resources"]["hp"] = 0
    death = _submit(engine2, instance2, {
        "intent_id": "death-1", "type": "death_save",
        "expected_version": int(_state(instance2)["version"]),
        "submitted_by": "gm", "actor_id": _PLAYER,
    }, SequenceRng([1]))
    window2 = _pending(death)
    assert window2 is not None
    assert window2["surface"] == "death_save"
    decided2 = _submit(
        engine2, instance2,
        _decision_intent(instance2, window2, "spend", die_index=0),
        SequenceRng([20]),
    )
    check2 = _of_type(decided2, "check.resolved")[0]
    assert check2["natural"] == 20 and check2["success"] is True
    assert check2["rerolled_rolls"] == [1]
    record = _of_type(decided2, "dnd2024.death_save.resolved")[0]
    assert record["hp"] == 1


def test_halfling_luck_on_initiative_reroll_reorders_combat() -> None:
    sheet = _halfling_sheet()
    engine, instance = _instance_with_sheet(deepcopy(sheet))
    batch = _submit(engine, instance, {
        "intent_id": "start-luck", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(hp=40)],
    }, SequenceRng([1, 2]))
    window = _pending(batch)
    assert window is not None
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "halfling_luck"
    assert window["surface"] == "initiative_check"
    assert window["rolls"] == [1]
    decided = _submit(
        engine, instance,
        _decision_intent(instance, window, "spend", die_index=0),
        SequenceRng([18]),
    )
    started = _of_type(decided, "dnd2024.combat.started")[0]
    assert started["initiative"][0] == _PLAYER
    row = next(
        row for row in started["initiative_rolls"] if row["actor_id"] == _PLAYER
    )
    assert row["roll"] == 18
    assert row["rerolled_rolls"] == [1]
    assert row["rerolled_by"] == "species:halfling:luck"
    assert row["roll_id"] == f"initiative:{_PLAYER}:1-lk"


# ---------------------------------------------------------------------------
# 5. One window per roll: Luck dominates Heroic Inspiration on a natural 1
# ---------------------------------------------------------------------------


def test_luck_window_replaces_heroic_window_on_the_same_natural_one() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    _grant_hi(instance)
    pending = _pending_events(_halfling_attack_natural_one(engine, instance))
    # Both held and natural 1: one free Luck window; Heroic Inspiration is not
    # offered for the same reroll.
    assert len(pending) == 1
    luck = pending[0]
    assert luck["kind"] == CHECK_WINDOW_DECISION
    assert luck["window_code"] == "halfling_luck"
    assert luck["source"] == "species:halfling:luck"
    assert luck["rolls"] == [1]
    assert luck["selectable_indexes"] == [0]
    decided = _submit(
        engine, instance,
        _decision_intent(instance, luck, "spend", die_index=0),
        SequenceRng([15, 3]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 15 and check["success"] is True
    assert check["roll_id"].endswith("-lk")
    assert check["rerolled_rolls"] == [1]
    assert check["rerolled_by"] == "species:halfling:luck"
    assert _of_type(decided, "dnd2024.heroic_inspiration.spent") == []
    assert _canon(instance)["heroic_inspiration"] == {
        "granted": True, "source": "heroic_warrior",
    }
    assert _state(instance)["combat"]["pending_decisions"] == []


def test_declining_luck_keeps_natural_one_and_heroic_inspiration_held() -> None:
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    _grant_hi(instance)
    luck = _pending(_halfling_attack_natural_one(engine, instance))
    assert luck is not None and luck["window_code"] == "halfling_luck"
    decided = _submit(
        engine, instance,
        _decision_intent(instance, luck, "decline"), SequenceRng([]),
    )
    check = _of_type(decided, "check.resolved")[0]
    assert check["natural"] == 1 and check["success"] is False
    assert _of_type(decided, "dnd2024.heroic_inspiration.spent") == []
    assert _canon(instance)["heroic_inspiration"] == {
        "granted": True, "source": "heroic_warrior",
    }
    assert _state(instance)["combat"]["pending_decisions"] == []


def test_heroic_inspiration_offers_only_on_failed_d20_tests() -> None:
    # A successful attack does not open the Heroic Inspiration window even
    # while the player holds it (a must-use-new reroll could only hurt).
    engine, instance, _ = _started(_halfling_sheet("item:shortsword"))
    _grant_hi(instance)
    hit = _submit(
        engine, instance, _attack_intent(instance, intent_id="attack-hit"),
        SequenceRng([15, 3]),
    )
    assert _pending_events(hit) == []
    assert _of_type(hit, "check.resolved")[0]["success"] is True
    assert _canon(instance)["heroic_inspiration"]["granted"] is True

    # A miss does open it, as the heroic reroll window in check_window form.
    engine2, instance2, _ = _started(_halfling_sheet("item:shortsword"))
    _grant_hi(instance2)
    miss = _submit(
        engine2, instance2, _attack_intent(instance2, intent_id="attack-miss"),
        SequenceRng([2, 3]),
    )
    pending = _pending_events(miss)
    assert len(pending) == 1
    window = pending[0]
    assert window["kind"] == CHECK_WINDOW_DECISION
    assert window["window_code"] == "heroic_inspiration"
    assert window["source"] == "heroic_warrior"
    assert window["surface"] == "attack_check"
    assert window["rolls"] == [2]
