"""Adventure Graph v2 format contract (ADV2-00, 母方案 §23/§24/§116).

\`\`\`text
format = "diceframe:adventure-graph-v2"
\`\`\`

v2 面向大型 D&D 模组的图模型（相对 v1 的线性 steps/next_step）：

\`\`\`text
Adventure
├─ chapters[]
├─ nodes[]            scene / objective / encounter / decision / milestone / reference / ending
├─ objectives[]       可并行目标
├─ milestones[]
└─ start_node_ids[]   多入口
\`\`\`

- 节点用 **transitions[]** 而不是单一 next_step_id：多分支 / 可选节点 /
  并行目标 / 合法回流（§24）；transition 条件（structured gates）在
  ADV2-02 定义，本契约只锁定形状（当前必须是空对象）。
- **不做万能脚本 DSL**（§25）：节点只能携带结构化数据与引用。
- 遍历安全（§77/§167）：节点数 / 每节点 transitions / refs 均有上界；
  引用必须存在；回流合法但结构仍受节点数上限约束。
- 可见性（§79）：node / objective / milestone 均带 public|gm，secret 在
  projection 层过滤（ADV2-05）。
- ending 节点（GAL 轨道 P4）是终局：不得有 transitions；完成任一 ending
  节点即冒险结束（进度语义见 ``progress.complete_node``）。旧运行时不认识该
  类型，会整图拒绝（fail closed），因此不升图 schema。
- v1（diceframe:adventure-graph-v1）继续由既有 loader 校验，长期兼容（§71）。
"""

from __future__ import annotations

import re
from typing import Any

from src.engine.world.contracts import RELATION_KINDS

from src.adventures.gates import GateError, validate_gates
from src.adventures.source_blocks import validate_node_source_refs

ADVENTURE_GRAPH_FORMAT_V2 = "diceframe:adventure-graph-v2"

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*$")
_REF_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]*:[a-z0-9][a-z0-9_.-]*$")
VISIBILITIES = ("public", "gm")
NODE_TYPES = ("scene", "objective", "encounter", "decision", "milestone", "reference", "ending")
ENDING_NODE_TYPE = "ending"

# 上界（母方案 §167；基于 v1 bounds 的同量级制定）。
MAX_CHAPTERS = 32
MAX_NODES = 256
MAX_OBJECTIVES = 64
MAX_MILESTONES = 64
MAX_TRANSITIONS_PER_NODE = 16
MAX_REFS_PER_NODE = 16
MAX_START_NODES = 16
# FIX-04 §6.1：每个节点完成时的 outcome 声明数量上界（有界遍历）。
MAX_OUTCOMES_PER_NODE = 16
MAX_GM_NOTES_CHARS = 4096


class AdventureGraphV2Error(ValueError):
    """A v2 adventure graph is invalid: fail closed."""


