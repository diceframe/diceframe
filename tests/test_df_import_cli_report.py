from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path

import pytest

from df_import_fixture import build_sample, sample_plan
from tools.df_import import cli
from tools.df_import.doctor import doctor
from tools.df_import.extract import extract
from tools.df_import.plan import normalize_plan
from tools.df_import.report import (
    allowed_report_titles,
    build_import_record,
    build_report,
    scan_report_payload,
    scan_spoilers,
    spoiler_tokens,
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


def _pdf_bytes(text_stream: bytes | None) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=500, height=700)
    if text_stream is not None:
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({
                NameObject("/F1"): writer._add_object(font),
            }),
        })
        stream = DecodedStreamObject()
        stream.set_data(text_stream)
        page[NameObject("/Contents")] = writer._add_object(stream)
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


# ---- extract ---------------------------------------------------------------


def test_extract_writes_pages_index_and_manifest(tmp_path) -> None:
    pdf = tmp_path / "demo.pdf"
    pdf.write_bytes(_pdf_bytes(b"BT /F1 12 Tf 40 600 Td (1. Enter the gate.) Tj ET"))
    run_dir = tmp_path / "run"
    result = extract(pdf, run_dir)
    assert result["ok"] is True
    assert result["pages_total"] == 1
    assert result["text_pages"] == 1
    assert result["media_assets"] == 0
    assert len(result["sha256"]) == 64
    index = _read(run_dir / "source_index.json")
    assert index["files"][0]["sha256"] == result["sha256"]
    assert index["pages"][0]["text_path"] == "pages/page_001.txt"
    assert index["pages"][0]["has_text"] is True
    assert "Enter the gate." in (run_dir / "pages/page_001.txt").read_text(encoding="utf-8")
    manifest = _read(run_dir / "media_manifest.json")
    assert manifest["assets"] == []


def test_extract_rerun_clears_stale_generated_files_only(tmp_path) -> None:
    pdf = tmp_path / "demo.pdf"
    pdf.write_bytes(_pdf_bytes(b"BT /F1 12 Tf 40 600 Td (1. Enter the gate.) Tj ET"))
    run_dir = tmp_path / "run"
    pages_dir = run_dir / "pages"
    media_dir = run_dir / "media"
    pages_dir.mkdir(parents=True)
    media_dir.mkdir(parents=True)
    (pages_dir / "page_001.txt").write_text("stale first page", encoding="utf-8")
    (pages_dir / "page_009.txt").write_text("stale extra page", encoding="utf-8")
    (pages_dir / "notes.txt").write_text("caller notes", encoding="utf-8")
    (media_dir / "p01_1.png").write_bytes(b"stale image")
    (media_dir / "p09_2.jpg").write_bytes(b"stale extra image")
    (media_dir / "keep.bin").write_bytes(b"caller file")

    result = extract(pdf, run_dir)

    assert result["ok"] is True
    assert not (pages_dir / "page_009.txt").exists()
    assert "Enter the gate." in (pages_dir / "page_001.txt").read_text(encoding="utf-8")
    assert (pages_dir / "notes.txt").read_text(encoding="utf-8") == "caller notes"
    assert not (media_dir / "p01_1.png").exists()
    assert not (media_dir / "p09_2.jpg").exists()
    assert (media_dir / "keep.bin").read_bytes() == b"caller file"
    assert _read(run_dir / "media_manifest.json")["assets"] == []


def test_extract_refuses_pdf_without_text_layer(tmp_path) -> None:
    pdf = tmp_path / "blank.pdf"
    pdf.write_bytes(_pdf_bytes(None))
    result = extract(pdf, tmp_path / "run")
    assert result["ok"] is False
    assert result["error"] == "no_text_layer"
    assert result["text_pages"] == 0
    assert (tmp_path / "run" / "source_index.json").is_file()


