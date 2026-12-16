"""S10 片 ②：显式续走（``travel.resume``）与场景耗时的唯一结算口。

停点（``journey.halt``）是一个开放场景，不是快照。没有任何自动路径会
把它关掉：战斗结束、检定成功、叙事信号、``encounter.dismiss`` 都只清自己
那一份，队伍仍然站在场景里。结束它只有一条路——GM 的显式 ``travel.resume``：

1. 关场景（``status: closed``）并结算 ``halt.scene_minutes``（已关则 0）；
2. 从 ``halt.at_ref`` 续走剩下的路（默认 ``halt.destination``，可改道）；
3. 新一程是普通一程：``resolve_travel`` + ``roll_leg``，可能又在路上停下。

``transport`` / ``pace`` 用停点里记的，客户端改不动。是否接受默认目的地
由重算的分钟数与 ``halt.remaining_minutes`` 是否一致决定（``halt_stale``）。
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.exploration.halted import MAX_SCENE_MINUTES, current_halt
from src.rulesets.dnd2024.exploration.journey import (
    LegRoll,
    TravelPlan,
    TravelRefusal,
    resolve_travel,
)
from src.rulesets.events import EventBatchError

TRAVEL_RESUME_INTENT_TYPE = "travel.resume"
TRAVEL_RESUMED_EVENT_TYPE = "dnd2024.travel.resumed"


def halted_journey(instance: Any) -> dict[str, Any] | None:
    """The journey's halt as persisted, read without materializing state."""

    return current_halt(ruleset_runtime.read_state(instance))


def ensure_not_halted(instance: Any) -> None:
    """Ordinary travel has no meaning while a halt stands."""

    if halted_journey(instance) is not None:
        raise TravelRefusal("journey_halted")


def validate_resume(
    instance: Any, intent: Mapping[str, Any], context: Any,
) -> str | None:
    """The refusal message for an un-runnable resume, or ``None``."""

    try:
        _resume_plan(instance, intent, context)
    except TravelRefusal as exc:
        return str(exc)
    return None


def resume_travel(
    instance: Any,
    intent: dict[str, Any],
    context: Any,
    rng: Any,
    roll_leg: Callable[[Any, TravelPlan, Any], LegRoll],
    batch_of: Callable[..., dict[str, Any]],
) -> dict[str, Any]:
    """Resolve one explicit resume into the batch and leg summary."""

    try:
        plan, settled, halt = _resume_plan(instance, intent, context)
    except TravelRefusal as exc:
        return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
    leg = roll_leg(instance, plan, rng)
    new_halt = dict(leg.halt) if isinstance(leg.halt, Mapping) else None
    if new_halt is not None:
        edge = plan.edge_at(int(new_halt.get("at", 0) or 0))
        if edge is not None:
            new_halt["edge"] = edge
    expected = int(intent["expected_version"])
    intent_id = str(intent.get("intent_id") or "")
    submitted_by = str(intent.get("submitted_by") or "")
    raw_scene = halt.get("scene")
    scene: Mapping[str, Any] = raw_scene if isinstance(raw_scene, Mapping) else {}
    resumed_event = {
        "type": TRAVEL_RESUMED_EVENT_TYPE,
        "actor_id": plan.actor_id,
        "occurrence_id": str(scene.get("occurrence_id") or ""),
        "scene_minutes": settled,
        "at_ref": str(halt.get("at_ref") or ""),
        "destination": plan.destination,
        "submitted_by": submitted_by,
    }
    events = [
        {
            "type": "intent.submitted", "intent_type": TRAVEL_RESUME_INTENT_TYPE,
            "actor_id": plan.actor_id, "submitted_by": submitted_by,
        },
        resumed_event,
        plan.event(
            rolled=leg.rolled, triggered=leg.triggered, halt=new_halt,
            scene_minutes=leg.scene_minutes, world_ops=leg.world_ops,
            trigger=leg.trigger,
        ),
    ]
    return {
        "ok": True,
        "events": events,
        "event_batch": batch_of(
            intent, intent_id, expected, events, TRAVEL_RESUME_INTENT_TYPE,
        ),
        "travel": {
            "from_ref": plan.origin,
            "to_ref": plan.destination,
            "route": list(plan.route),
            "minutes": int(new_halt["at"]) if new_halt is not None else plan.minutes,
            "segments": plan.segments,
            "destination_marker": plan.marker,
            "rolled": leg.rolled,
            "triggered": leg.triggered,
            "halt": new_halt,
            # 新一程和普通一程一样会过营地：几何必须跟着回执走，组合根才能
            # 把走完的营地换成一次长休（与 ``resolve_intent`` 的摘要同形）。
            "camps": [list(span) for span in plan.camps],
            # 这次续走一并结算的是停点场景的耗时（新一程若又停下，它的场景
            # 耗时走新回执的 ``dnd2024.travel.completed.scene_minutes``）。
            "scene_minutes": settled,
            "world_ops": [dict(op) for op in leg.world_ops],
            "trigger": dict(leg.trigger) if leg.trigger is not None else None,
        },
    }


