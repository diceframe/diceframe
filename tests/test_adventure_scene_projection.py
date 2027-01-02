"""SceneProjection 契约测试（R1-2/R1-3，主计划 §3.5/§4/§8.1）。

覆盖：focus 权威生产者（GM 显式选择优先、回落权威位置、失效回落、
无 focus 不猜测）、role 路由（focus 的 narration/guidance/reference、
全部 active 的 resolution）、并行 active 不串场、同 ref 去重保留全部
role/via/条件、source_section 不内联、see_also 一跳不递归、条件求值
（排除/通过/无法求值保持入口）、资源 source_refs 白名单校验、确定性
（同一运行状态两次投影相等）、activation/presentation 状态机（种子/
确认/重激活/旧存档兜底）与组合预算 fail closed（单块长度、单 focus
内联块数、每节点 resolution 块数）。
"""

from __future__ import annotations

import ast
import json
import shutil
from pathlib import Path

import pytest

from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import ADVENTURE_GRAPH_FORMAT_V2, validate_graph_v2
from src.adventures.progress import (
    NARRATION_ACTIVATIONS_KEY,
    ProgressError,
    activation_record,
    begin_activation,
    clear_focused_node,
    complete_node,
    mark_narration_presented,
    new_progress,
    set_focused_node,
    validate_narration_activations,
)
from src.adventures.scene_projection import (
    MAX_INLINE_BLOCK_CHARS,
    SceneProjectionBudgetError,
    project_scene_sources,
)
from src.adventures.source_blocks import (
    SOURCE_BLOCK_PREFIX,
    SOURCE_REFS_FIELD,
    SOURCE_SECTION_PREFIX,
    SourceBlockError,
    validate_resource_source_refs,
)

_SHA = "b" * 64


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
            _node("gate", "scene", chapter_id="ch1", name="城门",
                  transitions=[{"to": "throne"}]),
            _node("throne", "scene", chapter_id="ch1", name="王座厅"),
        ],
        "objectives": [],
        "milestones": [],
        "start_node_ids": ["gate"],
        "visibility": "public",
    }
    record.update(overrides)
    return record


def _entity(kind: str, entity_id: str, automation: str, **fields: object) -> dict:
    entity: dict = {
        "schema_version": 1,
        "kind": kind,
        "id": entity_id,
        "source_ref": "diceframe-original:example",
        "automation_level": automation,
    }
    entity.update(fields)
    return entity


def _section(section_id: str = "quest_start", **fields: object) -> dict:
    return _entity("source_section", section_id, "reference",
                   title=fields.pop("title", "任务开始"), order=fields.pop("order", 1), **fields)


def _block(block_id: str = "quest_terms", **fields: object) -> dict:
    base: dict = {
        "name": fields.pop("name", "委托条款"),
        "section_ref": fields.pop("section_ref", SOURCE_SECTION_PREFIX + "quest_start"),
        "order": fields.pop("order", 1),
        "text": fields.pop("text", "护送委托：三日抵达灰塔，报酬二十金币。"),
        "evidence": [{"source_sha256": _SHA, "page": 24, "block_id": "p024_b003",
                      "char_start": 0, "char_end": 40, "quote_sha256": _SHA}],
    }
    base.update(fields)
    return _entity("source_block", block_id, "reference", **base)


def _resource(kind: str, entity_id: str, **fields: object) -> dict:
    return _entity(kind, entity_id, "guided", **fields)


def _entities(*entities: dict) -> dict[str, dict[str, dict]]:
    bucket: dict[str, dict[str, dict]] = {}
    for entity in entities:
        bucket.setdefault(entity["kind"], {})[entity["id"]] = entity
    return bucket


def _validated(record: dict) -> dict:
    return validate_graph_v2(record)


# ---- progress 焦点 API ---------------------------------------------------------


def test_focus_api_set_clear_and_rejects_inactive() -> None:
    progress = new_progress(_adventure())  # active = ["gate"]
    set_focused_node(progress, "gate")
    assert progress["focused_node_id"] == "gate"
    set_focused_node(progress, "gate")  # 幂等
    assert progress["focused_node_id"] == "gate"
    clear_focused_node(progress)
    assert progress["focused_node_id"] == ""
    with pytest.raises(ProgressError, match="not active"):
        set_focused_node(progress, "ghost")
    with pytest.raises(ProgressError, match="not active"):
        set_focused_node(progress, "throne")  # 尚未 active
    progress["active_nodes"].append("throne")
    set_focused_node(progress, "throne")
    assert progress["focused_node_id"] == "throne"


