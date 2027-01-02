"""Server-authoritative choice availability & viewer-safe lock_hints projection."""
from __future__ import annotations

from pathlib import Path

from src.adventures import AdventureResolver
from src.engine.game_instance import GameInstance
from src.engine.modules import affection, game_config
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.services import adventure_runtime, adventures

TEMPLATES_ADVENTURES = Path(__file__).resolve().parents[1] / "templates" / "adventures"
ADVENTURE_ID = "core:lighthouse_summer"
HEROINE = "林晚晴"


def _lighthouse_deps(instance: GameInstance):
    from tests.test_adventure_v2_runtime import _deps as _rt_deps

    resolver = AdventureResolver.single_directory(TEMPLATES_ADVENTURES, source_kind="builtin")
    runtime_deps = _rt_deps(resolver)
    adv_deps = adventures.AdventureDependencies(
        adventure_loader=resolver,
        adventure_resolver=resolver,
        list_instances=lambda: [instance],
        load_rule_by_id=lambda *_: None,
        ruleset_registry=RulesetRuntimeRegistry(),
        default_runtime_requirement=lambda: {"id": "core:adventure", "minimum_version": 1},
    )
    return resolver, runtime_deps, adv_deps


def _lighthouse_instance(resolver: AdventureResolver) -> GameInstance:
    instance = GameInstance(
        game_key=("web", "choice-avail", "bot"),
        world_id="horizon_strait",
        rule_id="gal_narrative",
        language="zh-CN",
        gm_uid="gm",
    )
    binding = resolver.resolve_with_source(ADVENTURE_ID, "zh-CN").binding("horizon_strait")
    assert instance.bind_adventure(binding) is True
    game_config.replace_solo_mode(instance, True)
    instance.npcs[HEROINE] = {"name": HEROINE, "character_name": HEROINE}
    return instance


def _decision_transitions(projection: dict) -> dict[str, dict]:
    nodes = projection["adventure"]["projection"]["nodes"]
    decision = next(node for node in nodes if node["id"] == "n_confession")
    return {t["choice_id"]: t for t in decision["transitions"]}


def test_affection_choice_reports_lock_hint_when_missing_or_insufficient() -> None:
    resolver, runtime_deps, adv_deps = _lighthouse_deps(GameInstance(("web", "tmp", "bot"), "horizon_strait"))
    instance = _lighthouse_instance(resolver)
    adv_deps = adventures.AdventureDependencies(
        adventure_loader=resolver,
        adventure_resolver=resolver,
        list_instances=lambda: [instance],
        load_rule_by_id=lambda *_: None,
        ruleset_registry=RulesetRuntimeRegistry(),
        default_runtime_requirement=lambda: {"id": "core:adventure", "minimum_version": 1},
    )
    adventure_runtime.initialize_adventure_run(runtime_deps, instance)

    # No affection score yet -> current is None, confess is locked.
    proj_none = adventures.game_adventure_projection(adv_deps, instance, viewer_is_gm=False, viewer_uid="p1")
    transitions = _decision_transitions(proj_none)
    assert transitions["confess"]["available"] is False
    assert transitions["confess"]["lock_hints"] == [{
        "type": "affection.score",
        "subject": HEROINE,
        "required": 40,
        "current": None,
    }]
    assert transitions["stay_friends"]["available"] is True
    assert transitions["stay_friends"]["lock_hints"] == []
    assert transitions["drift_apart"]["available"] is True
    assert transitions["drift_apart"]["lock_hints"] == []

    # Score below threshold -> current is 28.
    affection.adjust(instance, HEROINE, 28)
    proj_low = adventures.game_adventure_projection(adv_deps, instance, viewer_is_gm=False, viewer_uid="p1")
    transitions_low = _decision_transitions(proj_low)
    assert transitions_low["confess"]["available"] is False
    assert transitions_low["confess"]["lock_hints"] == [{
        "type": "affection.score",
        "subject": HEROINE,
        "required": 40,
        "current": 28,
    }]

    # Score reaches threshold -> unlocked with empty lock_hints.
    affection.adjust(instance, HEROINE, 12)
    proj_open = adventures.game_adventure_projection(adv_deps, instance, viewer_is_gm=False, viewer_uid="p1")
    transitions_open = _decision_transitions(proj_open)
    assert transitions_open["confess"]["available"] is True
    assert transitions_open["confess"]["lock_hints"] == []


