"""Travelling as one transaction: resolve the leg, then write it once.

The ruleset decides *what* the leg is; this module is the only place that
writes it.  Two authorities are involved and they are not the same container:

* the world owns the clock, the party's position and the process record;
* the ruleset owns ``journey`` (the leg the encounter gate reads).

They are written in that order because ``apply_event_batch`` bumps the ruleset
version.  A failure after that bump would need a ruleset rollback, which is
deeper and easier to get wrong than restoring one ``world_state`` snapshot.

This module deliberately names no D&D 2024 symbol -- no import, no event type.
The generic backend must reach a concrete ruleset through the runtime object,
the same way ``ruleset_rest`` does; a concrete import here would be recorded as
new debt against an empty baseline.  What it needs from the resolution is the
``travel`` summary the runtime returns, which is plain numbers and ids.
"""

from __future__ import annotations

import inspect
import random
from collections.abc import Awaitable, Callable, Sequence
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import uuid4

from src.engine.modules import adventure_runtime_state, ruleset_runtime
from src.engine.world.read import fact_value
from src.engine.world_events import advance_game_time
from src.engine.world_legality import actor_location_fact_key, edge_known_fact_key
from src.engine.world_state import (
    apply_ops_to_state,
    apply_world_ops,
    clock_from_minutes,
    clock_to_minutes,
    world_clock,
)
from src.webui.map_domain import travel_map
from src.webui.services import maps

#: The process kind recorded for a walk.  A generic word on purpose: the world
#: stores free-form canonical ids and must not learn a ruleset vocabulary.
PROCESS_KIND = "party_travel"

#: Where a pending journey waits for a verdict.  A session, not a world fact:
#: the world has no vocabulary for "somebody asked to go somewhere", and the
#: rest flow already keeps its own session in the same slot.
TRAVEL_REQUEST_KEY = "travel_request"

REQUEST_PENDING = "pending"
REQUEST_REJECTED = "rejected"


@dataclass(frozen=True)
class TravelDependencies:
    """What the live entry points need from the composition root.

    The facade passes its own objects through rather than this module reaching
    for them: the map a game is showing and the runtime bound to its save are
    both facade facts, and duplicating that lookup here would let the panel and
    the walk disagree about which map they are on.
    """

    map_dependencies: Any
    load_rule_for_game: Callable[[Any], Any | None]
    ruleset_registry: Any
    save_instance: Callable[[Any], Awaitable[None]]
    #: The scenes the bound Adventure promises on this route, if the facade can
    #: resolve them.  Injected rather than imported: which package a save is
    #: bound to is a composition-root fact, and this service must not grow a
    #: second opinion about it.
    scheduled_presets: Callable[[Any], Sequence[Mapping[str, Any]]] | None = None
    # 时间推进之后的域侧总反应。旅行是唯一一次把时钟推好几天的路径，
    # 不为它接这一条，营地里的苏醒与门禁都不会发生。
    after_time_step: Callable[[Any], Any] | None = None
    #: 「营地走完就承载一次长休」的规划器，由组装层注入具体 ruleset 实现。
    #: 本模块不认识「长休」这个说法：营地是时间，换成恢复是规则的事。
    plan_camp_rests: Callable[..., dict[str, Any]] | None = None


def read_travel_request(instance: Any) -> dict[str, Any] | None:
    """The waiting journey, or ``None``.  Never repairs or materializes state."""

    raw = ruleset_runtime.read_state(instance).get(TRAVEL_REQUEST_KEY)
    return dict(raw) if isinstance(raw, Mapping) else None


async def options_live(
    dependencies: TravelDependencies,
    game_key: str,
    uid: str,
    is_gm: bool,
    *,
    transport: str = "foot",
    pace: str = "normal",
) -> dict[str, Any]:
    """Read-only journey options for one seat."""

    instance = _instance(dependencies, game_key)
    if instance is None:
        return _no_game()
    runtime = _runtime(dependencies, instance)
    if runtime is None:
        return _no_runtime()
    return travel_options(
        instance, uid, runtime, _travel_parts(dependencies, instance),
        transport=transport, pace=pace, is_gm=is_gm,
    )


