"""Which table answers "what else is on the road", and in which landscape.

Three things could name the table, and only one of them may win:

* the map's ``journey.event_table_ref`` -- the author's claim;
* the pack's own content catalog, reached through ``ContentRef``;
* the ruleset bundle's built-in ``srd_wilderness_encounters``.

The order is **claim → built-in**, and the claim never loses to a fallback: a
map that names a table it cannot get is a broken map, not a map that quietly
uses the SRD table instead.  Falling back would let an author believe their
table is in play for a whole campaign while every road event comes from a
forest in somebody else's book.

``environment`` is the same kind of claim when the map names a module table: a
module table that does not declare that landscape is a content error, not an
invitation to try another one of its environments.  The ruleset's own table is
different: its ``default`` environment is the common layer any landscape can
lean on, and the built-in table for that landscape (if any) plus the module's
rows compile on top of it in that order -- see :mod:`encounters.composition`.
When the map says nothing, the table's own default environment answers (a
``default`` environment when present, otherwise its single environment).

Nothing here writes, and nothing here rolls dice except through
``journey.roll_leg``, so a preview and a real walk cannot drift apart.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Mapping

from src.content_modules.refs import ContentRefError, parse_content_ref
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.content.catalog import DndContentCatalog
from src.rulesets.dnd2024.encounters.composition import (
    ComposedTable,
    builtin_covers,
    compose_journey_table,
)
from src.rulesets.dnd2024.encounters.events import (
    EVENT_TABLE_ID,
    EVENT_TABLE_KIND,
    EncounterTable,
    EventTableError,
)
from src.rulesets.dnd2024.encounters.loading import load_event_table
from src.rulesets.dnd2024.encounters.rhythm import encounter_trace, party_pulse
from src.rulesets.dnd2024.exploration.journey import (
    LegRoll,
    TravelContext,
    TravelPlan,
    TravelRefusal,
    party_sheets,
    roll_leg,
    seen_row_ids,
    travel_context,
)


@dataclass(frozen=True)
class JourneyContent:
    """Lazy access to the runtime's content chain.

    Lazy because an exploration intent that casts a spell must not pay for a
    content catalog it will never read: the chain is built only when a map
    actually claims a table.
    """

    catalog: Callable[[], DndContentCatalog]
    default_source: Callable[[], str]


def journey_content(owner: Any, instance: Any) -> JourneyContent:
    """Lazy chain access for the runtime that owns the catalog and the source.

    ``owner`` is the ruleset runtime: it alone knows which module owns this
    instance and how to build the ordered catalog.  Wrapped in closures so a
    walk that never names a table never builds one.
    """

    return JourneyContent(
        catalog=lambda: owner.content_catalog(instance),
        default_source=lambda: owner.adventure_content_source(instance),
    )


@dataclass(frozen=True)
class EventTableChoice:
    """The table that will answer, and where the answer came from.

    ``builtin`` is provenance, not a success flag: a preview reports it so a
    reader can tell "the map's table is in play" from "the SRD table is".
    """

    table: EncounterTable | None
    ref: str = ""
    source: str = ""
    environment: str = ""
    builtin: bool = False
    #: The compiled stack (common -> biome -> module) this answer came from.
    composition: ComposedTable | None = None

    def record(self) -> dict[str, Any]:
        """The provenance a validation or preview report prints."""

        return {
            "ref": self.ref,
            "source": self.source,
            "environment": self.environment,
            "builtin": bool(self.builtin),
            "available": self.table is not None,
            "layers": list(self.composition.layers) if self.composition else [],
        }


def choose_event_table(
    bundle: Any,
    context: TravelContext | None,
    content: JourneyContent | None = None,
) -> EventTableChoice:
    """The one answer to "which table", for both the real walk and a preview."""

    environment = str(getattr(context, "environment", "") or "").strip()
    raw_ref = getattr(context, "event_table_ref", "") or ""
    if not raw_ref:
        return _builtin_choice(bundle, environment)
    label = str(raw_ref)
    if content is None:
        raise TravelRefusal("event_table_unresolved", ref=label, reason="no_content_chain")
    try:
        ref = parse_content_ref(raw_ref, default_source=content.default_source())
    except ContentRefError as exc:
        raise TravelRefusal("event_table_unresolved", ref=label, reason=str(exc)) from None
    if ref.kind != EVENT_TABLE_KIND:
        raise TravelRefusal(
            "event_table_unresolved", ref=label, reason=f"kind_is_{ref.kind}",
        )
    record = content.catalog().resolve(ref)
    if record is None:
        raise TravelRefusal(
            "event_table_unresolved", ref=label,
            reason=f"missing_in_{ref.source}", source=ref.source,
        )
    table = _table_from_record(ref.id, record)
    chosen = environment or table.default_environment()
    if not chosen:
        # 多环境表 + 地图没说环境 = 只能猜；猜错就是整条路都用错的行。
        raise TravelRefusal(
            "event_table_environment_missing", ref=label, reason="table_has_many_environments",
        )
    _require_environment(table, chosen, label)
    builtin = load_event_table(bundle, EVENT_TABLE_ID) if bundle is not None else None
    composition = _compose(label, chosen, builtin=builtin, module=table)
    return EventTableChoice(
        table=composition.table, ref=f"{EVENT_TABLE_KIND}:{ref.id}",
        source=ref.source, environment=chosen, composition=composition,
    )


def roll_leg_for_instance(
    instance: Any,
    plan: TravelPlan,
    rng: Any,
    *,
    bundle: Any = None,
    content: JourneyContent | None = None,
    travel: Any = None,
    choice: EventTableChoice | None = None,
) -> LegRoll:
    """Ask the gate once per segment, with this map's table and landscape.

    The engine and the preview both come through here, which is the point:
    "predicted" and "actually rolled" cannot use different tables, different
    environments or different costing without one of them failing.

    ``choice`` exists so a caller that must *report* the provenance does not
    resolve the table a second time; it must still come from
    :func:`choose_event_table`, and the default is exactly that call.
    """

    context = travel if isinstance(travel, TravelContext) else travel_context(travel)
    chosen = choice or choose_event_table(bundle, context, content)
    combat_status, request_status, trace, seen = _leg_state(instance)
    try:
        return roll_leg(
            party_pulse(party_sheets(instance)), trace, rng,
            segments=plan.segments, destination=plan.marker,
            combat_status=combat_status, request_status=request_status,
            table=chosen.table, environment=chosen.environment,
            start_minutes=plan.start_minutes, total_minutes=plan.minutes,
            nodes=plan.route, node_minutes=plan.node_minutes,
            scheduled=context.scheduled if context is not None else (),
            seen=seen,
        )
    except EventTableError as exc:
        # 表在装载期已经验过；走到这里说明环境与表在同一存档里对不上。
        # 把它变成"这一程走不了"，而不是让面板打成 500。
        raise TravelRefusal(
            "event_table_environment_missing", ref=chosen.ref, reason=str(exc),
        ) from None


def _builtin_choice(bundle: Any, environment: str) -> EventTableChoice:
    table = None if bundle is None else load_event_table(bundle, EVENT_TABLE_ID)
    if table is None:
        # 规则包没有路表是合法的：路可以一直是安静的。
        return EventTableChoice(table=None, environment=environment, builtin=True)
    chosen = environment or table.default_environment()
    if not chosen:
        raise TravelRefusal(
            "event_table_environment_missing", ref=EVENT_TABLE_ID,
            reason="table_has_many_environments",
        )
    if not builtin_covers(table, chosen):
        raise TravelRefusal(
            "event_table_environment_missing", ref=EVENT_TABLE_ID,
            environment=chosen, reason="table_does_not_cover_it",
        )
    composition = _compose(EVENT_TABLE_ID, chosen, builtin=table)
    return EventTableChoice(
        table=composition.table, ref=f"{EVENT_TABLE_KIND}:{EVENT_TABLE_ID}",
        environment=chosen, builtin=True, composition=composition,
    )


def _compose(
    label: str,
    environment: str,
    *,
    builtin: EncounterTable | None,
    module: EncounterTable | None = None,
) -> ComposedTable:
    """Compile the layers, or refuse the walk with the table's own reason.

    单层可以不满；合成后仍盖不满抽骰空间（例如模组声明了内核没有的一档却
    只写了几行）时，这一程走不了，而不是掷到空格上。
    """

    try:
        return compose_journey_table(
            environment=environment, builtin=builtin, module=module,
        )
    except EventTableError as exc:
        raise TravelRefusal(
            "event_table_incomplete", ref=label, environment=environment,
            reason=str(exc),
        ) from None


def _table_from_record(record_id: str, record: Mapping[str, Any]) -> EncounterTable:
    payload = dict(record)
    payload["kind"] = EVENT_TABLE_KIND
    payload.setdefault("id", record_id)
    try:
        return EncounterTable.from_entity(payload)
    except EventTableError as exc:
        # 目录装载期已经验过同一份记录；这里只剩"存档里的内容已变"这一种解释。
        raise TravelRefusal(
            "event_table_unresolved", ref=f"{EVENT_TABLE_KIND}:{record_id}",
            reason=str(exc),
        ) from None


def _require_environment(table: EncounterTable, environment: str, label: str) -> None:
    if environment and environment not in table.environments:
        raise TravelRefusal(
            "event_table_environment_missing",
            ref=label, environment=environment,
            reason="table_does_not_cover_it",
        )


def _leg_state(instance: Any) -> tuple[str, str, Any, tuple[str, ...]]:
    """Combat status, pending request status, trace, and seen road rows."""

    raw = ruleset_runtime.read_state(instance)
    state = raw if isinstance(raw, Mapping) else {}
    raw_combat = state.get("combat")
    combat = raw_combat if isinstance(raw_combat, Mapping) else {}
    raw_request = state.get("encounter_request")
    request = raw_request if isinstance(raw_request, Mapping) else {}
    return (
        str(combat.get("status") or "none"),
        str(request.get("status") or ""),
        encounter_trace(state),
        seen_row_ids(state.get("journey")),
    )


__all__ = [
    "EventTableChoice",
    "JourneyContent",
    "choose_event_table",
    "journey_content",
    "roll_leg_for_instance",
]
