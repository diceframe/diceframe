"""Dwarf Stonecunning (SRD 5.2.1 p84): a timed, non-visual Tremorsense.

The table ruling fills the one gap the engine deliberately has no world model
for: whether a creature is on or touching stone.  The GM declares surface
contact through ``combat.set_surface`` (or the ``set_surface`` agent tool);
Stonecunning's Bonus Action then requires that ``stone`` fact, spends one
Proficiency-Bonus-sized use and writes a 10-minute long effect.

Tremorsense is a sense that does not count as sight.  It locates creatures on
the same surface without seeing them, so:

* its ``senses`` row never joins the obscurement sight ladder;
* it never cancels Invisible's attack modifiers (``negated_by`` does not name
  it), so an unseen attacker/target keeps the same Advantage/Disadvantage;
* pinpointing is projection only: ``view["tremorsense_targets"]`` lists the
  creatures the GM put on stone within 60 feet (unconfirmed, airborne, other
  surface or unplaced creatures are omitted, fail closed).
"""

from __future__ import annotations

import asyncio
from copy import deepcopy

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.participant_view import resolve_viewer
from src.localization.messages import t
from src.engine.world_state import clock_from_minutes
from src.rulesets.dnd2024.character.species_rules import (
    SpeciesDeclarationError,
    validate_trait_rules,
)
from src.rulesets.dnd2024.combat.environment import declared_surface
from src.rulesets.dnd2024.combat.primitives import SURFACE_CONTACTS
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.resting.engine import Dnd2024RestEngine
from src.webui.services.assistant_ruleset_tools import (
    SURFACE_CONTACTS as TOOL_SURFACE_CONTACTS,
    RulesetToolDependencies,
    dnd2024_tools,
)

from dnd2024_monk_common import SequenceRng, advance
from test_dnd2024_channel_control import (
    _add_ally,
    _apply,
    _canonical,
    _capability,
    _combat,
    _conditions,
    _enemy,
    _inject,
    _next_turn,
    _of_type,
    _setup,
    _start,
)
from test_dnd2024_species_trait_consumers import _sheet, _view

_RUNTIME = Dnd2024Runtime()
_BUNDLE = _RUNTIME.load_bundle("en")
_REST = Dnd2024RestEngine(_BUNDLE)

_PLAYER = "player:gm"
_ENEMY = "enemy:goblin-1"


@pytest.fixture(scope="module")
def dwarf_sheet() -> dict:
    return _sheet("dwarf")


def _started(sheet: dict):
    engine, instance = _setup(sheet)
    _start(engine, instance)
    return engine, instance


def _declare(
    engine, instance, surface: str, *, target_id: str = _PLAYER,
    submitted_by: str = "gm",
) -> dict:
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"surface-{surface}-{state['version']}-{submitted_by}",
        "type": "combat.set_surface",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": submitted_by,
        "target_id": target_id,
        "surface": surface,
    }, SequenceRng([]))


def _stone(engine, instance, *actor_ids: str) -> None:
    for actor_id in actor_ids or (_PLAYER,):
        _apply(engine, instance, _declare(engine, instance, "stone", target_id=actor_id))


def _surface_state(instance) -> dict:
    return _combat(instance).get("surfaces") or {}


def _species_resources(instance) -> dict:
    return _canonical(instance)["resources"].get("species") or {}


def _offered(engine, instance, capability_id: str) -> dict | None:
    for action in engine.available_intents(instance, "gm"):
        if (
            action.get("type") == "class_capability"
            and action.get("capability_id") == capability_id
        ):
            return action
    return None


def _attack_mode(engine, instance, actor_id: str, target_id: str) -> dict:
    from src.rulesets.dnd2024.combat.check_modes import attack_mode

    combat = _combat(instance)
    return attack_mode(
        engine, instance,
        engine._actor_view(instance, combat, actor_id),
        engine._actor_view(instance, combat, target_id),
        False, combat=combat,
    )


# ---------------------------------------------------------------------------
# 1. The declaration and its pool
# ---------------------------------------------------------------------------


