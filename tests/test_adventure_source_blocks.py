"""客观事实源文库契约测试（R1-1、R1-4，主计划 §3/§8.1）。

覆盖：source_section 章节树（悬空父节/环/深度/同父 order 重复）、
source_block 证据（缺失/乱序/坏哈希/上限）、R1-4 块级 provenance
（authored/extracted/adapted 的 kind/revision/relation、evidence 禁/必填、
text_sha256 精确 UTF-8 语义、旧 bundle 有限兼容且不洗成原创）、统一
source_ref 四字段闭集（未知 role/ref/字段、reference 必填 usage_hint、
conditions 走 gates 词表）、节点 source_refs（graph_v2 集成与上界）、
玩家投影剥离 source_refs、三类块经 SceneProjection 同 role 路由、
bundle 集成（合成 v2 包加载/悬空引用 fail closed/旧包行为不变）、
公共模块无 ruleset 依赖。
"""

from __future__ import annotations

import ast
import hashlib
import json
import shutil
from pathlib import Path

import pytest

from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import (
    ADVENTURE_GRAPH_FORMAT_V2,
    AdventureGraphV2Error,
    project_graph_v2,
    validate_graph_v2,
)
from src.adventures.progress import new_progress, set_scene_anchor
from src.adventures.scene_projection import project_scene_sources
from src.adventures.source_blocks import (
    SOURCE_BLOCK_PREFIX,
    SOURCE_SECTION_PREFIX,
    SourceBlockError,
    is_source_ref,
    resolve_source_target,
    source_block_text_sha256,
    validate_bundle_source_refs,
    validate_node_source_refs,
    validate_source_entities,
    validate_source_ref_entry,
)

_SHA = "a" * 64


def _node(node_id: str, node_type: str = "scene", **overrides: object) -> dict:
    node: dict = {"id": node_id, "type": node_type, "transitions": []}
    node.update(overrides)
    return node


def _adventure(**overrides: object) -> dict:
    record: dict = {
        "id": "castle_quest",
        "format": ADVENTURE_GRAPH_FORMAT_V2,
        "chapters": [{"id": "ch1", "name": "第一章", "visibility": "public"}],
        "nodes": [
            _node("gate", "scene", chapter_id="ch1",
                  transitions=[{"to": "throne"}]),
            _node("throne", "scene", chapter_id="ch1"),
        ],
        "objectives": [],
        "milestones": [],
        "start_node_ids": ["gate"],
        "visibility": "public",
    }
    record.update(overrides)
    return record


def _evidence(page: int = 24, char_start: int = 0, char_end: int = 120, **overrides: object) -> dict:
    evidence: dict = {
        "source_sha256": _SHA,
        "page": page,
        "block_id": f"p{page:03d}_b001",
        "char_start": char_start,
        "char_end": char_end,
        "quote_sha256": _SHA,
    }
    evidence.update(overrides)
    return evidence


def _section(section_id: str = "quest_start", **overrides: object) -> dict:
    entity: dict = {
        "schema_version": 1,
        "kind": "source_section",
        "id": section_id,
        "source_ref": "diceframe-original:example",
        "automation_level": "reference",
        "title": "任务开始",
        "order": 1,
    }
    entity.update(overrides)
    return entity


def _block(block_id: str = "quest_offer", **overrides: object) -> dict:
    entity: dict = {
        "schema_version": 1,
        "kind": "source_block",
        "id": block_id,
        "source_ref": "diceframe-original:example",
        "automation_level": "reference",
        "name": "委托与条款",
        "section_ref": SOURCE_SECTION_PREFIX + "quest_start",
        "order": 1,
        "text": "旅店老板提出护送委托。",
        "evidence": [_evidence()],
    }
    entity.update(overrides)
    return entity


