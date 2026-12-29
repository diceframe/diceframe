"""World-clock deadlines for effects settled outside combat.

Combat stamps durations with ``rounds_to_minutes`` (a ten-round effect gets no
world-clock deadline at all).  Outside initiative there is no next turn to
fall back on, so a field effect that lasts one round still occupies one minute:
``rounds_to_minutes_ceil``.  The helpers here only *stamp and sweep* deadlines;
the combat mixins still own the actual removal predicates and event shapes, so
an out-of-combat sweep can never disagree with an in-combat one.
"""

from __future__ import annotations

from typing import Any

from src.engine.modules import ruleset_runtime
from src.rulesets.events import stable_batch_id

from ..combat.check_modes import condition_flags
from ..combat.primitives import CombatIntentError
from ..spells import duration as spell_duration
from .communications import comm_expiry_events
from .facts import scene_fact_expiry_events
from .world_effects import world_effect_expiry_events
from ..timeunits import duration_code_to_minutes, rounds_to_minutes_ceil

#: Effect modes that leave a standing state behind.  Healing / instantaneous
#: effects have no deadline to stamp.
_STANDING_MODES = frozenset({"buff", "debuff", "zone", "mark"})


def minutes_from_code(code: str) -> int | None:
    """The one authority for a duration code's world-clock length."""

    return duration_code_to_minutes(str(code or ""))


def minutes_for_effect(
    effect: dict[str, Any] | None, spell: dict[str, Any] | None,
    slot_level: int = 0, *, extended: bool = False,
) -> int | None:
    """Declared effect length in whole minutes, rounded up (one round → one)."""

    if not isinstance(effect, dict) or not isinstance(spell, dict):
        return None
    resolved = spell_duration.effective(
        effect, spell, slot_level=int(slot_level or 0), extended=bool(extended),
    )
    return rounds_to_minutes_ceil(resolved.total_rounds) if resolved.total_rounds else None


def minutes_for_narrative(spell: dict[str, Any] | None) -> int | None:
    """Length of an undeclared spell's concentration, from the spell catalogue."""

    if not isinstance(spell, dict):
        return None
    resolved = spell_duration.base({}, spell)
    return rounds_to_minutes_ceil(resolved.total_rounds) if resolved.total_rounds else None


def narrative_is_permanent(spell: dict[str, Any] | None) -> bool:
    """Whether this spell's own duration ends by an event, not by a clock.

    ``Until dispelled`` is a real duration with no deadline: callers stamp no
    ``expires_at_minute`` instead of treating it as a missing length.
    """

    if not isinstance(spell, dict):
        return False
    return spell_duration.base({}, spell).permanent


def needs_deadline(effect: dict[str, Any] | None) -> bool:
    """Whether an effect declaration leaves a state that must end on a clock."""

    if not isinstance(effect, dict):
        return False
    return (
        str(effect.get("mode") or "") in _STANDING_MODES
        or bool(effect.get("condition"))
    )


def stamp_field_expiry(
    events: list[dict[str, Any]], *, now_minute: int,
    spell_ref: str, spell: dict[str, Any], effect: dict[str, Any] | None,
    slot_level: int, extended: bool = False,
) -> list[dict[str, Any]]:
    """Give this cast's conditions and concentration one shared deadline.

    The combat stamper deliberately skips concentration-owned conditions and
    rounds short durations down.  Neither is acceptable out of combat: there
    is no turn boundary to end them, and the printed hour/minute is the only
    clock left.  Combat stamping is untouched -- this runs only on field casts.
    """

    minutes = minutes_for_effect(
        effect, spell, slot_level, extended=extended,
    ) if needs_deadline(effect) else None
    if minutes is None and bool(spell.get("concentration")):
        minutes = minutes_for_narrative(spell)
    if minutes is None:
        return events
    deadline = int(now_minute) + minutes
    for event in events:
        event_type = str(event.get("type") or "")
        if (
            event_type == "condition.applied"
            and str(event.get("source_spell_ref") or "") == spell_ref
        ):
            # Overwrite, never setdefault: the combat stamper rounds short
            # durations down and measures from the pre-advance clock, while a
            # field cast is measured from the clock after its casting time and
            # rounded up.  Keeping the combat value would drop a one-round
            # buff's deadline or expire a long cast the moment it lands.
            event["expires_at_minute"] = deadline
        elif (
            event_type == "dnd2024.concentration.started"
            and str(event.get("spell_ref") or "") == spell_ref
        ):
            event["expires_at_minute"] = deadline
    return events


