"""Cross-channel authorization projections, memory/translation filtering, and bounded Keeper repair.

Enforces the privacy boundary specified in 03-Architecture.md:
- Never ship full secret sets to clients for client-side hiding.
- AI companions, NPCs, players, spectators, memory recall, and translation all
  consume the exact same server-side authorization projection.
- Seat handover keeps character discoveries with the character while keeping
  operator private notes strictly bound to the original operator.
- Keeper candidate grant proposals are validated per-item with bounded retries
  so valid discoveries stay intact while unauthorized proposals are rejected
  without echoing hidden content.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from typing import Any, Iterable, Mapping

from src.engine.modules import checks, investigation


def build_authorized_prompt_facts(
    instance: Any,
    viewer_uid: str,
    *,
    role: str = "player",
) -> dict[str, Any]:
    """Build the minimal authorized fact bundle for narration, companion AI, or spectator."""
    if role == "spectator":
        projection = investigation.project_for_viewer(
            instance, "", viewer_is_gm=False, include_notes=False,
        )
    elif role == "gm":
        projection = investigation.project_for_viewer(
            instance, viewer_uid, viewer_is_gm=True, include_notes=False,
        )
    else:
        # Both "player" and "companion" (AI teammate) see strictly their own character's grants.
        projection = investigation.project_for_viewer(
            instance, viewer_uid, viewer_is_gm=False, include_notes=False,
        )

    facts: list[dict[str, Any]] = []
    for item in projection.get("items") or ():
        for facet in item.get("facets") or ():
            facts.append({
                "item_id": item["item_id"],
                "title": item["title"],
                "facet_id": facet["facet_id"],
                "version": facet["version"],
                "label": facet["label"],
                "text": facet["text"],
                "source_round": facet["source_round"],
            })
    return {
        "role": role,
        "viewer_uid": "" if role == "spectator" else viewer_uid,
        "character_id": projection.get("character_id") or "",
        "branch_epoch": projection.get("branch_epoch", 0),
        "facts": facts,
    }


def filter_memory_recall_for_viewer(
    instance: Any,
    memory_items: Iterable[Mapping[str, Any]],
    viewer_uid: str,
    *,
    viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Re-verify authorization and active branch_epoch on every recalled memory item."""
    live_epoch = checks.branch_epoch(instance)
    projection = investigation.project_for_viewer(
        instance, viewer_uid, viewer_is_gm=viewer_is_gm, include_notes=False,
    )
    allowed_pairs: set[tuple[str, str]] = set()
    allowed_items: set[str] = set()
    for item in projection.get("items") or ():
        iid = str(item.get("item_id") or "")
        allowed_items.add(iid)
        for facet in item.get("facets") or ():
            allowed_pairs.add((iid, str(facet.get("facet_id") or "")))

    filtered: list[dict[str, Any]] = []
    for entry in memory_items:
        if not isinstance(entry, Mapping):
            continue
        # Reject any memory produced on a discarded/rewound branch.
        entry_epoch = entry.get("branch_epoch")
        if entry_epoch is not None and int(entry_epoch) != live_epoch:
            continue
        item_id = str(entry.get("evidence_item_id") or "").strip()
        facet_id = str(entry.get("evidence_facet_id") or "").strip()
        if item_id:
            if facet_id:
                if (item_id, facet_id) not in allowed_pairs:
                    continue
            elif item_id not in allowed_items:
                continue
        filtered.append(deepcopy(dict(entry)))
    return filtered