def _prov_block(
    block_id: str = "authored_note",
    kind: str = "authored",
    *,
    text: str = "作者原创的委托说明。",
    revision: int | None = 1,
    relation: str | None = None,
    **overrides: object,
) -> dict:
    """A provenance-bearing compiled source_block (R1-4)."""

    provenance: dict = {"kind": kind}
    if revision is not None:
        provenance["revision"] = revision
    if relation is not None:
        provenance["relation"] = relation
    entity = _block(
        block_id,
        text=text,
        provenance=provenance,
        text_sha256=source_block_text_sha256(text),
    )
    if kind == "authored":
        entity["evidence"] = []
    entity.update(overrides)
    return entity



def _scene(scene_id: str = "gate") -> dict:
    return {
        "schema_version": 1,
        "kind": "scene",
        "id": scene_id,
        "source_ref": "diceframe-original:example",
        "automation_level": "guided",
        "name": "城门",
        "description": "",
    }


def _entities(*entities: dict) -> dict[str, dict[str, dict]]:
    bucket: dict[str, dict[str, dict]] = {}
    for entity in entities:
        bucket.setdefault(entity["kind"], {})[entity["id"]] = entity
    return bucket


# ---- 统一 source_ref 与引用项闭集 ---------------------------------------------


def test_is_source_ref_accepts_only_known_prefixes() -> None:
    assert is_source_ref(SOURCE_BLOCK_PREFIX + "quest_offer")
    assert is_source_ref(SOURCE_SECTION_PREFIX + "quest_start")
    assert not is_source_ref("npc:mira")
    assert not is_source_ref(SOURCE_BLOCK_PREFIX + "")
    assert not is_source_ref(SOURCE_BLOCK_PREFIX + "Bad_Id")


def test_ref_entry_accepts_minimal_and_reference_requires_usage_hint() -> None:
    cleaned = validate_source_ref_entry(
        {"ref": SOURCE_BLOCK_PREFIX + "quest_offer", "role": "gm_guidance"}, "r1",
    )
    assert cleaned == {"ref": SOURCE_BLOCK_PREFIX + "quest_offer",
                       "role": "gm_guidance", "conditions": []}
    with pytest.raises(SourceBlockError, match="usage_hint"):
        validate_source_ref_entry(
            {"ref": SOURCE_SECTION_PREFIX + "quest_start", "role": "reference"}, "r2",
        )


@pytest.mark.parametrize("entry", [
    {"ref": "npc:mira", "role": "gm_guidance"},
    {"ref": SOURCE_BLOCK_PREFIX + "x", "role": "lorebook_hit"},
    {"ref": SOURCE_BLOCK_PREFIX + "x", "role": "gm_guidance", "script": "boom()"},
    {"ref": SOURCE_BLOCK_PREFIX + "x", "role": "gm_guidance",
     "usage_hint": "x" * 300},
    {"ref": SOURCE_BLOCK_PREFIX + "x", "role": "gm_guidance",
     "conditions": [{"type": "world.fact_equals"}]},
])
def test_ref_entry_fail_closed(entry: dict) -> None:
    with pytest.raises(SourceBlockError):
        validate_source_ref_entry(entry, "r")


def test_ref_entry_conditions_reuse_gate_vocabulary() -> None:
    cleaned = validate_source_ref_entry({
        "ref": SOURCE_BLOCK_PREFIX + "quest_offer",
        "role": "resolution",
        "conditions": [{"type": "world.fact_equals", "key": "quest.accepted", "value": True}],
        "usage_hint": "结算时核对条款",
    }, "r")
    assert cleaned["conditions"] == [{
        "type": "world.fact_equals", "key": "quest.accepted", "value": True,
    }]


def test_node_source_refs_bounds_and_cleaning() -> None:
    raw = {"source_refs": [
        {"ref": SOURCE_BLOCK_PREFIX + "quest_offer", "role": "narration"},
        {"ref": SOURCE_SECTION_PREFIX + "quest_start", "role": "reference",
         "usage_hint": "玩家追问委托背景时查阅"},
    ]}
    cleaned = validate_node_source_refs(raw, "gate")
    assert [item["role"] for item in cleaned] == ["narration", "reference"]
    with pytest.raises(SourceBlockError, match="exceeds 16"):
        validate_node_source_refs({
            "source_refs": [
                {"ref": SOURCE_BLOCK_PREFIX + "x", "role": "gm_guidance"}
                for _ in range(17)
            ],
        }, "gate")
    with pytest.raises(SourceBlockError, match="must be an array"):
        validate_node_source_refs({"source_refs": "quest_offer"}, "gate")


