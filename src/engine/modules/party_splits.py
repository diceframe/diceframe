"""Split-party independent clocks, late-action guards, and remote messaging (Stage C).

Implements 02-Roadmap.md §4 & §8:
- Splits seated party into subgroups with independent locations and world clocks.
- Enforces late-action guard: stale actions cannot overwrite facts already committed
  by another subgroup (or at a newer fact epoch).
- Supports asynchronous remote messaging (telegram/phone/letter) with delivery delay
  and strict seat-level visibility isolation.
- Never leaks subgroup B's private scene facts to subgroup A.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.engine import module_hooks
from src.engine.world.contracts import clock_minutes
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)
import src.engine.modules.progression_state as progression_state

MODULE_NAME = "party_splits"
SCHEMA_VERSION = 1


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "split_active": False,
        "fact_epoch": 0,
        "groups": {},
        "messages": [],
        "_before_round": None,
        "_round_snapshots": {},
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return dict(raw)
    out = dict(raw)
    out["split_active"] = bool(out.get("split_active", False))
    out["fact_epoch"] = int(out.get("fact_epoch", 0) or 0)
    if not isinstance(out.get("groups"), dict):
        out["groups"] = {}
    if not isinstance(out.get("messages"), list):
        out["messages"] = []
    if not isinstance(out.get("_round_snapshots"), dict):
        out["_round_snapshots"] = {}
    return out


def _require_v1(raw: Any) -> dict[str, Any]:
    if raw is None:
        return fresh()
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ModuleStateError("unsupported party_splits schema")
    return ensure(raw)


def require_writable(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is not None:
        _require_v1(raw)


def _slice(slot: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "split_active": bool(slot.get("split_active", False)),
        "fact_epoch": int(slot.get("fact_epoch", 0) or 0),
        "groups": deepcopy(slot.get("groups") or {}),
        "messages": deepcopy(slot.get("messages") or []),
    }


def _ensure_before_round(slot: dict[str, Any]) -> None:
    if slot.get("_before_round") is None:
        slot["_before_round"] = _slice(slot)


def split_party(
    instance: Any,
    groups_spec: Sequence[Mapping[str, Any]],
    *,
    base_minute: int = 0,
) -> dict[str, Any]:
    """Partition seated players into disjoint subgroups with independent clocks."""
    require_writable(instance)
    players = set((getattr(instance, "players", None) or {}).keys())
    if len(groups_spec) < 2:
        raise ValueError("split_party requires at least 2 subgroups")

    seen_members: set[str] = set()
    new_groups: dict[str, dict[str, Any]] = {}
    for idx, spec in enumerate(groups_spec):
        if not isinstance(spec, Mapping):
            raise ValueError("each subgroup spec must be an object")
        gid = str(spec.get("group_id") or f"grp_{idx + 1}").strip()
        if gid in new_groups:
            raise ValueError(f"duplicate subgroup id: {gid}")
        loc = str(spec.get("location") or "").strip()
        raw_members = spec.get("member_uids")
        if not isinstance(raw_members, (list, tuple)):
            raise ValueError("member_uids must be a list")
        members = [str(u).strip() for u in raw_members if str(u).strip()]
        if not gid or not loc or not members:
            raise ValueError("each subgroup requires group_id, location, and member_uids")
        for uid in members:
            if players and uid not in players:
                raise ValueError(f"unknown member_uid: {uid}")
            if uid in seen_members:
                raise ValueError(f"member cannot belong to multiple subgroups: {uid}")
            seen_members.add(uid)
        clock = int(spec.get("clock_minute", base_minute))
        new_groups[gid] = {
            "group_id": gid,
            "location": loc,
            "member_uids": members,
            "clock_minute": clock,
            "committed_facts": [],
        }

    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    if players and seen_members != set(players):
        raise ValueError("every player must have a group")
    slot["split_active"] = True
    slot["fact_epoch"] = int(slot.get("fact_epoch", 0)) + 1
    slot["groups"] = new_groups
    return {"ok": True, "fact_epoch": slot["fact_epoch"], "groups": deepcopy(new_groups)}


def advance_group_clock(
    instance: Any,
    *,
    group_id: str,
    delta_minutes: int,
    committed_fact: str = "",
    expected_fact_epoch: int | None = None,
) -> dict[str, Any]:
    """Advance one subgroup's independent clock and optionally commit a fact (guarded against stale actions)."""
    require_writable(instance)
    delta = int(delta_minutes)
    if delta < 0:
        raise ValueError("delta_minutes must be non-negative")

    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    if not slot.get("split_active"):
        return {"ok": False, "reason": "party_not_split"}
    grp = (slot.get("groups") or {}).get(str(group_id or "").strip())
    if not isinstance(grp, dict):
        return {"ok": False, "reason": "group_not_found"}

    live_epoch = int(slot.get("fact_epoch", 0))
    if expected_fact_epoch is None and str(committed_fact or "").strip():
        return {"ok": False, "reason": "missing_fact_epoch", "live_fact_epoch": live_epoch}
    if expected_fact_epoch is not None and (type(expected_fact_epoch) is not int or expected_fact_epoch != live_epoch):
        return {
            "ok": False,
            "reason": "stale_fact_epoch",
            "expected_fact_epoch": int(expected_fact_epoch),
            "live_fact_epoch": live_epoch,
        }

    grp["clock_minute"] = int(grp.get("clock_minute", 0)) + delta
    if str(committed_fact or "").strip():
        slot["fact_epoch"] = live_epoch + 1
        grp.setdefault("committed_facts", []).append({
            "fact_id": f"fact_{uuid.uuid4().hex[:10]}",
            "epoch": slot["fact_epoch"],
            "minute": grp["clock_minute"],
            "text": str(committed_fact).strip(),
        })
    delivered = _deliver_due_messages_unlocked(slot)
    return {
        "ok": True,
        "group": deepcopy(grp),
        "fact_epoch": slot["fact_epoch"],
        "delivered_message_ids": delivered,
    }


