"""R2-3 canonical narrative samples: example parity and compiler contract.

The canonical original samples live under ``tools/df_import/examples``:

* ``tavern_short`` – authored-only minimal Plan v2 with no PDF, pages,
  evidence or media.
* ``lost_lighthouse`` – the single 20–30 minute narrative sample reused by
  R2–R5 (authored commission/dialogue layer, two-page extracted maintenance
  record with cross-page evidence, short adapted harbor notice, resource-level
  source refs, condition-gated keeper dialogue, ``see_also`` link and four
  endings), plus synthetic source materials and the deterministic turn script.

These tests prove on-disk examples equal the fixture builders, Plan validation
stays blocker-free (including resource-level ``source_refs`` failures), the
built packages keep cross-page blocks intact and emit zero lorebook artifacts.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from df_import_fixture import sample_plan
from df_import_lighthouse_fixture import (
    LIGHTHOUSE_MEDIA,
    PAGE_TEXTS,
    lighthouse_plan,
    lighthouse_turn_script,
    source_index,
    source_pages,
    tavern_short_plan,
    write_lighthouse_media,
    write_lighthouse_source,
)
from src.adventures.bundle import AdventureBundleLoader
from src.adventures.materialization import world_seed_ops
from src.adventures.progress import (
    begin_activation,
    mark_narration_presented,
    new_progress,
    set_scene_anchor,
)
from src.adventures.scene_projection import project_scene_sources
from src.adventures.source_blocks import source_block_text_sha256
from src.engine.world_state import apply_world_ops, fresh_world_state
from src.content_modules.import_workspace import build_workspace_index
from tools.df_import.plan import check_plan, normalize_plan
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.v2_build import build_v2
from tools.df_import.v2_doctor import doctor_v2

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "tools" / "df_import" / "examples"
LIGHTHOUSE_EXAMPLE = EXAMPLES / "lost_lighthouse"
TAVERN_EXAMPLE = EXAMPLES / "tavern_short"
SKILL_REFERENCES = ROOT / "tools" / "df_import" / "skill" / "references"


def _codes(issues: list[dict[str, str]]) -> set[str]:
    return {item["code"] for item in issues}


def _blockers(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    return [item for item in issues if item["severity"] == "blocker"]


def _build_lighthouse(tmp_path: Path) -> tuple[Path, Path, dict[str, Any]]:
    run_dir = tmp_path / "run"
    shutil.copytree(LIGHTHOUSE_EXAMPLE / "source", run_dir)
    build_dir = tmp_path / "build" / "lost-lighthouse"
    built = build_v2(lighthouse_plan(), build_dir, source_root=run_dir)
    return run_dir, build_dir, built


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def test_canonical_examples_match_fixture_and_have_zero_blockers(tmp_path: Path) -> None:
    assert _read_json(TAVERN_EXAMPLE / "plan.json") == tavern_short_plan()
    assert _read_json(LIGHTHOUSE_EXAMPLE / "plan.json") == lighthouse_plan()
    assert _read_json(LIGHTHOUSE_EXAMPLE / "turn_script.json") == lighthouse_turn_script()

    # Synthetic source materials on disk equal the fixture texts byte-for-byte.
    assert _read_json(LIGHTHOUSE_EXAMPLE / "source" / "source_index.json") == source_index()
    for relative, text in source_pages().items():
        on_disk = (LIGHTHOUSE_EXAMPLE / "source" / relative).read_text(encoding="utf-8")
        assert on_disk == text
    generated = tmp_path / "media"
    write_lighthouse_media(generated)
    for name in LIGHTHOUSE_MEDIA:
        assert (LIGHTHOUSE_EXAMPLE / "source" / "media" / name).read_bytes() == (
            generated / "media" / name
        ).read_bytes()

    for name, plan in (("tavern_short", tavern_short_plan()), ("lost_lighthouse", lighthouse_plan())):
        issues = check_plan_v2(plan)
        assert _blockers(issues) == [], (name, issues)
        assert _codes(issues) <= {"plan_source_pages_missing"}, (name, issues)

    # Turn-script scenarios and step ids are unique and cover all four endings.
    script = lighthouse_turn_script()
    scenario_ids = [row["id"] for row in script["scenarios"]]
    assert len(scenario_ids) == len(set(scenario_ids))
    for scenario in script["scenarios"]:
        step_ids = [step["id"] for step in scenario["steps"]]
        assert len(step_ids) == len(set(step_ids))
    endings = {
        step["expect"]["ending_node_id"]
        for scenario in script["scenarios"]
        for step in scenario["steps"]
        if "ending_node_id" in step.get("expect", {})
    }
    assert endings == {
        "ending_restored_confession",
        "ending_restored_by_record",
        "ending_restored_quiet",
        "ending_smuggler_deal",
    }

    # Old Plan v1 samples are untouched (zero regression on the v1 contract).
    v1_example = _read_json(SKILL_REFERENCES / "example-plan.json")
    assert v1_example == normalize_plan(sample_plan())
    assert check_plan(v1_example) == []


def test_resource_source_refs_are_validated_on_scenes_and_npcs() -> None:
    def blockers(mutate) -> list[dict[str, str]]:
        plan = lighthouse_plan()
        mutate(plan["adventure"])
        return _blockers(check_plan_v2(plan))

    bad_ref = blockers(
        lambda adv: adv["scenes"][0]["source_refs"][0].update(ref="source_block:missing")
    )
    assert any(
        row["code"] == "plan_field_invalid"
        and row["path"] == "adventure.scenes[0].source_refs[0].ref"
        for row in bad_ref
    ), bad_ref

    bad_role = blockers(
        lambda adv: adv["npc_entities"][0]["source_refs"][0].update(role="dramatic")
    )
    assert any(
        row["path"] == "adventure.npc_entities[0].source_refs[0].role"
        for row in bad_role
    ), bad_role

    missing_hint = blockers(
        lambda adv: adv["scenes"][0]["source_refs"][0].pop("usage_hint")
    )
    assert any(
        "usage_hint" in row["path"] and row["code"] == "plan_field_invalid"
        for row in missing_hint
    ), missing_hint

    extra_key = blockers(
        lambda adv: adv["npc_entities"][0]["source_refs"][0].update(note="nope")
    )
    assert any(
        row["path"] == "adventure.npc_entities[0].source_refs[0]"
        and "unknown field" in row["message"]
        for row in extra_key
    ), extra_key

    bad_conditions = blockers(
        lambda adv: adv["npc_entities"][3]["source_refs"][2].update(
            conditions=[{"type": "unknown.gate", "value": True}],
        )
    )
    assert any(
        ".conditions" in row["path"] and row["code"] == "plan_field_invalid"
        for row in bad_conditions
    ), bad_conditions

    # Resource refs obey the same index_only / dropped target rules as nodes.
    scene_index_only = lighthouse_plan()
    for block in scene_index_only["source_library"]["blocks"]:
        if block["block_id"] == "lighthouse_log_delivery":
            block["resolution"] = "index_only"
    issues = _blockers(check_plan_v2(scene_index_only))
    assert any(
        row["code"] == "source_role_not_allowed"
        and row["path"] == "adventure.scenes[2].source_refs[0].role"
        for row in issues
    ), issues

    npc_index_only = lighthouse_plan()
    for block in npc_index_only["source_library"]["blocks"]:
        if block["block_id"] == "keeper_lie":
            block["resolution"] = "index_only"
    issues = _blockers(check_plan_v2(npc_index_only))
    assert any(
        row["code"] == "source_role_not_allowed"
        and row["path"] == "adventure.npc_entities[3].source_refs[2].role"
        for row in issues
    ), issues

    plan = lighthouse_plan()
    for block in plan["source_library"]["blocks"]:
        if block["block_id"] == "dock_secret":
            block["resolution"] = "dropped"
    issues = _blockers(check_plan_v2(plan))
    assert any(
        row["code"] == "source_target_dropped"
        and row["path"] == "adventure.nodes[1].source_refs[1].ref"
        for row in issues
    ), issues


def test_build_lighthouse_package_keeps_cross_page_block_and_emits_no_lorebook(
    tmp_path: Path,
) -> None:
    run_dir, build_dir, built = _build_lighthouse(tmp_path)
    assert built["ok"] is True
    assert built["source_report"] == {
        "sections": {"compile": 3, "index_only": 0, "dropped": 0},
        "blocks": {"compile": 17, "index_only": 0, "dropped": 0},
        "provenance": {"authored": 14, "extracted": 2, "adapted": 1},
    }

    root = build_dir / "adventures" / "lost_lighthouse"
    assert not (build_dir / "content" / "lorebooks").exists()
    assert not (root / "content" / "lorebooks").exists()
    manifest = _read_json(build_dir / "plugin.json")
    assert not (manifest.get("contributes") or {}).get("lorebooks")
    world = _read_json(build_dir / "content" / "worlds" / "lost_lighthouse.json")
    assert world["starter_lorebook"] == []
    assert "primary_lorebook_ref" not in world

    # Full cross-page extracted block: both pages' evidence and exact text.
    log = _read_json(root / "content" / "source_blocks" / "lighthouse_log_delivery.json")
    expected_text = PAGE_TEXTS[1][0] + "\n\n" + PAGE_TEXTS[2][0]
    assert log["text"] == expected_text
    assert log["text_sha256"] == source_block_text_sha256(expected_text)
    assert [row["page"] for row in log["evidence"]] == [1, 2]
    assert log["provenance"] == {"kind": "extracted"}
    assert log["see_also_refs"] == ["source_block:lamp_oil_source"]

    oil = _read_json(root / "content" / "source_blocks" / "lamp_oil_source.json")
    assert oil["text"] == PAGE_TEXTS[2][1]
    assert [row["page"] for row in oil["evidence"]] == [2]

    notice = _read_json(root / "content" / "source_blocks" / "harbor_notice_adapted.json")
    assert notice["provenance"] == {
        "kind": "adapted", "revision": 1, "relation": "adaptation",
    }
    assert notice["text"] != PAGE_TEXTS[3][0]
    assert [row["page"] for row in notice["evidence"]] == [3]

    # Authored blocks carry no evidence and a compile-time digest.
    terms = _read_json(root / "content" / "source_blocks" / "commission_terms.json")
    assert terms["provenance"] == {"kind": "authored", "revision": 1}
    assert "evidence" not in terms
    assert terms["text_sha256"] == source_block_text_sha256(terms["text"])

    # Scene entities derive resident NPC refs from tokens and keep source_refs;
    # NPC entities keep their role-tagged source_refs.
    bundle = AdventureBundleLoader(build_dir / "adventures").load("lost_lighthouse")
    tavern_scene = bundle.entities["scene"]["tavern"]
    assert tavern_scene["npc_refs"] == ["npc:clerk_avery"]
    assert [row["ref"] for row in tavern_scene["source_refs"]] == [
        "source_block:commission_terms",
    ]
    keeper = bundle.entities["npc"]["keeper_marrow"]
    keeper_refs = [(row["ref"], row["role"]) for row in keeper["source_refs"]]
    assert ("source_block:keeper_truth", "reference") in keeper_refs
    assert ("source_block:keeper_knowledge", "reference") in keeper_refs
    assert ("source_block:keeper_lie", "narration") in keeper_refs
    assert ("source_block:keeper_confession", "narration") in keeper_refs
    assert ("source_block:keeper_exposure_rule", "resolution") in keeper_refs
    graph = bundle.entities["adventure"]["lost_lighthouse"]
    nodes = {node["id"]: node for node in graph["nodes"]}
    assert nodes["keeper_confrontation"]["scene_ref"] == "scene:lighthouse"
    assert nodes["keeper_confrontation"]["npc_refs"] == ["npc:keeper_marrow"]
    assert [row["ref"] for row in nodes["dock_quay"]["source_refs"]] == [
        "source_block:dock_arrival",
        "source_block:dock_secret",
        "source_block:lighthouse_log_delivery",
    ]

    # R1 projection reads the full cross-page block in one inline entry and
    # expands the see_also link only one hop (source block -> lamp oil source).
    from src.adventures.gates import gates_satisfied

    instance = SimpleNamespace(world_state=fresh_world_state())
    apply_world_ops(instance, world_seed_ops(bundle))
    progress = new_progress(graph)
    progress["completed_nodes"] = ["tavern_commission", "dock_quay"]
    progress["active_nodes"] = ["keeper_confrontation"]
    begin_activation(progress, "keeper_confrontation")
    set_scene_anchor(progress, "scene:lighthouse")

    def project() -> dict[str, Any]:
        return project_scene_sources(
            graph, progress, bundle.entities,
            gate_evaluator=lambda conditions: gates_satisfied(
                conditions, instance=instance, progress=progress,
            ),
        )

    projection = project()
    inline = {row["ref"]: row for row in projection["sources"]["inline"]}
    assert set(inline) == {
        "source_block:island_arrival",
        "source_block:keeper_lie",
        "source_block:lighthouse_log_delivery",
    }
    log_entry = inline["source_block:lighthouse_log_delivery"]
    assert log_entry["text"] == expected_text
    assert [row["page"] for row in log_entry["evidence"]] == [1, 2]
    references = {row["ref"]: row for row in projection["sources"]["references"]}
    assert "source_block:lighthouse_log_delivery" in references[
        "source_block:lamp_oil_source"
    ]["via"]
    assert all(
        "source_block:lamp_oil_source" not in row["via"]
        for row in projection["sources"]["references"]
    )
    assert [row["ref"] for row in projection["sources"]["resolution"]] == [
        "source_block:keeper_exposure_rule",
    ]
    excluded = {row["ref"] for row in projection["applicability"]["excluded_by_run_state"]}
    assert excluded == {"source_block:keeper_confession"}

    # A failed/missing presentation attempt can re-read the same entry; after
    # presentation is confirmed the entry narration is not repeated.
    assert project() == projection
    assert "source_block:island_arrival" in {
        row["ref"] for row in project()["sources"]["inline"]
    }
    mark_narration_presented(progress, "keeper_confrontation")
    presented_projection = project()
    presented_inline = {row["ref"] for row in presented_projection["sources"]["inline"]}
    assert "source_block:island_arrival" not in presented_inline
    assert {"source_block:keeper_lie", "source_block:lighthouse_log_delivery"} <= presented_inline
    assert [row["ref"] for row in presented_projection["applicability"]["presented_narration"]] == [
        "source_block:island_arrival",
    ]

    # The real extraction workspace re-verifies every extracted/adapted span.
    index = build_workspace_index(run_dir)
    assert index["ok"] is True and index["rebuilt"] is True
    assert index["pages"] == 3 and index["blocks"] == 4
    report = doctor_v2(
        lighthouse_plan(), build_dir, work_root=tmp_path / "doctor_work",
        run_dir=run_dir, run_smoke_checks=False,
    )
    assert report["ok"] is True, report["issues"]
    assert _blockers(report["issues"]) == []
    assert report["checks"]["source_library"] is True
    assert report["checks"]["scene_entities"] is True
    assert report["checks"]["npc_entities"] is True
    assert report["checks"]["lorebook"] is True
    assert report["checks"]["report_spoiler"] is True
    assert "Lighthouse Maintenance Record" not in str(report)
    assert "source_block:" not in str(report)


def test_build_pure_authored_tavern_short_without_pdf_or_evidence(tmp_path: Path) -> None:
    plan = tavern_short_plan()
    assert "source" not in plan
    build_dir = tmp_path / "build" / "tavern-short"
    built = build_v2(plan, build_dir, source_root=tmp_path)
    assert built["ok"] is True
    assert built["source_report"] == {
        "sections": {"compile": 1, "index_only": 0, "dropped": 0},
        "blocks": {"compile": 3, "index_only": 0, "dropped": 0},
        "provenance": {"authored": 3, "extracted": 0, "adapted": 0},
    }
    root = build_dir / "adventures" / "tavern_short"
    for block_id in ("tavern_intro", "bet_terms", "ending_bell"):
        block = _read_json(root / "content" / "source_blocks" / f"{block_id}.json")
        assert block["provenance"] == {"kind": "authored", "revision": 1}
        assert "evidence" not in block
        assert block["text_sha256"] == source_block_text_sha256(block["text"])

    world = _read_json(build_dir / "content" / "worlds" / "tavern_short.json")
    assert world["starter_lorebook"] == []
    assert not (build_dir / "content" / "lorebooks").exists()
    assert not (root / "content" / "scenes").exists()
    assert not (root / "content" / "npcs").exists()

    bundle = AdventureBundleLoader(build_dir / "adventures").load("tavern_short")
    graph = bundle.entities["adventure"]["tavern_short"]
    assert [node["id"] for node in graph["nodes"]] == [
        "tavern_evening", "betting_table", "ending_bell_rang", "ending_walked_away",
    ]

    report = doctor_v2(
        plan, build_dir, work_root=tmp_path / "doctor_work", run_dir=None,
        run_smoke_checks=False,
    )
    assert report["ok"] is True, report["issues"]
    assert _blockers(report["issues"]) == []
    assert report["checks"]["source_library"] is True
    assert report["checks"]["lorebook"] is True
    assert report["checks"]["gates"] is True
    assert report["checks"]["bundle"] is True