# ---- source_section 章节树 ----------------------------------------------------


def test_section_tree_accepts_parent_chain() -> None:
    child = _section("background_ritual", parent_ref=SOURCE_SECTION_PREFIX + "chapter_1", order=2)
    parent = _section("chapter_1", title="第一章", order=3)
    validate_source_entities(_entities(parent, child, _section(), _block()))


def test_section_tree_rejects_dangling_parent_cycle_and_depth() -> None:
    with pytest.raises(SourceBlockError, match="parent_ref is missing"):
        validate_source_entities(_entities(
            _section(parent_ref=SOURCE_SECTION_PREFIX + "ghost"), _block(),
        ))
    a = _section("a", parent_ref=SOURCE_SECTION_PREFIX + "b")
    b = _section("b", parent_ref=SOURCE_SECTION_PREFIX + "a")
    with pytest.raises(SourceBlockError, match="cycle"):
        validate_source_entities(_entities(a, b))
    chain = [_section("s0", order=1)]
    for depth in range(1, 10):
        chain.append(_section(f"s{depth}", parent_ref=SOURCE_SECTION_PREFIX + f"s{depth - 1}", order=1))
    with pytest.raises(SourceBlockError, match="nesting levels"):
        validate_source_entities(_entities(*chain))


def test_section_sibling_order_must_be_unique() -> None:
    with pytest.raises(SourceBlockError, match="duplicates sibling order"):
        validate_source_entities(_entities(
            _section("x1", order=1), _section("x2", order=1), _block(),
        ))


def test_section_unknown_field_and_automation_level_fail_closed() -> None:
    with pytest.raises(SourceBlockError, match="unknown field"):
        validate_source_entities(_entities(_section(triggers="free script")))
    with pytest.raises(SourceBlockError, match="automation_level"):
        validate_source_entities(_entities(_section(automation_level="deterministic"), _block()))


# ---- source_block 与证据 ------------------------------------------------------


def test_block_requires_existing_section_and_valid_see_also() -> None:
    with pytest.raises(SourceBlockError, match="section_ref is missing"):
        validate_source_entities(_entities(_block(section_ref=SOURCE_SECTION_PREFIX + "ghost")))
    ok = _entities(
        _section(), _section("background_ritual", title="背景制度", order=2),
        _block(see_also_refs=[SOURCE_SECTION_PREFIX + "background_ritual"]),
    )
    validate_source_entities(ok)
    with pytest.raises(SourceBlockError, match="see_also_ref is missing"):
        validate_source_entities(_entities(
            _section(), _block(see_also_refs=[SOURCE_SECTION_PREFIX + "ghost"]),
        ))


@pytest.mark.parametrize("mutation", [
    {"evidence": []},
    {"evidence": None},
    {"evidence": [{"source_sha256": _SHA, "page": 1}]},
    {"evidence": [_evidence(page=25), _evidence(page=24)]},
    {"evidence": [_evidence(char_start=120, char_end=120)]},
    {"evidence": [_evidence(source_sha256="zz" * 32)]},
    {"evidence": [_evidence(page=0)]},
    {"evidence": [_evidence(quote_sha256="not-a-digest")]},
    {"text": ""},
    {"text": "x" * 16001},
    {"section_ref": "npc:mira"},
    {"order": 0},
])
def test_block_fail_closed(mutation: dict) -> None:
    with pytest.raises(SourceBlockError):
        validate_source_entities(_entities(_section(), _block(**mutation)))


def test_block_accepts_multi_page_ordered_evidence() -> None:
    block = _block(evidence=[_evidence(page=24), _evidence(page=25, char_start=0, char_end=80)])
    validate_source_entities(_entities(_section(), block))


# ---- R1-4 块级 provenance 与原创运行时模型 --------------------------------------


