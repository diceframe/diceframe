"""SceneProjection: per-round projection of the objective source library (R1-2/R1-3/R1-5).

主计划 ADVENTURE_MODULE_COMPLETION_PLAN §3.5/§4：客观事实层投影由服务端每轮计算的
``SceneProjection.sources`` 承载。本模块根据当前进度、场景锚点、在场资源与本局
状态计算**适用的场面**；不持久化（每轮重算避免过期），不推进节点，不写任何状态。

- **基础场面与剧情覆盖分离**（R1-5）：基础场景锚点按以下优先级确定：
  1. ``progress["scene_anchor_ref"]``（GM 显式场景选择，服务端命令写入）；
  2. 合法显式 ``progress["focused_node_id"]``（active 且节点声明了 ``scene_ref``）
     指向的场景；
  3. 调用方注入的服务端权威队伍位置 ``position_scene_ref``（不猜测）；
  4. 以上都无 → ``scene_status = "unresolved"``、``current_scene = None``，不沿用
     失效或指向别处的旧剧情焦点。
  基础场景实体决定 ``current_scene`` 与基础在场资源（场景自身及其 ``npc_refs``）；
  focus 节点的 ``encounter_ref``/``npc_refs`` 作为该覆盖的在场资源追加。基础层与
  覆盖层各自资源的 ``source_refs`` 都进入投影。
- **剧情覆盖**：active 节点仅在与锚点场景匹配（``scene_ref`` 等于锚点）时成为
  覆盖候选。显式 focus 兼容则优先；否则候选恰一个自动覆盖、零个为自由场景、
  多个候选不自动合并（保留 ``plot_candidate_node_ids`` 供 GM 选择）。取消
  “所有 active scene 节点都成为 focus”的旧回落。GM 显式场景锚点与合法显式
  focus 指向不同场景 → 记录 ``scene_anchor_conflict``，保留基础场面并暂停剧情覆盖。
- **role 路由**（§4.3）：基础场景/在场资源与 focus 节点的 ``narration`` /
  ``gm_guidance`` 进 inline，``resolution`` 进 resolution，``reference`` 进
  references（只给索引与 GM-only 使用提示）；全部合法 active 节点的
  ``resolution`` 始终进入 resolution（完成评估不漏，含非焦点 active）。
  ``source_section`` 引用无正文可内联，无论 role 一律落 references。
- **去重**（§4.3 #7）：按 ref 聚合，正文只保留一份，但保留全部 role、via、
  条件与证据；不取"最强 role"。
- **条件四态**（R1-3）：明确不满足则排除；满足则正常路由；无求值器或求值异常
  不等于满足，不自动内联、不参与肯定完成判断，只保留受控 reference 并在
  ``applicability.unresolved_conditions`` 留痕（区分 unavailable/failed）。
- **activation 过滤**（R1-3）：narration 属于节点入场 activation——本 activation
  已呈现（``progress["narration_activations"]`` 中 ``presented``）则不再逐轮
  inline，留痕于 ``applicability.presented_narration``；重新匹配覆盖不等于重激活
  （本模块只读，不递增 seq）；合法重激活（seq 递增、presented 复位）可再次呈现。
- **组合预算**（R1 已裁决初值）：单块 ≤1200 字符、单场景（基础层 + 覆盖层）内联
  合计 ≤3 块、并行 resolution 每节点 ≤1 块；超窗抛
  :class:`SceneProjectionBudgetError`——fail closed，暂停本轮，不静默截断、
  不带病生成、不调用模型。基础层不能绕过预算。
- **see_also 一跳**：inline 块的 ``see_also_refs`` 生成目标标题/章节路径/
  via 索引，不递归带入目标自己的引用。
- **确定性**（§4.3 #8）：锚点场景实体 → 其 npc_refs → focus 节点 encounter_ref →
  focus 节点 npc_refs → focus 节点 ref 声明顺序 → 活跃节点 resolution 顺序 →
  see-also 顺序；同一运行状态产出可重复的投影，不依赖哈希集合迭代顺序。

**玩家安全**：本模块输出只面向服务端 GM 消费（AI GM 计划裁剪 TurnContextPlan
与人类 GM 工作台）；玩家 API 不得携带本投影的任何字段——源文正文、章节路径、
内部 ref 与使用提示对玩家全部剥离。
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from src.adventures.progress import activation_record, scene_anchor_ref
from src.adventures.source_blocks import SOURCE_REFS_FIELD

GateEvaluator = Callable[[list[dict[str, Any]],], bool]

_MAX_RESOURCE_NAME_CHARS = 160
_MAX_RESOURCE_DESC_CHARS = 300
_RESOURCE_REF_FIELDS = ("scene_ref", "encounter_ref")
_RESOURCE_SOURCE_KINDS = ("scene", "npc", "encounter_catalog")
_SCENE_REF_RE = re.compile(r"^scene:[a-z0-9][a-z0-9_.-]*$")

# 组合预算（R1 已裁决初值；真实包校准后可按同一裁决口径微调）：fail closed，
# 超窗明确报错暂停本轮，不静默截断、不带病生成。
MAX_INLINE_BLOCK_CHARS = 1200
MAX_INLINE_BLOCKS_PER_FOCUS = 3
MAX_RESOLUTION_BLOCKS_PER_NODE = 1


class SceneProjectionBudgetError(ValueError):
    """The composed scene exceeds a frozen budget: pause the round, fail closed."""


class SceneProjectionStateError(ValueError):
    """Saved scene state or an explicit anchor cannot be resolved: fail closed."""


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


def _scene_identity(ref: str) -> str:
    return str(ref or "").partition(":")[2]


def _position_scene_ref(
    raw: Any, scenes: dict[str, dict[str, Any]],
) -> str:
    """Normalize an injected authoritative position; unknown package scene = none."""

    if raw is None or raw == "":
        return ""
    if not isinstance(raw, str) or not _SCENE_REF_RE.fullmatch(raw):
        raise SceneProjectionStateError(f"position scene ref is invalid: {raw!r}")
    return raw if _scene_identity(raw) in scenes else ""


def _resolve_scene_overlay(
    active_node_ids: list[str],
    nodes: dict[str, dict[str, Any]],
    progress: dict[str, Any],
    entities: dict[str, dict[str, dict[str, Any]]],
    position_scene_ref: str | None,
) -> tuple[str, str, list[str], list[str], dict[str, Any] | None]:
    """Resolve base scene anchor, plot overlay, candidates and conflict (§3.5/§4.3).

    Returns ``(anchor_ref, resolution_source, focused_node_ids,
    candidate_node_ids, conflict)``.
    """

    scenes = entities.get("scene", {})
    explicit_scene = scene_anchor_ref(progress)
    raw_focus = progress.get("focused_node_id") if isinstance(progress, dict) else None
    explicit_focus = str(raw_focus or "")
    if explicit_focus not in nodes or explicit_focus not in active_node_ids:
        explicit_focus = ""
    focus_scene_ref = ""
    if explicit_focus:
        focus_scene_ref = str(nodes[explicit_focus].get("scene_ref") or "")

    anchor_ref = ""
    resolution_source = ""
    if explicit_scene:
        if _scene_identity(explicit_scene) not in scenes:
            raise SceneProjectionStateError(
                f"explicit scene anchor is missing from bundle: {explicit_scene!r}"
            )
        anchor_ref, resolution_source = explicit_scene, "gm_scene_choice"
    elif (
        explicit_focus
        and focus_scene_ref
        and _SCENE_REF_RE.fullmatch(focus_scene_ref)
        and _scene_identity(focus_scene_ref) in scenes
    ):
        anchor_ref, resolution_source = focus_scene_ref, "focused_node"
    else:
        position = _position_scene_ref(position_scene_ref, scenes)
        if position:
            anchor_ref, resolution_source = position, "position"

    if not anchor_ref:
        return "", "", [], [], None

    conflict = None
    if (
        resolution_source == "gm_scene_choice"
        and explicit_focus
        and focus_scene_ref
        and focus_scene_ref != anchor_ref
    ):
        conflict = {
            "scene_anchor_ref": anchor_ref,
            "focused_node_id": explicit_focus,
            "focused_node_scene_ref": focus_scene_ref,
        }
    candidates = [
        node_id for node_id in active_node_ids
        if str(nodes[node_id].get("scene_ref") or "") == anchor_ref
    ]
    if conflict:
        return anchor_ref, resolution_source, [], candidates, conflict
    if explicit_focus and focus_scene_ref == anchor_ref:
        return anchor_ref, resolution_source, [explicit_focus], candidates, None
    if len(candidates) == 1:
        return anchor_ref, resolution_source, [candidates[0]], candidates, None
    return anchor_ref, resolution_source, [], candidates, None


def _lookup_resource(
    ref: str, entities: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any] | None:
    kind, _, identity = ref.partition(":")
    if kind not in _RESOURCE_SOURCE_KINDS or not identity:
        return None
    entity = (entities.get(kind) or {}).get(identity)
    return entity if isinstance(entity, dict) else None


def _present_resource_refs(
    anchor_ref: str,
    scenes: dict[str, dict[str, Any]],
    focused_node_ids: list[str],
    nodes: dict[str, dict[str, Any]],
    entities: dict[str, dict[str, dict[str, Any]]],
) -> list[str]:
    """Deterministic base-scene and focus-contributed present resource refs."""

    refs: list[str] = []

    def add(ref: Any, expected_kind: str = "") -> None:
        text = str(ref or "")
        if not text or text in refs:
            return
        kind, _, identity = text.partition(":")
        if expected_kind and kind != expected_kind:
            return
        if kind not in _RESOURCE_SOURCE_KINDS or identity not in entities.get(kind, {}):
            return
        refs.append(text)

    if anchor_ref:
        add(anchor_ref, "scene")
    anchor_scene = scenes.get(_scene_identity(anchor_ref)) if anchor_ref else None
    if isinstance(anchor_scene, dict):
        for npc_ref in anchor_scene.get("npc_refs") or []:
            add(npc_ref, "npc")
    for node_id in focused_node_ids:
        node = nodes[node_id]
        add(node.get("encounter_ref"))
        for npc_ref in node.get("npc_refs") or []:
            add(npc_ref, "npc")
    return refs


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
    position_scene_ref: str | None = None,
) -> dict[str, Any]:
    """Compute the per-round objective-facts projection for server-side GM views.

    ``graph`` 必须是已通过 ``validate_graph_v2`` 的 v2 图（source_refs 闭集
    已静态校验）；``entities`` 是已通过 bundle 校验的包实体（资源
    source_refs 与悬空引用已 fail closed）。``position_scene_ref`` 是调用方
    注入的服务端权威队伍位置（``scene:<id>``）；投影自身不写任何状态。同一
    运行状态产出确定、可重复的投影。
    """

    nodes = {node["id"]: node for node in graph.get("nodes", [])}
    active_node_ids = [node_id for node_id in _ids(progress.get("active_nodes")) if node_id in nodes]
    blocks = entities.get("source_block", {})
    sections = entities.get("source_section", {})
    scenes = entities.get("scene", {})

    anchor_ref, resolution_source, focused_node_ids, candidates, conflict = (
        _resolve_scene_overlay(
            active_node_ids, nodes, progress, entities, position_scene_ref,
        )
    )

    inline: dict[str, dict[str, Any]] = {}
    resolution: dict[str, dict[str, Any]] = {}
    references: dict[str, dict[str, Any]] = {}
    excluded: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    presented_narration: list[dict[str, Any]] = []
    resources: list[dict[str, Any]] = []

    # 1) 基础场面：锚点场景自身与其在场资源 + 当前剧情覆盖贡献的在场资源。
    #    资源自身 source_refs 是基础资料，先于覆盖层路由；同一资源只列一次。
    present_refs = _present_resource_refs(
        anchor_ref, scenes, focused_node_ids, nodes, entities,
    )
    for ref in present_refs:
        entity = _lookup_resource(ref, entities)
        if entity is None:
            continue
        kind, _, identity = ref.partition(":")
        resources.append({
            "ref": ref,
            "kind": kind,
            "id": identity,
            "name": str(entity.get("name") or identity)[:_MAX_RESOURCE_NAME_CHARS],
            "description": str(
                entity.get("description") or entity.get("summary") or ""
            )[:_MAX_RESOURCE_DESC_CHARS],
        })
        for entry in entity.get(SOURCE_REFS_FIELD) or []:
            _route_entry(
                entry, ref, blocks, sections, gate_evaluator,
                inline, resolution, references, excluded, unresolved,
            )

    # 2) 剧情覆盖：只有与锚点场景匹配的合法 active 节点（或兼容显式 focus）
    #    提供当前场面 narration / gm_guidance / reference；已呈现 narration 不重复。
    for node_id in focused_node_ids:
        node = nodes[node_id]
        record = activation_record(progress, node_id)
        suppress = bool(record and record.get("presented"))
        for entry in node.get(SOURCE_REFS_FIELD) or []:
            _route_entry(
                entry, f"node:{node_id}", blocks, sections, gate_evaluator,
                inline, resolution, references, excluded, unresolved,
                suppress_narration=suppress,
                presented_narration=presented_narration,
            )

    # 3) 全部合法 active（含非焦点）的 resolution：完成评估不漏。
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

    # 4) inline 块的 see_also 一跳索引：目标标题/路径/via=来源块，不递归。
    for ref, entry in inline.items():
        for see_also_ref in entry["see_also"]:
            target = _source_target(see_also_ref, blocks, sections)
            if target is None:
                continue  # bundle 层已 fail closed；运行期防御跳过
            _add_reference(references, see_also_ref, target, ref, None, sections)

    current_scene: dict[str, Any] | None = None
    if anchor_ref:
        scene_identity = _scene_identity(anchor_ref)
        scene_entity = scenes.get(scene_identity) or {}
        current_scene = {
            "ref": anchor_ref,
            "id": scene_identity,
            "name": str(scene_entity.get("name") or scene_identity),
            "description": str(scene_entity.get("description") or ""),
            "resolution_source": resolution_source,
        }

    # 组合预算 fail closed（R1 已裁决）：单块正文 ≤1200 字符；单场景（基础层 +
    # 覆盖层）内联 ≤3 块。超窗明确报错暂停本轮——不静默截断、不降级带病生成。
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

    if not anchor_ref:
        scene_status = "unresolved"
    elif focused_node_ids:
        scene_status = "node_focused"
    else:
        scene_status = "free_scene"

    return {
        "active_node_ids": list(active_node_ids),
        "focused_node_ids": list(focused_node_ids),
        "scene_status": scene_status,
        "plot_candidate_node_ids": list(candidates),
        "scene_anchor_conflict": conflict,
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
    "SceneProjectionStateError",
    "project_scene_sources",
]
