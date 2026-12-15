"""S10 片 ③：人类 GM 对开放随机场景的撤销与替换（留痕、不回滚）。

停点上的开放场景只能由 GM 显式处理：``travel.resume`` 关掉它并续走；
``scene.revoke`` 只把它标记为不再成立；``scene.replace`` 再按同一张合成表
重掷一行换掉它。两条修订路径都是**专用服务的世界事务**，不是意图类型：
它们不进意图词表、不进可用动作面，Agent 的通用提交入口也够不到。

修订只回答"这个场景现在是什么"，**不回滚**任何已经发生的事：时钟、里程、
已经写下的世界事实、战斗与伤害都保留。账本事件是权威记录——谁（operator）、
原 occurrence、原因与（替换的）结果都在事件里；重放账本时 reducer 只照着
事件里记下的结果改快照，绝不重掷骰子。
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any
from uuid import uuid4

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.encounters.events import (
    EventTableError,
    sample_replacement,
)
from src.rulesets.dnd2024.encounters.rhythm import party_pulse
from src.rulesets.dnd2024.exploration.event_tables import choose_event_table
from src.rulesets.dnd2024.exploration.halted import MAX_SCENE_MINUTES, current_halt
from src.rulesets.dnd2024.exploration.journey import (
    TravelRefusal,
    party_sheets,
    remember_seen_row,
    seen_row_ids,
    travel_context,
)
from src.rulesets.events import EventBatchError, stable_batch_id

SCENE_REVOKE_INTENT_TYPE = "scene.revoke"
SCENE_REPLACE_INTENT_TYPE = "scene.replace"
SCENE_REVISION_INTENT_TYPES = frozenset({
    SCENE_REVOKE_INTENT_TYPE, SCENE_REPLACE_INTENT_TYPE,
})
SCENE_REVOKED_EVENT_TYPE = "dnd2024.journey.scene.revoked"
SCENE_REPLACED_EVENT_TYPE = "dnd2024.journey.scene.replaced"
SCENE_REVISION_EVENT_TYPES = frozenset({
    SCENE_REVOKED_EVENT_TYPE, SCENE_REPLACED_EVENT_TYPE,
})

_ACTION_TYPES = {
    "revoke": SCENE_REVOKE_INTENT_TYPE,
    "replace": SCENE_REPLACE_INTENT_TYPE,
}


def _refusal(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "code": code, "error_code": code, "error": message}


def resolve_revision(
    engine: Any,
    instance: Any,
    action: str,
    request: Mapping[str, Any],
    rng: Any,
) -> dict[str, Any]:
    """Plan one revoke or replace without writing anything.

    The replacement row is rolled here, with the RNG the service handed in, and
    recorded inside the event so a later replay never rolls again.  ``engine``
    is the exploration engine that owns the bundle, the content chain and the
    travel context.
    """

    intent_type = _ACTION_TYPES.get(str(action))
    event_type = (
        SCENE_REVOKED_EVENT_TYPE if action == "revoke"
        else SCENE_REPLACED_EVENT_TYPE if action == "replace" else ""
    )
    if intent_type is None or not event_type:
        return _refusal("unknown_scene_action", f"unknown scene action: {action!r}")
    if not isinstance(request, Mapping):
        return _refusal("INVALID_INTENT", "scene revision request must be an object")
    occurrence = str(request.get("occurrence_id") or "").strip()
    if not occurrence:
        return _refusal("occurrence_required", "occurrence_id is required")
    operator = str(request.get("operator") or "").strip()
    if not operator:
        return _refusal("operator_required", "operator is required")
    reason = str(request.get("reason") or "")
    intent_id = str(request.get("intent_id") or "").strip()
    if not intent_id:
        intent_id = f"scene-{action}:{uuid4()}"
    intent = {
        "intent_id": intent_id,
        "type": intent_type,
        "occurrence_id": occurrence,
        "operator": operator,
        "reason": reason,
    }
    state = ruleset_runtime.read_state(instance)
    current_version = int(
        (state.get("version") if isinstance(state, Mapping) else 0) or 0
    )
    expected = request.get("expected_version")
    if expected is None:
        expected = current_version
    if isinstance(expected, bool) or not isinstance(expected, int):
        return _refusal("INVALID_INTENT", "expected_version must be an integer")
    # Replay before validation, like the exploration engine: a genuine retry of
    # a revision already in the ledger returns its original receipt (no RNG, no
    # stale-scene refusal) because the first run already closed or replaced the
    # scene; a reused intent_id with any different content is a hard conflict.
    prior = next(
        (
            entry for entry in ruleset_runtime.read_event_ledger(instance)
            if str(entry.get("intent_id") or "") == intent_id
        ),
        None,
    )
    if prior is not None:
        if str(prior.get("batch_id") or "") != stable_batch_id(intent, expected):
            return _refusal(
                "INTENT_ID_CONFLICT",
                "intent_id was already used for a different batch",
            )
        return {
            "ok": True,
            "replayed": True,
            "events": deepcopy(prior.get("events") or []),
            "event_batch": deepcopy(prior),
        }
    halt = current_halt(state)
    if halt is None:
        return _refusal("no_journey_halt", "there is no journey halt to revise")
    raw_scene = halt.get("scene")
    scene: Mapping[str, Any] = raw_scene if isinstance(raw_scene, Mapping) else {}
    if str(scene.get("occurrence_id") or "") != occurrence:
        return _refusal("scene_stale", "occurrence_id does not match the halt scene")
    if str(scene.get("status") or "") != "open":
        return _refusal("scene_not_open", "the scene is not open")
    source = str(scene.get("source") or "")
    if not source.startswith("random:"):
        return _refusal("scene_not_random", "only a random scene can be revised")
    if expected != current_version:
        return _refusal(
            "INVALID_INTENT",
            f"state version conflict: expected {expected}, current {current_version}",
        )

    world_ops: list[dict[str, Any]] = []
    replacement: dict[str, Any] | None = None
    roll: int | None = None
    if action == "replace":
        context = travel_context(getattr(engine, "travel", None))
        if context is None:
            return _refusal("travel_unavailable", "this game has no map to re-roll on")
        try:
            choice = choose_event_table(engine.bundle, context, engine.content)
        except TravelRefusal as exc:
            return _refusal(exc.code, str(exc))
        table = choice.table
        if table is None:
            return _refusal("no_replacement_scene", "no encounter table answers this road")
        environment = str(choice.environment or "").strip() or table.default_environment()
        levels = party_pulse(party_sheets(instance)).levels
        tier = table.tier_for_levels(levels)
        if not environment or not tier or environment not in table.environments:
            return _refusal(
                "no_replacement_scene",
                "the encounter table cannot answer this party",
            )
        # The time of day is the one recorded when this scene was drawn: the
        # clock-derived ``start_minutes`` is the departure time after the open
        # scene's cost, not the moment the row was rolled. A stop from an old
        # save with no recorded night stays ``None`` rather than guessing day.
        recorded_night = scene.get("night")
        night = recorded_night if isinstance(recorded_night, bool) else None
        try:
            roll, sampled = sample_replacement(
                table, environment, tier, rng,
                night=night,
                exclude=(str(scene.get("id") or ""),),
                seen=seen_row_ids(state.get("journey")),
            )
        except EventTableError as exc:
            return _refusal("no_replacement_scene", str(exc))
        number = _replacement_count(instance) + 1
        new_occurrence = f"random:{int(halt.get('at') or 0)}:replace:{number}:{sampled.id}"
        new_source = f"random:{sampled.id}"
        world_ops = [dict(op) for op in sampled.ops]
        replacement = {
            "occurrence_id": new_occurrence,
            "source": new_source,
            "id": sampled.id,
            "premise": sampled.premise,
            "present": [dict(item) for item in sampled.present],
            # 地形与天色跟着场景走：开战选图与昼夜都读这两个字段，不能只留在被换下的旧场景里。
            "terrain": environment,
            "night": night,
            "minutes": int(sampled.minutes),
            "world_ops": [dict(op) for op in world_ops],
            "roll": int(roll),
        }
        event: dict[str, Any] = {
            "type": event_type,
            "occurrence_id": occurrence,
            "source": source,
            "row_id": str(scene.get("id") or ""),
            "operator": operator,
            "reason": reason,
            "replacement": replacement,
        }
        resulting_scene = {
            "occurrence_id": new_occurrence,
            "source": new_source,
            "id": sampled.id,
            "premise": sampled.premise,
            "present": [dict(item) for item in sampled.present],
            "terrain": environment,
            "night": night,
            "status": "open",
        }
    else:
        event = {
            "type": event_type,
            "occurrence_id": occurrence,
            "source": source,
            "row_id": str(scene.get("id") or ""),
            "operator": operator,
            "reason": reason,
            "at_ref": str(halt.get("at_ref") or ""),
            "at": int(halt.get("at") or 0),
        }
        resulting_scene = {**dict(scene), "status": "closed"}

    batch = {
        "batch_id": stable_batch_id(intent, expected),
        "intent_id": intent_id,
        "intent_type": intent_type,
        "expected_version": expected,
        "result_version": expected + 1,
        "events": [event],
        "source_ref": "srd-5.2.1:p24-p27:playing-the-game",
    }
    return {
        "ok": True,
        "events": [event],
        "event_batch": batch,
        "world_ops": world_ops,
        "revision": {
            "action": action,
            "occurrence_id": occurrence,
            "operator": operator,
            "reason": reason,
            "scene": resulting_scene,
            "roll": roll,
        },
    }


def _replacement_count(instance: Any) -> int:
    """How many replacements this halt has already recorded in the ledger."""

    entries = ruleset_runtime.read_event_ledger(instance)
    start = 0
    for index, entry in enumerate(entries):
        events = entry.get("events")
        if isinstance(events, list) and any(
            isinstance(event, Mapping)
            and event.get("type") == "dnd2024.travel.completed"
            for event in events
        ):
            start = index + 1
    count = 0
    for entry in entries[start:]:
        events = entry.get("events")
        if not isinstance(events, list):
            continue
        for event in events:
            if (
                isinstance(event, Mapping)
                and event.get("type") == SCENE_REPLACED_EVENT_TYPE
            ):
                count += 1
    return count


def apply_scene_revision_event(
    snapshot: dict[str, Any], event: Mapping[str, Any],
) -> None:
    """Dispatch one persisted revision event onto the snapshot."""

    event_type = str(event.get("type") or "")
    if event_type == SCENE_REVOKED_EVENT_TYPE:
        apply_scene_revoked(snapshot, event)
        return
    if event_type == SCENE_REPLACED_EVENT_TYPE:
        apply_scene_replaced(snapshot, event)
        return
    raise EventBatchError(f"unsupported scene revision event: {event_type}")


def _open_scene_of(
    snapshot: dict[str, Any], event: Mapping[str, Any], what: str,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    state = snapshot.setdefault("ruleset_state", {})
    journey = state.get("journey")
    halt = journey.get("halt") if isinstance(journey, Mapping) else None
    if not isinstance(halt, dict):
        raise EventBatchError(f"{what} requires a journey halt")
    scene = halt.get("scene")
    if not isinstance(scene, dict):
        raise EventBatchError(f"{what} requires a journey scene")
    occurrence = str(event.get("occurrence_id") or "")
    if not occurrence or str(scene.get("occurrence_id") or "") != occurrence:
        raise EventBatchError(f"{what} occurrence does not match the halt scene")
    if str(scene.get("status") or "") != "open":
        raise EventBatchError(f"{what} requires an open scene")
    return state, halt, scene


def _clear_pending_request(state: dict[str, Any], occurrence: str) -> None:
    request = state.get("encounter_request")
    if (
        isinstance(request, dict)
        and str(request.get("encounter_instance_id") or "")
        == f"wilderness:{occurrence}"
    ):
        state.pop("encounter_request", None)


def apply_scene_revoked(snapshot: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Close the scene without charging its minutes; keep every world fact."""

    state, halt, scene = _open_scene_of(snapshot, event, "scene.revoked")
    occurrence = str(event.get("occurrence_id") or "")
    scene["status"] = "closed"
    halt["scene_minutes"] = 0
    # 停点欠下的场景时间同时记在 journey 顶层，读它的是续走/预览的出发钟点；
    # 撤销免收这笔账，两处必须一起归零。
    journey = state.get("journey")
    if isinstance(journey, dict):
        journey["scene_minutes"] = 0
    _clear_pending_request(state, occurrence)
    remember_seen_row(journey, event.get("row_id"))