def field_concentration_expiry_events(
    engine: Any, instance: Any, combat: dict[str, Any],
) -> list[dict[str, Any]]:
    """Break concentration whose printed length ran out or whose holder fell.

    Narrative spells (Guidance, Detect Magic, Scrying) have no effect
    declaration, so their only state is the concentration instance on the
    canonical character.  Its deadline is stamped by the field reducer, and
    this sweep reads it back through the same actor view combat uses.
    """

    now = engine._logical_minutes(instance)
    events: list[dict[str, Any]] = []
    for actor_id in engine._combat_actor_ids(instance, combat):
        identifier = str(actor_id)
        try:
            view = engine._actor_view(instance, combat, identifier)
        except CombatIntentError:
            continue
        holder = view.get("concentration")
        if not isinstance(holder, dict):
            continue
        reason = ""
        deadline = holder.get("expires_at_minute")
        if (
            isinstance(deadline, int) and not isinstance(deadline, bool)
            and now >= deadline
        ):
            reason = "duration expired"
        else:
            conditions = view.get("conditions") or {}
            incapacitated = condition_flags(
                engine.catalog.conditions, conditions,
            )["incapacitated"]
            if incapacitated or "dead" in conditions or int(view.get("hp", 0) or 0) <= 0:
                reason = "incapacitated"
        if reason:
            events.append({
                "type": "dnd2024.concentration.ended",
                "actor_id": identifier, "reason": reason,
            })
    return events


def field_expiry_events(
    engine: Any, instance: Any, combat: dict[str, Any], *,
    include_world_clock: bool = True,
) -> list[dict[str, Any]]:
    """Collect every out-of-combat expiry from the existing combat predicates."""

    events: list[dict[str, Any]] = []
    if include_world_clock:
        events.extend(engine._world_clock_expiry_events(instance, combat))
    events.extend(engine._timed_condition_expiry_events(instance, combat))
    events.extend(engine._shape_exit_events(instance, combat, events))
    concentration_events = field_concentration_expiry_events(engine, instance, combat)
    events.extend(concentration_events)
    ending_adjudications: set[str] = set()
    for ended in concentration_events:
        try:
            holder = engine._actor_view(
                instance, combat, str(ended.get("actor_id") or ""),
            ).get("concentration")
        except CombatIntentError:
            holder = None
        if isinstance(holder, dict) and holder.get("adjudication_id"):
            ending_adjudications.add(str(holder["adjudication_id"]))
    events.extend(scene_fact_expiry_events(
        ruleset_runtime.read_state(instance), engine._logical_minutes(instance),
    ))
    events.extend(world_effect_expiry_events(
        ruleset_runtime.read_state(instance), engine._logical_minutes(instance),
        skip_adjudication_ids=ending_adjudications,
    ))
    events.extend(comm_expiry_events(
        ruleset_runtime.read_state(instance), engine._logical_minutes(instance),
    ))
    return events


def expire_world_clock(runtime: Any, instance: Any) -> dict[str, Any]:
    """Sweep now-expired field effects into one ledger-backed event batch.

    The service layer may only speak to the ruleset through a runtime method:
    it cannot import a ruleset or name a ``dnd2024.*`` event.  A normal event
    batch keeps the ledger, version and replay protections intact; a bare
    in-place mutation of the aggregate would silently bypass all three.
    """

    state = ruleset_runtime.state(instance)
    # A rest / ritual service may advance the clock before any ruleset intent
    # has materialised the combat skeleton.  There is simply nothing to sweep
    # yet; creating state here would mutate an untouched aggregate.
    combat = state.get("combat") or {}
    engine = runtime._combat_engine(instance)
    events = field_expiry_events(engine, instance, combat)
    if not events:
        return {"ok": True, "applied": False, "event_batches": []}
    version = int(state.get("version", 0) or 0)
    intent_id = f"world-clock-expiry:{engine._logical_minutes(instance)}:{version}"
    batch = {
        "batch_id": stable_batch_id({"intent_id": intent_id}, version),
        "intent_id": intent_id,
        "intent_type": "world_clock.expiry",
        "expected_version": version,
        "result_version": version + 1,
        "events": events[:100],
        "source_ref": "srd-5.2.1:p24-p27:playing-the-game",
    }
    applied = runtime.apply_event_batch(instance, batch)
    if not applied.get("applied"):
        raise CombatIntentError("world-clock expiry batch was not applied")
    return {
        "ok": True, "applied": True,
        "event_batches": [batch], "applied_result": applied,
    }


__all__ = [
    "expire_world_clock",
    "field_concentration_expiry_events",
    "field_expiry_events",
    "minutes_for_effect",
    "minutes_for_narrative",
    "minutes_from_code",
    "narrative_is_permanent",
    "needs_deadline",
    "stamp_field_expiry",
]