def test_authored_block_valid_without_evidence_and_accepts_empty_list() -> None:
    validate_source_entities(_entities(_section(), _prov_block("authored_empty")))
    missing = _prov_block("authored_missing")
    missing.pop("evidence")
    validate_source_entities(_entities(_section(), missing))


@pytest.mark.parametrize("provenance", [
    {"kind": "imported", "revision": 1},
    {"revision": 1},
    "authored",
    None,
    {"kind": "authored"},
    {"kind": "authored", "revision": 0},
    {"kind": "authored", "revision": True},
    {"kind": "authored", "revision": 1, "relation": "translation"},
    {"kind": "authored", "revision": 1, "audience": "players"},
])
def test_provenance_shape_fail_closed(provenance: object) -> None:
    block = _prov_block("authored_note")
    block["provenance"] = provenance
    with pytest.raises(SourceBlockError):
        validate_source_entities(_entities(_section(), block))


def test_authored_block_rejects_physical_evidence_and_digest_mismatch() -> None:
    section = _section()
    with pytest.raises(SourceBlockError, match="physical evidence"):
        validate_source_entities(_entities(section, _prov_block(evidence=[_evidence()])))
    with pytest.raises(SourceBlockError, match="physical evidence"):
        validate_source_entities(_entities(section, _prov_block(evidence=None)))
    missing_digest = _prov_block("authored_no_digest")
    missing_digest.pop("text_sha256")
    with pytest.raises(SourceBlockError, match="text_sha256 is required"):
        validate_source_entities(_entities(section, missing_digest))
    tampered = _prov_block("authored_tampered")
    tampered["text"] = "改写后的正文。"
    with pytest.raises(SourceBlockError, match="does not match"):
        validate_source_entities(_entities(section, tampered))
    malformed = _prov_block("authored_bad_digest")
    malformed["text_sha256"] = "zz" * 32
    with pytest.raises(SourceBlockError, match="hex sha256"):
        validate_source_entities(_entities(section, malformed))


def test_extracted_block_revision_optional_and_relation_rejected() -> None:
    section = _section()
    validate_source_entities(_entities(section, _prov_block("extracted_original", "extracted", revision=None)))
    validate_source_entities(_entities(section, _prov_block("extracted_rev", "extracted", revision=2)))
    with pytest.raises(SourceBlockError, match="only allowed for adapted"):
        validate_source_entities(
            _entities(section, _prov_block("extracted_rel", "extracted", relation="translation"))
        )


def test_extracted_block_requires_ordered_evidence_and_digest() -> None:
    section = _section()
    with pytest.raises(SourceBlockError, match="evidence"):
        validate_source_entities(
            _entities(section, _prov_block("extracted_no_ev", "extracted", evidence=[]))
        )
    with pytest.raises(SourceBlockError, match="out of order"):
        validate_source_entities(_entities(section, _prov_block(
            "extracted_order", "extracted",
            evidence=[_evidence(page=25), _evidence(page=24)],
        )))
    no_digest = _prov_block("extracted_no_digest", "extracted")
    no_digest.pop("text_sha256")
    with pytest.raises(SourceBlockError, match="text_sha256 is required"):
        validate_source_entities(_entities(section, no_digest))


def test_adapted_block_requires_relation_revision_and_raw_evidence() -> None:
    section = _section()
    validate_source_entities(_entities(section, _prov_block("t1", "adapted", relation="translation")))
    validate_source_entities(_entities(section, _prov_block("a1", "adapted", relation="adaptation")))
    with pytest.raises(SourceBlockError, match="relation is invalid"):
        validate_source_entities(_entities(section, _prov_block("a_no_rel", "adapted")))
    with pytest.raises(SourceBlockError, match="relation is invalid"):
        validate_source_entities(
            _entities(section, _prov_block("a_bad_rel", "adapted", relation="summary"))
        )
    with pytest.raises(SourceBlockError, match="revision is required"):
        validate_source_entities(_entities(section, _prov_block(
            "a_no_rev", "adapted", revision=None, relation="translation",
        )))
    with pytest.raises(SourceBlockError, match="evidence"):
        validate_source_entities(_entities(section, _prov_block(
            "a_no_ev", "adapted", relation="translation", evidence=[],
        )))


