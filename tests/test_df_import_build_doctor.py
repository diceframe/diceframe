from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

import pytest

from df_import_fixture import (
    build_sample,
    featured_plan,
    mutated_plan,
    node_by_id,
    sample_plan,
)
from tools.df_import.build import build, render_plugin_files
from tools.df_import.doctor import doctor
from tools.df_import.plan import PlanError

EXPECTED_FILES = [
    "adventures/demo_ch1/adventure.json",
    "adventures/demo_ch1/locales/en/adventure.json",
    "adventures/demo_ch1/manifest.json",
    "config.schema.json",
    "content/lorebooks/gm-notes.json",
    "content/worlds/demo_isle.json",
    "packs/dnd2024/encounters.json",
    "packs/dnd2024/monsters.json",
    "packs/dnd2024/npcs.json",
    "plugin.json",
]


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, payload) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _patch(path: Path, mutate) -> None:
    payload = _read(path)
    mutate(payload)
    _write(path, payload)


def _codes(report: dict) -> set[str]:
    return {item["code"] for item in report["issues"]}


def _without_smoke(plan: dict, build_dir: Path, **kwargs) -> dict:
    return doctor(plan, build_dir, work_root=build_dir.parent, run_smoke_checks=False, **kwargs)


# ---- build ----------------------------------------------------------------


def test_build_writes_expected_tree_and_forced_defaults(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    actual = sorted(
        path.relative_to(build_dir).as_posix()
        for path in build_dir.rglob("*") if path.is_file()
    )
    assert actual == sorted(EXPECTED_FILES)

    plugin = _read(build_dir / "plugin.json")
    assert plugin["id"] == "demo-isle-ch1"
    assert plugin["plugin_type"] == "content-pack"
    assert plugin["content_profile"] == "adventure-module"
    assert plugin["content_delivery_mode"] == "catalog"
    assert plugin["adventure_packages"] == ["adventures/demo_ch1"]
    assert plugin["ruleset_catalogs"] == ["packs/dnd2024"]
    assert plugin["contributes"] == {
        "world_templates": ["content/worlds/*.json"],
        "lorebooks": ["content/lorebooks/*.json"],
    }
    schema = _read(build_dir / "config.schema.json")
    assert schema["properties"]["enabled"]["type"] == "boolean"

    manifest = _read(build_dir / "adventures/demo_ch1/manifest.json")
    assert manifest["format"] == "diceframe:adventure-graph-v2"
    assert manifest["world_policy"] == "fixed"
    assert manifest["recommended_world_id"] == "demo_isle"
    assert manifest["required_runtime"] == {"id": "core:dnd2024", "minimum_version": 1}
    assert manifest["supported_locales"] == ["en"]

    adventure = _read(build_dir / "adventures/demo_ch1/adventure.json")
    assert adventure["recommended_world_id"] == "demo_isle"
    assert adventure["source_ref"] == "module:demo-isle-ch1"
    assert len(adventure["nodes"]) == 4
    locale = _read(build_dir / "adventures/demo_ch1/locales/en/adventure.json")
    assert set(locale["fields"]) == {"name", "summary"}

    for path in build_dir.rglob("*.json"):
        assert "reference_policy" not in _read(path), path

    monsters = _read(build_dir / "packs/dnd2024/monsters.json")
    assert [record["profile_id"] for record in monsters] == ["sewer_rat", "dock_crab"]
    assert all(record["source_ref"] == "module:demo-isle-ch1" for record in monsters)
    encounters = _read(build_dir / "packs/dnd2024/encounters.json")
    assert encounters[0]["enemies"] == [{"ref": "monster:sewer_rat", "count": 1}]
    assert encounters[0]["source_ref"] == "module:demo-isle-ch1"

    world = _read(build_dir / "content/worlds/demo_isle.json")
    assert world["id"] == "demo_isle" and world["world_id"] == "demo_isle"
    assert world["world_name"] == "Demo Isle"
    assert world["default_rule"] == "dnd2024_srd"
    assert world["world_schema_version"] == 3
    assert world["primary_lorebook_ref"] == "module:demo-isle-ch1:lorebook:gm-notes"
    assert "starter_lorebook" not in world

    book = _read(build_dir / "content/lorebooks/gm-notes.json")
    assert book["id"] == "gm-notes"
    assert book["entries"][0]["visibility"] == "gm"
    assert book["entries"][0]["uid"] == 1


def test_build_is_idempotent_and_clears_stale_files(tmp_path) -> None:
    plan = sample_plan()
    build_dir = tmp_path / "build" / "demo-isle-ch1"
    first = build(plan, build_dir)
    snapshot = {
        path.relative_to(build_dir).as_posix(): path.read_bytes()
        for path in build_dir.rglob("*") if path.is_file()
    }
    stale = build_dir / "stale.json"
    stale.write_text("{}", encoding="utf-8")
    second = build(plan, build_dir)
    after = {
        path.relative_to(build_dir).as_posix(): path.read_bytes()
        for path in build_dir.rglob("*") if path.is_file()
    }
    assert first["plan_digest"] == second["plan_digest"]
    assert after == snapshot
    assert not stale.exists()


def test_render_plugin_files_matches_build(tmp_path) -> None:
    plan = sample_plan()
    files = render_plugin_files(plan)
    assert sorted(files) == sorted(EXPECTED_FILES)
    build_dir = build_sample(tmp_path, plan)
    for relative, payload in files.items():
        assert _read(build_dir / relative) == payload


def test_build_refuses_foreign_or_file_target(tmp_path) -> None:
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "plugin.json").write_text(json.dumps({"id": "someone-else"}), encoding="utf-8")
    with pytest.raises(PlanError, match="not a build of"):
        build(sample_plan(), foreign)

    file_target = tmp_path / "out-file"
    file_target.write_text("x", encoding="utf-8")
    with pytest.raises(PlanError, match="not a directory"):
        build(sample_plan(), file_target)


