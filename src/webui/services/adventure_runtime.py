"""Adventure v2 application runtime (FIX-04 §6.4–§6.8, 母方案 §23/§120/§122).

把"Graph + Gates + Progress helpers"变成**可运行的冒险**：创建事务内的初始化、
节点完成的权威事务、进度门控推进、以及时间推进后的后果结算。

```text
initialize_adventure_run   §6.5/§6.6  进度初始化 + 世界种子原子物化（创建事务内）
complete_adventure_node    §6.4/§6.7  完成节点 → gate 评估 → outcome 权威事务
advance_adventure_world    §6.8      逻辑时间推进后（进程 due_at 结算）重新评估 gate
```

硬边界：

- Adventure 定义层不写 authority：world ops 只经 ``apply_world_ops``，奖励只经
  注入的 reward sink（既有 proposal 权威），进度只写 ``adventure_runtime_state`` 槽位；
- **全有或全无**（§6.7）：任一环节失败 → 恢复进度与世界状态的 before-image；
- v2 进度与 v1 campaign 并存互不迁移（§6.9/母方案 §71）：本模块只在绑定为 v2
  图上工作，v1 路径完全不变。
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime, timezone
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.adventures.graph_v2 import (
    ADVENTURE_GRAPH_FORMAT_V2,
    AdventureGraphV2Error,
    project_graph_v2,
    validate_graph_v2,
)
from src.adventures.outcomes import OutcomeError, outcomes_to_intents
from src.adventures.progress import (
    CLOSED_NODES_KEY,
    CLOSURE_OUTCOMES,
    ProgressError,
    close_node,
    complete_milestone,
    complete_node,
    complete_objective,
    ending_node_id,
    new_progress,
    node_closure_record,
    validate_choice_state,
)
from src.adventures.reveals import (
    handout_entity_id,
    record_reveal,
    validate_handout_image_path,
)
from src.adventures.scene_templates import (
    build_materialized_scene_document,
    lookup_node_scene_template,
    scene_source_identity,
    stable_portable_scene_id,
)
from src.compat.foundry.import_plan import sanitize_scene_document
from src.engine.modules import (
    adventure_runtime_state, economy_state, progression_state, ruleset_runtime, tactical_scene,
)

logger = logging.getLogger("trpg")

class AdventureRuntimeError(ValueError):
    """An adventure runtime operation is invalid: fail closed."""


@dataclass(frozen=True)
class AdventureRuntimeDependencies:
    """Explicit application seams; every authority stays outside this module."""

    # binding → source-aware resolution（FIX-02 的唯一 resolver）
    resolve_binding: Callable[[Any], Any]
    # 世界种子物化的 engine 侧适配器（§7.1 后属于 application adapter）
    materialize_world_seed: Callable[[Any, Any], dict[str, Any]]
    # rules.* gate 的 runtime adapter（§6.4：由 D&D Runtime 判断）
    rules_evaluator: Callable[[Any], Callable[[str, str, Any], bool] | None] | None = None
    # item_reward → reward intent 的 runtime 转换器（DNDMOD-03）
    reward_converter: Callable[[Any], Callable[[Any, str, str], dict[str, Any]] | None] | None = None
    # reward intent 的权威出口（既有 proposal 权威）；缺席时含 item_reward 的
    # 节点完成必须 fail closed，绝不"世界改了、奖励没发"。
    queue_reward_intents: Callable[[Any, list[dict[str, Any]]], list[dict[str, Any]]] | None = None
    # 规则中立的里程碑生命周期回调：instance -> listener(event) | None
    milestone_hook: Callable[[Any], Callable[[dict[str, Any]], None] | None] | None = None
    save_instance: Callable[[Any], Awaitable[None]] | None = None
    # 便携场景实体 background_asset（bundle 内相对路径）→ 本地背景 AssetRef 的可选接缝。
    materialize_scene_background: Callable[[Path], dict[str, str] | None] | None = None


def _materialize_scene_background_ref(
    dependencies: AdventureRuntimeDependencies,
    entities: Mapping[str, Any],
    bundle: Any,
    entity_id: str,
) -> dict[str, str] | None:
    hook = dependencies.materialize_scene_background
    if hook is None:
        return None
    scene_entities = entities.get("scene")
    if not isinstance(scene_entities, Mapping):
        return None
    entity = scene_entities.get(entity_id)
    if not isinstance(entity, Mapping):
        return None
    relative = entity.get("background_asset")
    bundle_root_raw = getattr(bundle, "root", None)
    if not isinstance(relative, str) or not relative.strip() or bundle_root_raw is None:
        return None
    try:
        bundle_root = Path(bundle_root_raw).resolve()
        source = (bundle_root / relative).resolve()
        if not source.is_relative_to(bundle_root) or not source.is_file():
            return None
    except OSError:
        return None
    resolved = hook(source)
    return dict(resolved) if resolved else None


def adventure_graph(resolution: Any) -> dict[str, Any] | None:
    """The validated v2 graph for a resolved package, or None for v1 packages."""

    bundle = getattr(resolution, "bundle", resolution)
    manifest = getattr(bundle, "manifest", None)
    if manifest is None or str(manifest.format) != ADVENTURE_GRAPH_FORMAT_V2:
        return None
    try:
        return validate_graph_v2(bundle.adventure)
    except AdventureGraphV2Error as exc:
        raise AdventureRuntimeError(f"adventure graph is invalid: {exc}") from exc


def resolve_instance_adventure(
    dependencies: AdventureRuntimeDependencies, instance: Any,
) -> Any | None:
    """Resolve the instance's bound package, or None when unbound."""

    binding = getattr(instance, "adventure_binding", None)
    if not isinstance(binding, dict) or not binding.get("adventure_id"):
        return None
    return dependencies.resolve_binding(instance)