def test_adapted_text_digest_is_independent_from_raw_evidence() -> None:
    block = _prov_block(
        "adapted_notice", "adapted", relation="adaptation", text="改编后的码头通告正文。",
    )
    assert block["evidence"][0]["quote_sha256"] == _SHA
    assert block["text_sha256"] != block["evidence"][0]["quote_sha256"]
    validate_source_entities(_entities(_section(), block))
    block["text"] += "（篡改）"
    with pytest.raises(SourceBlockError, match="does not match"):
        validate_source_entities(_entities(_section(), block))


def test_legacy_evidence_block_stays_compatible_without_rewriting_provenance() -> None:
    legacy = _block("legacy_block")
    snapshot = json.loads(json.dumps(legacy))
    validate_source_entities(_entities(_section(), legacy))
    assert legacy == snapshot
    assert "provenance" not in legacy


def test_legacy_block_without_complete_evidence_is_not_laundered_into_authored() -> None:
    for mutation in ({"evidence": []}, {"evidence": None}, {"evidence": [{"page": 1}]}):
        with pytest.raises(SourceBlockError):
            validate_source_entities(_entities(_section(), _block(**mutation)))
    stripped = _block()
    stripped.pop("evidence")
    with pytest.raises(SourceBlockError, match="evidence"):
        validate_source_entities(_entities(_section(), stripped))


def test_legacy_block_accepts_matching_digest_and_rejects_wrong_one() -> None:
    legacy = _block(text="旧包正文。", text_sha256=source_block_text_sha256("旧包正文。"))
    validate_source_entities(_entities(_section(), legacy))
    legacy["text"] = "被改过的正文。"
    with pytest.raises(SourceBlockError, match="does not match"):
        validate_source_entities(_entities(_section(), legacy))


def test_block_text_digest_is_exact_utf8_without_trimming() -> None:
    text = "  原创正文\n"
    assert source_block_text_sha256(text) == hashlib.sha256(text.encode("utf-8")).hexdigest()
    assert source_block_text_sha256(text) != source_block_text_sha256(text.strip())


def test_stable_block_id_survives_revision_and_refs_still_resolve() -> None:
    first = _prov_block("quest_offer", "authored", text="第一版原创委托。")
    entities = _entities(_section(), first)
    validate_source_entities(entities)
    assert resolve_source_target(SOURCE_BLOCK_PREFIX + "quest_offer", entities)
    revised = _prov_block("quest_offer", "authored", text="修订后的原创委托。", revision=2)
    entities = _entities(_section(), revised)
    validate_source_entities(entities)
    assert resolve_source_target(SOURCE_BLOCK_PREFIX + "quest_offer", entities)
    assert revised["provenance"]["revision"] == 2


def test_three_provenance_kinds_are_consumed_by_scene_projection() -> None:
    authored = _prov_block("authored_terms", "authored", text="原创条款正文。")
    extracted = _prov_block("extracted_terms", "extracted", text="Extracted clause text.")
    adapted = _prov_block(
        "adapted_terms", "adapted", relation="translation", text="改编条款正文。",
    )
    entities = _entities(_section(), authored, extracted, adapted, _scene())
    validate_source_entities(entities)
    graph = validate_graph_v2(_adventure(nodes=[
        _node("gate", "scene", chapter_id="ch1", scene_ref="scene:gate", source_refs=[
            {"ref": SOURCE_BLOCK_PREFIX + "authored_terms", "role": "gm_guidance"},
            {"ref": SOURCE_BLOCK_PREFIX + "extracted_terms", "role": "narration"},
            {"ref": SOURCE_BLOCK_PREFIX + "adapted_terms", "role": "resolution"},
        ]),
        _node("throne", "scene", chapter_id="ch1"),
    ]))
    progress = new_progress(graph)
    set_scene_anchor(progress, "scene:gate")
    projection = project_scene_sources(graph, progress, entities)
    inline = {entry["ref"]: entry for entry in projection["sources"]["inline"]}
    resolution = {entry["ref"]: entry for entry in projection["sources"]["resolution"]}
    authored_inline = inline[SOURCE_BLOCK_PREFIX + "authored_terms"]
    assert authored_inline["text"] == "原创条款正文。"
    assert authored_inline["evidence"] == []
    assert authored_inline["roles"] == ["gm_guidance"]
    extracted_inline = inline[SOURCE_BLOCK_PREFIX + "extracted_terms"]
    assert extracted_inline["roles"] == ["narration"]
    assert len(extracted_inline["evidence"]) == 1
    assert resolution[SOURCE_BLOCK_PREFIX + "adapted_terms"]["text"] == "改编条款正文。"


