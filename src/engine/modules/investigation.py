"""Rule-neutral investigation evidence, personal knowledge, and sharing module.

Owns persisted evidence definitions, character-scoped facet grants, versioned
snapshots, operator-scoped private notes, hypotheses, and single-fire timed
investigation events.  Never imports any specific ruleset runtime (e.g. coc7 or
dnd2024); check verification is performed solely through the rule-neutral
``src.engine.check_resolution`` contract.
"""
from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from src.engine import module_hooks
from src.engine.check_resolution import (
    resolution_meets_requirement,
    validate_resolution_for_instance,
)
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    read_module_state,
    register_module_state,
)
from src.engine.modules import checks, progression_state

MODULE_NAME = "investigation"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "catalog": {},
        "grants": [],
        "consumed_resolutions": {},
        "notes": {},
        "hypotheses": {},
        "triggered_events": {},
        "_before_round": None,
        "_round_snapshots": {},
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if raw.get("schema_version") != SCHEMA_VERSION:
        return raw
    for key in ("catalog", "consumed_resolutions", "notes", "hypotheses", "triggered_events", "_round_snapshots"):
        if not isinstance(raw.get(key), dict):
            raw[key] = {}
    if not isinstance(raw.get("grants"), list):
        raw["grants"] = []
    if raw.get("_before_round") is not None and not isinstance(raw.get("_before_round"), dict):
        raw["_before_round"] = None
    return raw


def require_writable(instance: Any) -> None:
    """Read-only transaction preflight; never repair or materialize unsupported versions."""
    modules = getattr(instance, "modules", None)
    if not isinstance(modules, dict):
        raise ModuleStateError("instance has no module state container")
    slot = modules.get(MODULE_NAME)
    if not isinstance(slot, dict):
        return
    if slot.get("schema_version") != SCHEMA_VERSION:
        raise ModuleStateError(f"unsupported investigation module schema: {slot.get('schema_version')!r}")


def _character_id_for_uid(instance: Any, uid: str) -> str:
    player = getattr(instance, "players", {}).get(uid)
    if isinstance(player, Mapping):
        sheet = player.get("character_sheet")
        if isinstance(sheet, Mapping):
            cid = str(sheet.get("character_id") or "").strip()
            if cid:
                return cid
    return uid


def _snapshot_authoritative_slice(slot: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "grants": deepcopy(slot.get("grants") or []),
        "consumed_resolutions": deepcopy(slot.get("consumed_resolutions") or {}),
        "triggered_events": deepcopy(slot.get("triggered_events") or {}),
    }


def _restore_authoritative_slice(slot: dict[str, Any], snap: Mapping[str, Any]) -> None:
    slot["grants"] = deepcopy(snap.get("grants") or [])
    slot["consumed_resolutions"] = deepcopy(snap.get("consumed_resolutions") or {})
    slot["triggered_events"] = deepcopy(snap.get("triggered_events") or {})


def register_catalog(instance: Any, catalog: Mapping[str, Any]) -> None:
    """Install or update declarative evidence definitions for this run."""
    require_writable(instance)
    if not isinstance(catalog, Mapping):
        raise ValueError("investigation catalog must be a mapping")
    slot = get_module_state(instance, MODULE_NAME)
    normalized: dict[str, dict[str, Any]] = {}
    for raw_id, raw_item in catalog.items():
        if not isinstance(raw_item, Mapping):
            continue
        item_id = str(raw_item.get("item_id") or raw_id).strip()
        if not item_id:
            continue
        facets_raw = raw_item.get("facets") if isinstance(raw_item.get("facets"), Mapping) else {}
        facets: dict[str, dict[str, Any]] = {}
        for f_key, f_val in facets_raw.items():
            if not isinstance(f_val, Mapping):
                continue
            fid = str(f_val.get("facet_id") or f_key).strip()
            if not fid:
                continue
            entry = deepcopy(dict(f_val))
            entry["facet_id"] = fid
            entry["version"] = int(entry.get("version") or 1)
            facets[fid] = entry
        item = deepcopy(dict(raw_item))
        item["item_id"] = item_id
        item["facets"] = facets
        normalized[item_id] = item
    slot["catalog"] = normalized