# ---- 资源 source_refs 校验 ------------------------------------------------------


def test_resource_source_refs_accepts_whitelisted_kinds() -> None:
    entities = _entities(
        _section(),
        _resource("scene", "gate_room", name="城门", description="",
                  source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"}]),
        _block(),
    )
    validate_resource_source_refs(entities)


def test_resource_source_refs_rejects_consumerless_kinds_and_dangling() -> None:
    entities = _entities(
        _section(), _block(),
        _resource("handout", "letter", name="信", description="",
                  source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "reference",
                                "usage_hint": "x"}]),
    )
    with pytest.raises(SourceBlockError, match="no projection consumer"):
        validate_resource_source_refs(entities)
    with pytest.raises(SourceBlockError, match="ref is missing"):
        validate_resource_source_refs(_entities(
            _resource("npc", "mira", name="米拉", description="",
                      source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "ghost", "role": "gm_guidance"}]),
        ))


# ---- 投影：role 路由与 focus -----------------------------------------------------


def _setup_graph_and_entities() -> tuple[dict, dict, dict]:
    gate = _node("gate", "scene", chapter_id="ch1", name="城门",
                 transitions=[{"to": "throne"}],
                 npc_refs=["npc:mira"], encounter_ref="encounter_catalog:wolves",
                 source_refs=[
                     {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"},
                     {"ref": SOURCE_SECTION_PREFIX + "quest_start", "role": "reference",
                      "usage_hint": "玩家追问委托背景时查阅"},
                     {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution", "role": "resolution"},
                 ])
    throne = _node("throne", "objective", chapter_id="ch1", name="王座厅",
                   source_refs=[
                       {"ref": SOURCE_BLOCK_PREFIX + "throne_guidance", "role": "gm_guidance"},
                       {"ref": SOURCE_BLOCK_PREFIX + "throne_resolution", "role": "resolution"},
                   ])
    record = _adventure(nodes=[gate, throne], start_node_ids=["gate", "throne"])
    entities = _entities(
        _section(parent_ref=SOURCE_SECTION_PREFIX + "chapter_1"),
        _section("chapter_1", title="第一章", order=3),
        _block(),
        _block("gate_resolution", name="城门收束", text="商队安全抵达。"),
        _block("throne_guidance", name="王座厅指示", text="国王正在等答案。"),
        _block("throne_resolution", name="王座厅收束", text="谈判结束。"),
        _resource("npc", "mira", name="米拉", description="向导",
                  source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "narration"}]),
        _resource("encounter_catalog", "wolves", name="狼群", labels=["狼"],
                  source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "wolf_terms", "role": "gm_guidance"}]),
        _block("wolf_terms", name="狼群条款", text="狼群夜间出现。"),
    )
    progress = new_progress(_validated(record))
    return record, entities, progress


def test_single_focus_routes_roles_and_dedupes_shared_block() -> None:
    record, entities, progress = _setup_graph_and_entities()
    projection = project_scene_sources(_validated(record), progress, entities)
    assert projection["focused_node_ids"] == ["gate"]  # 权威位置：active 的 scene 节点
    inline = {item["ref"]: item for item in projection["sources"]["inline"]}
    assert set(inline) == {
        SOURCE_BLOCK_PREFIX + "quest_terms", SOURCE_BLOCK_PREFIX + "wolf_terms",
    }
    # 同块两个用途（节点 gm_guidance + NPC narration）→ 一条、roles 全保留、via 全保留
    shared = inline[SOURCE_BLOCK_PREFIX + "quest_terms"]
    assert shared["roles"] == ["gm_guidance", "narration"]
    assert shared["via"] == ["node:gate", "npc:mira"]
    assert shared["text"].startswith("护送委托")
    assert shared["evidence"][0]["page"] == 24
    # 非 focus 的 throne guidance 不串场
    assert SOURCE_BLOCK_PREFIX + "throne_guidance" not in inline
    resolution = {item["ref"] for item in projection["sources"]["resolution"]}
    assert resolution == {
        SOURCE_BLOCK_PREFIX + "gate_resolution", SOURCE_BLOCK_PREFIX + "throne_resolution",
    }
    references = {item["ref"]: item for item in projection["sources"]["references"]}
    section_ref = SOURCE_SECTION_PREFIX + "quest_start"
    assert references[section_ref]["usage_hint"] == "玩家追问委托背景时查阅"
    assert references[section_ref]["section_path"] == ["第一章", "任务开始"]
    assert references[section_ref]["via"] == ["node:gate"]
    resources = {item["ref"] for item in projection["present_resources"]}
    assert resources == {"npc:mira", "encounter_catalog:wolves"}
    assert projection["current_scene"]["id"] == "gate"


