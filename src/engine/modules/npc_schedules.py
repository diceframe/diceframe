"""Interruptible NPC schedules, agendas, and single-location invariants (Stage C).

Implements 02-Roadmap.md §4 & §8:
- Enforces the single-location invariant: an NPC or unique physical item can NEVER
  occupy two locations at the same time.
- Supports time-windowed agendas that transition ``scheduled -> in_progress -> completed``
  as world time advances, or ``disrupted`` when intercepted by players.
- Disruption records observable traces and activates fallback routes cleanly.
- Preserves unknown future schemas on ``ensure()`` and fails closed on writes/preflight.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

from src.engine import module_hooks
from src.engine.world.contracts import clock_minutes
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)
import src.engine.modules.progression_state as progression_state

MODULE_NAME = "npc_schedules"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "entity_locations": {},
        "agendas": {},
        "traces": [],
        "_before_round": None,
        "_round_snapshots": {},
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return dict(raw)
    out = dict(raw)
    for k in ("entity_locations", "agendas", "_round_snapshots"):
        if not isinstance(out.get(k), dict):
            out[k] = {}
    if not isinstance(out.get("traces"), list):
        out["traces"] = []
    return out


def _require_v1(raw: Any) -> dict[str, Any]:
    if raw is None:
        return fresh()
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ModuleStateError("unsupported npc_schedules schema")
    return ensure(raw)


def require_writable(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is not None:
        _require_v1(raw)


def _slice(slot: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "entity_locations": deepcopy(slot.get("entity_locations") or {}),
        "agendas": deepcopy(slot.get("agendas") or {}),
        "traces": deepcopy(slot.get("traces") or []),
    }


def _ensure_before_round(slot: dict[str, Any]) -> None:
    if slot.get("_before_round") is None:
        slot["_before_round"] = _slice(slot)


def set_entity_location(
    instance: Any,
    *,
    entity_id: str,
    entity_kind: str = "npc",
    location: str,
    minute: int = 0,
    expected_previous_location: str | None = None,
) -> dict[str, Any]:
    """Place or move an NPC or unique physical item enforcing single-location exclusivity."""
    require_writable(instance)
    eid = str(entity_id or "").strip()
    loc = str(location or "").strip()
    kind = str(entity_kind or "npc").strip().casefold()
    if not eid or not loc or kind not in {"npc", "unique_item"}:
        raise ValueError("entity_id, location, and valid entity_kind are required")

    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    existing = slot["entity_locations"].get(eid)
    if expected_previous_location is not None:
        cur_loc = str(existing.get("location") or "") if isinstance(existing, Mapping) else ""
        if cur_loc != str(expected_previous_location):
            return {
                "ok": False,
                "reason": "location_conflict",
                "current": deepcopy(dict(existing)) if isinstance(existing, Mapping) else None,
            }
    record = {
        "entity_id": eid,
        "entity_kind": kind,
        "location": loc,
        "updated_minute": int(minute),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    slot["entity_locations"][eid] = record
    return {"ok": True, "entity": deepcopy(record)}


def register_agenda(
    instance: Any,
    *,
    npc_id: str,
    location: str,
    start_minute: int,
    end_minute: int,
    action_label: str,
    agenda_id: str = "",
    trace_on_complete: str = "",
    trace_on_disrupt: str = "",
    fallback_route: str = "",
) -> dict[str, Any]:
    """Register an interruptible time-windowed NPC agenda (rejects overlapping different locations)."""
    require_writable(instance)
    nid = str(npc_id or "").strip()
    loc = str(location or "").strip()
    s_min = int(start_minute)
    e_min = int(end_minute)
    if not nid or not loc or e_min < s_min:
        raise ValueError("valid npc_id, location, and time window are required")

    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)

    # Single-location invariant: an NPC cannot have overlapping active agendas at two different locations.
    for existing in (slot.get("agendas") or {}).values():
        if not isinstance(existing, Mapping) or existing.get("npc_id") != nid:
            continue
        if existing.get("status") in {"disrupted"}:
            continue
        if str(existing.get("location") or "") != loc:
            ex_s = int(existing.get("start_minute", 0))
            ex_e = int(existing.get("end_minute", 0))
            if not (e_min < ex_s or s_min > ex_e):
                return {
                    "ok": False,
                    "reason": "location_conflict",
                    "conflicting_agenda_id": str(existing.get("agenda_id") or ""),
                }

    aid = str(agenda_id or "").strip() or f"ag_{uuid.uuid4().hex[:12]}"
    agenda = {
        "agenda_id": aid,
        "npc_id": nid,
        "location": loc,
        "start_minute": s_min,
        "end_minute": e_min,
        "action_label": str(action_label or "").strip(),
        "status": "scheduled",
        "trace_on_complete": str(trace_on_complete or "").strip(),
        "trace_on_disrupt": str(trace_on_disrupt or "").strip(),
        "fallback_route": str(fallback_route or "").strip(),
        "disrupted_by": "",
    }
    slot["agendas"][aid] = agenda
    return {"ok": True, "agenda": deepcopy(agenda)}


def advance_schedules(instance: Any, current_minute: int) -> dict[str, Any]:
    """Advance all non-disrupted NPC agendas to ``current_minute`` and sync entity locations."""
    require_writable(instance)
    now_min = int(current_minute)
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)

    started: list[str] = []
    completed: list[str] = []
    ordered_agendas = sorted(
        (
            (aid, ag)
            for aid, ag in (slot.get("agendas") or {}).items()
            if isinstance(ag, dict)
        ),
        key=lambda item: (int(item[1].get("start_minute", 0)), int(item[1].get("end_minute", 0)), item[0]),
    )
    for aid, ag in ordered_agendas:
        st = str(ag.get("status") or "scheduled")
        if st in {"completed", "disrupted"}:
            continue
        s_min = int(ag.get("start_minute", 0))
        e_min = int(ag.get("end_minute", 0))
        if now_min >= e_min:
            ag["status"] = "completed"
            completed.append(aid)
            cur = slot["entity_locations"].get(str(ag["npc_id"]))
            if not isinstance(cur, Mapping) or int(cur.get("updated_minute", -1)) <= e_min:
                set_entity_location(
                    instance, entity_id=str(ag["npc_id"]), entity_kind="npc",
                    location=str(ag["location"]), minute=e_min,
                )
            if ag.get("trace_on_complete"):
                slot["traces"].append({
                    "trace_id": f"tr_{uuid.uuid4().hex[:10]}",
                    "agenda_id": aid,
                    "npc_id": ag["npc_id"],
                    "location": ag["location"],
                    "minute": e_min,
                    "kind": "completed",
                    "text": ag["trace_on_complete"],
                })
        elif now_min >= s_min and st == "scheduled":
            ag["status"] = "in_progress"
            started.append(aid)
            cur = slot["entity_locations"].get(str(ag["npc_id"]))
            if not isinstance(cur, Mapping) or int(cur.get("updated_minute", -1)) <= now_min:
                set_entity_location(
                    instance, entity_id=str(ag["npc_id"]), entity_kind="npc",
                    location=str(ag["location"]), minute=now_min,
                )
    return {"ok": True, "current_minute": now_min, "started": started, "completed": completed}


def disrupt_agenda(
    instance: Any,
    *,
    agenda_id: str,
    actor_uid: str,
    minute: int,
    reason: str = "",
) -> dict[str, Any]:
    """Interrupt a scheduled or in-progress NPC agenda before completion."""
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    ag = (slot.get("agendas") or {}).get(str(agenda_id or "").strip())
    if not isinstance(ag, dict):
        return {"ok": False, "reason": "agenda_not_found"}
    if ag.get("status") == "completed":
        return {"ok": False, "reason": "already_completed", "fallback_route": str(ag.get("fallback_route") or "")}
    if ag.get("status") == "disrupted":
        return {"ok": True, "already_disrupted": True, "agenda": deepcopy(ag)}

    ag["status"] = "disrupted"
    ag["disrupted_by"] = str(actor_uid or "")
    ag["disrupted_minute"] = int(minute)
    ag["disrupted_reason"] = str(reason or "").strip()
    trace_text = str(ag.get("trace_on_disrupt") or reason or "").strip()
    if trace_text:
        slot["traces"].append({
            "trace_id": f"tr_{uuid.uuid4().hex[:10]}",
            "agenda_id": ag["agenda_id"],
            "npc_id": ag["npc_id"],
            "location": ag["location"],
            "minute": int(minute),
            "kind": "disrupted",
            "text": trace_text,
        })
    return {
        "ok": True,
        "already_disrupted": False,
        "agenda": deepcopy(ag),
        "fallback_route": str(ag.get("fallback_route") or ""),
    }


def project_for_gm(instance: Any) -> dict[str, Any]:
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    return {
        "schema_version": SCHEMA_VERSION,
        "entity_locations": deepcopy(slot.get("entity_locations") or {}),
        "agendas": deepcopy(slot.get("agendas") or {}),
        "traces": deepcopy(slot.get("traces") or []),
    }


def _on_round_begin(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_commit(instance: Any, entry: dict[str, Any], _pre: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    before = slot.get("_before_round") if isinstance(slot.get("_before_round"), dict) else _slice(slot)
    if before == _slice(slot) and before == _slice(fresh()):
        return
    if slot["agendas"]:
        now = clock_minutes(instance.world_state.get("clock"))
        if now is not None:
            advance_schedules(instance, now)
            slot = get_module_state(instance, MODULE_NAME)
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_npc_schedules"] = deepcopy(before)
    slot["_round_snapshots"][str(round_num)] = deepcopy(before)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_abort(instance: Any) -> bool:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return False
    slot = _require_v1(raw)
    before = slot.get("_before_round")
    if isinstance(before, dict):
        for k in ("entity_locations", "agendas", "traces"):
            slot[k] = deepcopy(before.get(k) if before.get(k) is not None else ([] if k == "traces" else {}))
        instance.modules[MODULE_NAME] = slot
        return True
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    snap = entry.get("pre_npc_schedules") if isinstance(entry, Mapping) and isinstance(entry.get("pre_npc_schedules"), Mapping) else slot.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        for k in ("entity_locations", "agendas", "traces"):
            slot[k] = deepcopy(snap.get(k) if snap.get(k) is not None else ([] if k == "traces" else {}))
        slot["_before_round"] = deepcopy(dict(snap))
    else:
        slot["entity_locations"] = {}
        slot["agendas"] = {}
        slot["traces"] = []
        slot["_before_round"] = _slice(slot)
    if source != module_hooks.REWIND_SOURCE_SWIPE:
        for key in list(slot.get("_round_snapshots", {}).keys()):
            try:
                if int(key) >= int(target_round):
                    slot["_round_snapshots"].pop(key, None)
            except ValueError:
                pass
    instance.modules[MODULE_NAME] = slot


def _on_instance_reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _on_round_begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _on_round_commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)
module_hooks.register(module_hooks.ROUND_RECOVERY_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)