def test_extract_missing_source_raises() -> None:
    with pytest.raises(FileNotFoundError):
        extract("does-not-exist.pdf", "run")


# ---- report ----------------------------------------------------------------


def _doctor_payload() -> dict:
    return {
        "ok": True,
        "issues": [
            {
                "code": "terminal_residual_active",
                "severity": "warning",
                "path": "adventure.nodes[2]",
                "message": "nodes are still active after terminal is reached",
                "expected": "",
                "actual": "",
                "fix": "",
            },
        ],
        "checks": {"plan": True},
        "plan_digest": "sha256:" + "a" * 64,
        "package_digest": "sha256:" + "b" * 64,
        "smoke": {
            "ok": True,
            "combat": [
                {"preset_id": "cellar_rats", "started": True, "outcome": "ended", "errors": []},
                {"preset_id": "dock_crabs", "started": True, "outcome": "victory", "errors": []},
            ],
        },
    }


def test_report_is_zero_spoiler_and_keeps_counts() -> None:
    plan = sample_plan()
    report = build_report(
        plan,
        doctor_report=_doctor_payload(),
        artifacts=[{"kind": "plugin_package", "name": "demo.dfplugin", "sha256": "c" * 64}],
    )
    assert report["module"]["title"] == "Demo Isle Chapter One"
    assert report["counts"]["nodes"] == 4
    assert report["counts"]["monsters"] == 2
    assert report["counts"]["encounters"] == 2
    assert report["counts"]["npcs"] == 1
    assert report["counts"]["book_entries"] == 1
    assert report["counts"]["warnings"] == 1
    assert report["counts"]["blockers"] == 0
    assert report["doctor"]["warning_codes"] == ["terminal_residual_active"]
    assert report["doctor"]["smoke"] == {"ok": True, "combat_encounters": 2, "combat_settled": 2}
    assert report["install"] and report["start"] and report["known_limitations"]

    assert scan_report_payload(report, plan) == []
    serialized = json.dumps(report, ensure_ascii=False).casefold()
    for secret in (
        "sewer rat", "dock crab", "arrival at the harbor", "hidden iron hatch",
        "gm_cellar_secret", "innkeeper vale", "cellar rats",
    ):
        assert secret not in serialized


def test_import_record_is_marked_spoiler_and_embeds_plan() -> None:
    plan = sample_plan()
    record = build_import_record(plan, doctor_report=_doctor_payload(), artifacts=[])
    assert record["SPOILER"] is True
    assert record["module"]["plugin_id"] == "demo-isle-ch1"
    assert record["module"]["world_id"] == "demo_isle"
    assert record["plan"] == normalize_plan(plan)
    assert record["doctor"]["ok"] is True
    assert "Sewer Rat" in json.dumps(record, ensure_ascii=False)


def test_spoiler_scan_matches_tokens_and_allows_titles() -> None:
    plan = sample_plan()
    tokens = spoiler_tokens(plan)
    assert "Sewer Rat" in tokens
    assert "gm_cellar_secret" in tokens
    assert allowed_report_titles(plan) == ["Demo Isle Chapter One", "Demo Isle"]
    assert scan_spoilers(
        "Demo Isle Chapter One runs on Demo Isle. Install the pack now.",
        plan,
    ) == []
    found = scan_spoilers("The sewer rat bites the ranger.", plan)
    assert any(token.casefold() == "sewer rat" for token in found)
    assert scan_report_payload({"nested": [{"text": "Quiet Shore"}]}, plan)


def test_spoiler_scan_respects_ascii_token_boundaries() -> None:
    plan = sample_plan()
    # A short token must not fire inside a longer word or identifier.
    assert scan_spoilers("A xsewer rat and sewer-rattled crate.", plan) == []
    assert scan_spoilers("Ids like gm_cellar_secret_extra are not bare matches.", plan) == []
    found = scan_spoilers("The gm_cellar_secret value, and (Sewer Rat)!", plan)
    assert set(found) == {"gm_cellar_secret", "Sewer Rat"}
    # CJK tokens are not space-delimited, so they keep substring matching.
    plan["adventure"]["nodes"][1]["name"] = "地窖密门"
    assert scan_spoilers("穿过地窖密门向北。", plan)


