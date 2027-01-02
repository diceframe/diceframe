"""R2-1 source library input contract tests（主计划 §8.2；裁决 2027-01-02）.

覆盖：无 Book Plan 合法（新 tactical 不以 Book 为前置）、legacy Book 仍在
兼容边界、World 展示文本 source_pages 校验、source_library 输入契约
（章节树/逻辑块/证据有序/node source_refs 闭集）、degradation resolution
三值枚举、v2_build 把 World 出处写进 v3 保留 ``source`` 键，以及 R2-2
编译器已落地：build 编译 source entities 且 doctor 正向通过、不产物 lorebook。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from test_dnd2024_plan_v2_contract import sample_plan_v2
from src.adventures.source_blocks import source_block_text_sha256
from tools.df_import.plan_check_v2 import check_plan_v2
from tools.df_import.v2_build import build_v2
from tools.df_import.v2_doctor import doctor_v2

_SHA = "a" * 64


def _evidence(page: int = 24, char_start: int = 0, char_end: int = 40) -> dict:
    return {
        "source_sha256": _SHA,
        "page": page,
        "block_id": f"p{page:03d}_b001",
        "char_start": char_start,
        "char_end": char_end,
        "quote_sha256": _SHA,
    }


def _library(**overrides: Any) -> dict:
    section = {"section_id": "act_one", "title": "Act One", "order": 1}
    block = {
        "block_id": "quest_terms",
        "name": "Quest Terms",
        "section_ref": "source_section:act_one",
        "order": 1,
        "text": "Escort commission: reach the grey tower in three days.",
        "evidence": [_evidence()],
        "provenance": {"kind": "extracted"},
    }
    library: dict = {"sections": [section], "blocks": [block]}
    library.update(overrides)
    return library


def _plan_with_source_library(**library_overrides: Any) -> dict:
    plan = sample_plan_v2()
    plan["world"].pop("book", None)
    plan["source_library"] = _library(**library_overrides)
    plan["adventure"]["nodes"][0]["source_refs"] = [
        {"ref": "source_block:quest_terms", "role": "gm_guidance"},
    ]
    return plan


def _codes(issues: list[dict[str, str]]) -> set[str]:
    return {item["code"] for item in issues}


def _blockers(issues: list[dict[str, str]]) -> list[dict[str, str]]:
    return [item for item in issues if item["severity"] == "blocker"]


# ---- Book 分权 ---------------------------------------------------------------------


def test_plan_without_book_and_with_source_library_has_zero_blockers() -> None:
    plan = _plan_with_source_library()
    assert check_plan_v2(plan) == []


def test_legacy_book_plan_still_accepted() -> None:
    # 带 book 的 legacy 输入仍在显式兼容边界内（无 source_library 也合法）。
    assert check_plan_v2(sample_plan_v2()) == []


def test_plan_without_any_guidance_channel_warns_but_does_not_block() -> None:
    plan = sample_plan_v2()
    plan["world"].pop("book", None)
    issues = check_plan_v2(plan)
    assert _blockers(issues) == []
    assert "plan_guidance_channel_missing" in _codes(issues)


def test_world_template_source_pages_must_be_valid_when_present() -> None:
    plan = sample_plan_v2()
    plan["world"]["template"]["source_pages"] = [5, 6]
    assert check_plan_v2(plan) == []
    for bad in ([], [0], ["5"], "5-6"):
        broken = sample_plan_v2()
        broken["world"]["template"]["source_pages"] = bad
        issues = check_plan_v2(broken)
        assert "plan_field_invalid" in _codes(issues), repr(bad)


# ---- source_library 输入契约 ---------------------------------------------------------


def test_source_library_accepts_forward_refs_and_resolutions() -> None:
    library = _library(
        sections=[
            {"section_id": "root", "title": "Root", "order": 1},
            {"section_id": "leaf", "title": "Leaf", "parent_ref": "source_section:root",
             "order": 2, "resolution": "index_only"},
        ],
        blocks=[
            {
                "block_id": "late_terms",
                "name": "Late Terms",
                "section_ref": "source_section:leaf",
                "order": 1,
                "text": "Forward-declared see-also target.",
                "evidence": [_evidence(page=30, char_end=10), _evidence(page=30, char_start=10, char_end=99)],
                "see_also_refs": ["source_section:root"],
                "resolution": "index_only",
                "provenance": {"kind": "extracted"},
            },
        ],
    )
    plan = _plan_with_source_library(**library)
    plan["adventure"]["nodes"][0]["source_refs"] = [
        {"ref": "source_block:late_terms", "role": "reference", "usage_hint": "when the GM asks"},
        {"ref": "source_section:root", "role": "narration",
         "conditions": [{"type": "adventure.milestone", "id": "m_clear_cellar", "value": True}]},
    ]
    assert check_plan_v2(plan) == []


@pytest.mark.parametrize(
    "mutate,fragment",
    [
        (lambda lib: lib["sections"][0].update({"extra": 1}), "unknown field"),
        (lambda lib: lib["blocks"][0].update({"section_ref": "source_section:ghost"}), "does not resolve"),
        (lambda lib: lib["blocks"][0].update({"text": ""}), "non-empty string"),
        (lambda lib: lib["blocks"][0].update({"text": "x" * 17000}), "exceeds"),
        (lambda lib: lib["blocks"][0].update({"resolution": "maybe"}), "resolution must be one of"),
        (lambda lib: lib["blocks"][0].update({"evidence": []}), "non-empty array"),
        (lambda lib: lib["blocks"][0]["evidence"][0].update({"quote_sha256": "zz"}), "64-hex digest"),
        (lambda lib: lib["blocks"][0]["evidence"][0].update({"char_start": 50, "char_end": 10}), "char_start <= char_end"),
        (lambda lib: lib["blocks"][0].update({"see_also_refs": ["source_section:ghost"]}), "does not resolve"),
    ],
)
def test_source_library_rejects_bad_input(mutate: Any, fragment: str) -> None:
    library = _library(
        blocks=[
            {
                "block_id": "quest_terms",
                "name": "Quest Terms",
                "section_ref": "source_section:act_one",
                "order": 1,
                "text": "Escort commission terms.",
                "evidence": [_evidence()],
                "provenance": {"kind": "extracted"},
            },
            {
                "block_id": "second_terms",
                "name": "Second Terms",
                "section_ref": "source_section:act_one",
                "order": 2,
                "text": "Sibling block with a distinct order.",
                "evidence": [_evidence()],
                "provenance": {"kind": "extracted"},
            },
        ],
    )
    mutate(library)
    plan = _plan_with_source_library(**library)
    issues = check_plan_v2(plan)
    assert any(fragment in item["message"] for item in issues), issues


def test_duplicate_orders_fail_closed() -> None:
    library = _library(
        blocks=[
            {
                "block_id": "first_terms",
                "name": "First",
                "section_ref": "source_section:act_one",
                "order": 1,
                "text": "First block.",
                "evidence": [_evidence()],
                "provenance": {"kind": "extracted"},
            },
            {
                "block_id": "second_terms",
                "name": "Second",
                "section_ref": "source_section:act_one",
                "order": 1,
                "text": "Second block with the same order.",
                "evidence": [_evidence()],
                "provenance": {"kind": "extracted"},
            },
        ],
        sections=[
            {"section_id": "act_one", "title": "Act One", "order": 1},
            {"section_id": "act_two", "title": "Act Two", "order": 1},
        ],
    )
    plan = _plan_with_source_library(**library)
    issues = check_plan_v2(plan)
    messages = [item["message"] for item in issues]
    assert any("duplicate order 1 within section" in message for message in messages), messages
    # 同为根级（无 parent_ref）的章节 order 相同是合法的：order 只在同父内唯一
    assert all("within parent section" not in message for message in messages), messages


def test_duplicate_section_order_within_same_parent_fails_closed() -> None:
    library = _library(
        sections=[
            {"section_id": "root", "title": "Root", "order": 1},
            {"section_id": "leaf_a", "title": "Leaf A", "parent_ref": "source_section:root", "order": 1},
            {"section_id": "leaf_b", "title": "Leaf B", "parent_ref": "source_section:root", "order": 1},
        ],
    )
    plan = _plan_with_source_library(**library)
    issues = check_plan_v2(plan)
    assert any("duplicate order 1 within parent section" in item["message"] for item in issues), issues


def test_evidence_must_be_ordered_by_page_and_char_start() -> None:
    library = _library()
    library["blocks"][0]["evidence"] = [
        _evidence(page=25, char_start=0, char_end=10),
        _evidence(page=24, char_start=0, char_end=10),
    ]
    plan = _plan_with_source_library(**library)
    issues = check_plan_v2(plan)
    assert any("ordered by (page, char_start)" in item["message"] for item in issues), issues


# ---- node source_refs 闭集 -----------------------------------------------------------


@pytest.mark.parametrize(
    "entry,fragment",
    [
        ({"ref": "source_block:ghost", "role": "gm_guidance"}, "does not resolve"),
        ({"ref": "npc:harbor_master", "role": "gm_guidance"}, "does not resolve"),
        ({"ref": "source_block:quest_terms", "role": "sidequest"}, "role must be one of"),
        ({"ref": "source_block:quest_terms", "role": "reference"}, "usage_hint"),
        ({"ref": "source_block:quest_terms", "role": "gm_guidance", "who": "npc"}, "unknown field"),
        ({"ref": "source_block:quest_terms", "role": "gm_guidance",
          "conditions": [{"type": "spell.fireball"}]}, "gate type is not supported"),
    ],
)
def test_node_source_refs_rejects_bad_entries(entry: dict, fragment: str) -> None:
    plan = _plan_with_source_library()
    plan["adventure"]["nodes"][0]["source_refs"] = [entry]
    issues = check_plan_v2(plan)
    assert any(fragment in item["message"] for item in issues), issues


def test_node_source_refs_without_library_fails_closed() -> None:
    plan = sample_plan_v2()
    plan["adventure"]["nodes"][0]["source_refs"] = [
        {"ref": "source_block:quest_terms", "role": "gm_guidance"},
    ]
    issues = check_plan_v2(plan)
    assert any("does not resolve" in item["message"] for item in issues), issues


# ---- v2_build：World 出处透传 --------------------------------------------------------


def test_build_writes_world_display_provenance(tmp_path: Path) -> None:
    plan = copy.deepcopy(sample_plan_v2())
    plan["world"]["template"]["source_pages"] = [5, 6]
    _write_source_media(tmp_path)
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    result = build_v2(plan, build_dir, source_root=tmp_path)
    assert result["ok"] is True
    world_id = str(plan["world"]["world_id"])
    world = json.loads(
        (build_dir / "content" / "worlds" / f"{world_id}.json").read_text(encoding="utf-8"),
    )
    assert world["source"] == {"source_pages": [5, 6]}
    # legacy Book 输出仍在兼容边界内原样保留
    assert "primary_lorebook_ref" in world


def test_build_without_book_still_writes_world_template(tmp_path: Path) -> None:
    plan = copy.deepcopy(sample_plan_v2())
    plan["world"].pop("book", None)
    _write_source_media(tmp_path)
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    result = build_v2(plan, build_dir, source_root=tmp_path)
    assert result["ok"] is True
    world_id = str(plan["world"]["world_id"])
    world = json.loads(
        (build_dir / "content" / "worlds" / f"{world_id}.json").read_text(encoding="utf-8"),
    )
    assert "primary_lorebook_ref" not in world
    assert world.get("starter_lorebook") == []


def test_source_library_builds_and_passes_doctor_without_lorebook(tmp_path: Path) -> None:
    plan = _plan_with_source_library()
    _write_source_media(tmp_path)
    plugin_id = str(plan["module"]["plugin_id"])
    build_dir = tmp_path / "build" / plugin_id
    result = build_v2(plan, build_dir, source_root=tmp_path)
    assert result["ok"] is True
    assert result["source_report"]["blocks"] == {"compile": 1, "index_only": 0, "dropped": 0}
    assert result["source_report"]["provenance"] == {"authored": 0, "extracted": 1, "adapted": 0}
    chapter_dir = "demo_ch1"
    section = json.loads(
        (build_dir / "adventures" / chapter_dir / "content" / "source_sections" / "act_one.json").read_text(encoding="utf-8"),
    )
    block = json.loads(
        (build_dir / "adventures" / chapter_dir / "content" / "source_blocks" / "quest_terms.json").read_text(encoding="utf-8"),
    )
    assert section["source_ref"] == f"module:{plugin_id}"
    assert block["text_sha256"] == source_block_text_sha256(block["text"])
    assert block["provenance"] == {"kind": "extracted"}
    # source-backed 包不产物 lorebook 文件/manifest 贡献/primary_lorebook_ref
    assert not (build_dir / "content" / "lorebooks").exists()
    assert "lorebooks" not in (json.loads((build_dir / "plugin.json").read_text(encoding="utf-8")).get("contributes") or {})
    world = json.loads(
        (build_dir / "content" / "worlds" / f"{plan['world']['world_id']}.json").read_text(encoding="utf-8"),
    )
    assert "primary_lorebook_ref" not in world and world.get("starter_lorebook") == []

    report = doctor_v2(plan, build_dir, run_smoke_checks=False)
    assert report["ok"] is True, report["issues"]
    assert report["checks"]["source_library"] is True
    # 公开报告不回显正文、标题或内部 ref。
    assert "Escort commission" not in str(report)
    assert "source_block:quest_terms" not in str(report)


def _write_source_media(tmp_path: Path) -> None:
    # sample_plan 的 packaged 媒体资产在 build 时需要真实源文件。
    from test_dnd2024_plan_v2_build import _write_source_media  # noqa: PLC0415

    _write_source_media(tmp_path)