def _resume_plan(
    instance: Any, intent: Mapping[str, Any], context: Any,
) -> tuple[TravelPlan, int, dict[str, Any]]:
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if not gm_uid or str(intent.get("submitted_by") or "") != gm_uid:
        raise TravelRefusal("only the GM can resume a journey")
    for key in ("transport", "pace"):
        if key in intent:
            raise TravelRefusal("travel.resume does not choose transport or pace")
    actor = str(intent.get("actor_id") or "")
    seat = actor.removeprefix("player:")
    players = getattr(instance, "players", {}) or {}
    if not actor.startswith("player:") or not seat or seat not in players:
        raise TravelRefusal("travel.resume requires a party member")
    halt = halted_journey(instance)
    if halt is None:
        raise TravelRefusal("no_journey_halt")
    if context is None:
        raise TravelRefusal("travel_unavailable")
    network = context.network
    origin = str(halt.get("at_ref") or "").strip()
    default_destination = str(halt.get("destination") or "").strip()
    requested = str(intent.get("destination") or "").strip()
    destination = requested or default_destination
    if not destination:
        raise TravelRefusal("destination_required")
    if origin not in network.nodes:
        raise TravelRefusal("halt_stale", at_ref=origin)
    if destination not in network.nodes:
        if requested and destination != default_destination:
            raise TravelRefusal("unknown_location", location=destination)
        raise TravelRefusal("halt_stale", destination=destination)
    edge = halt.get("edge")
    resume: dict[str, Any] | None = None
    if isinstance(edge, Mapping):
        head = str(edge.get("from") or "")
        tail = str(edge.get("to") or "")
        if head != origin or not tail or network.edge_between(head, tail) is None:
            raise TravelRefusal("halt_stale", edge=head)
        resume = {
            "from": head, "to": tail, "walked_miles": edge.get("walked_miles"),
        }
    transport = str(halt.get("transport") or "foot")
    pace = str(halt.get("pace") or "normal")
    raw_scene = halt.get("scene")
    scene: Mapping[str, Any] = raw_scene if isinstance(raw_scene, Mapping) else {}
    # 关场景的事件按 ``occurrence_id`` 对账：没有它的停点关不掉，宁可在这里
    # 拒绝，也不要推进了世界之后才让 reducer 把整笔事务掀掉。
    if not str(scene.get("occurrence_id") or "").strip():
        raise TravelRefusal("halt_stale", scene="missing")
    raw_scene_minutes = halt.get("scene_minutes")
    if raw_scene_minutes is not None and (
        isinstance(raw_scene_minutes, bool)
        or not isinstance(raw_scene_minutes, int)
        or not 0 <= raw_scene_minutes <= MAX_SCENE_MINUTES
    ):
        raise TravelRefusal("halt_stale", scene_minutes=raw_scene_minutes)
    settled = (
        int(raw_scene_minutes or 0)
        if str(scene.get("status") or "") == "open" else 0
    )
    # ``context.start_minutes`` 已经是出发时刻（组合根把停点欠下的场景时间加进
    # 去了，与预览/裁决共用同一个数）；这里再加一次 ``settled`` 会把同一笔账
    # 算两遍、把跨午夜的段数抬高一档。
    walk_context = replace(context, origin=origin, resume=resume)
    plan = resolve_travel(
        instance,
        {
            "actor_id": actor,
            "destination": destination,
            "transport": transport,
            "pace": pace,
        },
        walk_context,
    )
    if destination == default_destination:
        remaining = halt.get("remaining_minutes")
        if isinstance(remaining, bool) or not isinstance(remaining, int) or remaining < 0:
            raise TravelRefusal("halt_stale", remaining_minutes=remaining)
        if int(plan.minutes) != remaining:
            raise TravelRefusal(
                "halt_stale", minutes=int(plan.minutes), remaining=remaining,
            )
    return plan, settled, halt


def apply_travel_resumed(snapshot: dict[str, Any], event: Mapping[str, Any]) -> None:
    """Close the scene a resume ended and zero the cost it just settled.

    A closed scene is idempotent here (a revoked scene is already closed with
    zero cost).  A pending encounter request pointing at the same occurrence was
    asking about a scene that no longer stands, so it is cleared with it.
    """

    state = snapshot.setdefault("ruleset_state", {})
    journey = state.get("journey")
    halt = journey.get("halt") if isinstance(journey, Mapping) else None
    if not isinstance(halt, dict):
        raise EventBatchError("travel.resumed requires a journey halt")
    scene = halt.get("scene")
    if not isinstance(scene, dict):
        raise EventBatchError("travel.resumed requires a journey scene")
    occurrence = str(event.get("occurrence_id") or "")
    if not occurrence or str(scene.get("occurrence_id") or "") != occurrence:
        raise EventBatchError("travel.resumed occurrence does not match the halt scene")
    scene_minutes = event.get("scene_minutes")
    if (
        isinstance(scene_minutes, bool)
        or not isinstance(scene_minutes, int)
        or not 0 <= scene_minutes <= MAX_SCENE_MINUTES
    ):
        raise EventBatchError("travel.resumed scene minutes are invalid")
    scene["status"] = "closed"
    halt["scene_minutes"] = 0
    if isinstance(journey, dict):
        journey["scene_minutes"] = 0
    request = state.get("encounter_request")
    if (
        isinstance(request, dict)
        and str(request.get("encounter_instance_id") or "")
        == f"wilderness:{occurrence}"
    ):
        state.pop("encounter_request", None)


__all__ = [
    "TRAVEL_RESUMED_EVENT_TYPE",
    "TRAVEL_RESUME_INTENT_TYPE",
    "apply_travel_resumed",
    "ensure_not_halted",
    "halted_journey",
    "resume_travel",
    "validate_resume",
]