def test_explicit_focus_overrides_and_falls_back_when_invalid() -> None:
    record, entities, progress = _setup_graph_and_entities()
    graph = _validated(record)
    set_focused_node(progress, "gate")
    projection = project_scene_sources(graph, progress, entities)
    assert projection["focused_node_ids"] == ["gate"]
    # 焦点直接改指向已完成节点（不在 active）→ 静默失效回落权威位置
    progress["focused_node_id"] = "throne"
    progress["active_nodes"] = ["gate"]
    projection = project_scene_sources(graph, progress, entities)
    assert projection["focused_node_ids"] == ["gate"]


def test_no_scene_and_no_explicit_focus_gives_empty_scene_local_view() -> None:
    record = _adventure(nodes=[
        _node("task", "objective", chapter_id="ch1",
              source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"},
                           {"ref": SOURCE_BLOCK_PREFIX + "quest_resolution", "role": "resolution"}]),
    ], start_node_ids=["task"])
    progress = new_progress(_validated(record))
    entities = _entities(_section(), _block(),
                         _block("quest_resolution", name="收束", text="完成。"))
    projection = project_scene_sources(_validated(record), progress, entities)
    # focus 无法确定（无场景节点）→ 空集：不猜测、无场景本地 guidance
    assert projection["focused_node_ids"] == []
    assert projection["current_scene"] is None
    assert projection["sources"]["inline"] == []
    # 但 resolution 覆盖全部合法 active，完成评估不漏
    assert {item["ref"] for item in projection["sources"]["resolution"]} == {
        SOURCE_BLOCK_PREFIX + "quest_resolution",
    }


def progress_or_default(record: dict) -> dict:
    return new_progress(_validated(record))


def test_section_reference_never_inlines_prose() -> None:
    record = _adventure(nodes=[_node(
        "gate", "scene", chapter_id="ch1",
        source_refs=[{"ref": SOURCE_SECTION_PREFIX + "quest_start", "role": "gm_guidance"}],
    )])
    entities = _entities(_section(), _block())
    projection = project_scene_sources(_validated(record), progress_or_default(record), entities)
    assert projection["sources"]["inline"] == []
    references = {item["ref"] for item in projection["sources"]["references"]}
    assert SOURCE_SECTION_PREFIX + "quest_start" in references