def capture_completion_before_image(instance: Any) -> dict[str, Any]:
    """Capture every mutable slot touched by adventure node completion."""

    return {
        "world_state": deepcopy(instance.world_state),
        "adventure_progress": deepcopy(adventure_runtime_state.progress(instance)),
        "economy": deepcopy(economy_state.state(instance)),
        "tactical_scene": tactical_scene.snapshot(instance),
        "ruleset_state": deepcopy(ruleset_runtime.read_state(instance)),
    }


def restore_completion_before_image(instance: Any, before: dict[str, Any]) -> None:
    """Restore an automatic-completion transaction after persistence fails.

    The application facade owns orchestration, while this module owns the
    adventure progress/economy before-image writes.  Keeping the restore here
    preserves the same authority boundary as normal node completion.
    """

    instance.world_state = before["world_state"]
    adventure_runtime_state.replace_progress(instance, before["adventure_progress"])
    economy_state.replace_state(instance, before["economy"])
    if isinstance(before.get("tactical_scene"), dict):
        tactical_scene.restore(instance, before["tactical_scene"])
    if "ruleset_state" in before:
        ruleset_runtime.replace_state(instance, deepcopy(before["ruleset_state"]))


def _materialize_node_scenes(
    instance: Any, resolution: Any, graph: dict[str, Any], node_ids: Any,
    *, dependencies: AdventureRuntimeDependencies | None = None,
) -> list[str]:
    """Idempotently materialize portable ``scene_ref`` templates of active nodes.

    Runs inside the caller's authority transaction (no save, no lock of its
    own).  Existing instances are never rewritten, ``active_scene_ref`` is
    never switched here, and non-portable prose scene entities are skipped.
    Declared portable templates that fail sanitization or contract validation
    raise ``ValueError`` so the enclosing transaction rolls back.
    """

    bundle = getattr(resolution, "bundle", None)
    entities = getattr(bundle, "entities", None)
    if not isinstance(entities, dict) or not isinstance(node_ids, list):
        return []
    manifest = getattr(bundle, "manifest", None)
    adventure_id = str(getattr(manifest, "adventure_id", "") or graph.get("id") or "bundle")
    default_source = f"adventure:{adventure_id[:119]}"
    source_identity = scene_source_identity(resolution, default_source)
    nodes_by_id = {
        str(node["id"]): node
        for node in graph.get("nodes", [])
        if isinstance(node, dict) and node.get("id")
    }
    created: list[str] = []
    seen_nodes: set[str] = set()
    for raw_node_id in node_ids:
        node_id = str(raw_node_id or "")
        if not node_id or node_id in seen_nodes:
            continue
        seen_nodes.add(node_id)
        node = nodes_by_id.get(node_id)
        scene_ref = node.get("scene_ref") if node else None
        if not scene_ref:
            continue
        found = lookup_node_scene_template(
            entities, scene_ref, default_source=default_source,
        )
        if found is None:
            continue
        entity_id, payload, fallback_name = found
        scene_id = stable_portable_scene_id(source_identity, entity_id)
        if isinstance(tactical_scene.scenes(instance).get(scene_id), dict):
            continue
        clean_payload, _scrubbed = sanitize_scene_document(payload)
        if dependencies is not None and clean_payload.get("background") is None:
            background = _materialize_scene_background_ref(
                dependencies, entities, bundle, entity_id,
            )
            if background is not None:
                clean_payload["background"] = background
        document = build_materialized_scene_document(
            clean_payload,
            scene_id=scene_id,
            fallback_name=fallback_name,
            instance=instance,
            game_key=str(getattr(instance, "game_key", "") or ""),
        )
        tactical_scene.apply_op(
            instance,
            {"kind": "tactical_scene_create", "scene": document},
            expected_revision=tactical_scene.revision(instance),
        )
        created.append(scene_id)
    return created