def _stable_grant_id(
    *,
    run_id: str,
    branch_epoch: int,
    item_id: str,
    facet_id: str,
    recipient_character_id: str,
    delivery_kind: str,
    delivery_key: str,
) -> str:
    payload = json.dumps(
        {
            "run_id": run_id,
            "branch_epoch": branch_epoch,
            "item_id": item_id,
            "facet_id": facet_id,
            "recipient_character_id": recipient_character_id,
            "delivery_kind": delivery_kind,
            "delivery_key": delivery_key,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return f"invg:{hashlib.sha256(payload.encode('utf-8')).hexdigest()[:16]}"


def _character_has_facet(slot: Mapping[str, Any], character_id: str, item_id: str, facet_id: str) -> bool:
    for g in slot.get("grants") or ():
        if not isinstance(g, Mapping):
            continue
        if g.get("item_id") != item_id or g.get("facet_id") != facet_id:
            continue
        if g.get("visibility") == "public" or g.get("recipient_character_id") == character_id:
            return True
    return False


def _find_existing_grant(
    slot: Mapping[str, Any],
    *,
    item_id: str,
    facet_id: str,
    recipient_character_id: str,
    visibility: str,
) -> dict[str, Any] | None:
    for g in slot.get("grants") or ():
        if not isinstance(g, Mapping):
            continue
        if g.get("item_id") != item_id or g.get("facet_id") != facet_id:
            continue
        if visibility == "public" and g.get("visibility") == "public":
            return deepcopy(dict(g))
        if g.get("recipient_character_id") == recipient_character_id:
            return deepcopy(dict(g))
    return None


def _reject(reason: str) -> dict[str, Any]:
    """Return a fail-closed rejection without ever echoing hidden secret text."""
    return {"ok": False, "granted": False, "reason": reason}


def grant_evidence_facet(
    instance: Any,
    *,
    item_id: str,
    facet_id: str,
    recipient_uid: str,
    source_action_id: str = "",
    action_tag: str = "",
    resolution_ref: Mapping[str, Any] | None = None,
    current_minute: int | None = None,
    source_location: str = "",
) -> dict[str, Any]:
    """Authorize and persist one evidence facet grant for a recipient character.

    Fail-closed rules:
    - Unknown item/facet -> rejected without leaking catalog details.
    - Closed time window (``blocked_after_minute``) -> ``window_expired``.
    - Required action mismatch -> ``action_mismatch``.
    - Missing prerequisite facets on this recipient -> ``missing_prerequisite``.
    - Required check missing, unfinalized, failed, wrong actor/branch, or
      already consumed for another target -> rejected cleanly.
    """
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    item = slot["catalog"].get(item_id)
    if not isinstance(item, Mapping):
        return _reject("unknown_evidence_item")
    facet = (item.get("facets") or {}).get(facet_id)
    if not isinstance(facet, Mapping):
        return _reject("unknown_evidence_facet")

    visibility = str(item.get("visibility") or "recipient_only")
    if visibility != "public" and recipient_uid not in getattr(instance, "players", {}):
        return _reject("unknown_recipient")
    character_id = "*" if visibility == "public" else _character_id_for_uid(instance, recipient_uid)

    blocked_after = facet.get("blocked_after_minute")
    if blocked_after is not None and current_minute is not None and int(current_minute) >= int(blocked_after):
        return _reject("window_expired")

    if bool(facet.get("requires_action")):
        required_tag = str(facet.get("required_action_tag") or "").strip()
        provided_tag = str(action_tag or "").strip()
        if required_tag and provided_tag != required_tag:
            return _reject("action_mismatch")
        if not required_tag and not provided_tag and not str(source_action_id or "").strip():
            return _reject("action_required")

    for prereq in facet.get("prerequisite_facets") or ():
        if ":" not in str(prereq):
            continue
        p_item, p_facet = str(prereq).split(":", 1)
        if not _character_has_facet(slot, character_id, p_item, p_facet):
            return _reject("missing_prerequisite")

    existing = _find_existing_grant(
        slot,
        item_id=item_id,
        facet_id=facet_id,
        recipient_character_id=character_id,
        visibility=visibility,
    )

    resolution_id = ""
    if bool(facet.get("requires_check")):
        if resolution_ref is None:
            return _reject("check_required")
        target_key = f"{item_id}:{facet_id}"
        ok_ref, ref_reason = validate_resolution_for_instance(
            instance,
            resolution_ref,
            expected_actor_uid=recipient_uid,
            expected_character_id=character_id if visibility != "public" else "",
        )
        if not ok_ref:
            return _reject(ref_reason)
        if resolution_ref.get("target_ref") and str(resolution_ref["target_ref"]) != target_key:
            return _reject("target_mismatch")
        ok_req, req_reason = resolution_meets_requirement(
            resolution_ref,
            required_skill=str(facet.get("required_skill") or ""),
            required_difficulty=str(facet.get("required_difficulty") or ""),
            required_verdict_rank=int(facet.get("required_verdict_rank") or 1),
        )
        if not ok_req:
            return _reject(req_reason)
        resolution_id = str(resolution_ref["resolution_id"])
        consumed_grant = slot["consumed_resolutions"].get(resolution_id)
        if consumed_grant:
            if existing and existing.get("grant_id") == consumed_grant:
                return {"ok": True, "granted": True, "already_granted": True, "grant": existing}
            return _reject("resolution_already_consumed")

    if existing is not None:
        return {"ok": True, "granted": True, "already_granted": True, "grant": existing}

    epoch = checks.branch_epoch(instance)
    current_round = progression_state.round_value(instance)
    grant_id = _stable_grant_id(
        run_id=str(getattr(instance, "run_id", "") or ""),
        branch_epoch=epoch,
        item_id=item_id,
        facet_id=facet_id,
        recipient_character_id=character_id,
        delivery_kind="discovery",
        delivery_key=resolution_id or source_action_id or f"r{current_round}",
    )
    grant = {
        "grant_id": grant_id,
        "item_id": item_id,
        "facet_id": facet_id,
        "version": int(facet.get("version") or 1),
        "visibility": visibility,
        "recipient_character_id": character_id,
        "recipient_uid": "" if visibility == "public" else recipient_uid,
        "source_round": current_round,
        "branch_epoch": epoch,
        "source_action_id": str(source_action_id or ""),
        "source_location": str(source_location or item.get("source_location") or ""),
        "resolution_id": resolution_id,
        "acquisition_mode": "discovery",
        "delivered_from_grant_id": "",
        "delivered_by_uid": "",
        "snapshot_title": str(item.get("title") or item_id),
        "snapshot_label": str(facet.get("label") or facet_id),
        "snapshot_text": str(facet.get("text") or ""),
        "delivered_at": datetime.now(timezone.utc).isoformat(),
    }
    slot["grants"].append(grant)
    if resolution_id:
        slot["consumed_resolutions"][resolution_id] = grant_id
    return {"ok": True, "granted": True, "already_granted": False, "grant": deepcopy(grant)}


def _authorized_grants_for_character(slot: Mapping[str, Any], character_id: str) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for g in slot.get("grants") or ():
        if not isinstance(g, Mapping):
            continue
        if g.get("visibility") == "public" or g.get("recipient_character_id") == character_id:
            out.append(dict(g))
    return out


def project_share_preview(
    instance: Any,
    *,
    sender_uid: str,
    recipient_uid: str,
    item_id: str,
    facet_ids: Iterable[str],
) -> dict[str, Any]:
    """Compute the exact copy payload recipient will see before committing share."""
    slot = read_module_state(instance, MODULE_NAME)
    players = getattr(instance, "players", {})
    if sender_uid not in players:
        return {"ok": False, "reason": "unknown_sender"}
    if recipient_uid not in players or recipient_uid == sender_uid:
        return {"ok": False, "reason": "invalid_recipient"}
    sender_cid = _character_id_for_uid(instance, sender_uid)
    requested = [str(f).strip() for f in facet_ids if str(f).strip()]
    if not requested:
        return {"ok": False, "reason": "no_facets_selected"}

    sender_grants = {
        g["facet_id"]: g
        for g in _authorized_grants_for_character(slot, sender_cid)
        if g.get("item_id") == item_id
    }
    preview_facets: list[dict[str, Any]] = []
    item_title = item_id
    for fid in requested:
        source_grant = sender_grants.get(fid)
        if source_grant is None:
            return {"ok": False, "reason": "facet_not_authorized"}
        item_title = str(source_grant.get("snapshot_title") or item_title)
        preview_facets.append({
            "facet_id": fid,
            "version": int(source_grant.get("version") or 1),
            "label": str(source_grant.get("snapshot_label") or fid),
            "text": str(source_grant.get("snapshot_text") or ""),
            "source_grant_id": str(source_grant.get("grant_id") or ""),
        })
    return {
        "ok": True,
        "item_id": item_id,
        "title": item_title,
        "sender_uid": sender_uid,
        "recipient_uid": recipient_uid,
        "recipient_name": str(players[recipient_uid].get("character_name") or recipient_uid),
        "copy_only": True,
        "includes_private_notes": False,
        "facets": preview_facets,
    }


def share_evidence_copy(
    instance: Any,
    *,
    sender_uid: str,
    recipient_uid: str,
    item_id: str,
    facet_ids: Iterable[str],
    expected_recipient_character_id: str = "",
    delivery_id: str = "",
) -> dict[str, Any]:
    """Deliver a read-only copy of selected authorized facets to another active seat.

    - Original ownership never changes (copy-only).
    - Private notes and unselected/locked facets are never copied.
    - If recipient seat changed character (``expected_recipient_character_id`` mismatch),
      fail closed and require re-selecting recipient (R10).
    """
    require_writable(instance)
    preview = project_share_preview(
        instance,
        sender_uid=sender_uid,
        recipient_uid=recipient_uid,
        item_id=item_id,
        facet_ids=facet_ids,
    )
    if not preview.get("ok"):
        return {"ok": False, "delivered": False, "reason": preview.get("reason", "share_rejected")}

    recipient_cid = _character_id_for_uid(instance, recipient_uid)
    if expected_recipient_character_id and expected_recipient_character_id != recipient_cid:
        return {"ok": False, "delivered": False, "reason": "recipient_seat_changed"}

    slot = get_module_state(instance, MODULE_NAME)
    epoch = checks.branch_epoch(instance)
    current_round = progression_state.round_value(instance)
    delivered_grants: list[dict[str, Any]] = []
    any_new = False
    for facet_entry in preview["facets"]:
        fid = facet_entry["facet_id"]
        existing = _find_existing_grant(
            slot,
            item_id=item_id,
            facet_id=fid,
            recipient_character_id=recipient_cid,
            visibility="recipient_only",
        )
        if existing is not None:
            delivered_grants.append(existing)
            continue
        grant_id = _stable_grant_id(
            run_id=str(getattr(instance, "run_id", "") or ""),
            branch_epoch=epoch,
            item_id=item_id,
            facet_id=fid,
            recipient_character_id=recipient_cid,
            delivery_kind="shared_copy",
            delivery_key=delivery_id or f"{sender_uid}->{recipient_cid}:{facet_entry['source_grant_id']}",
        )
        grant = {
            "grant_id": grant_id,
            "item_id": item_id,
            "facet_id": fid,
            "version": int(facet_entry["version"]),
            "visibility": "recipient_only",
            "recipient_character_id": recipient_cid,
            "recipient_uid": recipient_uid,
            "source_round": current_round,
            "branch_epoch": epoch,
            "source_action_id": str(delivery_id or ""),
            "source_location": "",
            "resolution_id": "",
            "acquisition_mode": "shared_copy",
            "delivered_from_grant_id": str(facet_entry["source_grant_id"]),
            "delivered_by_uid": sender_uid,
            "snapshot_title": str(preview["title"]),
            "snapshot_label": str(facet_entry["label"]),
            "snapshot_text": str(facet_entry["text"]),
            "delivered_at": datetime.now(timezone.utc).isoformat(),
        }
        slot["grants"].append(grant)
        delivered_grants.append(deepcopy(grant))
        any_new = True
    return {
        "ok": True,
        "delivered": True,
        "already_delivered": not any_new,
        "copy_only": True,
        "recipient_uid": recipient_uid,
        "recipient_character_id": recipient_cid,
        "grants": delivered_grants,
    }


def add_private_note(instance: Any, operator_uid: str, item_id: str, text: str) -> dict[str, Any]:
    """Attach an operator-private note; never transfers on seat handover or share."""
    require_writable(instance)
    clean_op = str(operator_uid or "").strip()
    clean_text = str(text or "").strip()[:1000]
    if not clean_op or not clean_text:
        raise ValueError("operator_uid and note text are required")
    slot = get_module_state(instance, MODULE_NAME)
    op_notes = slot["notes"].setdefault(clean_op, {})
    entries = op_notes.setdefault(str(item_id), [])
    note = {
        "note_id": f"note_{len(entries) + 1}",
        "operator_uid": clean_op,
        "item_id": str(item_id),
        "text": clean_text,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    entries.append(note)
    return deepcopy(note)


def record_hypothesis(
    instance: Any,
    operator_uid: str,
    text: str,
    *,
    supporting_item_ids: Iterable[str] = (),
) -> dict[str, Any]:
    """Record a player hypothesis (never promoted into an authorized evidence grant)."""
    require_writable(instance)
    clean_op = str(operator_uid or "").strip()
    clean_text = str(text or "").strip()[:1000]
    if not clean_op or not clean_text:
        raise ValueError("operator_uid and hypothesis text are required")
    slot = get_module_state(instance, MODULE_NAME)
    entries = slot["hypotheses"].setdefault(clean_op, [])
    entry = {
        "hypothesis_id": f"hyp_{len(entries) + 1}",
        "operator_uid": clean_op,
        "text": clean_text,
        "status": "hypothesis",
        "verified": False,
        "supporting_item_ids": [str(i) for i in supporting_item_ids if str(i).strip()],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    entries.append(entry)
    return deepcopy(entry)


def trigger_timed_event(
    instance: Any,
    event_id: str,
    *,
    current_minute: int,
    trigger_minute: int,
    summary: str = "",
) -> dict[str, Any]:
    """Idempotently trigger a world-clock threshold event at most once per active branch."""
    require_writable(instance)
    clean_id = str(event_id or "").strip()
    if not clean_id:
        raise ValueError("event_id is required")
    slot = get_module_state(instance, MODULE_NAME)
    existing = slot["triggered_events"].get(clean_id)
    if isinstance(existing, dict):
        return {"triggered": False, "already_triggered": True, "event": deepcopy(existing)}
    if int(current_minute) < int(trigger_minute):
        return {"triggered": False, "already_triggered": False, "event": None}
    record = {
        "event_id": clean_id,
        "trigger_minute": int(trigger_minute),
        "triggered_at_minute": int(current_minute),
        "round": progression_state.round_value(instance),
        "branch_epoch": checks.branch_epoch(instance),
        "summary": str(summary or ""),
    }
    slot["triggered_events"][clean_id] = record
    return {"triggered": True, "already_triggered": False, "event": deepcopy(record)}


def project_for_viewer(
    instance: Any,
    viewer_uid: str,
    *,
    viewer_is_gm: bool = False,
    include_notes: bool = True,
) -> dict[str, Any]:
    """Build a strictly authorization-trimmed evidence projection for one viewer.

    - Spectators (not in ``players`` and not GM) only see ``visibility == "public"`` items.
    - Players / AI companions only see public items and facets granted to their own ``character_id``.
    - Locked or ungranted facets are omitted completely — never exposed via counts, titles, or stubs.
    - Private notes and hypotheses belong strictly to ``viewer_uid`` (operator-scoped).
    """
    slot = read_module_state(instance, MODULE_NAME)
    players = getattr(instance, "players", {})
    is_seated = bool(viewer_uid and viewer_uid in players)
    character_id = _character_id_for_uid(instance, viewer_uid) if is_seated else ""

    grouped: dict[str, dict[str, Any]] = {}
    for g in slot.get("grants") or ():
        if not isinstance(g, Mapping):
            continue
        is_public = g.get("visibility") == "public"
        is_mine = bool(character_id and g.get("recipient_character_id") == character_id)
        if not (viewer_is_gm or is_public or is_mine):
            continue
        iid = str(g.get("item_id") or "")
        if not iid:
            continue
        card = grouped.setdefault(iid, {
            "item_id": iid,
            "title": str(g.get("snapshot_title") or iid),
            "source_location": str(g.get("source_location") or ""),
            "source_round": int(g.get("source_round") or 0),
            "visibility": str(g.get("visibility") or "recipient_only"),
            "facets": [],
        })
        facet_entry = {
            "grant_id": str(g.get("grant_id") or ""),
            "facet_id": str(g.get("facet_id") or ""),
            "version": int(g.get("version") or 1),
            "label": str(g.get("snapshot_label") or g.get("facet_id") or ""),
            "text": str(g.get("snapshot_text") or ""),
            "source_round": int(g.get("source_round") or 0),
            "acquisition_mode": str(g.get("acquisition_mode") or "discovery"),
            "delivered_by_uid": str(g.get("delivered_by_uid") or ""),
        }
        if not any(
            existing["facet_id"] == facet_entry["facet_id"]
            and existing["grant_id"] == facet_entry["grant_id"]
            for existing in card["facets"]
        ):
            card["facets"].append(facet_entry)

    op_notes = (slot.get("notes") or {}).get(viewer_uid, {}) if (include_notes and viewer_uid) else {}
    items = []
    for iid, card in grouped.items():
        if include_notes and viewer_uid:
            card["private_notes"] = deepcopy(op_notes.get(iid) or [])
        items.append(card)

    hypotheses = deepcopy((slot.get("hypotheses") or {}).get(viewer_uid, [])) if (include_notes and viewer_uid) else []
    return {
        "schema_version": SCHEMA_VERSION,
        "viewer_uid": viewer_uid,
        "character_id": character_id,
        "branch_epoch": checks.branch_epoch(instance),
        "items": items,
        "hypotheses": hypotheses,
    }


# ---- Lifecycle hooks for round snapshots, rollback, abort, and reset ----

def _on_round_processing_begin(instance: Any) -> None:
    if MODULE_NAME not in getattr(instance, "modules", {}):
        return
    slot = get_module_state(instance, MODULE_NAME)
    slot["_before_round"] = _snapshot_authoritative_slice(slot)


def _on_round_commit(instance: Any, entry: dict[str, Any], pre_snapshot: Any) -> None:
    del pre_snapshot
    if MODULE_NAME not in getattr(instance, "modules", {}):
        return
    slot = get_module_state(instance, MODULE_NAME)
    before = slot.get("_before_round")
    if not isinstance(before, dict):
        before = {"grants": [], "consumed_resolutions": {}, "triggered_events": {}}
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_investigation_state"] = deepcopy(before)
    slot["_round_snapshots"][str(round_num)] = deepcopy(before)
    slot["_before_round"] = _snapshot_authoritative_slice(slot)


def _on_round_abort(instance: Any) -> bool:
    if MODULE_NAME not in getattr(instance, "modules", {}):
        return False
    slot = get_module_state(instance, MODULE_NAME)
    before = slot.get("_before_round")
    if isinstance(before, dict):
        _restore_authoritative_slice(slot, before)
        return True
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    del source
    if MODULE_NAME not in getattr(instance, "modules", {}):
        return
    slot = get_module_state(instance, MODULE_NAME)
    snap = None
    if isinstance(entry, Mapping) and isinstance(entry.get("pre_investigation_state"), Mapping):
        snap = entry["pre_investigation_state"]
    else:
        snap = slot.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        _restore_authoritative_slice(slot, snap)
        slot["_before_round"] = deepcopy(dict(snap))
    # Prune snapshots for rounds >= target_round.
    for key in list(slot.get("_round_snapshots", {}).keys()):
        try:
            if int(key) >= int(target_round):
                slot["_round_snapshots"].pop(key, None)
        except ValueError:
            pass


def _on_instance_reset(instance: Any) -> None:
    if MODULE_NAME not in getattr(instance, "modules", {}):
        return
    instance.modules[MODULE_NAME] = fresh()


SPEC = ModuleStateSpec(name=MODULE_NAME, schema_version=SCHEMA_VERSION, fresh=fresh, ensure=ensure)
register_module_state(SPEC)
module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _on_round_processing_begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _on_round_commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)
