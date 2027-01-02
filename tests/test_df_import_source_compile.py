"""R2-2 source compile, provenance matrix and doctor coverage tests.

Covers: deterministic compilation of authored/extracted/adapted blocks with
``text_sha256`` computed at compile time, ``source`` optional only for purely
authored libraries, ``index_only``/``dropped`` resolution rules, Plan-side and
compile-side fail-closed validation, node ``source_refs`` projection into
``adventure.json``, source-backed packages without lorebook artifacts, doctor
coverage in both directions (missing / unexpected / mismatched entities), static
projection-budget checks, workspace evidence re-verification and zero-spoiler
public reports.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from src.adventures.source_blocks import source_block_text_sha256
from test_dnd2024_plan_v2_contract import sample_plan_v2
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.plan_schema import PlanError
from tools.df_import.v2_build import build_v2
from tools.df_import.v2_doctor import doctor_v2
from tools.df_import.v2_source import compile_source_library

_SHA = "a" * 64


def _evidence(page: int = 24, char_start: int = 0, char_end: int = 40) -> dict[str, Any]:
    return {
        "source_sha256": _SHA,
        "page": page,
        "block_id": f"p{page:03d}_b001",
        "char_start": char_start,
        "char_end": char_end,
        "quote_sha256": _SHA,
    }


def _section(
    section_id: str = "act_one", *, resolution: str | None = None,
    parent_ref: str | None = None, order: int = 1, title: str = "Act One",
) -> dict[str, Any]:
    row: dict[str, Any] = {"section_id": section_id, "title": title, "order": order}
    if resolution is not None:
        row["resolution"] = resolution
    if parent_ref is not None:
        row["parent_ref"] = parent_ref
    return row


def _provenance(kind: str, *, revision: int | None = None, relation: str | None = None) -> dict[str, Any]:
    prov: dict[str, Any] = {"kind": kind}
    if revision is not None:
        prov["revision"] = revision
    if relation is not None:
        prov["relation"] = relation
    return prov


def _block(
    block_id: str, *, section_ref: str = "source_section:act_one", order: int = 1,
    text: str = "Synthetic source text.", kind: str = "authored",
    resolution: str | None = None, evidence: list[dict[str, Any]] | None = None,
    provenance: dict[str, Any] | None = None, see_also_refs: list[str] | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "block_id": block_id,
        "name": name or block_id.replace("_", " ").title(),
        "section_ref": section_ref,
        "order": order,
        "text": text,
        "provenance": provenance if provenance is not None else (
            _provenance(
                kind,
                revision=1 if kind in ("authored", "adapted") else None,
                relation="translation" if kind == "adapted" else None,
            )
        ),
    }
    if resolution is not None:
        row["resolution"] = resolution
    if evidence is not None:
        row["evidence"] = evidence
    elif kind in ("extracted", "adapted"):
        row["evidence"] = [_evidence()]
    if see_also_refs is not None:
        row["see_also_refs"] = see_also_refs
    return row


def _plan(
    *,
    sections: list[dict[str, Any]] | None = None,
    blocks: list[dict[str, Any]] | None = None,
    source: bool = False,
    book: bool = False,
    node_refs: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    plan = sample_plan_v2()
    plan["world"].pop("book", None)
    if book:
        plan["world"]["book"] = {
            "id": "gm-notes",
            "name": "Demo Notes",
            "entries": [{
                "id": "gm_entry",
                "name": "Entry",
                "type": "location",
                "tier": "background",
                "keywords": ["entry"],
                "content": "Legacy lorebook entry.",
                "visibility": "gm",
                "source_pages": [1],
            }],
        }
    if not source:
        plan.pop("source", None)
    plan["source_library"] = {
        "sections": sections if sections is not None else [_section()],
        "blocks": blocks if blocks is not None else [_block("lore")],
    }
    plan["adventure"]["nodes"][0]["source_refs"] = (
        node_refs if node_refs is not None
        else [{"ref": "source_block:lore", "role": "gm_guidance"}]
    )
    return plan


def _codes(issues: list[dict[str, str]]) -> set[str]:
    return {item["code"] for item in issues}


def _blockers(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    return [item for item in issues if item["severity"] == "blocker"]


def _build(tmp_path: Path, plan: dict[str, Any]) -> tuple[Path, dict[str, Any]]:
    from test_dnd2024_plan_v2_build import _write_source_media  # noqa: PLC0415

    _write_source_media(tmp_path)
    build_dir = tmp_path / "build" / str(plan["module"]["plugin_id"])
    result = build_v2(plan, build_dir, source_root=tmp_path)
    return build_dir, result


def _chapter_dir() -> str:
    return "demo_ch1"


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


# ---- compiler happy paths -------------------------------------------------------------


def test_pure_authored_plan_omits_source_and_builds_without_lorebook(tmp_path: Path) -> None:
    plan = _plan()
    assert check_plan_v2(plan) == []
    build_dir, result = _build(tmp_path, plan)
    assert result["ok"] is True
    assert result["source_report"] == {
        "sections": {"compile": 1, "index_only": 0, "dropped": 0},
        "blocks": {"compile": 1, "index_only": 0, "dropped": 0},
        "provenance": {"authored": 1, "extracted": 0, "adapted": 0},
    }
    root = build_dir / "adventures" / _chapter_dir()
    section = _read_json(root / "content" / "source_sections" / "act_one.json")
    block = _read_json(root / "content" / "source_blocks" / "lore.json")
    assert section == {
        "schema_version": 1,
        "kind": "source_section",
        "id": "act_one",
        "source_ref": "module:demo-isle-ch1",
        "automation_level": "reference",
        "title": "Act One",
        "order": 1,
    }
    assert block["kind"] == "source_block"
    assert block["provenance"] == {"kind": "authored", "revision": 1}
    assert "evidence" not in block  # authored 实体不写 evidence
    assert block["text_sha256"] == source_block_text_sha256(block["text"])
    assert "source_pages" not in _read_json(root / "adventure.json")

    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["source_library"] is True
    assert "Synthetic source text" not in str(report)
    assert "source_block:lore" not in str(report)


def test_mixed_provenance_kinds_compile_and_keep_exact_digests(tmp_path: Path) -> None:
    blocks = [
        _block("authored_terms", kind="authored", order=1, provenance={"kind": "authored", "revision": 1}),
        _block(
            "extracted_terms", kind="extracted", order=2,
            text="  Extracted exact text with spaces.  ",
            evidence=[_evidence(page=24, char_start=0, char_end=20), _evidence(page=25, char_start=5, char_end=30)],
            provenance=_provenance("extracted", revision=2),
        ),
        _block(
            "translated_terms", kind="adapted", order=3,
            text="Translated target text.",
            evidence=[_evidence(page=26, char_start=0, char_end=15)],
            provenance=_provenance("adapted", revision=1, relation="translation"),
        ),
        _block(
            "adapted_terms", kind="adapted", order=4,
            text="Adapted rules text.",
            evidence=[_evidence(page=27, char_start=0, char_end=15)],
            provenance=_provenance("adapted", revision=3, relation="adaptation"),
        ),
    ]
    plan = _plan(
        blocks=blocks,
        source=True,
        node_refs=[
            {"ref": "source_block:authored_terms", "role": "gm_guidance"},
            {"ref": "source_block:extracted_terms", "role": "narration"},
            {"ref": "source_block:translated_terms", "role": "resolution"},
        ],
    )
    assert check_plan_v2(plan) == []
    build_dir, result = _build(tmp_path, plan)
    assert result["source_report"]["provenance"] == {"authored": 1, "extracted": 1, "adapted": 2}
    root = build_dir / "adventures" / _chapter_dir()
    extracted = _read_json(root / "content" / "source_blocks" / "extracted_terms.json")
    assert extracted["text"] == "  Extracted exact text with spaces.  "  # 不裁剪
    assert extracted["text_sha256"] == source_block_text_sha256("  Extracted exact text with spaces.  ")
    assert len(extracted["evidence"]) == 2
    adapted = _read_json(root / "content" / "source_blocks" / "adapted_terms.json")
    assert adapted["provenance"] == {"kind": "adapted", "revision": 3, "relation": "adaptation"}
    assert adapted["text_sha256"] == source_block_text_sha256("Adapted rules text.")
    # 节点 source_refs 透传到 adventure.json
    graph = _read_json(root / "adventure.json")
    assert graph["nodes"][0]["source_refs"] == plan["adventure"]["nodes"][0]["source_refs"]
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["source_library"] is True


def test_section_tree_parent_order_and_index_only_reference_only(tmp_path: Path) -> None:
    sections = [
        _section("root", order=1, title="Root"),
        _section("leaf", order=2, parent_ref="source_section:root", resolution="index_only", title="Leaf"),
    ]
    blocks = [
        _block("main", section_ref="source_section:root", order=1),
        _block(
            "late_index", section_ref="source_section:leaf", order=1,
            kind="extracted", resolution="index_only",
        ),
    ]
    plan = _plan(
        sections=sections, blocks=blocks, source=True,
        node_refs=[
            {"ref": "source_block:main", "role": "gm_guidance"},
            {"ref": "source_block:late_index", "role": "reference", "usage_hint": "when the GM asks"},
            {"ref": "source_section:leaf", "role": "reference", "usage_hint": "look up the appendix"},
        ],
    )
    assert check_plan_v2(plan) == []
    build_dir, result = _build(tmp_path, plan)
    assert result["source_report"]["sections"] == {"compile": 1, "index_only": 1, "dropped": 0}
    assert result["source_report"]["blocks"] == {"compile": 1, "index_only": 1, "dropped": 0}
    root = build_dir / "adventures" / _chapter_dir()
    leaf = _read_json(root / "content" / "source_sections" / "leaf.json")
    assert leaf["parent_ref"] == "source_section:root" and leaf["order"] == 2
    assert (root / "content" / "source_blocks" / "late_index.json").is_file()
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    # 降级如实报告为 warning（不阻断）
    degraded = [item for item in report["issues"] if item["code"] == "source_resolution_degraded"]
    assert len(degraded) == 1 and degraded[0]["severity"] == "warning"
    assert "late_index" not in degraded[0]["message"]


# ---- Plan-side fail-closed matrix -----------------------------------------------------


@pytest.mark.parametrize(
    "provenance,evidence,fragment",
    [
        pytest.param({"kind": "authored"}, [_evidence()], "authored blocks must not carry", id="authored-evidence"),
        pytest.param({"kind": "authored"}, "bad", "authored blocks must not carry", id="authored-evidence-non-list"),
        pytest.param({"kind": "authored"}, None, "revision is required", id="authored-needs-revision"),
        pytest.param({"kind": "authored", "revision": 1, "relation": "translation"}, None, "only allowed for adapted", id="authored-relation"),
        pytest.param({"kind": "authored", "revision": 0}, None, "positive integer", id="zero-revision"),
        pytest.param({"kind": "authored", "revision": True}, None, "positive integer", id="bool-revision"),
        pytest.param({"kind": "authored", "revision": 1, "extra": 1}, None, "unknown field", id="provenance-extra-key"),
        pytest.param({"kind": "unknown", "revision": 1}, None, "kind must be one of", id="unknown-kind"),
        pytest.param("authored", None, "provenance must be an object", id="provenance-not-object"),
        pytest.param(None, None, "provenance must be an object", id="provenance-null"),
        pytest.param({"revision": 1}, None, "kind must be one of", id="missing-kind"),
        pytest.param({"kind": "extracted"}, [], "evidence must be a non-empty array", id="extracted-no-evidence"),
        pytest.param({"kind": "extracted", "relation": "translation"}, [_evidence()], "only allowed for adapted", id="extracted-relation"),
        pytest.param({"kind": "adapted", "revision": 1}, [_evidence()], "relation is required", id="adapted-needs-relation"),
        pytest.param({"kind": "adapted", "revision": 1, "relation": "inspired"}, [_evidence()], "relation must be one of", id="adapted-bad-relation"),
        pytest.param({"kind": "adapted", "revision": 1, "relation": "translation"}, None, "evidence must be a non-empty array", id="adapted-no-evidence"),
    ],
)
def test_block_provenance_matrix_fails_closed(
    provenance: Any, evidence: Any, fragment: str,
) -> None:
    block = {
        "block_id": "lore", "name": "Lore", "section_ref": "source_section:act_one",
        "order": 1, "text": "Synthetic source text.", "provenance": provenance,
    }
    if evidence is not None:
        block["evidence"] = evidence
    plan = _plan(blocks=[block], source=True)
    issues = check_plan_v2(plan)
    assert any(fragment in item["message"] for item in issues), issues


def test_missing_provenance_is_never_inferred_from_evidence() -> None:
    block = _block("lore", kind="extracted", evidence=[_evidence()])
    block.pop("provenance")
    plan = _plan(blocks=[block], source=True)
    issues = check_plan_v2(plan)
    assert any("provenance is required" in item["message"] for item in issues), issues
    second = _block("lore", kind="extracted", evidence=[_evidence()])
    second.pop("provenance")
    plan2 = _plan(blocks=[second], source=False)
    codes = _codes(check_plan_v2(plan2))
    assert "plan_field_invalid" in codes  # 不被自动解释成 authored 或 extracted


def test_plan_rejects_compiler_computed_text_sha256_and_evidence_over_cap() -> None:
    block = _block("lore")
    block["text_sha256"] = "b" * 64
    plan = _plan(blocks=[block], source=True)
    assert "plan_unknown_field" in _codes(check_plan_v2(plan))
    many = [_evidence(page=1, char_start=index * 2, char_end=index * 2 + 1) for index in range(17)]
    block = _block("lore", kind="extracted", evidence=many)
    issues = check_plan_v2(_plan(blocks=[block], source=True))
    assert any("exceeds 16 entries" in item["message"] for item in issues), issues


def test_authored_only_library_allows_omitted_source_but_extracted_requires_it() -> None:
    authored = _plan()
    assert _blockers(check_plan_v2(authored)) == []

    extracted_plan = _plan(blocks=[_block("lore", kind="extracted")], source=False)
    assert "plan_field_invalid" in _codes(check_plan_v2(extracted_plan))

    explicit_source = _plan(blocks=[_block("lore", kind="extracted")], source=True)
    assert _blockers(check_plan_v2(explicit_source)) == []


def test_index_only_target_rejects_inline_roles_and_accepts_reference() -> None:
    plan = _plan(
        blocks=[_block("lore", resolution="index_only", kind="extracted")],
        source=True,
        node_refs=[{"ref": "source_block:lore", "role": "gm_guidance"}],
    )
    issues = check_plan_v2(plan)
    assert "source_role_not_allowed" in _codes(issues), issues
    plan["adventure"]["nodes"][0]["source_refs"] = [
        {"ref": "source_block:lore", "role": "reference", "usage_hint": "when asked"},
    ]
    assert check_plan_v2(plan) == []
    # index_only 章节同样只允许 reference
    plan = _plan(
        sections=[_section("act_one", resolution="index_only")],
        blocks=[_block("lore", kind="extracted")],
        source=True,
        node_refs=[{"ref": "source_section:act_one", "role": "narration"}],
    )
    assert "source_role_not_allowed" in _codes(check_plan_v2(plan))


def test_dropped_target_is_never_referenced_and_dropped_not_emitted(tmp_path: Path) -> None:
    # 合法：一个 compile 块 + 一个 dropped 块，未被引用
    plan = _plan(
        blocks=[
            _block("lore", order=1, kind="extracted"),
            _block("discarded", order=2, kind="extracted", resolution="dropped"),
        ],
        source=True,
    )
    assert check_plan_v2(plan) == []
    build_dir, result = _build(tmp_path, plan)
    assert result["source_report"]["blocks"] == {"compile": 1, "index_only": 0, "dropped": 1}
    root = build_dir / "adventures" / _chapter_dir()
    assert not (root / "content" / "source_blocks" / "discarded.json").exists()
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]

    # node ref / see_also / parent_ref / 块指向 dropped 节 → blocker
    node_dropped = _plan(
        blocks=[
            _block("lore", order=1),
            _block("discarded", order=2, resolution="dropped"),
        ],
        source=True,
        node_refs=[{"ref": "source_block:discarded", "role": "gm_guidance"}],
    )
    assert "source_target_dropped" in _codes(check_plan_v2(node_dropped))

    see_also_dropped = _plan(
        blocks=[
            _block("lore", see_also_refs=["source_block:discarded"]),
            _block("discarded", order=2, resolution="dropped"),
        ],
        source=True,
    )
    assert "source_target_dropped" in _codes(check_plan_v2(see_also_dropped))

    dropped_section = _plan(
        sections=[_section("act_one"), _section("old", resolution="dropped", order=2)],
        blocks=[_block("lore"), _block("orphan", section_ref="source_section:old", order=2)],
        source=True,
    )
    issues = check_plan_v2(dropped_section)
    assert "source_target_dropped" in _codes(issues), issues

    child_of_dropped = _plan(
        sections=[
            _section("act_one"),
            _section("old", resolution="dropped", order=2),
            _section("child", parent_ref="source_section:old", order=1),
        ],
        blocks=[_block("lore")],
        source=True,
        node_refs=[{"ref": "source_block:lore", "role": "gm_guidance"}],
    )
    assert "source_target_dropped" in _codes(check_plan_v2(child_of_dropped))


def test_all_dropped_library_cannot_compile_and_source_book_conflict() -> None:
    all_dropped = _plan(
        blocks=[_block("lore", kind="extracted", resolution="dropped")],
        source=True, node_refs=[],
    )
    issues = check_plan_v2(all_dropped)
    assert any("must compile at least one" in item["message"] for item in issues), issues

    conflict = _plan(book=True, source=True)
    issues = check_plan_v2(conflict)
    assert "plan_source_library_conflicts_with_book" in _codes(issues), issues


def test_compile_source_library_fails_closed_on_unvalidated_plan() -> None:
    good = _plan()
    assert compile_source_library(good, "demo-isle-ch1")["files"]
    dropped_ref = _plan(
        blocks=[_block("lore", order=1), _block("discarded", order=2, resolution="dropped")],
        source=True,
        node_refs=[{"ref": "source_block:discarded", "role": "gm_guidance"}],
    )
    with pytest.raises(PlanError):
        compile_source_library(dropped_ref, "demo-isle-ch1")
    missing_prov = _plan(blocks=[_block("lore")], source=True)
    missing_prov["source_library"]["blocks"][0].pop("provenance")
    with pytest.raises(PlanError):
        compile_source_library(missing_prov, "demo-isle-ch1")
    inline_only = _plan(
        blocks=[_block("lore", kind="extracted", resolution="index_only")],
        source=True,
        node_refs=[{"ref": "source_block:lore", "role": "gm_guidance"}],
    )
    with pytest.raises(PlanError):
        compile_source_library(inline_only, "demo-isle-ch1")


# ---- doctor coverage ------------------------------------------------------------------


def test_doctor_reports_missing_unexpected_and_mismatched_source_entities(tmp_path: Path) -> None:
    plan = _plan(source=True)
    build_dir, _ = _build(tmp_path, plan)
    root = build_dir / "adventures" / _chapter_dir()
    block_path = root / "content" / "source_blocks" / "lore.json"
    original = block_path.read_text(encoding="utf-8")

    # 篡改正文与摘要（bundle 仍可加载）→ mismatch
    tampered = json.loads(original)
    tampered["text"] = "Tampered block text."
    tampered["text_sha256"] = source_block_text_sha256("Tampered block text.")
    block_path.write_text(json.dumps(tampered), encoding="utf-8")
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is False
    assert report["checks"]["source_library"] is False
    assert "source_entities_mismatch" in _codes(report["issues"])
    assert "Tampered block text" not in str(report)
    block_path.write_text(original, encoding="utf-8")

    # 篡改摘要但不改正文 → bundle loader 拒绝（blocker）
    broken = json.loads(original)
    broken["text_sha256"] = "f" * 64
    block_path.write_text(json.dumps(broken), encoding="utf-8")
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is False and report["checks"]["source_library"] is False
    assert "package_invalid" in _codes(report["issues"])
    block_path.write_text(original, encoding="utf-8")

    # 删除块实体 → missing
    block_path.unlink()
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is False
    assert "source_entities_missing" in _codes(report["issues"]) or "package_invalid" in _codes(report["issues"])
    assert report["checks"]["source_library"] is False
    block_path.write_text(original, encoding="utf-8")

    # 多余实体 → unexpected
    extra = json.loads(original)
    extra["id"] = "extra_block"
    extra["text"] = "Stray text."
    extra["text_sha256"] = source_block_text_sha256("Stray text.")
    (root / "content" / "source_blocks" / "extra_block.json").write_text(json.dumps(extra), encoding="utf-8")
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is False and report["checks"]["source_library"] is False
    assert "source_entities_unexpected" in _codes(report["issues"]), report["issues"]
    assert "Stray text" not in str(report)


def test_doctor_rejects_lorebook_artifacts_for_source_backed_package(tmp_path: Path) -> None:
    plan = _plan(source=True)
    build_dir, _ = _build(tmp_path, plan)
    lore_dir = build_dir / "content" / "lorebooks"
    lore_dir.mkdir(parents=True, exist_ok=True)
    (lore_dir / "gm-notes.json").write_text(json.dumps({"id": "gm-notes", "entries": []}), encoding="utf-8")
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is False and report["checks"]["source_library"] is False
    assert "source_lorebook_conflict" in _codes(report["issues"]), report["issues"]


def test_doctor_static_block_length_and_resolution_budget(tmp_path: Path) -> None:
    long_text = "长" * 1201
    plan = _plan(
        blocks=[
            _block("lore", order=1, text=long_text, kind="extracted"),
            _block("long_blk", order=2, text=long_text, kind="extracted"),
            _block("second_res", order=3, kind="extracted"),
        ],
        source=True,
        node_refs=[
            {"ref": "source_block:lore", "role": "gm_guidance"},
            {"ref": "source_block:long_blk", "role": "narration"},
            {"ref": "source_block:lore", "role": "resolution"},
            {"ref": "source_block:second_res", "role": "resolution"},
        ],
    )
    # 恰好 1200 字符通过预算；长文本本身在 Plan 文本上限内
    assert check_plan_v2(plan) == []
    build_dir, _ = _build(tmp_path, plan)
    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is False and report["checks"]["source_library"] is False
    codes = _codes(report["issues"])
    assert "source_block_budget_exceeded" in codes
    assert "source_resolution_budget_exceeded" in codes
    assert long_text not in str(report)  # 不泄露块正文

    # 边界：1200 字符 + 单个 resolution 块 → 通过
    ok_plan = _plan(
        blocks=[
            _block("lore", order=1, text="长" * 1200, kind="extracted"),
        ],
        source=True,
        node_refs=[{"ref": "source_block:lore", "role": "gm_guidance"}],
    )
    ok_dir, _ = _build(tmp_path / "ok", ok_plan)
    ok_report = doctor_v2(ok_plan, ok_dir, run_smoke_checks=False)
    assert ok_report["ok"] is True, ok_report["issues"]


def test_doctor_workspace_evidence_reverification_fails_closed(tmp_path: Path) -> None:
    plan = _plan(blocks=[_block("lore", kind="extracted", evidence=[_evidence()])], source=True)
    build_dir, _ = _build(tmp_path, plan)
    run_dir = tmp_path / "run"
    private = run_dir / "private"
    private.mkdir(parents=True)
    # 损坏/不可用的工作区 db → 证据无法重验，必须阻断且不泄露细节
    (private / "workspace.db").write_bytes(b"not a sqlite database")
    report = doctor_v2(plan, build_dir, run_dir=run_dir, run_smoke_checks=False)
    assert report["ok"] is False and report["checks"]["source_library"] is False
    issues = [item for item in report["issues"] if item["code"] == "source_evidence_unresolved"]
    assert issues, report["issues"]
    assert issues[0]["actual"] == "workspace_db_corrupt"
    assert "Synthetic source text" not in str(report)
    # 没有工作区 db 时不强制要求（静态校验仍生效）
    report_static = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report_static["ok"] is True, report_static["issues"]


def test_doctor_reports_plan_provenance_blockers_without_echoing_text(tmp_path: Path) -> None:
    plan = _plan(source=True)
    build_dir, _ = _build(tmp_path, plan)
    bad = copy.deepcopy(plan)
    bad["source_library"]["blocks"][0]["evidence"] = [_evidence()]
    report = doctor_v2(bad, build_dir, run_smoke_checks=False)
    assert report["ok"] is False and report["checks"]["plan"] is False
    assert "plan_field_invalid" in _codes(report["issues"])
    assert "Synthetic source text" not in str(report)