def discard_completion_suggestion(instance: Any, node_id: str) -> None:
    """Remove one rejected narrator proposal through the adventure owner."""

    adventure_runtime_state.clear_completion_suggestion(instance, node_id)


def restore_completion_progress_before_image(
    instance: Any, before_progress: dict[str, Any],
) -> None:
    """Restore proposal state when rejected-proposal persistence fails."""

    adventure_runtime_state.replace_progress(instance, before_progress)


def initialize_adventure_run(
    dependencies: AdventureRuntimeDependencies, instance: Any,
) -> dict[str, Any]:
    """§6.5/§6.6：创建事务内的 v2 初始化（进度 + 原子世界种子）。

    调用方持有创建事务：本函数只改内存聚合（进度、世界状态），不做 save。
    任何失败都不会留下半个世界（种子物化是单次提交）或半个进度（进度在种子
    成功之后才写入）。
    """

    resolution = resolve_instance_adventure(dependencies, instance)
    if resolution is None:
        return {"ok": True, "initialized": False, "reason": "unbound"}
    graph = adventure_graph(resolution)
    if graph is None:
        # v1：走既有 campaign/ruleset 路径，行为不变。
        return {"ok": True, "initialized": False, "reason": "v1"}
    adventure_runtime_state.require_writable(instance)
    progress = new_progress(graph)
    from src.engine.investigation_seed import prepare_investigation

    try:
        initial = prepare_investigation(instance, resolution.bundle.adventure.get("investigation", {}))
    except (TypeError, ValueError) as exc:
        raise AdventureRuntimeError(f"invalid investigation seed: {exc}") from exc
    receipt = dependencies.materialize_world_seed(instance, resolution.bundle)
    if initial:
        instance.modules.update(initial)
    before_progress = deepcopy(adventure_runtime_state.progress(instance))
    before_scenes = tactical_scene.snapshot(instance)
    before_ruleset_state = deepcopy(ruleset_runtime.read_state(instance))
    try:
        adventure_runtime_state.replace_progress(instance, progress)
        _materialize_node_scenes(
            instance, resolution, graph, progress["active_nodes"], dependencies=dependencies,
        )
        if dependencies.milestone_hook is not None:
            listener = dependencies.milestone_hook(instance)
            if listener is not None:
                listener({"kind": "run_initialized"})
    except Exception:
        adventure_runtime_state.replace_progress(instance, before_progress)
        tactical_scene.restore(instance, before_scenes)
        ruleset_runtime.replace_state(instance, before_ruleset_state)
        raise
    return {
        "ok": True,
        "initialized": True,
        "adventure_id": graph.get("id"),
        "active_nodes": list(progress["active_nodes"]),
        "world_seed": dict(receipt),
    }


def initialize_adventure_new_run(
    dependencies: AdventureRuntimeDependencies, instance: Any,
) -> dict[str, Any]:
    """Initialization for a new run of an existing game (reset / restart).

    The persisted binding already records the package format.  A v1 binding
    never had graph progress, so it is not re-resolved here: restarting a v1
    game keeps working exactly as before even if its source is unavailable.
    v2 bindings go through the same step as game creation.
    """

    binding = getattr(instance, "adventure_binding", None)
    if not isinstance(binding, dict) or not binding.get("adventure_id"):
        return {"ok": True, "initialized": False, "reason": "unbound"}
    if str(binding.get("format") or "") != ADVENTURE_GRAPH_FORMAT_V2:
        return {"ok": True, "initialized": False, "reason": "v1"}
    return initialize_adventure_run(dependencies, instance)


def _apply_progress_events(
    progress: dict[str, Any], graph: dict[str, Any], events: list[dict[str, Any]],
    reached_milestones: list[str] | None = None,
) -> list[str]:
    activated: list[str] = []
    for event in events:
        kind = str(event.get("kind") or "")
        event_id = str(event.get("id") or "")
        if kind == "node_completed":
            activated.extend(complete_node(progress, graph, event_id))
        elif kind == "objective_completed":
            complete_objective(progress, event_id, graph=graph)
        elif kind == "milestone_reached":
            if complete_milestone(progress, event_id, graph=graph) and reached_milestones is not None:
                reached_milestones.append(event_id)
        else:  # pragma: no cover - validate_outcome 已封闭词表
            raise AdventureRuntimeError(f"progress event kind is invalid: {kind!r}")
    return activated