def test_same_id_source_kinds_keep_direct_and_see_also_targets() -> None:
    shared_block = _block("quest_start", name="同名正文块")
    linked = _block(
        "quest_terms",
        see_also_refs=[SOURCE_SECTION_PREFIX + "quest_start", SOURCE_BLOCK_PREFIX + "quest_start"],
    )
    record = _adventure(nodes=[_node(
        "gate", "scene", chapter_id="ch1",
        source_refs=[
            {"ref": SOURCE_SECTION_PREFIX + "quest_start", "role": "gm_guidance"},
            {"ref": SOURCE_BLOCK_PREFIX + "quest_start", "role": "gm_guidance"},
            {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"},
        ],
    )])
    entities = _entities(_section(), shared_block, linked)
    projection = project_scene_sources(_validated(record), progress_or_default(record), entities)

    inline = {item["ref"]: item for item in projection["sources"]["inline"]}
    assert inline[SOURCE_BLOCK_PREFIX + "quest_start"]["text"] == shared_block["text"]
    references = {item["ref"]: item for item in projection["sources"]["references"]}
    section = references[SOURCE_SECTION_PREFIX + "quest_start"]
    assert section["title"] == "任务开始"
    assert section["via"] == ["node:gate", SOURCE_BLOCK_PREFIX + "quest_terms"]
    block = references[SOURCE_BLOCK_PREFIX + "quest_start"]
    assert block["title"] == "同名正文块"
    assert block["via"] == [SOURCE_BLOCK_PREFIX + "quest_terms"]


def test_see_also_builds_one_hop_index_without_recursion() -> None:
    block = _block(see_also_refs=[SOURCE_SECTION_PREFIX + "background"])
    deeper = _block("deeper", see_also_refs=[SOURCE_SECTION_PREFIX + "quest_start"])
    record = _adventure(nodes=[_node(
        "gate", "scene", chapter_id="ch1",
        source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"}],
    )])
    entities = _entities(
        _section(), _section("background", title="背景制度", order=2), block, deeper,
    )
    projection = project_scene_sources(_validated(record), progress_or_default(record), entities)
    references = {item["ref"]: item for item in projection["sources"]["references"]}
    assert references[SOURCE_SECTION_PREFIX + "background"]["via"] == [
        SOURCE_BLOCK_PREFIX + "quest_terms",
    ]
    assert references[SOURCE_SECTION_PREFIX + "background"]["section_path"] == ["背景制度"]
    # 目标自己的 see_also 不带入下一层（一跳）
    assert references.get(SOURCE_SECTION_PREFIX + "quest_start") is None \
        or SOURCE_BLOCK_PREFIX + "deeper" not in references.get(
            SOURCE_SECTION_PREFIX + "quest_start", {},
        ).get("via", [])


def test_conditions_excluded_passed_and_unevaluable() -> None:
    gate = _node("gate", "scene", chapter_id="ch1",
                 source_refs=[
                     {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance",
                      "conditions": [{"type": "world.fact_equals",
                                      "key": "quest.accepted", "value": True}]},
                     {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution", "role": "resolution",
                      "conditions": [{"type": "world.fact_equals",
                                      "key": "quest.denied", "value": True}]},
                 ])
    record = _adventure(nodes=[gate])
    graph = _validated(record)
    entities = _entities(_section(), _block(),
                         _block("gate_resolution", name="收束", text="x"))
    calls: list[list] = []

    def evaluator(conditions: list) -> bool:
        calls.append(conditions)
        return conditions[0]["key"] == "quest.accepted"

    projection = project_scene_sources(graph, progress_or_default(record), entities,
                                       gate_evaluator=evaluator)
    assert {item["ref"] for item in projection["sources"]["inline"]} == {
        SOURCE_BLOCK_PREFIX + "quest_terms",
    }
    assert projection["sources"]["resolution"] == []  # 条件未满足被排除
    assert projection["applicability"]["excluded_by_run_state"] == [
        {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution", "role": "resolution", "via": "node:gate"},
    ]
    assert projection["applicability"]["unresolved_conditions"] == []

    # 无 evaluator 不等于条件满足：自动 inline/resolution 均为空，只保留 GM 查阅入口。
    projection = project_scene_sources(graph, progress_or_default(record), entities)
    assert projection["sources"]["inline"] == []
    assert projection["sources"]["resolution"] == []
    assert {item["ref"] for item in projection["sources"]["references"]} == {
        SOURCE_BLOCK_PREFIX + "quest_terms", SOURCE_BLOCK_PREFIX + "gate_resolution",
    }
    assert projection["applicability"]["excluded_by_run_state"] == []
    assert projection["applicability"]["unresolved_conditions"] == [
        {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance",
         "via": "node:gate", "reason": "evaluator_unavailable"},
        {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution", "role": "resolution",
         "via": "node:gate", "reason": "evaluator_unavailable"},
    ]

    def broken(conditions: list) -> bool:
        raise RuntimeError("state unavailable")

    # 求值器异常同样不得自动带入正文或作出肯定完成判断；异常文本不外泄。
    projection = project_scene_sources(graph, progress_or_default(record), entities,
                                       gate_evaluator=broken)
    assert projection["sources"]["inline"] == []
    assert projection["sources"]["resolution"] == []
    assert projection["applicability"]["unresolved_conditions"] == [
        {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance",
         "via": "node:gate", "reason": "evaluation_failed"},
        {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution", "role": "resolution",
         "via": "node:gate", "reason": "evaluation_failed"},
    ]
    assert "state unavailable" not in str(projection)


def test_projection_is_deterministic_for_same_run_state() -> None:
    record, entities, progress = _setup_graph_and_entities()
    graph = _validated(record)
    first = project_scene_sources(graph, progress, entities)
    second = project_scene_sources(graph, progress, entities)
    assert first == second


# ---- bundle 集成 -----------------------------------------------------------------


def _write_v2_package(tmp_path: Path, *, extra_entity: dict | None) -> Path:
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
        "nodes": [_node("gate", "scene", source_refs=[
            {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"},
        ])],
        "objectives": [],
        "milestones": [],
        "start_node_ids": ["gate"],
    })
    adventure_path.write_text(json.dumps(adventure), encoding="utf-8")
    content = package / "content"
    (content / "source_sections").mkdir(exist_ok=True)
    (content / "source_blocks").mkdir(exist_ok=True)
    (content / "source_sections" / "quest_start.json").write_text(
        json.dumps(_section(), ensure_ascii=False), encoding="utf-8")
    (content / "source_blocks" / "quest_terms.json").write_text(
        json.dumps(_block(), ensure_ascii=False), encoding="utf-8")
    npc = _resource("npc", "guide", name="向导", description="",
                    source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "narration"}])
    target = npc if extra_entity is None else extra_entity
    (content / "npcs" / "guide.json").write_text(
        json.dumps(target, ensure_ascii=False), encoding="utf-8")
    return package


