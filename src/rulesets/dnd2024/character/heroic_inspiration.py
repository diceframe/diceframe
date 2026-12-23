"""Shared Heroic Inspiration grant helper (SPECIES-TRAITS S2).

SRD 5.2.1 p8: a character can never hold more than one instance of Heroic
Inspiration.  Every grant source (Heroic Warrior at turn start and, from S2,
Human Resourceful at the end of a Long Rest) goes through this one function
so the state shape and event shape cannot drift between callers.  Overflow
transfer and spending live in S2-HI and are not implemented here.
"""

from __future__ import annotations

from typing import Any

from .species_rules import SpeciesTraitResolver

__all__ = ["grant_heroic_inspiration", "grant_species_long_rest_inspiration"]


def grant_heroic_inspiration(
    character: dict[str, Any],
    *,
    source: str,
    actor_id: str = "",
    allow_transfer: bool = False,
) -> list[dict[str, Any]]:
    """Grant one Heroic Inspiration if *character* does not already hold it.

    A grant arriving while the state is already held is a no-op: the rule says
    only one instance at a time, so it neither stacks nor overwrites the
    original source, and no event is emitted.  ``allow_transfer`` is accepted
    for the S2-HI overflow window and ignored until that window exists.
    """

    del allow_transfer
    source_ref = str(source or "")
    if not source_ref:
        raise ValueError("heroic inspiration grant requires a source")
    current = character.get("heroic_inspiration")
    if isinstance(current, dict) and current.get("granted") is True:
        return []
    character["heroic_inspiration"] = {"granted": True, "source": source_ref}
    event: dict[str, Any] = {
        "type": "dnd2024.heroic_inspiration.changed",
        "actor_id": actor_id,
        "granted": True,
        "feature_id": source_ref,
    }
    if not actor_id:
        # Rest events are character-scoped and carry no actor id; combat
        # events always pass one so the reducer can apply them.
        event.pop("actor_id")
    return [event]


def grant_species_long_rest_inspiration(
    character: dict[str, Any], bundle: Any,
) -> list[dict[str, Any]]:
    """Run ``on_long_rest`` species grants (Human Resourceful) via the helper."""

    resolver = SpeciesTraitResolver(bundle)
    events: list[dict[str, Any]] = []
    for row in resolver.triggered_effect_rows(
        character, "on_long_rest", "grant_heroic_inspiration",
    ):
        events.extend(grant_heroic_inspiration(
            character, source=str(row.get("source_ref") or ""),
        ))
    return events