def test_report_uses_english_steps_for_non_chinese_language() -> None:
    report = build_report(sample_plan(), doctor_report=_doctor_payload())
    assert report["install"][0].startswith("Open the DiceFrame")
    plan = sample_plan()
    plan["module"]["language"] = "zh-CN"
    plan["world"]["template"]["language"] = "zh-CN"
    report_zh = build_report(plan, doctor_report=_doctor_payload())
    assert report_zh["install"][0].startswith("在 DiceFrame")


# ---- CLI end-to-end --------------------------------------------------------


def test_cli_end_to_end_flow(tmp_path, capsys) -> None:
    run_dir = tmp_path / "run"
    plan = sample_plan()
    _write(run_dir / "plan.json", plan)

    code, plan_payload = _run_json(capsys, ["plan-check", str(run_dir / "plan.json")])
    assert code == 0
    assert plan_payload["ok"] is True
    assert plan_payload["issues"] == []

    code, build_payload = _run_json(capsys, [
        "build", str(run_dir / "plan.json"), "--out", str(run_dir / "build" / "demo-isle-ch1"),
    ])
    assert code == 0
    build_dir = Path(build_payload["out_dir"])
    assert build_payload["plugin_id"] == "demo-isle-ch1"

    code, doctor_payload = _run_json(capsys, ["doctor", str(run_dir), "--no-smoke"])
    assert code == 0
    assert doctor_payload["ok"] is True
    assert (run_dir / "doctor_report.json").is_file()
    assert (run_dir / "issues.json").is_file()

    code, refused = _run_json(capsys, ["report", str(run_dir)])
    assert code == 1
    assert refused["error"] == "doctor_smoke_required"
    assert not (run_dir / "report.json").exists()

    dist_dir = run_dir / "dist"
    code, package_payload = _run_json(capsys, [
        "package", str(build_dir), "--out", str(dist_dir),
    ])
    assert code == 0
    archive = Path(package_payload["package"])
    assert archive.is_file()
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    assert package_payload["sha256"] == digest
    sidecar = archive.with_name(archive.name + ".sha256")
    assert sidecar.read_text(encoding="utf-8").startswith(digest)

    # Lightweight unit flow: mark the smoke result as passed; real assembly/combat
    # smoke is covered by test_df_import_smoke.py.
    doctor_file = run_dir / "doctor_report.json"
    doctor_doc = _read(doctor_file)
    doctor_doc["smoke"] = {"ok": True, "skipped": False, "assembly": {"ok": True, "steps": []}, "combat": [], "errors": []}
    _write(doctor_file, doctor_doc)

    code, report_payload = _run_json(capsys, ["report", str(run_dir)])
    assert code == 0
    report = _read(run_dir / "report.json")
    assert scan_report_payload(report, plan) == []
    assert report["artifacts"][0]["kind"] == "plugin_package"
    assert report["artifacts"][0]["sha256"] == digest
    record = _read(run_dir / "private" / "import_record.json")
    assert record["SPOILER"] is True

    code, doctor_again = _run_json(capsys, ["doctor", str(run_dir), "--no-smoke"])
    assert code == 0
    assert doctor_again["ok"] is True
    assert doctor_again["checks"]["report_spoiler"] is True