def reunite_party(instance: Any, *, location: str = "") -> dict[str, Any]:
    """Reunite all subgroups at the maximum subgroup clock (synchronization barrier)."""
    require_writable(instance)
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    groups = slot.get("groups") or {}
    sync_minute = max((int(g.get("clock_minute", 0)) for g in groups.values() if isinstance(g, Mapping)), default=0)
    for grp in groups.values():
        if isinstance(grp, dict):
            grp["clock_minute"] = sync_minute
            if location:
                grp["location"] = str(location).strip()
    delivered = _deliver_due_messages_unlocked(slot, force_minute=sync_minute)
    slot["split_active"] = False
    slot["fact_epoch"] = int(slot.get("fact_epoch", 0)) + 1
    slot["groups"] = {}
    return {
        "ok": True,
        "reunited_minute": sync_minute,
        "fact_epoch": slot["fact_epoch"],
        "delivered_message_ids": delivered,
    }


def _group_for_member(slot: Mapping[str, Any], uid: str) -> dict[str, Any] | None:
    for grp in (slot.get("groups") or {}).values():
        if isinstance(grp, dict) and uid in (grp.get("member_uids") or ()):
            return grp
    return None


def _deliver_due_messages_unlocked(slot: dict[str, Any], *, force_minute: int | None = None) -> list[str]:
    delivered: list[str] = []
    for msg in slot.get("messages") or ():
        if not isinstance(msg, dict) or msg.get("delivered"):
            continue
        recip_uid = str(msg.get("recipient_uid") or "")
        if force_minute is not None:
            recip_clock = int(force_minute)
        else:
            rgrp = _group_for_member(slot, recip_uid)
            recip_clock = int(rgrp.get("clock_minute", 0)) if rgrp is not None else int(msg.get("sent_minute", 0))
        if recip_clock >= int(msg.get("deliver_at_minute", 0)):
            msg["delivered"] = True
            msg["delivered_minute"] = recip_clock
            delivered.append(str(msg.get("message_id") or ""))
    return delivered