async def request_live(
    dependencies: TravelDependencies,
    game_key: str,
    uid: str,
    is_gm: bool,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """A seat asks to walk; the GM's ask is the verdict, so it executes."""

    instance = _instance(dependencies, game_key)
    if instance is None:
        return _no_game()
    runtime = _runtime(dependencies, instance)
    if runtime is None:
        return _no_runtime()
    blocked = _write_blocked(instance)
    if blocked is not None:
        return blocked
    intent = {
        **{key: body[key] for key in ("destination", "transport", "pace") if key in body},
        "type": "exploration.travel",
        "submitted_by": uid,
        # GM 提交时是替某个座位执行；不指定就是 GM 自己，而 GM 通常不在
        # 地图上，那会得到一条诚实的 ``no_known_location``，而不是从第一个
        # 玩家脚下出发。
        "actor_id": str(body.get("actor_id") or f"player:{uid}"),
    }
    result = request_travel(
        instance, runtime, intent, _travel_parts(dependencies, instance),
        _rng(), is_gm=is_gm, operation_id=str(body.get("operation_id") or ""),
        advance_adventure_world=dependencies.after_time_step,
        plan_camp_rests=dependencies.plan_camp_rests,
    )
    await dependencies.save_instance(instance)
    return result


async def decide_live(
    dependencies: TravelDependencies,
    game_key: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """GM verdict.  Approval is the only place a journey moves the clock."""

    instance = _instance(dependencies, game_key)
    if instance is None:
        return _no_game()
    runtime = _runtime(dependencies, instance)
    if runtime is None:
        return _no_runtime()
    blocked = _write_blocked(instance)
    if blocked is not None:
        return blocked
    result = decide_travel(
        instance, runtime, _travel_parts(dependencies, instance),
        str(body.get("request_id") or ""),
        bool(body.get("approve")),
        str(body.get("reason") or ""),
        _rng(),
        advance_adventure_world=dependencies.after_time_step,
        plan_camp_rests=dependencies.plan_camp_rests,
    )
    await dependencies.save_instance(instance)
    return result


def _instance(dependencies: TravelDependencies, game_key: str) -> Any | None:
    return dependencies.map_dependencies.get_instance(
        dependencies.map_dependencies.parse_game_key(game_key)
    )


def _runtime(dependencies: TravelDependencies, instance: Any) -> Any | None:
    """Resolve the runtime the way rest does -- by the game's rule, not a name."""

    rule = dependencies.load_rule_for_game(instance)
    if rule is None:
        return None
    try:
        return dependencies.ruleset_registry.resolve(rule.template)
    except (AttributeError, TypeError, ValueError):
        return None


def _travel_parts(dependencies: TravelDependencies, instance: Any) -> dict[str, Any]:
    definition = maps.active_map_definition(dependencies.map_dependencies, instance)
    parts = travel_map.travel_parts(definition)
    parts["map_name"] = str((definition or {}).get("name") or "")
    # 预设遭遇和地图一起交出去，理由相同：它决定这一段有没有随机判定，而
    # ``travel_context`` 只复制不解释。放这里的收益是三处调用（需求、预览、
    # 提交）看到同一个来源仲裁，不会有"申请时有预设、批准时却掷了骰"。
    presets = (
        dependencies.scheduled_presets(instance)
        if dependencies.scheduled_presets is not None
        else ()
    )
    if presets:
        parts["scheduled"] = [dict(item) for item in presets]
    return parts


def _rng() -> Any:
    """A fresh generator per request: a walk is not replayable, and the seed of
    the last one must not leak into the next."""
    return random.Random()


def _no_game() -> dict[str, Any]:
    return {
        "ok": False, "code": "GAME_NOT_FOUND", "error_code": "GAME_NOT_FOUND",
        "error": "game not found",
    }


def _no_runtime() -> dict[str, Any]:
    return {
        "ok": False, "code": "RULESET_RUNTIME_UNAVAILABLE",
        "error_code": "RULESET_RUNTIME_UNAVAILABLE",
        "error": "ruleset runtime is not available",
        "destinations": [],
        "unreachable": [],
        "request": None,
    }


def _write_blocked(instance: Any) -> dict[str, Any] | None:
    """Refuse a write this save cannot accept, as a code rather than a 500.

    ``require_writable`` refuses a slot whose schema this build does not read.
    Letting that surface from deep inside the state write would make an
    unreadable save look like a bug in the travel flow.
    """

    try:
        ruleset_runtime.require_writable(instance)
    except Exception as exc:  # noqa: BLE001 - 任何写入禁令都该变成同一个码
        return _failure("RULESET_STATE_UNWRITABLE", str(exc))
    return None


def map_travel_context(
    dependencies: TravelDependencies, instance: Any, uid: str,
) -> dict[str, Any] | None:
    """The world-joined travel context for the map this game is showing."""

    return travel_context(instance, _travel_parts(dependencies, instance), uid)


def travel_context(
    instance: Any, travel: Mapping[str, Any] | None, uid: str,
) -> dict[str, Any] | None:
    """Add what the ruleset may not read itself: position and clock.

    ``travel`` carries the topology and destination markers (content), and the
    caller may have filled them already.  The origin and the clock always come
    from here -- a caller that supplied its own origin would be declaring where
    the party stands, which is the one thing a journey must not accept.

    A missing position is *not* defaulted: the resolver refuses an empty origin,
    so the failure stays a refusal with a code instead of a walk from nowhere.

    The clock handed over is the *departure* time, so it carries whatever the
    open scene still owes: a party standing in a scene leaves after paying for
    it, and the number of travel days a walk crosses is counted from when it
    actually starts.
    """

    if not travel:
        return None
    state = getattr(instance, "world_state", None)
    return {
        **travel,
        "origin": str(fact_value(state, actor_location_fact_key(uid)) or "").strip(),
        # 「出发时刻」不是「现在」：停在场景里时，队伍还要先把那个场景的时间花掉
        # 才能动身。段数按午夜切，起点算晚了会少掷一次——所以欠下的场景时间在
        # 这里就计入，读钟点的地方（预览、裁决、提交）才会给出同一个答案。
        # 只是记账，不推进时钟：真扣是在走路提交成功之后（``_settle_open_scene``），
        # 一次被拒绝的旅程不该让世界老掉。
        "start_minutes": (
            clock_to_minutes(world_clock(state)) + _open_scene_minutes(instance)
        ),
        "known_edges": _known_edges(state, travel),
        "resume": _resume(instance),
    }


def _resume(instance: Any) -> dict[str, Any] | None:
    """What is left of a walk that stopped mid-edge.

    Read from the journey snapshot rather than from the request: how far along a
    road the party got is a fact about the world, and a client that could claim
    it could also claim to have walked most of the way for free.  ``None`` after
    any completed walk, because that snapshot replaces the previous one.
    """

    journey = ruleset_runtime.state(instance).get("journey")
    halt = journey.get("halt") if isinstance(journey, Mapping) else None
    edge = halt.get("edge") if isinstance(halt, Mapping) else None
    if not isinstance(edge, Mapping):
        return None
    head = str(edge.get("from") or "").strip()
    tail = str(edge.get("to") or "").strip()
    if not head or not tail:
        return None
    claimed = edge.get("walked_miles")
    if claimed is None:
        return None
    try:
        walked = float(claimed)
    except (TypeError, ValueError):
        return None
    return {"from": head, "to": tail, "walked_miles": walked}


def _open_scene_minutes(instance: Any) -> int:
    """The minutes the open scene still owes the clock, read from the snapshot.

    A halt stops the clock at the minute the party got to, so the scene standing
    there has not been billed yet -- it is a place they are standing in, and the
    road that brought them there is already paid for.  The bill is settled by
    the *next* walk out of that scene: see :func:`_settle_open_scene`.

    From the snapshot, never from the request: how long a scene takes is a fact
    about the content the table opened, and a client that could claim it could
    also claim the scene was free.
    """

    journey = ruleset_runtime.state(instance).get("journey")
    if not isinstance(journey, Mapping):
        return 0
    raw = journey.get("scene_minutes", 0)
    # 写入口（``_apply_travel``）只肯接受非负整数，读到这里还是别的东西，
    # 说明存档被手改过：不猜，按"没欠"处理，别让一次续走变成 500。
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        return 0
    return int(raw)


def _settle_open_scene(
    instance: Any, minutes: int, advance_adventure_world: Callable[[Any], Any] | None,
) -> None:
    """Charge the scene the halt left open, as its own step of the clock.

    Separate from the walk on purpose: the party stands still for those minutes
    before it starts walking again, so pushing them through the walk's own
    advance would report a slower road and make ``travel.minutes`` -- the price
    of the miles -- a lie.  ``advance_game_time`` is still the one door: what
    came due during the scene comes due here, before the party moves.

    The debt is spent, not marked: the walk that follows replaces the journey
    snapshot wholesale (``_apply_travel``), so the new leg's own scene cost --
    usually ``0`` -- is what the next reader sees.  A walk that fails rolls the
    world back to its before-image, which puts the debt back.
    """

    if minutes <= 0:
        return
    advance_game_time(
        instance, int(minutes), advance_adventure_world=advance_adventure_world,
    )


def _known_edges(state: Any, travel: Mapping[str, Any]) -> list[tuple[str, str]]:
    """Roads this party has already walked, read from the world's own memory.

    ``edge:<a>:<b>`` facts are written by :func:`_write_world` and nothing else
    writes them, so presence is the whole answer.  The network is enumerated
    rather than the fact keys parsed: a location id that contains ``:`` would
    otherwise be split in the wrong place, and only the network knows which
    pairs are real roads in the first place.
    """

    network = travel.get("network")
    known: list[tuple[str, str]] = []
    for edge in getattr(network, "edges", ()):
        head = str(getattr(edge, "from_ref", "") or "")
        tail = str(getattr(edge, "to_ref", "") or "")
        if not head or not tail:
            continue
        if fact_value(state, edge_known_fact_key(head, tail)) is True:
            known.append((head, tail))
    return known


def commit_travel(
    instance: Any,
    runtime: Any,
    intent: Mapping[str, Any],
    rng: Any,
    travel: Mapping[str, Any] | None,
    *,
    advance_adventure_world: Callable[[Any], Any] | None = None,
    plan_camp_rests: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve one walk and write it: clock, party position, process, leg.

    A replay returns the original receipt without touching the world: the first
    run already moved the clock, and moving it twice for one intent is exactly
    the double-charge the ledger exists to prevent.
    """

    blocked = _halted_failure(instance)
    if blocked is not None:
        return blocked
    uid = str(intent.get("actor_id") or "").removeprefix("player:")
    context = travel_context(instance, travel, uid)
    resolved = runtime.resolve_intent(instance, intent, rng, travel=context)
    if not resolved.get("ok"):
        return resolved
    if resolved.get("replayed"):
        return resolved
    leg = resolved.get("travel")
    if not isinstance(leg, Mapping):  # pragma: no cover - resolve always emits it
        return {
            "ok": False, "code": "travel_unresolved", "error_code": "travel_unresolved",
            "error": "travel produced no leg",
        }
    before_world = deepcopy(getattr(instance, "world_state", None))
    rollback_progress = adventure_runtime_state.capture_progress_rollback(instance)
    # 营地长休要改 sheet，而回滚只还原世界：两者必须同时快照，否则失败会留下
    # 「时钟退回去了、人还在营地恢复后的状态」。与休息服务同款 before-image。
    party = [str(item) for item in getattr(instance, "players", {})]
    before_sheets = {member: deepcopy(instance.get_character_sheet(member)) for member in party}
    ops = _event_ops(leg)
    if ops:
        # 干跑一次：事件 op 是内容写的，坏内容必须在时钟移动之前被拒绝，
        # 否则留下半程：回滚能还原世界、角色与冒险进度，但退不回事件账本。
        apply_ops_to_state(getattr(instance, "world_state", None), ops)
    # 上一个停点欠下的场景时间在这一程开始时补扣。取值放在快照之后、写入之前：
    # 先读快照不改变世界，扣费失败或走路失败都会连这笔账一起回滚。
    owed = _open_scene_minutes(instance)
    try:
        _settle_open_scene(instance, owed, advance_adventure_world)
        leg_start = clock_to_minutes(world_clock(instance.world_state))
        _write_world(instance, leg, uid, advance_adventure_world, ops)
        applied = runtime.apply_event_batch(instance, resolved["event_batch"])
        # 营地结算**必须**在时钟推进之后：倒下的队友是在旅途中间醒来的
        # （stable 的 1d4 小时），拿推进前的 sheet 判断会把他判成「没醒、
        # 不能受益长休」，而规则上他在长休开始前早就 HP 1 了。
        camps = _settle_camps(
            instance, runtime, leg, str(intent.get("intent_id") or ""), plan_camp_rests,
            start_minute=leg_start,
        )
    except Exception:
        instance.world_state = before_world
        for member, sheet in before_sheets.items():
            instance.set_character_sheet(member, sheet)
        rollback_progress()
        raise
    return {
        **resolved,
        "applied": bool(applied.get("applied")),
        "duplicate": bool(applied.get("duplicate")),
        "clock": dict(world_clock(instance.world_state)),
        # 这一程出发前替上一个停点补扣的场景时间。放在回执顶层而不是 ``journey``
        # 里：它结算的是**上一程**留下的开放场景，不是这一程的行程字段。
        "scene_settled": int(owed),
        "journey": {
            "segments": int(leg["segments"]),
            "rolled": int(leg.get("rolled", 0) or 0),
            "triggered": int(leg.get("triggered", 0) or 0),
            "destination": str(leg.get("destination_marker") or ""),
            "halt": leg.get("halt"),
            "camps": camps,
        },
    }


def _settle_camps(
    instance: Any,
    runtime: Any,
    leg: Mapping[str, Any],
    intent_id: str,
    planner: Callable[..., dict[str, Any]] | None,
    *,
    start_minute: int | None = None,
) -> dict[str, Any]:
    """营地走完就承载一次长休；这里只做写入，规划全在注入的实现里。

    写入形态与休息服务一致：改 sheet + ``ruleset_operation_log``，不进 ledger。
    代价是「从 travel.completed 重放不复原营地恢复」，与 J12 §7 第 1 条同款。

    没有注入规划器时回执给空的三段——「这个 ruleset 不做营地恢复」是**答案**，
    不是「零个营地」；前者不该假装算过一遍。
    """

    if planner is None:
        return {"windows": [], "settled": [], "skipped": []}
    sheets = {
        str(member): instance.get_character_sheet(str(member))
        for member in getattr(instance, "players", {})
    }
    planner_kwargs: dict[str, Any] = {}
    planner_params = inspect.signature(planner).parameters
    if (
        isinstance(start_minute, int)
        and not isinstance(start_minute, bool)
        and "start_minute" in planner_params
    ):
        planner_kwargs["start_minute"] = start_minute
    if "instance" in planner_params or any(
        p.kind == inspect.Parameter.VAR_KEYWORD for p in planner_params.values()
    ):
        planner_kwargs["instance"] = instance
    plan = planner(runtime, sheets, leg, f"travel-camp:{intent_id}", **planner_kwargs)
    for member, sheet in plan["sheets"].items():
        instance.set_character_sheet(member, sheet)
    # 营地长休与休息服务共用同一套溢出转赠后续：必须在角色卡写回之后登记，
    # 才能看到其他队员最新的持有状态；每个营地各登记一次（同一 operation_id
    # 的决策由 helper 幂等去重）。
    registrar = getattr(runtime, "register_long_rest_heroic_inspiration_transfer", None)
    if callable(registrar):
        for rest in plan.get("rests") or []:
            registrar(
                instance, str(rest.get("uid") or ""), rest.get("before") or {},
                "long", str(rest.get("operation_id") or ""),
            )
    return {
        "windows": plan["camps"],
        "settled": plan["settled"],
        "skipped": plan["skipped"],
    }


def travel_options(
    instance: Any,
    uid: str,
    runtime: Any,
    travel: Mapping[str, Any] | None,
    *,
    transport: str = "foot",
    pace: str = "normal",
    is_gm: bool = False,
) -> dict[str, Any]:
    """What the party could walk to, and what is waiting for a verdict.

    Read-only.  The costing comes from the ruleset through an optional runtime
    method, because "a mile takes twenty minutes" is a ruleset statement and
    this module may not name a concrete ruleset -- the same shape
    ``rest_duration_minutes`` already uses.
    """

    halted = _halted_failure(instance)
    if halted is not None:
        return {
            **halted,
            "destinations": [], "unreachable": [], "request": None,
            "map_name": str((travel or {}).get("map_name") or ""),
        }
    context = travel_context(instance, travel, uid)
    method = getattr(runtime, "travel_options", None)
    if context is None or not callable(method):
        return {
            "ok": False, "code": "travel_unavailable", "error_code": "travel_unavailable",
            "destinations": [], "unreachable": [], "request": None,
        }
    result = dict(method(instance, context, transport=transport, pace=pace))
    result["map_name"] = str((travel or {}).get("map_name") or "")
    result["request"] = public_travel_request(instance, uid, is_gm)
    return result


def public_travel_request(
    instance: Any, uid: str, is_gm: bool,
) -> dict[str, Any] | None:
    """The waiting journey as this viewer may see it.

    A pending request is public: the party has to coordinate around one clock.
    A rejection is not -- only the person who asked (and the GM) needs to know
    their journey was turned down.
    """

    request = read_travel_request(instance)
    if request is None:
        return None
    status = str(request.get("status") or "")
    if status == REQUEST_PENDING:
        return request
    if status == REQUEST_REJECTED and (
        is_gm or str(request.get("requested_by") or "") == uid
    ):
        return request
    return None


def request_travel(
    instance: Any,
    runtime: Any,
    intent: Mapping[str, Any],
    travel: Mapping[str, Any] | None,
    rng: Any,
    *,
    is_gm: bool,
    operation_id: str = "",
    advance_adventure_world: Callable[[Any], Any] | None = None,
    plan_camp_rests: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Ask to walk.  A player's ask waits; the GM's ask *is* the verdict.

    Nothing is written to the world on the player path -- not the clock, not the
    position, not the process.  A journey spends the whole party's time, and one
    seat cannot spend it on everyone's behalf.
    """

    blocked = _halted_failure(instance)
    if blocked is not None:
        return blocked
    uid = str(intent.get("actor_id") or "").removeprefix("player:")
    context = travel_context(instance, travel, uid)
    if context is None:
        return _failure("travel_unavailable", "this game has no map to walk on")
    existing = read_travel_request(instance)
    if existing is not None and str(existing.get("status")) == REQUEST_PENDING:
        if str(existing.get("requested_by") or "") != uid:
            # 一次只有一个待批：否则 GM 批准的是哪一程要靠猜。
            return {
                **_failure(
                    "TRAVEL_REQUEST_PENDING",
                    "another journey is already waiting for the GM",
                ),
                "request": existing,
            }
        if operation_id and str(existing.get("operation_id") or "") == operation_id:
            return {
                "ok": True, "pending": True, "duplicate": True, "request": existing,
            }
    preview = _preview(instance, runtime, context, intent)
    if not preview.get("ok"):
        return preview
    if is_gm:
        resolved = commit_travel(
            instance, runtime, _with_version(instance, intent), rng, travel,
            advance_adventure_world=advance_adventure_world,
            plan_camp_rests=plan_camp_rests,
        )
        if resolved.get("ok"):
            _write_travel_request(instance, None)
        return resolved
    request = {
        "request_id": str(uuid4()),
        "operation_id": operation_id,
        "requested_by": uid,
        "actor_id": f"player:{uid}",
        "destination": str(intent.get("destination") or "").strip(),
        "transport": str(intent.get("transport") or "foot"),
        "pace": str(intent.get("pace") or "normal"),
        "status": REQUEST_PENDING,
        "reason": "",
        "requested_at": clock_to_minutes(
            world_clock(getattr(instance, "world_state", None)),
        ),
        "preview": preview["destination"],
    }
    _write_travel_request(instance, request)
    return {"ok": True, "pending": True, "request": request}


def decide_travel(
    instance: Any,
    runtime: Any,
    travel: Mapping[str, Any] | None,
    request_id: str,
    approve: bool,
    reason: str,
    rng: Any,
    *,
    advance_adventure_world: Callable[[Any], Any] | None = None,
    plan_camp_rests: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The GM's verdict.  Approval is the only place a journey moves the clock.

    The leg is re-costed here rather than replayed from the request: ``segments``
    counts midnights, and the clock has moved since the ask.  Using the stored
    number would make a journey asked for in the morning and approved at night
    roll one segment short.
    """

    blocked = _halted_failure(instance)
    if blocked is not None:
        return blocked
    request = read_travel_request(instance)
    if request is None:
        return _failure("NO_TRAVEL_REQUEST", "no journey is waiting for a verdict")
    if request_id and str(request.get("request_id") or "") != request_id:
        # 两个 GM 同时裁决、或玩家在这期间重新申请过：旧裁决不能落到新申请上。
        return _failure(
            "STALE_TRAVEL_REQUEST", "the waiting journey changed; refresh and retry",
        )
    if not approve:
        rejected = {
            **request, "status": REQUEST_REJECTED, "reason": str(reason or ""),
        }
        _write_travel_request(instance, rejected)
        return {"ok": True, "approved": False, "request": rejected}
    intent = _with_version(instance, {
        "intent_id": f"travel:{request.get('request_id') or ''}",
        "type": "exploration.travel",
        "submitted_by": str(request.get("requested_by") or ""),
        "actor_id": str(request.get("actor_id") or ""),
        "destination": str(request.get("destination") or ""),
        "transport": str(request.get("transport") or "foot"),
        "pace": str(request.get("pace") or "normal"),
    })
    resolved = commit_travel(
        instance, runtime, intent, rng, travel,
        advance_adventure_world=advance_adventure_world,
        plan_camp_rests=plan_camp_rests,
    )
    if resolved.get("ok"):
        _write_travel_request(instance, None)
    # 失败时保留申请：GM 能看到拒绝码，玩家可以换个目的地重来。
    return {**resolved, "approved": bool(resolved.get("ok"))}


def commit_resume(
    instance: Any,
    runtime: Any,
    intent: Mapping[str, Any],
    rng: Any,
    travel: Mapping[str, Any] | None,
    *,
    advance_adventure_world: Callable[[Any], Any] | None = None,
    plan_camp_rests: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Explicit GM resume: close the scene, settle its cost, then walk on.

    Same transaction shape as :func:`commit_travel`: dry-run the new road's
    ops, move the world once by ``scene_minutes + minutes``, apply the batch,
    then settle the camps the new leg walked through; any failure restores the
    world and sheet snapshots.  A replay of the same intent returns the
    original receipt without touching the clock again.
    """

    uid = str(intent.get("actor_id") or "").removeprefix("player:")
    context = travel_context(instance, travel, uid)
    prepared = _with_version(instance, intent)
    resolved = runtime.resolve_intent(instance, prepared, rng, travel=context)
    if not resolved.get("ok"):
        return resolved
    if resolved.get("replayed"):
        return resolved
    leg = resolved.get("travel")
    if not isinstance(leg, Mapping):  # pragma: no cover - resolve always emits it
        return _failure("travel_unresolved", "travel produced no leg")
    before_world = deepcopy(getattr(instance, "world_state", None))
    rollback_progress = adventure_runtime_state.capture_progress_rollback(instance)
    # 营地恢复改的是 sheet，回滚世界带不回它：两张快照必须一起拍。
    party = [str(item) for item in getattr(instance, "players", {})]
    before_sheets = {member: deepcopy(instance.get_character_sheet(member)) for member in party}
    ops = _event_ops(leg)
    if ops:
        apply_ops_to_state(getattr(instance, "world_state", None), ops)
    try:
        leading = int(leg.get("scene_minutes") or 0)
        base_clock = clock_to_minutes(world_clock(instance.world_state))
        leg_start = (base_clock + leading) if isinstance(base_clock, int) else None
        _write_world(
            instance, leg, uid, advance_adventure_world, ops,
            leading_minutes=leading,
        )
        applied = runtime.apply_event_batch(instance, resolved["event_batch"])
        # 与 ``commit_travel`` 相同：营地结算在时钟推进之后，倒下的队友已经
        # 在路上事件里醒来，这次长休才轮得到他。
        camps = _settle_camps(
            instance, runtime, leg, str(intent.get("intent_id") or ""), plan_camp_rests,
            start_minute=leg_start,
        )
    except Exception:
        instance.world_state = before_world
        for member, sheet in before_sheets.items():
            instance.set_character_sheet(member, sheet)
        rollback_progress()
        raise
    if applied.get("applied"):
        _write_travel_request(instance, None)
    return {
        **resolved,
        "applied": bool(applied.get("applied")),
        "duplicate": bool(applied.get("duplicate")),
        "clock": dict(world_clock(instance.world_state)),
        "journey": {
            "segments": int(leg["segments"]),
            "rolled": int(leg.get("rolled", 0) or 0),
            "triggered": int(leg.get("triggered", 0) or 0),
            "destination": str(leg.get("destination_marker") or ""),
            "halt": leg.get("halt"),
            "camps": camps,
        },
    }


async def resume_live(
    dependencies: TravelDependencies,
    game_key: str,
    uid: str,
    body: Mapping[str, Any],
) -> dict[str, Any]:
    """GM-only entry point for an explicit resume (``travel/resume``)."""

    instance = _instance(dependencies, game_key)
    if instance is None:
        return _no_game()
    runtime = _runtime(dependencies, instance)
    if runtime is None:
        return _no_runtime()
    blocked = _write_blocked(instance)
    if blocked is not None:
        return blocked
    actor = str(body.get("actor_id") or "").strip()
    if not actor:
        players = list(getattr(instance, "players", {}) or {})
        actor = f"player:{players[0]}" if players else ""
    intent: dict[str, Any] = {
        "type": "travel.resume",
        "submitted_by": uid,
        "actor_id": actor,
    }
    destination = str(body.get("destination") or "").strip()
    if destination:
        intent["destination"] = destination
    result = commit_resume(
        instance, runtime, intent, _rng(), _travel_parts(dependencies, instance),
        advance_adventure_world=dependencies.after_time_step,
        plan_camp_rests=dependencies.plan_camp_rests,
    )
    await dependencies.save_instance(instance)
    return result


def _halted_failure(instance: Any) -> dict[str, Any] | None:
    """Ordinary travel stays closed while a halt stands; resume is the exit."""

    raw = ruleset_runtime.read_state(instance)
    journey = raw.get("journey") if isinstance(raw, Mapping) else None
    halt = journey.get("halt") if isinstance(journey, Mapping) else None
    if not isinstance(halt, Mapping):
        return None
    return _failure(
        "journey_halted",
        "the party is stopped at an open scene; resume the journey first",
    )


def _preview(
    instance: Any,
    runtime: Any,
    context: Mapping[str, Any],
    intent: Mapping[str, Any],
) -> dict[str, Any]:
    """Cost one destination, or say precisely why it cannot be walked."""

    destination = str(intent.get("destination") or "").strip()
    if not destination:
        return _failure("destination_required", "a journey needs a destination")
    if destination == str(context.get("origin") or "").strip():
        return _failure("already_there", "the party is already there")
    method = getattr(runtime, "travel_options", None)
    if not callable(method):
        return _failure("travel_unavailable", "this ruleset cannot cost a journey")
    listed = method(
        instance, context,
        transport=str(intent.get("transport") or "foot"),
        pace=str(intent.get("pace") or "normal"),
    )
    if not listed.get("ok"):
        return _failure(
            str(listed.get("code") or "travel_unavailable"),
            str(listed.get("error") or "the journey cannot be costed"),
        )
    for item in listed.get("destinations") or []:
        if str(item.get("ref") or "") == destination:
            return {"ok": True, "destination": item}
    if destination in (listed.get("unreachable") or []):
        return _failure("no_route", "there is no road to that place")
    return _failure("unknown_location", "that place is not on this map")


def _with_version(instance: Any, intent: Mapping[str, Any]) -> dict[str, Any]:
    """Fill the two fields the intent ledger needs, without overwriting them."""

    prepared = dict(intent)
    prepared.setdefault("expected_version", _version(instance))
    prepared.setdefault("intent_id", f"travel:{uuid4()}")
    return prepared


def _version(instance: Any) -> int:
    raw = ruleset_runtime.state(instance).get("version")
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _write_travel_request(instance: Any, request: Mapping[str, Any] | None) -> None:
    ruleset_runtime.require_writable(instance)
    state = ruleset_runtime.state(instance)
    if request is None:
        state.pop(TRAVEL_REQUEST_KEY, None)
    else:
        state[TRAVEL_REQUEST_KEY] = dict(request)


def _failure(code: str, error: str, **extra: Any) -> dict[str, Any]:
    # ``error_code`` 是前端翻译用的稳定码；``code`` 保留是因为既有路由与
    # 前端面板都在读它。两个都写，是仓库里 error_payload 的既有形状。
    return {"ok": False, "code": code, "error_code": code, "error": error, **extra}


def _write_world(
    instance: Any,
    leg: Mapping[str, Any],
    uid: str,
    advance_adventure_world: Callable[[Any], Any] | None,
    ops: list[dict[str, Any]],
    *,
    leading_minutes: int = 0,
) -> None:
    """Start the walk, move the clock, land the road's marks, then the party.

    Position is written last on purpose: a scheduled event that comes due while
    the party is walking should see them still on the road, not already at the
    destination.

    The road's own incidents are applied after the clock has moved and before
    the party lands, so the facts they write are true when the party arrives.
    Their time cost is folded into the single advance: ``advance_game_time`` is
    the only path that settles what came due, and a raw ``advance_time`` op
    would move the clock past those events without running them.
    """

    origin = str(leg["from_ref"])
    destination = str(leg["to_ref"])
    # A summary written before ``route`` existed still lands the party; it just
    # cannot teach the world which roads were used, so the direct pair is the
    # only thing it can honestly claim.
    route = [str(item) for item in leg.get("route") or ()] or [origin, destination]
    # An incident stops the walk where it happened: the party is at the last
    # place it actually reached, and the roads beyond that are not walked yet.
    # The place is always a node the route already had -- no invented stop.
    landed = destination
    halt = leg.get("halt")
    if isinstance(halt, Mapping):
        at_ref = str(halt.get("at_ref") or "").strip()
        if at_ref and at_ref in route:
            landed = at_ref
            route = route[: route.index(at_ref) + 1]
    # ``minutes`` is the walked portion billed by the resolver (truncated to
    # ``halt["at"]`` when stopped; scene cost is settled when the party resumes).
    # ``leading_minutes`` is the stopped scene's cost a resume settles first, in
    # the same authoritative advance so the clock moves exactly once.
    minutes = int(leg["minutes"]) + int(leading_minutes)
    party = [str(item) for item in getattr(instance, "players", {})]
    start = clock_to_minutes(world_clock(getattr(instance, "world_state", None)))
    apply_world_ops(instance, [{
        "op": "start_process",
        "process_id": f"travel:{uid}:{start}",
        "kind": PROCESS_KIND,
        "participants": party,
        "location": origin,
        "due_at": clock_from_minutes(start + minutes),
    }])
    # ``advance_game_time`` already splits by ``MAX_ADVANCE_MINUTES`` and lets
    # adventure gates and world memory follow, which a raw clock write would not.
    advance_game_time(
        instance, minutes, advance_adventure_world=advance_adventure_world,
    )
    if ops:
        apply_world_ops(instance, ops)
    # The walked roads are written with the position, not before it: the road
    # is known once the party has arrived on it, and an interrupted walk
    # (exception above) leaves neither the position nor the knowledge behind.
    walked = [
        {"op": "set_fact", "key": edge_known_fact_key(head, tail), "value": True}
        for head, tail in zip(route, route[1:])
    ]
    apply_world_ops(instance, [
        *walked,
        *[
            {"op": "set_fact", "key": actor_location_fact_key(member), "value": landed}
            for member in party
        ],
    ])
    # 落地位置与已知道路也是 gate 可读的世界事实，而且写在行程中途那次
    # ``advance_game_time`` 之后；不回估一次，这些新事实要等到下一个时间
    # 钩子才会被 gate 看到。
    if advance_adventure_world is not None:
        advance_adventure_world(instance)


def _event_ops(leg: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The world writes the resolver already decided, as plain op dicts.

    This module must not learn what a road event is; it only needs the flat
    list.  Anything that is not an object is dropped here and would be refused
    by the write door anyway -- but dropping keeps the dry run honest.
    """

    raw = leg.get("world_ops")
    if not isinstance(raw, list):
        return []
    return [dict(op) for op in raw if isinstance(op, Mapping)]


__all__ = [
    "PROCESS_KIND",
    "REQUEST_PENDING",
    "REQUEST_REJECTED",
    "TRAVEL_REQUEST_KEY",
    "TravelDependencies",
    "commit_resume",
    "commit_travel",
    "decide_live",
    "decide_travel",
    "map_travel_context",
    "options_live",
    "public_travel_request",
    "read_travel_request",
    "request_live",
    "request_travel",
    "resume_live",
    "travel_context",
    "travel_options",
]
