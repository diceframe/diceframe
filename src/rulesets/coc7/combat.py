"""Authoritative CoC 7e Combat mechanics (Stage D).

Implements 02-Roadmap.md §4 & §8:
- DEX initiative order (+50 DEX order bonus for ready firearms).
- Melee opposed checks: Fight Back (attacker wins tie) vs Dodge (defender wins tie).
- Firearms: single/burst, ammo tracking, malfunction threshold, Extreme/Critical impale.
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
        dex = int(raw.get("dex", 50))
        firearm_ready = bool(raw.get("firearm_ready", False))
        eff_dex = dex + (50 if firearm_ready else 0)
        max_hp = max(1, int(raw.get("max_hp", 10)))
        hp = max(0, min(max_hp, int(raw.get("hp", max_hp))))
        roster[cid] = {
            "actor_id": cid,
            "name": str(raw.get("name") or cid),
            "side": str(raw.get("side") or "player"),
            "dex": dex,
            "effective_dex": eff_dex,
            "firearm_ready": firearm_ready,
            "hp": hp,
            "max_hp": max_hp,
            "major_wound": bool(raw.get("major_wound", False)),
            "unconscious": bool(raw.get("unconscious", False)),
            "dying": bool(raw.get("dying", False)),
            "dead": bool(raw.get("dead", False)),
            "stabilized": False,
            "ammo": int(raw.get("ammo", 6)) if raw.get("ammo") is not None else 6,
            "malfunction": int(raw.get("malfunction", 100)) if raw.get("malfunction") is not None else 100,
            "jammed": False,
        }
        order_pairs.append((eff_dex, cid))

    order_pairs.sort(key=lambda pair: (-pair[0], pair[1]))
    combat = {
        "combat_id": f"cbt_{uuid.uuid4().hex[:12]}",
        "active": True,
        "round": 1,
        "turn_order": [cid for _, cid in order_pairs],
        "turn_index": 0,
        "participants": roster,
        "log": [],
        "started_at": datetime.now(timezone.utc).isoformat(),
    }
    coc_state["combat"] = combat
    return deepcopy(combat)


def apply_damage(
    combat: dict[str, Any],
    target_id: str,
    damage: int,
    *,
    con_value: int = 50,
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
            con_passed = rolled_con <= int(con_value)
            con_check = {"roll": rolled_con, "threshold": int(con_value), "passed": con_passed}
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


def _incapacitated(actor: Mapping[str, Any]) -> bool:
    return int(actor["hp"]) <= 0 or any(actor.get(k) for k in ("dead", "dying", "unconscious"))


def resolve_melee_exchange(
    coc_state: dict[str, Any],
    *,
    attacker_id: str,
    defender_id: str,
    attacker_skill: int,
    defender_skill: int,
    defense_mode: str = "fight_back",
    attacker_roll: int | None = None,
    defender_roll: int | None = None,
    attacker_damage: int = 4,
    defender_damage: int = 3,
    con_value: int = 50,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """Resolve one CoC 7e melee opposed exchange (Fight Back vs Dodge)."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    participants = combat["participants"]
    if attacker_id not in participants or defender_id not in participants or attacker_id == defender_id:
        raise ValueError("invalid combatants")
    if _incapacitated(participants[attacker_id]):
        return {"ok": False, "reason": "attacker_incapacitated"}
    can_defend = not _incapacitated(participants[defender_id])
    mode = str(defense_mode or "fight_back").strip().casefold()
    if mode not in {"fight_back", "dodge"}:
        raise ValueError(f"unsupported defense_mode: {defense_mode!r}")

    a_roll = int(attacker_roll) if attacker_roll is not None else dice_rng.roll_die(100)
    d_roll = (int(defender_roll) if defender_roll is not None else dice_rng.roll_die(100)) if can_defend else None
    if not 1 <= a_roll <= 100 or (d_roll is not None and not 1 <= d_roll <= 100):
        raise ValueError("d100 roll must be between 1 and 100")
    a_verdict = coc_success_level(a_roll, max(1, min(99, int(attacker_skill))))
    d_verdict = coc_success_level(d_roll, max(1, min(99, int(defender_skill)))) if d_roll is not None else None
    a_rank = _level_rank(a_verdict)
    d_rank = _level_rank(d_verdict) if d_verdict else 0

    a_ok = check_verdict.is_success(a_verdict)
    d_ok = bool(d_verdict and check_verdict.is_success(d_verdict))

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
            damage_report = apply_damage(combat, defender_id, attacker_damage, con_value=con_value, con_roll=con_roll)
    else:
        # Fight Back: attacker wins on equal OR higher success level; defender counters ONLY on strictly higher!
        if a_ok and (not d_ok or a_rank >= d_rank):
            winner = "attacker"
            damage_report = apply_damage(combat, defender_id, attacker_damage, con_value=con_value, con_roll=con_roll)
        elif d_ok:
            winner = "defender_counter"
            damage_report = apply_damage(combat, attacker_id, defender_damage, con_value=con_value, con_roll=con_roll)

    entry = {
        "kind": "melee",
        "attacker_id": attacker_id,
        "defender_id": defender_id,
        "defense_mode": mode,
        "attacker_roll": a_roll,
        "attacker_verdict": a_verdict,
        "defender_roll": d_roll,
        "defender_verdict": d_verdict,
        "winner": winner,
        "damage_report": damage_report,
    }
    combat.setdefault("log", []).append(entry)
    return deepcopy(entry)


