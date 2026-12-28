"""on_event effects targeting prefixed enemy/companion refs land via the dnd2024 applier (L3c1b)."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("wasmtime")

from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import ruleset_runtime
from src.plugin_host.mechanics import (
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsHookService,
)
from src.rulesets.dnd2024.mechanics_applier import (
    dnd2024_effect_applier,
    dnd2024_target_resolver,
)
from src.rulesets.dnd2024.mechanics_effects import DND2024_EFFECT_MATRIX

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "example-pack"
CONTRIB = "core-mechanics"


def _entry(name: str) -> MechanicsCatalogEntry:
    guest = (FIXTURES / f"{name}.wasm").read_bytes()
    return MechanicsCatalogEntry(
        plugin_id=PLUGIN,
        contribution_id=CONTRIB,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(guest).hexdigest(),
        hooks=("on_event",),
        capabilities=("state",),
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / f"{name}.wasm",
        guest=guest,
    )


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_event_fx")
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {
        "character_sheet": {
            "ruleset_character": {
                "resources": {"hp": 12, "max_hp": 12},
                "conditions": {},
            },
        },
    }
    state = ruleset_runtime.state(instance)
    state["combat"] = {
        "status": "active",
        "round": 1,
        "turn_index": 0,
        "initiative": ["player:hero-1", "enemy:goblin"],
        "enemies": {
            "goblin": {"hp": 7, "max_hp": 7, "temp_hp": 2, "conditions": {}},
        },
    }
    state["party"] = {
        "companions": {
            "wolf": {
                "ruleset_character": {
                    "resources": {"hp": 11, "max_hp": 11},
                    "conditions": {},
                },
            },
        },
        "summons": {},
    }
    return instance


def _enemy(instance: GameInstance) -> dict:
    return instance.modules["ruleset_runtime"]["state"]["combat"]["enemies"]["goblin"]


def _wolf(instance: GameInstance) -> dict:
    return (
        instance.modules["ruleset_runtime"]["state"]["party"]["companions"]["wolf"]
        ["ruleset_character"]["resources"]
    )


def test_on_event_effect_on_enemy_ref_lands() -> None:
    instance = _instance()
    service = MechanicsHookService(MechanicsCatalog(entries=(_entry("guest_event_enemy"),)))
    result = service.dispatch_event(
        instance,
        event_id="evt-enemy-1",
        event_type="damage_applied",
        payload={"target": "enemy:goblin", "amount": 3},
        actor_ref="player:hero-1",
        matrix=DND2024_EFFECT_MATRIX,
        target_resolver=dnd2024_target_resolver(instance, actor_ref="player:hero-1"),
        effect_applier=dnd2024_effect_applier(),
    )
    assert result.diagnostics == ()
    assert len(result.outcomes) == 1
    assert result.outcomes[0].effects[0]["target"]["kind"] == "enemy"
    # The goblin carries 2 temp HP; the 2-point retaliatory strike is absorbed.
    assert _enemy(instance)["temp_hp"] == 0
    assert _enemy(instance)["hp"] == 7


def test_on_event_effect_on_companion_ref_lands() -> None:
    instance = _instance()
    service = MechanicsHookService(MechanicsCatalog(entries=(_entry("guest_event_companion"),)))
    result = service.dispatch_event(
        instance,
        event_id="evt-companion-1",
        event_type="damage_applied",
        payload={"target": "companion:wolf", "amount": 3},
        actor_ref="player:hero-1",
        matrix=DND2024_EFFECT_MATRIX,
        target_resolver=dnd2024_target_resolver(instance, actor_ref="player:hero-1"),
        effect_applier=dnd2024_effect_applier(),
    )
    assert result.diagnostics == ()
    assert len(result.outcomes) == 1
    assert result.outcomes[0].effects[0]["target"]["kind"] == "companion"
    assert _wolf(instance)["hp"] == 10
