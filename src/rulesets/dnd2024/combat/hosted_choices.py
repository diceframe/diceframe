"""Finite D&D intents; a hosted model chooses an ID, never authors mechanics."""
from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import combat_transcript, ruleset_runtime
from src.engine.player_control import is_ai_controlled
from src.localization.messages import t
from src.rulesets.dnd2024.narrative_profile import narrative_profile_excerpt


def hosted_intent_choices(engine: Any, instance: Any, uid: str, *, limit: int = 48) -> list[dict]:
    if not is_ai_controlled(instance, uid):
        return []
    fallback = engine.next_automatic_intent(instance)
    actor = f"player:{uid}"
    if not fallback or fallback.get("actor_id") != actor:
        return []
    # A required death save is compulsory; bonus actions/movement remain choices.
    if fallback["type"] == "death_save":
        return [fallback]
    base = {key: fallback[key] for key in ("submitted_by", "actor_id", "expected_version")}
    options: list[dict] = [deepcopy(fallback)]

    def add(kind: str, **fields: Any) -> None:
        if len(options) >= limit:
            return
        candidate = {**base, "type": kind, **fields,
                     "intent_id": f"hosted:{instance.run_id}:{base['expected_version']}:{actor}:{len(options)}"}
        if engine.validate_intent(instance, candidate).get("ok"):
            options.append(candidate)

    # Always retain an explicit way to end the turn before expanding targets.
    for kind in ("end_turn", "dodge", "disengage", "dash", "hide"):
        add(kind)
    for action in engine.available_intents(instance, uid):
        kind = action["type"]
        if kind == "attack":
            for weapon in action.get("weapons", []):
                for target in action.get("targets", []):
                    add(kind, weapon_ref=weapon["weapon_ref"], target_id=target["actor_id"])
        elif kind == "stabilize":
            for target in action.get("targets", []):
                add(kind, target_id=target["actor_id"])
        elif kind == "cast_spell":
            for spell in action.get("spells", []):
                for level in spell.get("available_slot_levels", []):
                    # 三档：`None` = 这个法术没有落点自由度（非区域 / 点名型 /
                    # `origin_mode: self` 的球），照旧按目标枚举；`[]` = 有自由度
                    # 但当前没有一个安全选法，**不给任何选项**——退回按目标会让圈
                    # 回落到锚点，照样罩住友军。非空 = 候选，会转的形状（锥、线、
                    # 贴面立方）给的就是 `{"direction_deg": …}`。
                    placements = engine.area_placements(
                        instance, str(base["actor_id"]), str(spell["spell_ref"]),
                    )
                    if placements is None:
                        for target in action.get("targets", []):
                            add(
                                kind, spell_ref=spell["spell_ref"],
                                slot_level=level, target_ids=[target["actor_id"]],
                            )
                        continue
                    for placement in placements:
                        add(
                            kind, spell_ref=spell["spell_ref"],
                            slot_level=level, **placement,
                        )
        elif kind == "class_capability":
            for target in action.get("targets", [{}]):
                add(kind, capability_id=action["capability_id"], **({"target_id": target["actor_id"]} if target else {}))
        elif kind == "move":
            movement = int(action["movement_remaining"])
            state = ruleset_runtime.read_state(instance)
            combat = state.get("combat") if isinstance(state, Mapping) else None
            if isinstance(combat, Mapping) and combat.get("position_mode") == "grid":
                from src.rulesets.dnd2024.combat.terrain import reachable_cells

                cells = reachable_cells(combat, actor, budget_ft=movement, instance=instance)
                for (tx, ty), _cost in sorted(cells.items()):
                    if len(options) >= limit:
                        break
                    add(kind, target_cell={"x": int(tx), "y": int(ty)})
            else:
                for distance in dict.fromkeys((5, -5, movement, -movement)):
                    add(kind, distance=distance)
    # Deduplicate equivalent operations while keeping the safe fallback first.
    result, seen = [], set()
    for intent in options:
        signature = repr(sorted((key, value) for key, value in intent.items() if key != "intent_id"))
        if signature not in seen:
            seen.add(signature)
            result.append(intent)
    return result