def apply_scene_replaced(snapshot: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Swap the open scene for the recorded replacement; never reroll."""

    state, halt, _scene = _open_scene_of(snapshot, event, "scene.replaced")
    occurrence = str(event.get("occurrence_id") or "")
    raw = event.get("replacement")
    if not isinstance(raw, Mapping):
        raise EventBatchError("scene.replaced requires a replacement")
    new_scene, minutes = _replacement_scene(raw)
    if new_scene["occurrence_id"] == occurrence:
        raise EventBatchError("scene.replaced must open a different occurrence")
    halt["scene"] = new_scene
    halt["scene_minutes"] = minutes
    _clear_pending_request(state, occurrence)
    journey = state.get("journey")
    # 新场景的耗时是这笔账的新数目：顶层 ``scene_minutes`` 是续走/预览读的那份。
    if isinstance(journey, dict):
        journey["scene_minutes"] = minutes
    remember_seen_row(journey, event.get("row_id"))
    remember_seen_row(journey, new_scene.get("id"))


def _replacement_scene(raw: Mapping[str, Any]) -> tuple[dict[str, Any], int]:
    occurrence = str(raw.get("occurrence_id") or "").strip()
    scene_id = str(raw.get("id") or "").strip()
    premise = str(raw.get("premise") or "").strip()
    if not occurrence or not scene_id or not premise:
        raise EventBatchError("scene.replaced replacement is incomplete")
    source = str(raw.get("source") or "").strip() or f"random:{scene_id}"
    if not source.startswith("random:"):
        raise EventBatchError("scene.replaced replacement source is invalid")
    raw_present = raw.get("present")
    if not isinstance(raw_present, list):
        raise EventBatchError("scene.replaced present must be an array")
    present: list[dict[str, Any]] = []
    for entry in raw_present:
        if not isinstance(entry, Mapping):
            raise EventBatchError("scene.replaced present entry must be an object")
        creature = str(entry.get("creature_id") or "").strip()
        count = entry.get("count")
        if not creature:
            raise EventBatchError("scene.replaced present entry has no creature")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise EventBatchError("scene.replaced present count is invalid")
        present.append({"creature_id": creature, "count": count})
    minutes = raw.get("minutes")
    if (
        isinstance(minutes, bool)
        or not isinstance(minutes, int)
        or not 0 <= minutes <= MAX_SCENE_MINUTES
    ):
        raise EventBatchError("scene.replaced minutes are invalid")
    ops = raw.get("world_ops")
    if not isinstance(ops, list) or any(not isinstance(op, Mapping) for op in ops):
        raise EventBatchError("scene.replaced world_ops must be an array of objects")
    if "roll" in raw:
        roll = raw.get("roll")
        if isinstance(roll, bool) or not isinstance(roll, int) or not 1 <= roll <= 100:
            raise EventBatchError("scene.replaced roll is invalid")
    # 停点场景块的两个既有字段（见 ``halted.py``）：缺失与空值同义，但类型错就是坏账本。
    terrain = raw.get("terrain")
    if terrain is not None and not isinstance(terrain, str):
        raise EventBatchError("scene.replaced terrain is invalid")
    night = raw.get("night")
    if night is not None and not isinstance(night, bool):
        raise EventBatchError("scene.replaced night is invalid")
    return {
        "occurrence_id": occurrence,
        "source": source,
        "id": scene_id,
        "premise": premise,
        "present": present,
        "terrain": str(terrain or ""),
        "night": night,
        "status": "open",
    }, minutes


__all__ = [
    "SCENE_REPLACED_EVENT_TYPE",
    "SCENE_REPLACE_INTENT_TYPE",
    "SCENE_REVISION_EVENT_TYPES",
    "SCENE_REVISION_INTENT_TYPES",
    "SCENE_REVOKED_EVENT_TYPE",
    "SCENE_REVOKE_INTENT_TYPE",
    "apply_scene_replaced",
    "apply_scene_revoked",
    "apply_scene_revision_event",
    "resolve_revision",
]