def test_build_rejects_invalid_plan(tmp_path) -> None:
    plan = sample_plan()
    plan["module"]["plugin_id"] = "Bad_ID"
    with pytest.raises(PlanError):
        build(plan, tmp_path / "build" / "demo-isle-ch1")


# ---- doctor (static checks) ------------------------------------------------


def test_doctor_clean_synthetic_plan_passes_without_smoke(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    report = _without_smoke(sample_plan(), build_dir)
    assert report["ok"] is True
    assert report["issues"] == []
    assert all(report["checks"].values())
    assert report["plan_digest"].startswith("sha256:")
    assert report["package_digest"].startswith("sha256:")
    assert report["smoke"]["skipped"] is True


def test_doctor_resolves_core_based_variant_with_injected_core_source(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    _patch(
        build_dir / "packs/dnd2024/monsters.json",
        lambda payload: payload.append({
            "kind": "monster",
            "profile_id": "goblin_scout",
            "name": "Goblin Scout",
            "source_ref": "module:demo-isle-ch1",
            "base": {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
            "overrides": {"hp": 9},
        }),
    )
    report = _without_smoke(sample_plan(), build_dir)
    assert report["ok"] is True, report
    assert report["issues"] == []


def test_build_preserves_ability_rules_variants_and_encounter_overrides(tmp_path) -> None:
    plan = featured_plan()
    build_dir = build_sample(tmp_path, plan)

    monsters = _read(build_dir / "packs/dnd2024/monsters.json")
    assert monsters[0]["ability_rules"][0]["id"] == "moss_hide"
    assert monsters[2]["profile_id"] == "goblin_scout"
    assert monsters[2]["base"] == {
        "source": "core:srd", "kind": "monster", "id": "goblin-warrior",
    }
    assert monsters[2]["overrides"]["hp"] == 9
    assert monsters[2]["overrides"]["ability_rules"][0]["id"] == "pack_call"
    assert monsters[2]["source_ref"] == "module:demo-isle-ch1"
    assert "hp" not in monsters[2]

    npcs = _read(build_dir / "packs/dnd2024/npcs.json")
    assert npcs[0]["ability_rules"][0]["id"] == "swift_wings"

    encounters = _read(build_dir / "packs/dnd2024/encounters.json")
    assert encounters[0]["enemies"][0] == {
        "ref": "monster:sewer_rat", "count": 1, "overrides": {"hp": 9},
    }
    assert encounters[1]["enemies"][0] == {"ref": "monster:dock_crab", "count": 1}

    files = render_plugin_files(plan)
    for relative, payload in files.items():
        assert _read(build_dir / relative) == payload


def test_doctor_passes_with_featured_plan_without_smoke(tmp_path) -> None:
    plan = featured_plan()
    build_dir = build_sample(tmp_path, plan)
    report = _without_smoke(plan, build_dir)
    assert report["ok"] is True, report["issues"]
    assert report["issues"] == []
    assert report["checks"]["catalog_contract"] is True


def test_doctor_accepts_migrated_trait_rule_through_variant_overrides(tmp_path) -> None:
    plan = featured_plan()
    plan["catalogs"]["monsters"][2]["overrides"] = {
        "hp": 9,
        "traits": [{
            "id": "pack_tactics",
            "name": "Pack Tactics",
            "text": "The scout has advantage when an ally is within 5 feet of the target.",
        }],
        "ability_rules": [{
            "id": "pack_tactics",
            "trait_id": "pack_tactics",
            "trigger": "passive",
            "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
            "effects": [{"modifier": {"roll": {"mode": "advantage"}}}],
        }],
    }
    build_dir = build_sample(tmp_path, plan)
    report = _without_smoke(plan, build_dir)
    assert report["ok"] is True, report["issues"]
    assert report["issues"] == []


@pytest.mark.parametrize(
    "tamper",
    [
        lambda build_dir: _patch(
            build_dir / "packs/dnd2024/monsters.json",
            lambda payload: payload[0]["ability_rules"][0].update({"trigger": "bogus"}),
        ),
        lambda build_dir: _patch(
            build_dir / "packs/dnd2024/monsters.json",
            lambda payload: payload[2]["overrides"].update({"hp": 0}),
        ),
        lambda build_dir: _patch(
            build_dir / "packs/dnd2024/monsters.json",
            lambda payload: payload[2].update({"base": "monster:missing"}),
        ),
        lambda build_dir: _patch(
            build_dir / "packs/dnd2024/encounters.json",
            lambda payload: payload[0]["enemies"][0]["overrides"].update({"hp": 0}),
        ),
        lambda build_dir: _patch(
            build_dir / "packs/dnd2024/encounters.json",
            lambda payload: payload[0]["enemies"][0]["overrides"].update({"bogus": 1}),
        ),
    ],
)
def test_doctor_flags_bad_ability_rule_variant_and_override(tmp_path, tamper) -> None:
    plan = featured_plan()
    build_dir = build_sample(tmp_path, plan)
    tamper(build_dir)
    report = _without_smoke(plan, build_dir)
    assert report["ok"] is False
    assert "catalog_contract_invalid" in _codes(report)


def test_doctor_reports_plan_blockers_first(tmp_path) -> None:
    plan = sample_plan()
    build_dir = build_sample(tmp_path, plan)
    plan["open_questions"][0]["blocking"] = True
    report = _without_smoke(plan, build_dir)
    assert report["ok"] is False
    assert "open_question_blocking" in _codes(report)
    assert report["checks"]["plan"] is False
    assert report["checks"]["open_questions"] is False


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        (
            lambda graph: graph["nodes"][0].update({"scene_ref": "scene:harbor_dock"}),
            "scene_ref_unresolved",
        ),
        (
            lambda graph: graph["nodes"][0].update({"npc_refs": ["npc:innkeeper_vale"]}),
            "npc_refs_unresolved",
        ),
        (
            lambda graph: graph["nodes"][2]["on_complete"].append(
                {"type": "item_reward", "ref": "item:silver_lantern"},
            ),
            "item_reward_unresolved",
        ),
    ],
)
def test_doctor_flags_built_runtime_references_without_packaged_targets(
    tmp_path, mutate, expected_code: str,
) -> None:
    plan = sample_plan()
    build_dir = build_sample(tmp_path, plan)
    _patch(build_dir / "adventures/demo_ch1/adventure.json", mutate)

    report = _without_smoke(plan, build_dir)

    assert report["ok"] is False
    assert expected_code in _codes(report)
    assert report["checks"]["runtime_references"] is False


@pytest.mark.parametrize(
    ("tamper", "expected_code"),
    [
        (lambda build_dir: (build_dir / "plugin.json").unlink(), "package_invalid"),
        (
            lambda build_dir: (build_dir / "media").mkdir() or (
                build_dir / "media" / "map.png"
            ).write_bytes(b"\x89PNG"),
            "media_in_package",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "adventures/demo_ch1/manifest.json",
                lambda payload: payload.update({"reference_policy": {}}),
            ),
            "reference_policy_present",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "adventures/demo_ch1/manifest.json",
                lambda payload: payload.update(
                    {"required_runtime": {"id": "core:other", "minimum_version": 1}},
                ),
            ),
            "runtime_requirement_wrong",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "packs/dnd2024/monsters.json",
                lambda payload: payload[0].update({"source_ref": "module:other"}),
            ),
            "catalog_contract_invalid",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "packs/dnd2024/encounters.json",
                lambda payload: payload[0]["enemies"][0].update({"ref": "monster:missing"}),
            ),
            "enemy_ref_unresolved",
        ),
        (
            lambda build_dir: (build_dir / "content/worlds/demo_isle.json").unlink(),
            "world_template_missing",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "adventures/demo_ch1/manifest.json",
                lambda payload: payload.update({"recommended_world_id": "other_isle"}),
            ),
            "world_id_mismatch",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "content/lorebooks/gm-notes.json",
                lambda payload: payload.update({"entries": []}),
            ),
            "lorebook_not_bound",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "content/worlds/demo_isle.json",
                lambda payload: payload.update(
                    {"primary_lorebook_ref": "module:demo-isle-ch1:lorebook:other"},
                ),
            ),
            "lorebook_not_bound",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "content/worlds/demo_isle.json",
                lambda payload: payload.update({"starter_lorebook": []}),
            ),
            "world_template_missing",
        ),
        (
            lambda build_dir: _patch(
                build_dir / "adventures/demo_ch1/adventure.json",
                lambda payload: payload["nodes"][1].update(
                    {"encounter_ref": "encounter_profile:missing"},
                ),
            ),
            "encounter_ref_unresolved",
        ),
    ],
)
def test_doctor_flags_tampered_package(tmp_path, tamper, expected_code: str) -> None:
    build_dir = build_sample(tmp_path)
    tamper(build_dir)
    report = _without_smoke(sample_plan(), build_dir)
    assert report["ok"] is False
    assert expected_code in _codes(report)


