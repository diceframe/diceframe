"""Tests for typed workspace operations: source query, annotate, plan patch (T10 PR-2)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import src.content_modules.import_workspace as ws
import src.content_modules.import_workspace_patch as wsp
from tools.df_import import cli
from tools.df_import.plan import check_plan, plan_digest
from tools.df_import.report import scan_report_payload

from df_import_fixture import sample_plan
from test_import_workspace import _expect_code, _extracted_run


def _run_with_index(tmp_path: Path) -> tuple[Path, Path]:
    run_dir = _extracted_run(tmp_path)
    summary = ws.build_workspace_index(run_dir)
    return run_dir, Path(summary["db_path"])


def _write_plan(tmp_path: Path, plan: dict | None = None) -> Path:
    plan_path = tmp_path / "plan.json"
    payload = sample_plan() if plan is None else plan
    plan_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return plan_path


# ---------------------------------------------------------------- source query


def test_source_query_typed_envelope_and_evidence(tmp_path: Path) -> None:
    _, db_path = _run_with_index(tmp_path)
    res = wsp.query_source(db_path, {"query": "lantern", "limit": 5, "offset": 0, "page_from": 1, "page_to": 3})
    assert res["ok"] is True and res["private"] is True and res["total"] == 1
    assert res["index_digest"] == ws.workspace_digest(db_path)
    ref = res["items"][0]["evidence"]
    assert ws.resolve_evidence(db_path, ref)["text"] == res["items"][0]["text"]

    _expect_code("invalid_query_request", wsp.query_source, db_path, {"sql": "SELECT * FROM blocks"})
    _expect_code("invalid_query_request", wsp.query_source, db_path, {"query": "lantern", "extra": 1})
    _expect_code("invalid_query_request", wsp.query_source, db_path, {"limit": 3})
    _expect_code("limit_invalid", wsp.query_source, db_path, {"query": "lantern", "limit": 0})


# ------------------------------------------------------------ assets annotate


def test_annotate_assets_updates_without_dirtying_source_digest(tmp_path: Path) -> None:
    run_dir, db_path = _run_with_index(tmp_path)
    before_digest = ws.workspace_digest(db_path)
    res = wsp.annotate_assets(
        db_path,
        [{"asset_id": "p01_map", "annotation": "Confirmed battle map for harbor"}],
        expected_index_digest=before_digest,
    )
    assert res["ok"] is True and res["updated"] == 1 and res["asset_ids"] == ["p01_map"]
    assert ws.workspace_digest(db_path) == before_digest
    assert ws.list_assets(db_path)["assets"][0]["annotation"] == "Confirmed battle map for harbor"

    # Input rebuild preserves annotation (import_workspace PR-1 contract).
    page1 = run_dir / "pages" / "page_001.txt"
    page1.write_text(page1.read_text(encoding="utf-8") + "\nHarbor bell.\n", encoding="utf-8")
    ws.build_workspace_index(run_dir)
    assert ws.list_assets(db_path)["assets"][0]["annotation"] == "Confirmed battle map for harbor"


def test_annotate_assets_rolls_back_entire_batch_on_any_failure(tmp_path: Path) -> None:
    _, db_path = _run_with_index(tmp_path)
    original_note = ws.list_assets(db_path)["assets"][0]["annotation"]

    # Batch with valid first item + missing second asset must roll back BOTH.
    _expect_code("asset_not_found", wsp.annotate_assets, db_path, [
        {"asset_id": "p01_map", "annotation": "should not persist"},
        {"asset_id": "does_not_exist", "annotation": "x"},
    ])
    assert ws.list_assets(db_path)["assets"][0]["annotation"] == original_note

    _expect_code("duplicate_asset_id", wsp.annotate_assets, db_path, [
        {"asset_id": "p01_map", "annotation": "a"},
        {"asset_id": "p01_map", "annotation": "b"},
    ])
    _expect_code("invalid_annotation", wsp.annotate_assets, db_path, [])
    _expect_code("invalid_annotation", wsp.annotate_assets, db_path, [
        {"asset_id": "p01_map", "annotation": "x", "kind": "map"},
    ])
    _expect_code("invalid_annotation", wsp.annotate_assets, db_path, [
        {"asset_id": "p01_map", "annotation": "x" * 2001},
    ])
    _expect_code("index_digest_mismatch", wsp.annotate_assets, db_path, [
        {"asset_id": "p01_map", "annotation": "x"},
    ], expected_index_digest="0" * 64)
    assert ws.list_assets(db_path)["assets"][0]["annotation"] == original_note

    # Missing DB is never silently created by a write attempt.
    missing_db = db_path.parent / "nonexistent.db"
    _expect_code("workspace_db_missing", wsp.annotate_assets, missing_db, [
        {"asset_id": "a", "annotation": "b"},
    ])
    assert not missing_db.exists()


# ----------------------------------------------------------------- plan patch


def test_plan_patch_atomic_success_and_plan_is_source_of_truth(tmp_path: Path) -> None:
    plan = sample_plan()
    plan_path = _write_plan(tmp_path, plan)
    assert wsp.current_plan_digest(plan_path) == plan_digest(plan)
    base = wsp.current_plan_digest(plan_path)

    ops = [
        {"op": "set", "path": ["adventure", "nodes", 0, "description"], "value": "Rewritten harbor description."},
        {"op": "set", "path": ["adventure", "summary"], "value": "Updated summary for the chapter."},
    ]
    receipt = wsp.apply_plan_patch(
        plan_path, {"ops": ops}, base_digest=base, validate_plan=check_plan,
    )
    assert receipt["ok"] is True and receipt["changed"] is True and receipt["applied"] == 2
    assert receipt["base_digest"] == base and receipt["plan_digest"] != base
    assert receipt["plan_digest"] == current_disk_digest(plan_path)
    assert "Rewritten harbor description." in plan_path.read_text(encoding="utf-8")
    raw_bytes = plan_path.read_bytes()
    assert b"\r" not in raw_bytes and raw_bytes.endswith(b"\n")
    assert not list(plan_path.parent.glob("*.tmp")) and not list(plan_path.parent.glob(".*.tmp"))

    # Zero-spoiler receipt: safe to quote in reports without leaking node details.
    updated_plan = json.loads(plan_path.read_text(encoding="utf-8"))
    assert scan_report_payload(receipt, updated_plan) == []

    # No-op patch reports changed=False and does not rewrite file mtime.
    mtime = plan_path.stat().st_mtime_ns
    noop = wsp.apply_plan_patch(
        plan_path,
        {"ops": [{"op": "set", "path": ["adventure", "summary"], "value": "Updated summary for the chapter."}]},
        base_digest=receipt["plan_digest"],
        validate_plan=check_plan,
    )
    assert noop["changed"] is False
    assert plan_path.stat().st_mtime_ns == mtime


def current_disk_digest(plan_path: Path) -> str:
    return wsp.plan_content_digest(json.loads(plan_path.read_text(encoding="utf-8")))


def test_plan_patch_base_digest_optimistic_lock_and_concurrent_writer(tmp_path: Path) -> None:
    plan_path = _write_plan(tmp_path)
    base = wsp.current_plan_digest(plan_path)

    # Stale digest fails with zero byte changes.
    before = plan_path.read_bytes()
    _expect_code("base_digest_mismatch", wsp.apply_plan_patch, plan_path, {
        "ops": [{"op": "set", "path": ["adventure", "summary"], "value": "New"}],
    }, base_digest="sha256:" + "0" * 64)
    _expect_code("base_digest_required", wsp.apply_plan_patch, plan_path, {
        "ops": [{"op": "set", "path": ["adventure", "summary"], "value": "New"}],
    }, base_digest="")
    assert plan_path.read_bytes() == before

    # Concurrent writer modifies plan.json DURING validation: second lock check
    # refuses to clobber their write and reports base_digest_mismatch.
    concurrent_payload = {**sample_plan(), "module": {**sample_plan()["module"], "description": "Concurrent edit"}}
    concurrent_bytes = (json.dumps(concurrent_payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    def writer_during_validation(candidate: dict) -> list:
        plan_path.write_bytes(concurrent_bytes)
        return []

    _expect_code("base_digest_mismatch", wsp.apply_plan_patch, plan_path, {
        "ops": [{"op": "set", "path": ["adventure", "summary"], "value": "Our edit"}],
    }, base_digest=base, validate_plan=writer_during_validation)
    assert plan_path.read_bytes() == concurrent_bytes


def test_plan_patch_structural_validation_and_protected_paths_zero_write(tmp_path: Path) -> None:
    # Use a generic non-D&D document to prove ops themselves are rule-neutral.
    doc = {"meta": {"title": "Case 1", "keep": True}, "leads": ["alpha", "beta"], "plan_version": 3, "box": {"k": 1}}
    plan_path = _write_plan(tmp_path, doc)
    base = wsp.current_plan_digest(plan_path)

    # Valid generic sequence: set new key on existing dict, insert via set index, append, delete.
    receipt = wsp.apply_plan_patch(plan_path, {"ops": [
        {"op": "set", "path": ["meta", "status"], "value": "open"},
        {"op": "set", "path": ["leads", 0], "value": "gamma"},
        {"op": "append", "path": ["leads"], "value": "delta"},
        {"op": "delete", "path": ["meta", "keep"]},
    ]}, base_digest=base)
    assert receipt["changed"] is True and receipt["applied"] == 4
    on_disk = json.loads(plan_path.read_text(encoding="utf-8"))
    assert on_disk == {
        "meta": {"title": "Case 1", "status": "open"},
        "leads": ["gamma", "beta", "delta"],
        "plan_version": 3,
        "box": {"k": 1},
    }

    protected = [["plan_version"], ["meta", "title"]]
    bad_cases = [
        ([{"op": "set", "path": ["nope", 0, "x"], "value": 1}], "patch_target_missing"),
        ([{"op": "set", "path": ["leads", 99], "value": 1}], "patch_target_missing"),
        ([{"op": "append", "path": ["box"], "value": 1}], "patch_target_invalid"),
        ([{"op": "delete", "path": ["meta", "absent"]}], "patch_target_missing"),
        ([{"op": "set", "path": [], "value": 1}], "patch_path_invalid"),
        ([{"op": "set", "path": "/leads/0", "value": 1}], "patch_path_invalid"),
        ([{"op": "set", "path": ["leads", True], "value": 1}], "patch_path_invalid"),
        ([{"op": "set", "path": ["leads", -1], "value": 1}], "patch_path_invalid"),
        ([{"op": "set", "path": ["meta", "__proto__"], "value": 1}], "patch_path_invalid"),
        ([{"op": "set", "path": ["meta", "title"], "value": 1}], "patch_path_protected"),
        ([{"op": "set", "path": ["meta"], "value": {}}], "patch_path_protected"),  # ancestor of protected
        ([{"op": "set", "path": ["plan_version", "nested"], "value": 1}], "patch_path_protected"),
        ([{"op": "set", "path": ["meta", "x"], "value": float("nan")}], "patch_value_invalid"),
        ([{"op": "set", "path": ["meta", "x"], "value": {1, 2}}], "patch_value_invalid"),
        ([{"op": "exec", "path": ["meta"], "value": 1}], "invalid_patch_op"),
        ([{"op": "set", "path": ["meta"], "value": 1, "extra": True}], "invalid_patch_op"),
    ]
    before = plan_path.read_bytes()
    for ops, code in bad_cases:
        _expect_code(code, wsp.apply_plan_patch, plan_path, {"ops": ops},
                     base_digest=wsp.current_plan_digest(plan_path), protected_prefixes=protected)
        assert plan_path.read_bytes() == before
    assert not list(plan_path.parent.glob(".*.tmp"))

    _expect_code("invalid_patch", wsp.apply_plan_patch, plan_path, {"ops": []}, base_digest=base)
    _expect_code("invalid_patch", wsp.apply_plan_patch, plan_path, {"ops": [{"op": "delete", "path": ["meta"]}], "sql": "x"}, base_digest=base)


def test_plan_patch_immediate_check_plan_rejects_unknown_and_dangling_fields(tmp_path: Path) -> None:
    plan_path = _write_plan(tmp_path)
    before = plan_path.read_bytes()
    base = wsp.current_plan_digest(plan_path)

    # Unknown node field injected by set -> check_plan flags strict unknown key.
    with pytest.raises(wsp.PatchValidationError) as exc1:
        wsp.apply_plan_patch(plan_path, {"ops": [
            {"op": "set", "path": ["adventure", "nodes", 0, "unknown_injected_field"], "value": "x"},
        ]}, base_digest=base, validate_plan=check_plan)
    assert exc1.value.code == "plan_validation_failed"
    assert exc1.value.blockers and all(set(b.keys()) == {"path", "code"} for b in exc1.value.blockers)
    assert plan_path.read_bytes() == before

    # Dangling start_node_ids reference -> blocked, original bytes intact.
    _expect_code("plan_validation_failed", wsp.apply_plan_patch, plan_path, {"ops": [
        {"op": "set", "path": ["adventure", "start_node_ids"], "value": ["nonexistent_node_999"]},
    ]}, base_digest=base, validate_plan=check_plan)
    assert plan_path.read_bytes() == before

    # Multi-op batch: second op invalid rolls back the whole batch (first op not persisted).
    _expect_code("plan_validation_failed", wsp.apply_plan_patch, plan_path, {"ops": [
        {"op": "set", "path": ["adventure", "summary"], "value": "Valid intermediate summary"},
        {"op": "set", "path": ["adventure", "nodes", 0, "id"], "value": ""},
    ]}, base_digest=base, validate_plan=check_plan)
    assert plan_path.read_bytes() == before


def test_plan_patch_validator_protocol_and_warning_passthrough(tmp_path: Path) -> None:
    plan_path = _write_plan(tmp_path, {"v": 1, "list": [1]})
    base = wsp.current_plan_digest(plan_path)

    # Warnings do not block; None return also accepted.
    res = wsp.apply_plan_patch(
        plan_path, {"ops": [{"op": "set", "path": ["v"], "value": 2}]},
        base_digest=base,
        validate_plan=lambda _p: [{"severity": "warning", "code": "w1", "message": "ok"}],
    )
    assert res["ok"] is True and res["warnings"] == 1

    base2 = wsp.current_plan_digest(plan_path)
    res_none = wsp.apply_plan_patch(
        plan_path, {"ops": [{"op": "append", "path": ["list"], "value": 2}]},
        base_digest=base2, validate_plan=lambda _p: None,
    )
    assert res_none["ok"] is True

    # Raising validator or malformed protocol fails closed with zero write.
    before = plan_path.read_bytes()

    def raising_validator(_p: dict) -> list:
        raise ValueError("boom secret detail")

    _expect_code("plan_validation_failed", wsp.apply_plan_patch, plan_path,
                 {"ops": [{"op": "set", "path": ["v"], "value": 3}]},
                 base_digest=wsp.current_plan_digest(plan_path), validate_plan=raising_validator)
    for bad_return in ("bad", 42, {"severity": "blocker"}, [123]):
        _expect_code("plan_validator_protocol", wsp.apply_plan_patch, plan_path,
                     {"ops": [{"op": "set", "path": ["v"], "value": 3}]},
                     base_digest=wsp.current_plan_digest(plan_path), validate_plan=lambda _p, r=bad_return: r)
    assert plan_path.read_bytes() == before


def test_plan_patch_evidence_verification_before_write(tmp_path: Path) -> None:
    run_dir, db_path = _run_with_index(tmp_path)
    _ = run_dir
    hit = wsp.query_source(db_path, {"query": "lantern"})["items"][0]
    ref = hit["evidence"]

    plan = {"summary": "Old summary text"}
    plan_path = _write_plan(tmp_path, plan)
    base = wsp.current_plan_digest(plan_path)
    before = plan_path.read_bytes()
    ops = [{"op": "set", "path": ["summary"], "value": "New summary from source", "evidence": [ref]}]

    # Evidence supplied without db_path is refused.
    _expect_code("evidence_db_required", wsp.apply_plan_patch, plan_path, {"ops": ops}, base_digest=base)
    assert plan_path.read_bytes() == before

    # Tampered evidence fails before write.
    bad_ops = [{"op": "set", "path": ["summary"], "value": "X", "evidence": [dict(ref, quote_sha256="0" * 64)]}]
    _expect_code("evidence_stale", wsp.apply_plan_patch, plan_path, {"ops": bad_ops}, base_digest=base, db_path=db_path)
    assert plan_path.read_bytes() == before

    # Valid evidence succeeds; evidence refs themselves never pollute plan.json.
    receipt = wsp.apply_plan_patch(plan_path, {"ops": ops}, base_digest=base, db_path=db_path)
    assert receipt["evidence_verified"] == 1
    text_on_disk = plan_path.read_text(encoding="utf-8")
    assert "evidence" not in text_on_disk and json.loads(text_on_disk) == {"summary": "New summary from source"}


def test_cli_typed_source_annotate_patch_end_to_end(tmp_path: Path, capsys) -> None:
    run_dir = _extracted_run(tmp_path)
    assert cli.main(["workspace", str(run_dir)]) == 0
    capsys.readouterr()

    assert cli.main(["source-query", str(run_dir), "--query", "lantern", "--limit", "3"]) == 0
    sq = json.loads(capsys.readouterr().out)
    assert sq["ok"] is True and sq["total"] == 1

    assert cli.main([
        "assets-annotate", str(run_dir), "--asset-id", "p01_map", "--annotation", "GM verified map",
    ]) == 0
    aa = json.loads(capsys.readouterr().out)
    assert aa["ok"] is True and aa["updated"] == 1

    plan_path = _write_plan(tmp_path)
    base = wsp.current_plan_digest(plan_path)
    patch_file = tmp_path / "ops.json"
    patch_file.write_text(json.dumps({
        "base_digest": base,
        "ops": [{"op": "set", "path": ["adventure", "nodes", 0, "description"], "value": "Clean CLI edit."}],
    }), encoding="utf-8")
    assert cli.main(["plan-patch", str(plan_path), "--patch", str(patch_file)]) == 0
    ok_out = json.loads(capsys.readouterr().out)
    assert ok_out["ok"] is True and ok_out["plan_digest"] == wsp.current_plan_digest(plan_path)

    # Protected CLI identity prefix: module.plugin_id patch is refused with zero write.
    before = plan_path.read_bytes()
    bad_patch = tmp_path / "bad_ops.json"
    bad_patch.write_text(json.dumps({
        "ops": [{"op": "set", "path": ["module", "plugin_id"], "value": "renamed_id"}],
    }), encoding="utf-8")
    assert cli.main([
        "plan-patch", str(plan_path), "--patch", str(bad_patch), "--base-digest", wsp.current_plan_digest(plan_path),
    ]) == 1
    err = json.loads(capsys.readouterr().out)
    assert err["ok"] is False and err["error"] == "patch_path_protected"
    assert plan_path.read_bytes() == before

    # Plan blocker via CLI returns sanitized blocker locations.
    dangling = tmp_path / "dangling.json"
    dangling.write_text(json.dumps({
        "ops": [{"op": "set", "path": ["adventure", "start_node_ids"], "value": ["ghost_node"]}],
    }), encoding="utf-8")
    assert cli.main([
        "plan-patch", str(plan_path), "--patch", str(dangling), "--base-digest", wsp.current_plan_digest(plan_path),
    ]) == 1
    fail = json.loads(capsys.readouterr().out)
    assert fail["ok"] is False and fail["error"] == "plan_validation_failed" and fail["blockers"]
    assert plan_path.read_bytes() == before


def test_patch_distinguishes_boolean_from_number(tmp_path):
    path = _write_plan(tmp_path, {"flag": 1})
    receipt = wsp.apply_plan_patch(
        path, {"ops": [{"op": "set", "path": ["flag"], "value": True}]},
        base_digest=wsp.current_plan_digest(path), validate_plan=None,
    )
    assert receipt["changed"]
    assert wsp.load_plan_object(path)["flag"] is True
    assert receipt["plan_digest"] == wsp.current_plan_digest(path)


def test_annotation_waiting_for_rebuild_rechecks_digest(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor, TimeoutError
    from threading import Event

    run, db = _run_with_index(tmp_path)
    digest = ws.workspace_digest(db)
    page = run / "pages/page_001.txt"
    page.write_text(page.read_text(encoding="utf8") + "new", encoding="utf8")
    replace = ws.os.replace
    swapping, release = Event(), Event()

    def delay_swap(src, dst):
        if dst == db:
            swapping.set()
            assert release.wait(5)
        return replace(src, dst)

    monkeypatch.setattr(ws.os, "replace", delay_swap)
    with ThreadPoolExecutor(2) as pool:
        build = pool.submit(ws.build_workspace_index, run)
        assert swapping.wait(5)
        update = pool.submit(
            wsp.annotate_assets, db, [{"asset_id": "p01_map", "annotation": "edited"}],
            expected_index_digest=digest,
        )
        try:
            with pytest.raises(TimeoutError):
                update.result(timeout=0.2)
        finally:
            release.set()
        build.result()
        with pytest.raises(ws.WorkspaceError) as exc:
            update.result()
        assert exc.value.code == "index_digest_mismatch"
