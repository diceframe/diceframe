"""NPC explicit actor view and structural dialogue-context isolation (R3b-5).

主计划 ADVENTURE_MODULE_COMPLETION_PLAN §3.6 / §10 #20：同一个 NPC 的 GM 真相、
角色所知与角色可说内容不是同一种消费者资料。``source_refs`` 保持既有 GM 资料
语义和四字段闭集不变；``actor_view`` 是 NPC 目录资源上与 ``source_refs`` 同级的
显式消费者白名单，只引用同一源文库已有的 ``source_block`` / ``source_section``
目标，不复制正文、不新增 ``is_lie``、不新增第二套正文库。

- ``knowledge_refs``：角色规划按需可知的目标集合（仍不等于愿意说出）。
- ``dialogue_refs``：最终对白写手可表达的目标集合。
- 未声明 ``actor_view`` 的旧 NPC 不按 ``source_refs`` role 推导白名单：角色规划
  与对白写手对该 NPC 得到空名单（fail closed），GM 投影与 legacy recipe 不变。
- 条件只控制资料当前是否适用；未知/求值异常一律排除并留痕，不自动公开或揭穿。
- 本模块属于 ``src.adventures`` core 包：不 import ``src.webui`` / ``src.commands``。
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from src.adventures.source_blocks import (
    MAX_SOURCE_REFS_PER_NODE,
    SOURCE_BLOCK_KIND,
    SOURCE_BLOCK_PREFIX,
    SOURCE_REFS_FIELD,
    SOURCE_SECTION_KIND,
    SOURCE_SECTION_PREFIX,
    is_source_ref,
)

ACTOR_VIEW_FIELD = "actor_view"
ACTOR_VIEW_KNOWLEDGE = "knowledge_refs"
ACTOR_VIEW_DIALOGUE = "dialogue_refs"
ACTOR_VIEW_KEYS = frozenset({ACTOR_VIEW_KNOWLEDGE, ACTOR_VIEW_DIALOGUE})
ACTOR_VIEW_CONSUMERS = ("gm", "actor_planning", "dialogue_writer")
MAX_ACTOR_VIEW_REFS = MAX_SOURCE_REFS_PER_NODE

GateEvaluator = Callable[[list[dict[str, Any]]], bool]


class ActorViewError(ValueError):
    """An NPC ``actor_view`` is invalid or references out-of-GM-scope material."""

    code = "actor_view_invalid"

    def __init__(self, message: str, *, code: str = "actor_view_invalid") -> None:
        super().__init__(message)
        self.code = code


def _clean_ref_list(raw: Any, label: str) -> list[str]:
    if not isinstance(raw, list):
        raise ActorViewError(f"{label} must be an array", code="actor_view_invalid")
    if len(raw) > MAX_ACTOR_VIEW_REFS:
        raise ActorViewError(
            f"{label} exceeds {MAX_ACTOR_VIEW_REFS} entries", code="actor_view_invalid"
        )
    out: list[str] = []
    for index, item in enumerate(raw):
        ref = str(item or "")
        if not is_source_ref(ref):
            raise ActorViewError(
                f"{label}[{index}] is not a source ref: {item!r}",
                code="actor_view_invalid",
            )
        if ref not in out:
            out.append(ref)
    return out


def validate_actor_view(raw: Any, label: str) -> dict[str, list[str]]:
    """Validate one ``actor_view`` object against the two-key closed set."""

    if not isinstance(raw, dict):
        raise ActorViewError(f"{label} must be an object", code="actor_view_invalid")
    extra = sorted(set(raw) - ACTOR_VIEW_KEYS)
    if extra:
        raise ActorViewError(
            f"{label} has unknown field: {extra[0]!r}", code="actor_view_invalid"
        )
    cleaned: dict[str, list[str]] = {}
    for key in (ACTOR_VIEW_KNOWLEDGE, ACTOR_VIEW_DIALOGUE):
        if key in raw and raw[key] is not None:
            cleaned[key] = _clean_ref_list(raw[key], f"{label}.{key}")
    return cleaned


def actor_view_for(
    entities: dict[str, dict[str, dict[str, Any]]],
    npc_ref: str,
) -> dict[str, list[str]] | None:
    """Return the normalized actor view for *npc_ref*, or ``None`` for legacy NPCs."""

    kind, _, identity = str(npc_ref or "").partition(":")
    if kind != "npc":
        return None
    npc = (entities.get("npc") or {}).get(identity)
    if not isinstance(npc, dict):
        return None
    return validate_actor_view(npc[ACTOR_VIEW_FIELD], f"npc {identity} {ACTOR_VIEW_FIELD}") if ACTOR_VIEW_FIELD in npc else None


def validate_actor_views(
    entities: dict[str, dict[str, dict[str, Any]]],
) -> None:
    """Bundle-level validation: only NPC resources, existing targets, GM-visible refs.

    白名单目标必须同时存在于该 NPC 自身 ``source_refs`` 的 ref 集合内，确保
    角色消费者不会获得 GM 投影视线之外的新秘密；``source_refs`` 四字段闭集不变。
    """

    for kind, bucket in entities.items():
        if kind == "npc":
            continue
        offenders = sorted(
            entity_id for entity_id, entity in bucket.items()
            if isinstance(entity, dict) and ACTOR_VIEW_FIELD in entity
        )
        if offenders:
            raise ActorViewError(
                f"{kind} {offenders[0]!r} declares {ACTOR_VIEW_FIELD} "
                "but only npc resources have actor views",
                code="actor_view_wrong_kind",
            )
    blocks = entities.get(SOURCE_BLOCK_KIND) or {}
    sections = entities.get(SOURCE_SECTION_KIND) or {}
    for npc_id, npc in sorted((entities.get("npc") or {}).items()):
        if ACTOR_VIEW_FIELD not in npc:
            continue
        label = f"npc {npc_id} {ACTOR_VIEW_FIELD}"
        view = validate_actor_view(npc[ACTOR_VIEW_FIELD], label)
        gm_refs = {
            str(entry.get("ref") or "")
            for entry in (npc.get(SOURCE_REFS_FIELD) or [])
            if isinstance(entry, dict)
        }
        for key in (ACTOR_VIEW_KNOWLEDGE, ACTOR_VIEW_DIALOGUE):
            for ref in view.get(key, []):
                target_kind, _, target_id = ref.partition(":")
                target = (blocks if target_kind == SOURCE_BLOCK_KIND else sections).get(target_id)
                if target is None:
                    raise ActorViewError(
                        f"{label}.{key} ref is missing in bundle: {ref!r}",
                        code="actor_view_unknown_ref",
                    )
                if ref not in gm_refs:
                    raise ActorViewError(
                        f"{label}.{key} ref is not declared in this NPC's "
                        f"{SOURCE_REFS_FIELD}: {ref!r}",
                        code="actor_view_not_in_source_refs",
                    )


def _conditions_by_ref(npc: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for entry in npc.get(SOURCE_REFS_FIELD) or []:
        if not isinstance(entry, dict):
            continue
        ref = str(entry.get("ref") or "")
        for condition in entry.get("conditions") or []:
            if isinstance(condition, dict) and condition not in out.setdefault(ref, []):
                out[ref].append(condition)
    return out


def _applicable_refs(
    refs: list[str],
    conditions_by_ref: dict[str, list[dict[str, Any]]],
    gate_evaluator: GateEvaluator | None,
    *,
    consumer: str,
    npc_ref: str,
    excluded: list[dict[str, Any]],
    unresolved: list[dict[str, Any]],
) -> list[str]:
    out: list[str] = []
    for ref in refs:
        conditions = conditions_by_ref.get(ref) or []
        if not conditions:
            out.append(ref)
            continue
        if gate_evaluator is None:
            reason = "evaluator_unavailable"
        else:
            try:
                satisfied = bool(gate_evaluator(conditions))
            except Exception:
                reason = "evaluation_failed"
            else:
                if satisfied:
                    out.append(ref)
                    continue
                reason = "condition_false"
        if reason == "condition_false":
            record = {"ref": ref, "consumer": consumer, "npc_ref": npc_ref}
            if record not in excluded:
                excluded.append(record)
        else:
            record = {"ref": ref, "consumer": consumer, "npc_ref": npc_ref, "reason": reason}
            if record not in unresolved:
                unresolved.append(record)
    return out


def _resolve_target(
    ref: str,
    entities: dict[str, dict[str, dict[str, Any]]],
) -> dict[str, Any] | None:
    kind, _, identity = ref.partition(":")
    if kind == SOURCE_BLOCK_KIND:
        return (entities.get(SOURCE_BLOCK_KIND) or {}).get(identity)
    if kind == SOURCE_SECTION_KIND:
        return (entities.get(SOURCE_SECTION_KIND) or {}).get(identity)
    return None


def _project_items(
    refs: list[str],
    entities: dict[str, dict[str, dict[str, Any]]],
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for ref in refs:
        target = _resolve_target(ref, entities)
        if target is None:
            continue
        items.append({
            "ref": ref,
            "kind": str(target.get("kind") or ref.partition(":")[0]),
            "title": str(target.get("name") or target.get("title") or ref.partition(":")[2]),
            "text": str(target.get("text") or ""),
            "evidence": [dict(item) for item in target.get("evidence") or []],
            "see_also_refs": [str(item) for item in target.get("see_also_refs") or []],
        })
    return items


def project_actor_view(
    entities: dict[str, dict[str, dict[str, Any]]],
    npc_ref: str,
    *,
    consumer: str,
    gate_evaluator: GateEvaluator | None = None,
) -> dict[str, Any]:
    """Project one consumer's view of one NPC from the shared source library.

    ``consumer`` 必须是 ``ACTOR_VIEW_CONSUMERS`` 之一：
    ``gm`` 给出全部 GM 引用与白名单；``actor_planning`` 仅给出适用
    ``knowledge_refs``；``dialogue_writer`` 仅给出适用 ``dialogue_refs``。
    """

    if consumer not in ACTOR_VIEW_CONSUMERS:
        raise ActorViewError(f"unknown actor view consumer: {consumer!r}")
    kind, _, identity = str(npc_ref or "").partition(":")
    npc = (entities.get("npc") or {}).get(identity) if kind == "npc" else None
    if not isinstance(npc, dict):
        raise ActorViewError(f"npc resource is missing: {npc_ref!r}", code="actor_view_unknown_ref")
    view = actor_view_for(entities, npc_ref)
    conditions = _conditions_by_ref(npc)
    gm_refs = [
        str(entry.get("ref") or "")
        for entry in (npc.get(SOURCE_REFS_FIELD) or [])
        if isinstance(entry, dict) and entry.get("ref")
    ]
    excluded: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    if consumer == "gm":
        return {
            "npc_ref": f"npc:{identity}",
            "consumer": "gm",
            "has_actor_view": view is not None,
            "gm_refs": gm_refs,
            "knowledge_refs": list((view or {}).get(ACTOR_VIEW_KNOWLEDGE, [])),
            "dialogue_refs": list((view or {}).get(ACTOR_VIEW_DIALOGUE, [])),
            "knowledge": _project_items(
                (view or {}).get(ACTOR_VIEW_KNOWLEDGE, []), entities,
            ),
            "dialogue": _project_items(
                (view or {}).get(ACTOR_VIEW_DIALOGUE, []), entities,
            ),
            "excluded_by_run_state": [],
            "unresolved_conditions": [],
        }
    whitelist_key = ACTOR_VIEW_KNOWLEDGE if consumer == "actor_planning" else ACTOR_VIEW_DIALOGUE
    applicable = _applicable_refs(
        (view or {}).get(whitelist_key, []), conditions, gate_evaluator,
        consumer=consumer, npc_ref=f"npc:{identity}",
        excluded=excluded, unresolved=unresolved,
    )
    return {
        "npc_ref": f"npc:{identity}",
        "consumer": consumer,
        "has_actor_view": view is not None,
        "knowledge_refs": [],
        "dialogue_refs": [],
        whitelist_key: list(applicable),
        "items": _project_items(applicable, entities),
        "public_refs": [],
        "gm_only_refs": [ref for ref in gm_refs if ref not in applicable] if view is not None else [],
        "excluded_by_run_state": excluded,
        "unresolved_conditions": unresolved,
    }


def restrict_projection_for_dialogue(
    projection: dict[str, Any],
    entities: dict[str, dict[str, dict[str, Any]]],
    *,
    gate_evaluator: GateEvaluator | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Derive the dialogue-writer projection and its GM-only secret boundary.

    返回 ``(dialogue_projection, boundary)``。没有声明 ``actor_view`` 的在场 NPC
    不触发任何裁剪（旧内容与 legacy 投影逐字节不变）。对声明了 ``actor_view`` 的
    NPC，GM-only 条目从 inline / resolution / references 与查阅白名单中整体剥离，
    只补入当前适用的 ``dialogue_refs``；未知条件不自动公开。
    """

    sources = projection.get("sources")
    sources = sources if isinstance(sources, dict) else {}
    present = [
        item for item in projection.get("present_resources") or []
        if isinstance(item, dict)
    ]
    views: dict[str, dict[str, list[str]]] = {}
    for item in present:
        if str(item.get("kind") or "") != "npc":
            continue
        npc_ref = str(item.get("ref") or "")
        view = actor_view_for(entities, npc_ref)
        if view is not None:
            views[npc_ref] = view
    if not views:
        return projection, {
            "npc_refs": [], "public_refs": [], "gm_only_refs": [],
            "unresolved_conditions": [], "excluded_by_run_state": [],
        }

    conditions_by_npc = {
        npc_ref: _conditions_by_ref((entities.get("npc") or {}).get(npc_ref.partition(":")[2], {}))
        for npc_ref in views
    }
    excluded: list[dict[str, Any]] = []
    unresolved: list[dict[str, Any]] = []
    allowed_dialogue_refs: list[str] = []
    gm_only_refs: list[str] = []
    for npc_ref, view in views.items():
        applicable = _applicable_refs(
            view.get(ACTOR_VIEW_DIALOGUE, []), conditions_by_npc[npc_ref], gate_evaluator,
            consumer="dialogue_writer", npc_ref=npc_ref,
            excluded=excluded, unresolved=unresolved,
        )
        for ref in applicable:
            if ref not in allowed_dialogue_refs:
                allowed_dialogue_refs.append(ref)
        npc = (entities.get("npc") or {}).get(npc_ref.partition(":")[2], {})
        for entry in npc.get(SOURCE_REFS_FIELD) or []:
            if not isinstance(entry, dict):
                continue
            ref = str(entry.get("ref") or "")
            if ref and ref not in gm_only_refs and ref not in allowed_dialogue_refs:
                gm_only_refs.append(ref)

    derived_sources: dict[str, list[dict[str, Any]]] = {
        "inline": [], "resolution": [], "references": [],
    }
    for bucket_name in ("inline", "resolution", "references"):
        for entry in sources.get(bucket_name) or []:
            if not isinstance(entry, dict):
                continue
            via = [str(item) for item in entry.get("via") or []]
            touched_actor = [ref for ref in via if ref in views]
            if not touched_actor:
                derived_sources[bucket_name].append(dict(entry))
                continue
            # 同一 ref 可同时被节点与 NPC 引用；只有属于该 NPC GM-only 才剥离，
            # 但若 via 含 actor_view NPC 且 ref 不在可说名单则不得进入对白上下文。
            if str(entry.get("ref") or "") not in allowed_dialogue_refs:
                continue
            copy = dict(entry)
            copy["via"] = [ref for ref in via if ref not in touched_actor] + touched_actor
            derived_sources[bucket_name].append(copy)

    seen_refs = {
        str(entry.get("ref") or "")
        for bucket in derived_sources.values()
        for entry in bucket
    }
    for npc_ref, view in views.items():
        for ref in view.get(ACTOR_VIEW_DIALOGUE, []):
            if ref not in allowed_dialogue_refs or ref in seen_refs:
                continue
            target = _resolve_target(ref, entities)
            if target is None:
                continue
            seen_refs.add(ref)
            if target.get("kind") == SOURCE_BLOCK_KIND and str(target.get("text") or ""):
                derived_sources["inline"].append({
                    "ref": ref,
                    "text": str(target.get("text") or ""),
                    "roles": ["narration"],
                    "via": [npc_ref],
                    "conditions": [],
                    "evidence": [dict(item) for item in target.get("evidence") or []],
                    "see_also": [str(item) for item in target.get("see_also_refs") or []],
                })
            else:
                derived_sources["references"].append({
                    "ref": ref,
                    "title": str(target.get("title") or target.get("name") or ref.partition(":")[2]),
                    "section_path": [],
                    "via": [npc_ref],
                    "usage_hint": None,
                })

    derived = dict(projection)
    derived["sources"] = derived_sources
    applicability = dict(projection.get("applicability") or {})
    applicability["excluded_by_run_state"] = [
        *[item for item in applicability.get("excluded_by_run_state") or [] if isinstance(item, dict)],
        *excluded,
    ]
    applicability["unresolved_conditions"] = [
        *[item for item in applicability.get("unresolved_conditions") or [] if isinstance(item, dict)],
        *unresolved,
    ]
    derived["applicability"] = applicability
    boundary = {
        "npc_refs": list(views),
        "public_refs": list(allowed_dialogue_refs),
        "gm_only_refs": gm_only_refs,
        "unresolved_conditions": unresolved,
        "excluded_by_run_state": excluded,
    }
    return derived, boundary


__all__ = [
    "ACTOR_VIEW_CONSUMERS",
    "ACTOR_VIEW_DIALOGUE",
    "ACTOR_VIEW_FIELD",
    "ACTOR_VIEW_KNOWLEDGE",
    "ACTOR_VIEW_KEYS",
    "MAX_ACTOR_VIEW_REFS",
    "ActorViewError",
    "actor_view_for",
    "project_actor_view",
    "restrict_projection_for_dialogue",
    "validate_actor_view",
    "validate_actor_views",
]
