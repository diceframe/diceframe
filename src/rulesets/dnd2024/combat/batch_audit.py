"""Audit events and retry handling for completed combat batches."""

from __future__ import annotations

from typing import Any

from ..character.attunement import attuned_targets
from ..character.pact_weapon import pact_weapon_ref
from .primitives import player_actor


def death_attunement_events(
    before_characters: dict[str, dict[str, Any]],
    after_characters: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], set[str]]:
    """Unbinding audit events and the characters that just died."""

    events: list[dict[str, Any]] = []
    dead_uids: set[str] = set()
    for uid, canonical in after_characters.items():
        previous = before_characters.get(uid) or {}
        newly_dead = (
            "dead" in (canonical.get("conditions") or {})
            and "dead" not in (previous.get("conditions") or {})
        )
        if not newly_dead:
            continue
        dead_uids.add(uid)
        lost = sorted(attuned_targets(previous) - attuned_targets(canonical))
        events.extend(
            {"type": "unattune_item", "item_ref": ref.split("@", 1)[0],
             "instance_id": ref.split("@", 1)[1] if "@" in ref else "",
             "reason": "death"}
            for ref in lost
        )
        # 契约刃同样在死亡时结束。reducer 已经把状态清掉了，这条只是补进
        # ledger：没有它，日志里查不到"为什么这一击不再用魅力"。
        if pact_weapon_ref(previous) and not pact_weapon_ref(canonical):
            events.append({
                "type": "dnd2024.pact_weapon.ended",
                "actor_id": player_actor(uid),
                "reason": "death",
            })
    return events, dead_uids


def retry_with_recorded_derived_events(
    batch: dict[str, Any], ledger: list[dict[str, Any]],
) -> dict[str, Any]:
    """Restore reducer-derived events on a retry of the resolved batch.

    apply_batch appends derived events (scene objects, death cleanups) after
    the resolved batch and records the boundary in ``derived_events_from``.
    Only a retry that reproduces the whole submitted prefix may be padded back
    to the ledger entry; a truncated ordinary batch must still hit the normal
    event-content conflict check.
    """

    incoming = batch.get("events")
    batch_id = str(batch.get("batch_id") or "")
    if not isinstance(incoming, list) or not batch_id:
        return batch
    for entry in ledger:
        if not isinstance(entry, dict) or str(entry.get("batch_id") or "") != batch_id:
            continue
        recorded = entry.get("events")
        boundary = entry.get("derived_events_from")
        if (
            isinstance(recorded, list)
            and isinstance(boundary, int)
            and not isinstance(boundary, bool)
            and 0 < boundary <= len(recorded)
            and len(recorded) > boundary
            and incoming == recorded[:boundary]
        ):
            return {**batch, "events": recorded}
        return batch
    return batch
