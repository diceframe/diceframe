"""Death clock and revive window helpers (leaf module).

A dead character records ``died_at`` (absolute world minute) on the ``dead``
condition itself, so revival and the condition removal share one lifetime.
Legacy states and hand-written fixtures that carry no ``died_at`` are
"untracked": the window is not enforced for them, matching how every other
world-clock term treats an absent clock as 0.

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
from .scene_objects import preserve_paused_minutes, provenance_source

#: The one refusal shared by combat and field revival once the clock runs out.
DEAD_TOO_LONG_ERROR = "the target has been dead too long to revive"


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


def revive_window_error(
    dead_meta: Any, *, combat: Any, actor_id: str, now_minute: int,
    max_dead_minutes: int,
) -> str | None:
    """The refusal when the effective dead span exceeded the spell's window."""

    elapsed = effective_dead_minutes(
        dead_meta, combat=combat, actor_id=actor_id, now_minute=int(now_minute),
    )
    if elapsed is not None and elapsed > int(max_dead_minutes):
        return DEAD_TOO_LONG_ERROR
    return None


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
    "DEAD_TOO_LONG_ERROR",
    "death_condition",
    "died_at_minute",
    "effective_dead_minutes",
    "paused_minutes_for",
    "revive_window_error",
    "validate_revive_declaration",
]