# ---- graph_v2 集成 -------------------------------------------------------------


def test_v2_node_source_refs_survive_validation() -> None:
    record = _adventure()
    record["nodes"][0]["source_refs"] = [
        {"ref": SOURCE_BLOCK_PREFIX + "quest_offer", "role": "gm_guidance"},
    ]
    validated = validate_graph_v2(record)
    gate = next(node for node in validated["nodes"] if node["id"] == "gate")
    assert gate["source_refs"][0]["role"] == "gm_guidance"


def test_v2_node_source_refs_fail_closed() -> None:
    record = _adventure()
    record["nodes"][0]["source_refs"] = [
        {"ref": "npc:mira", "role": "gm_guidance"},
    ]
    with pytest.raises(AdventureGraphV2Error, match="source_refs"):
        validate_graph_v2(record)
    record["nodes"][0]["source_refs"] = [{"ref": SOURCE_BLOCK_PREFIX + "x"}]
    with pytest.raises(AdventureGraphV2Error, match="role is invalid"):
        validate_graph_v2(record)


def test_player_projection_strips_source_refs_but_gm_keeps_them() -> None:
    record = _adventure()
    record["nodes"][0]["source_refs"] = [
        {"ref": SOURCE_BLOCK_PREFIX + "quest_offer", "role": "gm_guidance",
         "usage_hint": "主持委托时遵守条款"},
    ]
    validated = validate_graph_v2(record)
    gm_view = project_graph_v2(validated, viewer_is_gm=True)
    player_view = project_graph_v2(validated, viewer_is_gm=False)
    gm_gate = next(node for node in gm_view["nodes"] if node["id"] == "gate")
    player_gate = next(node for node in player_view["nodes"] if node["id"] == "gate")
    assert "source_refs" in gm_gate
    assert "source_refs" not in player_gate


# ---- bundle 集成 ---------------------------------------------------------------


def _write_v2_package(
    tmp_path: Path, *, nodes: list[dict], with_sources: bool, block: dict | None = None,
) -> Path:
    source = Path("templates/adventures/lanterns_of_greymoor")
    package = tmp_path / "v2-quest"
    shutil.copytree(source, package)
    manifest_path = package / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["format"] = ADVENTURE_GRAPH_FORMAT_V2
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    adventure_path = package / "adventure.json"
    adventure = json.loads(adventure_path.read_text(encoding="utf-8"))
    for v1_field in ("steps", "chapters", "choices", "start_step_id"):
        adventure.pop(v1_field, None)
    adventure.update({
        "chapters": [{"id": "ch1", "name": "第一章"}],
        "nodes": nodes,
        "objectives": [],
        "milestones": [],
        "start_node_ids": [nodes[0]["id"]],
    })
    adventure_path.write_text(json.dumps(adventure), encoding="utf-8")
    if with_sources:
        sections_dir = package / "content" / "source_sections"
        blocks_dir = package / "content" / "source_blocks"
        sections_dir.mkdir(parents=True)
        blocks_dir.mkdir(parents=True)
        (sections_dir / "quest_start.json").write_text(
            json.dumps(_section(), ensure_ascii=False), encoding="utf-8",
        )
        block_entity = block or _block()
        (blocks_dir / f"{block_entity['id']}.json").write_text(
            json.dumps(block_entity, ensure_ascii=False), encoding="utf-8",
        )
    return package


