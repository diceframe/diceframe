"""CoC 7e On-Foot & Vehicle Chase Engine (Stage D + round/turn/AP state machine).

Implements 02-Roadmap.md §4 & §8 and Issue #1515:
- Relative location slot track (``0..track_length``) with optional hazards/barriers.
- DEX-ordered chase turns with MOV-derived action points (``1 + (mov - min_mov)``).
- Actual per-step AP deduction, rejection when out of AP or out of turn, and
  automatic round wrap with full AP replenishment for active participants.
- Supports on-foot and vehicle chases (Drive Auto / Pilot hazard checks).
- Deterministic capture / escape victory resolution updating the same encounter state.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence

from src.engine import check_verdict, dice_rng
from src.engine.dice_rules_coc import coc_success_level


def _is_active_runner(actor: Mapping[str, Any]) -> bool:
    return str(actor.get("status") or "") == "active"


def _replenish_round_ap(chase: dict[str, Any]) -> None:
    participants = chase.get("participants") or {}
    for entry in participants.values():
        if isinstance(entry, dict) and _is_active_runner(entry):
            entry["action_points"] = max(1, int(entry.get("max_action_points", 1)))


def _sync_current_runner(chase: dict[str, Any]) -> str | None:
    order = chase.get("turn_order") or []
    participants = chase.get("participants") or {}
    if not chase.get("active") or not order:
        chase["current_actor_id"] = None
        return None
    idx = max(0, int(chase.get("turn_index", 0)))
    while idx < len(order):
        pid = str(order[idx])
        actor = participants.get(pid)
        if isinstance(actor, Mapping) and _is_active_runner(actor):
            chase["turn_index"] = idx
            chase["current_actor_id"] = pid
            return pid
        idx += 1
    for new_idx, raw_pid in enumerate(order):
        pid = str(raw_pid)
        actor = participants.get(pid)
        if isinstance(actor, Mapping) and _is_active_runner(actor):
            chase["round"] = int(chase.get("round", 1)) + 1
            chase["acted_this_round"] = []
            _replenish_round_ap(chase)
            chase["turn_index"] = new_idx
            chase["current_actor_id"] = pid
            return pid
    chase["current_actor_id"] = None
    return None


def _advance_chase_turn(chase: dict[str, Any], acted_id: str | None = None) -> tuple[str | None, bool]:
    """Advance chase to the next active runner; wraps round and replenishes AP."""
    order = chase.get("turn_order") or []
    participants = chase.get("participants") or {}
    if not chase.get("active") or not order:
        chase["current_actor_id"] = None
        return None, False

    acted = list(chase.get("acted_this_round") or [])
    current = acted_id or chase.get("current_actor_id")
    if current and current not in acted:
        acted.append(str(current))
    chase["acted_this_round"] = acted

    start_idx = max(0, int(chase.get("turn_index", 0))) + 1
    for idx in range(start_idx, len(order)):
        pid = str(order[idx])
        actor = participants.get(pid)
        if isinstance(actor, Mapping) and _is_active_runner(actor):
            chase["turn_index"] = idx
            chase["current_actor_id"] = pid
            return pid, False

    # All active participants acted this round -> start next round & replenish AP!
    chase["round"] = int(chase.get("round", 1)) + 1
    chase["acted_this_round"] = []
    _replenish_round_ap(chase)
    for idx, raw_pid in enumerate(order):
        pid = str(raw_pid)
        actor = participants.get(pid)
        if isinstance(actor, Mapping) and _is_active_runner(actor):
            chase["turn_index"] = idx
            chase["current_actor_id"] = pid
            return pid, True

    chase["current_actor_id"] = None
    return None, False


def start_chase(
    coc_state: dict[str, Any],
    *,
    mode: str = "on_foot",
    track_length: int = 8,
    participants: Sequence[Mapping[str, Any]],
    hazards: Mapping[int | str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Initialize a CoC 7e chase track with DEX turn order, MOV-derived AP, and hazards."""
    clean_mode = str(mode or "on_foot").strip().casefold()
    if clean_mode not in {"on_foot", "vehicle"}:
        raise ValueError(f"unsupported chase mode: {mode!r}")
    t_len = max(3, int(track_length))
    if len(participants) < 2:
        raise ValueError("chase requires at least 2 participants")

    roster: dict[str, dict[str, Any]] = {}
    mov_values: list[int] = []
    order_tuples: list[tuple[int, int, str]] = []
    for raw in participants:
        if not isinstance(raw, Mapping):
            raise ValueError("participant must be an object")
        pid = str(raw.get("actor_id") or "").strip()
        role = str(raw.get("role") or "quarry").strip().casefold()
        if not pid or pid in roster or role not in {"pursuer", "quarry"}:
            raise ValueError(f"invalid chase participant: {pid!r} ({role!r})")
        mov = max(1, int(raw.get("mov", 8)))
        dex = max(1, min(99, int(raw.get("dex", 50))))
        pos = max(0, min(t_len, int(raw.get("position", 0 if role == "pursuer" else 2))))
        mov_values.append(mov)
        order_tuples.append((dex, mov, pid))
        roster[pid] = {
            "actor_id": pid,
            "name": str(raw.get("name") or pid),
            "role": role,
            "mov": mov,
            "dex": dex,
            "position": pos,
            "max_action_points": 1,
            "action_points": 1,
            "status": "active",
            "hazard_skill": max(1, min(99, int(raw.get("hazard_skill", 50)))),
        }

    roles_present = {entry["role"] for entry in roster.values()}
    if roles_present != {"pursuer", "quarry"}:
        raise ValueError("chase requires at least one pursuer and one quarry")

    min_mov = min(mov_values)
    for entry in roster.values():
        max_ap = 1 + max(0, int(entry["mov"]) - min_mov)
        entry["max_action_points"] = max_ap
        entry["action_points"] = max_ap

    order_tuples.sort(key=lambda item: (-item[0], -item[1], item[2]))
    turn_order = [pid for _, _, pid in order_tuples]

    clean_hazards: dict[str, dict[str, Any]] = {}
    for slot_key, hspec in (hazards or {}).items():
        if not isinstance(hspec, Mapping):
            continue
        slot_int = int(slot_key)
        if not 1 <= slot_int <= t_len:
            continue
        clean_hazards[str(slot_int)] = {
            "label": str(hspec.get("label") or "barrier"),
            "skill_key": str(hspec.get("skill_key") or ("drive_auto" if clean_mode == "vehicle" else "climb")),
            "difficulty": str(hspec.get("difficulty") or "regular"),
            "delay_steps": max(1, int(hspec.get("delay_steps", 1))),
        }

    chase: dict[str, Any] = {
        "chase_id": f"chs_{uuid.uuid4().hex[:12]}",
        "active": True,
        "mode": clean_mode,
        "track_length": t_len,
        "round": 1,
        "turn_order": turn_order,
        "turn_index": 0,
        "current_actor_id": turn_order[0],
        "acted_this_round": [],
        "participants": roster,
        "hazards": clean_hazards,
        "outcome": "ongoing",
        "log": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    _sync_current_runner(chase)
    coc_state["chase"] = chase
    return deepcopy(chase)


def normalize_chase_state(chase: dict[str, Any]) -> dict[str, Any]:
    """Backfill turn/AP fields on legacy chase saves so read & write paths never deadlock."""
    participants = chase.get("participants")
    if not isinstance(participants, dict):
        participants = {}
        chase["participants"] = participants

    mov_values = [
        max(1, int(p.get("mov", 8)))
        for p in participants.values()
        if isinstance(p, Mapping)
    ]
    min_mov = min(mov_values) if mov_values else 8

    for pid, p in participants.items():
        if not isinstance(p, dict):
            continue
        p.setdefault("actor_id", str(pid))
        mov = max(1, int(p.get("mov", 8)))
        p["mov"] = mov
        raw_dex = p.get("dex")
        p["dex"] = max(1, min(99, int(raw_dex))) if raw_dex is not None else 50
        derived_max_ap = 1 + max(0, mov - min_mov)
        raw_max_ap = p.get("max_action_points")
        if raw_max_ap is None or int(raw_max_ap) < 1:
            raw_ap = int(p.get("action_points", 0)) if p.get("action_points") is not None else 0
            p["max_action_points"] = max(derived_max_ap, raw_ap)
        if p.get("action_points") is None:
            p["action_points"] = int(p["max_action_points"])
        p.setdefault("hazard_skill", 50)
        p.setdefault("status", "active")

    if not chase.get("turn_order") and participants:
        order_tuples = [
            (int(p.get("dex", 50)), int(p.get("mov", 8)), str(pid))
            for pid, p in participants.items()
            if isinstance(p, Mapping)
        ]
        order_tuples.sort(key=lambda item: (-item[0], -item[1], item[2]))
        chase["turn_order"] = [pid for _, _, pid in order_tuples]
        chase["turn_index"] = 0

    chase.setdefault("round", 1)
    chase.setdefault("turn_index", 0)
    chase.setdefault("acted_this_round", [])
    chase.setdefault("outcome", "ongoing" if chase.get("active") else "ended_manually")

    if chase.get("active"):
        _sync_current_runner(chase)
    else:
        chase.setdefault("current_actor_id", None)
    return chase


def available_chase_actions(
    chase: Mapping[str, Any] | None,
    viewer_id: str,
    *,
    is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Compute server-authoritative available chase actions for one viewer."""
    if not isinstance(chase, Mapping) or not chase.get("active"):
        return []
    work = normalize_chase_state(deepcopy(dict(chase)))
    participants = work.get("participants")
    if not isinstance(participants, Mapping):
        return []
    current_id = str(work.get("current_actor_id") or "")
    if not current_id:
        return []
    if not is_gm and viewer_id != current_id:
        return []
    actor = participants.get(current_id)
    if not isinstance(actor, Mapping) or not _is_active_runner(actor):
        return []
    ap = max(0, int(actor.get("action_points", 0)))
    actions: list[dict[str, Any]] = []
    if ap > 0:
        actions.append({
            "action": "chase_move",
            "actor_id": current_id,
            "max_steps": ap,
            "action_points": ap,
        })
    actions.append({
        "action": "chase_pass",
        "actor_id": current_id,
    })
    return actions


def move_chase_participant(
    coc_state: dict[str, Any],
    *,
    actor_id: str,
    steps: int = 1,
    hazard_skill_value: int | None = None,
    hazard_skill_resolver: Callable[[str], int] | None = None,
    hazard_roll: int | None = None,
) -> dict[str, Any]:
    """Advance the current chase participant, deducting AP and updating encounter state."""
    chase = coc_state.get("chase")
    if not isinstance(chase, dict) or not chase.get("active"):
        raise ValueError("no active chase")
    normalize_chase_state(chase)
    participants = chase.get("participants") or {}
    actor = participants.get(actor_id)
    if not isinstance(actor, dict):
        raise ValueError(f"unknown chase participant: {actor_id}")
    if not _is_active_runner(actor):
        return {"ok": False, "reason": "participant_inactive", "status": actor.get("status")}

    current_id = _sync_current_runner(chase)
    if not current_id:
        return {"ok": False, "reason": "no_active_runner"}
    if actor_id != current_id:
        return {
            "ok": False,
            "reason": "not_actor_turn",
            "current_actor_id": current_id,
        }

    if isinstance(steps, bool):
        raise ValueError("steps must be an integer")
    req_steps = int(steps)
    if req_steps < 1:
        raise ValueError("steps must be >= 1")
    remaining_ap = int(actor.get("action_points", 0))
    if remaining_ap < req_steps:
        return {
            "ok": False,
            "reason": "insufficient_action_points",
            "action_points": remaining_ap,
            "requested_steps": req_steps,
        }

    round_num = int(chase.get("round", 1))
    from_pos = int(actor["position"])
    pos = from_pos
    t_len = int(chase["track_length"])
    hazards = chase.get("hazards") or {}
    default_hazard_skill = max(1, min(99, int(actor.get("hazard_skill", 50))))
    hazard_event: dict[str, Any] | None = None
    hazards_triggered: list[dict[str, Any]] = []
    ap_spent = 0

    for _ in range(req_steps):
        if int(actor["action_points"]) <= 0:
            break
        actor["action_points"] = int(actor["action_points"]) - 1
        ap_spent += 1
        next_pos = min(t_len, pos + 1)
        hz = hazards.get(str(next_pos))
        if isinstance(hz, Mapping):
            skill_key = str(hz.get("skill_key") or "")
            if hazard_skill_value is not None:
                step_skill = int(hazard_skill_value)
            elif hazard_skill_resolver is not None and skill_key:
                step_skill = int(hazard_skill_resolver(skill_key))
            else:
                step_skill = default_hazard_skill
            effective_skill = max(1, min(99, step_skill))
            roll = int(hazard_roll) if hazard_roll is not None else dice_rng.roll_die(100)
            if not 1 <= roll <= 100:
                raise ValueError("d100 roll must be between 1 and 100")
            verdict = coc_success_level(roll, effective_skill)
            req_rank = check_verdict.REQUIRED_RANK.get(str(hz.get("difficulty") or "regular"), 1)
            passed = (check_verdict.rank(verdict) or 0) >= req_rank
            hazard_event = {
                "slot": next_pos,
                "label": hz["label"],
                "skill_key": hz.get("skill_key", ""),
                "roll": roll,
                "verdict": verdict,
                "passed": passed,
            }
            hazards_triggered.append(hazard_event)
            if not passed:
                extra_delay = max(0, int(hz.get("delay_steps", 1)) - 1)
                if extra_delay > 0:
                    deduct = min(int(actor["action_points"]), extra_delay)
                    actor["action_points"] = int(actor["action_points"]) - deduct
                    ap_spent += deduct
                # Failed hazard blocks forward progress at this slot.
                break
        pos = next_pos
        if pos >= t_len:
            break

    actor["position"] = pos

    # Evaluate escape, capture, or mixed resolution on the same encounter state.
    pursuers = [p for p in participants.values() if p["role"] == "pursuer"]
    quarries = [p for p in participants.values() if p["role"] == "quarry"]
    caught_ids: list[str] = []
    if actor["role"] == "quarry" and pos >= t_len:
        actor["status"] = "escaped"
        actor["action_points"] = 0
    elif actor["role"] == "pursuer":
        for q in quarries:
            if q["status"] == "active" and pos >= int(q["position"]):
                q["status"] = "caught"
                q["action_points"] = 0
                caught_ids.append(str(q["actor_id"]))

    if not pursuers:
        chase["outcome"] = "quarry_escaped"
        chase["active"] = False
        chase["current_actor_id"] = None
    elif quarries and all(q["status"] != "active" for q in quarries):
        if all(q["status"] == "escaped" for q in quarries):
            chase["outcome"] = "quarry_escaped"
        elif all(q["status"] == "caught" for q in quarries):
            chase["outcome"] = "pursuer_caught"
        else:
            chase["outcome"] = "partial_escape"
        chase["active"] = False
        chase["current_actor_id"] = None

    ap_after_move = int(actor["action_points"])
    round_replenished = False
    if chase["active"] and (ap_after_move <= 0 or not _is_active_runner(actor)):
        next_actor, round_replenished = _advance_chase_turn(chase, acted_id=actor_id)
    else:
        next_actor = chase.get("current_actor_id")

    event = {
        "ok": True,
        "kind": "move",
        "round": round_num,
        "actor_id": actor_id,
        "from_position": from_pos,
        "new_position": pos,
        "ap_spent": ap_spent,
        "action_points_remaining": ap_after_move,
        "hazard": hazard_event,
        "hazards_triggered": hazards_triggered,
        "caught_ids": caught_ids,
        "outcome": chase["outcome"],
        "active": chase["active"],
        "next_actor_id": next_actor,
        "next_round": chase["round"],
        "round_replenished": round_replenished,
    }
    chase.setdefault("log", []).append(event)
    return deepcopy(event)


def pass_chase_turn(coc_state: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
    """End the current runner's turn for this round and advance (replenishing on round wrap)."""
    chase = coc_state.get("chase")
    if not isinstance(chase, dict) or not chase.get("active"):
        raise ValueError("no active chase")
    normalize_chase_state(chase)
    participants = chase.get("participants") or {}
    actor = participants.get(actor_id)
    if not isinstance(actor, dict):
        raise ValueError(f"unknown chase participant: {actor_id}")
    if not _is_active_runner(actor):
        return {"ok": False, "reason": "participant_inactive", "status": actor.get("status")}
    current_id = _sync_current_runner(chase)
    if not current_id:
        return {"ok": False, "reason": "no_active_runner"}
    if actor_id != current_id:
        return {
            "ok": False,
            "reason": "not_actor_turn",
            "current_actor_id": current_id,
        }
    round_num = int(chase.get("round", 1))
    actor["action_points"] = 0
    next_actor, round_replenished = _advance_chase_turn(chase, acted_id=actor_id)
    event = {
        "ok": True,
        "kind": "pass",
        "round": round_num,
        "actor_id": actor_id,
        "new_position": int(actor["position"]),
        "outcome": chase["outcome"],
        "active": chase["active"],
        "next_actor_id": next_actor,
        "next_round": chase["round"],
        "round_replenished": round_replenished,
    }
    chase.setdefault("log", []).append(event)
    return deepcopy(event)


def end_chase(coc_state: dict[str, Any]) -> dict[str, Any]:
    chase = coc_state.get("chase")
    if isinstance(chase, dict):
        chase["active"] = False
        chase["current_actor_id"] = None
        if chase.get("outcome") == "ongoing":
            chase["outcome"] = "ended_manually"
        return deepcopy(chase)
    return {"active": False, "outcome": "none"}
