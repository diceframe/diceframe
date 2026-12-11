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
from src.rulesets.dnd2024.encounters.events import EventTable, is_night, sample_event_for
from src.rulesets.dnd2024.encounters.rhythm import (
    EncounterTrace,
    JourneyState,
    PartyPulse,
    trigger_decision,
)
from src.rulesets.dnd2024.exploration.travel import (
    DEFAULT_PACE,
    JourneyPlan,
    TravelError,
    plan_journey,
)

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

    def event(
        self,
        *,
        rolled: int = 0,
        triggered: int = 0,
        hit: Mapping[str, Any] | None = None,
        events: tuple[Mapping[str, Any], ...] = (),
        extra_minutes: int = 0,
        stop: int | None = None,
    ) -> dict[str, Any]:
        """The ledger record.  Everything here must replay to the same journey.

        ``rolled`` / ``triggered`` / ``hit`` are the outcome of asking the
        encounter gate once per segment, which the resolver does before this
        record is written.  They travel in the event because the reducer must
        not re-roll: a replay at a different clock would disagree.

        ``events`` are the road's own incidents, each carrying the ops it wrote
        and the minutes it cost.  They are recorded rather than re-derived for
        the same reason: a replay cannot roll the table again.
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
            "events": [dict(item) for item in events],
            "extra_minutes": int(extra_minutes),
            # 营地窗口随事件走：它是这次旅程的几何，重放时不该再按地图算一遍。
            # 与 ``minutes`` 同一基准（旅程分钟，含营地），所以「哪些营地走完了」
            # 是一句话的比较，不需要第二个基准。
            "camps": [list(span) for span in self.camps],
        }
        if hit is not None:
            record["hit"] = dict(hit)
        if stop is not None:
            # The clock stops where the incident was, and the party is at the
            # last place it actually reached.  ``minutes`` becomes the walked
            # half: a receipt that claimed the whole walk after a fight at noon
            # of day two would replay the party into the destination.
            walked = max(0, min(int(stop), self.minutes))
            # ``extra_minutes`` is road time already spent before the halt, so it
            # is part of how far the clock moved; ``remaining_minutes`` is road
            # not yet walked, so it excludes it.
            at = walked + max(0, int(extra_minutes))
            record["minutes"] = at
            halted: dict[str, Any] = {
                "at": at,
                "at_ref": str((hit or {}).get("at_ref") or ""),
                "remaining_minutes": self.minutes - walked,
                # 纯旅程走了多少分钟（不含路上事件耽误的部分）。``at`` 回答
                # 「时钟到哪」，这个数回答「走到哪」——两者在 halt 时不同，
                # 而营地要用后者筛，否则停点被路上事件推后会多算营地。
                # 注意与 ``edge.walked_minutes``（走进这条边的分钟）不是一个基准。
                "walked_minutes": walked,
            }
            # Where the party is *on* the road, so the next walk can start from
            # there instead of walking the same miles twice.
            edge = self.edge_at(walked)
            if edge is not None:
                halted["edge"] = edge
            record["halted"] = halted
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
            return {
                "from": nodes[index],
                "to": nodes[index + 1],
                "walked_miles": round(span * (marched - low) / (high - low), 3),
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
    )


@dataclass(frozen=True)
class LegRoll:
    """What asking the gate once per segment produced.

    ``rolled`` counts segments that actually got a roll -- a guard that stops
    the gate (combat, a pending request) leaves it short of ``segments``, and
    the director re-asks later.  ``hit`` is the *earliest* triggered segment,
    kept as a plain mapping because it is written into the event ledger.

    ``events`` are the quiet segments' incidents.  They are not part of
    ``triggered``: that counter feeds the destination guard, and a ford that
    cost four hours is not a fight the party already had.
    """

    segments: int
    rolled: int
    triggered: int
    hit: Mapping[str, Any] | None = None
    events: tuple[Mapping[str, Any], ...] = ()
    extra_minutes: int = 0


def stop_ref(nodes: Sequence[str], node_minutes: Sequence[int], at: int) -> str:
    """The last place the party actually reached by minute ``at``.

    A stop between two nodes names the one behind it, never a new place: the
    world only holds declared locations, and inventing an "on the road" entity
    for every fight would pollute the map with places no author wrote.  What is
    left of the walk is carried by ``halted.remaining_minutes``, not by a fake
    node.
    """

    chosen = ""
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
    events: EventTable | None = None,
    event_environment: str = "",
    start_minutes: int = 0,
    total_minutes: int = 0,
    nodes: Sequence[str] = (),
    node_minutes: Sequence[int] = (),
) -> LegRoll:
    """Ask the gate once per travel day, in order, and stop when it refuses.

    A guard that fires (combat, a pending request, a destination-protected last
    segment) is *not* an answer to this segment, so ``rolled`` stops short and
    the director can ask again once the obstruction clears.  Telling the two
    apart is why the loop reads ``decision.roll < 0`` instead of matching
    reason strings: ``stop()`` sets ``roll`` to -1, and a new guard cannot
    silently start counting as "asked".

    A quiet segment then gets one road-event roll.  That is a second question,
    not a second chance at the first one: the event table has no creatures, so
    it cannot make a fight more or less likely.

    A table that paces itself -- it declares ``period_minutes`` and has a row
    that says nothing happened -- takes the gate's *probability* out of the
    loop.  The guards still run (combat, a pending request, the destination of
    the last segment), because those are not questions of frequency; what gives
    way is the extra roll that would otherwise multiply with the table's own.

    A triggered segment also gets *when* in that day: one uniform draw inside the
    segment's own minutes (``segment_bounds``) decides the moment, and the place
    is the last node reached by then.  This is a second random quantity, not a
    second roll of the same question -- frequency is still one answer per travel
    day, and the walk is not stopped at a fixed point like midnight.

    ``mode`` is pinned to ``auto``: automation decides whether an encounter
    starts by itself, not whether a road has one.  The director honours manual
    mode when it consumes ``hit``.
    """

    total = max(0, int(segments))
    marker = str(destination or "").strip().casefold()
    self_paced = events is not None and events.paces_itself()
    bounds = segment_bounds(start_minutes, int(total_minutes)) if total_minutes > 0 else ()
    rolled = 0
    triggered = 0
    hit: dict[str, Any] | None = None
    collected: list[dict[str, Any]] = []
    extra_minutes = 0
    for _ in range(total):
        decision = trigger_decision(
            JourneyState(
                segments=total, rolled=rolled, triggered=triggered,
                destination=marker,
            ),
            pulse, trace, rng,
            combat_status=combat_status,
            request_status=request_status,
            mode="auto",
            self_paced=self_paced,
        )
        if decision.roll < 0:
            break
        rolled += 1
        if not decision.trigger:
            index = int(decision.rolled)
            low = bounds[index][0] if 0 <= index < len(bounds) else 0
            event = sample_event_for(
                events, pulse.levels, rng, environment=event_environment,
                # 昼夜按段起点判定：路表事件没有独立时刻（代价已折叠进
                # ``minutes``），假装知道它发生在段内哪一刻会更假。
                night=is_night(start_minutes + low) if bounds else None,
            )
            if event is not None:
                collected.append(event.record(decision.rolled))
                extra_minutes += event.minutes
            continue
        triggered += 1
        if hit is None:
            index = int(decision.rolled)
            low, high = bounds[index] if 0 <= index < len(bounds) else (0, 0)
            span = high - low
            # 在段内均匀取一刻，且不取段的左端点：``at == low`` 会让旅程停在
            # 出发那一分钟（时钟不动、process 的 due_at 也不在未来）。段只有
            # 一分钟长时没有可取的中间点，只能停在段首。
            if span >= 2:
                at = low + 1 + min(span - 2, int(float(rng.random()) * (span - 1)))
            elif int(total_minutes) > low:
                # 一分钟长的段没有中间点，但停在段首就意味着"刚出发"：
                # 时钟一分子都不走，`start_process` 的 due_at 也不在未来。
                at = low + 1
            else:
                at = low
            hit = {
                "segment": index,
                "danger": float(decision.danger),
                "chance": float(decision.chance),
                "roll": float(decision.roll),
                "reason": str(decision.reason),
                "at": at,
                "at_ref": stop_ref(nodes, node_minutes, at),
            }
            # 旅程停在那一刻。后面的段没有发生：不掷、不采事件表、不计时，
            # 否则停点之后的路面代价会并进 ``halted.at`` 与世界写入——那等于
            # 队伍在原地打了一仗，却把没走过的路也结算了。
            break
    return LegRoll(
        segments=total, rolled=rolled, triggered=triggered, hit=hit,
        events=tuple(collected), extra_minutes=extra_minutes,
    )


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
    "resolve_travel",
    "roll_leg",
    "segment_bounds",
    "stop_ref",
    "travel_context",
]
