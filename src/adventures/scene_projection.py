"""SceneProjection: per-round projection of the objective source library (R1-2).

主计划 ADVENTURE_MODULE_COMPLETION_PLAN §4：客观事实层投影由服务端每轮计算的
``SceneProjection.sources`` 承载。本模块根据当前进度、焦点、资源和本局状态
计算**适用的场面**；不持久化（每轮重算避免过期），不推进节点，不写任何状态。

- **active ≠ focused**：active 是开放可参与的节点集合（允许并行）；focused
  是当前实际主持的场面。focus 生产者（R1 已裁决）：GM 显式选择
  （``progress["focused_node_id"]``，优先）回落权威位置状态（active 中的
  scene 节点）；focus 无法确定时保留空集——不按最近 active、玩家措辞或
  模型猜测。
- **role 路由**（§4.3）：focus 节点/资源的 ``narration``/``gm_guidance`` 进
  inline（场景本地正文与持续指示）；全部合法 active 的 ``resolution`` 进
  resolution（完成评估覆盖所有仍可完成的节点，不漏）；focus 的
  ``reference`` 进 references（只给索引与 GM-only 使用提示）。
  ``source_section`` 引用无正文可内联，无论 role 一律落 references
  （运行时不递归整章——自动内联章节是 build 期职责）。
- **去重**（§4.3 #6）：按 ref 聚合，正文只保留一份，但保留全部 role、via、
  条件与证据；不取"最强 role"。
- **条件三态**（R1-3 审核修复）：明确不满足则排除；满足则正常路由；无求值器
  或求值异常不等于满足，不自动内联、不参与肯定完成判断，只保留受控 reference
  并在 ``applicability.unresolved_conditions`` 留痕（区分 unavailable/failed）。
- **activation 过滤**（R1-3）：narration 属于节点入场 activation——本
  activation 已呈现（``progress["narration_activations"]`` 中 ``presented``）
  则不再逐轮 inline，留痕于 ``applicability.presented_narration``；合法重
  激活（seq 递增、presented 复位）可再次呈现。gm_guidance 是 focus 持续
  指示，不受呈现状态影响。
- **组合预算**（R1 已裁决初值）：单块 ≤1200 字符、单 focus 内联 ≤3 块、
  并行 resolution 每节点 ≤1 块；超窗抛
  :class:`SceneProjectionBudgetError`——fail closed，暂停本轮，不静默截
  断、不带病生成、不调用模型。
- **see_also 一跳**：inline 块的 ``see_also_refs`` 生成目标标题/章节路径/
  via 索引，不递归带入目标自己的引用。
- **确定性**（§4.3 #8）：focus 节点顺序（active_nodes 列表顺序）→ 节点内
  ref 声明顺序 → 资源（scene_ref → npc_refs → encounter_ref）顺序；同一
  运行状态产出可重复的投影，不依赖哈希集合迭代顺序。

**玩家安全**：本模块输出只面向服务端 GM 消费（AI GM 计划裁剪 TurnContextPlan
与人类 GM 工作台）；玩家 API 不得携带本投影的任何字段——源文正文、章节路径、
内部 ref 与使用提示对玩家全部剥离（剥离断言在 R1-3 玩家 API 测试锁定）。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.adventures.progress import activation_record
from src.adventures.source_blocks import SOURCE_REFS_FIELD

GateEvaluator = Callable[[list[dict[str, Any]],], bool]

_MAX_RESOURCE_NAME_CHARS = 160
_MAX_RESOURCE_DESC_CHARS = 300
_RESOURCE_REF_FIELDS = ("scene_ref", "encounter_ref")

# 组合预算（R1 已裁决初值；真实包校准后可按同一裁决口径微调）：fail closed，
# 超窗明确报错暂停本轮，不静默截断、不带病生成。
MAX_INLINE_BLOCK_CHARS = 1200
MAX_INLINE_BLOCKS_PER_FOCUS = 3
MAX_RESOLUTION_BLOCKS_PER_NODE = 1


class SceneProjectionBudgetError(ValueError):
    """The composed scene exceeds a frozen budget: pause the round, fail closed."""


def _ids(value: Any) -> list[str]:
    """Active-node order as authored, keeping duplicates out without reordering."""

    if not isinstance(value, list):
        return []
    out: list[str] = []
    for item in value:
        node_id = str(item or "")
        if node_id and node_id not in out:
            out.append(node_id)
    return out


def _resolve_focused_nodes(
    active_node_ids: list[str], nodes: dict[str, dict[str, Any]], progress: dict[str, Any],
) -> list[str]:
    """GM 显式选择优先；否则权威位置状态（active 的 scene 节点）；否则空。"""

    explicit = progress.get("focused_node_id") if isinstance(progress, dict) else None
    explicit = str(explicit or "")
    if explicit and explicit in nodes and explicit in active_node_ids:
        return [explicit]
    return [
        node_id for node_id in active_node_ids
        if nodes.get(node_id, {}).get("type") == "scene"
    ]


def _node_resources(
    node: dict[str, Any], entities: dict[str, dict[str, dict[str, Any]]],
) -> list[tuple[str, str, dict[str, Any]]]:
    """Deterministic (kind, ref, entity) tuples for one node's resources."""

    out: list[tuple[str, str, dict[str, Any]]] = []
    seen: set[str] = set()
    for field in _RESOURCE_REF_FIELDS:
        ref = str(node.get(field) or "")
        kind, _, entity_id = ref.partition(":")
        entity = (entities.get(kind) or {}).get(entity_id) if ref else None
        if isinstance(entity, dict) and ref not in seen:
            seen.add(ref)
            out.append((kind, ref, entity))
    for npc_ref in node.get("npc_refs") or []:
        ref = str(npc_ref or "")
        kind, _, entity_id = ref.partition(":")
        entity = (entities.get(kind) or {}).get(entity_id) if ref else None
        if isinstance(entity, dict) and ref not in seen:
            seen.add(ref)
            out.append((kind, ref, entity))
    return out


