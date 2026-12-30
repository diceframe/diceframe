"""T4 acceptance: Foundry JSON extract drafts, review gate, Skill docs & code sync.

All fixtures are original synthetic strings; no commercial book names or content.
Tests here are pure-data and run on every CI machine without Rust compilation.
"""
from __future__ import annotations

import ast
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any
import zipfile

import pytest

from tools.df_content.doctor import run_doctor
from tools.df_content.foundry_extract import extract_foundry_draft
from tools.df_content.package import run_package
from tools.df_content.plan_check import check_plan
from tools.df_content.plan_schema import check_plan_shape
from tools.df_content.plan_provenance import check_provenance_shape

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "df_content.py"
SKILL_DIR = ROOT / "tools" / "df_content" / "skill"
REFS = SKILL_DIR / "references"


def _cli_env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(tmp_path)
    return env


def _run_cli(args: list[str], tmp_path: Path) -> tuple[int, dict[str, Any]]:
    proc = subprocess.run(
        [sys.executable, str(CLI), *args], cwd=str(ROOT), env=_cli_env(tmp_path),
        capture_output=True, text=True, encoding="utf-8", timeout=300,
    )
    assert proc.stdout.strip(), f"CLI no JSON: rc={proc.returncode} stderr={proc.stderr[-1500:]}"
    return proc.returncode, json.loads(proc.stdout)


def _codes(report: dict[str, Any]) -> list[str]:
    return [str(e.get("code")) for e in (report.get("errors") or [])]


def _synthetic_compendium() -> list[dict[str, Any]]:
    return [
        {
            "_id": "spell001", "documentName": "Item", "name": "Ember Moth Sample", "type": "spell",
            "system": {
                "level": 1, "school": "evo",
                "activation": {"type": "action", "value": 1},
                "range": {"value": 60, "units": "ft"},
                "duration": {"value": "", "units": "inst"},
                "components": {"vocal": True, "somatic": True, "material": False},
                "ritual": False, "concentration": False,
                "class": "wizard",
                "description": {"value": "<p>An original synthetic spark moth.</p>"},
            },
        },
        {
            "_id": "item002", "documentName": "Item", "name": "Shard Focus Sample", "type": "weapon",
            "system": {
                "description": {"value": "<p>Original synthetic glass blade.</p>"},
                "damage": {"base": {"number": 1, "denomination": 6, "types": ["piercing"]}},
                "price": {"value": 12, "denomination": "gp"},
                "unmapped_custom_gadget": {"foo": 1},
            },
        },
        {
            "_id": "npc0003", "documentName": "Actor", "name": "Clockwork Owl Sample", "type": "npc",
            "system": {
                "abilities": {"str": {"value": 8}, "dex": {"value": 16}, "con": {"value": 12}, "int": {"value": 6}, "wis": {"value": 12}, "cha": {"value": 8}},
                "attributes": {
                    "hp": {"value": 15, "max": 19}, "ac": {"value": 14},
                    "movement": {"walk": 30, "fly": 40},
                    "hp_extra_custom": 3,
                },
                "details": {
                    "cr": 0.25, "type": {"value": "construct"},
                    "biography": {"value": "<p>An original tin owl.</p>"},
                    "alignment": "unassigned",
                },
                "traits": {"size": "sm", "custom_sense": "vibration"},
            },
            "items": [{"_id": "emb1", "name": "Clockwork Beak", "type": "weapon"}],
        },
        {
            "_id": "pc00004", "documentName": "Actor", "name": "Player Hero Synthetic", "type": "character",
            "system": {"abilities": {"str": {"value": 14}}},
        },
        {
            "_id": "mac0005", "documentName": "Macro", "name": "Synthetic Macro Script", "type": "script",
            "command": "console.log('synthetic script must never run')",
        },
        {
            "_id": "scn0006", "documentName": "Scene", "name": "Synthetic Scene Map", "type": "scene",
            "system": {},
        },
        {
            "_id": "jrnl007", "documentName": "JournalEntry", "name": "Clockmaker Notes",
            "pages": [
                {"_id": "pg1", "name": "First Note", "text": {"content": "<p>Clockmakers keep brass dry.</p><script>alert(1)</script>"}},
                {"_id": "pg2", "name": "Empty Note", "text": {"content": "<p></p>"}},
            ],
        },
    ]


