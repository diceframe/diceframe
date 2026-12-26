"""GM-admitted casting of a spell the ruleset has no declaration for.

OPEN-S1 declarations (``spell_effects`` or ``spell_adjudication``) are the
normal paths.  When neither exists, a GM may still admit one out-of-combat
cast with ``gm_override: true`` and a reason; the cast pays its cost and
leaves an audit event, never scene facts or long effects.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from ..combat.primitives import CombatIntentError
from ..spells.casting import spell_caster, spell_cost_events
from ..spells.feat_spells import concentration_holder
from .expiry import minutes_for_narrative, narrative_is_permanent

OVERRIDE_EVENT = "dnd2024.spell.override"
MAX_REASON = 200


class OverrideRefusal(Exception):
    """A stable-code refusal for a GM override cast."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def override_requested(intent: Mapping[str, Any]) -> bool:
    """Whether the intent asks for an override; a non-boolean flag is refused."""

    raw = intent.get("gm_override")
    if raw is None:
        return False
    if not isinstance(raw, bool):
        raise OverrideRefusal("override_invalid", "gm_override must be a boolean")
    return raw


def validate_override_cast(
    instance: Any, intent: Mapping[str, Any], *, spell_ref: str,
    effect: Any, entry: Any,
) -> str:
    """Validate the GM override gate and return the trimmed reason."""

    submitted_by = str(intent.get("submitted_by") or "")
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if not gm_uid or submitted_by != gm_uid:
        raise OverrideRefusal(
            "only_gm_can_override", "only the GM can allow an undeclared spell"
        )
    if effect is not None or entry is not None:
        raise OverrideRefusal(
            "spell_already_declared",
            f"{spell_ref} already has a settled or adjudication declaration",
        )
    raw_reason = intent.get("reason")
    if not isinstance(raw_reason, str):
        raise OverrideRefusal(
            "override_reason_required", "reason must be a non-empty string"
        )
    reason = raw_reason.strip()
    if not reason or len(reason) > MAX_REASON:
        raise OverrideRefusal(
            "override_reason_required", "reason must be 1 to 200 characters"
        )
    return reason


def override_cast_events(
    engine: Any, instance: Any, combat: Mapping[str, Any], intent: Mapping[str, Any],
    *, spell_ref: str, spell: Mapping[str, Any], slot_level: int,
    target_ids: list[str], clock_offset_minutes: int, actor_id: str,
    reason: str,
) -> list[dict[str, Any]]:
    """Settle one GM override cast: cost, concentration, cast, audit event."""

    actor_view = engine._actor_view(instance, combat, actor_id)
    now_minute = int(engine._logical_minutes(instance))
    ritual = bool(intent.get("ritual"))
    events: list[dict[str, Any]] = []
    # Same end-triggered spells as any other spell cast.
    events.extend(engine._spell_end_trigger_events(actor_view, "spell_cast"))
    ended_owners = {
        str(event.get("actor_id") or "")
        for event in events
        if event.get("type") == "dnd2024.concentration.ended"
    }
    if not ritual:
        caster = spell_caster(actor_view, spell_ref)
        events.extend(spell_cost_events(caster, spell, int(slot_level)))
    if bool(spell.get("concentration")):
        canonical = deepcopy(engine._canonical_for_actor(instance, actor_id))
        if (
            concentration_holder(canonical).get("concentration")
            and actor_id not in ended_owners
        ):
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                "reason": "new_concentration_spell",
            })
        started: dict[str, Any] = {
            "type": "dnd2024.concentration.started", "actor_id": actor_id,
            "spell_ref": spell_ref, "target_ids": list(target_ids),
        }
        minutes = minutes_for_narrative(dict(spell))
        if minutes is None:
            if not narrative_is_permanent(dict(spell)):
                raise CombatIntentError("concentration has no world-clock duration")
        else:
            started["expires_at_minute"] = (
                now_minute + int(clock_offset_minutes) + int(minutes)
            )
        events.append(started)
    cast_event: dict[str, Any] = {
        "type": "dnd2024.spell.cast", "actor_id": actor_id,
        "spell_ref": spell_ref, "slot_level": int(slot_level),
        "target_ids": list(target_ids), "context": "field",
    }
    if ritual:
        cast_event["ritual"] = True
    events.append(cast_event)
    audit_event: dict[str, Any] = {
        "type": OVERRIDE_EVENT, "actor_id": actor_id, "spell_ref": spell_ref,
        "slot_level": int(slot_level), "target_ids": list(target_ids),
        "reason": reason, "context": "field",
    }
    if ritual:
        audit_event["ritual"] = True
    events.append(audit_event)
    return events


__all__ = [
    "MAX_REASON",
    "OVERRIDE_EVENT",
    "OverrideRefusal",
    "override_cast_events",
    "override_requested",
    "validate_override_cast",
]
