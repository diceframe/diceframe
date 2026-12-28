"""CoC 7e On-Foot & Vehicle Chase Engine (Stage D).

Implements 02-Roadmap.md §4 & §8:
- Relative location slot track (``0..track_length``) with optional hazards/barriers.
- Movement action points derived from MOV vs slowest participant (``1 + (mov - min_mov)``).
- Supports on-foot and vehicle chases (Drive Auto / Pilot hazard checks).
- Deterministic capture / escape victory resolution and clean exit teardown.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.engine import check_verdict, dice_rng
from src.engine.dice_rules_coc import coc_success_level


def start_chase(
    coc_state: dict[str, Any],
    *,
    mode: str = "on_foot",
    track_length: int = 8,
    participants: Sequence[Mapping[str, Any]],
    hazards: Mapping[int | str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Initialize a CoC 7e chase track with MOV-derived action points and hazards."""
    clean_mode = str(mode or "on_foot").strip().casefold()
    if clean_mode not in {"on_foot", "vehicle"}:
        raise ValueError(f"unsupported chase mode: {mode!r}")
    t_len = max(3, int(track_length))
    if len(participants) < 2:
        raise ValueError("chase requires at least 2 participants")

    roster: dict[str, dict[str, Any]] = {}
    mov_values: list[int] = []
    for raw in participants:
        if not isinstance(raw, Mapping):
            raise ValueError("participant must be an object")
        pid = str(raw.get("actor_id") or "").strip()
        role = str(raw.get("role") or "quarry").strip().casefold()
        if not pid or pid in roster or role not in {"pursuer", "quarry"}:
            raise ValueError(f"invalid chase participant: {pid!r} ({role!r})")
        mov = max(1, int(raw.get("mov", 8)))
        pos = max(0, min(t_len, int(raw.get("position", 0 if role == "pursuer" else 2))))
        mov_values.append(mov)
        roster[pid] = {
            "actor_id": pid,
            "name": str(raw.get("name") or pid),
            "role": role,
            "mov": mov,
            "position": pos,
            "action_points": 1,
            "status": "active",
        }

    min_mov = min(mov_values)
    for entry in roster.values():
        entry["action_points"] = 1 + max(0, int(entry["mov"]) - min_mov)

    clean_hazards: dict[str, dict[str, Any]] = {}
    for slot_key, hspec in (hazards or {}).items():
        if not isinstance(hspec, Mapping):
            continue
        clean_hazards[str(int(slot_key))] = {
            "label": str(hspec.get("label") or "barrier"),
            "skill_key": str(hspec.get("skill_key") or ("drive_auto" if clean_mode == "vehicle" else "climb")),
            "difficulty": str(hspec.get("difficulty") or "regular"),
            "delay_steps": max(1, int(hspec.get("delay_steps", 1))),
        }

    chase = {
        "chase_id": f"chs_{uuid.uuid4().hex[:12]}",
        "active": True,
        "mode": clean_mode,
        "track_length": t_len,
        "round": 1,
        "participants": roster,
        "hazards": clean_hazards,
        "outcome": "ongoing",
        "log": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    coc_state["chase"] = chase
    return deepcopy(chase)


def move_chase_participant(
    coc_state: dict[str, Any],
    *,
    actor_id: str,
    steps: int = 1,
    hazard_skill_value: int = 50,
    hazard_roll: int | None = None,
) -> dict[str, Any]:
    """Advance one participant along the chase track, resolving hazards and victory conditions."""
    chase = coc_state.get("chase")
    if not isinstance(chase, dict) or not chase.get("active"):
        raise ValueError("no active chase")
    actor = (chase.get("participants") or {}).get(actor_id)
    if not isinstance(actor, dict):
        raise ValueError(f"unknown chase participant: {actor_id}")
    if actor.get("status") != "active":
        raise ValueError(f"chase participant is no longer active: {actor_id}")
    req_steps = max(1, int(steps))
    max_ap = max(1, int(actor.get("action_points", 1)))
    effective_steps = min(req_steps, max_ap)

    hazard_event: dict[str, Any] | None = None
    pos = int(actor["position"])
    t_len = int(chase["track_length"])
    hazards = chase.get("hazards") or {}

    for _ in range(effective_steps):
        next_pos = min(t_len, pos + 1)
        hz = hazards.get(str(next_pos))
        if isinstance(hz, Mapping):
            roll = int(hazard_roll) if hazard_roll is not None else dice_rng.roll_die(100)
            verdict = coc_success_level(roll, max(1, min(99, int(hazard_skill_value))))
            req_rank = check_verdict.REQUIRED_RANK.get(str(hz.get("difficulty") or "regular"), 1)
            passed = (check_verdict.rank(verdict) or 0) >= req_rank
            hazard_event = {
                "slot": next_pos,
                "label": hz["label"],
                "roll": roll,
                "verdict": verdict,
                "passed": passed,
            }
            if not passed:
                # Failed hazard blocks forward progress at this slot.
                break
        pos = next_pos
        if pos >= t_len:
            break

    actor["position"] = pos

    # Check escape, capture, or mixed resolution (never deadlock when all quarries finish).
    pursuers = [p for p in chase["participants"].values() if p["role"] == "pursuer"]
    quarries = [p for p in chase["participants"].values() if p["role"] == "quarry"]
    if actor["role"] == "quarry" and pos >= t_len:
        actor["status"] = "escaped"
    elif actor["role"] == "pursuer":
        for q in quarries:
            if q["status"] == "active" and pos >= int(q["position"]):
                q["status"] = "caught"

    if not pursuers:
        chase["outcome"] = "quarry_escaped"
        chase["active"] = False
    elif quarries and all(q["status"] != "active" for q in quarries):
        if all(q["status"] == "escaped" for q in quarries):
            chase["outcome"] = "quarry_escaped"
        elif all(q["status"] == "caught" for q in quarries):
            chase["outcome"] = "pursuer_caught"
        else:
            chase["outcome"] = "partial_escape"
        chase["active"] = False

    event = {
        "actor_id": actor_id,
        "new_position": pos,
        "hazard": hazard_event,
        "outcome": chase["outcome"],
        "active": chase["active"],
    }
    chase.setdefault("log", []).append(event)
    return deepcopy(event)


def end_chase(coc_state: dict[str, Any]) -> dict[str, Any]:
    chase = coc_state.get("chase")
    if isinstance(chase, dict):
        chase["active"] = False
        if chase.get("outcome") == "ongoing":
            chase["outcome"] = "ended_manually"
        return deepcopy(chase)
    return {"active": False, "outcome": "none"}