def test_doctor_flags_wrong_build_directory_name(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    renamed = tmp_path / "renamed"
    shutil.copytree(build_dir, renamed)
    report = _without_smoke(sample_plan(), renamed)
    assert report["ok"] is False
    assert "catalog_contract_invalid" in _codes(report)


def test_doctor_flags_missing_build_directory(tmp_path) -> None:
    report = _without_smoke(sample_plan(), tmp_path / "missing")
    assert report["ok"] is False
    assert "package_invalid" in _codes(report)


def _ending_plan() -> dict:
    plan = sample_plan()
    node_by_id(plan, "quiet_shore")["transitions"] = [{"to": "finale"}]
    plan["adventure"]["nodes"].append({
        "id": "finale",
        "type": "ending",
        "chapter_id": "ch1",
        "visibility": "public",
        "optional": False,
        "name": "Finale",
        "description": "The tale closes at last light.",
        "source_pages": [2],
        "transitions": [],
        "on_complete": [],
    })
    plan["verification"]["expected_terminal_nodes"] = ["finale"]
    return plan


def test_doctor_rejects_unexpected_ending_node(tmp_path) -> None:
    plan = _ending_plan()
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is False
    assert "ending_unexpected" in _codes(report)


@pytest.mark.parametrize(
    ("mutate_plan", "expected_code"),
    [
        (
            lambda plan: plan["verification"].update({"expected_terminal_nodes": []}),
            "dead_end",
        ),
        (
            lambda plan: (
                plan["verification"].update({"expected_terminal_nodes": []}),
                node_by_id(plan, "quiet_shore").update({"optional": True}),
            ),
            "terminal_missing",
        ),
        (
            lambda plan: node_by_id(plan, "arrival")["transitions"].append({"to": "quiet_shore"}),
            "forced_entry_bypassable",
        ),
        (
            lambda plan: plan["degradations"][0].update({"target": "catalog:monster:ghost"}),
            "degradation_orphan",
        ),
        (
            lambda plan: node_by_id(plan, "arrival").update(
                {"description": "Behind the crates in the cellar there is a hidden iron hatch."},
            ),
            "player_projection_leak",
        ),
    ],
)
def test_doctor_flags_graph_visibility_and_degradation_issues(
    tmp_path, mutate_plan, expected_code: str,
) -> None:
    plan = sample_plan()
    mutate_plan(plan)
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is False
    assert expected_code in _codes(report)


def test_doctor_accepts_same_node_fact_gate(tmp_path) -> None:
    plan = sample_plan()
    node_by_id(plan, "cellar_rats")["transitions"][0]["conditions"] = [{
        "type": "world.fact_equals",
        "key": "demo.rats_defeated",
        "value": True,
    }]
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["gates"] is True
    assert report["checks"]["chapter_progress"] is True


def test_doctor_flags_contradictory_gates(tmp_path) -> None:
    plan = sample_plan()
    node_by_id(plan, "cellar_rats")["transitions"][0]["conditions"] = [
        {"type": "world.fact_equals", "key": "demo.rats_defeated", "value": True},
        {"type": "world.fact_equals", "key": "demo.rats_defeated", "value": False},
    ]
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is False
    assert "gate_not_discriminating" in _codes(report)
    assert report["checks"]["gates"] is False


def test_doctor_flags_unreachable_terminal_due_to_gate(tmp_path) -> None:
    plan = sample_plan()
    node_by_id(plan, "cellar_rats")["transitions"][0]["conditions"] = [{
        "type": "world.fact_equals",
        "key": "demo.never_set",
        "value": True,
    }]
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is False
    assert "chapter_progress_sim_failed" in _codes(report)
    assert report["checks"]["chapter_progress"] is False


def test_doctor_budget_and_provenance_warnings_keep_ok(tmp_path) -> None:
    plan = sample_plan()
    node_by_id(plan, "quiet_shore")["description"] = "x" * 701
    plan["world"]["book"]["entries"][0].pop("source_pages")
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is True
    codes = _codes(report)
    assert "description_over_budget" in codes
    assert "provenance_missing" in codes
    severities = {item["code"]: item["severity"] for item in report["issues"]}
    assert severities["description_over_budget"] == "warning"
    assert severities["provenance_missing"] == "warning"
    assert report["checks"]["provenance"] is False


def test_doctor_scans_existing_report_for_spoilers(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    (run_dir / "report.json").write_text(
        json.dumps({"leak": "Sewer Rat", "more": "Arrival at the Harbor"}),
        encoding="utf-8",
    )
    report = _without_smoke(sample_plan(), build_dir, run_dir=run_dir)
    assert report["ok"] is False
    assert "report_contains_spoiler" in _codes(report)
    assert report["checks"]["report_spoiler"] is False


def test_doctor_reports_rejected_world_seed(tmp_path) -> None:
    plan = copy.deepcopy(sample_plan())
    plan["adventure"]["world_seed"]["facts"][0]["value"] = {"nested": 1}
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is False
    seed_issues = [
        item for item in report["issues"]
        if item["code"] == "chapter_progress_sim_failed"
        and item["path"] == "adventure.world_seed"
    ]
    assert seed_issues, report["issues"]
    assert "world seed ops were rejected" in seed_issues[0]["message"]
    assert report["checks"]["chapter_progress"] is False


def test_build_refuses_traversal_ids_without_writing_outside_out(tmp_path) -> None:
    plan = sample_plan()
    plan["module"]["chapter_dir"] = "../../escaped_chapter"
    target = tmp_path / "build" / "demo-isle-ch1"
    with pytest.raises(PlanError):
        build(plan, target)
    assert not (tmp_path / "escaped_chapter").exists()
    assert not target.exists()

    plan = sample_plan()
    plan["world"]["book"]["id"] = "../../escaped_book"
    with pytest.raises(PlanError):
        build(plan, target)
    assert not (tmp_path / "escaped_book.json").exists()
    assert not target.exists()


def test_doctor_includes_plan_warnings(tmp_path) -> None:
    plan = sample_plan()
    node_by_id(plan, "arrival")["encounter_ref"] = "encounter_profile:cellar_rats"
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    assert report["ok"] is True
    matching = [
        item for item in report["issues"]
        if item["code"] == "plan_field_invalid" and item["path"] == "adventure.nodes[0].encounter_ref"
    ]
    assert matching
    assert matching[0]["severity"] == "warning"


def test_doctor_does_not_duplicate_missing_source_pages_warning(tmp_path) -> None:
    plan = sample_plan()
    node_by_id(plan, "arrival").pop("source_pages")
    report = _without_smoke(plan, build_sample(tmp_path, plan))
    codes = [item["code"] for item in report["issues"]]
    assert codes.count("provenance_missing") == 1
    assert "plan_source_pages_missing" not in codes
