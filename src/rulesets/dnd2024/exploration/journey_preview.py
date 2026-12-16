"""Walk a journey without moving anything: what would happen, and from where.

The author's question is not "is this JSON legal" but "does this road actually
do something".  A module can validate, load, and still be silent for a whole
campaign: a table that is never selected, an environment the table does not
have, a tier the party's level never falls in.  This module answers that by
running the real resolver and the real gate over an in-memory instance and
reporting what came back.

It deliberately does not:

* **re-cost the road.**  ``resolve_travel`` is called, not copied.  A preview
  that costed travel its own way would predict a journey nobody can take.
* **roll its own dice.**  ``roll_leg_for_instance`` is the same call the
  engine makes, with the same table choice and the same party pulse.
* **write anything.**  No ``commit_travel``, no save, no clock, no state.  The
  instance it is handed is read, never written; the caller decides whether the
  report is worth acting on.

The report also carries the compiled table (``composed``): which layer each
final d100 span came from (common -> biome -> module) and which numbers a
module's own rows took over.

What it does not promise: that the prose is any good, that the encounters are
fair, or that the module is fun.  It proves the deterministic path is wired.
"""

from __future__ import annotations

from typing import Any, Mapping

from src.rulesets.dnd2024.encounters.events import EVENT_TABLE_ID, EncounterTable
from src.rulesets.dnd2024.encounters.rhythm import party_pulse
from src.rulesets.dnd2024.exploration.event_tables import (
    EventTableChoice,
    JourneyContent,
    choose_event_table,
    roll_leg_for_instance,
)
from src.rulesets.dnd2024.exploration.journey import (
    TravelContext,
    TravelPlan,
    TravelRefusal,
    party_sheets,
    resolve_travel,
    travel_context,
)


def preview_journey(
    instance: Any,
    *,
    travel: Mapping[str, Any] | None,
    intent: Mapping[str, Any],
    rng: Any,
    bundle: Any = None,
    content: JourneyContent | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    """Cost and roll one walk, and say where every answer came from.

    A preview still rolls dice, so the caller owns the ``rng``: a module that
    builds its own entropy puts its rolls outside the one place this repository
    audits.  ``seed`` is only what the caller built the generator from, echoed
    back so two reports can be compared.
    """

    context = travel_context(travel)
    if context is None or not context.network.nodes:
        return _failure("travel_unavailable", "the map has no routable network")
    try:
        plan = resolve_travel(instance, intent, context)
        choice = choose_event_table(bundle, context, content)
        leg = roll_leg_for_instance(
            instance, plan, rng,
            bundle=bundle, travel=context, choice=choice,
        )
    except TravelRefusal as exc:
        return _failure(exc.code, str(exc), detail=dict(exc.detail))
    return _report(instance, plan, choice, leg, context=context, seed=seed)


def _report(
    instance: Any,
    plan: TravelPlan,
    choice: EventTableChoice,
    leg: Any,
    *,
    context: TravelContext,
    seed: int,
) -> dict[str, Any]:
    levels = tuple(party_pulse(party_sheets(instance)).levels)
    gaps = _gaps(choice, levels)
    scheduled = [dict(item) for item in context.scheduled]
    gaps.extend(_preset_gaps(scheduled, plan.route))
    return {
        "ok": True,
        "seed": int(seed),
        "route": {
            "from_ref": plan.origin,
            "to_ref": plan.destination,
            "route": list(plan.route),
            "surfaces": list(plan.surfaces),
            "miles": plan.miles,
            "minutes": plan.minutes,
            "segments": plan.segments,
            "transport": plan.transport,
            "pace": plan.pace,
            "marker": plan.marker,
            "start_minutes": plan.start_minutes,
            # 停点让这一程提前结束；场景自己的耗时留到 resume，预览也不提前算它。
            "end_minutes": (
                plan.start_minutes + int(leg.halt["at"])
                if isinstance(leg.halt, Mapping)
                else plan.start_minutes + plan.minutes
            ),
        },
        "table": choice.record(),
        # 合成后的最终表：作者要看到自己那几行挤掉了哪一格、剩下哪些格来自哪一层。
        "composed": choice.composition.record() if choice.composition else None,
        "rolled": leg.rolled,
        "triggered": leg.triggered,
        "halt": leg.halt,
        "trigger": leg.trigger,
        "scene_minutes": int(leg.scene_minutes),
        "world_ops": [dict(op) for op in leg.world_ops],
        "scheduled": scheduled,
        "gaps": gaps,
    }


def _preset_gaps(
    scheduled: list[dict[str, Any]], route: tuple[str, ...],
) -> list[dict[str, str]]:
    """Presets that are scheduled but will never open on the previewed road.

    A preset parks at a marker; if that marker is not a node of this route the
    segment matcher skips it and the party walks on into random encounters --
    correct behaviour, and exactly the outcome an author cannot see from the
    module files.  Naming it here is the difference between "my scene never
    fires" and "my scene is on the wrong road".
    """

    gaps: list[dict[str, str]] = []
    for item in scheduled:
        if isinstance(item.get("segment"), int):
            continue  # 显式段号：不依赖路网，永远匹配得到。
        marker = str(item.get("at_ref") or "").strip()
        if marker and marker not in route:
            gaps.append({
                "code": "preset_off_route",
                "message": (
                    f"scheduled preset waits at {marker!r}, which is not on this "
                    f"route ({', '.join(route)}); it will never open here"
                ),
            })
    return gaps


def _gaps(choice: EventTableChoice, levels: tuple[int, ...]) -> list[dict[str, str]]:
    """Everything the report can say "this will not be seen" about."""

    gaps: list[dict[str, str]] = []
    table: EncounterTable | None = choice.table
    if table is None:
        gaps.append({
            "code": "no_event_table",
            "message": (
                "no table answers here, so no scene can open "
                f"(looked for {choice.ref or EVENT_TABLE_ID})"
            ),
        })
        return gaps
    if not table.tier_for_levels(levels):
        gaps.append({
            "code": "no_applicable_tier",
            "message": (
                "no level band covers this party "
                f"(levels {list(levels)}); no scene can be opened"
            ),
        })
    return gaps


def _failure(code: str, message: str, *, detail: Any = None) -> dict[str, Any]:
    return {
        "ok": False,
        "code": code,
        "error": message,
        "detail": dict(detail or {}),
        "gaps": [],
    }


__all__ = ["preview_journey"]