def test_cli_plan_check_writes_normalized_plan_only_when_valid(tmp_path, capsys) -> None:
    plan_path = tmp_path / "plan.json"
    normalized_path = tmp_path / "normalized.json"
    plan = sample_plan()
    plan["module"].pop("adventure_id")
    _write(plan_path, plan)
    code, payload = _run_json(capsys, ["plan-check", str(plan_path), "--out", str(normalized_path)])
    assert code == 0
    assert payload["ok"] is True
    assert _read(normalized_path)["module"]["adventure_id"] == "plugin:demo-isle-ch1"

    bad = sample_plan()
    bad["module"]["plugin_id"] = "Bad_ID"
    bad_path = tmp_path / "bad.json"
    _write(bad_path, bad)
    bad_out = tmp_path / "bad-normalized.json"
    code, payload = _run_json(capsys, ["plan-check", str(bad_path), "--out", str(bad_out)])
    assert code == 1
    assert payload["ok"] is False
    assert payload["blockers"] >= 1
    assert not bad_out.exists()


def test_cli_build_and_doctor_errors(tmp_path, capsys) -> None:
    bad = sample_plan()
    bad["module"]["plugin_id"] = "Bad_ID"
    bad_path = tmp_path / "bad.json"
    _write(bad_path, bad)
    code, payload = _run_json(capsys, ["build", str(bad_path), "--out", str(tmp_path / "out")])
    assert code == 1
    assert payload["error"] == "plan_invalid"

    code, payload = _run_json(capsys, ["plan-check", str(tmp_path / "missing.json")])
    assert code == 1
    assert payload["error"] == "plan_invalid"

    code, payload = _run_json(capsys, ["extract", str(tmp_path / "missing.pdf"), "--out", str(tmp_path / "run")])
    assert code == 1
    assert payload["error"] == "file_not_found"


def test_cli_package_rejects_wrong_directory_name(tmp_path, capsys) -> None:
    build_dir = build_sample(tmp_path)
    wrong = tmp_path / "wrong-name"
    import shutil

    shutil.copytree(build_dir, wrong)
    code, payload = _run_json(capsys, ["package", str(wrong), "--out", str(tmp_path / "dist")])
    assert code == 1
    assert payload["error"] == "package_invalid"


def test_cli_report_requires_doctor_report(tmp_path, capsys) -> None:
    run_dir = tmp_path / "run"
    _write(run_dir / "plan.json", sample_plan())
    code, payload = _run_json(capsys, ["report", str(run_dir)])
    assert code == 1
    assert payload["error"] == "doctor_report_missing"
    assert not (run_dir / "report.json").exists()


def test_cli_report_refuses_blocked_doctor_report(tmp_path, capsys) -> None:
    run_dir = tmp_path / "run"
    _write(run_dir / "plan.json", sample_plan())
    _write(run_dir / "doctor_report.json", {
        "ok": False,
        "issues": [
            {"code": "combat_smoke_failed", "severity": "blocker"},
            {"code": "provenance_missing", "severity": "warning"},
        ],
    })
    code, payload = _run_json(capsys, ["report", str(run_dir)])
    assert code == 1
    assert payload["error"] == "doctor_not_ok"
    assert payload["blockers"] == 1
    assert payload["codes"] == ["combat_smoke_failed"]
    assert not (run_dir / "report.json").exists()
    assert not (run_dir / "private" / "import_record.json").exists()


def test_cli_doctor_flags_tampered_report(tmp_path, capsys) -> None:
    run_dir = tmp_path / "run"
    _write(run_dir / "plan.json", sample_plan())
    build_sample(tmp_path)
    import shutil

    shutil.copytree(tmp_path / "build" / "demo-isle-ch1", run_dir / "build" / "demo-isle-ch1")
    code, _ = _run_json(capsys, ["doctor", str(run_dir), "--no-smoke"])
    assert code == 0
    _write(run_dir / "report.json", {"leak": "Sewer Rat"})
    code, payload = _run_json(capsys, ["doctor", str(run_dir), "--no-smoke"])
    assert code == 1
    assert payload["ok"] is False
    assert payload["checks"]["report_spoiler"] is False
    assert "report_contains_spoiler" in payload["codes"]