def test_bundle_loads_authored_provenance_block(tmp_path: Path) -> None:
    nodes = [_node("gate", "scene", transitions=[{"to": "throne"}],
                  source_refs=[
                      {"ref": SOURCE_BLOCK_PREFIX + "authored_note", "role": "gm_guidance"},
                  ]),
             _node("throne", "scene")]
    _write_v2_package(
        tmp_path, nodes=nodes, with_sources=True,
        block=_prov_block("authored_note", "authored", text="原创场景说明。"),
    )
    bundle = AdventureBundleLoader(tmp_path).load("v2-quest", "zh-CN")
    block = bundle.get("source_block", "authored_note")
    assert block is not None
    assert block["provenance"] == {"kind": "authored", "revision": 1}
    assert block["evidence"] == []
    assert block["text_sha256"] == source_block_text_sha256(block["text"])


def test_bundle_rejects_authored_block_with_physical_evidence(tmp_path: Path) -> None:
    nodes = [_node("gate", "scene", transitions=[{"to": "throne"}]), _node("throne", "scene")]
    _write_v2_package(
        tmp_path, nodes=nodes, with_sources=True,
        block=_prov_block("authored_note", "authored", evidence=[_evidence()]),
    )
    with pytest.raises(AdventureBundleError, match="physical evidence"):
        AdventureBundleLoader(tmp_path).load("v2-quest", "zh-CN")


def test_bundle_loads_source_entities_and_node_refs(tmp_path: Path) -> None:
    nodes = [_node("gate", "scene", transitions=[{"to": "throne"}],
                  source_refs=[
                      {"ref": SOURCE_BLOCK_PREFIX + "quest_offer", "role": "gm_guidance"},
                  ]),
             _node("throne", "scene")]
    _write_v2_package(tmp_path, nodes=nodes, with_sources=True)
    bundle = AdventureBundleLoader(tmp_path).load("v2-quest", "zh-CN")
    block = bundle.get("source_block", "quest_offer")
    assert block is not None and block["section_ref"].startswith(SOURCE_SECTION_PREFIX)
    assert bundle.list("source_section")[0]["id"] == "quest_start"


def test_bundle_rejects_dangling_node_source_ref(tmp_path: Path) -> None:
    nodes = [_node("gate", "scene", transitions=[{"to": "throne"}],
                  source_refs=[
                      {"ref": SOURCE_BLOCK_PREFIX + "ghost", "role": "gm_guidance"},
                  ]),
             _node("throne", "scene")]
    _write_v2_package(tmp_path, nodes=nodes, with_sources=True)
    with pytest.raises(AdventureBundleError, match="ghost"):
        AdventureBundleLoader(tmp_path).load("v2-quest", "zh-CN")


def test_v1_package_without_source_entities_is_unchanged(tmp_path: Path) -> None:
    package = tmp_path / "plain"
    shutil.copytree(Path("templates/adventures/lanterns_of_greymoor"), package)
    bundle = AdventureBundleLoader(tmp_path).load("plain", "zh-CN")
    assert bundle.list("source_section") == []
    assert bundle.list("source_block") == []


def test_bundle_source_refs_helper_requires_targets() -> None:
    entities = _entities(_section(), _block())
    adventure = _adventure(nodes=[
        _node("gate", "scene", source_refs=[
            {"ref": SOURCE_BLOCK_PREFIX + "quest_offer", "role": "gm_guidance"},
        ]),
        _node("throne", "scene"),
    ])
    validate_bundle_source_refs(adventure, entities)
    with pytest.raises(SourceBlockError, match="missing in bundle"):
        validate_bundle_source_refs(adventure, {})


# ---- 公共依赖守卫 ---------------------------------------------------------------


def test_source_blocks_module_has_no_ruleset_imports() -> None:
    module_path = Path(__file__).parents[1] / "src" / "adventures" / "source_blocks.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    offending = sorted(name for name in imported if name.startswith("src.rulesets"))
    assert offending == []