def complete_adventure_node(
    dependencies: AdventureRuntimeDependencies,
    instance: Any,
    node_id: str,
    *,
    recipient_uid: str = "",
    actor_uid: str = "",
    choice_id: str = "",
    automatic_choice: bool = False,
) -> dict[str, Any]:
    """§6.7：完成一个节点，在**一个权威事务**里执行它的 outcome 声明。

    顺序：校验 transition/progress → 准备 outcomes → 应用 world ops → 进度事件
    → 奖励 intent 出口；任一失败恢复进度与世界状态的 before-image（全有或全无）。

    exclusive 节点需要显式 ``choice_id``；``automatic_choice`` 仅供叙事者提议的
    引擎自动确认使用：分支在本事务内、节点后果落世界之后判定——玩家一致的
    ``choice_requests`` 优先，否则取 gates 唯一放行的分支。需要人来选（请求分歧
    或多个分支可行）时抛 ``ChoiceRequired`` 并整体回滚，叙事者不选路线。
    """

    resolution = resolve_instance_adventure(dependencies, instance)
    if resolution is None:
        raise AdventureRuntimeError("game has no bound adventure")
    graph = adventure_graph(resolution)
    if graph is None:
        raise AdventureRuntimeError("bound adventure is not an Adventure v2 graph")
    wanted = str(node_id or "")
    node = next(
        (item for item in graph.get("nodes", []) if item.get("id") == wanted), None,
    )
    if node is None:
        raise AdventureRuntimeError(f"node does not exist: {wanted!r}")

    adventure_runtime_state.require_writable(instance)
    progress = adventure_runtime_state.progress(instance)
    if not isinstance(progress, dict) or not progress.get("active_nodes"):
        if not isinstance(progress, dict) or not progress:
            raise AdventureRuntimeError("adventure progress is not initialized")
    # 先做只读的合法性检查：非法推进不得产生任何 world op 副作用。
    if wanted not in {str(item) for item in progress.get("active_nodes") or []}:
        raise ProgressError(
            f"node is not active: {wanted!r} "
            f"(active: {sorted(str(item) for item in progress.get('active_nodes') or [])})"
        )

    evaluator = (
        dependencies.rules_evaluator(instance)
        if callable(dependencies.rules_evaluator) else None
    )
    converter = (
        dependencies.reward_converter(instance)
        if callable(dependencies.reward_converter) else None
    )
    # 裸 ContentRef（``item:brass_key``）的默认来源**由 runtime 转换器决定**
    # （DNDMOD-03 知道本实例的 catalog 来源身份：owning module / adventure
    # local）。这里如果按**绑定的来源身份**（plugin/user/builtin）拼一个 source，
    # 既不属于 ContentRef 的 source 词表（core/module/adventure/world/...），又
    # 会盖掉 runtime 的正确默认值，让最自然的裸 ref 写法整体 fail closed。
    # 传空串 = 把"默认归属哪个来源"交回 runtime；显式来源的 ref 不受影响。
    content_source = ""
    # ① 准备 outcomes（纯声明层；未知类型/字段 fail closed）
    intents = outcomes_to_intents(
        node.get("on_complete"),
        reward_converter=converter,
        default_source=content_source,
        recipient_uid=recipient_uid,
    )
    if intents["reward_intents"] and dependencies.queue_reward_intents is None:
        raise AdventureRuntimeError(
            "item_reward or currency_reward outcome requires the authoritative reward sink"
        )
    if intents["reward_intents"]:
        # Carry node provenance on each reward intent so proposal idempotency is
        # scoped per source node (replays of the same completion deduplicate).
        intents["reward_intents"] = [
            {**intent, "source_node_id": wanted} for intent in intents["reward_intents"]
        ]

    before_progress = deepcopy(progress)
    before_world = deepcopy(getattr(instance, "world_state", None))
    # ``item_reward`` is queued by the Economy authority.  It is still part of
    # this aggregate transaction: a failed queue must not leave a pending
    # proposal behind after the graph/world changes have been compensated.
    before_economy = deepcopy(economy_state.state(instance))
    before_scenes = tactical_scene.snapshot(instance)
    before_ruleset_state = deepcopy(ruleset_runtime.read_state(instance))
    activated: list[str] = []
    try:
        # reveal 目标先核验存在性与载荷合法性，失败在任何副作用之前终止。
        fact_reveal_ops: list[dict[str, Any]] = []
        bundle = getattr(resolution, "bundle", resolution)
        handout_entities = (
            (bundle.entities or {}).get("handout", {})
            if bundle is not None and isinstance(getattr(bundle, "entities", None), Mapping)
            else {}
        )
        if intents["reveal_intents"]:
            from src.engine.world.read import world_facts

            facts = world_facts(getattr(instance, "world_state", None))
            for reveal in intents["reveal_intents"]:
                if reveal["kind"] == "handout":
                    entity = handout_entities.get(handout_entity_id(reveal["ref"]))
                    if not isinstance(entity, Mapping):
                        raise OutcomeError(
                            f"handout reveal target is missing: {reveal['ref']}"
                        )
                    if entity.get("image") is not None:
                        try:
                            validate_handout_image_path(entity["image"])
                        except ValueError as exc:
                            raise OutcomeError(str(exc)) from exc
                else:
                    fact = facts.get(reveal["ref"])
                    if not isinstance(fact, Mapping) or "value" not in fact:
                        raise OutcomeError(
                            f"fact reveal target does not exist: {reveal['ref']}"
                        )
                    fact_reveal_ops.append({
                        "op": "set_fact", "key": reveal["ref"],
                        "value": deepcopy(fact["value"]), "visibility": "public",
                    })
        # ② 节点完成的后果先落世界（§6.4/§6.7）：gate 评估必须看到本次完成的
        #    效果——"开锁 → 门开了 → 进入下一间"是同一时刻的因果顺序。
        world_summary: dict[str, Any] | None = None
        world_ops = [*intents["world_ops"], *fact_reveal_ops]
        if world_ops:
            from src.engine.world_state import apply_world_ops

            world_summary = apply_world_ops(instance, world_ops)
        # ③ 进度推进（含 gate 评估 → 开放合法后继）
        activated = complete_node(
            progress, graph, wanted, instance=instance, rules_evaluator=evaluator,
            choice_id=choice_id, automatic_choice=automatic_choice,
        )
        adventure_runtime_state.clear_completion_suggestion(instance, wanted)
        # ④ 进度事件（同一事务内）
        reached_milestones: list[str] = []
        activated.extend(_apply_progress_events(
            progress, graph, intents["progress_events"],
            reached_milestones=reached_milestones,
        ))
        if intents["reveal_intents"]:
            reveals_map = progress.get("reveals")
            if reveals_map is None:
                reveals_map = {}
                progress["reveals"] = reveals_map
            if not isinstance(reveals_map, dict):
                raise AdventureRuntimeError("adventure progress reveals slot is corrupt")
            round_number = progression_state.peek_round_value(instance)
            source_ref = (
                f"adventure:{bundle.manifest.adventure_id}"
                if bundle is not None and getattr(bundle, "manifest", None) is not None
                else ""
            )
            for reveal in intents["reveal_intents"]:
                record_reveal(
                    reveals_map, reveal, round_number=round_number,
                    node_id=wanted, source_ref=source_ref,
                )
        # ⑤ 奖励 intent 走既有权威出口（队列与席位校验由权威 sink 负责，失败整体回滚）
        queued_rewards = (
            dependencies.queue_reward_intents(instance, intents["reward_intents"])
            if intents["reward_intents"] and dependencies.queue_reward_intents
            else []
        )
        _materialize_node_scenes(
            instance, resolution, graph, activated, dependencies=dependencies,
        )
        if reached_milestones and dependencies.milestone_hook is not None:
            listener = dependencies.milestone_hook(instance)
            if listener is not None:
                listener({"kind": "milestones_reached", "milestone_ids": list(reached_milestones)})
        adventure_runtime_state.replace_progress(instance, progress)
    except (ProgressError, OutcomeError, AdventureRuntimeError):
        adventure_runtime_state.replace_progress(instance, before_progress)
        if before_world is not None:
            instance.world_state = before_world
        if before_economy is not None:
            economy_state.replace_state(instance, before_economy)
        tactical_scene.restore(instance, before_scenes)
        ruleset_runtime.replace_state(instance, before_ruleset_state)
        raise
    except Exception:
        adventure_runtime_state.replace_progress(instance, before_progress)
        if before_world is not None:
            instance.world_state = before_world
        if before_economy is not None:
            economy_state.replace_state(instance, before_economy)
        tactical_scene.restore(instance, before_scenes)
        ruleset_runtime.replace_state(instance, before_ruleset_state)
        raise

    return {
        "ok": True,
        "node_id": wanted,
        "choice_id": choice_id or str(
            progress.get("selected_choices", {}).get(wanted) or "",
        ),
        "activated_nodes": activated,
        "world_ops": len(intents["world_ops"]),
        "world_summary": world_summary,
        "progress_events": list(intents["progress_events"]),
        "reward_intents": list(intents["reward_intents"]),
        "queued_rewards": list(queued_rewards or []),
        "actor_uid": str(actor_uid or ""),
    }


