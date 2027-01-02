"""C06: runtime adventure binding source, drift, and rule compatibility guards."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.test_c06_map_and_guard_isolation import _write_v2_pkg

ROOT = Path(__file__).resolve().parents[1]


def _fake_runtime():
    return SimpleNamespace(
        runtime_id="core:adventure",
        runtime_version=1,
        capabilities=SimpleNamespace(adventure_formats=("diceframe:adventure-graph-v2",)),
    )


def _domain(tmp_path, *, rule_for_game="freeform_fantasy"):
    from src.adventures.resolver import AdventureResolver
    from src.engine import game_registry as gr
    from src.lorebook.store import LorebookStore
    from src.webui.assembly import content_creator_domain as ccd

    store = LorebookStore(tmp_path / "lore.db")
    store.open()
    advs = tmp_path / "advs"
    advs.mkdir(exist_ok=True)
    bundle = ccd.assemble_content_creator_domain(ccd.ContentCreatorDomainDependencies(
        data_dir=tmp_path / "data",
        registry=gr.GameRegistry(tmp_path / "saves"),
        lorebook=store,
        rules_dir=ROOT / "templates" / "rules",
        worlds_dir=tmp_path / "worlds",
        adventures_dir=advs,
        builtin_adventures_dir=ROOT / "templates" / "adventures",
        load_rule_for_game=lambda inst: SimpleNamespace(
            rule_id=rule_for_game(inst) if callable(rule_for_game) else rule_for_game
        ),
        load_runtime_for_game=lambda inst: _fake_runtime(),
        get_adventure_resolver=lambda: AdventureResolver.from_directories(
            advs, ROOT / "templates" / "adventures",
        ),
    ))
    return bundle, store


def _bound_neutral_instance(tmp_path, aid="neutral:drift"):
    from src.adventures.resolver import AdventureResolver
    from src.engine.game_instance import GameInstance

    _write_v2_pkg(tmp_path / "advs", "pkg_neutral", aid, fact="original")
    resolver = AdventureResolver.from_directories(tmp_path / "advs", None)
    inst = GameInstance(game_key=("web", "c06-drift", "bot"), world_id="w_shared", rule_id="freeform_fantasy")
    binding = resolver.resolve_with_source(aid, "en", source_kind="builtin", source_id="").binding("w_shared")
    assert inst.bind_adventure(binding) is True
    return inst


def test_bound_package_drift_fails_closed_without_mutating_state(tmp_path):
    from src.webui.services import adventure_runtime as ar

    bundle, store = _domain(tmp_path)
    try:
        inst = _bound_neutral_instance(tmp_path)
        deps = bundle.adventure_runtime_dependencies
        assert ar.initialize_adventure_run(deps, inst)["ok"] is True

        adv_path = tmp_path / "advs" / "pkg_neutral" / "adventure.json"
        data = json.loads(adv_path.read_text(encoding="utf-8"))
        data["nodes"][0]["on_complete"][0]["op"]["value"] = "tampered"
        adv_path.write_text(json.dumps(data), encoding="utf-8")

        before_world = json.dumps(inst.world_state, sort_keys=True)
        before_prog = json.dumps(inst.modules, sort_keys=True)
        with pytest.raises(ValueError):
            ar.complete_adventure_node(deps, inst, "start")
        assert json.dumps(inst.world_state, sort_keys=True) == before_world
        assert json.dumps(inst.modules, sort_keys=True) == before_prog
    finally:
        store.close()


def test_rule_specific_adventure_enforces_rule_id_and_fallback(tmp_path):
    from src.adventures.resolver import AdventureResolver
    from src.webui.services import adventure_runtime as ar
    from tests.test_gal_sample_content import make_gal_instance

    fallback = {"rule_id": "gal_narrative"}
    bundle, store = _domain(tmp_path, rule_for_game=lambda inst: fallback["rule_id"])
    resolver = AdventureResolver.from_directories(None, ROOT / "templates" / "adventures")
    deps = bundle.adventure_runtime_dependencies
    try:
        gal = make_gal_instance(resolver)
        assert ar.initialize_adventure_run(deps, gal)["ok"] is True
        assert ar.complete_adventure_node(deps, gal, "n_arrival")["ok"] is True

        wrong = make_gal_instance(resolver)
        assert ar.initialize_adventure_run(deps, wrong)["ok"] is True
        wrong.rule_id = "freeform_fantasy"
        with pytest.raises(ValueError, match="rule_mismatch"):
            ar.complete_adventure_node(deps, wrong, "n_arrival")
        assert "story.met_wanqing" not in json.dumps(wrong.world_state)

        fb = make_gal_instance(resolver)
        assert ar.initialize_adventure_run(deps, fb)["ok"] is True
        fb.rule_id = ""
        fallback["rule_id"] = "freeform_fantasy"
        with pytest.raises(ValueError, match="rule_mismatch"):
            ar.complete_adventure_node(deps, fb, "n_arrival")
    finally:
        store.close()


def test_neutral_adventure_cross_rule_and_no_professional_hooks(tmp_path):
    from src.webui.services import adventure_runtime as ar

    bundle, store = _domain(tmp_path, rule_for_game="any_other_rule")
    calls = {"queue": 0, "eval": 0}

    def spy_eval(*args, **kwargs):
        calls["eval"] += 1
        return None

    def fake_queue(inst, intents):
        calls["queue"] += 1
        return []

    deps = replace(
        bundle.adventure_runtime_dependencies,
        queue_reward_intents=fake_queue,
        rules_evaluator=lambda inst: spy_eval,
    )
    try:
        inst = _bound_neutral_instance(tmp_path, aid="neutral:cross")
        assert ar.initialize_adventure_run(deps, inst)["ok"] is True
        assert ar.complete_adventure_node(deps, inst, "start")["ok"] is True
        assert calls["queue"] == 0 and calls["eval"] == 0
        assert inst.world_state["facts"]["k"]["value"] == "original"
    finally:
        store.close()