# ---- End-to-end extract -> review gate -> reviewed Plan -> package -------------


def test_extract_draft_review_gate_and_complete_review_package(tmp_path: Path) -> None:
    src = tmp_path / "compendium.json"
    src.write_text(json.dumps(_synthetic_compendium()), encoding="utf-8")
    out_plan = tmp_path / "out" / "draft.plan.json"
    ws = tmp_path / "ws"

    rc, ex = _run_cli(["extract", str(src), "--out", str(out_plan), "--license", "CC-BY-4.0"], tmp_path)
    assert rc == 0 and ex["ok"] is True and ex["reviewed"] is False
    default_report = tmp_path / "out" / f"{out_plan.stem}.extract_report.json"
    assert default_report.is_file()  # default report path next to --out, unique per stem
    draft = json.loads(out_plan.read_text(encoding="utf-8"))
    report = json.loads(default_report.read_text(encoding="utf-8"))

    assert draft["provenance"]["kind"] == "foundry-extract" and draft["provenance"]["reviewed"] is False
    assert draft["plugin"]["license"] == "CC-BY-4.0"
    assert check_provenance_shape(draft["provenance"]) == []
    assert report["ok"] is True and report["counts"]["records_total"] == len(_synthetic_compendium())

    by_kind: dict[str, list[dict[str, Any]]] = {}
    for e in draft["entries"]:
        by_kind.setdefault(e["kind"], []).append(e["record"])
    assert set(by_kind) == {"spell", "item", "monster"}
    m = by_kind["monster"][0]
    assert m["hp"] == 19 and m["armor_class"] == 14 and m["cr"] == "1/4" and m["size"] == "small"
    assert m["creature_type"] == "construct" and m["attacks"] == [] and set(m["abilities"]) == {"str", "dex", "con", "int", "wis", "cha"}
    assert by_kind["spell"][0]["school"] == "evocation" and by_kind["spell"][0]["class_refs"] == ["class:wizard"]

    # Honest unmapped field accounting (nothing silently dropped).
    upaths = {u["field_path"] for u in report["unmapped_fields"]}
    uc_codes = {u["reason_code"] for u in report["unmapped_fields"]}
    assert "system.damage" in upaths and "system.price" in upaths and "system.unmapped_custom_gadget" in upaths
    assert "system.details.alignment" in upaths and "system.traits.custom_sense" in upaths
    assert "items[0]" in upaths
    assert "embedded_actor_item_not_auto_mapped" in uc_codes

    # Skipped reasons: PC actor, Macro script, Scene, empty journal page.
    s_codes = {s["reason_code"] for s in report["skipped"]}
    assert "non_npc_actor_use_character_import" in s_codes
    assert "macro_scripts_not_converted_to_wasm" in s_codes
    assert "document_type_out_of_scope" in s_codes
    assert "journal_page_empty_after_text_strip" in s_codes
    assert any(f["source_id"] == "mac0005" for f in report["script_flags"])

    # Lorebook generated with <script> block stripped, no lore mode confusion.
    assert len(draft["lorebooks"]) == 1
    lore_text = draft["lorebooks"][0]["entries"][0]["content"]
    assert "Clockmakers keep brass dry." in lore_text and "alert" not in lore_text

    # Unreviewed draft: doctor blocks with extract_plan_not_reviewed even with --fix; package refuses.
    draft_on_disk = out_plan.read_bytes()
    doc = run_doctor(draft, ws, plan_path=out_plan, fix=True)
    assert doc["ok"] is False and "extract_plan_not_reviewed" in _codes(doc)
    assert "license_required" not in _codes(doc)  # reviewed gate alone blocks when license is explicit
    assert out_plan.read_bytes() == draft_on_disk  # --fix never touches Plan or reviewed flag here
    assert json.loads((ws / "doctor.json").read_text(encoding="utf-8"))["ok"] is False
    pk_blocked = run_package(draft, ws)
    assert pk_blocked["ok"] is False and "doctor_not_passed" in _codes(pk_blocked)

    # build preview is allowed for debugging, still packages nothing via package gate.
    from tools.df_content.generate import build_package

    preview = build_package(draft, ws)
    assert preview["ok"] is True and preview["published"] is True
    assert not (Path(preview["package_dir"]) / "extract_report.json").exists()
    assert not (Path(preview["package_dir"]) / "content.plan.json").exists()

    # Without explicit --license extract never fabricates one (separate from reviewed gate).
    no_lic = extract_foundry_draft(src, license_spdx="")
    assert no_lic["plan"]["plugin"]["license"] == ""
    assert "license_required" in _codes({"errors": check_plan_shape(no_lic["plan"])})

    # Human review: set reviewed=True on explicit-license draft -> full product check_plan and doctor/package pass.
    reviewed_plan = deepcopy(draft)
    reviewed_plan["provenance"]["reviewed"] = True
    pc = check_plan(reviewed_plan)
    assert pc["ok"] is True, pc.get("errors")

    ws_ok = tmp_path / "ws_ok"
    doc_ok = run_doctor(reviewed_plan, ws_ok)
    assert doc_ok["ok"] is True, doc_ok.get("errors")
    pk_ok = run_package(reviewed_plan, ws_ok)
    assert pk_ok["ok"] is True, pk_ok
    with zipfile.ZipFile(pk_ok["archive"]["path"]) as zf:
        names = zf.namelist()
        assert not any("extract_report" in n or "content.plan" in n for n in names), names
        manifest = json.loads(zf.read(f"{reviewed_plan['plugin']['id']}/plugin.json"))
        assert "provenance" not in manifest