def close_adventure_node(
    dependencies: AdventureRuntimeDependencies,
    instance: Any,
    node_id: str,
    *,
    outcome: str,
    reason: str,
    resolution_ref: str = "",
) -> dict[str, Any]:
    """R3b-4：GM 裁定 active 节点进入失败/关闭终态（与 completed 严格分离）。

    单一权威事务：只读校验 → ``on_close``（仅 world_op / progress_event /
    reveal，禁止发奖）→ ``close_node``（不调用 ``complete_node``、不激活后继）
    → 清除待确认完成提议；任一失败恢复全部 before-image。相同裁定的重放幂等。
    """

    if outcome not in CLOSURE_OUTCOMES:
        raise ProgressError(f"closure outcome is invalid: {outcome!r}")
    resolution = resolve_instance_adventure(dependencies, instance)
    if resolution is None:
        raise AdventureRuntimeError("game has no bound adventure")
    graph = adventure_graph(resolution)
    if graph is None:
        raise AdventureRuntimeError("bound adventure is not an Adventure v2 graph")
    wanted = str(node_id or "")
    node = next(
        (item for item in graph.get("nodes", []) if item.get("id") == wanted), None,
    )
    if node is None:
        raise AdventureRuntimeError(f"node does not exist: {wanted!r}")

    adventure_runtime_state.require_writable(instance)
    progress = adventure_runtime_state.progress(instance)
    if not isinstance(progress, dict) or not progress:
        raise AdventureRuntimeError("adventure progress is not initialized")
    existing = node_closure_record(progress, wanted)
    if existing is not None:
        return close_node(
            progress, graph, wanted, outcome=outcome, reason=reason,
            resolution_ref=resolution_ref,
        )

    intents = outcomes_to_intents(node.get("on_close"), default_source="")
    if intents["reward_intents"]:
        raise OutcomeError("on_close must not declare reward outcomes")

    before_progress = deepcopy(progress)
    before_world = deepcopy(getattr(instance, "world_state", None))
    before_economy = deepcopy(economy_state.state(instance))
    before_scenes = tactical_scene.snapshot(instance)
    before_ruleset_state = deepcopy(ruleset_runtime.read_state(instance))
    try:
        fact_reveal_ops: list[dict[str, Any]] = []
        bundle = getattr(resolution, "bundle", resolution)
        handout_entities = (
            (bundle.entities or {}).get("handout", {})
            if bundle is not None and isinstance(getattr(bundle, "entities", None), Mapping)
            else {}
        )
        if intents["reveal_intents"]:
            from src.engine.world.read import world_facts

            facts = world_facts(getattr(instance, "world_state", None))
            for reveal in intents["reveal_intents"]:
                if reveal["kind"] == "handout":
                    entity = handout_entities.get(handout_entity_id(reveal["ref"]))
                    if not isinstance(entity, Mapping):
                        raise OutcomeError(f"handout reveal target is missing: {reveal['ref']}")
                    if entity.get("image") is not None:
                        validate_handout_image_path(entity["image"])
                else:
                    fact = facts.get(reveal["ref"])
                    if not isinstance(fact, Mapping) or "value" not in fact:
                        raise OutcomeError(f"fact reveal target does not exist: {reveal['ref']}")
                    fact_reveal_ops.append({
                        "op": "set_fact", "key": reveal["ref"],
                        "value": deepcopy(fact["value"]), "visibility": "public",
                    })
        world_ops = [*intents["world_ops"], *fact_reveal_ops]
        world_summary: dict[str, Any] | None = None
        if world_ops:
            from src.engine.world_state import apply_world_ops

            world_summary = apply_world_ops(instance, world_ops)
        closed = close_node(
            progress, graph, wanted, outcome=outcome, reason=reason,
            world_ops=world_ops, resolution_ref=resolution_ref,
            round_number=progression_state.peek_round_value(instance),
            recorded_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        )
        adventure_runtime_state.clear_completion_suggestion(instance, wanted)
        reached_milestones: list[str] = []
        activated = _apply_progress_events(
            progress, graph, intents["progress_events"],
            reached_milestones=reached_milestones,
        )
        if activated or reached_milestones:
            raise OutcomeError("on_close must not activate nodes")
        if intents["reveal_intents"]:
            reveals_map = progress.get("reveals")
            if reveals_map is None:
                reveals_map = {}
                progress["reveals"] = reveals_map
            if not isinstance(reveals_map, dict):
                raise AdventureRuntimeError("adventure progress reveals slot is corrupt")
            source_ref = (
                f"adventure:{bundle.manifest.adventure_id}"
                if bundle is not None and getattr(bundle, "manifest", None) is not None
                else ""
            )
            for reveal in intents["reveal_intents"]:
                record_reveal(
                    reveals_map, reveal,
                    round_number=progression_state.peek_round_value(instance),
                    node_id=wanted, source_ref=source_ref,
                )
        adventure_runtime_state.replace_progress(instance, progress)
    except BaseException:
        adventure_runtime_state.replace_progress(instance, before_progress)
        if before_world is not None:
            instance.world_state = before_world
        if before_economy is not None:
            economy_state.replace_state(instance, before_economy)
        tactical_scene.restore(instance, before_scenes)
        ruleset_runtime.replace_state(instance, before_ruleset_state)
        raise

    return {
        "ok": True,
        "node_id": wanted,
        "outcome": outcome,
        "reason": str(reason or "").strip(),
        "resolution_ref": str(resolution_ref or ""),
        "idempotent": bool(closed.get("idempotent")),
        "closed_nodes": list(progress.get(CLOSED_NODES_KEY) or []),
        "world_ops": len(world_ops),
        "world_summary": world_summary,
        "progress_events": list(intents["progress_events"]),
        "reveal_intents": list(intents["reveal_intents"]),
    }