def test_private_world_gate_fails_closed_without_leaking_hints(tmp_path: Path) -> None:
    import json

    graph = {
        "schema_version": 2,
        "kind": "adventure",
        "id": "secret_gate",
        "source_ref": "diceframe-test:secret-gate",
        "recommended_world_id": "w",
        "automation_level": "guided",
        "format": "diceframe:adventure-graph-v2",
        "chapters": [],
        "nodes": [
            {
                "id": "gate",
                "type": "decision",
                "choice_mode": "exclusive",
                "transitions": [
                    {
                        "to": "after",
                        "choice_id": "secret_key_route",
                        "choice_label": "Try the locked door",
                        "conditions": [
                            {"type": "world.fact_equals", "key": "secret.has_key", "value": True},
                        ],
                    },
                    {
                        "to": "after",
                        "choice_id": "hidden_npc_route",
                        "choice_label": "Call the shadowy figure",
                        "conditions": [
                            {"type": "affection.score", "id": "secret_mastermind", "value": 50},
                        ],
                    },
                    {
                        "to": "after",
                        "choice_id": "walk_away",
                        "choice_label": "Walk away",
                    },
                ],
            },
            {"id": "after", "type": "scene", "transitions": []},
        ],
        "objectives": [],
        "milestones": [],
        "start_node_ids": ["gate"],
    }
    pkg = tmp_path / "adventures" / "secret_gate"
    (pkg / "locales" / "zh-CN").mkdir(parents=True, exist_ok=True)
    (pkg / "manifest.json").write_text(json.dumps({
        "schema_version": 1,
        "adventure_id": "user:secret_gate",
        "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2",
        "world_policy": "portable",
        "recommended_world_id": "w",
        "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
        "default_locale": "zh-CN",
        "supported_locales": ["zh-CN"],
    }, ensure_ascii=False), encoding="utf-8")
    (pkg / "adventure.json").write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    (pkg / "locales" / "zh-CN" / "adventure.json").write_text(json.dumps({
        "locale_schema_version": 1,
        "locale": "zh-CN",
        "target": {"kind": "adventure", "id": "secret_gate"},
        "fields": {"tutorial": {"name": "Secret Gate", "summary": "test"}},
    }, ensure_ascii=False), encoding="utf-8")

    resolver = AdventureResolver.single_directory(tmp_path / "adventures", source_kind="user")
    instance = GameInstance(
        game_key=("web", "secret-gate", "bot"),
        world_id="w",
        language="zh-CN",
        gm_uid="gm",
    )
    game_config.replace_solo_mode(instance, False)
    instance.world_state["entities"]["secret_mastermind"] = {
        "entity_id": "secret_mastermind",
        "kind": "npc",
        "visibility": "gm",
        "source_ref": "test",
    }
    assert instance.bind_adventure(resolver.resolve_with_source("user:secret_gate", "zh-CN").binding("w"))
    deps = adventures.AdventureDependencies(
        adventure_loader=resolver,
        adventure_resolver=resolver,
        list_instances=lambda: [instance],
        load_rule_by_id=lambda *_: None,
        ruleset_registry=RulesetRuntimeRegistry(),
        default_runtime_requirement=lambda: {},
    )
    proj = adventures.game_adventure_projection(deps, instance, viewer_is_gm=False, viewer_uid="alice")
    gate_node = next(n for n in proj["adventure"]["projection"]["nodes"] if n["id"] == "gate")
    by_id = {t["choice_id"]: t for t in gate_node["transitions"]}
    assert by_id["secret_key_route"]["available"] is False
    assert by_id["secret_key_route"]["lock_hints"] == []
    assert by_id["hidden_npc_route"]["available"] is False
    assert by_id["hidden_npc_route"]["lock_hints"] == []
    assert by_id["walk_away"]["available"] is True
    assert by_id["walk_away"]["lock_hints"] == []
    serialized = str(proj)
    assert "world.fact_equals" not in serialized
    assert "secret.has_key" not in serialized
    assert "secret_mastermind" not in serialized