def test_stonecunning_is_deterministic_and_declares_tremorsense() -> None:
    species = _BUNDLE.get("species", "dwarf")
    assert species["automation_level"] == "deterministic"
    trait = next(row for row in species["traits"] if row["id"] == "stonecunning")
    assert trait["automation_level"] == "deterministic"
    rule = next(
        row for row in species["trait_rules"] if row["trait_id"] == "stonecunning"
    )
    assert rule["trigger"] == "bonus_action"
    assert rule["effects"] == [{
        "kind": "tremorsense", "range_ft": 60, "minutes": 10,
    }]
    assert rule["uses"] == {
        "resource_id": "stonecunning",
        "maximum": "proficiency_bonus",
        "recovery": "long_rest",
    }


def test_tremorsense_effect_shape_is_closed() -> None:
    species = deepcopy(_BUNDLE.get("species", "dwarf"))
    rule = next(
        row for row in species["trait_rules"] if row["id"] == "stonecunning"
    )
    rule["effects"][0]["range_ft"] = 0
    with pytest.raises(SpeciesDeclarationError, match="range_ft"):
        validate_trait_rules(species)
    rule["effects"][0] = {"kind": "tremorsense", "range_ft": 60, "minutes": 0}
    with pytest.raises(SpeciesDeclarationError, match="minutes"):
        validate_trait_rules(species)