def request_adventure_choice(
    dependencies: AdventureRuntimeDependencies, instance: Any,
    node_id: str, choice_id: str, actor_uid: str,
) -> dict[str, Any]:
    """Record a player's own advisory choice; GM confirms the party outcome."""
    from src.adventures.gates import GateError, gates_satisfied

    if actor_uid not in instance.players:
        raise AdventureRuntimeError("choice requester is not a player in this game")
    from src.engine.player_control import submission_block
    control_error = submission_block(instance, actor_uid)
    if control_error:
        raise AdventureRuntimeError(control_error)
    resolution = resolve_instance_adventure(dependencies, instance)
    graph = adventure_graph(resolution) if resolution else None
    if graph is None:
        raise AdventureRuntimeError("game has no Adventure v2 graph")
    visible = project_graph_v2(graph)
    node = next((node for node in visible['nodes'] if node['id'] == node_id), None)
    progress = adventure_runtime_state.progress(instance)
    validate_choice_state(progress, graph)
    if not isinstance(progress, dict) or node_id not in progress.get('active_nodes', []):
        raise AdventureRuntimeError("choice node is not active")
    if not node or node.get('choice_mode') != 'exclusive' or not any(transition.get('choice_id') == choice_id for transition in node['transitions']):
        raise AdventureRuntimeError("choice is not available to this player")
    original = next(node for node in graph['nodes'] if node['id'] == node_id)
    transition = next(transition for transition in original['transitions'] if transition['choice_id'] == choice_id)
    try:
        evaluator = dependencies.rules_evaluator(instance) if dependencies.rules_evaluator else None
        open_choice = gates_satisfied(transition.get('conditions') or [], instance=instance, progress=progress, rules_evaluator=evaluator)
    except GateError:
        open_choice = False
    if not open_choice:
        raise AdventureRuntimeError("choice conditions are not satisfied")
    previous = progress.get('choice_requests', [])
    if not isinstance(previous, list) or len(previous) > 256 or any(not isinstance(row, dict) or set(row) != {'node_id', 'choice_id', 'actor_uid'} for row in previous):
        raise AdventureRuntimeError("saved choice requests are invalid")
    requests = [row for row in previous if not (row['node_id'] == node_id and row['actor_uid'] == actor_uid)]
    if len(requests) >= 256:
        raise AdventureRuntimeError("choice request limit reached")
    requests.append({'node_id': node_id, 'choice_id': choice_id, 'actor_uid': actor_uid})
    progress['choice_requests'] = requests
    return {'ok': True, 'node_id': node_id, 'choice_id': choice_id, 'actor_uid': actor_uid, 'pending_gm': True}