def prepare_translation_payload(
    instance: Any,
    viewer_uid: str,
    *,
    target_locale: str,
    viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """Trim authorized evidence BEFORE translation and bind an audience-scoped cache key."""
    projection = investigation.project_for_viewer(
        instance, viewer_uid, viewer_is_gm=viewer_is_gm, include_notes=False,
    )
    entries: list[dict[str, Any]] = []
    grant_ids: list[str] = []
    for item in projection.get("items") or ():
        for facet in item.get("facets") or ():
            grant_ids.append(str(facet.get("grant_id") or ""))
            entries.append({
                "item_id": item["item_id"],
                "facet_id": facet["facet_id"],
                "version": facet["version"],
                "title": item["title"],
                "label": facet["label"],
                "text": facet["text"],
            })
    scope = "gm" if viewer_is_gm else (projection.get("character_id") or "public")
    digest = hashlib.sha256(
        json.dumps(sorted(grant_ids), separators=(",", ":")).encode("utf-8")
    ).hexdigest()[:12]
    cache_key = (
        f"inv_tr:{getattr(instance, 'run_id', '')}:{projection['branch_epoch']}:"
        f"{scope}:{target_locale}:{digest}"
    )
    return {
        "cache_key": cache_key,
        "target_locale": str(target_locale or "en"),
        "audience_scope": scope,
        "branch_epoch": projection["branch_epoch"],
        "entries": entries,
    }


def rebind_seat_operator(
    instance: Any,
    *,
    old_uid: str,
    new_uid: str,
) -> dict[str, Any]:
    """Transfer a character seat from old_uid to new_uid without leaking old operator notes.

    - Character discoveries (keyed by ``character_id``) remain accessible to ``new_uid``.
    - Operator private notes & hypotheses remain strictly bound to ``old_uid`` and
      are never copied or exposed to ``new_uid``.
    """
    players = getattr(instance, "players", {})
    if old_uid not in players:
        raise ValueError(f"seat {old_uid!r} not found")
    if not new_uid or new_uid == old_uid or new_uid in players:
        raise ValueError("invalid replacement operator uid")
    seat = players.pop(old_uid)
    seat["user_id"] = new_uid
    players[new_uid] = seat
    # Keep character_id stable so character discoveries transfer cleanly.
    sheet = seat.get("character_sheet")
    if not isinstance(sheet, dict):
        sheet = {}
        seat["character_sheet"] = sheet
    cid = str(sheet.get("character_id") or "").strip()
    if not cid:
        sheet["character_id"] = old_uid
        cid = old_uid
    return {"ok": True, "old_uid": old_uid, "new_uid": new_uid, "character_id": cid}


def validate_keeper_candidate_grants(
    instance: Any,
    proposals: Iterable[Mapping[str, Any]],
    *,
    resolutions_by_check_id: Mapping[str, Mapping[str, Any]] | None = None,
    current_minute: int | None = None,
    attempt: int = 0,
    max_retries: int = 2,
) -> dict[str, Any]:
    """Validate and apply Keeper candidate grant proposals with partial survival & bounded retry.

    - Valid grants are committed immediately and preserved even when sibling proposals fail.
    - Rejected items return safe diagnostic codes only (never echoing secret text).
    - ``retry_allowed`` becomes False once ``attempt >= max_retries`` to prevent retry loops.
    """
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    res_map = resolutions_by_check_id or {}

    for idx, prop in enumerate(proposals):
        if not isinstance(prop, Mapping):
            rejected.append({"index": idx, "reason": "invalid_proposal"})
            continue
        check_id = str(prop.get("check_id") or "").strip()
        # Only the host owns finalized results. A proposal may name a check,
        # never supply the outcome or reuse a mismatched lookup.
        ref = res_map.get(check_id) if check_id else None
        if not isinstance(ref, Mapping) or ref.get("check_id") != check_id:
            ref = None
        outcome = investigation.grant_evidence_facet(
            instance,
            item_id=str(prop.get("item_id") or ""),
            facet_id=str(prop.get("facet_id") or ""),
            recipient_uid=str(prop.get("recipient_uid") or ""),
            source_action_id=str(prop.get("source_action_id") or ""),
            action_tag=str(prop.get("action_tag") or ""),
            resolution_ref=ref if isinstance(ref, Mapping) else None,
            current_minute=current_minute,
            source_location=str(prop.get("source_location") or ""),
        )
        if outcome.get("ok"):
            accepted.append({
                "index": idx,
                "item_id": str(prop.get("item_id") or ""),
                "facet_id": str(prop.get("facet_id") or ""),
                "grant_id": outcome["grant"]["grant_id"],
                "already_granted": bool(outcome.get("already_granted")),
            })
        else:
            rejected.append({
                "index": idx,
                "item_id": str(prop.get("item_id") or ""),
                "facet_id": str(prop.get("facet_id") or ""),
                "reason": str(outcome.get("reason") or "rejected"),
            })

    retry_allowed = bool(rejected) and int(attempt) < int(max_retries)
    return {
        "ok": not rejected,
        "accepted": accepted,
        "rejected": rejected,
        "attempt": int(attempt),
        "max_retries": int(max_retries),
        "retry_allowed": retry_allowed,
    }


__all__ = [
    "build_authorized_prompt_facts",
    "filter_memory_recall_for_viewer",
    "prepare_translation_payload",
    "rebind_seat_operator",
    "validate_keeper_candidate_grants",
    "seat_context",
]


def seat_context(instance: Any, uid: str) -> list[str]:
    """Private player/companion context. Never include the operator's notes or the GM catalogue."""
    from src.engine.modules import party_splits, perception

    if uid not in instance.players or not isinstance(getattr(instance, "modules", None), dict):
        return []
    facts = build_authorized_prompt_facts(instance, uid, role="companion")["facts"]
    lines = [f"{f['title']} · {f['label']}: {f['text'][:600]}" for f in facts[-12:]]
    view = perception.project_for_viewer(instance, uid)
    lines.extend((ov.get("reality_anchor") if view["readable_mode"] else "")
                 or ov["distorted_text"] for ov in view["overlays"][-3:])
    split = party_splits.project_for_viewer(instance, uid)
    lines.extend(group["location"] for group in split["groups"].values())
    lines.extend(m["text"] for m in split["messages"][-4:] if m.get("delivered"))
    return lines
