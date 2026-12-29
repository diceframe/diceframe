"""GM ruling for a corpse with an unknown death time.

A death is normally stamped with ``died_at`` (absolute world minute) on the
``dead`` condition.  Legacy saves, hand-written fixtures, module-set corpses
and deaths recorded without a world clock carry no ``died_at``: the revive
window then answers ``death_time_unknown`` instead of guessing.  The GM (human
via the field panel, or the GM Agent via ``set_death_time``) settles it by
declaring how long the corpse has been dead; the absolute death minute is
``now - dead_minutes`` and may be negative (a death before the campaign's
first day must be representable, never clamped to zero).

This module owns the intent's shape validation, refusal codes and event
construction.  The field engine wraps it in the same pre-branch used by
``spell.adjudication.resolve``; the combat reducer writes the event onto the
dead condition.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine.modules import ruleset_runtime

from ..combat.revive_window import died_at_minute

DEATH_TIME_INTENT_TYPE = "character.death_time.set"
DEATH_TIME_EVENT = "dnd2024.character.death_time_set"
#: 1000 years: a sane ceiling that also keeps the minute arithmetic far from
#: any float/overflow issue while allowing every published pre-campaign death.
MAX_DEAD_MINUTES = 525_600_000
MAX_NOTE = 200
MAX_INTENT_ID = 120

_ALLOWED_FIELDS = frozenset({
    "type", "intent_id", "expected_version", "submitted_by", "target_id",
    "dead_minutes", "note",
})


class DeathTimeRefusal(Exception):
    """A stable-code refusal for a death-time intent."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _invalid(message: str) -> DeathTimeRefusal:
    return DeathTimeRefusal("death_time_invalid", message)


def _canonical_of(instance: Any, uid: str) -> dict[str, Any] | None:
    sheet = instance.get_character_sheet(uid)
    if not isinstance(sheet, Mapping):
        return None
    nested = sheet.get("ruleset_character")
    if isinstance(nested, Mapping):
        return dict(nested)
    return dict(sheet)


def validate_death_time_intent(
    instance: Any, intent: Any, *, state: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate one GM death-time intent and return its normalized action."""

    if not isinstance(intent, Mapping):
        raise _invalid("intent must be an object")
    if str(intent.get("type") or "") != DEATH_TIME_INTENT_TYPE:
        raise _invalid("intent type must be character.death_time.set")
    # GM 鉴权先于形状校验：非 GM 探测别人的提交格式只会拿到 gm_only。
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if not gm_uid or str(intent.get("submitted_by") or "") != gm_uid:
        raise DeathTimeRefusal(
            "death_time_gm_only", "only the GM can determine a corpse's death time",
        )
    extra = sorted(str(key) for key in intent if key not in _ALLOWED_FIELDS)
    if extra:
        raise _invalid(f"unknown fields: {', '.join(extra)}")
    intent_id = str(intent.get("intent_id") or "").strip()
    if not intent_id or len(intent_id) > MAX_INTENT_ID:
        raise _invalid(
            "intent_id is required and must be at most 120 characters",
        )
    expected = intent.get("expected_version")
    if isinstance(expected, bool) or not isinstance(expected, int):
        raise _invalid("expected_version must be an integer")
    current_state = state if state is not None else ruleset_runtime.read_state(instance)
    current = int((current_state or {}).get("version", 0) or 0)
    if expected != current:
        raise _invalid(
            f"state version conflict: expected {expected}, current {current}",
        )
    target_id = intent.get("target_id")
    if not isinstance(target_id, str) or not target_id.startswith("player:"):
        raise _invalid("target_id must be a dead player character")
    uid = target_id.removeprefix("player:")
    if not uid or uid not in (getattr(instance, "players", None) or {}):
        raise _invalid("target_id must be a dead player character")
    dead_minutes = intent.get("dead_minutes")
    if (
        isinstance(dead_minutes, bool) or not isinstance(dead_minutes, int)
        or not 0 <= dead_minutes <= MAX_DEAD_MINUTES
    ):
        raise _invalid(
            f"dead_minutes must be an integer between 0 and {MAX_DEAD_MINUTES}",
        )
    note = intent.get("note")
    if note is not None:
        if not isinstance(note, str) or not note.strip() or len(note.strip()) > MAX_NOTE:
            raise _invalid("note must be 1 to 200 characters")
        note = note.strip()
    canonical = _canonical_of(instance, uid) or {}
    conditions = canonical.get("conditions")
    dead = conditions.get("dead") if isinstance(conditions, Mapping) else None
    if not isinstance(dead, Mapping):
        raise _invalid("target_id must be a dead player character")
    if died_at_minute(dead) is not None:
        raise DeathTimeRefusal(
            "death_time_known",
            "the target's death time is already recorded and cannot be overwritten",
        )
    action: dict[str, Any] = {
        "type": DEATH_TIME_INTENT_TYPE,
        "intent_id": intent_id,
        "expected_version": expected,
        "submitted_by": str(intent.get("submitted_by") or ""),
        "target_id": target_id,
        "dead_minutes": dead_minutes,
    }
    if note is not None:
        action["note"] = note
    return action


def validate_death_time_resolve(
    instance: Any, state: Mapping[str, Any] | None, intent: Any,
) -> dict[str, Any]:
    """The resolve-time entry point (same validation as validate_intent)."""

    return validate_death_time_intent(instance, intent, state=state)


def death_time_events(
    instance: Any, intent: Mapping[str, Any], *, now_minute: int,
) -> list[dict[str, Any]]:
    """The single ``dnd2024.character.death_time_set`` event for the ruling."""

    action = validate_death_time_intent(instance, intent)
    died_at = int(now_minute) - int(action["dead_minutes"])
    event: dict[str, Any] = {
        "type": DEATH_TIME_EVENT,
        "target_id": str(action["target_id"]),
        "died_at": died_at,
        "dead_minutes": int(action["dead_minutes"]),
    }
    if action.get("note"):
        event["note"] = str(action["note"])
    return [event]


__all__ = [
    "DEATH_TIME_EVENT",
    "DEATH_TIME_INTENT_TYPE",
    "MAX_DEAD_MINUTES",
    "DeathTimeRefusal",
    "death_time_events",
    "validate_death_time_intent",
    "validate_death_time_resolve",
]