def _reevaluate_gates(
    dependencies: AdventureRuntimeDependencies, instance: Any, *, strict: bool,
) -> dict[str, Any]:
    """Open every completed node's successor whose gate is satisfied right now.

    Shared by the clock path (:func:`advance_adventure_world`) and the
    post-write sync (:func:`sync_adventure_gates`): the graph operation does
    not depend on why the state changed, only on what the state says now.
    """

    resolution = resolve_instance_adventure(dependencies, instance)
    if resolution is None:
        return {"ok": True, "advanced": False, "reason": "unbound"}
    graph = adventure_graph(resolution)
    if graph is None:
        return {"ok": True, "advanced": False, "reason": "v1"}
    adventure_runtime_state.require_writable(instance)
    progress = adventure_runtime_state.progress(instance)
    if not isinstance(progress, dict) or not progress:
        if strict:
            raise AdventureRuntimeError("adventure progress is not initialized")
        return {
            "ok": True, "advanced": False, "reason": "not_initialized",
            "activated_nodes": [],
        }
    validate_choice_state(progress, graph)

    # An ending freezes the adventure permanently. Keep this guard at the
    # world-sync authority boundary so gate re-evaluation cannot reopen nodes
    # after a reload or through another time/process advancement entry point.
    if ending_node_id(progress):
        progress["active_nodes"] = []
        progress["choice_requests"] = []
        return {"ok": True, "advanced": False, "reason": "ended", "activated_nodes": []}

    from src.adventures.gates import GateError, gates_satisfied

    active = list(progress.get("active_nodes") or [])
    completed = {str(item) for item in progress.get("completed_nodes") or []}
    nodes = {node["id"]: node for node in graph.get("nodes", [])}
    opened: list[str] = []
    for node_id in sorted(completed):
        node = nodes.get(node_id)
        if node is None:
            continue
        for transition in node.get("transitions", []):
            if node.get("choice_mode") == "exclusive":
                selected = progress.get("selected_choices", {}).get(node_id)
                if not selected:
                    raise AdventureRuntimeError("completed exclusive node has no recorded choice")
                if transition.get("choice_id") != selected:
                    continue
            target = str(transition.get("to") or "")
            if not target or target in active or target in completed:
                continue
            try:
                satisfied = gates_satisfied(
                    transition.get("conditions") or [],
                    instance=instance,
                    progress=progress,
                    rules_evaluator=(
                        dependencies.rules_evaluator(instance)
                        if callable(dependencies.rules_evaluator) else None
                    ),
                )
            except GateError:
                satisfied = False
            if not satisfied:
                continue
            active.append(target)
            opened.append(target)
            progress.setdefault("history", []).append({
                "kind": "node_activated", "id": target, "reason": "gate_satisfied",
            })
    if opened:
        before_progress = deepcopy(progress)
        before_scenes = tactical_scene.snapshot(instance)
        progress["active_nodes"] = active
        try:
            _materialize_node_scenes(
                instance, resolution, graph, opened, dependencies=dependencies,
            )
        except Exception:
            adventure_runtime_state.replace_progress(instance, before_progress)
            tactical_scene.restore(instance, before_scenes)
            raise
    return {"ok": True, "advanced": True, "activated_nodes": opened}


