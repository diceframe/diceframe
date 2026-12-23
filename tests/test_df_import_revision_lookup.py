from __future__ import annotations

import json
from pathlib import Path

import pytest

from df_import_fixture import build_sample, sample_plan
from scripts.package_plugin import make_zip
from tools.df_import import cli
from tools.df_import.catalog_lookup import DEFAULT_MONSTER_CATALOG, lookup
from tools.df_import.doctor import doctor
from tools.df_import.plan import PlanError, check_plan
from tools.df_import.revision import (
    collect_existing_ids,
    next_plugin_revision,
    next_version,
    next_world_id,
    revise_plan,
)


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _run_json(capsys, argv: list[str]) -> tuple[int, dict]:
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, json.loads(captured.out)


# ---- revision helpers -------------------------------------------------------


def test_next_plugin_revision_increments_from_base_and_existing() -> None:
    assert next_plugin_revision("demo-isle-ch1", {"demo-isle-ch1"}) == (
        "demo-isle-ch1", 2, "demo-isle-ch1-r2",
    )
    assert next_plugin_revision(
        "demo-isle-ch1-r2", {"demo-isle-ch1", "demo-isle-ch1-r2"},
    ) == ("demo-isle-ch1", 3, "demo-isle-ch1-r3")
    assert next_plugin_revision(
        "demo-isle-ch1", {"demo-isle-ch1", "demo-isle-ch1-r2", "demo-isle-ch1-r5"},
    ) == ("demo-isle-ch1", 6, "demo-isle-ch1-r6")
    assert next_plugin_revision(
        "demo-isle-ch1", {"other-module"},
    ) == ("demo-isle-ch1", 2, "demo-isle-ch1-r2")


def test_next_world_id_and_version_rules() -> None:
    assert next_world_id("demo_isle", revision=2, existing_world_ids={"demo_isle"}) == "demo_isle_r2"
    assert next_world_id(
        "demo_isle_r2", revision=3, existing_world_ids={"demo_isle", "demo_isle_r2"},
    ) == "demo_isle_r3"
    assert next_world_id(
        "demo_isle", revision=2, existing_world_ids={"demo_isle", "demo_isle_r2"},
    ) == "demo_isle_r3"
    assert next_version("0.1.0") == "0.1.1"
    assert next_version("1.2.9") == "1.2.10"
    assert next_version("0.1.0", explicit="0.2.0") == "0.2.0"
    with pytest.raises(PlanError, match="must differ"):
        next_version("0.1.0", explicit="0.1.0")
    with pytest.raises(PlanError, match="non-semver"):
        next_version("0.1")


def test_revise_plan_rewrites_ids_and_remains_valid(tmp_path) -> None:
    plan = sample_plan()
    snapshot = json.dumps(plan, ensure_ascii=False, sort_keys=True)
    revised = revise_plan(
        plan,
        existing_plugin_ids={"demo-isle-ch1"},
        existing_world_ids={"demo_isle"},
    )
    assert json.dumps(plan, ensure_ascii=False, sort_keys=True) == snapshot
    assert revised["module"]["plugin_id"] == "demo-isle-ch1-r2"
    assert revised["module"]["adventure_id"] == "plugin:demo-isle-ch1-r2"
    assert revised["module"]["version"] == "0.1.1"
    assert revised["world"]["world_id"] == "demo_isle_r2"
    assert revised["module"]["name"] == plan["module"]["name"]
    assert revised["adventure"]["nodes"] == plan["adventure"]["nodes"]
    assert [item["code"] for item in check_plan(revised) if item["severity"] == "blocker"] == []

    build_dir = build_sample(tmp_path, revised)
    assert build_dir.name == "demo-isle-ch1-r2"
    world = _read(build_dir / "content/worlds/demo_isle_r2.json")
    assert world["world_id"] == "demo_isle_r2"
    adventure = _read(build_dir / "adventures/demo_ch1/adventure.json")
    assert adventure["recommended_world_id"] == "demo_isle_r2"
    monsters = _read(build_dir / "packs/dnd2024/monsters.json")
    assert all(record["source_ref"] == "module:demo-isle-ch1-r2" for record in monsters)
    report = doctor(revised, build_dir, work_root=tmp_path, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]


