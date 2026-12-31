from __future__ import annotations

import json

import pytest

import tools.df_import.doctor as doctor_module
from df_import_fixture import build_sample, featured_plan, sample_plan
from tools.df_import.doctor import doctor


def _fake_smoke(*, assembly_steps=None, assembly_ok=True, combat=None) -> dict:
    return {
        "ok": bool(assembly_ok) and all(
            record.get("started") and not record.get("errors")
            and record.get("outcome") in ("ended", "victory", "defeat")
            for record in (combat or [])
        ),
        "assembly": {
            "ok": bool(assembly_ok),
            "steps": [
                {"step": "install", "ok": True},
                {"step": "enable", "ok": True},
                {"step": "create_game", "ok": True},
                {"step": "binding", "ok": True},
                {"step": "load_adventure", "ok": True},
                {"step": "catalog", "ok": True},
                {"step": "presets", "ok": True},
                {"step": "book_binding", "ok": True},
                *(assembly_steps or []),
            ],
        },
        "combat": combat if combat is not None else [
            {"preset_id": "cellar_rats", "started": True, "outcome": "ended", "errors": []},
            {"preset_id": "dock_crabs", "started": True, "outcome": "ended", "errors": []},
        ],
        "errors": [],
    }


def _codes(report: dict) -> set[str]:
    return {item["code"] for item in report["issues"]}


@pytest.mark.parametrize(
    ("step", "expected_code"),
    [
        ({"step": "install", "ok": False, "message": "bad zip"}, "assembly_failed"),
        (
            {"step": "create_game", "ok": False, "message": "selected world does not match"},
            "world_id_mismatch",
        ),
        ({"step": "presets", "ok": False, "missing": ["cellar_rats"]}, "preset_resolution_failed"),
        ({"step": "book_binding", "ok": False, "entries": 0}, "lorebook_not_bound"),
        ({"step": "load_adventure", "ok": False, "message": "incompatible"}, "assembly_failed"),
    ],
)
def test_assembly_step_failures_map_to_issue_codes(
    tmp_path, monkeypatch, step: dict, expected_code: str,
) -> None:
    build_dir = build_sample(tmp_path)
    monkeypatch.setattr(
        doctor_module, "run_smoke",
        lambda *_args, **_kwargs: _fake_smoke(assembly_steps=[step], assembly_ok=False),
    )
    report = doctor(sample_plan(), build_dir, work_root=tmp_path, run_smoke_checks=True)
    assert report["ok"] is False
    assert expected_code in _codes(report)
    assert f"smoke.assembly.{step['step']}" in {
        item["path"] for item in report["issues"] if item["code"] == expected_code
    }
    assert report["checks"]["assembly"] is False
    assert report["checks"]["combat"] is True


def test_combat_smoke_failures_map_to_issue_code(tmp_path, monkeypatch) -> None:
    build_dir = build_sample(tmp_path)
    monkeypatch.setattr(
        doctor_module, "run_smoke",
        lambda *_args, **_kwargs: _fake_smoke(combat=[
            {"preset_id": "cellar_rats", "started": True, "outcome": "ended", "errors": []},
            {"preset_id": "dock_crabs", "started": True, "outcome": "unfinished", "errors": []},
        ]),
    )
    report = doctor(sample_plan(), build_dir, work_root=tmp_path, run_smoke_checks=True)
    assert report["ok"] is False
    assert "combat_smoke_failed" in _codes(report)
    assert report["checks"]["combat"] is False


def test_single_smoke_preset_is_rejected_when_two_encounters_exist(tmp_path, monkeypatch) -> None:
    plan = sample_plan()
    plan["verification"]["smoke_encounters"] = ["cellar_rats"]
    build_dir = build_sample(tmp_path, plan)
    monkeypatch.setattr(
        doctor_module, "run_smoke",
        lambda *_args, **_kwargs: _fake_smoke(combat=[
            {"preset_id": "cellar_rats", "started": True, "outcome": "ended", "errors": []},
        ]),
    )
    report = doctor(plan, build_dir, work_root=tmp_path, run_smoke_checks=True)
    assert report["ok"] is False
    assert "combat_smoke_failed" in _codes(report)


