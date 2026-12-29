"""Authoritative CoC 7e Combat mechanics (Stage D + turn/defense state machine).

Implements 02-Roadmap.md §4 & §8 and Issue #1515:
- DEX initiative order (+50 DEX order bonus for ready firearms), enforced server-side.
- Two-step melee flow: active attacker declares attack -> defender responds with
  Fight Back (attacker wins tie) or Dodge (defender wins tie).
- Firearms: single/burst, ammo tracking, malfunction threshold, Extreme/Critical impale,
  plus explicit Clear Jam and Reload turn actions.
- Damage, Major Wound (>= max_hp // 2), Unconscious, Dying (hp == 0 with Major Wound),
  Instant Death (single blow >= max_hp), and First Aid / Medicine stabilization.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.engine import check_verdict, dice_rng
from src.engine.dice_rules_coc import coc_success_level


def _level_rank(verdict: str) -> int:
    r = check_verdict.rank(verdict)
    return int(r) if r is not None else 0


def _incapacitated(actor: Mapping[str, Any]) -> bool:
    return int(actor.get("hp", 0)) <= 0 or any(actor.get(k) for k in ("dead", "dying", "unconscious"))


def _eligible_for_turn(actor: Mapping[str, Any]) -> bool:
    return not _incapacitated(actor)


def _sync_current_actor(combat: dict[str, Any]) -> str | None:
    """Ensure ``turn_index`` and ``current_actor_id`` point to an eligible actor."""
    order = combat.get("turn_order") or []
    participants = combat.get("participants") or {}
    if not combat.get("active") or not order:
        combat["current_actor_id"] = None
        return None
    idx = max(0, int(combat.get("turn_index", 0)))
    while idx < len(order):
        cid = str(order[idx])
        actor = participants.get(cid)
        if isinstance(actor, Mapping) and _eligible_for_turn(actor):
            combat["turn_index"] = idx
            combat["current_actor_id"] = cid
            return cid
        idx += 1
    # Wrap to next round if earlier actors in the order are eligible.
    for new_idx, raw_cid in enumerate(order):
        cid = str(raw_cid)
        actor = participants.get(cid)
        if isinstance(actor, Mapping) and _eligible_for_turn(actor):
            combat["round"] = int(combat.get("round", 1)) + 1
            combat["acted_this_round"] = []
            combat["turn_index"] = new_idx
            combat["current_actor_id"] = cid
            return cid
    combat["current_actor_id"] = None
    return None


def _advance_combat_turn(combat: dict[str, Any], acted_id: str | None = None) -> str | None:
    """Advance combat initiative to the next eligible actor, wrapping rounds cleanly."""
    order = combat.get("turn_order") or []
    participants = combat.get("participants") or {}
    if not combat.get("active") or not order:
        combat["current_actor_id"] = None
        return None
    acted = list(combat.get("acted_this_round") or [])
    current = acted_id or combat.get("current_actor_id")
    if current and current not in acted:
        acted.append(str(current))
    combat["acted_this_round"] = acted

    start_idx = max(0, int(combat.get("turn_index", 0))) + 1
    for idx in range(start_idx, len(order)):
        cid = str(order[idx])
        actor = participants.get(cid)
        if isinstance(actor, Mapping) and _eligible_for_turn(actor):
            combat["turn_index"] = idx
            combat["current_actor_id"] = cid
            return cid

    # New round!
    combat["round"] = int(combat.get("round", 1)) + 1
    combat["acted_this_round"] = []
    for idx, raw_cid in enumerate(order):
        cid = str(raw_cid)
        actor = participants.get(cid)
        if isinstance(actor, Mapping) and _eligible_for_turn(actor):
            combat["turn_index"] = idx
            combat["current_actor_id"] = cid
            return cid

    combat["current_actor_id"] = None
    return None


def start_combat(
    coc_state: dict[str, Any],
    participants: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Start a CoC 7e encounter sorted by effective DEX (+50 for ready firearms)."""
    if len(participants) < 2:
        raise ValueError("combat requires at least 2 participants")
    roster: dict[str, dict[str, Any]] = {}
    order_pairs: list[tuple[int, str]] = []
    for raw in participants:
        if not isinstance(raw, Mapping):
            raise ValueError("each participant must be an object")
        cid = str(raw.get("actor_id") or "").strip()
        if not cid or cid in roster:
            raise ValueError(f"invalid or duplicate actor_id: {cid!r}")
        dex = max(1, min(99, int(raw.get("dex", 50))))
        con = max(1, min(99, int(raw.get("con", 50))))
        firearm_ready = bool(raw.get("firearm_ready", False))
        eff_dex = dex + (50 if firearm_ready else 0)
        max_hp = max(1, int(raw.get("max_hp", 10)))
        hp = max(0, min(max_hp, int(raw.get("hp", max_hp))))
        ammo = max(0, int(raw.get("ammo", 6))) if raw.get("ammo") is not None else 6
        max_ammo = max(ammo, int(raw.get("max_ammo", max(ammo, 6) if ammo > 0 else 0)))
        melee_skill = max(1, min(99, int(raw.get("melee_skill", 50))))
        dodge_skill = max(1, min(99, int(raw.get("dodge_skill", max(1, dex // 2)))))
        firearm_skill = max(1, min(99, int(raw.get("firearm_skill", 50))))
        first_aid_skill = max(1, min(99, int(raw.get("first_aid_skill", 30))))
        roster[cid] = {
            "actor_id": cid,
            "name": str(raw.get("name") or cid),
            "side": str(raw.get("side") or "player"),
            "dex": dex,
            "con": con,
            "effective_dex": eff_dex,
            "firearm_ready": firearm_ready,
            "hp": hp,
            "max_hp": max_hp,
            "major_wound": bool(raw.get("major_wound", False)),
            "unconscious": bool(raw.get("unconscious", False)),
            "dying": bool(raw.get("dying", False)),
            "dead": bool(raw.get("dead", False)),
            "stabilized": False,
            "ammo": ammo,
            "max_ammo": max_ammo,
            "malfunction": max(2, min(100, int(raw.get("malfunction", 100)))) if raw.get("malfunction") is not None else 100,
            "jammed": bool(raw.get("jammed", False)),
            "melee_skill": melee_skill,
            "dodge_skill": dodge_skill,
            "firearm_skill": firearm_skill,
            "first_aid_skill": first_aid_skill,
        }
        order_pairs.append((eff_dex, cid))

    order_pairs.sort(key=lambda pair: (-pair[0], pair[1]))
    turn_order = [cid for _, cid in order_pairs]
    combat: dict[str, Any] = {
        "combat_id": f"cbt_{uuid.uuid4().hex[:12]}",
        "active": True,
        "round": 1,
        "turn_order": turn_order,
        "turn_index": 0,
        "current_actor_id": turn_order[0],
        "acted_this_round": [],
        "pending_defense": None,
        "outcome": "ongoing",
        "participants": roster,
        "log": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    _sync_current_actor(combat)
    coc_state["combat"] = combat
    return deepcopy(combat)


def normalize_combat_state(combat: dict[str, Any]) -> dict[str, Any]:
    """Backfill turn/ammo fields on legacy combat saves and skip incapacitated actors."""
    participants = combat.get("participants")
    if not isinstance(participants, dict):
        participants = {}
        combat["participants"] = participants

    for cid, p in participants.items():
        if not isinstance(p, dict):
            continue
        p.setdefault("actor_id", str(cid))
        dex = max(1, min(99, int(p.get("dex", 50))))
        p.setdefault("dex", dex)
        p.setdefault("con", 50)
        p.setdefault("effective_dex", dex + (50 if p.get("firearm_ready") else 0))
        ammo = max(0, int(p.get("ammo", 0))) if p.get("ammo") is not None else 0
        p["ammo"] = ammo
        if p.get("max_ammo") is None:
            p["max_ammo"] = max(ammo, 6) if ammo > 0 else 0
        p.setdefault("melee_skill", 50)
        p.setdefault("dodge_skill", max(1, dex // 2))
        p.setdefault("firearm_skill", 50)
        p.setdefault("first_aid_skill", 30)

    if not combat.get("turn_order") and participants:
        order_pairs = [
            (
                int(p.get("effective_dex", int(p.get("dex", 50)) + (50 if p.get("firearm_ready") else 0))),
                str(cid),
            )
            for cid, p in participants.items()
            if isinstance(p, Mapping)
        ]
        order_pairs.sort(key=lambda pair: (-pair[0], pair[1]))
        combat["turn_order"] = [cid for _, cid in order_pairs]
        combat["turn_index"] = 0

    combat.setdefault("round", 1)
    combat.setdefault("turn_index", 0)
    combat.setdefault("acted_this_round", [])
    combat.setdefault("pending_defense", None)
    combat.setdefault("outcome", "ongoing" if combat.get("active") else "ended_manually")

    if combat.get("active"):
        if not isinstance(combat.get("pending_defense"), Mapping) or not combat.get("current_actor_id"):
            _sync_current_actor(combat)
    else:
        combat.setdefault("current_actor_id", None)
    return combat


def available_combat_actions(
    combat: Mapping[str, Any] | None,
    viewer_id: str,
    *,
    is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Compute server-authoritative available combat actions for one viewer."""
    if not isinstance(combat, Mapping) or not combat.get("active"):
        return []
    work = normalize_combat_state(deepcopy(dict(combat)))
    participants = work.get("participants")
    if not isinstance(participants, Mapping):
        return []

    pending = work.get("pending_defense")
    if isinstance(pending, Mapping):
        defender_id = str(pending.get("defender_id") or "")
        if not defender_id:
            return []
        if is_gm or (viewer_id and viewer_id == defender_id):
            return [{
                "action": "combat_defend",
                "actor_id": defender_id,
                "attack_id": str(pending.get("attack_id") or ""),
                "attacker_id": str(pending.get("attacker_id") or ""),
                "modes": ["fight_back", "dodge"],
            }]
        return []

    current_id = str(work.get("current_actor_id") or "")
    if not current_id:
        return []
    if not is_gm and viewer_id != current_id:
        return []
    actor = participants.get(current_id)
    if not isinstance(actor, Mapping) or _incapacitated(actor):
        return []

    targets = [
        cid for cid, p in participants.items()
        if cid != current_id and isinstance(p, Mapping) and not p.get("dead")
    ]
    dying_targets = [
        cid for cid, p in participants.items()
        if isinstance(p, Mapping) and p.get("dying") and not p.get("dead")
    ]

    actions: list[dict[str, Any]] = []
    if targets:
        actions.append({
            "action": "combat_melee",
            "actor_id": current_id,
            "targets": targets,
        })
        if not actor.get("jammed") and int(actor.get("ammo", 0)) > 0:
            actions.append({
                "action": "combat_firearm",
                "actor_id": current_id,
                "targets": targets,
                "ammo": int(actor.get("ammo", 0)),
            })
    if actor.get("jammed"):
        actions.append({
            "action": "combat_clear_jam",
            "actor_id": current_id,
        })
    elif int(actor.get("max_ammo", 0)) > 0 and int(actor.get("ammo", 0)) < int(actor.get("max_ammo", 0)):
        actions.append({
            "action": "combat_reload",
            "actor_id": current_id,
            "ammo": int(actor.get("ammo", 0)),
            "max_ammo": int(actor.get("max_ammo", 0)),
        })
    if dying_targets:
        actions.append({
            "action": "combat_stabilize",
            "actor_id": current_id,
            "targets": dying_targets,
        })
    actions.append({
        "action": "combat_pass",
        "actor_id": current_id,
    })
    return actions


def apply_damage(
    combat: dict[str, Any],
    target_id: str,
    damage: int,
    *,
    con_value: int | None = None,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """Apply CoC 7e damage with Major Wound, Unconscious, Dying, and Instant Death rules."""
    target = (combat.get("participants") or {}).get(target_id)
    if not isinstance(target, dict):
        raise ValueError(f"unknown combatant: {target_id}")
    if target.get("dead"):
        return {
            "target_id": target_id,
            "damage": max(0, int(damage)),
            "before_hp": int(target["hp"]),
            "after_hp": int(target["hp"]),
            "major_wound_triggered": False,
            "major_wound": bool(target.get("major_wound", True)),
            "unconscious": True,
            "dying": False,
            "dead": True,
            "con_check": None,
        }
    dmg = max(0, int(damage))
    max_hp = max(1, int(target["max_hp"]))
    before_hp = int(target["hp"])
    after_hp = max(0, before_hp - dmg)
    target["hp"] = after_hp

    effective_con = int(con_value) if con_value is not None else int(target.get("con", 50))
    instant_death = dmg >= max_hp
    major_wound_triggered = dmg >= (max_hp // 2) and dmg > 0
    con_check: dict[str, Any] | None = None

    if instant_death:
        target["hp"] = 0
        target["major_wound"] = True
        target["unconscious"] = True
        target["dying"] = False
        target["dead"] = True
    else:
        if major_wound_triggered:
            target["major_wound"] = True
            rolled_con = int(con_roll) if con_roll is not None else dice_rng.roll_die(100)
            if not 1 <= rolled_con <= 100:
                raise ValueError("d100 roll must be between 1 and 100")
            con_passed = rolled_con <= effective_con
            con_check = {"roll": rolled_con, "threshold": effective_con, "passed": con_passed}
            if not con_passed:
                target["unconscious"] = True
        if after_hp == 0:
            target["unconscious"] = True
            if target["major_wound"]:
                target["dying"] = True
                target["stabilized"] = False

    return {
        "target_id": target_id,
        "damage": dmg,
        "before_hp": before_hp,
        "after_hp": target["hp"],
        "major_wound_triggered": major_wound_triggered,
        "major_wound": target["major_wound"],
        "unconscious": target["unconscious"],
        "dying": target["dying"],
        "dead": target["dead"],
        "con_check": con_check,
    }


def _require_turn_owner(combat: dict[str, Any], actor_id: str) -> dict[str, Any] | None:
    if isinstance(combat.get("pending_defense"), Mapping):
        return {
            "ok": False,
            "reason": "defense_pending",
            "pending_defense": deepcopy(combat["pending_defense"]),
        }
    current_id = _sync_current_actor(combat)
    if not current_id:
        return {"ok": False, "reason": "no_eligible_actor"}
    if actor_id != current_id:
        return {
            "ok": False,
            "reason": "not_actor_turn",
            "current_actor_id": current_id,
        }
    return None


def declare_melee_attack(
    coc_state: dict[str, Any],
    *,
    attacker_id: str,
    defender_id: str,
    attacker_skill: int | None = None,
    attacker_roll: int | None = None,
    attacker_damage: int = 4,
    con_value: int | None = None,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """Declare a melee attack on the attacker's turn.

    If the defender is conscious, stages ``pending_defense`` so the defender (or KP
    for an NPC) explicitly chooses Fight Back or Dodge. If the defender is
    incapacitated, resolves immediately and advances the turn.
    """
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    participants = combat.get("participants") or {}
    if attacker_id not in participants or defender_id not in participants or attacker_id == defender_id:
        raise ValueError("invalid combatants")
    if _incapacitated(participants[attacker_id]):
        return {"ok": False, "reason": "attacker_incapacitated"}
    blocked = _require_turn_owner(combat, attacker_id)
    if blocked is not None:
        return blocked
    defender = participants[defender_id]
    if defender.get("dead"):
        return {"ok": False, "reason": "target_dead"}

    a_skill = max(1, min(99, int(attacker_skill if attacker_skill is not None else participants[attacker_id].get("melee_skill", 50))))
    a_roll = int(attacker_roll) if attacker_roll is not None else dice_rng.roll_die(100)
    if not 1 <= a_roll <= 100:
        raise ValueError("d100 roll must be between 1 and 100")
    a_verdict = coc_success_level(a_roll, a_skill)
    a_ok = check_verdict.is_success(a_verdict)
    dmg = max(0, int(attacker_damage))
    round_num = int(combat.get("round", 1))

    if _incapacitated(defender):
        damage_report = (
            apply_damage(combat, defender_id, dmg, con_value=con_value, con_roll=con_roll)
            if a_ok
            else None
        )
        entry = {
            "ok": True,
            "kind": "melee",
            "round": round_num,
            "attacker_id": attacker_id,
            "defender_id": defender_id,
            "defense_mode": "none",
            "attacker_roll": a_roll,
            "attacker_verdict": a_verdict,
            "defender_roll": None,
            "defender_verdict": None,
            "winner": "attacker" if a_ok else "none",
            "damage_report": damage_report,
            "awaiting_defense": False,
        }
        combat.setdefault("log", []).append(entry)
        next_actor = _advance_combat_turn(combat, acted_id=attacker_id)
        entry["next_actor_id"] = next_actor
        entry["next_round"] = combat["round"]
        return deepcopy(entry)

    pending = {
        "attack_id": f"atk_{uuid.uuid4().hex[:10]}",
        "round": round_num,
        "attacker_id": attacker_id,
        "defender_id": defender_id,
        "attacker_skill": a_skill,
        "attacker_roll": a_roll,
        "attacker_verdict": a_verdict,
        "attacker_damage": dmg,
    }
    combat["pending_defense"] = pending
    return {
        "ok": True,
        "kind": "melee_declared",
        "round": round_num,
        "awaiting_defense": True,
        "pending_defense": deepcopy(pending),
    }


def respond_melee_defense(
    coc_state: dict[str, Any],
    *,
    defender_id: str,
    defense_mode: str = "fight_back",
    defender_skill: int | None = None,
    defender_roll: int | None = None,
    defender_damage: int = 3,
    con_value: int | None = None,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """Resolve a pending melee attack with the defender's Fight Back or Dodge choice."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    pending = combat.get("pending_defense")
    if not isinstance(pending, Mapping):
        return {"ok": False, "reason": "no_pending_defense"}
    expected_defender = str(pending.get("defender_id") or "")
    if defender_id != expected_defender:
        return {"ok": False, "reason": "not_defender", "defender_id": expected_defender}

    mode = str(defense_mode or "fight_back").strip().casefold()
    if mode not in {"fight_back", "dodge"}:
        raise ValueError(f"unsupported defense_mode: {defense_mode!r}")

    participants = combat.get("participants") or {}
    attacker_id = str(pending.get("attacker_id") or "")
    defender = participants.get(defender_id)
    attacker = participants.get(attacker_id)
    if not isinstance(defender, dict) or not isinstance(attacker, dict):
        raise ValueError("invalid combatants")

    default_skill = int(defender.get("dodge_skill", 25)) if mode == "dodge" else int(defender.get("melee_skill", 50))
    d_skill = max(1, min(99, int(defender_skill if defender_skill is not None else default_skill)))
    d_roll = int(defender_roll) if defender_roll is not None else dice_rng.roll_die(100)
    if not 1 <= d_roll <= 100:
        raise ValueError("d100 roll must be between 1 and 100")

    a_roll = int(pending["attacker_roll"])
    a_verdict = str(pending["attacker_verdict"])
    d_verdict = coc_success_level(d_roll, d_skill)
    a_rank = _level_rank(a_verdict)
    d_rank = _level_rank(d_verdict)
    a_ok = check_verdict.is_success(a_verdict)
    d_ok = check_verdict.is_success(d_verdict)

    a_damage = max(0, int(pending.get("attacker_damage", 4)))
    d_damage = max(0, int(defender_damage))
    round_num = int(pending.get("round", combat.get("round", 1)))

    winner = "none"
    damage_report: dict[str, Any] | None = None
    if not a_ok and not d_ok:
        winner = "none"
    elif mode == "dodge":
        # Defender wins Dodge on equal OR higher success level.
        if d_ok and (not a_ok or d_rank >= a_rank):
            winner = "defender_dodged"
        elif a_ok:
            winner = "attacker"
            damage_report = apply_damage(combat, defender_id, a_damage, con_value=con_value, con_roll=con_roll)
    else:
        # Fight Back: attacker wins on equal OR higher success level; defender counters ONLY on strictly higher!
        if a_ok and (not d_ok or a_rank >= d_rank):
            winner = "attacker"
            damage_report = apply_damage(combat, defender_id, a_damage, con_value=con_value, con_roll=con_roll)
        elif d_ok:
            winner = "defender_counter"
            damage_report = apply_damage(combat, attacker_id, d_damage, con_value=con_value, con_roll=con_roll)

    combat["pending_defense"] = None
    entry = {
        "ok": True,
        "kind": "melee",
        "round": round_num,
        "attacker_id": attacker_id,
        "defender_id": defender_id,
        "defense_mode": mode,
        "attacker_roll": a_roll,
        "attacker_verdict": a_verdict,
        "defender_roll": d_roll,
        "defender_verdict": d_verdict,
        "winner": winner,
        "damage_report": damage_report,
        "awaiting_defense": False,
    }
    combat.setdefault("log", []).append(entry)
    next_actor = _advance_combat_turn(combat, acted_id=attacker_id)
    entry["next_actor_id"] = next_actor
    entry["next_round"] = combat["round"]
    return deepcopy(entry)


def resolve_melee_exchange(
    coc_state: dict[str, Any],
    *,
    attacker_id: str,
    defender_id: str,
    attacker_skill: int | None = None,
    defender_skill: int | None = None,
    defense_mode: str = "fight_back",
    attacker_roll: int | None = None,
    defender_roll: int | None = None,
    attacker_damage: int = 4,
    defender_damage: int = 3,
    con_value: int | None = None,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """One-shot CoC 7e melee opposed exchange enforcing turn order (declare + defend)."""
    mode = str(defense_mode or "fight_back").strip().casefold()
    if mode not in {"fight_back", "dodge"}:
        raise ValueError(f"unsupported defense_mode: {defense_mode!r}")
    declared = declare_melee_attack(
        coc_state,
        attacker_id=attacker_id,
        defender_id=defender_id,
        attacker_skill=attacker_skill,
        attacker_roll=attacker_roll,
        attacker_damage=attacker_damage,
        con_value=con_value,
        con_roll=con_roll,
    )
    if declared.get("ok") is False or not declared.get("awaiting_defense"):
        return declared
    return respond_melee_defense(
        coc_state,
        defender_id=defender_id,
        defense_mode=mode,
        defender_skill=defender_skill,
        defender_roll=defender_roll,
        defender_damage=defender_damage,
        con_value=con_value,
        con_roll=con_roll,
    )


def resolve_firearm_attack(
    coc_state: dict[str, Any],
    *,
    attacker_id: str,
    defender_id: str,
    firearm_skill: int | None = None,
    roll_value: int | None = None,
    base_damage: int = 8,
    max_weapon_damage: int = 10,
    shots: int = 1,
    con_value: int | None = None,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """Resolve a CoC 7e firearm attack on the attacker's turn."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    participants = combat.get("participants") or {}
    attacker = participants.get(attacker_id)
    if not isinstance(attacker, dict):
        raise ValueError(f"unknown attacker: {attacker_id}")
    defender = participants.get(defender_id)
    if not isinstance(defender, dict):
        raise ValueError(f"unknown defender: {defender_id}")
    if attacker_id == defender_id:
        raise ValueError("invalid combatants")
    if _incapacitated(attacker):
        return {"ok": False, "reason": "attacker_incapacitated"}
    blocked = _require_turn_owner(combat, attacker_id)
    if blocked is not None:
        return blocked
    if defender.get("dead"):
        return {"ok": False, "reason": "target_dead"}
    if attacker.get("jammed"):
        return {"ok": False, "reason": "weapon_jammed"}
    shot_count = max(1, int(shots))
    if int(attacker.get("ammo", 0)) < shot_count:
        return {"ok": False, "reason": "out_of_ammo"}
    roll = int(roll_value) if roll_value is not None else dice_rng.roll_die(100)
    if not 1 <= roll <= 100:
        raise ValueError("d100 roll must be between 1 and 100")

    f_skill = max(1, min(99, int(firearm_skill if firearm_skill is not None else attacker.get("firearm_skill", 50))))
    round_num = int(combat.get("round", 1))
    attacker["ammo"] = int(attacker["ammo"]) - shot_count
    malfunction_threshold = int(attacker.get("malfunction", 100))
    if roll >= malfunction_threshold:
        attacker["jammed"] = True
        entry: dict[str, Any] = {
            "ok": True,
            "kind": "firearm",
            "round": round_num,
            "attacker_id": attacker_id,
            "defender_id": defender_id,
            "roll": roll,
            "verdict": check_verdict.CRITICAL_FAILURE,
            "malfunctioned": True,
            "hit": False,
            "impaled": False,
            "ammo_remaining": attacker["ammo"],
            "damage_report": None,
        }
        combat.setdefault("log", []).append(entry)
        next_actor = _advance_combat_turn(combat, acted_id=attacker_id)
        entry["next_actor_id"] = next_actor
        entry["next_round"] = combat["round"]
        return deepcopy(entry)

    verdict = coc_success_level(roll, f_skill)
    hit = check_verdict.is_success(verdict)
    impaled = verdict in {check_verdict.EXTREME_SUCCESS, check_verdict.CRITICAL_SUCCESS}
    damage_report = None
    if hit:
        total_dmg = max(0, int(base_damage)) + (max(0, int(max_weapon_damage)) if impaled else 0)
        damage_report = apply_damage(combat, defender_id, total_dmg, con_value=con_value, con_roll=con_roll)

    entry = {
        "ok": True,
        "kind": "firearm",
        "round": round_num,
        "attacker_id": attacker_id,
        "defender_id": defender_id,
        "roll": roll,
        "verdict": verdict,
        "malfunctioned": False,
        "hit": hit,
        "impaled": impaled,
        "ammo_remaining": attacker["ammo"],
        "damage_report": damage_report,
    }
    combat.setdefault("log", []).append(entry)
    next_actor = _advance_combat_turn(combat, acted_id=attacker_id)
    entry["next_actor_id"] = next_actor
    entry["next_round"] = combat["round"]
    return deepcopy(entry)


def clear_weapon_jam(coc_state: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
    """Spend the current actor's turn to clear a jammed firearm."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    actor = (combat.get("participants") or {}).get(actor_id)
    if not isinstance(actor, dict):
        raise ValueError(f"unknown combatant: {actor_id}")
    if _incapacitated(actor):
        return {"ok": False, "reason": "attacker_incapacitated"}
    blocked = _require_turn_owner(combat, actor_id)
    if blocked is not None:
        return blocked
    if not actor.get("jammed"):
        return {"ok": False, "reason": "weapon_not_jammed"}
    round_num = int(combat.get("round", 1))
    actor["jammed"] = False
    entry: dict[str, Any] = {
        "ok": True,
        "kind": "clear_jam",
        "round": round_num,
        "actor_id": actor_id,
    }
    combat.setdefault("log", []).append(entry)
    entry["next_actor_id"] = _advance_combat_turn(combat, acted_id=actor_id)
    entry["next_round"] = combat["round"]
    return deepcopy(entry)


def reload_weapon(coc_state: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
    """Spend the current actor's turn to reload their firearm to max_ammo."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    actor = (combat.get("participants") or {}).get(actor_id)
    if not isinstance(actor, dict):
        raise ValueError(f"unknown combatant: {actor_id}")
    if _incapacitated(actor):
        return {"ok": False, "reason": "attacker_incapacitated"}
    blocked = _require_turn_owner(combat, actor_id)
    if blocked is not None:
        return blocked
    max_ammo = int(actor.get("max_ammo", 0))
    if max_ammo <= 0 or int(actor.get("ammo", 0)) >= max_ammo:
        return {"ok": False, "reason": "reload_not_needed"}
    round_num = int(combat.get("round", 1))
    actor["ammo"] = max_ammo
    entry: dict[str, Any] = {
        "ok": True,
        "kind": "reload",
        "round": round_num,
        "actor_id": actor_id,
        "ammo_remaining": max_ammo,
    }
    combat.setdefault("log", []).append(entry)
    entry["next_actor_id"] = _advance_combat_turn(combat, acted_id=actor_id)
    entry["next_round"] = combat["round"]
    return deepcopy(entry)


def pass_combat_turn(coc_state: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
    """Pass/hold the current actor's turn and advance initiative."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    actor = (combat.get("participants") or {}).get(actor_id)
    if not isinstance(actor, dict):
        raise ValueError(f"unknown combatant: {actor_id}")
    if _incapacitated(actor):
        return {"ok": False, "reason": "attacker_incapacitated"}
    blocked = _require_turn_owner(combat, actor_id)
    if blocked is not None:
        return blocked
    round_num = int(combat.get("round", 1))
    entry: dict[str, Any] = {
        "ok": True,
        "kind": "pass",
        "round": round_num,
        "actor_id": actor_id,
    }
    combat.setdefault("log", []).append(entry)
    entry["next_actor_id"] = _advance_combat_turn(combat, acted_id=actor_id)
    entry["next_round"] = combat["round"]
    return deepcopy(entry)


def stabilize_dying(
    coc_state: dict[str, Any],
    *,
    target_id: str,
    check_passed: bool | None = None,
    actor_id: str | None = None,
    skill_value: int | None = None,
    roll_value: int | None = None,
) -> dict[str, Any]:
    """Attempt First Aid / Medicine stabilization on a dying combatant."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    normalize_combat_state(combat)
    participants = combat.get("participants") or {}
    target = participants.get(target_id)
    if not isinstance(target, dict):
        raise ValueError(f"unknown target: {target_id}")
    if target.get("dead"):
        return {"ok": False, "reason": "target_dead"}
    if not target.get("dying"):
        return {"ok": False, "reason": "target_not_dying"}
    if actor_id is not None:
        actor = participants.get(actor_id)
        if not isinstance(actor, dict):
            raise ValueError(f"unknown combatant: {actor_id}")
        if _incapacitated(actor):
            return {"ok": False, "reason": "attacker_incapacitated"}
        blocked = _require_turn_owner(combat, actor_id)
        if blocked is not None:
            return blocked

    roll_used: int | None = None
    verdict: str | None = None
    if check_passed is None:
        actor_ref = participants.get(actor_id or "") if actor_id else None
        default_fa = int(actor_ref.get("first_aid_skill", 30)) if isinstance(actor_ref, Mapping) else 30
        fa_skill = max(1, min(99, int(skill_value if skill_value is not None else default_fa)))
        roll_used = int(roll_value) if roll_value is not None else dice_rng.roll_die(100)
        if not 1 <= roll_used <= 100:
            raise ValueError("d100 roll must be between 1 and 100")
        verdict = coc_success_level(roll_used, fa_skill)
        passed = check_verdict.is_success(verdict)
    else:
        passed = bool(check_passed)

    round_num = int(combat.get("round", 1))
    if passed and target.get("dying"):
        target["dying"] = False
        target["stabilized"] = True
        target["hp"] = max(1, int(target["hp"]))
    entry: dict[str, Any] = {
        "ok": True,
        "kind": "stabilize",
        "round": round_num,
        "actor_id": actor_id or combat.get("current_actor_id") or "",
        "target_id": target_id,
        "passed": passed,
        "roll": roll_used,
        "verdict": verdict,
        "target": deepcopy(target),
    }
    combat.setdefault("log", []).append(entry)
    if actor_id is not None:
        entry["next_actor_id"] = _advance_combat_turn(combat, acted_id=actor_id)
        entry["next_round"] = combat["round"]
    return deepcopy(entry)


def finish_combat_encounter(coc_state: dict[str, Any]) -> dict[str, Any]:
    combat = coc_state.get("combat")
    if isinstance(combat, dict):
        combat["active"] = False
        combat["pending_defense"] = None
        combat["current_actor_id"] = None
        if combat.get("outcome") in (None, "", "ongoing"):
            combat["outcome"] = "ended_manually"
        return deepcopy(combat)
    return {"active": False, "outcome": "none"}