def _section_path(
    section_ref: str, sections: dict[str, dict[str, Any]],
) -> list[str]:
    """Root-to-leaf chapter titles for one ``source_section:<id>`` ref."""

    identity = str(section_ref).partition(":")[2]
    titles: list[str] = []
    current: dict[str, Any] | None = sections.get(identity)
    walked = 0
    while current is not None and walked < 16:
        titles.append(str(current.get("title") or ""))
        parent_ref = str(current.get("parent_ref") or "")
        current = sections.get(parent_ref.partition(":")[2]) if parent_ref else None
        walked += 1
    titles.reverse()
    return titles


def _merge_conditions(existing: list[Any], incoming: list[Any]) -> list[Any]:
    merged = [item for item in existing]
    for item in incoming:
        if item not in merged:
            merged.append(item)
    return merged


def _add_inline(
    inline: dict[str, dict[str, Any]], block: dict[str, Any], ref: str,
    role: str, via: str, conditions: list[Any],
) -> None:
    entry = inline.get(ref)
    if entry is None:
        inline[ref] = {
            "ref": ref,
            "text": str(block.get("text") or ""),
            "roles": [role],
            "via": [via],
            "conditions": list(conditions),
            "evidence": [dict(item) for item in block.get("evidence") or []],
            "see_also": [str(item) for item in block.get("see_also_refs") or []],
        }
        return
    if role not in entry["roles"]:
        entry["roles"].append(role)
    if via not in entry["via"]:
        entry["via"].append(via)
    entry["conditions"] = _merge_conditions(entry["conditions"], conditions)


def _add_resolution(
    resolution: dict[str, dict[str, Any]], block: dict[str, Any], ref: str, via: str,
) -> None:
    entry = resolution.get(ref)
    if entry is None:
        resolution[ref] = {
            "ref": ref,
            "text": str(block.get("text") or ""),
            "via": [via],
        }
        return
    if via not in entry["via"]:
        entry["via"].append(via)


def _add_reference(
    references: dict[str, dict[str, Any]], ref: str, target: dict[str, Any],
    via: str, usage_hint: str | None, sections: dict[str, dict[str, Any]],
) -> None:
    is_section = ref.startswith("source_section:")
    entry = references.get(ref)
    if entry is None:
        entry = references[ref] = {
            "ref": ref,
            "title": str(target.get("title") or target.get("name") or ""),
            "section_path": _section_path(ref, sections) if is_section else [],
            "via": [],
            "usage_hint": usage_hint or None,
        }
    if via not in entry["via"]:
        entry["via"].append(via)
    if usage_hint and not entry["usage_hint"]:
        entry["usage_hint"] = usage_hint