def test_bundle_loads_resource_source_refs(tmp_path: Path) -> None:
    _write_v2_package(tmp_path, extra_entity=None)
    bundle = AdventureBundleLoader(tmp_path).load("v2-quest", "zh-CN")
    assert bundle.get("npc", "guide")[SOURCE_REFS_FIELD] is not None


def test_bundle_rejects_consumerless_resource_refs(tmp_path: Path) -> None:
    handout = _resource("handout", "letter", name="信", description="",
                        source_refs=[{"ref": SOURCE_BLOCK_PREFIX + "quest_terms",
                                      "role": "reference", "usage_hint": "x"}])
    _write_v2_package(tmp_path, extra_entity=handout)
    with pytest.raises(AdventureBundleError, match="no projection consumer"):
        AdventureBundleLoader(tmp_path).load("v2-quest", "zh-CN")


# ---- 公共依赖守卫 -----------------------------------------------------------------


def test_scene_projection_module_has_no_ruleset_imports() -> None:
    module_path = Path(__file__).parents[1] / "src" / "adventures" / "scene_projection.py"
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert sorted(name for name in imported if name.startswith("src.rulesets")) == []


# ---- R1-3：activation/presentation 状态机 -----------------------------------------


def test_activation_lifecycle_seed_mark_and_reactivate() -> None:
    progress = new_progress(_adventure())
    record = activation_record(progress, "gate")
    assert record == {"seq": 1, "presented": False}  # 入场即种子化
    assert activation_record(progress, "throne") is None  # 未激活无记录
    presented = mark_narration_presented(progress, "gate")
    assert presented["presented"] is True and presented["seq"] == 1
    mark_narration_presented(progress, "gate")  # 幂等
    assert activation_record(progress, "gate")["seq"] == 1
    reopened = begin_activation(progress, "gate")  # 合法重激活
    assert reopened == {"seq": 2, "presented": False}
    assert validate_narration_activations(progress) is None
    with pytest.raises(ProgressError, match="invalid"):
        validate_narration_activations({NARRATION_ACTIVATIONS_KEY: {"gate": {"seq": 0, "presented": False}}})
    with pytest.raises(ProgressError, match="invalid"):
        validate_narration_activations({NARRATION_ACTIVATIONS_KEY: {"gate": {"seq": 1, "presented": "yes"}}})
    # 旧存档无该键 → 合法（兜底在 ensure）
    assert validate_narration_activations({}) is None


def test_legacy_active_node_without_record_gets_conservative_fallback() -> None:
    record, entities, progress = _setup_graph_and_entities()
    del progress[NARRATION_ACTIVATIONS_KEY]  # 旧存档：无 activation 记录
    projection = project_scene_sources(_validated(record), progress, entities)
    inline = {item["ref"] for item in projection["sources"]["inline"]}
    # 保守方向：入场 narration 照常呈现，不静默吞掉
    assert SOURCE_BLOCK_PREFIX + "quest_terms" in inline
    mark_narration_presented(progress, "gate")  # 兜底建 seq1 并确认
    assert activation_record(progress, "gate") == {"seq": 1, "presented": True}


def test_complete_node_seeds_activation_for_new_targets() -> None:
    record, entities, progress = _setup_graph_and_entities()
    graph = _validated(record)
    complete_node(progress, graph, "gate")
    assert activation_record(progress, "gate")["seq"] == 1  # 已完成节点的记录保留
    assert activation_record(progress, "throne") == {"seq": 1, "presented": False}