def test_extract_incomplete_fields_never_invented(tmp_path: Path) -> None:
    docs = [
        {
            "_id": "sp_miss_1", "documentName": "Item", "name": "Unclassed Spark", "type": "spell",
            "system": {
                "level": 1, "school": "not_a_school", "components": [],
                "damage": {"base": {"number": 1, "denomination": 6}},
                "description": {"value": "Plain description"},
            },
        },
        {
            "_id": "npc_miss1", "documentName": "Actor", "name": "Odd Creature", "type": "npc",
            "system": {
                "details": {"cr": 0.3, "type": {"value": "unregistered_type"}},
                "abilities": {"str": {"value": 10}},
            },
        },
    ]
    src = tmp_path / "incomplete.json"
    src.write_text(json.dumps(docs), encoding="utf-8")
    res = extract_foundry_draft(src, pack_type="")
    assert res["ok"] is True
    plan = res["plan"]
    report = res["report"]
    sp = next(e["record"] for e in plan["entries"] if e["kind"] == "spell")
    mon = next(e["record"] for e in plan["entries"] if e["kind"] == "monster")
    assert "class_refs" not in sp and "effect" not in sp and "school" not in sp
    assert "cr" not in mon and "creature_type" not in mon and "abilities" not in mon
    reasons = {u["reason_code"] for u in report["unmapped_fields"]}
    assert {
        "spell_class_refs_requires_author_review", "spell_school_unmapped",
        "spell_mechanics_effect_not_auto_mapped", "monster_cr_not_srd_rating",
        "monster_creature_type_not_enum", "monster_abilities_incomplete",
    } <= reasons
    assert plan["plugin"]["license"] == ""


# ---- Input formats and file safety ----------------------------------------------