def _source_target(
    ref: str, blocks: dict[str, dict[str, Any]], sections: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve the typed ref in its own namespace; IDs may overlap across kinds."""

    kind, _, identity = ref.partition(":")
    if kind == "source_block":
        return blocks.get(identity)
    if kind == "source_section":
        return sections.get(identity)
    return None


def _route_entry(
    entry: dict[str, Any], via: str, blocks: dict[str, dict[str, Any]],
    sections: dict[str, dict[str, Any]], gate_evaluator: GateEvaluator | None,
    inline: dict[str, dict[str, Any]], resolution: dict[str, dict[str, Any]],
    references: dict[str, dict[str, Any]], excluded: list[dict[str, Any]],
    unresolved: list[dict[str, Any]],
    *,
    suppress_narration: bool = False,
    presented_narration: list[dict[str, Any]] | None = None,
) -> bool:
    """Route one cleaned ``source_refs`` entry to its role buckets (§4.3).

    返回 True 表示该条目以 resolution role 落到了一个 block 目标上（供
    每节点 resolution 预算计数）；suppress_narration 为 True 时，已呈现
    activation 的 narration 不再 inline，但留痕于 ``presented_narration``。
    """

    ref = str(entry.get("ref") or "")
    role = str(entry.get("role") or "")
    conditions = list(entry.get("conditions") or [])
    if conditions:
        failure = ""
        if gate_evaluator is None:
            failure = "evaluator_unavailable"
        else:
            try:
                satisfied = bool(gate_evaluator(conditions))
            except Exception:
                failure = "evaluation_failed"
            else:
                if satisfied is False:
                    record = {"ref": ref, "role": role, "via": via}
                    if record not in excluded:  # focus 与 active 两轮遍历可能命中同一条目
                        excluded.append(record)
                    return False
        if failure:
            # 未知或求值异常不等于满足：正文不得自动内联，resolution 不得作出
            # 肯定完成判断；GM 只能沿受控索引查阅，并可审计失败原因。
            target = _source_target(ref, blocks, sections)
            if target is not None:
                _add_reference(references, ref, target, via, entry.get("usage_hint"), sections)
            record = {"ref": ref, "role": role, "via": via, "reason": failure}
            if record not in unresolved:
                unresolved.append(record)
            return False
    if role == "narration" and suppress_narration:
        # 入场 narration 已在本 activation 呈现：不逐轮重复；留痕可审计。
        record = {"ref": ref, "role": role, "via": via}
        if presented_narration is not None and record not in presented_narration:
            presented_narration.append(record)
        return False
    target = _source_target(ref, blocks, sections)
    if target is None:
        return False
    if target.get("kind") == "source_block" and role in ("narration", "gm_guidance", "resolution"):
        if role == "resolution":
            _add_resolution(resolution, target, ref, via)
            return True
        _add_inline(inline, target, ref, role, via, conditions)
        return False
    # source_section 引用（无正文可内联）与 reference role 一律只给索引。
    _add_reference(references, ref, target, via, entry.get("usage_hint"), sections)
    return False


def project_scene_sources(
    graph: dict[str, Any],
    progress: dict[str, Any],
    entities: dict[str, dict[str, dict[str, Any]]],
    *,
    gate_evaluator: GateEvaluator | None = None,
) -> dict[str, Any]:
    """Compute the per-round objective-facts projection for server-side GM views.

    ``graph`` 必须是已通过 ``validate_graph_v2`` 的 v2 图（source_refs 闭集
    已静态校验）；``entities`` 是已通过 bundle 校验的包实体（资源
    source_refs 与悬空引用已 fail closed）。同一运行状态产出确定、可重复
    的投影。
    """

    nodes = {node["id"]: node for node in graph.get("nodes", [])}
    active_node_ids = [node_id for node_id in _ids(progress.get("active_nodes")) if node_id in nodes]
    focused_node_ids = _resolve_focused_nodes(active_node_ids, nodes, progress)
    blocks = entities.get("source_block", {})
    sections = entities.get("source_section", {})

    inline: dict[str, dict[str, Any]] = {}
    resolution: dict[str, dict[str, Any]] = {}
    references: dict[str, dict[str, Any]] = {}
    excluded: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    presented_narration: list[dict[str, Any]] = []
    resources: list[dict[str, Any]] = []
    present_refs: list[str] = []

    # 1) focus 节点与在场资源：场景本地 narration/guidance 与 reference。
    #    narration 属于入场 activation（R1-3）：本 activation 已呈现则不再
    #    逐轮 inline（gm_guidance 是 focus 持续指示，不受呈现状态影响）。
    for node_id in focused_node_ids:
        node = nodes[node_id]
        record = activation_record(progress, node_id)
        suppress = bool(record and record.get("presented"))
        for index, entry in enumerate(node.get(SOURCE_REFS_FIELD) or []):
            _route_entry(
                entry, f"node:{node_id}", blocks, sections, gate_evaluator,
                inline, resolution, references, excluded, unresolved,
                suppress_narration=suppress,
                presented_narration=presented_narration,
            )
        for kind, ref, entity in _node_resources(node, entities):
            if ref in present_refs:
                continue
            present_refs.append(ref)
            resources.append({
                "ref": ref,
                "kind": kind,
                "id": ref.partition(":")[2],
                "name": str(entity.get("name") or ref.partition(":")[2])[:_MAX_RESOURCE_NAME_CHARS],
                "description": str(
                    entity.get("description") or entity.get("summary") or ""
                )[:_MAX_RESOURCE_DESC_CHARS],
            })
            for index, entry in enumerate(entity.get(SOURCE_REFS_FIELD) or []):
                _route_entry(
                    entry, ref, blocks, sections, gate_evaluator,
                    inline, resolution, references, excluded, unresolved,
                )

    # 2) 全部合法 active（含非焦点）的 resolution：完成评估不漏。
    #    预算（R1 已裁决）：每节点 resolution 块 ≤1，超窗 fail closed。
    for node_id in active_node_ids:
        node = nodes[node_id]
        node_resolution_refs: list[str] = []
        for entry in node.get(SOURCE_REFS_FIELD) or []:
            if str(entry.get("role") or "") == "resolution":
                if _route_entry(
                    entry, f"node:{node_id}", blocks, sections, gate_evaluator,
                    inline, resolution, references, excluded, unresolved,
                ):
                    node_resolution_refs.append(str(entry.get("ref") or ""))
        for _, ref, entity in _node_resources(node, entities):
            for entry in entity.get(SOURCE_REFS_FIELD) or []:
                if str(entry.get("role") or "") == "resolution":
                    if _route_entry(
                        entry, ref, blocks, sections, gate_evaluator,
                        inline, resolution, references, excluded, unresolved,
                    ):
                        node_resolution_refs.append(str(entry.get("ref") or ""))
        distinct = sorted(set(node_resolution_refs))
        if len(distinct) > MAX_RESOLUTION_BLOCKS_PER_NODE:
            raise SceneProjectionBudgetError(
                f"node {node_id!r} declares {len(distinct)} resolution blocks"
                f" (budget: {MAX_RESOLUTION_BLOCKS_PER_NODE}): {distinct}"
            )

    # 3) inline 块的 see_also 一跳索引：目标标题/路径/via=来源块，不递归。
    for ref, entry in inline.items():
        for see_also_ref in entry["see_also"]:
            target = _source_target(see_also_ref, blocks, sections)
            if target is None:
                continue  # bundle 层已 fail closed；运行期防御跳过
            _add_reference(references, see_also_ref, target, ref, None, sections)

    focused_scene = nodes.get(focused_node_ids[0]) if focused_node_ids else None
    current_scene: dict[str, Any] | None = None
    if focused_scene is not None:
        current_scene = {
            "id": focused_scene["id"],
            "name": str(focused_scene.get("name") or ""),
            "description": str(focused_scene.get("description") or ""),
        }

    # 组合预算 fail closed（R1 已裁决）：单块正文 ≤1200 字符；单 focus 内联
    # ≤3 块。超窗明确报错暂停本轮——不静默截断、不降级带病生成。
    for ref, entry in inline.items():
        if len(entry["text"]) > MAX_INLINE_BLOCK_CHARS:
            raise SceneProjectionBudgetError(
                f"inline block {ref!r} is {len(entry['text'])} characters"
                f" (budget: {MAX_INLINE_BLOCK_CHARS})"
            )
    focus_budget = MAX_INLINE_BLOCKS_PER_FOCUS * max(1, len(focused_node_ids))
    if len(inline) > focus_budget:
        raise SceneProjectionBudgetError(
            f"focus composes {len(inline)} inline blocks"
            f" (budget: {focus_budget} = {MAX_INLINE_BLOCKS_PER_FOCUS} per focus"
            f" x {max(1, len(focused_node_ids))} focus nodes)"
        )

    return {
        "active_node_ids": list(active_node_ids),
        "focused_node_ids": list(focused_node_ids),
        "current_scene": current_scene,
        "present_resources": resources,
        "sources": {
            "inline": list(inline.values()),
            "resolution": list(resolution.values()),
            "references": list(references.values()),
        },
        "applicability": {
            "excluded_by_run_state": excluded,
            "unresolved_conditions": unresolved,
            "presented_narration": presented_narration,
        },
    }


__all__ = [
    "MAX_INLINE_BLOCKS_PER_FOCUS",
    "MAX_INLINE_BLOCK_CHARS",
    "MAX_RESOLUTION_BLOCKS_PER_NODE",
    "SceneProjectionBudgetError",
    "project_scene_sources",
]