def resolve_firearm_attack(
    coc_state: dict[str, Any],
    *,
    attacker_id: str,
    defender_id: str,
    firearm_skill: int,
    roll_value: int | None = None,
    base_damage: int = 8,
    max_weapon_damage: int = 10,
    shots: int = 1,
    con_value: int = 50,
    con_roll: int | None = None,
) -> dict[str, Any]:
    """Resolve a CoC 7e firearm attack with ammo consumption, malfunction check, and impale."""
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    participants = combat.get("participants") or {}
    attacker = participants.get(attacker_id)
    if not isinstance(attacker, dict):
        raise ValueError(f"unknown attacker: {attacker_id}")
    if not isinstance(participants.get(defender_id), dict):
        raise ValueError(f"unknown defender: {defender_id}")
    if attacker_id == defender_id:
        raise ValueError("invalid combatants")
    if _incapacitated(attacker):
        return {"ok": False, "reason": "attacker_incapacitated"}
    if attacker.get("jammed"):
        return {"ok": False, "reason": "weapon_jammed"}
    shot_count = max(1, int(shots))
    if int(attacker.get("ammo", 0)) < shot_count:
        return {"ok": False, "reason": "out_of_ammo"}
    roll = int(roll_value) if roll_value is not None else dice_rng.roll_die(100)
    if not 1 <= roll <= 100:
        raise ValueError("d100 roll must be between 1 and 100")

    attacker["ammo"] = int(attacker["ammo"]) - shot_count
    malfunction_threshold = int(attacker.get("malfunction", 100))
    if roll >= malfunction_threshold:
        attacker["jammed"] = True
        entry = {
            "ok": True,
            "kind": "firearm",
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
        return deepcopy(entry)

    verdict = coc_success_level(roll, max(1, min(99, int(firearm_skill))))
    hit = check_verdict.is_success(verdict)
    impaled = verdict in {check_verdict.EXTREME_SUCCESS, check_verdict.CRITICAL_SUCCESS}
    damage_report = None
    if hit:
        total_dmg = int(base_damage) + (int(max_weapon_damage) if impaled else 0)
        damage_report = apply_damage(combat, defender_id, total_dmg, con_value=con_value, con_roll=con_roll)

    entry = {
        "ok": True,
        "kind": "firearm",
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
    return deepcopy(entry)


def stabilize_dying(coc_state: dict[str, Any], *, target_id: str, check_passed: bool) -> dict[str, Any]:
    combat = coc_state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    target = (combat.get("participants") or {}).get(target_id)
    if not isinstance(target, dict):
        raise ValueError(f"unknown target: {target_id}")
    if target.get("dead"):
        return {"ok": False, "reason": "target_dead"}
    if check_passed and target.get("dying"):
        target["dying"] = False
        target["stabilized"] = True
        target["hp"] = max(1, int(target["hp"]))
    return {"ok": True, "target": deepcopy(target)}


def finish_combat_encounter(coc_state: dict[str, Any]) -> dict[str, Any]:
    combat = coc_state.get("combat")
    if isinstance(combat, dict):
        combat["active"] = False
        return deepcopy(combat)
    return {"active": False}
