"""dnd2024 mechanics effect applier tests (L3c)."""

from __future__ import annotations

import copy
import hashlib
import json
from functools import cache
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
from src.plugin_host.mechanics.catalog import MechanicsSource
from src.plugin_host.mechanics.effects import ACTOR_TARGET_KINDS
from src.rulesets.dnd2024.mechanics_applier import (
    apply_dnd2024_effect,
    dnd2024_effect_applier,
    dnd2024_entity_resolver,
    dnd2024_target_resolver,
    resolve_dnd2024_actor,
)
from src.rulesets.dnd2024.mechanics_binding import Dnd2024MechanicsBinding
from src.rulesets.dnd2024.mechanics_effects import DND2024_EFFECT_MATRIX
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "mechanics"
PLUGIN = "example-pack"
CONTRIB = "core-mechanics"
PACK_NS = f"module:{PLUGIN}:{CONTRIB}"


@cache
def _character_sheet() -> dict:
    runtime = Dnd2024Runtime()
    preset = next(
        option for option in runtime.builder_choices(None, {"locale": "en"})["quick_presets"]
        if option["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(None, {**preset["draft"], "locale": "en", "name": "Hero"})
    resources = sheet["ruleset_character"]["resources"]
    resources.update({"hp": 12, "max_hp": 12})
    resources.setdefault("class", {})["action_surge"] = {
        "current": 1, "maximum": 2, "source_ref": "class:fighter",
    }
    resources.setdefault("species", {})["breath_weapon"] = {
        "current": 2, "maximum": 2, "source_ref": "species:dragonborn",
    }
    return sheet


def _instance() -> GameInstance:
    instance = GameInstance(game_key=("web", "target", "account"), run_id="run_applier")
    instance.state = GameState.ACTIVE_ACTION
    sheet = copy.deepcopy(_character_sheet())
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    instance.players["hero-1"] = {"character_sheet": sheet}
    state = ruleset_runtime.state(instance)
    state["combat"] = {
        "status": "active",
        "round": 1,
        "turn_index": 0,
        "initiative": ["player:hero-1", "enemy:goblin"],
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
    assert dnd2024_target_resolver(instance, actor_ref="player:hero-1")(ref) is True
    assert dnd2024_target_resolver(instance, viewer_is_gm=True)(ref) is True


def test_target_resolver_rejects_missing_or_unsupported_targets() -> None:
    instance = _instance()
    resolver = dnd2024_target_resolver(instance, actor_ref="player:hero-1")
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
    assert "defeated" in goblin["conditions"]

    apply_dnd2024_effect(instance, _effect("deal_damage", TARGET_HERO, amount=50))
    hero = _hero(instance)
    assert hero["resources"]["hp"] == 0
    assert hero["conditions"]["unconscious"] == {"source": "zero_hp"}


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
    assert _enemy(instance)["hp"] == 3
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
        target_resolver=dnd2024_target_resolver(instance, actor_ref="player:hero-1"),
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
        target_resolver=dnd2024_target_resolver(instance, actor_ref="player:hero-1"),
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
        target_resolver=dnd2024_target_resolver(instance, actor_ref="player:hero-1"),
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


# --------------------------------------------------- enemy targets + admission


def test_enemy_target_kind_is_a_valid_effect_target() -> None:
    instance = _instance()
    ref = parse_content_ref(
        "enemy:goblin", default_source=f"module:{PLUGIN}", extra_kinds=ACTOR_TARGET_KINDS,
    )
    assert ref.kind == "enemy"
    actor = resolve_dnd2024_actor(instance, ref)
    assert actor is not None and (actor.kind, actor.raw_id) == ("enemy", "goblin")
    assert dnd2024_target_resolver(instance, actor_ref="player:hero-1")(ref) is True
    resolver = dnd2024_target_resolver(instance, actor_ref="player:hero-1")
    apply_dnd2024_effect(
        instance,
        {
            "op": "deal_damage",
            "target": {"source": f"module:{PLUGIN}", "kind": "enemy", "id": "goblin"},
            "amount": 4,
        },
    )
    assert _enemy(instance)["hp"] == 5
    assert resolver(ref) is True


def test_target_resolver_without_actor_context_fails_closed_for_non_gm() -> None:
    instance = _instance()
    ref = parse_content_ref(
        "npc:goblin", default_source=f"module:{PLUGIN}", extra_kinds=ACTOR_TARGET_KINDS,
    )
    assert dnd2024_target_resolver(instance)(ref) is False
    assert dnd2024_target_resolver(instance, actor_ref="player:missing")(ref) is False


def test_target_resolver_hides_enemies_outside_active_combat() -> None:
    instance = _instance()
    combat = instance.modules["ruleset_runtime"]["state"]["combat"]
    combat["status"] = "idle"
    ref = parse_content_ref(
        "npc:goblin", default_source=f"module:{PLUGIN}", extra_kinds=ACTOR_TARGET_KINDS,
    )
    assert dnd2024_target_resolver(instance, actor_ref="player:hero-1")(ref) is False
    # GM keeps full visibility.
    assert dnd2024_target_resolver(instance, viewer_is_gm=True)(ref) is True


def _admission_instance() -> GameInstance:
    instance = _instance()
    combat = instance.modules["ruleset_runtime"]["state"]["combat"]
    goblin = combat["enemies"]["goblin"]
    goblin["actor_id"] = "enemy:goblin"
    return instance


def test_admit_action_player_on_own_turn_succeeds() -> None:
    from src.rulesets.dnd2024.mechanics_applier import dnd2024_admit_action

    instance = _admission_instance()
    admission = dnd2024_admit_action(instance, requester_id="hero-1", requester_is_gm=False)
    assert admission.error_code == ""
    assert admission.actor_ref == "player:hero-1"


def test_admit_action_player_off_turn_is_rejected() -> None:
    from src.rulesets.dnd2024.mechanics_applier import dnd2024_admit_action

    instance = _admission_instance()
    combat = instance.modules["ruleset_runtime"]["state"]["combat"]
    combat["turn_index"] = 1
    admission = dnd2024_admit_action(instance, requester_id="hero-1", requester_is_gm=False)
    assert admission.error_code == "INTENT_REJECTED"
    assert "not this actor" in admission.error_detail


def test_admit_action_rejects_ai_controlled_and_dead_seats() -> None:
    from src.engine.player_control import set_control
    from src.rulesets.dnd2024.mechanics_applier import dnd2024_admit_action

    instance = _admission_instance()
    set_control(instance, "hero-1", "ai")
    admission = dnd2024_admit_action(instance, requester_id="hero-1", requester_is_gm=False)
    assert admission.error_code == "PLAYER_AI_CONTROLLED"

    instance = _admission_instance()
    hero = _hero(instance)
    hero["resources"]["hp"] = 0
    admission = dnd2024_admit_action(instance, requester_id="hero-1", requester_is_gm=False)
    assert admission.error_code == "ACTOR_DECEASED"


def test_admit_action_gm_proxies_current_combat_actor_rules(monkeypatch) -> None:
    from src.rulesets.dnd2024.mechanics_applier import dnd2024_admit_action

    instance = _admission_instance()
    combat = instance.modules["ruleset_runtime"]["state"]["combat"]
    combat["turn_index"] = 1  # enemy:goblin is acting
    admission = dnd2024_admit_action(instance, requester_id="gm-user", requester_is_gm=True)
    assert admission.error_code == ""
    assert admission.actor_ref == "enemy:goblin"

    # A GM may not act for a human-controlled player seat.
    instance = _admission_instance()
    combat = instance.modules["ruleset_runtime"]["state"]["combat"]
    combat["turn_index"] = 0
    admission = dnd2024_admit_action(instance, requester_id="gm-user", requester_is_gm=True)
    assert admission.error_code == "mechanics_actor_unavailable"


def test_admit_action_gm_outside_combat_needs_a_player_seat() -> None:
    from src.rulesets.dnd2024.mechanics_applier import dnd2024_admit_action

    instance = _admission_instance()
    combat = instance.modules["ruleset_runtime"]["state"]["combat"]
    combat["status"] = "idle"
    rejected = dnd2024_admit_action(instance, requester_id="gm-user", requester_is_gm=True)
    assert rejected.error_code == "mechanics_actor_unavailable"

    instance.players["gm-user"] = copy.deepcopy(instance.players["hero-1"])
    admitted = dnd2024_admit_action(instance, requester_id="gm-user", requester_is_gm=True)
    assert admitted.error_code == ""
    assert admitted.actor_ref == "player:gm-user"

# --------------------------------------------------- review round 2: port


def test_entity_resolver_projects_ruleset_owned_combat_entities() -> None:
    instance = _instance()
    _enemy(instance)["name"] = "Goblin"
    resolve = dnd2024_entity_resolver(instance)
    enemy = resolve("enemy:goblin")
    assert enemy == {
        "kind": "enemy",
        "name": "Goblin",
        "health": {"hp": 7, "max_hp": 7, "temp_hp": 2},
        "conditions": [],
    }
    hero = resolve("player:hero-1")
    assert hero["kind"] == "player"
    assert hero["health"]["hp"] == 12
    assert resolve("enemy:missing") is None
    assert resolve("not-a-ref") is None


def test_damage_type_applies_enemy_resistances_immunities_and_vulnerabilities() -> None:
    instance = _instance()
    goblin = _enemy(instance)
    goblin["resist_damage_types"] = ["fire"]
    goblin["immune_damage_types"] = ["poison"]
    goblin["vulnerable_damage_types"] = ["cold"]
    apply_dnd2024_effect(
        instance, _effect("deal_damage", TARGET_GOBLIN, amount=5, damage_type="fire"),
    )
    assert _enemy(instance)["hp"] == 7  # 5 -> 2 after resistance, absorbed by 2 temp HP
    assert _enemy(instance)["temp_hp"] == 0
    apply_dnd2024_effect(
        instance, _effect("deal_damage", TARGET_GOBLIN, amount=5, damage_type="poison"),
    )
    assert _enemy(instance)["hp"] == 7
    apply_dnd2024_effect(
        instance, _effect("deal_damage", TARGET_GOBLIN, amount=2, damage_type="cold"),
    )
    assert _enemy(instance)["hp"] == 3
    # Unknown damage types keep their rolled amount untouched.
    apply_dnd2024_effect(
        instance, _effect("deal_damage", TARGET_GOBLIN, amount=1, damage_type="acid"),
    )
    assert _enemy(instance)["hp"] == 2

def test_example_pack_runs_through_the_dnd2024_binding() -> None:
    pytest.importorskip("wasmtime")
    pack_dir = ROOT / "plugins" / "examples" / "mechanics-demo"
    manifest = json.loads((pack_dir / "plugin.json").read_text(encoding="utf-8"))
    catalog = MechanicsCatalog.from_sources([
        MechanicsSource(
            plugin_id="mechanics-demo", directory=pack_dir, manifest=manifest, enabled=True,
        ),
    ])
    assert catalog.diagnostics == ()
    service = MechanicsHookService(catalog)
    binding = Dnd2024MechanicsBinding()
    instance = _instance()

    derived = service.derive_overlay(instance, subject_ref="player:hero-1")
    assert derived.diagnostics == ()
    assert derived.derived == {"module:mechanics-demo:demo-mechanics.strike_bonus": 2}

    offered = service.available_actions(instance, subject_ref="player:hero-1")
    assert offered.diagnostics == ()
    assert [action["id"] for action in offered.actions] == [
        "module:mechanics-demo:demo-mechanics.strike",
    ]
    intent = {
        "type": "mechanics.action",
        "action": offered.actions[0]["id"],
        "action_id": "act-demo-binding-1",
        "params": {"target": "npc:goblin"},
    }
    outcome = service.resolve_action(
        instance,
        intent=intent,
        actor_ref="player:hero-1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(instance, actor_ref="player:hero-1"),
        effect_applier=binding.effect_applier(),
    )
    assert outcome.replayed is False
    assert [effect["op"] for effect in outcome.effects] == ["deal_damage"]
    # The fixture goblin carries 2 temp HP, which absorbs the 2-point strike.
    assert _enemy(instance)["hp"] == 7
    assert _enemy(instance)["temp_hp"] == 0
    assert instance.modules["mechanics"]["mechanics-demo"]["demo-mechanics"]["scopes"] == {
        "game": {"strikes": 1},
    }

    replay = service.resolve_action(
        instance,
        intent=copy.deepcopy(intent),
        actor_ref="player:hero-1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(instance, actor_ref="player:hero-1"),
        effect_applier=binding.effect_applier(),
    )
    assert replay.replayed is True
    assert _enemy(instance)["hp"] == 7

    event = service.dispatch_event(
        instance,
        event_id="evt-demo-binding-1",
        event_type="damage_applied",
        payload={"target": "npc:goblin"},
        actor_ref="player:hero-1",
        matrix=binding.matrix(),
        target_resolver=binding.target_resolver(instance, actor_ref="player:hero-1"),
        effect_applier=binding.effect_applier(),
    )
    assert event.diagnostics == ()
    assert len(event.outcomes) == 1
    assert event.outcomes[0].view == {"note": "event"}
