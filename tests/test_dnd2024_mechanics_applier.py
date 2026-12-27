"""dnd2024 mechanics effect applier tests (L3c)."""

from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from src.content_modules.refs import parse_content_ref
from src.engine.game_instance import GameInstance
from src.engine.game_state import GameState
from src.engine.modules import ruleset_runtime
from src.plugin_host.mechanics import (
    MechanicsCatalog,
    MechanicsCatalogEntry,
    MechanicsHookService,
)
from src.plugin_host.mechanics.effects import ACTOR_TARGET_KINDS
from src.rulesets.dnd2024.mechanics_applier import (
    apply_dnd2024_effect,
    dnd2024_effect_applier,
    dnd2024_target_resolver,
    resolve_dnd2024_actor,
)
from src.rulesets.dnd2024.mechanics_effects import DND2024_EFFECT_MATRIX

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "example-pack"
CONTRIB = "core-mechanics"
PACK_NS = f"module:{PLUGIN}:{CONTRIB}"


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_applier")
    instance.state = GameState.ACTIVE_ACTION
    instance.players["hero-1"] = {
        "character_sheet": {
            "ruleset_character": {
                "resources": {
                    "hp": 12,
                    "max_hp": 12,
                    "class": {
                        "action_surge": {
                            "current": 1, "maximum": 2, "source_ref": "class:fighter",
                        },
                    },
                    "species": {
                        "breath_weapon": {
                            "current": 2, "maximum": 2, "source_ref": "species:dragonborn",
                        },
                    },
                },
                "conditions": {},
            },
        },
    }
    state = ruleset_runtime.state(instance)
    state["combat"] = {
        "round": 1,
        "turn_index": 0,
        "enemies": {
            "goblin": {
                "hp": 7, "max_hp": 7, "temp_hp": 2, "conditions": {},
            },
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
        "summons": {
            "spirit": {"hp": 5, "max_hp": 5, "conditions": {}},
        },
    }
    return instance


def _hero(instance: GameInstance) -> dict:
    return instance.players["hero-1"]["character_sheet"]["ruleset_character"]


def _enemy(instance: GameInstance) -> dict:
    return instance.modules["ruleset_runtime"]["state"]["combat"]["enemies"]["goblin"]


def _effect(op: str, target, **params) -> dict:
    return {"op": op, "target": target, **params}


TARGET_GOBLIN = {"source": f"module:{PLUGIN}", "kind": "npc", "id": "goblin"}
TARGET_HERO = {"source": f"module:{PLUGIN}", "kind": "player", "id": "hero-1"}


# ------------------------------------------------------------- target lookup


@pytest.mark.parametrize(
    ("raw", "kind", "actor_id"),
    [
        ("player:hero-1", "player", "hero-1"),
        ("npc:goblin", "enemy", "goblin"),
        ("companion:wolf", "companion", "wolf"),
        ("summon:spirit", "summon", "spirit"),
    ],
)
def test_target_resolver_finds_authoritative_actors(raw, kind, actor_id) -> None:
    instance = _instance()
    ref = parse_content_ref(
        raw, default_source=f"module:{PLUGIN}", extra_kinds=ACTOR_TARGET_KINDS,
    )
    actor = resolve_dnd2024_actor(instance, ref)
    assert actor is not None
    assert (actor.kind, actor.raw_id) == (kind, actor_id)
    assert dnd2024_target_resolver(instance)(ref) is True


def test_target_resolver_rejects_missing_or_unsupported_targets() -> None:
    instance = _instance()
    resolver = dnd2024_target_resolver(instance)
    for raw in ("npc:missing", "player:nobody", "companion:nobody", "summon:nobody", "spell:fireball"):
        ref = parse_content_ref(
            raw, default_source=f"module:{PLUGIN}", extra_kinds=ACTOR_TARGET_KINDS,
        )
        assert resolve_dnd2024_actor(instance, ref) is None
        assert resolver(ref) is False


# -------------------------------------------------------------- hp / damage


def test_deal_damage_absorbs_temp_hp_then_reduces_enemy_hp() -> None:
    instance = _instance()
    apply_dnd2024_effect(instance, _effect("deal_damage", TARGET_GOBLIN, amount=5))
    goblin = _enemy(instance)
    assert goblin["temp_hp"] == 0
    assert goblin["hp"] == 4
    assert goblin["conditions"] == {}


def test_deal_damage_zero_hp_marks_enemy_defeated_and_player_unconscious() -> None:
    instance = _instance()
    apply_dnd2024_effect(instance, _effect("deal_damage", TARGET_GOBLIN, amount=20))
    goblin = _enemy(instance)
    assert goblin["hp"] == 0
    assert goblin["conditions"]["defeated"] == {"source": "mechanics"}

    apply_dnd2024_effect(instance, _effect("deal_damage", TARGET_HERO, amount=50))
    hero = _hero(instance)
    assert hero["resources"]["hp"] == 0
    assert hero["conditions"]["unconscious"] == {"source": "mechanics"}


def test_heal_caps_at_max_and_clears_unconscious_and_death_saves() -> None:
    instance = _instance()
    hero = _hero(instance)
    hero["resources"]["hp"] = 0
    hero["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "death_saves": {"successes": 2, "failures": 1},
        "prone": {"source": "x"},
    }
    apply_dnd2024_effect(instance, _effect("heal", TARGET_HERO, amount=4))
    assert hero["resources"]["hp"] == 4
    assert "unconscious" not in hero["conditions"]
    assert hero["conditions"]["death_saves"] == {"successes": 0, "failures": 0}
    assert "prone" in hero["conditions"]

    apply_dnd2024_effect(instance, _effect("heal", TARGET_HERO, amount=100))
    assert hero["resources"]["hp"] == 12


def test_heal_on_enemy_is_capped_and_does_not_clear_defeated() -> None:
    instance = _instance()
    goblin = _enemy(instance)
    goblin["hp"] = 0
    goblin["conditions"]["defeated"] = {"source": "mechanics"}
    apply_dnd2024_effect(instance, _effect("heal", TARGET_GOBLIN, amount=3))
    assert goblin["hp"] == 3
    assert "defeated" in goblin["conditions"]
    apply_dnd2024_effect(instance, _effect("heal", TARGET_GOBLIN, amount=30))
    assert goblin["hp"] == 7


def test_invalid_amounts_and_missing_targets_are_rejected() -> None:
    instance = _instance()
    for effect in (
        _effect("deal_damage", TARGET_GOBLIN, amount=0),
        _effect("deal_damage", TARGET_GOBLIN, amount=-1),
        _effect("deal_damage", TARGET_GOBLIN, amount=1.5),
        _effect("heal", TARGET_GOBLIN, amount=0),
        _effect("deal_damage", {"kind": "npc", "id": "missing"}, amount=2),
        _effect("make_attack", TARGET_GOBLIN),
    ):
        with pytest.raises(ValueError):
            apply_dnd2024_effect(instance, effect)
    with pytest.raises(ValueError):
        apply_dnd2024_effect(instance, "not-an-effect")  # type: ignore[arg-type]


# ----------------------------------------------------------------- conditions


def test_apply_and_remove_conditions_write_existing_condition_shape() -> None:
    instance = _instance()
    apply_dnd2024_effect(
        instance, _effect("apply_condition", TARGET_GOBLIN, condition="prone", duration_rounds=3),
    )
    goblin = _enemy(instance)
    assert goblin["conditions"]["prone"] == {
        "source": "mechanics",
        "turns_remaining": 3,
    }

    apply_dnd2024_effect(instance, _effect("apply_condition", TARGET_HERO, condition="blinded"))
    hero = _hero(instance)
    assert hero["conditions"]["blinded"] == {"source": "mechanics"}

    apply_dnd2024_effect(instance, _effect("remove_condition", TARGET_GOBLIN, condition="prone"))
    assert "prone" not in goblin["conditions"]

    for bad in ("banana", "", None, 3):
        with pytest.raises(ValueError):
            apply_dnd2024_effect(
                instance, _effect("apply_condition", TARGET_GOBLIN, condition=bad),
            )
    with pytest.raises(ValueError):
        apply_dnd2024_effect(
            instance, _effect("apply_condition", TARGET_GOBLIN, condition="prone", duration_rounds=0),
        )
    with pytest.raises(ValueError):
        apply_dnd2024_effect(
            instance, _effect("remove_condition", TARGET_GOBLIN, condition="banana"),
        )


# ------------------------------------------------------------------ resources


def test_resource_ops_clamp_class_and_species_pools() -> None:
    instance = _instance()
    hero = _hero(instance)

    apply_dnd2024_effect(
        instance, _effect("add_resource", TARGET_HERO, resource="action_surge", amount=1),
    )
    assert hero["resources"]["class"]["action_surge"]["current"] == 2
    apply_dnd2024_effect(
        instance, _effect("add_resource", TARGET_HERO, resource="action_surge", amount=5),
    )
    assert hero["resources"]["class"]["action_surge"]["current"] == 2

    apply_dnd2024_effect(
        instance, _effect("consume_resource", TARGET_HERO, resource="breath_weapon", amount=5),
    )
    assert hero["resources"]["species"]["breath_weapon"]["current"] == 0

    apply_dnd2024_effect(
        instance, _effect("restore_resource", TARGET_HERO, resource="breath_weapon", amount=1),
    )
    assert hero["resources"]["species"]["breath_weapon"]["current"] == 2


def test_resource_ops_reject_unknown_or_non_pool_resources() -> None:
    instance = _instance()
    for resource in ("hp", "unknown_pool"):
        for op in ("add_resource", "consume_resource", "restore_resource"):
            with pytest.raises(ValueError):
                apply_dnd2024_effect(
                    instance, _effect(op, TARGET_HERO, resource=resource, amount=1),
                )
    with pytest.raises(ValueError):
        apply_dnd2024_effect(
            instance, _effect("add_resource", TARGET_GOBLIN, resource="action_surge", amount=1),
        )


# -------------------------------------------------- hooks + applier end to end


def _entry(name: str, hooks: tuple[str, ...]) -> MechanicsCatalogEntry:
    guest = (FIXTURES / f"{name}.wasm").read_bytes()
    return MechanicsCatalogEntry(
        plugin_id=PLUGIN,
        contribution_id=CONTRIB,
        version="1.0.0",
        digest="sha256:" + hashlib.sha256(guest).hexdigest(),
        hooks=hooks,
        capabilities=("rng", "state"),
        state_schema_version=1,
        limits={},
        directory=FIXTURES,
        entry_path=FIXTURES / f"{name}.wasm",
        guest=guest,
    )


def test_hooks_resolve_runs_through_the_dnd2024_matrix_and_applier() -> None:
    pytest.importorskip("wasmtime")
    instance = _instance()
    service = MechanicsHookService(
        MechanicsCatalog(
            entries=(_entry("guest_hook_router", ("available_actions", "resolve")),),
        ),
    )
    intent = {
        "type": "mechanics.action",
        "action": f"{PACK_NS}.strike",
        "action_id": "act-applier-1",
        "params": {"bonus": 2},
    }
    outcome = service.resolve_action(
        instance,
        intent=intent,
        actor_ref="player:hero-1",
        matrix=DND2024_EFFECT_MATRIX,
        target_resolver=dnd2024_target_resolver(instance),
        effect_applier=dnd2024_effect_applier(),
    )
    assert outcome.replayed is False
    assert _enemy(instance)["hp"] == 6
    assert _enemy(instance)["temp_hp"] == 0
    slot = instance.modules["mechanics"][PLUGIN][CONTRIB]
    assert slot["scopes"] == {"game": {"counter": 1}}

    replay = service.resolve_action(
        instance,
        intent=copy.deepcopy(intent),
        actor_ref="player:hero-1",
        matrix=DND2024_EFFECT_MATRIX,
        target_resolver=dnd2024_target_resolver(instance),
        effect_applier=dnd2024_effect_applier(),
    )
    assert replay.replayed is True
    assert _enemy(instance)["hp"] == 6


def test_on_event_dispatch_applies_effects_through_the_dnd2024_applier() -> None:
    pytest.importorskip("wasmtime")
    instance = _instance()
    service = MechanicsHookService(
        MechanicsCatalog(entries=(_entry("guest_effects", ("on_event",)),)),
    )
    result = service.dispatch_event(
        instance,
        event_id="evt-1",
        event_type="damage_applied",
        payload={"amount": 3, "source": "engine"},
        actor_ref="player:hero-1",
        matrix=DND2024_EFFECT_MATRIX,
        target_resolver=dnd2024_target_resolver(instance),
        effect_applier=dnd2024_effect_applier(),
    )
    assert result.diagnostics == ()
    assert len(result.outcomes) == 1
    assert [effect["op"] for effect in result.outcomes[0].effects] == ["deal_damage"]
    assert _enemy(instance)["hp"] == 6


def test_dnd2024_matrix_enables_only_neutral_subset_for_the_applier() -> None:
    assert DND2024_EFFECT_MATRIX.runtime_id == "core:dnd2024"
    assert DND2024_EFFECT_MATRIX.supports("deal_damage")
    assert not DND2024_EFFECT_MATRIX.supports("make_attack")