def _required_id(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not _ID_RE.fullmatch(text):
        raise AdventureGraphV2Error(f"{label} is invalid: {value!r}")
    return text


def _bounded_list(value: Any, label: str, maximum: int) -> list:
    if not isinstance(value, list):
        raise AdventureGraphV2Error(f"{label} must be an array")
    if len(value) > maximum:
        raise AdventureGraphV2Error(f"{label} exceeds {maximum} entries")
    return value


def _validate_visibility(value: Any, label: str) -> str:
    if value not in VISIBILITIES:
        raise AdventureGraphV2Error(f"{label} visibility is invalid: {value!r}")
    return str(value)


def _validate_node_outcomes(
    raw: Any, node_id: str, *, closing: bool = False,
) -> list[dict[str, Any]]:
    """Validate one node's ``on_complete`` / ``on_close`` outcome declarations.

    outcome 的**唯一归属点**是 ``node.on_complete[]`` / ``node.on_close[]``：
    不做 on_enter / on_leave / transition effects / objective effects /
    milestone effects（避免 scope 爆炸与多重语义）。类型仍是封闭词表；
    ``on_close`` 额外禁止发奖与完成转移。
    """

    from src.adventures.outcomes import (
        OutcomeError,
        validate_close_outcome,
        validate_outcome,
    )

    field = "on_close" if closing else "on_complete"
    validator = validate_close_outcome if closing else validate_outcome
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise AdventureGraphV2Error(f"node {node_id} {field} must be an array")
    if len(raw) > MAX_OUTCOMES_PER_NODE:
        raise AdventureGraphV2Error(
            f"node {node_id} {field} exceeds {MAX_OUTCOMES_PER_NODE} entries"
        )
    validated: list[dict[str, Any]] = []
    for entry in raw:
        try:
            validated.append(validator(entry))
        except OutcomeError as exc:
            raise AdventureGraphV2Error(f"node {node_id} {field}: {exc}") from exc
    return validated


def _validate_transition(raw: Any, label: str, *, exclusive: bool = False) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise AdventureGraphV2Error(f"{label} transition must be an object")
    allowed = {"to", "conditions"} | ({"choice_id", "choice_label"} if exclusive else set())
    extra = sorted(set(raw) - allowed)
    if extra:
        raise AdventureGraphV2Error(f"{label} transition has unknown field: {extra[0]!r}")
    to_id = _required_id(raw.get("to"), f"{label} transition.to")
    try:
        conditions = validate_gates(raw.get("conditions", []), label=label)
    except GateError as exc:
        raise AdventureGraphV2Error(f"{label} {exc}") from exc
    result = {"to": to_id, "conditions": conditions}
    if exclusive:
        result["choice_id"] = _required_id(raw.get("choice_id"), f"{label} choice_id")
        if len(result['choice_id']) > 128:
            raise AdventureGraphV2Error(f"{label} choice_id exceeds 128 characters")
        text = raw.get("choice_label")
        if not isinstance(text, str) or not text.strip() or len(text) > 256:
            raise AdventureGraphV2Error(f"{label} choice_label must contain 1–256 characters")
        result["choice_label"] = text.strip()
    return result


# 种子上界（母方案 §167）：与 world 容器上限同量级、收紧到冒险种子语义。
MAX_SEED_ENTITIES = 128
MAX_SEED_RELATIONS = 128
MAX_SEED_FACTS = 128
MAX_SEED_PROCESSES = 32


def _validate_world_seed(raw: Any) -> dict[str, Any]:
    """Validate the optional v2 world seed（结构性校验，母方案 §119）。

    种子条目就是 world ops 的**载荷字段**（去掉 op 名）：entity/relation/fact
    /process 四类；最终合法性由物化时的唯一写入口 apply_world_ops fail closed
    把关（process due_at 相对物化时刻的未来性等）。
    """

    if raw is None:
        return {"entities": [], "relations": [], "facts": [], "processes": []}
    if not isinstance(raw, dict):
        raise AdventureGraphV2Error("world_seed must be an object")
    extra = sorted(set(raw) - {"entities", "relations", "facts", "processes"})
    if extra:
        raise AdventureGraphV2Error(f"world_seed has unknown field: {extra[0]!r}")
    entities = _bounded_list(raw.get("entities", []), "world_seed.entities", MAX_SEED_ENTITIES)
    relations = _bounded_list(raw.get("relations", []), "world_seed.relations", MAX_SEED_RELATIONS)
    facts = _bounded_list(raw.get("facts", []), "world_seed.facts", MAX_SEED_FACTS)
    processes = _bounded_list(raw.get("processes", []), "world_seed.processes", MAX_SEED_PROCESSES)
    for entity in entities:
        if not isinstance(entity, dict) or not entity.get("entity_id") or not entity.get("kind"):
            raise AdventureGraphV2Error("world_seed entity needs entity_id and kind")
        extra = sorted(set(entity) - {"entity_id", "kind", "visibility", "source_ref"})
        if extra:
            raise AdventureGraphV2Error(f"world_seed entity has unknown field: {extra[0]!r}")
    for relation in relations:
        if not isinstance(relation, dict) or not all(
            relation.get(field) for field in ("relation_id", "kind", "from_ref", "to_ref")
        ):
            raise AdventureGraphV2Error(
                "world_seed relation needs relation_id/kind/from_ref/to_ref"
            )
        extra = sorted(set(relation) - {"relation_id", "kind", "from_ref", "to_ref", "visibility", "source_ref"})
        if extra:
            raise AdventureGraphV2Error(f"world_seed relation has unknown field: {extra[0]!r}")
        if relation["kind"] not in RELATION_KINDS:
            raise AdventureGraphV2Error(f"world_seed relation kind is invalid: {relation['kind']!r}")
    for fact in facts:
        if not isinstance(fact, dict) or not fact.get("key") or "value" not in fact:
            raise AdventureGraphV2Error("world_seed fact needs key and value")
        extra = sorted(set(fact) - {"key", "value", "visibility"})
        if extra:
            raise AdventureGraphV2Error(f"world_seed fact has unknown field: {extra[0]!r}")
    for process in processes:
        if not isinstance(process, dict) or not process.get("process_id") or not process.get("kind"):
            raise AdventureGraphV2Error("world_seed process needs process_id and kind")
        extra = sorted(
            set(process) - {"process_id", "kind", "participants", "location", "due_at", "visibility", "source_ref"}
        )
        if extra:
            raise AdventureGraphV2Error(f"world_seed process has unknown field: {extra[0]!r}")
    return {
        "entities": [dict(item) for item in entities],
        "relations": [dict(item) for item in relations],
        "facts": [dict(item) for item in facts],
        "processes": [dict(item) for item in processes],
    }


def validate_graph_v2(adventure: Any) -> dict[str, Any]:
    """Validate one v2 adventure record (entity kind ``adventure``) and return it.

    结构契约：多入口 start_node_ids、可选节点、并行 objectives、合法回流。
    引用完整性（node.to / chapter 归属 / encounter_ref 等）在此一并校验。
    """

    if not isinstance(adventure, dict):
        raise AdventureGraphV2Error("v2 adventure must be an object")
    allowed = {
        # 图字段（本契约拥有）。
        "chapters", "nodes", "objectives", "milestones",
        "start_node_ids", "visibility",
        # 实体 envelope / 展示字段（由 _entities 与 locale 层负责）。
        "id", "format", "name", "summary", "tutorial", "schema_version",
        "kind", "source_ref", "automation_level", "estimated_minutes",
        "recommended_level", "player_count", "world_policy",
        "recommended_world_id",
        # ADV2-03：初始世界种子（entity/relation/fact/process）。
        "world_seed", "investigation",
    }
    extra = sorted(set(adventure) - allowed)
    if extra:
        raise AdventureGraphV2Error(f"v2 adventure has unknown field: {extra[0]!r}")

    if "investigation" in adventure:
        from src.adventures.investigation_contract import validate_block

        try:
            validate_block(adventure["investigation"])
        except (TypeError, ValueError) as exc:
            raise AdventureGraphV2Error(f"invalid investigation: {exc}") from exc

    adventure_id = _required_id(adventure.get("id"), "v2 adventure id")
    schema = adventure.get("schema_version", 1)
    if type(schema) is not int or schema not in (1, 2):
        raise AdventureGraphV2Error("unsupported adventure graph schema")
    visibility = _validate_visibility(adventure.get("visibility", "public"), "adventure")

    # chapters：仅 id + name（成员关系由节点 chapter_id 表达，v2 不做双向
    # 强制清单——可选节点允许不属于任何章节）。
    chapters: dict[str, dict[str, Any]] = {}
    for raw in _bounded_list(adventure.get("chapters", []), "chapters", MAX_CHAPTERS):
        if not isinstance(raw, dict):
            raise AdventureGraphV2Error("chapter must be an object")
        chapter_id = _required_id(raw.get("id"), "chapter id")
        if chapter_id in chapters:
            raise AdventureGraphV2Error(f"duplicate chapter id: {chapter_id!r}")
        chapters[chapter_id] = {
            "id": chapter_id,
            "name": str(raw.get("name") or ""),
            "visibility": _validate_visibility(raw.get("visibility", "public"), f"chapter {chapter_id}"),
        }

    # nodes。
    nodes: dict[str, dict[str, Any]] = {}
    for raw in _bounded_list(adventure.get("nodes", []), "nodes", MAX_NODES):
        if not isinstance(raw, dict):
            raise AdventureGraphV2Error("node must be an object")
        node_allowed = {
            "id", "type", "chapter_id", "visibility", "optional",
            "transitions", "scene_ref", "npc_refs", "encounter_ref",
            "name", "description", "gm_notes",
            # ADV2-04 / FIX-04 §6.1：node 完成后的 outcome 声明（唯一归属点）。
            "on_complete",
            # R3b-4：失败/关闭终态专属 outcome（不发奖、不执行完成转移）。
            "on_close",
            # R1-1：节点到客观事实源文库的显式引用（闭集校验见
            # src/adventures/source_blocks.py；玩家投影剥离该字段）。
            "source_refs",
        }
        if schema == 2:
            node_allowed.add("choice_mode")
        node_extra = sorted(set(raw) - node_allowed)
        if node_extra:
            raise AdventureGraphV2Error(f"v2 node has unknown field: {node_extra[0]!r}")
        node_id = _required_id(raw.get("id"), "node id")
        if node_id in nodes:
            raise AdventureGraphV2Error(f"duplicate node id: {node_id!r}")
        node_type = raw.get("type")
        if node_type not in NODE_TYPES:
            raise AdventureGraphV2Error(f"node type is invalid: {node_type!r}")
        chapter_id = raw.get("chapter_id")
        if chapter_id is not None:
            chapter_id = _required_id(chapter_id, f"node {node_id} chapter_id")
            if chapter_id not in chapters:
                raise AdventureGraphV2Error(
                    f"node {node_id!r} references unknown chapter: {chapter_id!r}"
                )
        node_visibility = _validate_visibility(raw.get("visibility", "public"), f"node {node_id}")
        if (
            node_visibility == "public"
            and chapter_id is not None
            and chapters[chapter_id]["visibility"] == "gm"
        ):
            raise AdventureGraphV2Error(
                f"public node {node_id!r} references gm chapter: {chapter_id!r}"
            )
        refs: dict[str, Any] = {}
        for ref_field in ("scene_ref", "encounter_ref"):
            value = raw.get(ref_field)
            if value is not None:
                text = str(value)
                if not _REF_RE.fullmatch(text):
                    raise AdventureGraphV2Error(
                        f"node {node_id} {ref_field} is invalid: {value!r}"
                    )
                refs[ref_field] = text
        npc_refs = _bounded_list(raw.get("npc_refs", []), f"node {node_id} npc_refs", MAX_REFS_PER_NODE)
        for value in npc_refs:
            if not isinstance(value, str) or not _REF_RE.fullmatch(value):
                raise AdventureGraphV2Error(
                    f"node {node_id} npc_refs entry is invalid: {value!r}"
                )
        transitions = _bounded_list(
            raw.get("transitions", []), f"node {node_id} transitions", MAX_TRANSITIONS_PER_NODE,
        )
        choice_mode = raw.get("choice_mode", "parallel")
        if choice_mode not in {"parallel", "exclusive"}:
            raise AdventureGraphV2Error("unsupported node choice_mode")
        if node_type == ENDING_NODE_TYPE and (transitions or choice_mode != "parallel"):
            raise AdventureGraphV2Error(f"ending node {node_id!r} cannot have transitions or choices")
        validated_transitions = [_validate_transition(transition, f"node {node_id}", exclusive=choice_mode == "exclusive") for transition in transitions]
        if choice_mode == "exclusive":
            identities = [transition["choice_id"] for transition in validated_transitions]
            if not identities or len(set(identities)) != len(identities):
                raise AdventureGraphV2Error("exclusive choices require distinct choice identities")
        gm_notes_raw = raw.get("gm_notes")
        gm_notes = ""
        if gm_notes_raw is not None:
            if not isinstance(gm_notes_raw, str):
                raise AdventureGraphV2Error(f"node {node_id} gm_notes must be a string")
            if len(gm_notes_raw) > MAX_GM_NOTES_CHARS:
                raise AdventureGraphV2Error(
                    f"node {node_id} gm_notes exceeds {MAX_GM_NOTES_CHARS} characters"
                )
            gm_notes = gm_notes_raw.strip()
        nodes[node_id] = {
            "id": node_id,
            "type": node_type,
            "chapter_id": chapter_id,
            "visibility": node_visibility,
            "optional": bool(raw.get("optional", False)),
            "name": str(raw.get("name") or ""),
            "description": str(raw.get("description") or ""),
            "transitions": validated_transitions,
            "on_complete": _validate_node_outcomes(raw.get("on_complete"), node_id),
            "on_close": _validate_node_outcomes(raw.get("on_close"), node_id, closing=True),
            "scene_ref": refs.get("scene_ref"),
            "encounter_ref": refs.get("encounter_ref"),
            "npc_refs": list(npc_refs),
        }
        if gm_notes:
            nodes[node_id]["gm_notes"] = gm_notes
        # R1-1：节点到源文库的显式引用；闭集/role/conditions 在
        # source_blocks 校验（fail closed），bundle 层再补目标存在性。
        try:
            source_refs = validate_node_source_refs(raw, node_id)
        except ValueError as exc:
            raise AdventureGraphV2Error(f"node {node_id} source_refs: {exc}") from exc
        if source_refs:
            nodes[node_id]["source_refs"] = source_refs
        if choice_mode == "exclusive":
            nodes[node_id]["choice_mode"] = "exclusive"
        if node_type == ENDING_NODE_TYPE and any(
            outcome.get("type") == "progress_event" and outcome.get("kind") == "node_completed"
            for outcome in nodes[node_id]["on_complete"]
        ):
            # 结局之后不能再推进节点；声明了也只会让结局事务整体回滚。
            raise AdventureGraphV2Error(f"ending node {node_id!r} cannot complete other nodes")
    if not nodes:
        raise AdventureGraphV2Error("v2 adventure requires at least one node")

    # start nodes：多入口；必须存在。
    start_node_ids = _bounded_list(
        adventure.get("start_node_ids", []), "start_node_ids", MAX_START_NODES,
    )
    start_ids = [_required_id(value, "start_node_id") for value in start_node_ids]
    if not start_ids:
        raise AdventureGraphV2Error("v2 adventure requires at least one start node")
    for node_id in start_ids:
        if node_id not in nodes:
            raise AdventureGraphV2Error(f"start node does not exist: {node_id!r}")

    # transitions 的 to 必须存在（回流合法：不要求 DAG）。
    for node_id, node in nodes.items():
        for transition in node["transitions"]:
            if transition["to"] not in nodes:
                raise AdventureGraphV2Error(
                    f"node {node_id!r} transition target does not exist: {transition['to']!r}"
                )

    # objectives / milestones：结构化声明，可并行；引用节点必须存在。
    # FIX-04 §6.3：objective / milestone id 重复必须拒绝（进度推进按 id 记录，
    # 重复 id 会让"完成哪一个"变成歧义）。
    objectives: list[dict[str, Any]] = []
    seen_objectives: set[str] = set()
    for raw in _bounded_list(adventure.get("objectives", []), "objectives", MAX_OBJECTIVES):
        if not isinstance(raw, dict):
            raise AdventureGraphV2Error("objective must be an object")
        objective_id = _required_id(raw.get("id"), "objective id")
        if objective_id in seen_objectives:
            raise AdventureGraphV2Error(f"duplicate objective id: {objective_id!r}")
        seen_objectives.add(objective_id)
        objective = {
            "id": objective_id,
            "name": str(raw.get("name") or ""),
            "visibility": _validate_visibility(raw.get("visibility", "public"), f"objective {objective_id}"),
            "node_ids": [
                _required_id(value, f"objective {objective_id} node_id")
                for value in _bounded_list(raw.get("node_ids", []), f"objective {objective_id} node_ids", MAX_NODES)
            ],
        }
        for node_id in objective["node_ids"]:
            if node_id not in nodes:
                raise AdventureGraphV2Error(
                    f"objective {objective_id!r} references unknown node: {node_id!r}"
                )
            if objective["visibility"] == "public" and nodes[node_id]["visibility"] == "gm":
                raise AdventureGraphV2Error(
                    f"public objective {objective_id!r} references gm node: {node_id!r}"
                )
        objectives.append(objective)
    milestones: list[dict[str, Any]] = []
    seen_milestones: set[str] = set()
    for raw in _bounded_list(adventure.get("milestones", []), "milestones", MAX_MILESTONES):
        if not isinstance(raw, dict):
            raise AdventureGraphV2Error("milestone must be an object")
        milestone_id = _required_id(raw.get("id"), "milestone id")
        if milestone_id in seen_milestones:
            raise AdventureGraphV2Error(f"duplicate milestone id: {milestone_id!r}")
        seen_milestones.add(milestone_id)
        milestone = {
            "id": milestone_id,
            "name": str(raw.get("name") or ""),
            "visibility": _validate_visibility(raw.get("visibility", "public"), f"milestone {milestone_id}"),
            "node_ids": [
                _required_id(value, f"milestone {milestone_id} node_id")
                for value in _bounded_list(raw.get("node_ids", []), f"milestone {milestone_id} node_ids", MAX_NODES)
            ],
        }
        for node_id in milestone["node_ids"]:
            if node_id not in nodes:
                raise AdventureGraphV2Error(
                    f"milestone {milestone_id!r} references unknown node: {node_id!r}"
                )
            if milestone["visibility"] == "public" and nodes[node_id]["visibility"] == "gm":
                raise AdventureGraphV2Error(
                    f"public milestone {milestone_id!r} references gm node: {node_id!r}"
                )
        milestones.append(milestone)

    world_seed = _validate_world_seed(adventure.get("world_seed"))

    return {
        "id": adventure_id,
        "schema_version": schema,
        "format": ADVENTURE_GRAPH_FORMAT_V2,
        "world_seed": world_seed,
        "visibility": visibility,
        "chapters": list(chapters.values()),
        "nodes": list(nodes.values()),
        "objectives": objectives,
        "milestones": milestones,
        "start_node_ids": start_ids,
    }


__all__ = [
    "ADVENTURE_GRAPH_FORMAT_V2",
    "MAX_NODES",
    "MAX_TRAVERSAL_STEPS",
    "ENDING_NODE_TYPE",
    "NODE_TYPES",
    "AdventureGraphV2Error",
    "next_candidates",
    "project_graph_v2",
    "reachable_nodes",
    "validate_graph_v2",
]


# ---- 遍历语义（ADV2-01，母方案 §24/§77）------------------------------------

# 有界遍历：回流合法，但任何计算都必须有步数上限（§77 结构遍历必须有 bound）。
MAX_TRAVERSAL_STEPS = 512


def reachable_nodes(
    graph: dict[str, Any],
    start_node_ids: list[str],
    *,
    max_steps: int = MAX_TRAVERSAL_STEPS,
) -> set[str]:
    """Bounded forward traversal from start nodes; backflow cannot loop forever."""

    nodes = {node["id"]: node for node in graph.get("nodes", [])}
    visited: set[str] = set()
    frontier = [node_id for node_id in start_node_ids if node_id in nodes]
    steps = 0
    while frontier and steps < max_steps:
        node_id = frontier.pop()
        if node_id in visited:
            continue
        visited.add(node_id)
        steps += 1
        for transition in nodes[node_id].get("transitions", []):
            target = str(transition.get("to") or "")
            if target in nodes and target not in visited:
                frontier.append(target)
    return visited


def next_candidates(
    graph: dict[str, Any], active_node_ids: list[str],
) -> dict[str, list[str]]:
    """Open transitions from each active node（conditions 在 ADV2-02 前恒为空集，
    因此所有 transition 都开放）。"""

    nodes = {node["id"]: node for node in graph.get("nodes", [])}
    candidates: dict[str, list[str]] = {}
    for node_id in active_node_ids:
        node = nodes.get(node_id)
        if node is None:
            continue
        candidates[node_id] = [
            str(transition.get("to") or "")
            for transition in node.get("transitions", [])
            if str(transition.get("to") or "") in nodes
        ]
    return candidates


# ---- Secrets + Visibility 投影（ADV2-05，母方案 §60/§79/§121/§191）----------


def project_graph_v2(graph: dict[str, Any], *, viewer_is_gm: bool = False) -> dict[str, Any]:
    """Project one validated v2 graph for a viewer; secrets never leak.

    GM 视图：全量（含 gm 可见性节点 / 秘密目标 / 私密章节）。
    玩家视图：
    - 只保留 ``visibility == "public"`` 的节点 / 目标 / 里程碑 / 章节；
    - 指向隐藏节点的 transition 一并丢弃（目标 id 本身就是剧透，§60/§191）；
    - 隐藏节点的内容（id / name / description / refs）绝不出现——秘密保护在
      projection 层，不依赖 prompt 自觉（§191）。
    """

    # A GM-only package has no player-readable subset.  Returning an empty
    # shape (rather than filtering child records independently) prevents a
    # public child reference from accidentally becoming a disclosure path.
    if not viewer_is_gm and graph.get("visibility") == "gm":
        return {
            "id": graph.get("id"), "format": graph.get("format"),
            "visibility": "gm", "viewer": "player", "available": False,
            "chapters": [], "nodes": [], "objectives": [],
            "milestones": [], "start_node_ids": [],
        }

    nodes = graph.get("nodes", [])
    visible_chapter_ids = {
        chapter["id"] for chapter in graph.get("chapters", [])
        if viewer_is_gm or chapter.get("visibility", "public") == "public"
    }
    visible_ids = {
        node["id"] for node in nodes
        if viewer_is_gm or node.get("visibility", "public") == "public"
    }

    def _project_node(node: dict[str, Any]) -> dict[str, Any] | None:
        if node["id"] not in visible_ids:
            return None
        projected = dict(node)
        if not viewer_is_gm:
            projected["transitions"] = [
                {key: transition[key] for key in ("to", "choice_id", "choice_label") if key in transition}
                for transition in node.get("transitions", [])
                if str(transition.get("to") or "") in visible_ids
            ]
            # FIX-04 §6.1：outcome 声明可能包含 GM 秘密（world_op 的事实/进程、
            # 尚未发放的 item_reward）。玩家投影不携带 on_complete —— 由 GM/服务端
            # 在推进时执行，绝不通过只读投影泄漏。
            projected.pop("on_complete", None)
            projected.pop("on_close", None)
            # These references identify internal content records. A public
            # node's prose may be player-safe while its encounter/NPC ids are
            # still spoilers, so a player projection never carries them.
            projected.pop("npc_refs", None)
            projected.pop("encounter_ref", None)
            projected.pop("gm_notes", None)
            # R1-1：source_refs 指向 GM-only 源文库，ref 本身就是剧透
            # （块/章节身份、章节路径）。玩家投影永不携带。
            projected.pop("source_refs", None)
            # A public node may have come from an older package which predates
            # the validator.  Do not expose its dangling GM chapter identity.
            if projected.get("chapter_id") not in visible_chapter_ids:
                projected["chapter_id"] = None
        return projected

    projected_nodes = [
        projected for projected in (
            _project_node(node) for node in nodes
        ) if projected is not None
    ]
    def _project_node_refs(record: dict[str, Any]) -> dict[str, Any]:
        projected = dict(record)
        if not viewer_is_gm:
            projected["node_ids"] = [
                node_id for node_id in record.get("node_ids", [])
                if node_id in visible_ids
            ]
        return projected

    projected_objectives = [
        _project_node_refs(objective) for objective in graph.get("objectives", [])
        if viewer_is_gm or objective.get("visibility", "public") == "public"
    ]
    projected_milestones = [
        _project_node_refs(milestone) for milestone in graph.get("milestones", [])
        if viewer_is_gm or milestone.get("visibility", "public") == "public"
    ]
    projected_chapters = [
        chapter for chapter in graph.get("chapters", [])
        if viewer_is_gm or chapter.get("visibility", "public") == "public"
    ]
    start_node_ids = [
        node_id for node_id in graph.get("start_node_ids", [])
        if viewer_is_gm or node_id in visible_ids
    ]
    return {
        "id": graph.get("id"),
        "format": graph.get("format"),
        "visibility": graph.get("visibility"),
        "viewer": "gm" if viewer_is_gm else "player",
        "chapters": projected_chapters,
        "nodes": projected_nodes,
        "objectives": projected_objectives,
        "milestones": projected_milestones,
        "start_node_ids": start_node_ids,
    }
