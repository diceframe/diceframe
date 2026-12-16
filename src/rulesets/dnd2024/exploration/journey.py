"""Travelling as an action: cost the road and decide the leg.

Three layers already answer three different questions:

* ``src/engine/travel_graph.py`` -- is there a way through, and which one;
* ``exploration/travel.py`` -- how long does that way take;
* ``encounters/rhythm.py`` -- does this leg of road have an encounter.

None of them writes anything.  This module is the one that turns a decision
into a *leg*: how many travel days, where it ends, what the party looks like
when it arrives.  It still writes nothing.

What it deliberately does not do:

* **pick an encounter.**  :func:`roll_leg` asks the gate whether a segment has
  one, and records the answer; *which* encounter is a table, a model and a GM
  confirmation, and belongs to the director.  Mixing them here would make "the
  clock moved but nothing rolled" and "something rolled but the clock did not
  move" the same failure.
* **let an event decide who fights.**  The road-event table is consulted only on
  segments the gate already called quiet, and its rows carry no creatures: one
  probability per question.  The event is recorded here and settled by the
  service that owns the world, not by this module.
* **trust the client about where the party stands.**  The origin arrives in a
  :class:`TravelContext` that only the composition root can build, and it is
  built from ``actor:<uid>.location``.  An ``origin`` field on the intent is
  ignored, so a player cannot declare they are already at the gate.
* **write the world.**  ``src.rulesets`` must not import ``world_state`` /
  ``world_events`` / ``world_legality`` (architecture gate); the clock, the
  party position and the process are written by the service that owns the
  transaction.
* **invent a destination marker.**  ``journey_marker`` is content; an unmarked
  map simply has no protected arrival, which is the same statement as J1's
  "no marker, no protection, roll normally".
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from src.engine.travel_graph import TravelGraphError, TravelNetwork
from src.rulesets.dnd2024.encounters.events import (
    EncounterScene,
    EncounterTable,
    is_night,
    sample_encounter,
)
from src.rulesets.dnd2024.encounters.rhythm import (
    EncounterTrace,
    JourneyState,
    PartyPulse,
    trigger_decision,
)
from src.rulesets.dnd2024.exploration.halted import validate_halt
from src.rulesets.dnd2024.exploration.travel import (
    DEFAULT_PACE,
    JourneyPlan,
    TravelError,
    plan_journey,
)
from src.rulesets.events import EventBatchError

TRAVEL_INTENT_TYPE = "exploration.travel"
#: One logical day.  ``advance_world_time`` refuses more than this per call, so
#: a three-day walk is three authoritative writes, not one oversized one.
MINUTES_PER_DAY = 1440
#: The process kind recorded for a walk.  Free-form canonical id by design.
PROCESS_KIND = "party_travel"


class TravelRefusal(ValueError):
    """A journey the server will not run, with a stable machine code."""

    def __init__(self, code: str, **detail: Any) -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail

    def __str__(self) -> str:
        if not self.detail:
            return self.code
        pairs = " ".join(f"{key}={value}" for key, value in sorted(self.detail.items()))
        return f"{self.code} ({pairs})"


@dataclass(frozen=True)
class TravelContext:
    """Everything about *this moment* that the ruleset may not read itself.

    Built by the composition root, which alone is allowed to read the world:
    the topology comes from content, the origin from ``actor:<uid>.location``,
    and the clock from the world state.  Handing them in keeps this module pure
    and keeps the ruleset layer out of the world's authority modules.

    ``markers`` maps a location ref to ``"story"`` / ``"safe"``.  It is a
    separate mapping rather than an edge field because it describes the place,
    not the road to it -- and an empty mapping is a legal answer.

    ``environment`` and ``event_table_ref`` are the map's journey declaration
    (J7).  They are passed through untouched: this module never resolves a
    content reference, and never guesses which landscape the party is in --
    ``""`` means "the map did not say", which the selector answers with the
    table's own single environment.
    """

    network: TravelNetwork
    origin: str
    start_minutes: int
    markers: Mapping[str, str] = field(default_factory=dict)
    environment: str = ""
    #: The map's claim, passed through verbatim: a ``kind:id`` string or a
    #: structured ref object.  This module never parses it -- resolving a
    #: content reference is a runtime question, not a rules question.
    event_table_ref: Any = ""
    #: Roads the party has already walked, as unordered ``(a, b)`` pairs with
    #: ``a < b``.  Empty is a legal answer: nobody has been anywhere yet, and
    #: the UI answers with an estimate instead of a number it cannot know.
    known_edges: frozenset[tuple[str, str]] = frozenset()
    #: What is left of a walk that stopped mid-edge: ``{"from", "to",
    #: "walked_miles"}``, or ``None``.  Supplied by the caller that owns the
    #: journey snapshot; this module only applies it.
    resume: Mapping[str, Any] | None = None
    #: Preset scenes the server has already scheduled on this route.  Each item
    #: names the road node it waits at (``at_ref``) and carries the authored
    #: scene.  A segment with one never rolls the random table, before or after
    #: the preset; other segments are unaffected.
    scheduled: tuple[Mapping[str, Any], ...] = ()


def travel_context(raw: Any) -> TravelContext | None:
    """Translate an injected mapping into a context, or ``None`` when unusable.

    ``None`` for anything missing the network, so a caller that forgot to
    inject the map gets ``travel_unavailable`` rather than a walk over an empty
    graph.  A plain mapping rather than the dataclass at the boundary because
    ``src.webui`` must not import a concrete ruleset.
    """

    if not isinstance(raw, Mapping):
        return None
    if raw.get("network") is None:
        return None
    return TravelContext(
        network=raw["network"],
        origin=str(raw.get("origin") or ""),
        start_minutes=int(raw.get("start_minutes") or 0),
        markers=dict(raw.get("markers") or {}),
        environment=str(raw.get("environment") or ""),
        event_table_ref=raw.get("event_table_ref") or "",
        known_edges=edge_pairs(raw.get("known_edges")),
        resume=raw.get("resume") if isinstance(raw.get("resume"), Mapping) else None,
        scheduled=tuple(
            item for item in raw.get("scheduled") or ()
            if isinstance(item, Mapping)
        ),
    )


def edge_pairs(raw: Any) -> frozenset[tuple[str, str]]:
    """Canonical unordered ``(a, b)`` pairs from anything pair-shaped.

    The caller reads the walked roads out of the world state; this side only
    normalises them, because "a road is the same road both ways" is a fact
    about roads, not about how they were stored.
    """

    if not isinstance(raw, (list, tuple, set, frozenset)):
        return frozenset()
    pairs: set[tuple[str, str]] = set()
    for item in raw:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            continue
        head = str(item[0] or "").strip()
        tail = str(item[1] or "").strip()
        if not head or not tail or head == tail:
            continue
        pairs.add((head, tail) if head < tail else (tail, head))
    return frozenset(pairs)


def party_sheets(instance: Any) -> list[Mapping[str, Any]]:
    """The character sheets ``party_pulse`` reads, in the director's shape.

    The flat sheet with ``ruleset_character`` inside it, because that is where
    the live HP lives (see ``party_pulse``).  A player whose sheet cannot be
    read is skipped rather than counted as healthy.
    """

    sheets: list[Mapping[str, Any]] = []
    for uid in getattr(instance, "players", {}) or {}:
        try:
            sheet = instance.get_character_sheet(uid)
        except (KeyError, ValueError):
            continue
        if isinstance(sheet, Mapping):
            sheets.append(sheet)
    return sheets


def seen_row_ids(journey: Any) -> tuple[str, ...]:
    """Row ids the party has already met on the road, in first-seen order.

    Missing or malformed data reads as empty rather than raising: a save made
    before ``seen`` existed simply has no second acts yet.
    """

    raw = journey.get("seen") if isinstance(journey, Mapping) else None
    if not isinstance(raw, (list, tuple)):
        return ()
    seen: list[str] = []
    for item in raw:
        row_id = str(item).strip() if isinstance(item, str) else ""
        if row_id and row_id not in seen:
            seen.append(row_id)
    return tuple(seen)


def remember_seen_row(journey: Any, row_id: Any) -> None:
    """Add a randomly opened row id to ``journey.seen``, if not already there."""

    if not isinstance(journey, dict):
        return
    value = str(row_id or "").strip()
    if not value:
        return
    seen = list(seen_row_ids(journey))
    if value not in seen:
        seen.append(value)
    journey["seen"] = seen


def travel_journey_record(event: Mapping[str, Any], prior: Any) -> dict[str, Any]:
    """The journey snapshot a ``dnd2024.travel.completed`` event writes.

    ``segments`` depends on the departure time, which is an input to the
    resolution, not something the reducer can recover from the event.  If the
    reducer recomputed it, a replay at a different clock would silently
    disagree with the original receipt.  ``seen`` is the exception: it is
    carried from the previous journey and extended with a random row the halt
    opened, never re-sampled.
    """

    segments = int(event["segments"])
    if segments < 1:
        raise EventBatchError("a journey must cross at least one travel day")
    rolled = int(event.get("rolled", 0) or 0)
    triggered = int(event.get("triggered", 0) or 0)
    if not 0 <= triggered <= rolled <= segments:
        raise EventBatchError("journey counters are inconsistent")
    journey: dict[str, Any] = {
        "segments": segments,
        "rolled": rolled,
        "triggered": triggered,
        "destination": str(event.get("destination_marker") or ""),
        # 总是有这个键：读者不必区分"走到终点"与"旧存档没这个字段"。
        "halt": None,
        "seen": list(seen_row_ids(prior)),
    }
    # 一次停走只有一种形状。随机遭遇与预设遭遇都走这里，二者都不再各带
    # 一份"判定记录"，所以这里没有第二个分支要互斥。
    halt = validate_halt(
        event.get("halt"), limit=int(event.get("minutes", 0) or 0), route=event.get("route") or (),
        transport=event.get("transport"), pace=event.get("pace"),
        scene_minutes=event["scene_minutes"] if "scene_minutes" in event else None)
    if halt is not None:
        journey["halt"] = halt
    # 停点欠下的场景时间。停的那一刻不结算（时钟只走到事发那一分钟），
    # 所以这笔账必须跟着快照活下来，否则读档就再也补不回来。reducer 只记
    # 账、不推进时钟：扣费是组合根的事，重放一条事件不该再动一次钟。
    scene_minutes = event.get("scene_minutes", 0)
    if (
        isinstance(scene_minutes, bool)
        or not isinstance(scene_minutes, int)
        or scene_minutes < 0
    ):
        raise EventBatchError("journey scene minutes are invalid")
    if halt is None and scene_minutes:
        # 没有停点就没有场景：一次走到终点的旅程不该欠任何人时间。
        raise EventBatchError("a completed walk cannot owe scene minutes")
    # 总是有这个键，理由与 ``halt`` 相同：读者不必区分"没欠"与"旧存档"。
    journey["scene_minutes"] = int(scene_minutes)
    if halt is not None:
        scene = halt.get("scene")
        if isinstance(scene, Mapping) and str(scene.get("source") or "").startswith("random:"):
            remember_seen_row(journey, scene.get("id"))
    return journey


@dataclass(frozen=True)
class TravelPlan:
    """A costed, validated walk plus everything the writers need."""

    actor_id: str
    origin: str
    destination: str
    route: tuple[str, ...]
    surfaces: tuple[str, ...]
    miles: float
    minutes: int
    segments: int
    transport: str
    pace: str
    marker: str
    start_minutes: int
    party: tuple[str, ...]
    #: Arrival time of every node in ``route``, in journey minutes.  A stop
    #: mid-journey names the last node reached from this, so no place is ever
    #: invented between two real ones.
    node_minutes: tuple[int, ...] = ()
    #: The same arrivals counted in marching minutes, plus the camps in between.
    #: Turning a stop minute into "how far along the road" needs both: elapsed
    #: time includes camps, and miles do not.
    node_march: tuple[int, ...] = ()
    node_miles: tuple[float, ...] = ()
    camps: tuple[tuple[int, int], ...] = ()
    resume_walked_miles: float = 0.0

    def event(
        self,
        *,
        rolled: int = 0,
        triggered: int = 0,
        halt: Mapping[str, Any] | None = None,
        scene_minutes: int = 0,
        world_ops: Sequence[Mapping[str, Any]] = (),
        trigger: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """The ledger record.  Everything here must replay to the same journey.

        ``rolled`` / ``triggered`` are the gate's own counters.  ``halt`` is the
        one open scene, if the walk stopped; it carries the rolled premise,
        present creatures and the road facts it will write.  None of it may be
        re-derived on replay: a second walk at a different clock would disagree.
        """

        record: dict[str, Any] = {
            "type": "dnd2024.travel.completed",
            "actor_id": self.actor_id,
            "from_ref": self.origin,
            "to_ref": self.destination,
            "route": list(self.route),
            "surfaces": list(self.surfaces),
            "miles": self.miles,
            "minutes": self.minutes,
            "segments": self.segments,
            "transport": self.transport,
            "pace": self.pace,
            "destination_marker": self.marker,
            "rolled": int(rolled),
            "triggered": int(triggered),
            "scene_minutes": max(0, int(scene_minutes)),
            "world_ops": [dict(op) for op in world_ops],
            # 营地窗口随回执走：它是这次旅程的几何，重放时不该再按地图算一遍。
            # 与 ``minutes`` 同一基准（旅程分钟，含营地），所以「哪些营地走完」
            # 只是一句话的比较，不需要第二个基准。
            "camps": [list(span) for span in self.camps],
        }
        if trigger is not None:
            record["trigger"] = dict(trigger)
        if halt is not None:
            record["halt"] = dict(halt)
            # A stop is not an arrival: the clock moved only as far as the
            # incident, and the rest of the road is still owed.
            record["minutes"] = int(halt.get("at", 0) or 0)
        return record

    def edge_at(self, minutes: int) -> dict[str, Any] | None:
        """How far into which edge the party is, at a stop ``minutes`` in.

        ``None`` when the stop lands on a node -- there is no progress to carry
        over, and inventing a zero-mile edge would make every halt look like one.

        Miles are interpolated on **marching** minutes, never on elapsed ones:
        a camp inside an edge makes the same distance take more clock time, and
        crediting the party with miles it slept through is the bug this exists
        to avoid.
        """

        marched = _march_minutes_at(int(minutes), self.camps)
        nodes = self.route
        for index in range(len(nodes) - 1):
            if index >= len(self.node_march) or index + 1 >= len(self.node_march):
                return None
            low = float(self.node_march[index])
            high = float(self.node_march[index + 1])
            # 严格在两端之间：正好落在节点上是「站在那里」，没有进度可续。
            if not low < marched < high:
                continue
            span = float(self.node_miles[index + 1]) - float(self.node_miles[index])
            if high <= low or span <= 0.0:
                return None
            prior = float(self.resume_walked_miles) if index == 0 else 0.0
            return {
                "from": nodes[index],
                "to": nodes[index + 1],
                "walked_miles": round(prior + span * (marched - low) / (high - low), 3),
                "walked_minutes": int(round(marched - low)),
            }
        return None


def _march_minutes_at(minutes: int, camps: tuple[tuple[int, int], ...]) -> float:
    """Journey minutes minus the camp time already spent at that point.

    A stop *during* a camp resolves to the minute the party stopped walking, so
    sleeping does not move it along the road.
    """

    spent = 0.0
    for start, end in camps:
        if minutes >= end:
            spent += end - start
        elif minutes > start:
            spent += minutes - start
            break
        else:
            break
    return minutes - spent


def journey_segments(start_minutes: int, minutes: int) -> int:
    """How many travel days this walk crosses.

    A two-hour errand is still one leg: the party is on the road, and a road
    with no roll at all would make short trips free of risk.  Crossing midnight
    starts a new day -- the party slept, ate and walked again.

    Counted as "which days does this span touch", not as "how many midnights did
    it pass": a walk that ends exactly at midnight ends on that day, it does not
    open an empty one.  The old `// 1440` difference did open one, so a party
    that walked exactly 24 hours was rolled for twice.
    """

    if minutes <= 0:
        return 1
    first = int(start_minutes) // MINUTES_PER_DAY
    last = -(-(int(start_minutes) + int(minutes)) // MINUTES_PER_DAY)
    return max(1, last - first)


def segment_bounds(start_minutes: int, minutes: int) -> tuple[tuple[int, int], ...]:
    """Every travel day as ``[lo, hi)`` minutes from the departure.

    The one definition of where a segment starts and ends.  ``journey_segments``
    answers the count and this answers the arithmetic, both from the same
    midnights, so a caller cannot end up with bounds whose number disagrees with
    the count.  The last segment may be zero-length only when the walk is zero
    minutes long, which the resolver refuses as ``already_there``.
    """

    total = journey_segments(start_minutes, minutes)
    start = int(start_minutes)
    bounds: list[tuple[int, int]] = []
    cursor = 0
    for index in range(total - 1):
        edge = (start // MINUTES_PER_DAY + index + 1) * MINUTES_PER_DAY - start
        bounds.append((cursor, edge))
        cursor = edge
    bounds.append((cursor, int(minutes)))
    return tuple(bounds)


def resolve_travel(
    instance: Any, intent: Mapping[str, Any], context: TravelContext | None,
) -> TravelPlan:
    """Validate and cost one walk.  Reads the instance, writes nothing.

    Raises :class:`TravelRefusal` for anything the server will not run and
    :class:`TravelError` for a map that cannot be costed (which content
    validation should already have rejected).
    """

    if context is None:
        raise TravelRefusal("travel_unavailable")
    uid = str(intent.get("actor_id") or "").removeprefix("player:")
    destination = str(intent.get("destination") or "").strip()
    if not destination:
        raise TravelRefusal("destination_required")
    origin = str(context.origin or "").strip()
    if not origin:
        raise TravelRefusal("no_known_location", actor=uid)
    if destination == origin:
        raise TravelRefusal("already_there", location=destination)
    transport = str(intent.get("transport") or "foot")
    pace = str(intent.get("pace") or DEFAULT_PACE)
    try:
        plan = plan_journey(
            context.network, origin, destination, transport=transport, pace=pace,
            resume=context.resume,
        )
    except TravelGraphError as exc:
        # 图上没有这个节点：作者写错，或客户端编了地名。与「有节点但无路」
        # 是两种不同的错误，提示也必须不同。
        raise TravelRefusal(exc.code, **exc.detail) from exc
    except TravelError as exc:
        raise TravelRefusal(exc.code, **exc.detail) from exc
    if plan is None:
        raise TravelRefusal("no_route", from_ref=origin, to_ref=destination)
    marker = str(context.markers.get(destination) or "").strip().casefold()
    return _plan_of(
        plan, uid=uid, origin=origin, destination=destination,
        transport=transport, pace=pace, marker=marker,
        start=int(context.start_minutes),
        party=tuple(str(item) for item in getattr(instance, "players", {})),
    )


def _plan_of(
    plan: JourneyPlan, *, uid: str, origin: str, destination: str,
    transport: str, pace: str, marker: str, start: int, party: tuple[str, ...],
) -> TravelPlan:
    return TravelPlan(
        actor_id=f"player:{uid}",
        origin=origin,
        destination=destination,
        route=tuple(plan.nodes),
        surfaces=tuple(plan.surfaces),
        miles=float(plan.miles),
        minutes=int(plan.minutes),
        segments=journey_segments(start, int(plan.minutes)),
        transport=transport,
        pace=pace,
        marker=marker,
        start_minutes=start,
        party=party,
        node_minutes=tuple(int(item) for item in getattr(plan, "node_minutes", ()) or ()),
        node_march=tuple(int(item) for item in getattr(plan, "node_march", ()) or ()),
        node_miles=tuple(float(item) for item in getattr(plan, "node_miles", ()) or ()),
        camps=tuple(
            (int(span[0]), int(span[1]))
            for span in getattr(plan, "camps", ()) or ()
        ),
        resume_walked_miles=float(getattr(plan, "resume_walked_miles", 0.0) or 0.0),
    )


@dataclass(frozen=True)
class LegRoll:
    """What asking one travel day at a time produced.

    A stop is an *open scene*, not a snapshot: ``halt`` carries where the party
    stopped, what the table or module opened, and what is left of the walk.  One
    encounter is one halt; there is no separate event list and no second roll.
    """

    segments: int
    rolled: int
    triggered: int
    halt: Mapping[str, Any] | None = None
    #: What the scene costs once it is over (``row.minutes``).  Charged when the
    #: party resumes, not at the stop: the halt is a place they are standing in,
    #: and the clock has already been billed for the walk that got them there.
    scene_minutes: int = 0
    #: The ``road.*`` facts the scene leaves behind.  On the receipt, never in
    #: ``halt.scene``: a scene block says what is there, not what it writes.
    world_ops: tuple[Mapping[str, Any], ...] = ()
    #: Why the gate said yes (danger, chance, the draw).  Provenance for the
    #: receipt, not part of ``halt``: a halt is where the party stands.  A preset
    #: has no trigger at all, because nothing was rolled to reach it.
    trigger: Mapping[str, Any] | None = None


def stop_ref(nodes: Sequence[str], node_minutes: Sequence[int], at: int) -> str:
    """The last place the party actually reached by minute ``at``.

    A stop between two nodes names the one behind it, never a new place: the
    world only holds declared locations, and inventing an "on the road" entity
    for every scene would pollute the map with places no author wrote.  What is
    left of the walk is carried by ``halt.remaining_minutes``.
    """

    chosen = str(nodes[0]) if nodes else ""
    for index, minute in enumerate(node_minutes):
        if index >= len(nodes):
            break
        if int(minute) <= int(at):
            chosen = str(nodes[index])
    return chosen


def roll_leg(
    pulse: PartyPulse,
    trace: EncounterTrace,
    rng: Any,
    *,
    segments: int,
    destination: str = "",
    combat_status: str = "none",
    request_status: str = "",
    table: EncounterTable | None = None,
    environment: str = "",
    start_minutes: int = 0,
    total_minutes: int = 0,
    nodes: Sequence[str] = (),
    node_minutes: Sequence[int] = (),
    scheduled: Sequence[Mapping[str, Any]] = (),
    seen: Sequence[str] = (),
) -> LegRoll:
    """Walk each travel day in order; the first scene to open ends the walk.

    A scheduled preset owns its own segment: that segment consumes no random
    roll at all, whether the preset is waiting at its start, middle or end.  A
    segment without a preset asks the gate once.  A quiet segment simply ends;
    there is no second "what else" table any more.  A triggered segment rolls
    the one d100 table and opens its row as the scene.  Later segments do not
    happen, because the party is standing in the scene.
    """

    total = max(0, int(segments))
    marker = str(destination or "").strip().casefold()
    bounds = segment_bounds(start_minutes, int(total_minutes)) if total_minutes > 0 else ()
    rolled = 0
    triggered = 0
    halt: dict[str, Any] | None = None
    scene_minutes = 0
    world_ops: list[Mapping[str, Any]] = []
    trigger: Mapping[str, Any] | None = None
    for _ in range(total):
        index = rolled
        low, high = bounds[index] if 0 <= index < len(bounds) else (0, max(0, total_minutes))
        preset = _scheduled_for_segment(
            scheduled, segment=index, low=low, high=high,
            nodes=nodes, node_minutes=node_minutes,
        )
        if preset is not None:
            at = _scheduled_minute(
                preset, low=low, high=high, total=total_minutes,
                nodes=nodes, node_minutes=node_minutes,
            )
            payload, scene_minutes, world_ops = _scheduled_scene(preset, segment=index)
            halt = _halt_record(
                at=at, scene=payload,
                nodes=nodes, node_minutes=node_minutes, total=total_minutes,
            )
            rolled += 1
            triggered += 1
            break
        decision = trigger_decision(
            JourneyState(
                segments=total, rolled=rolled, triggered=triggered,
                destination=marker,
            ),
            pulse, trace, rng,
            combat_status=combat_status,
            request_status=request_status,
            mode="auto",
        )
        if decision.roll < 0:
            break
        rolled += 1
        if not decision.trigger:
            continue
        opened = _random_scene(
            table, pulse.levels, rng,
            environment=environment,
            night=is_night(start_minutes + low) if bounds else None,
            start_minutes=start_minutes, segment=index, seen=seen,
        )
        if opened is None:
            # 表无法回答（无表/无环境/无档位）时，这一段不打开场景；GAP 见任务书。
            continue
        drawn = {
            "segment": index,
            "danger": float(decision.danger),
            "chance": float(decision.chance),
            "roll": float(decision.roll),
            "reason": str(decision.reason),
        }
        payload, scene_minutes, world_ops = opened
        at = _random_minute(rng, low=low, high=high, total=total_minutes)
        trigger = drawn
        halt = _halt_record(
            at=at, scene=payload, nodes=nodes, node_minutes=node_minutes,
            total=total_minutes,
        )
        triggered += 1
        break
    return LegRoll(
        segments=total, rolled=rolled, triggered=triggered, halt=halt,
        scene_minutes=scene_minutes, world_ops=tuple(world_ops),
        trigger=trigger,
    )


def _random_minute(rng: Any, *, low: int, high: int, total: int) -> int:
    span = high - low
    if span >= 2:
        return low + 1 + min(span - 2, int(float(rng.random()) * (span - 1)))
    if total > low:
        return low + 1
    return low


def _random_scene(
    table: EncounterTable | None,
    levels: Sequence[int],
    rng: Any,
    *,
    environment: str,
    night: bool | None,
    start_minutes: int,
    segment: int,
    seen: Sequence[str] = (),
) -> tuple[dict[str, Any], int, list[Mapping[str, Any]]] | None:
    """The open scene, its cost, and the facts it writes.

    Three answers, kept apart on purpose: ``halt.scene`` says what is here, the
    receipt carries what it costs and what it writes.  Folding the last two into
    the scene block would make the ledger claim a scene has already happened.
    """

    if table is None:
        return None
    chosen = str(environment or "").strip() or table.default_environment()
    tier = table.tier_for_levels(levels)
    if not chosen or not tier or chosen not in table.environments:
        return None
    scene: EncounterScene = sample_encounter(
        table, chosen, tier, rng, night=night, seen=seen,
    )
    payload = {
        "occurrence_id": f"random:{start_minutes}:{segment}:{scene.id}",
        "source": f"random:{scene.id}",
        "id": scene.id,
        "premise": scene.premise,
        "present": [dict(item) for item in scene.present],
        # 这一行掷在哪张表上，就记在场景里。地形不是渲染提示而是战斗事实：
        # 开战要摆哪张图、哪几格是泥，都从它派生。读回去要跟着停点走，
        # 所以记在这里而不是另起一个"当前地形"的全局。
        "terrain": chosen,
        # 掷这一行时的天色。钟点只在掷出这一刻是真的：本模块开头那句
        # "a second walk at a different clock would disagree" 说的就是它——
        # 换一个钟点重放，昼夜会变，遭遇表都可能换一张。所以天色跟着停点
        # 记下来，开战时读这个值，不读"现在几点"。``None`` 是这一次没有
        # 钟点区间可算（整程 0 分钟），与老存档读回来的缺失是同一个答案。
        "night": night,
        "status": "open",
    }
    return payload, int(scene.minutes), list(scene.ops)


def _scheduled_scene(
    raw: Mapping[str, Any], *, segment: int,
) -> tuple[dict[str, Any], int, list[Mapping[str, Any]]]:
    """A preset as the same three answers a random row gives.

    One shape for both sources is the point of S10: an Adventure node and a
    forest row differ in where they came from, not in what the ledger records.
    """

    inner = raw.get("scene")
    source = inner if isinstance(inner, Mapping) else raw
    occurrence = str(
        raw.get("occurrence_id") or source.get("occurrence_id")
        or f"adventure:{raw.get('id') or source.get('id') or segment}"
    )
    present_raw = source.get("present")
    payload: dict[str, Any] = {
        "occurrence_id": occurrence,
        "source": str(raw.get("source") or source.get("source") or "adventure"),
        "id": str(source.get("id") or raw.get("id") or occurrence),
        "premise": str(source.get("premise") or ""),
        "present": [
            dict(item) for item in present_raw
            if isinstance(item, Mapping)
        ] if isinstance(present_raw, (list, tuple)) else [],
        # 冒险节点可以自带地形；没有就留空串，交给遇战编排走降级（剧院图）。
        # 用空串而不是 None：旧存档读回来也是空串，两者必须是同一个答案。
        # 先读内层再读外层：节点写成 `{"terrain": …, "scene": {…}}`（地形描述
        # 的是停在哪，不是场景里发生了什么）和写在 `scene` 里，都是作者会写的样子。
        "terrain": str(source.get("terrain") or raw.get("terrain") or ""),
        "status": "open",
    }
    raw_ops = source.get("ops") or raw.get("world_ops")
    ops: list[Mapping[str, Any]] = [
        dict(op) for op in raw_ops if isinstance(op, Mapping)
    ] if isinstance(raw_ops, (list, tuple)) else []
    minutes = source.get("minutes")
    return payload, max(0, int(minutes) if isinstance(minutes, int) else 0), ops


def _scheduled_for_segment(
    scheduled: Sequence[Mapping[str, Any]], *, segment: int, low: int, high: int,
    nodes: Sequence[str], node_minutes: Sequence[int],
) -> Mapping[str, Any] | None:
    for item in scheduled:
        explicit = item.get("segment")
        if isinstance(explicit, int) and not isinstance(explicit, bool):
            if int(explicit) == segment:
                return item
            continue
        ref = str(item.get("at_ref") or "").strip()
        if not ref or ref not in nodes:
            continue
        position = nodes.index(ref)
        minute = int(node_minutes[position]) if position < len(node_minutes) else 0
        # 段首、段中、段尾都算（任务书 §4.5）。整程最后一分钟是唯一例外：
        # 停在那里会让行程以 ``remaining_minutes: 0`` 收尾，而"到站"是旅程
        # 完成，不是路上的停点——目的地上的场景属于 Adventure 的开场，不归
        # 这条路调度。写成 ``[low, high)`` 就把这条边界说清楚了。
        if low <= minute < high or (segment == 0 and minute <= low):
            return item
    return None


def _scheduled_minute(
    raw: Mapping[str, Any], *, low: int, high: int, total: int,
    nodes: Sequence[str], node_minutes: Sequence[int],
) -> int:
    explicit = raw.get("at")
    if isinstance(explicit, int) and not isinstance(explicit, bool):
        return max(0, min(int(explicit), total))
    ref = str(raw.get("at_ref") or "").strip()
    if ref in nodes:
        position = nodes.index(ref)
        if position < len(node_minutes):
            minute = int(node_minutes[position])
            if low <= minute < high:
                return minute
    return min(low, max(0, total - 1))


def _halt_record(
    *,
    at: int,
    scene: Mapping[str, Any],
    nodes: Sequence[str],
    node_minutes: Sequence[int],
    total: int,
) -> dict[str, Any]:
    walked = max(0, min(int(at), int(total)))
    return {
        "at": walked,
        "at_ref": stop_ref(nodes, node_minutes, walked),
        "walked_minutes": walked,
        "remaining_minutes": max(0, int(total) - walked),
        "destination": str(nodes[-1]) if nodes else "",
        "scene": dict(scene),
    }


__all__ = [
    "MINUTES_PER_DAY",
    "PROCESS_KIND",
    "TRAVEL_INTENT_TYPE",
    "LegRoll",
    "TravelContext",
    "TravelPlan",
    "TravelRefusal",
    "edge_pairs",
    "journey_segments",
    "party_sheets",
    "remember_seen_row",
    "resolve_travel",
    "roll_leg",
    "seen_row_ids",
    "segment_bounds",
    "stop_ref",
    "travel_context",
    "travel_journey_record",
]