def send_remote_message(
    instance: Any,
    *,
    sender_uid: str,
    recipient_uid: str,
    text: str,
    channel: str = "telegram",
    delay_minutes: int = 5,
) -> dict[str, Any]:
    """Send an asynchronous remote message between seats with transit delay."""
    require_writable(instance)
    players = getattr(instance, "players", None) or {}
    s_uid = str(sender_uid or "").strip()
    r_uid = str(recipient_uid or "").strip()
    body = str(text or "").strip()
    delay = max(0, int(delay_minutes))
    if not s_uid or not r_uid or s_uid == r_uid or not body:
        raise ValueError("valid distinct sender_uid, recipient_uid, and text are required")
    if players and (s_uid not in players or r_uid not in players):
        raise ValueError("sender and recipient must be seated players")

    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    sgrp = _group_for_member(slot, s_uid)
    now = clock_minutes(instance.world_state.get("clock"))
    if sgrp is None and delay and now is None:
        raise ValueError("delayed message requires a clock")
    sent_minute = int(sgrp.get("clock_minute", 0)) if sgrp is not None else (now or 0)
    deliver_at = sent_minute + delay

    msg = {
        "message_id": f"rmsg_{uuid.uuid4().hex[:12]}",
        "sender_uid": s_uid,
        "recipient_uid": r_uid,
        "channel": str(channel or "telegram").strip(),
        "text": body,
        "sent_minute": sent_minute,
        "deliver_at_minute": deliver_at,
        "delivered": False,
        "delivered_minute": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    slot["messages"].append(msg)
    _deliver_due_messages_unlocked(slot)
    out = deepcopy(msg)
    # Never leak recipient subgroup's private clock back to the sender on send.
    out["delivered_minute"] = None
    return out


def project_for_viewer(
    instance: Any,
    viewer_uid: str,
    *,
    viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """Seat-scoped projection: seats see ONLY their own subgroup and authorized remote messages."""
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    uid = str(viewer_uid or "").strip()

    if viewer_is_gm:
        visible_groups = deepcopy(slot.get("groups") or {})
        visible_msgs = deepcopy(slot.get("messages") or [])
    else:
        my_grp = _group_for_member(slot, uid)
        visible_groups = {my_grp["group_id"]: deepcopy(my_grp)} if my_grp is not None else {}
        visible_msgs = []
        for m in slot.get("messages") or ():
            if not isinstance(m, Mapping):
                continue
            if m.get("sender_uid") == uid:
                scrubbed = deepcopy(dict(m))
                scrubbed["delivered_minute"] = None
                visible_msgs.append(scrubbed)
            elif m.get("recipient_uid") == uid and bool(m.get("delivered")):
                visible_msgs.append(deepcopy(dict(m)))

    return {
        "schema_version": SCHEMA_VERSION,
        "split_active": bool(slot.get("split_active", False)),
        "fact_epoch": int(slot.get("fact_epoch", 0)) if viewer_is_gm else 0,
        "groups": visible_groups,
        "messages": visible_msgs,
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
    if slot["split_active"]:
        # Only groups with a committed action progress to the authoritative world
        # clock. Never move a separately advanced subgroup backwards.
        actors = {a.get("user_id") for a in entry.get("actions", []) if isinstance(a, dict)}
        now = clock_minutes(instance.world_state.get("clock"))
        if now is not None:
            for group in slot["groups"].values():
                if actors.intersection(group["member_uids"]):
                    group["clock_minute"] = max(group["clock_minute"], now)
            _deliver_due_messages_unlocked(slot)
    if not slot["split_active"] and slot["messages"]:
        now = clock_minutes(instance.world_state.get("clock"))
        if now is not None:
            _deliver_due_messages_unlocked(slot, force_minute=now)
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_party_splits"] = deepcopy(before)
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
        slot["split_active"] = bool(before.get("split_active", False))
        if slot["fact_epoch"] != before.get("fact_epoch", 0):
            slot["fact_epoch"] = max(slot["fact_epoch"], int(before.get("fact_epoch", 0))) + 1
        slot["groups"] = deepcopy(before.get("groups") or {})
        slot["messages"] = deepcopy(before.get("messages") or [])
        slot["_before_round"] = _slice(slot)
        instance.modules[MODULE_NAME] = slot
        return True
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    snap = entry.get("pre_party_splits") if isinstance(entry, Mapping) and isinstance(entry.get("pre_party_splits"), Mapping) else slot.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        slot["split_active"] = bool(snap.get("split_active", False))
        slot["fact_epoch"] = max(slot["fact_epoch"], int(snap.get("fact_epoch", 0))) + 1
        slot["groups"] = deepcopy(snap.get("groups") or {})
        slot["messages"] = deepcopy(snap.get("messages") or [])
        slot["_before_round"] = _slice(slot)
    else:
        slot["split_active"] = False
        if slot["fact_epoch"]:
            slot["fact_epoch"] += 1
        slot["groups"] = {}
        slot["messages"] = []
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