def test_extract_jsonl_yaml_malformed_and_path_safety(tmp_path: Path) -> None:
    items = [
        {"_id": "itm_a", "documentName": "Item", "name": "Shard Sample A", "type": "consumable", "system": {}},
        {"_id": "itm_b", "documentName": "Item", "name": "Shard Sample B", "type": "tool", "system": {}},
    ]
    jl = tmp_path / "pack.jsonl"
    jl.write_text("\n".join(json.dumps(x) for x in items) + "\n", encoding="utf-8")
    r_jl = extract_foundry_draft(jl, plugin_id="clockwork-jsonl", license_spdx="CC-BY-4.0")
    assert r_jl["ok"] is True and len(r_jl["plan"]["entries"]) == 2
    assert r_jl["plan"]["plugin"]["id"] == "clockwork-jsonl" and r_jl["plan"]["plugin"]["license"] == "CC-BY-4.0"

    yml = tmp_path / "pack.yaml"
    yml.write_text("- _id: itm_a\n  documentName: Item\n  name: Shard Sample A\n  type: tool\n  system: {}\n", encoding="utf-8")
    r_y = extract_foundry_draft(yml)
    assert r_y["ok"] is True and r_y["report"]["source"]["source_format"] == "yaml"

    # LevelDB-style directory input refused.
    ldb_dir = tmp_path / "pack_leveldb"
    ldb_dir.mkdir()
    r_dir = extract_foundry_draft(ldb_dir)
    assert r_dir["ok"] is False and r_dir["report"]["errors"][0]["code"] == "extract_input_invalid"

    # Oversized sparse file rejected before parsing.
    big = tmp_path / "huge.json"
    with big.open("wb") as fh:
        fh.truncate(16 * 1024 * 1024 + 1)
    r_big = extract_foundry_draft(big)
    assert r_big["ok"] is False and r_big["report"]["errors"][0]["code"] == "extract_input_too_large"

    # Symlink input refused (where OS permits symlink creation).
    link_in = tmp_path / "link.json"
    try:
        os.symlink(jl, link_in)
    except OSError:
        link_in = None
    if link_in is not None:
        r_ln = extract_foundry_draft(link_in)
        assert r_ln["ok"] is False and r_ln["report"]["errors"][0]["code"] == "extract_input_invalid"

    # Malformed source: report ok=false, plan file not written.
    bad_src = tmp_path / "broken.json"
    bad_src.write_text("[{broken", encoding="utf-8")
    out_bad = tmp_path / "out_bad.json"
    rc_b, out_b = _run_cli(["extract", str(bad_src), "--out", str(out_bad)], tmp_path)
    assert rc_b == 1 and out_b["ok"] is False and not out_bad.exists()
    saved_report_data = json.loads(Path(out_b["report"]).read_text(encoding="utf-8"))
    assert saved_report_data["errors"][0]["code"] == "foundry_compendium_malformed"

    # Never overwrite source input, and default no-overwrite for existing outputs.
    before = jl.read_bytes()
    rc_ov, out_ov = _run_cli(["extract", str(jl), "--out", str(jl)], tmp_path)
    assert rc_ov == 2 and out_ov["ok"] is False and jl.read_bytes() == before
    # Even with --overwrite, --out or --report pointing at the source input must be refused.
    rc_ov_out, out_ov_out = _run_cli(["extract", str(jl), "--out", str(jl), "--overwrite"], tmp_path)
    assert rc_ov_out == 2 and out_ov_out["error_code"] == "extract_output_invalid" and jl.read_bytes() == before
    rc_ov_rep, out_ov_rep = _run_cli(["extract", str(jl), "--out", str(tmp_path / "safe_draft.json"), "--report", str(jl), "--overwrite"], tmp_path)
    assert rc_ov_rep == 2 and out_ov_rep["error_code"] == "extract_output_invalid" and jl.read_bytes() == before

    out_valid = tmp_path / "valid_draft.json"
    rc1, _ = _run_cli(["extract", str(jl), "--out", str(out_valid)], tmp_path)
    assert rc1 == 0
    rc2, out2 = _run_cli(["extract", str(jl), "--out", str(out_valid)], tmp_path)
    assert rc2 == 2 and out2["error_code"] == "extract_output_invalid"
    rc3, _ = _run_cli(["extract", str(jl), "--out", str(out_valid), "--overwrite"], tmp_path)
    assert rc3 == 0


# ---- Provenance and reviewed gate semantics --------------------------------------


