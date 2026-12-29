"""End-to-end tests for content_contract.py compose, snapshot-diff and schema."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import pytest

import scripts.content_contract as cli

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "content_contract.py"
SCHEMA_DIR = ROOT / "docs" / "rulesets" / "dnd2024" / "content_pack" / "schema"

RULESET_REQ = {"rulesets": [{"id": "core:dnd2024", "minimum_version": 1}]}


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _custom_entry(
    *, kind: str = "relic_seed", directory: str = "data/relics", extended: bool = True,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "kind": "content", "contribution_id": f"decl_{kind}", "content_kind": kind,
        "record_id_field": "relic_id", "keys": ["relic_id", "name", "tier", "tags", "base", "overrides"],
        "required_keys": ["relic_id"], "directory": directory,
    }
    if extended:
        entry["variant"] = {
            "allowed_keys": ["relic_id", "name", "tier", "base", "overrides"],
            "override_keys": ["tier"],
        }
        entry["composition"] = {
            "patch_fields": ["tier", "tags"], "patch_operations": ["set", "append_unique"],
        }
    else:
        entry["keys"] = ["relic_id", "name", "tier", "tags"]
    return entry


def _build_pack(
    root: Path, package_id: str, contributions: list[dict[str, Any]],
    *,
    requires: dict[str, Any] | None = None,
) -> Path:
    directory = root / package_id
    directory.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "id": package_id, "name": package_id, "version": "1.0.0",
        "plugin_type": "content-pack", "declared_contributions": contributions,
    }
    if requires is not None:
        manifest["requires"] = requires
    _write_json(directory / "plugin.json", manifest)
    for entry in contributions:
        if entry.get("kind") == "content":
            (directory / str(entry["directory"])).mkdir(parents=True, exist_ok=True)
    return directory


def _compose_report(capsys: pytest.CaptureFixture[str], args: list[str]) -> tuple[int, dict[str, Any]]:
    code = cli.main(["compose", *args])
    out = capsys.readouterr().out
    return code, json.loads(out)


@pytest.fixture()
def three_packs(tmp_path: Path) -> tuple[Path, Path, Path]:
    entry_a = _custom_entry()
    pa = _build_pack(
        tmp_path, "pack-alpha", [entry_a],
        requires={"rulesets": [{"id": "core:dnd2024", "minimum_version": 1}]},
    )
    _write_json(pa / "data/relics/ember.json", {"relic_id": "ember", "name": "Ember", "tier": 1, "tags": []})
    _write_json(pa / "data/relics/derived.json", {
        "relic_id": "ember_plus", "base": "relic_seed:ember", "overrides": {"tier": 2},
    })
    # Declared ruleset_catalogs: list of relative directory strings sharing a parent.
    _write_json(pa / "packs/dnd/item.json", {
        "kind": "item", "item_id": "mod_sword", "name": "Module Blade", "category": "equipment",
    })
    manifest_a = json.loads((pa / "plugin.json").read_text(encoding="utf-8"))
    manifest_a["ruleset_catalogs"] = ["packs/dnd"]
    _write_json(pa / "plugin.json", manifest_a)

    patch_b = {
        "kind": "definition_patch", "contribution_id": "tune_b",
        "target": {"scope": "ruleset", "runtime_id": "core:dnd2024"},
        "patches": [
            {
                "patch_id": "tier_b",
                "target_ref": {"source_kind": "module", "source_id": "pack-alpha", "kind": "relic_seed", "id": "ember"},
                "expected": {"schema_version": 1}, "suggested_priority": 10,
                "operations": [{"op": "set", "field": "tier", "value": 5}],
            },
            {
                "patch_id": "item_name",
                "target_ref": {"source_kind": "module", "source_id": "pack-alpha", "kind": "item", "id": "mod_sword"},
                "suggested_priority": 10,
                "operations": [{"op": "set", "field": "name", "value": "Calibrated Blade"}],
            },
        ],
    }
    pb = _build_pack(
        tmp_path, "pack-beta", [patch_b],
        requires={
            "plugins": [{"id": "pack-alpha", "minimum_version": "1.0"}],
            "rulesets": [{"id": "core:dnd2024", "minimum_version": 1}],
        },
    )
    del pb

    patch_c = {
        "kind": "definition_patch", "contribution_id": "tune_c",
        "target": {"scope": "ruleset", "runtime_id": "core:dnd2024"},
        "patches": [{
            "patch_id": "tier_c",
            "target_ref": {"source_kind": "module", "source_id": "pack-alpha", "kind": "relic_seed", "id": "ember"},
            "expected": {"schema_version": 1}, "suggested_priority": 20,
            "operations": [{"op": "set", "field": "tier", "value": 9}],
        }],
    }
    pc = _build_pack(
        tmp_path, "pack-gamma", [patch_c],
        requires={
            "plugins": [{"id": "pack-alpha", "minimum_version": "1.0"}],
            "rulesets": [{"id": "core:dnd2024", "minimum_version": 1}],
        },
    )
    del pc
    return (
        tmp_path / "pack-alpha", tmp_path / "pack-beta", tmp_path / "pack-gamma",
    )


def test_describe_schema_legacy_unchanged_and_extended_outputs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    legacy_dir = _build_pack(tmp_path, "pack-legacy", [_custom_entry(extended=False)])
    assert cli.main(["describe-schema", "--module", str(legacy_dir)]) == 0
    legacy_out = json.loads(capsys.readouterr().out)
    assert legacy_out == {
        "contract_scope": "pack-top-level-shape",
        "plugin_id": "pack-legacy",
        "kinds": {
            "relic_seed": {
                "owner_runtime": "pack:pack-legacy", "support_level": "supported", "schema_version": 1,
                "record_id_field": "relic_id",
                "keys": ["name", "relic_id", "tags", "tier"],
                "required_keys": ["relic_id"], "enums": {}, "ref_fields": [], "base_allowed": False,
            },
        },
    }

    ext_dir = _build_pack(tmp_path, "pack-ext", [_custom_entry()])
    assert cli.main(["describe-schema", "--module", str(ext_dir)]) == 0
    ext_out = json.loads(capsys.readouterr().out)
    spec_out = ext_out["kinds"]["relic_seed"]
    assert spec_out["base_allowed"] is True
    assert spec_out["variant"]["required_keys"] == ["relic_id", "base"]
    assert spec_out["composition"]["patch_fields"] == ["tags", "tier"]

    assert cli.main(["describe-schema", "relic_seed", "--module", str(ext_dir)]) == 0
    assert set(json.loads(capsys.readouterr().out)["kinds"]) == {"relic_seed"}
    assert cli.main(["describe-schema", "unknown_kind", "--module", str(ext_dir)]) == 1


def test_compose_multi_module_priority_after_and_item_patch(three_packs: tuple[Path, ...], capsys: pytest.CaptureFixture[str]) -> None:
    pa, pb, pc = three_packs
    code, report = _compose_report(capsys, [
        "--module", str(pa), "--with-module", str(pb), "--with-module", str(pc),
    ])
    assert code == 0, report
    assert report["ok"] is True and report["snapshot"] is not None
    snap = report["snapshot"]
    # Snapshot digest and schema structure present; expected warning emitted for item patch without expected.
    assert snap["snapshot_digest"].startswith("sha256:")
    assert any(d["code"] == "definition_patch_expected_missing" for d in report["diagnostics"])
    assert report["conflicts"]

    def find_value(snapshot: dict[str, Any], source: str, kind: str, rid: str) -> Any:
        for s in snapshot["sources"]:
            if s["source"] == source:
                for rec in s["records"]:
                    if rec["kind"] == kind and rec["id"] == rid:
                        return rec["value"]
        return None

    assert find_value(snap, "module:pack-alpha", "relic_seed", "ember")["tier"] == 9
    assert find_value(snap, "module:pack-alpha", "relic_seed", "ember_plus")["tier"] == 2
    assert find_value(snap, "module:pack-alpha", "item", "mod_sword")["name"] == "Calibrated Blade"
    prov = [row for row in snap["provenance"] if row["ref"]["id"] == "ember_plus"][0]
    assert prov["base_ref"]["id"] == "ember"

    # Priority override lowers pack-gamma patch below pack-beta -> pack-beta wins.
    c_ref = "pack-gamma:tune_c:tier_c"
    code2, report2 = _compose_report(capsys, [
        "--module", str(pc), "--with-module", str(pb), "--with-module", str(pa),
        "--priority", f"{c_ref}=5",
    ])
    assert code2 == 0, report2
    assert find_value(report2["snapshot"], "module:pack-alpha", "relic_seed", "ember")["tier"] == 5
    assert report2["order"]["applied_patch_order"] != report["order"]["applied_patch_order"]
    assert snap["snapshot_digest"] != report2["snapshot"]["snapshot_digest"]


def test_compose_expected_required_and_invalid_patch_and_isolate(three_packs: tuple[Path, ...], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pa, pb, _ = three_packs
    # pack-beta item patch omits expected -> require-expected rejects (CLI default strict on flag)
    code, report = _compose_report(capsys, [
        "--module", str(pa), "--with-module", str(pb), "--require-expected",
    ])
    assert code == 1 and report["ok"] is False and report["snapshot"] is None
    assert any(token.startswith("definition_patch_expected_missing") for token in report["blockers"])

    bad_patch = {
        "kind": "definition_patch", "contribution_id": "bad_c",
        "target": {"scope": "ruleset", "runtime_id": "core:dnd2024"},
        "patches": [{
            "patch_id": "forbid_id",
            "target_ref": {"source_kind": "module", "source_id": "pack-alpha", "kind": "relic_seed", "id": "ember"},
            "operations": [{"op": "set", "field": "relic_id", "value": "hacked"}],
        }],
    }
    bad_dir = _build_pack(
        tmp_path, "pack-bad", [bad_patch],
        requires={"plugins": [{"id": "pack-alpha", "minimum_version": "1.0"}], "rulesets": [{"id": "core:dnd2024"}]},
    )
    code_strict, strict_report = _compose_report(capsys, ["--module", str(pa), "--with-module", str(bad_dir)])
    assert code_strict == 1 and strict_report["ok"] is False and strict_report["snapshot"] is None

    code_iso, iso_report = _compose_report(capsys, [
        "--module", str(pa), "--with-module", str(bad_dir), "--isolate",
    ])
    assert code_iso == 0 and iso_report["ok"] is True
    assert iso_report["isolated_packages"] == ["pack-bad"]


def test_snapshot_diff_cli_and_output_roundtrip(three_packs: tuple[Path, ...], tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pa, pb, _ = three_packs
    old_file = tmp_path / "old.json"
    new_file = tmp_path / "new.json"
    code1, _ = _compose_report(capsys, ["--module", str(pa), "--output", str(old_file)])
    assert code1 == 0 and old_file.is_file()
    code2, _ = _compose_report(capsys, ["--module", str(pa), "--with-module", str(pb), "--output", str(new_file)])
    assert code2 == 0 and new_file.is_file()

    assert cli.main(["snapshot-diff", str(old_file), str(new_file)]) == 0
    diff = json.loads(capsys.readouterr().out)
    assert any(item["ref"]["id"] == "mod_sword" for item in diff["changed"])
    assert "after" not in diff["changed"][0]

    assert cli.main(["snapshot-diff", str(old_file), str(new_file), "--include-values"]) == 0
    diff_vals = json.loads(capsys.readouterr().out)
    assert "after" in diff_vals["changed"][0]

    tampered = json.loads(new_file.read_text(encoding="utf-8"))
    tampered["snapshot_digest"] = "sha256:" + "0" * 64
    _write_json(new_file, tampered)
    assert cli.main(["snapshot-diff", str(old_file), str(new_file)]) == 2
    capsys.readouterr()


def test_cli_subprocess_snapshot_deterministic_across_seeds_and_order(three_packs: tuple[Path, ...]) -> None:
    pa, pb, _ = three_packs
    outputs = []
    for seed, order in (("1", [str(pa), str(pb)]), ("987654", [str(pb), str(pa)])):
        env = os.environ.copy()
        env["PYTHONHASHSEED"] = seed
        env["PYTHONPATH"] = str(ROOT)
        cmd = [sys.executable, str(SCRIPT), "compose", "--module", order[0], "--with-module", order[1]]
        proc = subprocess.run(cmd, env=env, capture_output=True, timeout=90, check=False)
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        assert proc.stdout
        report = json.loads(proc.stdout.decode("utf-8"))
        assert report["ok"] is True
        outputs.append(report["snapshot"])
    assert outputs[0] == outputs[1]
    assert outputs[0]["snapshot_digest"] == outputs[1]["snapshot_digest"]


def test_committed_schema_documents_match_export_script(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["describe-schema"]) == 0
    index_text = capsys.readouterr().out
    assert index_text == (SCHEMA_DIR / "index.json").read_text(encoding="utf-8")

    index = json.loads(index_text)
    for kind, entry in index["kinds"].items():
        if entry["schema"] is None:
            assert entry["composition"] is None
            continue
        assert cli.main(["describe-schema", kind]) == 0
        schema_text = capsys.readouterr().out
        assert schema_text == (SCHEMA_DIR / entry["schema"]).read_text(encoding="utf-8")
        if entry["composition"] is not None:
            assert set(entry["composition"]) == {"patch_fields", "patch_operations", "allow_tombstone"}