def test_cli_smoke_command_writes_output(tmp_path, capsys, monkeypatch) -> None:
    run_dir = tmp_path / "run"
    _write(run_dir / "plan.json", sample_plan())
    build_dir = build_sample(tmp_path)
    import shutil

    shutil.copytree(build_dir, run_dir / "build" / "demo-isle-ch1")
    seen: dict = {}

    def fake_smoke(self, plan, build_dir, run_dir):
        seen.update({"plan": plan, "build": build_dir, "work_root": run_dir})
        return {"ok": True, "assembly": {"ok": True, "steps": []}, "combat": [], "errors": []}

    from src.content_modules.import_profiles import DEFAULT_REGISTRY, resolve_plan_adapter

    _identity, adapter = resolve_plan_adapter(
        {"plan_version": 1, "module": {"runtime": "core:dnd2024"}}, DEFAULT_REGISTRY,
    )
    monkeypatch.setattr(type(adapter), "smoke", fake_smoke)
    code, payload = _run_json(capsys, ["smoke", str(run_dir), "--out", str(run_dir / "smoke.json")])
    assert code == 0
    assert payload["ok"] is True
    assert _read(run_dir / "smoke.json")["ok"] is True
    assert Path(seen["build"]) == run_dir / "build" / "demo-isle-ch1"


def test_doctor_api_skips_smoke_flag(tmp_path) -> None:
    build_dir = build_sample(tmp_path)
    report = doctor(sample_plan(), build_dir, work_root=tmp_path, run_smoke_checks=False)
    assert report["ok"] is True
    assert "assembly" not in report["checks"]
    assert report["smoke"]["skipped"] is True


def test_cli_plan_check_reports_non_list_fields_as_json(tmp_path, capsys) -> None:
    plan = sample_plan()
    plan["adventure"]["nodes"] = 5
    plan_path = tmp_path / "plan.json"
    _write(plan_path, plan)
    code, payload = _run_json(capsys, ["plan-check", str(plan_path)])
    assert code == 1
    assert payload["ok"] is False
    assert any(
        item["code"] == "plan_field_invalid" and item["path"] == "adventure.nodes"
        for item in payload["issues"]
    )


def test_cli_report_rejects_stale_doctor_report(tmp_path, capsys) -> None:
    run_dir = tmp_path / "run"
    plan = sample_plan()
    _write(run_dir / "plan.json", plan)
    build_dir = build_sample(run_dir, plan)
    code, _ = _run_json(capsys, ["doctor", str(run_dir), "--no-smoke"])
    assert code == 0
    doctor_file = run_dir / "doctor_report.json"
    doctor_doc = _read(doctor_file)
    doctor_doc["smoke"] = {"ok": True, "skipped": False, "assembly": {"ok": True, "steps": []}, "combat": [], "errors": []}
    _write(doctor_file, doctor_doc)

    # Change the plan after doctor ran.
    changed = _read(run_dir / "plan.json")
    changed["module"]["description"] = "changed after doctor"
    _write(run_dir / "plan.json", changed)
    code, payload = _run_json(capsys, ["report", str(run_dir)])
    assert code == 1
    assert payload["error"] == "doctor_report_stale"
    assert payload["mismatches"] == ["plan_digest"]
    assert not (run_dir / "report.json").exists()

    # Restore the plan digest, then tamper with the built package instead.
    _write(run_dir / "plan.json", plan)
    plugin_file = build_dir / "plugin.json"
    plugin_doc = _read(plugin_file)
    plugin_doc["description"] = "tampered after doctor"
    _write(plugin_file, plugin_doc)
    code, payload = _run_json(capsys, ["report", str(run_dir)])
    assert code == 1
    assert payload["error"] == "doctor_report_stale"
    assert payload["mismatches"] == ["package_digest"]
    assert not (run_dir / "report.json").exists()
    assert not (run_dir / "private" / "import_record.json").exists()