def test_provenance_shape_and_doctor_reviewed_gate_without_fix_bypass(tmp_path: Path) -> None:
    assert check_provenance_shape({"kind": "foundry-extract", "reviewed": True}) == []
    assert check_provenance_shape("x")[0]["code"] == "provenance_invalid"
    assert "provenance_kind_unsupported" in [e["code"] for e in check_provenance_shape({"kind": "other", "reviewed": True})]
    assert "provenance_reviewed_invalid" in [e["code"] for e in check_provenance_shape({"kind": "foundry-extract", "reviewed": "false"})]
    assert "plan_unknown_field" in [e["code"] for e in check_provenance_shape({"kind": "foundry-extract", "reviewed": True, "x": 1})]
    assert "provenance_field_invalid" in [e["code"] for e in check_provenance_shape({"kind": "foundry-extract", "reviewed": True, "source_file_sha256": "bad"})]

    plan = {
        "schema_version": 1,
        "plugin": {"id": "clockwork-prov", "name": "Prov", "version": "1.0.0", "license": "CC-BY-4.0"},
        "ruleset": {"runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
        "provenance": {"kind": "foundry-extract", "reviewed": False},
    }
    assert check_plan_shape(plan) == []
    d = run_doctor(plan, tmp_path / "ws_false", fix=True)
    assert d["ok"] is False and "extract_plan_not_reviewed" in _codes(d)

    plan2 = deepcopy(plan)
    plan2["provenance"]["reviewed"] = True
    d2 = run_doctor(plan2, tmp_path / "ws_true")
    assert d2["ok"] is True, d2.get("errors")


# ---- Skill static integrity, code table sync, anchors and redlines ---------------

AST_FUNC_NAMES = {"_err", "_issue", "_error"}
INDIRECT_CODES = {
    "guest_toolchain_missing", "mechanics_smoke_failed",
    "mechanics_smoke_intent_failed",
}


def _literal_codes_from_source() -> set[str]:
    codes: set[str] = set()
    paths = sorted((ROOT / "tools/df_content").glob("*.py")) + [ROOT / "scripts/df_content.py"]
    for p in paths:
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in AST_FUNC_NAMES and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    codes.add(node.args[0].value)
                if node.func.id == "_nonempty_str" and len(node.args) >= 4 and isinstance(node.args[3], ast.Constant) and isinstance(node.args[3].value, str):
                    codes.add(node.args[3].value)
            if isinstance(node, ast.Dict):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and k.value in ("code", "error_code") and isinstance(v, ast.Constant) and isinstance(v.value, str):
                        codes.add(v.value)
    return codes


def test_skill_example_plan_and_code_table_and_blacklist() -> None:
    example = json.loads((SKILL_DIR / "example-plan.json").read_text(encoding="utf-8"))
    assert check_plan(example)["ok"] is True, check_plan(example)["errors"]
    blob = json.dumps(example)
    for synthetic_name in ("clockwork_owl", "shard_focus", "ember_moth"):
        assert synthetic_name in blob

    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert skill_md.startswith("---\n") and "name: df-content-author" in skill_md and "description:" in skill_md

    text = (REFS / "error-codes.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\|\s*`([a-z][a-z0-9_]+)`\s*\|", text, flags=re.MULTILINE))
    emitted = _literal_codes_from_source()
    assert emitted <= documented, f"undocumented literal codes: {sorted(emitted - documented)}"
    assert documented - emitted == INDIRECT_CODES, f"unexpected non-literal doc codes: {sorted(documented - emitted - INDIRECT_CODES)}"

    # Non-SRD commercial proper nouns / book titles must not appear in Skill examples or docs.
    blacklist = [
        "Player's Handbook", "Dungeon Master's Guide", "Monster Manual", "Fizban", "Xanathar",
        "Tasha's", "Van Richten", "Forgotten Realms", "Planescape", "Spelljammer",
        "Deep Cuts", "Explorer's Guide", "Tal'Dorei", "Eberron", "Ravenloft",
    ]
    skill_files = list(SKILL_DIR.rglob("*.md")) + [SKILL_DIR / "example-plan.json"]
    for f in skill_files:
        body = f.read_text(encoding="utf-8")
        for bad in blacklist:
            assert bad not in body, (f.name, bad)