def test_projection_skips_presented_narration_but_keeps_guidance() -> None:
    gate = _node("gate", "scene", chapter_id="ch1", source_refs=[
        {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "narration"},
        {"ref": SOURCE_BLOCK_PREFIX + "gate_guidance", "role": "gm_guidance"},
    ])
    record = _adventure(nodes=[gate])
    graph = _validated(record)
    entities = _entities(
        _section(), _block(),
        _block("gate_guidance", name="城门指示", text="守卫要求通行证。"),
    )
    progress = new_progress(graph)
    projection = project_scene_sources(graph, progress, entities)
    assert {item["ref"] for item in projection["sources"]["inline"]} == {
        SOURCE_BLOCK_PREFIX + "quest_terms", SOURCE_BLOCK_PREFIX + "gate_guidance",
    }
    assert projection["applicability"]["presented_narration"] == []
    mark_narration_presented(progress, "gate")
    projection = project_scene_sources(graph, progress, entities)
    # 已呈现 narration 不逐轮重复；gm_guidance 是 focus 持续指示不受影响
    assert {item["ref"] for item in projection["sources"]["inline"]} == {
        SOURCE_BLOCK_PREFIX + "gate_guidance",
    }
    assert projection["applicability"]["presented_narration"] == [
        {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "narration", "via": "node:gate"},
    ]
    begin_activation(progress, "gate")  # 合法重激活 → 再次呈现
    projection = project_scene_sources(graph, progress, entities)
    assert SOURCE_BLOCK_PREFIX + "quest_terms" in {
        item["ref"] for item in projection["sources"]["inline"]
    }
    assert projection["applicability"]["presented_narration"] == []


# ---- R1-3：组合预算 fail closed ----------------------------------------------------


def test_budget_inline_block_length_fails_closed_without_truncation() -> None:
    gate = _node("gate", "scene", chapter_id="ch1", source_refs=[
        {"ref": SOURCE_BLOCK_PREFIX + "quest_terms", "role": "gm_guidance"},
    ])
    record = _adventure(nodes=[gate])
    graph = _validated(record)
    entities = _entities(_section(), _block(text="长" * (MAX_INLINE_BLOCK_CHARS + 1)))
    with pytest.raises(SceneProjectionBudgetError, match=f"budget: {MAX_INLINE_BLOCK_CHARS}"):
        project_scene_sources(graph, new_progress(graph), entities)
    # 恰好在预算内 → 通过
    entities = _entities(_section(), _block(text="长" * MAX_INLINE_BLOCK_CHARS))
    projection = project_scene_sources(graph, new_progress(graph), entities)
    assert len(projection["sources"]["inline"]) == 1


def test_budget_inline_blocks_per_focus_fails_closed() -> None:
    refs = [{"ref": SOURCE_BLOCK_PREFIX + f"blk_{index}", "role": "gm_guidance"}
            for index in range(4)]
    gate = _node("gate", "scene", chapter_id="ch1", source_refs=refs)
    record = _adventure(nodes=[gate])
    graph = _validated(record)
    entities = _entities(
        _section(),
        *[_block(f"blk_{index}", name=f"块{index}", text="x") for index in range(4)],
    )
    with pytest.raises(SceneProjectionBudgetError, match="inline blocks"):
        project_scene_sources(graph, new_progress(graph), entities)
    # 恰好 3 块 → 通过
    gate["source_refs"] = refs[:3]
    graph = _validated(record)
    entities = _entities(
        _section(),
        *[_block(f"blk_{index}", name=f"块{index}", text="x") for index in range(3)],
    )
    projection = project_scene_sources(graph, new_progress(graph), entities)
    assert len(projection["sources"]["inline"]) == 3


def test_budget_resolution_blocks_per_node_fails_closed() -> None:
    gate = _node("gate", "scene", chapter_id="ch1", source_refs=[
        {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution_a", "role": "resolution"},
        {"ref": SOURCE_BLOCK_PREFIX + "gate_resolution_b", "role": "resolution"},
    ])
    record = _adventure(nodes=[gate])
    graph = _validated(record)
    entities = _entities(
        _section(), _block(),
        _block("gate_resolution_a", name="收束甲", text="x"),
        _block("gate_resolution_b", name="收束乙", text="x"),
    )
    with pytest.raises(SceneProjectionBudgetError, match="resolution blocks"):
        project_scene_sources(graph, new_progress(graph), entities)
    # 条件未满足的 resolution 被排除，不计入预算
    gate["source_refs"][1]["conditions"] = [
        {"type": "world.fact_equals", "key": "road.blocked", "value": True},
    ]
    graph = _validated(record)

    def evaluator(conditions: list) -> bool:
        return conditions[0]["key"] != "road.blocked"

    projection = project_scene_sources(
        graph, new_progress(graph), entities, gate_evaluator=evaluator,
    )
    assert {item["ref"] for item in projection["sources"]["resolution"]} == {
        SOURCE_BLOCK_PREFIX + "gate_resolution_a",
    }
