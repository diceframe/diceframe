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
    _apply,
    _canonical,
    _capability,
    _combat,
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
