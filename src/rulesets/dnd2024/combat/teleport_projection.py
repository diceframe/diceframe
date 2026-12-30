"""What the spell card needs to know about a teleport.

S0-MV S3-FE: a teleport declaration may carry companions and a failed-arrival
rule.  The card has to show both declarations and the creatures that may ride
along, so this module projects them onto the already-built availability rows.

It is a pure projection: it reads the declarations from ``spell_effects`` and
mutates the rows it was handed, never the combat state.  Companion candidates
call the same ``teleport.check_passenger`` / ``teleport.require_proximity``
predicates as validation, so the offered list and the accepted list cannot
drift apart.

This is a leaf module (teleport, primitives): it never imports the combat
package root, the action adapter, or view/availability.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from .primitives import CombatIntentError
from .spatial_walls import SpatialError
from .teleport import check_passenger, require_proximity


def companion_candidates(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any],
    effect: Mapping[str, Any],
    *,
    roster: list[str],
    view_of: Callable[[str], Mapping[str, Any]],
) -> list[str]:
    """The roster ids that pass the same checks a real passenger must pass."""

    companions = effect.get("companions")
    if not isinstance(companions, Mapping):
        return []
    actor_id = str(actor.get("actor_id") or "")
    candidates: list[str] = []
    seen: set[str] = set()
    for raw in roster:
        candidate_id = str(raw or "")
        if not candidate_id or candidate_id == actor_id or candidate_id in seen:
            continue
        seen.add(candidate_id)
        view = view_of(candidate_id)
        try:
            check_passenger(actor, actor_id, candidate_id, view)
            require_proximity(combat, actor_id, candidate_id, companions)
        except (CombatIntentError, SpatialError):
            # A broken grid position cannot prove proximity: fail closed to
            # "not offered" instead of failing the whole availability response.
            continue
        candidates.append(candidate_id)
    return sorted(candidates)


def attach_teleport_rows(
    combat: Mapping[str, Any],
    actor: Mapping[str, Any],
    actions: list[dict[str, Any]],
    spell_effects: Mapping[str, Any],
    *,
    roster: list[str],
    view_of: Callable[[str], Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Attach ``companions`` / ``failed_arrival`` / ``teleport_companions``.

    Rows are selected by what the effect declares, not by the mode name: a
    teleport without companions (``misty_step``) gets none of the three keys.
    The action rows belong to this availability response, so they are mutated
    in place and returned.
    """

    for entry in actions:
        if not isinstance(entry, dict) or str(entry.get("type") or "") != "cast_spell":
            continue
        for row in entry.get("spells") or []:
            if not isinstance(row, dict):
                continue
            ref = str(row.get("spell_ref") or "").removeprefix("spell:")
            effect = spell_effects.get(ref)
            if not isinstance(effect, Mapping):
                continue
            companions = effect.get("companions")
            if isinstance(companions, Mapping):
                row["companions"] = dict(companions)
                row["teleport_companions"] = companion_candidates(
                    combat, actor, effect, roster=roster, view_of=view_of,
                )
            failed = effect.get("failed_arrival")
            if isinstance(failed, Mapping):
                row["failed_arrival"] = dict(failed)
    return actions


def prepare_teleport_entry(
    entry: dict[str, Any], declaration: Mapping[str, Any],
    combat: Mapping[str, Any], actor: Mapping[str, Any],
    *, roster: list[str], view_of: Any,
) -> None:
    """Attach stat-block teleport distance and willing-ally target projection."""

    entry["targets"] = []
    entry["distance_ft"] = int((declaration.get("distance") or {}).get("feet") or 0)
    if declaration.get("willing_ally_within_ft") is not None:
        within = int(declaration["willing_ally_within_ft"])
        entry["willing_ally_within_ft"] = within
        entry["targets"] = companion_candidates(
            combat, actor, {"companions": {"within_ft": within}},
            roster=roster, view_of=view_of,
        )
