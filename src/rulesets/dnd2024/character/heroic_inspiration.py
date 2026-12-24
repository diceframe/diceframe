"""Shared Heroic Inspiration grant helper (SPECIES-TRAITS S2 / S2-HI).

SRD 5.2.1 p8: a character can never hold more than one instance of Heroic
Inspiration.  Every grant source (Heroic Warrior at turn start and, from S2,
Human Resourceful at the end of a Long Rest) goes through this one function
so the state shape and event shape cannot drift between callers.  When a grant
arrives for a holder and ``allow_transfer`` is requested with an eligible
target list, the overflow offers the optional ``heroic_inspiration_transfer``
pending decision described by S2-HI.  Spending and post-roll rerolls live in
``combat/heroic_windows.py``.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .species_rules import SpeciesTraitResolver

__all__ = [
    "carry_over_pending_decisions",
    "grant_heroic_inspiration",
    "grant_species_long_rest_inspiration",
    "heroic_inspiration_transfer_decision",
]


def carry_over_pending_decisions(previous_combat: Any) -> list[dict[str, Any]]:
    """Pending decisions that survive when a new combat starts.

    Only the long-rest overflow transfer is cross-combat: its holder may
    answer it after another encounter has begun.  Every other pending
    decision belongs to the encounter that opened it and is dropped.
    """

    if not isinstance(previous_combat, dict):
        return []
    return [
        deepcopy(item)
        for item in previous_combat.get("pending_decisions") or []
        if isinstance(item, dict) and item.get("kind") == "heroic_inspiration_transfer"
    ]


def heroic_inspiration_transfer_decision(
    *,
    owner_id: str,
    source: str,
    eligible_target_ids: Any = (),
    decision_token: str = "",
    assigned_to: str = "",
) -> dict[str, Any] | None:
    """Build the optional overflow-transfer decision, or ``None``.

    ``owner_id`` is the raw player uid of the holder.  Targets are raw player
    uids of other party members that currently lack Heroic Inspiration.  A
    missing owner/source or an empty target list means the overflow silently
    lapses: no decision is created.
    """

    owner = str(owner_id or "")
    source_ref = str(source or "")
    if not owner or not source_ref:
        return None
    targets: list[str] = []
    for raw in eligible_target_ids or ():
        uid = str(raw or "")
        if uid and uid != owner and uid not in targets:
            targets.append(uid)
    if not targets:
        return None
    token = str(decision_token or source_ref)
    return {
        "decision_id": f"heroic-transfer:{owner}:{token}",
        "kind": "heroic_inspiration_transfer",
        "owner_id": owner,
        "actor_id": f"player:{owner}",
        "assigned_to": str(assigned_to or owner),
        "options": [*targets, "decline"],
        "eligible_target_ids": list(targets),
        "source": source_ref,
    }


def grant_heroic_inspiration(
    character: dict[str, Any],
    *,
    source: str,
    actor_id: str = "",
    allow_transfer: bool = False,
    owner_id: str = "",
    eligible_target_ids: Any = (),
    decision_token: str = "",
    assigned_to: str = "",
) -> list[dict[str, Any]]:
    """Grant one Heroic Inspiration, or emit the overflow transfer decision.

    A grant arriving while the state is already held never stacks or overwrites
    the source.  With ``allow_transfer`` and at least one eligible target it
    emits one optional ``dnd2024.decision.pending`` event; otherwise the
    repeated grant is a silent no-op.
    """

    source_ref = str(source or "")
    if not source_ref:
        raise ValueError("heroic inspiration grant requires a source")
    current = character.get("heroic_inspiration")
    if isinstance(current, dict) and current.get("granted") is True:
        if not allow_transfer:
            return []
        owner = str(owner_id or "")
        if not owner and actor_id.startswith("player:"):
            owner = actor_id.removeprefix("player:")
        decision = heroic_inspiration_transfer_decision(
            owner_id=owner, source=source_ref,
            eligible_target_ids=eligible_target_ids,
            decision_token=decision_token, assigned_to=assigned_to,
        )
        if decision is None:
            return []
        return [{"type": "dnd2024.decision.pending", **decision}]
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
    character: dict[str, Any],
    bundle: Any,
    *,
    owner_id: str = "",
    eligible_target_ids: Any = (),
    decision_token: str = "",
    assigned_to: str = "",
) -> list[dict[str, Any]]:
    """Run ``on_long_rest`` species grants (Human Resourceful) via the helper."""

    resolver = SpeciesTraitResolver(bundle)
    events: list[dict[str, Any]] = []
    for row in resolver.triggered_effect_rows(
        character, "on_long_rest", "grant_heroic_inspiration",
    ):
        events.extend(grant_heroic_inspiration(
            character, source=str(row.get("source_ref") or ""),
            allow_transfer=bool(eligible_target_ids),
            owner_id=owner_id, eligible_target_ids=eligible_target_ids,
            decision_token=decision_token, assigned_to=assigned_to,
        ))
    return events
