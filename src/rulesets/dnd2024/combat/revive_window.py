"""Death clock and revive window helpers (leaf module).

A dead character records ``died_at`` (absolute world minute) on the ``dead``
condition itself, so revival and the condition removal share one lifetime.
A missing ``died_at`` (legacy state, hand-written fixture, module-set corpse
or a death recorded without a world clock) is *unknown*, never a free pass:
the refusal says so (``death_time_unknown``) and the GM must set how long the
corpse has been dead via ``character.death_time.set``.

Time spent under *Gentle Repose* does not count against the revive window.
Those intervals live on the ``remains`` scene object (``preserved_since`` /
``preserved_until`` / ``paused_minutes``) and are read here through
:func:`scene_objects.preserve_paused_minutes`, so the combat validation and the
field validation ask the same arithmetic instead of keeping two copies.

None of this compares a mode name: the declaration validator keys on
``max_dead_minutes`` and the callers already know they are settling a revive
spell.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .catalog_errors import CombatCatalogError
from .scene_objects import consumed_remains_ids, preserve_paused_minutes, provenance_source

#: Refusal messages shared by combat and field revival.
DEAD_TOO_LONG_ERROR = "the target has been dead too long to revive"
DEATH_TIME_UNKNOWN_ERROR = (
    "the target's death time is unknown; the GM must determine how long it "
    "has been dead"
)
#: Stable refusal codes for callers that map errors back to a code.
DEAD_TOO_LONG_CODE = "dead_too_long"
DEATH_TIME_UNKNOWN_CODE = "death_time_unknown"
REMAINS_ANIMATED_CODE = "remains_animated"
REMAINS_ANIMATED_ERROR = "this corpse has been animated into an undead creature"


def revive_remains_refusal(
    combat: Any, actor_id: str,
) -> tuple[str, str] | None:
    """Refuse revival while the character's corpse is animated as an undead."""

    if consumed_remains_ids(combat, actor_id):
        return REMAINS_ANIMATED_CODE, REMAINS_ANIMATED_ERROR
    return None


def death_condition(snapshot: Mapping[str, Any], source: str) -> dict[str, Any]:
    """The ``dead`` condition metadata to write at the moment of death.

    ``snapshot["now_minute"]`` is injected by the batch applier from the world
    clock; when it is absent (direct reducer unit calls) the condition keeps the
    legacy shape and stays untracked.
    """

    meta: dict[str, Any] = {"source": str(source)}
    now = snapshot.get("now_minute")
    if isinstance(now, int) and not isinstance(now, bool):
        meta["died_at"] = now
    return meta


def died_at_minute(dead_meta: Any) -> int | None:
    """The recorded absolute death minute, or ``None`` for an untracked death."""

    if not isinstance(dead_meta, Mapping):
        return None
    value = dead_meta.get("died_at")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def paused_minutes_for(
    combat: Any, actor_id: str, now_minute: int,
) -> int:
    """Minutes the actor's remains spent under Gentle Repose, or ``0``.

    Looks the remains up by provenance (the object may have been created by
    the death hook or authored).  If several records somehow name the same
    source the largest paused span wins -- adding them would double-count the
    same wait.
    """

    if not isinstance(combat, Mapping):
        return 0
    store = combat.get("scene_objects")
    if not isinstance(store, Mapping):
        return 0
    target = str(actor_id)
    best = 0
    for record in store.values():
        if not isinstance(record, Mapping):
            continue
        if provenance_source(record) != target:
            continue
        paused = preserve_paused_minutes(record, int(now_minute))
        if paused > best:
            best = paused
    return best


def effective_dead_minutes(
    dead_meta: Any, *, combat: Any, actor_id: str, now_minute: int,
) -> int | None:
    """``now - died_at - paused`` clamped at zero; ``None`` when untracked."""

    died_at = died_at_minute(dead_meta)
    if died_at is None:
        return None
    paused = paused_minutes_for(combat, actor_id, int(now_minute))
    return max(0, int(now_minute) - died_at - paused)


def revive_window_refusal(
    dead_meta: Any, *, combat: Any, actor_id: str, now_minute: int,
    max_dead_minutes: int,
) -> tuple[str, str] | None:
    """``(code, message)`` for a revive that cannot be settled, else ``None``.

    An untracked death is refused with ``death_time_unknown`` rather than
    allowed: the caller must stop and let the GM declare the corpse's age.
    """

    elapsed = effective_dead_minutes(
        dead_meta, combat=combat, actor_id=actor_id, now_minute=int(now_minute),
    )
    if elapsed is None:
        return DEATH_TIME_UNKNOWN_CODE, DEATH_TIME_UNKNOWN_ERROR
    if elapsed > int(max_dead_minutes):
        return DEAD_TOO_LONG_CODE, DEAD_TOO_LONG_ERROR
    return None


def revive_window_error(
    dead_meta: Any, *, combat: Any, actor_id: str, now_minute: int,
    max_dead_minutes: int,
) -> str | None:
    """The refusal message when the revive cannot be settled (see refusal)."""

    refusal = revive_window_refusal(
        dead_meta, combat=combat, actor_id=actor_id, now_minute=int(now_minute),
        max_dead_minutes=int(max_dead_minutes),
    )
    return refusal[1] if refusal is not None else None


def validate_revive_declaration(
    effect: Mapping[str, Any], spell_id: str,
) -> None:
    """Load-time check for ``max_dead_minutes`` on a revive spell."""

    if "max_dead_minutes" not in effect:
        return
    value = effect.get("max_dead_minutes")
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise CombatCatalogError(
            f"combat spell revive max_dead_minutes must be a positive integer: {spell_id}"
        )


__all__ = [
    "DEAD_TOO_LONG_CODE",
    "DEAD_TOO_LONG_ERROR",
    "DEATH_TIME_UNKNOWN_CODE",
    "DEATH_TIME_UNKNOWN_ERROR",
    "REMAINS_ANIMATED_CODE",
    "REMAINS_ANIMATED_ERROR",
    "death_condition",
    "revive_remains_refusal",
    "died_at_minute",
    "effective_dead_minutes",
    "paused_minutes_for",
    "revive_window_error",
    "revive_window_refusal",
    "validate_revive_declaration",
]