def test_skill_abi_anchors_and_tool_network_and_drm_redlines() -> None:
    skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    abi_doc = (ROOT / "docs/plugins/MECHANICS_ABI_CN.md").read_text(encoding="utf-8")
    abi_headings = ["## 2. 清单声明", "## 5. Guest 二进制与内存约定", "## 6. 请求信封与 hook", "## 8. Effect 信封"]
    for h in abi_headings:
        assert h in abi_doc and f"`{h}`" in skill_md
    # Post-#1558 main EXTENDING headings are documented with explicit context note.
    assert "#1558" in skill_md and "按需填写清单" in skill_md and "新增变体还是修改原记录" in skill_md

    forbidden_import_roots = {"requests", "httpx", "aiohttp", "socket", "pypdf", "pypdfium2", "fitz", "pdfplumber", "urllib3"}
    for py in (ROOT / "tools/df_content").glob("*.py"):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    assert root not in forbidden_import_roots, (py.name, alias.name)
                    if alias.name.startswith("urllib"):
                        assert alias.name == "urllib.parse", (py.name, alias.name)  # none expected; guard below
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                assert root not in forbidden_import_roots, (py.name, node.module)
                assert not node.module.startswith("urllib.request"), (py.name, node.module)


def test_extract_dot_and_long_lore_id_and_spell_nonfinite_numbers(tmp_path: Path) -> None:
    from tools.df_content.foundry_spell import map_spell_record

    long_title = "Chapter 1.2 " + "Clockwork Chronicle " * 6
    src = tmp_path / "v1.2_lore.json"
    src.write_text(json.dumps([
        {
            "_id": "jrnl_1.2", "documentName": "JournalEntry", "name": "1.2 序章",
            "pages": [
                {"_id": "p1", "name": "1.2 序章", "text": {"content": "<p>Short dotted note.</p>"}},
                {"_id": "p2", "name": long_title, "text": {"content": "<p>Long dotted note.</p>"}},
            ],
        },
    ]), encoding="utf-8")
    res = extract_foundry_draft(src, license_spdx="CC-BY-4.0")
    assert res["ok"] is True
    plan = res["plan"]
    lorebook = plan["lorebooks"][0]
    assert "." not in lorebook["id"]
    for ent in lorebook["entries"]:
        assert "." not in ent["id"] and len(ent["id"]) <= 64
    plan["provenance"]["reviewed"] = True
    assert check_plan_shape(plan) == []
    assert check_plan(plan)["ok"] is True

    # Non-finite floats in spell activation/range/duration must not raise.
    for bad_val in (float("nan"), float("inf"), float("-inf")):
        rec, notes = map_spell_record(
            {
                "system": {
                    "level": 1, "school": "evo",
                    "activation": {"value": bad_val, "type": "action"},
                    "range": {"value": bad_val, "units": "ft"},
                    "duration": {"value": bad_val, "units": "minute"},
                    "components": {"vocal": True},
                    "class": "wizard",
                },
            },
            "Nonfinite Sample", "nonfinite_sample", "desc", ("evocation",),
        )
        assert "casting_time" not in rec and "range" not in rec and "duration" not in rec
        codes = {c for _, c, _ in notes}
        assert {"spell_casting_time_missing", "spell_range_missing", "spell_duration_missing"} <= codes


def test_unreviewed_draft_doctor_fix_fails_before_fix_or_build(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import tools.df_content.generate as gen_mod

    def _forbidden_build(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("build_package must not run for unreviewed extract draft")

    monkeypatch.setattr(gen_mod, "build_package", _forbidden_build)
    plan = {
        "schema_version": 1,
        "plugin": {"id": "clockwork-unrev", "name": "Unrev", "version": "1.0.0", "license": "CC-BY-4.0"},
        "ruleset": {"runtime_id": "core:dnd2024", "minimum_runtime_version": 1},
        "custom_kinds": [{
            "content_kind": "relic_seed", "record_id_field": "relic_id",
            "keys": ["relic_id"], "required_keys": ["relic_id"],
            "records": [{"relic_id": "a"}],
        }],
        "provenance": {"kind": "foundry-extract", "reviewed": False},
    }
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    pfile = ws / "draft.plan.json"
    pfile.write_text(json.dumps(plan, indent=2), encoding="utf-8")
    before = pfile.read_bytes()

    doc = run_doctor(plan, ws, fix=True, plan_path=pfile)
    assert doc["ok"] is False
    assert _codes(doc) == ["extract_plan_not_reviewed"]
    assert doc["applied_fixes"] == [] and doc["fix_written"] is False
    assert pfile.read_bytes() == before
    assert not (ws / "build").exists()