def sync_adventure_gates(
    dependencies: AdventureRuntimeDependencies, instance: Any,
) -> dict[str, Any]:
    """Re-evaluate completed-node transitions after any authoritative state write.

    ``active_nodes`` must not lag behind the state gates read.  Time advancing
    is only one writer of that state: scene revisions, travel landings and
    planner state mutations also write facts without moving the clock.  Every
    such transaction calls this afterwards so a gate that just became true
    opens its successor in the same commit.

    Idempotent.  Unbound games, v1 graphs, an ending and an uninitialized
    progress are no-ops.
    """

    return _reevaluate_gates(dependencies, instance, strict=False)


def advance_adventure_world(
    dependencies: AdventureRuntimeDependencies, instance: Any,
) -> dict[str, Any]:
    """§6.8：逻辑时间推进（进程 due_at 结算）后重新评估 gate。

    GM 的秘密进程（例如 ``start_process`` 的 due_at）由 engine 在时间推进时结算为
    ``completed``；本函数随后重新评估**已完成节点**的出边，把现在才满足 gate 的
    后继节点开放——这正是"进程完成后公开后果"的表达方式（不发明新字段：
    gate 词表已有 ``world.process_status``，后继节点的 ``on_complete`` 声明后果）。

    幂等：已 active / 已完成的目标是 no-op；无 v2 绑定时直接返回。与
    :func:`sync_adventure_gates` 是同一操作，仅在 progress 未初始化时保留
    fail-closed 的报错。
    """

    return _reevaluate_gates(dependencies, instance, strict=True)


__all__ = [
    "AdventureRuntimeDependencies",
    "AdventureRuntimeError",
    "advance_adventure_world",
    "sync_adventure_gates",
    "adventure_graph",
    "capture_completion_before_image",
    "close_adventure_node",
    "complete_adventure_node",
    "discard_completion_suggestion",
    "initialize_adventure_new_run",
    "initialize_adventure_run",
    "restore_completion_before_image",
    "resolve_instance_adventure",
    "request_adventure_choice",
    "restore_completion_progress_before_image",
]