def test_the_pool_size_is_the_proficiency_bonus(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    del engine
    assert _species_resources(instance)["stonecunning"] == {
        "current": 2,
        "maximum": 2,
        "source_ref": "species:dwarf:stonecunning",
    }
    level_five = advance(_RUNTIME, _sheet("dwarf"), 5)
    xengine, xinstance = _started(level_five)
    del xengine
    assert _species_resources(xinstance)["stonecunning"]["maximum"] == 3


# ---------------------------------------------------------------------------
# 2. The GM scene ruling: surface contact
# ---------------------------------------------------------------------------


def test_surface_vocabulary_is_shared_with_the_agent_tool() -> None:
    assert TOOL_SURFACE_CONTACTS == SURFACE_CONTACTS
    assert SURFACE_CONTACTS == ("stone", "air", "other", "none")


def test_only_the_gm_may_declare_a_surface(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    refused = _declare(engine, instance, "stone", submitted_by="gm2")
    assert refused["ok"] is False
    assert refused.get("error") == t("rulesets.dnd2024.combat.engine.surface_gm_only")
    assert _surface_state(instance) == {}


@pytest.mark.parametrize("surface", ["wood", "stone ", ""])
def test_an_unknown_surface_is_rejected(dwarf_sheet, surface: str) -> None:
    engine, instance = _started(dwarf_sheet)
    refused = _declare(engine, instance, surface)
    assert refused["ok"] is False
    assert refused.get("error") == t(
        "rulesets.dnd2024.combat.engine.surface_invalid",
        allowed=", ".join(SURFACE_CONTACTS),
    )
    assert _surface_state(instance) == {}


@pytest.mark.parametrize("target_id", ["enemy:nobody", "object:crate"])
def test_a_surface_target_must_be_a_combat_actor(dwarf_sheet, target_id: str) -> None:
    engine, instance = _started(dwarf_sheet)
    refused = _declare(engine, instance, "stone", target_id=target_id)
    assert refused["ok"] is False
    assert refused.get("error") == t(
        "rulesets.dnd2024.combat.engine.surface_target_missing"
    )
    assert _surface_state(instance) == {}


def test_a_surface_declaration_is_replaced_cleared_and_battle_scoped(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER, _ENEMY)
    assert _surface_state(instance) == {
        _PLAYER: {"surface": "stone", "source": "gm"},
        _ENEMY: {"surface": "stone", "source": "gm"},
    }
    events = _apply(engine, instance, _declare(engine, instance, "air", target_id=_ENEMY))
    assert _of_type(events, "dnd2024.surface.declared") == [{
        "type": "dnd2024.surface.declared",
        "target_id": _ENEMY,
        "surface": "air",
        "source": "gm",
    }]
    assert _surface_state(instance)[_ENEMY] == {"surface": "air", "source": "gm"}
    _apply(engine, instance, _declare(engine, instance, "none", target_id=_ENEMY))
    assert _ENEMY not in _surface_state(instance)
    # The ruling lives on combat state only; the sheet never grows a surface.
    assert "surfaces" not in _canonical(instance)
    other_engine, other = _started(dwarf_sheet)
    assert _surface_state(other) == {}


# ---------------------------------------------------------------------------
# 3. Activation: stone required, Bonus Action + one use, ten minutes
# ---------------------------------------------------------------------------


def test_stonecunning_requires_the_gm_to_confirm_a_stone_surface(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    refused = _capability(engine, instance, "stonecunning")
    assert refused["ok"] is False
    assert refused.get("error") == t(
        "rulesets.dnd2024.combat.engine.stonecunning_requires_stone_surface"
    )
    for surface in ("air", "other"):
        _apply(engine, instance, _declare(engine, instance, surface))
        refused = _capability(engine, instance, "stonecunning")
        assert refused["ok"] is False, surface
        assert refused.get("error") == t(
        "rulesets.dnd2024.combat.engine.stonecunning_requires_stone_surface"
    )
    # Refusals spend neither the use nor the Bonus Action.
    assert _species_resources(instance)["stonecunning"]["current"] == 2
    assert "long_effects" not in _canonical(instance)
    assert _view(engine, instance, _combat(instance))["senses"] == [
        {"code": "darkvision", "range_ft": 120, "source": "species:dwarf"},
    ]


def test_stonecunning_spends_a_bonus_action_and_one_use_for_ten_minutes(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER)
    from src.rulesets.dnd2024.combat.primitives import world_minutes

    started_at = world_minutes(instance)
    resolved = _capability(engine, instance, "stonecunning")
    assert resolved["ok"] is True, resolved
    events = _apply(engine, instance, resolved)
    assert _of_type(events, "dnd2024.action.spent") == [{
        "type": "dnd2024.action.spent",
        "actor_id": _PLAYER,
        "resource": "bonus_action",
        "amount": 1,
    }]
    assert _of_type(events, "dnd2024.class_resource.spent") == [{
        "type": "dnd2024.class_resource.spent",
        "actor_id": _PLAYER,
        "resource_id": "stonecunning",
        "amount": 1,
    }]
    applied = _of_type(events, "dnd2024.long_effect.applied")
    assert applied == [{
        "type": "dnd2024.long_effect.applied",
        "actor_id": _PLAYER,
        "effect_id": "species:dwarf:stonecunning",
        "effect": {
            "feature_id": "species:dwarf:stonecunning",
            "expires_at": started_at + 10,
            "detail": {
                "senses": [{"code": "tremorsense", "range_ft": 60}],
                "source_ref": "species:dwarf:stonecunning",
                "rule_id": "stonecunning",
            },
        },
    }]
    assert _species_resources(instance)["stonecunning"]["current"] == 1

    view = _view(engine, instance, _combat(instance))
    assert view["long_effects"]["species:dwarf:stonecunning"] == applied[0]["effect"]
    assert {"code": "tremorsense", "range_ft": 60,
            "source": "species:dwarf:stonecunning"} in view["senses"]
    assert _offered(engine, instance, "stonecunning_end") is not None
    assert _offered(engine, instance, "stonecunning") is None
    _next_turn(engine, instance, _PLAYER)
    assert _offered(engine, instance, "stonecunning") is not None


def test_tremorsense_expires_with_the_world_clock_and_can_be_ended(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER)
    _apply(engine, instance, _capability(engine, instance, "stonecunning"))
    started_at = _canonical(instance)["long_effects"]["species:dwarf:stonecunning"][
        "expires_at"
    ] - 10
    instance.world_state["clock"] = clock_from_minutes(started_at + 9)
    view = _view(engine, instance, _combat(instance))
    assert any(row["code"] == "tremorsense" for row in view["senses"])
    assert "tremorsense_targets" in view

    instance.world_state["clock"] = clock_from_minutes(started_at + 10)
    view = _view(engine, instance, _combat(instance))
    assert view["long_effects"] == {}
    assert all(row["code"] != "tremorsense" for row in view["senses"])
    assert "tremorsense_targets" not in view
    expired = _capability(engine, instance, "stonecunning_end")
    assert expired["ok"] is False
    assert expired["error"] == "no effect to dismiss"

    other_engine, other = _started(dwarf_sheet)
    _stone(other_engine, other, _PLAYER)
    _apply(other_engine, other, _capability(other_engine, other, "stonecunning"))
    ended = _capability(other_engine, other, "stonecunning_end")
    assert ended["ok"] is True, ended
    events = _apply(other_engine, other, ended)
    assert _of_type(events, "dnd2024.long_effect.ended") == [{
        "type": "dnd2024.long_effect.ended",
        "actor_id": _PLAYER,
        "effect_id": "species:dwarf:stonecunning",
        "reason": "dismissed",
    }]
    view = _view(other_engine, other, _combat(other))
    assert view["long_effects"] == {}
    assert all(row["code"] != "tremorsense" for row in view["senses"])


def test_only_a_long_rest_refills_the_stonecunning_pool(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER)
    for use in range(2):
        if use:
            _next_turn(engine, instance, _PLAYER)
        resolved = _capability(engine, instance, "stonecunning")
        assert resolved["ok"] is True, resolved
        _apply(engine, instance, resolved)
        ended = _capability(engine, instance, "stonecunning_end")
        assert ended["ok"] is True, ended
        _apply(engine, instance, ended)
    assert _species_resources(instance)["stonecunning"]["current"] == 0
    refused = _capability(engine, instance, "stonecunning")
    assert refused["ok"] is False
    assert "not enough Stonecunning" in str(refused.get("error"))

    canonical = deepcopy(_canonical(instance))
    short = _REST.complete_short_rest(canonical)
    assert _of_type(short["events"], "restore_species_resource") == []
    assert short["character"]["resources"]["species"]["stonecunning"]["current"] == 0
    long = _REST.complete_long_rest(canonical)
    assert _of_type(long["events"], "restore_species_resource") == [{
        "type": "restore_species_resource",
        "resource_id": "stonecunning",
        "before": 0,
        "after": 2,
    }]
    assert long["character"]["resources"]["species"]["stonecunning"]["current"] == 2


# ---------------------------------------------------------------------------
# 4. Pinpointing is projection only
# ---------------------------------------------------------------------------


def test_tremorsense_targets_require_the_gm_to_put_both_ends_on_stone(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER, _ENEMY)
    _apply(engine, instance, _capability(engine, instance, "stonecunning"))

    def targets(enemy_position: int) -> list[str]:
        combat = _combat(instance)
        combat["positions"][_PLAYER] = 0
        combat["positions"][_ENEMY] = enemy_position
        return _view(engine, instance, combat)["tremorsense_targets"]

    assert targets(30) == [_ENEMY]
    # Out of range: no longer pinpointed; exactly 60 feet is inside.
    assert targets(70) == []
    assert targets(60) == [_ENEMY]

    # The GM says the target is in the air / on another surface / unconfirmed.
    for surface in ("air", "other", "none"):
        _apply(engine, instance, _declare(engine, instance, surface, target_id=_ENEMY))
        assert targets(30) == [], surface

    # The observer itself must still be confirmed on stone.
    _stone(engine, instance, _ENEMY)
    assert targets(30) == [_ENEMY]
    _apply(engine, instance, _declare(engine, instance, "air", target_id=_PLAYER))
    assert targets(30) == []


def test_tremorsense_pinpoints_an_invisible_creature_without_cancelling_invisibility(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER, _ENEMY)
    _inject(engine, instance, [{
        "type": "condition.applied",
        "target_id": _ENEMY,
        "condition": "invisible",
        "duration": "combat",
    }])
    combat = _combat(instance)
    combat["positions"][_PLAYER] = 0
    combat["positions"][_ENEMY] = 10
    before_player = _attack_mode(engine, instance, _PLAYER, _ENEMY)
    before_enemy = _attack_mode(engine, instance, _ENEMY, _PLAYER)
    assert before_player["mode"] == "disadvantage"
    assert before_enemy["mode"] == "advantage"

    _apply(engine, instance, _capability(engine, instance, "stonecunning"))
    combat = _combat(instance)
    combat["positions"][_PLAYER] = 0
    combat["positions"][_ENEMY] = 10
    view = _view(engine, instance, combat)
    assert view["tremorsense_targets"] == [_ENEMY]
    assert any(row["code"] == "tremorsense" for row in view["senses"])
    assert _attack_mode(engine, instance, _PLAYER, _ENEMY) == before_player
    assert _attack_mode(engine, instance, _ENEMY, _PLAYER) == before_enemy


def test_tremorsense_never_enters_the_obscurement_sight_ladder(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    combat = _combat(instance)
    combat["positions"][_PLAYER] = 0
    combat["positions"][_ENEMY] = 5
    _stone(engine, instance, _PLAYER, _ENEMY)
    _apply(engine, instance, _declare_obscurement(engine, instance, "heavily"))
    before_row = engine.obscurement_row(combat, _ENEMY)
    before_mode = _attack_mode(engine, instance, _PLAYER, _ENEMY)

    _apply(engine, instance, _capability(engine, instance, "stonecunning"))
    view = _view(engine, instance, combat)
    assert any(row["code"] == "tremorsense" for row in view["senses"])
    assert engine.obscurement_row(combat, _ENEMY) == before_row
    assert _attack_mode(engine, instance, _PLAYER, _ENEMY) == before_mode


def _declare_obscurement(engine, instance, level: str) -> dict:
    state = ruleset_runtime.state(instance)
    return engine.resolve_intent(instance, {
        "intent_id": f"obs-{level}-{state['version']}",
        "type": "combat.set_obscurement",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm",
        "target_id": _ENEMY,
        "level": level,
    }, SequenceRng([]))


# ---------------------------------------------------------------------------
# 5. The agent tool turns a scene ruling into the same intent
# ---------------------------------------------------------------------------


def _tools(engine, instance, captured: dict) -> dict:
    async def submit(game_key, uid, is_gm, intent):
        captured.update(game_key=game_key, uid=uid, is_gm=is_gm, intent=intent)
        effective = str(instance.gm_uid) if is_gm else uid
        resolved = engine.resolve_intent(
            instance, {**intent, "submitted_by": effective}, SequenceRng([]),
        )
        if not resolved.get("ok"):
            return resolved
        engine.apply_batch(instance, resolved["event_batch"])
        return {"ok": True, "events": resolved["event_batch"]["events"]}

    deps = RulesetToolDependencies(
        get_game=lambda _key: instance,
        viewer_for=lambda inst, owner: resolve_viewer(
            inst, user_id=owner, owner_authenticated=True, player_preview=False,
        ),
        submit_ruleset_intent=submit,
    )
    return {tool.name: tool for tool in dnd2024_tools(deps, "core:dnd2024")}


def test_set_surface_tool_submits_the_gm_intent_and_engine_accepts_it(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    captured: dict = {}
    tools = _tools(engine, instance, captured)
    args = {
        "game_key": "test|dwarf|bot",
        "run_id": instance.run_id,
        "target_id": _PLAYER,
        "surface": "stone",
    }
    result = asyncio.run(tools["set_surface"].handler(args, "gm"))
    assert result["ok"] is True, result
    assert captured["intent"]["type"] == "combat.set_surface"
    assert captured["intent"]["surface"] == "stone"
    assert captured["intent"]["target_id"] == _PLAYER
    assert captured["is_gm"] is True
    assert _surface_state(instance)[_PLAYER] == {"surface": "stone", "source": "gm"}


def test_set_surface_tool_refuses_non_gm_and_unknown_targets(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    captured: dict = {}
    tools = _tools(engine, instance, captured)
    base = {
        "game_key": "test|dwarf|bot",
        "run_id": instance.run_id,
        "target_id": _PLAYER,
        "surface": "stone",
    }
    refused = asyncio.run(tools["set_surface"].handler(base, "gm2"))
    assert refused["ok"] is False
    assert refused["error_code"] == "FORBIDDEN"
    unknown = asyncio.run(tools["set_surface"].handler(
        {**base, "target_id": "enemy:nobody"}, "gm",
    ))
    assert unknown["ok"] is False
    assert unknown["error_code"] == "UNKNOWN_TARGET"
    assert _surface_state(instance) == {}


def test_set_surface_tool_refuses_inactive_combat_invalid_surface_and_companions(
    dwarf_sheet,
) -> None:
    engine, instance = _setup(dwarf_sheet)
    captured: dict = {}
    tools = _tools(engine, instance, captured)
    base = {
        "game_key": "test|dwarf|bot",
        "run_id": instance.run_id,
        "target_id": _PLAYER,
        "surface": "stone",
    }
    inactive = asyncio.run(tools["set_surface"].handler(base, "gm"))
    assert inactive["ok"] is False
    assert inactive["error_code"] == "COMBAT_NOT_ACTIVE"
    assert captured == {}

    _start(engine, instance)
    for bad_surface in ("wood", "", "stone "):
        invalid = asyncio.run(tools["set_surface"].handler(
            {**base, "surface": bad_surface}, "gm",
        ))
        assert invalid["ok"] is False, bad_surface
        assert invalid["error_code"] == "invalid_arguments", bad_surface
        assert captured == {}
    assert _surface_state(instance) == {}

    # Companions are outside the GM surface target set, matching cover/condition.
    ruleset_runtime.state(instance)["party"]["companions"]["mira"] = {
        "name": "Mira",
        "active": True,
        "ruleset_character": deepcopy(dwarf_sheet["ruleset_character"]),
    }
    companion_tool = asyncio.run(tools["set_surface"].handler(
        {**base, "target_id": "companion:mira"}, "gm",
    ))
    assert companion_tool["ok"] is False
    assert companion_tool["error_code"] == "UNKNOWN_TARGET"
    assert [row["actor_id"] for row in companion_tool["targets"]] == [_PLAYER, _ENEMY]

    companion_intent = _declare(engine, instance, "stone", target_id="companion:mira")
    assert companion_intent["ok"] is False
    assert companion_intent["error"] == t(
        "rulesets.dnd2024.combat.engine.surface_target_missing"
    )
    assert engine._surface_candidates(instance, _combat(instance)) == [_PLAYER, _ENEMY]


# ---------------------------------------------------------------------------
# 6. Grid 2D distance, unplaced positions, dead/unconscious filtering,
#    multiplayer privacy isolation, cross-combat carry-over & legacy saves
# ---------------------------------------------------------------------------


def _end_combat(engine, instance) -> list[dict]:
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end-{state['version']}",
        "type": "combat.end",
        "expected_version": int(state.get("version", 0) or 0),
        "submitted_by": "gm",
    }, SequenceRng([]))
    return _apply(engine, instance, resolved)


def _start_grid(
    sheet: dict, *, positions: dict[str, dict[str, int]],
    enemies: list[dict] | None = None,
):
    engine, instance = _setup(sheet)
    state = ruleset_runtime.state(instance)
    board = {
        "id": "scene:cavern",
        "width": 20,
        "height": 20,
        "cell_size": 5,
        "distance_metric": "dnd2024",
        "walls": [],
    }
    enemy_list = enemies or [_enemy()]
    version = int(state.get("version", 0) or 0)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"grid-start-{version}",
        "type": "combat.start",
        "expected_version": version,
        "submitted_by": "gm",
        "enemies": enemy_list,
        "board": board,
        "spatial_positions": deepcopy(positions),
    }, SequenceRng([20, *[3 for _ in enemy_list]]))
    _apply(engine, instance, resolved)
    return engine, instance


def test_grid_2d_tremorsense_distance_and_unplaced_tokens(dwarf_sheet) -> None:
    far_enemy = _enemy(enemy_id="goblin-far")
    engine, instance = _start_grid(
        dwarf_sheet,
        positions={
            _PLAYER: {"x": 1, "y": 1},
            _ENEMY: {"x": 13, "y": 1},          # 12 cells = 60 ft (in range)
            "enemy:goblin-far": {"x": 14, "y": 1},  # 13 cells = 65 ft (out of range)
        },
        enemies=[_enemy(), far_enemy],
    )
    _stone(engine, instance, _PLAYER, _ENEMY, "enemy:goblin-far")
    _apply(engine, instance, _capability(engine, instance, "stonecunning"))

    combat = _combat(instance)
    assert combat["position_mode"] == "grid"
    assert _view(engine, instance, combat)["tremorsense_targets"] == [_ENEMY]

    # Target token removed from spatial_position -> omitted (fail closed).
    combat["spatial_position"].pop(_ENEMY, None)
    assert _view(engine, instance, combat)["tremorsense_targets"] == []

    # Observer token removed from spatial_position -> empty (fail closed).
    combat["spatial_position"][_ENEMY] = {"x": 2, "y": 1}
    combat["spatial_position"].pop(_PLAYER, None)
    assert _view(engine, instance, combat)["tremorsense_targets"] == []


def test_theater_1d_unplaced_observer_or_target_fails_closed(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER, _ENEMY)
    _apply(engine, instance, _capability(engine, instance, "stonecunning"))

    combat = _combat(instance)
    combat["positions"][_PLAYER] = 0
    combat["positions"][_ENEMY] = 10
    assert _view(engine, instance, combat)["tremorsense_targets"] == [_ENEMY]

    # Observer missing from positions must fail closed instead of defaulting to 0.
    combat["positions"].pop(_PLAYER, None)
    assert _view(engine, instance, combat)["tremorsense_targets"] == []

    # Target missing from positions must also be omitted.
    combat["positions"][_PLAYER] = 0
    combat["positions"].pop(_ENEMY, None)
    assert _view(engine, instance, combat)["tremorsense_targets"] == []


def test_dead_targets_and_unconscious_or_dead_observers_are_filtered(
    dwarf_sheet,
) -> None:
    engine, instance = _setup(dwarf_sheet)
    _add_ally(instance, _sheet("human"), uid="ally")
    # Roll order sorts players by uid: ally, gm, then enemy.
    _start(engine, instance, rolls=(10, 20, 3))
    ally = "player:ally"
    _stone(engine, instance, _PLAYER, ally, _ENEMY)
    _apply(engine, instance, _capability(engine, instance, "stonecunning"))

    combat = _combat(instance)
    combat["positions"] = {_PLAYER: 0, ally: 10, _ENEMY: 15}
    assert _view(engine, instance, combat)["tremorsense_targets"] == [ally, _ENEMY]

    # Enemy with hp <= 0 is omitted.
    combat["enemies"]["goblin-1"]["hp"] = 0
    assert _view(engine, instance, combat)["tremorsense_targets"] == [ally]

    # Enemy with defeated condition (even with hp > 0) is omitted.
    combat["enemies"]["goblin-1"]["hp"] = 10
    combat["enemies"]["goblin-1"]["conditions"] = {"defeated": {"source": "zero_hp"}}
    assert _view(engine, instance, combat)["tremorsense_targets"] == [ally]

    # Enemy with dead condition is omitted.
    combat["enemies"]["goblin-1"]["conditions"] = {"dead": {"source": "test"}}
    assert _view(engine, instance, combat)["tremorsense_targets"] == [ally]

    # Restore enemy; ally unconscious is still alive, ally dead is omitted.
    combat["enemies"]["goblin-1"]["conditions"] = {}
    _conditions(instance, ally)["unconscious"] = {"source": "zero_hp"}
    assert _view(engine, instance, combat)["tremorsense_targets"] == [ally, _ENEMY]
    _conditions(instance, ally).pop("unconscious", None)
    _conditions(instance, ally)["dead"] = {"source": "test"}
    assert _view(engine, instance, combat)["tremorsense_targets"] == [_ENEMY]

    # Unconscious observer pinpoints nobody.
    _conditions(instance, _PLAYER)["unconscious"] = {"source": "zero_hp"}
    assert _view(engine, instance, combat)["tremorsense_targets"] == []
    _conditions(instance, _PLAYER).pop("unconscious", None)
    assert _view(engine, instance, combat)["tremorsense_targets"] == [_ENEMY]

    # Dead observer pinpoints nobody.
    _conditions(instance, _PLAYER)["dead"] = {"source": "test"}
    assert _view(engine, instance, combat)["tremorsense_targets"] == []


def test_gameplay_view_isolates_tremorsense_and_surfaces_by_viewer(
    dwarf_sheet,
) -> None:
    engine, instance = _setup(_sheet("human"))
    _add_ally(instance, dwarf_sheet, uid="dwarf")
    _add_ally(instance, _sheet("human"), uid="ally")
    # Roll order sorts players by uid: ally, dwarf, gm, then enemy.
    _start(engine, instance, rolls=(5, 20, 10, 2))
    dwarf_actor = "player:dwarf"
    ally_actor = "player:ally"
    _stone(engine, instance, dwarf_actor, _ENEMY)
    _inject(engine, instance, [{
        "type": "condition.applied",
        "target_id": _ENEMY,
        "condition": "invisible",
        "duration": "combat",
    }])
    combat = _combat(instance)
    combat["positions"] = {
        "player:gm": 0, dwarf_actor: 0, ally_actor: 5, _ENEMY: 20,
    }
    resolved = _capability(engine, instance, "stonecunning", actor_id=dwarf_actor)
    _apply(engine, instance, resolved)

    dwarf_view = engine.gameplay_view(instance, viewer_id="dwarf", viewer_is_gm=False)
    ally_view = engine.gameplay_view(instance, viewer_id="ally", viewer_is_gm=False)
    gm_view = engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)

    # Public actors never carry tremorsense_targets.
    for payload in (dwarf_view, ally_view, gm_view):
        assert all(
            "tremorsense_targets" not in actor
            for actor in payload["combat"]["actors"]
        )

    # Dwarf holder sees own pinpoints; surfaces stay GM-only.
    assert dwarf_view["combat"]["private_senses"] == {
        "tremorsense_targets": {dwarf_actor: [_ENEMY]},
    }
    assert "surfaces" not in dwarf_view["combat"]

    # Another seated player learns neither tremorsense_targets nor surfaces.
    assert ally_view["combat"]["private_senses"] == {}
    assert "surfaces" not in ally_view["combat"]

    # GM sees both active tremorsense pinpoints and declared surfaces.
    assert gm_view["combat"]["private_senses"] == {
        "tremorsense_targets": {dwarf_actor: [_ENEMY]},
    }
    assert gm_view["combat"]["surfaces"] == {
        dwarf_actor: {"surface": "stone", "source": "gm"},
        _ENEMY: {"surface": "stone", "source": "gm"},
    }

    # Once expired, tremorsense_targets disappears cleanly from private_senses.
    expires_at = _canonical(instance, "dwarf")["long_effects"][
        "species:dwarf:stonecunning"
    ]["expires_at"]
    instance.world_state["clock"] = clock_from_minutes(expires_at)
    assert engine.gameplay_view(
        instance, viewer_id="dwarf", viewer_is_gm=False,
    )["combat"]["private_senses"] == {}
    assert engine.gameplay_view(
        instance, viewer_id="gm", viewer_is_gm=True,
    )["combat"]["private_senses"] == {}


def test_stonecunning_persists_across_combats_while_surfaces_reset_and_legacy_saves_load(
    dwarf_sheet,
) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER, _ENEMY)
    _apply(engine, instance, _capability(engine, instance, "stonecunning"))
    started_at = _canonical(instance)["long_effects"]["species:dwarf:stonecunning"][
        "expires_at"
    ] - 10

    # Ending combat clears combat["surfaces"] immediately.
    _end_combat(engine, instance)
    assert _surface_state(instance) == {}
    gm_ended = engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert gm_ended["combat"]["surfaces"] == {}
    assert gm_ended["combat"]["private_senses"] == {}

    # 5 minutes later (still within 10 minutes), start a second combat.
    instance.world_state["clock"] = clock_from_minutes(started_at + 5)
    second_enemy = _enemy(enemy_id="goblin-2", position=25)
    _start(engine, instance, enemies=[second_enemy], intent_id="start-2")
    assert _surface_state(instance) == {}
    view = _view(engine, instance, _combat(instance))
    assert any(row["code"] == "tremorsense" for row in view["senses"])
    # Old surfaces are gone; fail closed until the GM confirms stone again.
    assert view["tremorsense_targets"] == []

    _stone(engine, instance, _PLAYER, "enemy:goblin-2")
    assert _view(engine, instance, _combat(instance))["tremorsense_targets"] == [
        "enemy:goblin-2"
    ]

    # Legacy saves lacking surfaces / resources.species / long_effects still read cleanly.
    _combat(instance).pop("surfaces", None)
    _canonical(instance)["resources"].pop("species", None)
    _canonical(instance).pop("long_effects", None)
    assert declared_surface(_combat(instance), _PLAYER) == ""
    legacy_view = engine.gameplay_view(instance, viewer_id="gm", viewer_is_gm=True)
    assert legacy_view["combat"]["surfaces"] == {}
    assert legacy_view["combat"]["private_senses"] == {}


def test_surface_reducer_ignores_malformed_events_fail_closed(dwarf_sheet) -> None:
    engine, instance = _started(dwarf_sheet)
    _stone(engine, instance, _PLAYER)
    _inject(engine, instance, [
        {
            "type": "dnd2024.surface.declared",
            "target_id": _ENEMY,
            "surface": "wood",
            "source": "gm",
        },
        {
            "type": "dnd2024.surface.declared",
            "target_id": "",
            "surface": "stone",
            "source": "gm",
        },
    ])
    assert _surface_state(instance) == {
        _PLAYER: {"surface": "stone", "source": "gm"},
    }