def test_revise_plan_revisions_compound_structurally(tmp_path) -> None:
    plan = sample_plan()
    first = revise_plan(plan)
    assert first["module"]["plugin_id"] == "demo-isle-ch1-r2"
    assert first["world"]["world_id"] == "demo_isle_r2"
    second = revise_plan(
        first,
        existing_plugin_ids={"demo-isle-ch1", "demo-isle-ch1-r2"},
        existing_world_ids={"demo_isle", "demo_isle_r2"},
    )
    assert second["module"]["plugin_id"] == "demo-isle-ch1-r3"
    assert second["module"]["adventure_id"] == "plugin:demo-isle-ch1-r3"
    assert second["world"]["world_id"] == "demo_isle_r3"
    assert second["module"]["version"] == "0.1.2"


def test_collect_existing_ids_reads_build_and_package(tmp_path) -> None:
    run_dir = tmp_path / "run"
    build_dir = build_sample(tmp_path)
    archive = run_dir / "dist" / "demo-isle-ch1-0.1.0.dfplugin"
    make_zip(build_dir, archive, overwrite=True)
    target = run_dir / "build" / "demo-isle-ch1"
    target.mkdir(parents=True)
    for path in build_dir.rglob("*"):
        if path.is_file():
            dest = target / path.relative_to(build_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(path.read_bytes())
    plugin_ids, world_ids = collect_existing_ids(run_dir)
    assert plugin_ids == {"demo-isle-ch1"}
    assert world_ids == {"demo_isle"}


def test_cli_revise_package_and_no_silent_overwrite(tmp_path, capsys) -> None:
    run_dir = tmp_path / "run"
    _write(run_dir / "plan.json", sample_plan())

    code, built = _run_json(capsys, [
        "build", str(run_dir / "plan.json"), "--out", str(run_dir / "build" / "demo-isle-ch1"),
    ])
    assert code == 0 and built["ok"] is True

    code, packaged = _run_json(capsys, [
        "package", str(run_dir / "build" / "demo-isle-ch1"), "--out", str(run_dir / "dist"),
    ])
    assert code == 0 and packaged["ok"] is True
    old_archive = Path(packaged["package"])
    old_bytes = old_archive.read_bytes()

    code, refused = _run_json(capsys, [
        "package", str(run_dir / "build" / "demo-isle-ch1"), "--out", str(run_dir / "dist"),
    ])
    assert code == 1
    assert refused["error"] == "package_exists"
    assert old_archive.read_bytes() == old_bytes

    code, overwritten = _run_json(capsys, [
        "package", str(run_dir / "build" / "demo-isle-ch1"), "--out", str(run_dir / "dist"),
        "--overwrite",
    ])
    assert code == 0 and overwritten["ok"] is True

    code, revised = _run_json(capsys, [
        "revise", str(run_dir), "--out", str(run_dir / "plan.json"),
    ])
    assert code == 0
    assert revised["previous_plugin_id"] == "demo-isle-ch1"
    assert revised["plugin_id"] == "demo-isle-ch1-r2"
    assert revised["adventure_id"] == "plugin:demo-isle-ch1-r2"
    assert revised["world_id"] == "demo_isle_r2"
    assert revised["version"] == "0.1.1"
    plan = _read(run_dir / "plan.json")
    assert plan["module"]["plugin_id"] == "demo-isle-ch1-r2"
    assert plan["world"]["world_id"] == "demo_isle_r2"

    code, built = _run_json(capsys, [
        "build", str(run_dir / "plan.json"), "--out", str(run_dir / "build" / "demo-isle-ch1-r2"),
    ])
    assert code == 0
    code, doctor_payload = _run_json(capsys, ["doctor", str(run_dir), "--no-smoke"])
    assert code == 0
    assert doctor_payload["ok"] is True
    assert doctor_payload["checks"]["open_questions"] is True

    code, packaged = _run_json(capsys, [
        "package", str(run_dir / "build" / "demo-isle-ch1-r2"), "--out", str(run_dir / "dist"),
    ])
    assert code == 0
    new_archive = Path(packaged["package"])
    assert new_archive.name == "demo-isle-ch1-r2-0.1.1.dfplugin"
    assert old_archive.read_bytes() == old_bytes
    assert old_archive.is_file() and new_archive.is_file()

    code, preview = _run_json(capsys, ["revise", str(run_dir)])
    assert code == 0
    assert preview["plugin_id"] == "demo-isle-ch1-r3"
    assert preview["world_id"] == "demo_isle_r3"
    assert preview["plan"]["module"]["version"] == "0.1.2"
    assert _read(run_dir / "plan.json")["module"]["plugin_id"] == "demo-isle-ch1-r2"


# ---- catalog lookup ---------------------------------------------------------


def _catalog_file(tmp_path: Path) -> Path:
    path = tmp_path / "srd_monsters.json"
    _write(path, {
        "schema_version": 1,
        "kind": "monster_catalog",
        "id": "srd_monsters",
        "source_ref": "srd-5.2.1:creatures",
        "entries": [
            {"id": "sewer-rat", "name": "Sewer Rat", "hp": 7, "source_ref": "srd:sewer-rat"},
            {"id": "rat-king", "name": "Rat King", "hp": 40, "source_ref": "srd:rat-king"},
            {"id": "giant-bat", "name": "Giant Bat", "hp": 22, "source_ref": "srd:giant-bat"},
        ],
    })
    return path


def test_catalog_lookup_matches_exact_first_and_truncates(tmp_path) -> None:
    path = _catalog_file(tmp_path)
    result = lookup("monster", "sewer rat", catalog_path=path)
    assert result["ok"] is True
    assert result["read_only"] is True
    assert result["count"] == 1
    assert result["matches"][0]["id"] == "sewer-rat"

    result = lookup("monster", "rat", catalog_path=path, limit=1)
    assert result["ok"] is True
    assert result["count"] == 2
    assert result["truncated"] is True
    assert [item["id"] for item in result["matches"]] == ["sewer-rat"]
    assert "not rewritten into Plan catalog records" in result["note"]

    result = lookup("monster", "srd:giant-bat", catalog_path=path)
    assert result["ok"] is True
    assert result["matches"][0]["id"] == "giant-bat"


def test_catalog_lookup_errors(tmp_path) -> None:
    path = _catalog_file(tmp_path)
    assert lookup("monster", "dragon", catalog_path=path)["error"] == "lookup_not_found"
    assert lookup("npc", "rat", catalog_path=path)["error"] == "lookup_kind_unsupported"
    assert lookup("monster", "rat", catalog_path=path, limit=0)["error"] == "lookup_limit_invalid"
    missing = lookup("monster", "rat", catalog_path=tmp_path / "missing.json")
    assert missing["error"] == "lookup_catalog_unavailable"
    inverted = tmp_path / "bad.json"
    _write(inverted, {"entries": "not-a-list"})
    assert lookup("monster", "rat", catalog_path=inverted)["error"] == "lookup_catalog_invalid"


def test_catalog_lookup_cli(tmp_path, capsys) -> None:
    path = _catalog_file(tmp_path)
    code, payload = _run_json(capsys, [
        "catalog-lookup", "--kind", "monster", "--name", "Sewer Rat", "--catalog", str(path),
    ])
    assert code == 0
    assert payload["ok"] is True
    assert payload["matches"][0]["name"] == "Sewer Rat"

    code, payload = _run_json(capsys, [
        "catalog-lookup", "--kind", "npc", "--name", "rat", "--catalog", str(path),
    ])
    assert code == 1
    assert payload["error"] == "lookup_kind_unsupported"


def test_default_srd_monster_catalog_is_shipped() -> None:
    assert DEFAULT_MONSTER_CATALOG.is_file()
    result = lookup("monster", "Awakened Shrub")
    assert result["ok"] is True
    assert result["matches"][0]["id"] == "awakened-shrub"