def test_forced_opening_must_be_covered_by_smoke(tmp_path, monkeypatch) -> None:
    plan = sample_plan()
    plan["verification"]["smoke_encounters"] = ["dock_crabs"]
    build_dir = build_sample(tmp_path, plan)
    monkeypatch.setattr(
        doctor_module, "run_smoke",
        lambda *_args, **_kwargs: _fake_smoke(combat=[
            {"preset_id": "dock_crabs", "started": True, "outcome": "ended", "errors": []},
        ]),
    )
    report = doctor(plan, build_dir, work_root=tmp_path, run_smoke_checks=True)
    assert report["ok"] is False
    messages = [item["message"] for item in report["issues"] if item["code"] == "combat_smoke_failed"]
    assert any("forced opening encounter" in message for message in messages)


def test_smoke_module_keeps_private_product_wiring_in_harness() -> None:
    import ast
    from pathlib import Path

    source = Path(__file__).resolve().parents[1] / "tools" / "df_import" / "smoke.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    private = sorted({
        node.attr for node in ast.walk(tree)
        if isinstance(node, ast.Attribute) and node.attr.startswith("_") and not node.attr.startswith("__")
    })
    assert private == [], f"move private composition access into product_harness.py: {private}"


@pytest.mark.integration
def test_doctor_full_smoke_settles_two_combats_with_fixed_world(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    report = doctor(sample_plan(), build_dir, work_root=tmp_path, run_smoke_checks=True)

    assert report["ok"] is True, report["issues"]
    assert report["issues"] == []
    assert report["checks"]["assembly"] is True
    assert report["checks"]["combat"] is True
    smoke = report["smoke"]
    assert smoke["ok"] is True
    steps = {item["step"]: item for item in smoke["assembly"]["steps"]}
    assert steps["create_game"]["ok"] is True
    assert steps["binding"]["ok"] is True
    assert steps["binding"]["binding"]["world_id"] == "demo_isle"
    assert steps["binding"]["binding"]["adventure_id"] == "plugin:demo-isle-ch1"
    assert steps["load_adventure"]["ok"] is True
    assert steps["load_adventure"]["nodes"] == 4
    assert steps["book_binding"]["ok"] is True
    assert steps["book_binding"]["world_bound"] is True
    assert steps["book_binding"]["game_bound"] is True

    combat = {record["preset_id"]: record for record in smoke["combat"]}
    assert set(combat) == {"cellar_rats", "dock_crabs"}
    for record in combat.values():
        assert record["started"] is True
        assert record["errors"] == []
        assert record["outcome"] in ("ended", "victory", "defeat")
        assert record["rounds"] >= 1


@pytest.mark.integration
def test_doctor_smoke_runs_catalog_monster_with_custom_ability_rule(
    tmp_path,
) -> None:
    build_dir = build_sample(tmp_path)
    monsters_path = build_dir / "packs" / "dnd2024" / "monsters.json"
    monsters = json.loads(monsters_path.read_text(encoding="utf-8"))
    rat = next(
        record for record in monsters
        if record.get("profile_id") == "sewer_rat"
    )
    rat["ability_rules"] = [{
        "id": "moss_hide", "name": "Moss Hide",
        "text": "Damp moss turns aside the first blow.",
        "trigger": "passive",
        "effects": [{"modifier": {"armor_class": 1}}],
    }]
    monsters_path.write_text(json.dumps(monsters), encoding="utf-8")

    report = doctor(sample_plan(), build_dir, work_root=tmp_path,
                    run_smoke_checks=True)

    assert report["ok"] is True, report["issues"]
    assert report["checks"]["combat"] is True
    combat = {record["preset_id"]: record for record in report["smoke"]["combat"]}
    assert combat["cellar_rats"]["started"] is True
    assert combat["cellar_rats"]["outcome"] in ("ended", "victory", "defeat")


@pytest.mark.integration
def test_doctor_smoke_accepts_plan_with_ability_rules_variant_and_override(
    tmp_path,
) -> None:
    plan = featured_plan()
    build_dir = build_sample(tmp_path, plan)
    report = doctor(plan, build_dir, work_root=tmp_path, run_smoke_checks=True)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["catalog_contract"] is True
    assert report["checks"]["combat"] is True
    combat = {record["preset_id"]: record for record in report["smoke"]["combat"]}
    assert combat["cellar_rats"]["started"] is True
    assert combat["cellar_rats"]["outcome"] in ("ended", "victory", "defeat")