_HEALTH_NOTE_KEY = "rulesets.dnd2024.play.combat_narration.health_frail"
_ATTACK_KINDS = frozenset({"attack", "spell_attack", "opportunity_attack"})


def _json_len(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False))


def _defense(value: Any) -> str:
    text = str(value or "")
    if not text:
        return "none"
    if text.startswith("statblock:immune") or text.startswith("item_immunity:"):
        return "immunity"
    if text.startswith("statblock:vulnerable"):
        return "vulnerability"
    return "resistance"


def _health_band(actor: Mapping[str, Any]) -> str:
    conditions = actor.get("conditions") if isinstance(actor.get("conditions"), Mapping) else {}
    if actor.get("is_dead") or "dead" in conditions:
        return "dead"
    hp = int(actor.get("hp") or 0)
    if hp <= 0:
        return "downed"
    max_hp = int(actor.get("max_hp") or 0)
    if max_hp > 0 and hp * 2 <= max_hp:
        return "bloodied"
    return "healthy"


def _condition_ids(actor: Mapping[str, Any]) -> list[str]:
    conditions = actor.get("conditions") if isinstance(actor.get("conditions"), Mapping) else {}
    return sorted(str(key) for key in conditions)


def _view_actors(view: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    rows = view.get("actors") if isinstance(view.get("actors"), list) else []
    return {
        str(row.get("actor_id")): dict(row)
        for row in rows
        if isinstance(row, Mapping) and row.get("actor_id")
    }


def _own_temp_hp(instance: Any, uid: str) -> int:
    sheet = (getattr(instance, "players", {}) or {}).get(uid) or {}
    if not isinstance(sheet, Mapping):
        return 0
    sheet = sheet.get("character_sheet")
    if not isinstance(sheet, Mapping):
        return 0
    canonical = sheet.get("ruleset_character")
    resources = canonical.get("resources") if isinstance(canonical, Mapping) else None
    value = resources.get("temp_hp") if isinstance(resources, Mapping) else sheet.get("temp_hp")
    return int(value or 0) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def _compact_resources(rows: Any) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if not isinstance(rows, list):
        return result
    for row in rows:
        if not isinstance(row, Mapping) or not row.get("id"):
            continue
        result.append({
            "id": str(row.get("id")),
            "current": int(row.get("current") or 0),
            "maximum": int(row.get("maximum") or 0),
        })
    return result


def _self_status(actor: Mapping[str, Any], uid: str, temp_hp: int) -> dict[str, Any]:
    status: dict[str, Any] = {
        "actor_id": str(actor.get("actor_id") or f"player:{uid}"),
        "name": str(actor.get("name") or uid)[:40],
        "hp": int(actor.get("hp") or 0),
        "max_hp": int(actor.get("max_hp") or 0),
        "temp_hp": temp_hp,
        "conditions": _condition_ids(actor),
        "position": actor.get("position"),
    }
    concentration = actor.get("concentration")
    if concentration:
        status["concentration"] = deepcopy(concentration)
    resources = _compact_resources(actor.get("class_resources"))
    if resources:
        status["class_resources"] = resources
    death_saves = actor.get("death_saves")
    if isinstance(death_saves, Mapping) and death_saves:
        status["death_saves"] = deepcopy(dict(death_saves))
    while _json_len(status) > 300 and status.get("class_resources"):
        status["class_resources"].pop()
        if not status["class_resources"]:
            status.pop("class_resources", None)
    if _json_len(status) > 300:
        status["name"] = status["name"][:16]
    return status


def _others_status(
    actors: Mapping[str, Mapping[str, Any]], self_actor_id: str, locale: str,
) -> list[dict[str, Any]]:
    note = t(_HEALTH_NOTE_KEY, locale)
    result: list[dict[str, Any]] = []
    for actor_id in sorted(actors):
        if actor_id == self_actor_id:
            continue
        actor = actors[actor_id]
        band = _health_band(actor)
        row: dict[str, Any] = {
            "actor_id": actor_id,
            "name": str(actor.get("name") or actor_id)[:40],
            "side": str(actor.get("side") or ("enemy" if actor_id.startswith("enemy:") else "party")),
            "health": band,
            "conditions": _condition_ids(actor),
            "position": actor.get("position"),
        }
        hp = int(actor.get("hp") or 0)
        max_hp = int(actor.get("max_hp") or 0)
        if band == "bloodied" and max_hp > 0 and hp * 4 <= max_hp:
            row["health_note"] = note
        if _json_len(row) > 160:
            row.pop("health_note", None)
        if _json_len(row) > 120:
            row["name"] = row["name"][:20]
        result.append(row)
    while len(result) > 1 and _json_len(result) > 800:
        result.pop()
    return result


def _glossary(
    engine: Any, actors: Mapping[str, Mapping[str, Any]], self_actor_id: str,
) -> dict[str, dict[str, str]]:
    ids: list[str] = []
    meta_by_id: dict[str, Mapping[str, Any]] = {}
    for actor_id in [self_actor_id, *sorted(actors)]:
        actor = actors.get(actor_id)
        if not actor:
            continue
        conditions = actor.get("conditions") if isinstance(actor.get("conditions"), Mapping) else {}
        for condition_id in _condition_ids(actor):
            if condition_id not in ids:
                ids.append(condition_id)
                if isinstance(conditions.get(condition_id), Mapping):
                    meta_by_id[condition_id] = conditions[condition_id]
    glossary: dict[str, dict[str, str]] = {}
    for condition_id in ids[:16]:
        entry = None
        condition = engine.catalog.condition_definition(condition_id)
        if isinstance(condition, Mapping):
            entry = {"name": str(condition.get("name") or condition_id), "summary": str(condition.get("summary") or "")}
        else:
            meta = meta_by_id.get(condition_id) or {}
            name = str(meta.get("name") or meta.get("label") or meta.get("source") or condition_id)
            entry = {"name": name[:60], "summary": ""}
        glossary[condition_id] = entry
        while len(glossary) > 1 and _json_len(glossary) > 1200:
            glossary.popitem()
    return glossary


def _damage_payload(event: Mapping[str, Any]) -> dict[str, Any]:
    if event.get("conceal_damage"):
        return {"masked": True}
    rolls = [
        int(item) for item in event.get("rolls") or []
        if isinstance(item, (int, float)) and not isinstance(item, bool)
    ]
    applied = abs(int(event.get("delta") or event.get("amount") or 0))
    total = sum(rolls) if rolls else applied
    return {
        "dice": str(event.get("dice") or event.get("damage_dice") or ""),
        "rolls": rolls,
        "total": total,
        "type": str(event.get("damage_type") or ""),
        "defense": _defense(event.get("resistance")),
        "applied": applied,
    }


def _combat_batches(instance: Any) -> list[Mapping[str, Any]]:
    ledger = list(ruleset_runtime.read_event_ledger(instance) or [])
    start = 0
    for index in range(len(ledger) - 1, -1, -1):
        row = ledger[index]
        if not isinstance(row, Mapping):
            continue
        events = row.get("events") or []
        if str(row.get("intent_type") or "") == "combat.start" or any(
            isinstance(event, Mapping) and event.get("type") == "dnd2024.combat.started"
            for event in events
        ):
            start = index
            break
    return [row for row in ledger[start:] if isinstance(row, Mapping)]


def _pair_damage(
    events: list[Mapping[str, Any]], start: int, target_id: str, used: set[int],
) -> Mapping[str, Any] | None:
    for index in [*range(start, len(events)), *range(0, start)]:
        if index in used:
            continue
        event = events[index]
        if event.get("type") != "resource.changed" or str(event.get("resource") or "") != "hp":
            continue
        if str(event.get("target_id") or "") != target_id:
            continue
        used.add(index)
        return event
    return None


def _pair_condition(events: list[Mapping[str, Any]], target_id: str) -> str:
    for event in events:
        if event.get("type") == "condition.applied" and str(event.get("target_id") or "") == target_id:
            return str(event.get("condition") or "")
    return ""


def _settlements(instance: Any) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    position = 0
    round_number = 0
    turn_index = 0
    for batch in _combat_batches(instance):
        events = [event for event in batch.get("events") or [] if isinstance(event, Mapping)]
        batch_actor = next((
            str(event.get("actor_id") or "")
            for event in events
            if event.get("type") == "intent.submitted"
        ), "")
        used: set[int] = set()
        for index, event in enumerate(events):
            kind = str(event.get("type") or "")
            if event.get("round") is not None:
                round_number = int(event.get("round") or round_number)
            if event.get("turn_index") is not None:
                turn_index = int(event.get("turn_index") or turn_index)
            if kind == "dnd2024.turn.advanced":
                round_number = int(event.get("round") or round_number)
                turn_index = int(event.get("turn_index") or turn_index)
                records.append({
                    "_meta": "turn", "pos": position, "round": round_number,
                    "turn_index": turn_index, "actor": str(event.get("actor_id") or ""),
                    "previous": str(event.get("previous_actor_id") or ""),
                })
                position += 1
                continue
            base = {"pos": position, "round": round_number, "turn_index": turn_index}
            if kind == "check.resolved" and str(event.get("kind") or "") in _ATTACK_KINDS:
                target_id = str(event.get("target_id") or "")
                damage_event = _pair_damage(events, index + 1, target_id, used)
                records.append({
                    **base, "kind": "attack",
                    "actor": str(event.get("actor_id") or "") or batch_actor,
                    "target": target_id,
                    "d20": int(event.get("natural") or 0),
                    "modifier": (
                        int(event.get("modifier") or 0)
                        + int(event.get("check_bonus") or 0)
                        - int(event.get("check_penalty") or 0)
                    ),
                    "total": event.get("total"),
                    "hit": bool(event.get("success")),
                    "critical": bool(event.get("critical")),
                    "damage": _damage_payload(damage_event) if damage_event is not None else None,
                })
                position += 1
                continue
            if kind == "check.resolved" and str(event.get("kind") or "") == "saving_throw":
                target_id = str(event.get("actor_id") or "")
                damage_event = _pair_damage(events, index + 1, target_id, used)
                records.append({
                    **base, "kind": "save",
                    "source": str(event.get("source_actor_id") or "") or batch_actor,
                    "target": target_id,
                    "ability": str(event.get("ability") or ""),
                    "dc": event.get("target"),
                    "d20": int(event.get("natural") or 0),
                    "modifier": (
                        int(event.get("modifier") or 0)
                        + int(event.get("check_bonus") or 0)
                        + int(event.get("aura_bonus") or 0)
                        - int(event.get("check_penalty") or 0)
                    ),
                    "total": event.get("total"),
                    "success": bool(event.get("success")),
                    "auto_failed": bool(event.get("auto_failed")),
                    "auto_succeeded": bool(event.get("auto_succeeded")),
                    "condition": _pair_condition(events, target_id),
                    "damage": _damage_payload(damage_event) if damage_event is not None else None,
                })
                position += 1
                continue
            if kind == "resource.changed" and str(event.get("resource") or "") == "hp":
                if index in used:
                    continue
                delta = int(event.get("delta") or 0)
                amount = abs(int(event.get("amount") or delta or 0))
                healing = bool(event.get("healing")) or delta > 0
                if healing:
                    records.append({
                        **base, "kind": "heal",
                        "source": str(event.get("source_actor_id") or "") or batch_actor,
                        "target": str(event.get("target_id") or ""),
                        "requested": int(event.get("requested") or amount),
                        "applied": amount,
                    })
                else:
                    payload = _damage_payload(event)
                    records.append({
                        **base, "kind": "damage",
                        "source": str(event.get("source_actor_id") or "") or batch_actor,
                        "target": str(event.get("target_id") or ""),
                        "damage": payload,
                        "masked": bool(payload.get("masked")),
                    })
                position += 1
                continue
            if kind == "condition.applied":
                records.append({
                    **base, "kind": "condition",
                    "source": str(event.get("actor_id") or "") or batch_actor,
                    "target": str(event.get("target_id") or event.get("actor_id") or ""),
                    "condition": str(event.get("condition") or ""),
                    "applied": True,
                })
                position += 1
                continue
            if kind == "condition.removed":
                records.append({
                    **base, "kind": "condition",
                    "source": str(event.get("actor_id") or "") or batch_actor,
                    "target": str(event.get("target_id") or event.get("actor_id") or ""),
                    "condition": str(event.get("condition") or ""),
                    "applied": True,
                    "removed": True,
                })
                position += 1
                continue
            if kind == "dnd2024.combat.message" and event.get("condition") and not event.get("actor_id"):
                records.append({
                    **base, "kind": "condition",
                    "source": batch_actor,
                    "target": str(event.get("target_id") or ""),
                    "condition": str(event.get("condition") or ""),
                    "applied": False,
                    "blocked": str(
                        event.get("blocked_by_feature") or event.get("blocked_by_aura")
                        or event.get("blocked_condition") or "immune"
                    ),
                })
                position += 1
                continue
            if kind == "dnd2024.spell.cast":
                records.append({
                    **base, "kind": "spell",
                    "actor": str(event.get("actor_id") or "") or batch_actor,
                    "spell_ref": str(event.get("spell_ref") or ""),
                    "targets": [str(item) for item in event.get("target_ids") or [] if str(item)],
                })
                position += 1
                continue
            if kind == "dnd2024.death_save.resolved":
                records.append({
                    **base, "kind": "death_save",
                    "actor": str(event.get("actor_id") or "") or batch_actor,
                    "successes": int(event.get("successes") or 0),
                    "failures": int(event.get("failures") or 0),
                    "stable": bool(event.get("stable")),
                    "dead": bool(event.get("dead")),
                })
                position += 1
    return records


def _name_for(
    actor_id: str, actors: Mapping[str, Mapping[str, Any]], instance: Any,
) -> str:
    actor = actors.get(actor_id)
    if actor and actor.get("name"):
        return str(actor["name"])
    if actor_id.startswith("player:"):
        uid = actor_id.removeprefix("player:")
        player = (getattr(instance, "players", {}) or {}).get(uid) or {}
        return str(player.get("character_name") or uid) if isinstance(player, Mapping) else uid
    return actor_id


def _feedback_records(
    records: list[dict[str, Any]], own_start: int, self_actor: str, actors: Mapping[str, Mapping[str, Any]],
    instance: Any,
) -> list[dict[str, Any]]:
    output: list[dict[str, Any]] = []
    for record in records:
        if "_meta" in record or record["pos"] <= own_start:
            continue
        kind = record["kind"]
        target = str(record.get("target") or "")
        source = str(record.get("source") or record.get("actor") or "")
        if kind == "attack":
            if source != self_actor:
                continue
            item: dict[str, Any] = {
                "kind": "attack_result",
                "target": _name_for(target, actors, instance),
                "roll": {
                    "d20": record["d20"], "modifier": record["modifier"],
                    "total": record["total"], "hit": record["hit"],
                    "critical": record["critical"],
                },
                "target_health": _health_band(actors.get(target, {})),
            }
            if record.get("damage"):
                item["damage"] = record["damage"]
            if item["target_health"] in {"downed", "dead"}:
                item["target_downed"] = True
            output.append(item)
        elif kind == "save":
            roll = {
                "d20": record["d20"], "modifier": record["modifier"],
                "total": record["total"], "success": record["success"],
            }
            outcome = "half" if record["success"] and record.get("damage") and not record["damage"].get("masked") else ("none" if record["success"] else "full")
            if record.get("condition"):
                outcome = "condition"
            if source == self_actor:
                item = {
                    "kind": "save_result",
                    "target": _name_for(target, actors, instance),
                    "ability": record["ability"], "dc": record["dc"], "roll": roll,
                    "outcome": outcome,
                }
                if record.get("auto_failed"):
                    item["auto_failed"] = True
                if record.get("auto_succeeded"):
                    item["auto_succeeded"] = True
                if record.get("damage"):
                    item["damage"] = record["damage"]
                output.append(item)
            elif target == self_actor:
                item = {
                    "kind": "save_result_self",
                    "ability": record["ability"], "dc": record["dc"], "roll": roll,
                    "outcome": outcome,
                }
                if record.get("damage"):
                    item["damage"] = record["damage"]
                output.append(item)
        elif kind == "damage" and target == self_actor:
            item = {
                "kind": "damage_taken",
                "from": _name_for(source, actors, instance),
                "damage": record["damage"],
            }
            output.append(item)
        elif kind == "condition" and (source == self_actor or target == self_actor):
            item = {
                "kind": "condition_result",
                "target": _name_for(target, actors, instance),
                "condition": record["condition"],
                "applied": bool(record.get("applied")),
            }
            if record.get("blocked"):
                item["blocked"] = record["blocked"]
            output.append(item)
        elif kind == "heal" and (source == self_actor or target == self_actor):
            output.append({
                "kind": "heal_result",
                "target": _name_for(target, actors, instance),
                "requested": record["requested"],
                "applied": record["applied"],
            })
    bounded = output[-3:]
    while len(bounded) > 1 and _json_len(bounded) > 600:
        bounded.pop(0)
    return bounded


def _public_record(record: dict[str, Any], actors: Mapping[str, Mapping[str, Any]], instance: Any) -> dict[str, Any]:
    kind = record["kind"]
    target = str(record.get("target") or "")
    source = str(record.get("source") or record.get("actor") or "")
    if kind == "attack":
        item = {
            "kind": "attack_result",
            "actor": _name_for(source, actors, instance),
            "target": _name_for(target, actors, instance),
            "d20": record["d20"], "modifier": record["modifier"], "total": record["total"],
            "hit": record["hit"], "critical": record["critical"],
            "target_health": _health_band(actors.get(target, {})),
        }
        if record.get("damage"):
            item["damage"] = record["damage"]
        return item
    if kind == "save":
        item = {
            "kind": "save_result",
            "source": _name_for(source, actors, instance),
            "target": _name_for(target, actors, instance),
            "ability": record["ability"], "dc": record["dc"],
            "d20": record["d20"], "modifier": record["modifier"],
            "total": record["total"], "success": record["success"],
        }
        if record.get("auto_failed"):
            item["auto_failed"] = True
        if record.get("auto_succeeded"):
            item["auto_succeeded"] = True
        if record.get("condition"):
            item["outcome"] = "condition"
        elif record.get("damage"):
            item["damage"] = record["damage"]
            item["outcome"] = "half" if record["success"] and not record["damage"].get("masked") else ("none" if record["success"] else "full")
        else:
            item["outcome"] = "none" if record["success"] else "full"
        return item
    if kind == "damage":
        return {
            "kind": "damage_result",
            "actor": _name_for(source, actors, instance),
            "target": _name_for(target, actors, instance),
            "damage": record["damage"],
        }
    if kind == "heal":
        return {
            "kind": "heal_result",
            "actor": _name_for(source, actors, instance),
            "target": _name_for(target, actors, instance),
            "applied": record["applied"],
        }
    if kind == "condition":
        item = {
            "kind": "condition_result",
            "actor": _name_for(source, actors, instance),
            "target": _name_for(target, actors, instance),
            "condition": record["condition"],
            "applied": bool(record.get("applied")),
        }
        if record.get("blocked"):
            item["blocked"] = record["blocked"]
        return item
    if kind == "spell":
        return {
            "kind": "spell_cast",
            "actor": _name_for(source, actors, instance),
            "spell_ref": record["spell_ref"],
            "targets": [_name_for(item, actors, instance) for item in record.get("targets") or []],
        }
    return {
        "kind": "death_save",
        "actor": _name_for(source, actors, instance),
        "successes": record["successes"], "failures": record["failures"],
        "stable": record["stable"], "dead": record["dead"],
    }


def _since_records(
    records: list[dict[str, Any]], since_start: int, actors: Mapping[str, Mapping[str, Any]],
    instance: Any,
) -> list[dict[str, Any]]:
    public = [
        _public_record(record, actors, instance)
        for record in records
        if "_meta" not in record and record["pos"] > since_start
    ]
    bounded = public[-8:]
    while len(bounded) > 1 and _json_len(bounded) > 800:
        bounded.pop(0)
    return bounded


def _known_targets(
    records: list[dict[str, Any]], actors: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    targets: dict[str, dict[str, Any]] = {}

    def bucket(actor_id: str) -> dict[str, Any]:
        return targets.setdefault(actor_id, {"damage_defenses": {}, "save_bonus": {}})

    for record in records:
        if "_meta" in record:
            continue
        if record["kind"] in {"attack", "damage"} and not record.get("masked"):
            source = str(record.get("source") or record.get("actor") or "")
            damage = record.get("damage") or {}
            defense = str(damage.get("defense") or "none")
            if source.startswith("player:") and defense != "none" and not damage.get("masked"):
                damage_type = str(damage.get("type") or "")
                target = str(record.get("target") or "")
                if damage_type and target:
                    bucket(target)["damage_defenses"][damage_type] = defense
        elif record["kind"] in {"save"} and not record.get("masked"):
            target = str(record.get("target") or "")
            ability = str(record.get("ability") or "")
            if target and ability and not target.startswith("player:"):
                bucket(target)["save_bonus"][ability] = int(record.get("modifier") or 0)
    for value in targets.values():
        for key in ("damage_defenses", "save_bonus"):
            rows = value[key]
            while len(rows) > 8:
                rows.pop(next(iter(rows)))
        while len(value["damage_defenses"]) + len(value["save_bonus"]) > 8:
            if value["save_bonus"]:
                value["save_bonus"].pop(next(iter(value["save_bonus"])))
            else:
                value["damage_defenses"].pop(next(iter(value["damage_defenses"])))
    ordered = {key: targets[key] for key in sorted(targets)[:8] if targets[key]["damage_defenses"] or targets[key]["save_bonus"]}
    while len(ordered) > 1 and _json_len(ordered) > 600:
        ordered.popitem()
    return ordered


def hosted_intent_context(engine: Any, instance: Any, seat_uid: str) -> dict[str, Any]:
    """Table-visible combat perception for one hosted player seat (read-only)."""

    if not hosted_intent_choices(engine, instance, seat_uid):
        return {}
    locale = str(getattr(instance, "language", "") or "")
    combat = engine.gameplay_view(instance)["combat"]
    actors = _view_actors(combat)
    self_actor_id = f"player:{seat_uid}"
    own = actors.get(self_actor_id) or {}
    context: dict[str, Any] = {
        "battlefield": {
            key: deepcopy(combat.get(key))
            for key in ("status", "round", "current_actor_id", "initiative", "position_mode", "economy")
        },
    }
    sheet = ((getattr(instance, "players", {}) or {}).get(seat_uid) or {}).get("character_sheet")
    profile = narrative_profile_excerpt(sheet) if isinstance(sheet, Mapping) else {}
    if profile:
        context["ACTOR_PROFILE"] = profile
    context["SELF_STATUS"] = _self_status(own, seat_uid, _own_temp_hp(instance, seat_uid))
    others = _others_status(actors, self_actor_id, locale)
    if others:
        context["OTHERS"] = others
    glossary = _glossary(engine, actors, self_actor_id)
    if glossary:
        context["STATUS_GLOSSARY"] = glossary
    records = _settlements(instance)
    own_start = -1
    since_start = -1
    for record in records:
        if record.get("_meta") != "turn":
            continue
        if record.get("actor") == self_actor_id:
            own_start = int(record["pos"])
        if record.get("previous") == self_actor_id:
            since_start = int(record["pos"])
    feedback = _feedback_records(records, own_start, self_actor_id, actors, instance)
    if feedback:
        context["ACTION_FEEDBACK"] = feedback
    since = _since_records(records, since_start, actors, instance)
    if since:
        context["SINCE_YOUR_LAST_TURN"] = since
    known = _known_targets(records, actors)
    if known:
        context["KNOWN_TARGETS"] = known
    dialogue = combat_transcript.recent(instance)
    if dialogue:
        context["RECENT_DIALOGUE"] = dialogue
    return context
