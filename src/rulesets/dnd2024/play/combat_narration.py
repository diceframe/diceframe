"""Deterministic narration facts for an authoritative encounter that ended.

Only the closing batch produces anything: ongoing combat batches stay out of
the public story log and out of the narrator context (players read the
existing presentation feed instead).  The projection is ruleset-owned and
pure; the generic service decides where each part is written.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Any

from src.adventures.graph_v2 import (
    ADVENTURE_GRAPH_FORMAT_V2,
    AdventureGraphV2Error,
    validate_graph_v2,
)
from src.engine.modules import adventure_runtime_state, ruleset_runtime
from src.localization.messages import t
from src.rulesets.dnd2024.play.contracts import v2_encounter_instance_id
from src.rulesets.dnd2024.play.timeline import public_timeline_projection

logger = logging.getLogger(__name__)

_PREFIX = "rulesets.dnd2024.play.combat_narration"
MAX_SUMMARY_CHARS = 500
MAX_ACTION_CHARS = 40
MAX_HANDOFF_EVENTS = 12
MAX_HANDOFF_JSON_CHARS = 1500
MAX_TARGET_IDS = 12
_LEDGER_SCAN_BATCHES = 80
_ATTACK_KINDS = frozenset({"attack", "spell_attack", "opportunity_attack"})


def _display_name(instance: Any, entity_id: str, enemies: Mapping[str, Any]) -> str:
    if entity_id.startswith("player:"):
        uid = entity_id.removeprefix("player:")
        player = (getattr(instance, "players", {}) or {}).get(uid) or {}
        if isinstance(player, Mapping):
            return str(player.get("character_name") or uid)
        return uid
    if entity_id.startswith("enemy:"):
        enemy_id = entity_id.removeprefix("enemy:")
        enemy = enemies.get(enemy_id)
        if isinstance(enemy, Mapping):
            return str(enemy.get("name") or enemy_id)
        return enemy_id
    if entity_id.startswith("companion:"):
        companion_id = entity_id.removeprefix("companion:")
        state = ruleset_runtime.read_state(instance)
        party = state.get("party") if isinstance(state, Mapping) else None
        companions = party.get("companions") if isinstance(party, Mapping) else None
        companion = companions.get(companion_id) if isinstance(companions, Mapping) else None
        if isinstance(companion, Mapping):
            return str(companion.get("name") or companion_id)
        return companion_id
    if entity_id.startswith("npc:"):
        npc_id = entity_id.removeprefix("npc:")
        npc = (getattr(instance, "npcs", {}) or {}).get(npc_id) or {}
        if isinstance(npc, Mapping):
            return str(npc.get("character_name") or npc.get("name") or npc_id)
        return npc_id
    return entity_id


def _spell_label(runtime: Any, spell_ref: str, locale: str) -> str:
    spell_id = str(spell_ref or "").removeprefix("spell:")
    try:
        entity = runtime.load_bundle(locale).get("spell", spell_id) or {}
    except Exception:  # noqa: BLE001 - the id is still a truthful label
        return spell_id
    if isinstance(entity, Mapping) and entity.get("name"):
        return str(entity["name"])
    return spell_id


def _ledger_window(instance: Any) -> list[Mapping[str, Any]]:
    ledger = list(ruleset_runtime.read_event_ledger(instance) or [])
    start = 0
    for index in range(len(ledger) - 1, -1, -1):
        row = ledger[index]
        if isinstance(row, Mapping) and str(row.get("intent_type") or "") == "combat.start":
            start = index
            break
    window = [row for row in ledger[start:] if isinstance(row, Mapping)]
    return window[-_LEDGER_SCAN_BATCHES:]


def _event_facts(instance: Any, window: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    for batch in window:
        for event in batch.get("events") or []:
            if not isinstance(event, Mapping):
                continue
            kind = str(event.get("type") or "")
            if kind == "check.resolved" and str(event.get("kind") or "") in _ATTACK_KINDS:
                actor_id = str(event.get("actor_id") or "")
                target_id = str(event.get("target_id") or "")
                if event.get("success"):
                    fact = {
                        "type": "attack_hit", "actor_id": actor_id,
                        "target_id": target_id, "critical": bool(event.get("critical")),
                    }
                else:
                    fact = {"type": "attack_miss", "actor_id": actor_id, "target_id": target_id}
                facts.append(fact)
            elif kind == "resource.changed" and str(event.get("resource") or "") == "hp":
                if event.get("conceal_damage"):
                    continue
                target_id = str(event.get("target_id") or "")
                delta = int(event.get("delta") or 0)
                amount = abs(int(event.get("amount") or delta or 0))
                if amount <= 0:
                    continue
                healing = bool(event.get("healing")) or delta > 0
                if healing:
                    facts.append({"type": "healing", "target_id": target_id, "amount": amount})
                else:
                    facts.append({
                        "type": "damage", "target_id": target_id, "amount": amount,
                        "damage_type": str(event.get("damage_type") or ""),
                    })
            elif kind == "dnd2024.spell.cast":
                facts.append({
                    "type": "spell_cast",
                    "actor_id": str(event.get("actor_id") or ""),
                    "spell_ref": str(event.get("spell_ref") or ""),
                    "target_ids": [str(item) for item in event.get("target_ids") or [] if str(item)],
                })
            elif kind == "dnd2024.death_save.resolved":
                facts.append({
                    "type": "death_save",
                    "actor_id": str(event.get("actor_id") or ""),
                    "successes": int(event.get("successes") or 0),
                    "failures": int(event.get("failures") or 0),
                    "stable": bool(event.get("stable")),
                    "dead": bool(event.get("dead")),
                })
    return facts


def _final_state_facts(instance: Any, combat: Mapping[str, Any]) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    enemies = combat.get("enemies") if isinstance(combat.get("enemies"), Mapping) else {}
    for raw_id, enemy in enemies.items():
        if not isinstance(enemy, Mapping):
            continue
        hp = enemy.get("hp")
        if isinstance(hp, (int, float)) and not isinstance(hp, bool) and hp <= 0:
            enemy_id = str(raw_id)
            if not enemy_id.startswith("enemy:"):
                enemy_id = f"enemy:{enemy_id}"
            facts.append({"type": "defeated", "actor_id": enemy_id})
    players = getattr(instance, "players", {}) or {}
    for uid, player in players.items():
        if not isinstance(player, Mapping):
            continue
        sheet = player.get("character_sheet")
        if not isinstance(sheet, Mapping):
            continue
        resources = (sheet.get("ruleset_character") or {}).get("resources") or {}
        hp = resources.get("hp") if isinstance(resources, Mapping) else None
        if isinstance(hp, (int, float)) and not isinstance(hp, bool) and hp <= 0:
            facts.append({"type": "downed", "actor_id": f"player:{uid}"})
    return facts


def _handoff_events(facts: list[dict[str, Any]], ended_fact: dict[str, Any]) -> list[dict[str, Any]]:
    cap = MAX_HANDOFF_EVENTS - 1
    if len(facts) <= cap:
        selected = list(facts)
    else:
        selected = []
        seen: set[str] = set()
        for fact in facts:
            key = str(fact.get("actor_id") or fact.get("target_id") or "")
            if key and key not in seen:
                seen.add(key)
                selected.append(fact)
            if len(selected) >= MAX_HANDOFF_EVENTS - 2:
                break
        if len(selected) < MAX_HANDOFF_EVENTS - 2:
            for fact in facts:
                if fact not in selected:
                    selected.append(fact)
                if len(selected) >= MAX_HANDOFF_EVENTS - 2:
                    break
    dropped = len(facts) - len(selected)
    while True:
        tail = ([{"type": "folded", "count": dropped}] if dropped > 0 else []) + [ended_fact]
        events = selected + tail
        if len(json.dumps(events, ensure_ascii=False)) <= MAX_HANDOFF_JSON_CHARS or len(selected) <= 1:
            return events
        selected.pop()
        dropped += 1


def _outcome_label(outcome: str, locale: str) -> str:
    if outcome == "victory":
        return t(f"{_PREFIX}.outcome_victory", locale)
    if outcome == "party_defeated":
        return t(f"{_PREFIX}.outcome_party_defeated", locale)
    if outcome == "party_incapacitated":
        return t(f"{_PREFIX}.outcome_party_incapacitated", locale)
    return t(f"{_PREFIX}.outcome_ended", locale)


def _fact_sentence(
    runtime: Any, instance: Any, enemies: Mapping[str, Any],
    fact: Mapping[str, Any], locale: str,
) -> str:
    kind = str(fact.get("type") or "")
    actor = _display_name(instance, str(fact.get("actor_id") or ""), enemies)
    target = _display_name(instance, str(fact.get("target_id") or ""), enemies)
    if kind == "attack_hit":
        if fact.get("critical"):
            return t(f"{_PREFIX}.fact_attack_hit_critical", locale, actor=actor, target=target)
        return t(f"{_PREFIX}.fact_attack_hit", locale, actor=actor, target=target)
    if kind == "attack_miss":
        return t(f"{_PREFIX}.fact_attack_miss", locale, actor=actor, target=target)
    if kind == "damage":
        return t(
            f"{_PREFIX}.fact_damage", locale, target=target,
            amount=int(fact.get("amount") or 0),
            damage_type=str(fact.get("damage_type") or ""),
        )
    if kind == "healing":
        return t(f"{_PREFIX}.fact_healing", locale, target=target, amount=int(fact.get("amount") or 0))
    if kind == "spell_cast":
        return t(
            f"{_PREFIX}.fact_spell_cast", locale, actor=actor,
            spell=_spell_label(runtime, str(fact.get("spell_ref") or ""), locale),
        )
    if kind == "death_save":
        return t(
            f"{_PREFIX}.fact_death_save", locale, actor=actor,
            successes=int(fact.get("successes") or 0),
            failures=int(fact.get("failures") or 0),
        )
    if kind == "downed":
        return t(f"{_PREFIX}.fact_downed", locale, actor=actor)
    if kind == "defeated":
        return t(f"{_PREFIX}.fact_defeated", locale, actor=actor)
    return ""


def _summary_text(
    runtime: Any, instance: Any, enemies: Mapping[str, Any], locale: str,
    facts: list[dict[str, Any]], outcome: str, rounds: int, limit: int,
) -> str:
    label = _outcome_label(outcome, locale)
    separator = t(f"{_PREFIX}.list_separator", locale)
    composer = f"{_PREFIX}.summary_line"
    parts: list[str] = []
    for fact in facts:
        sentence = _fact_sentence(runtime, instance, enemies, fact, locale)
        if not sentence:
            continue
        candidate = separator.join([*parts, sentence])
        rendered = t(composer, locale, outcome=label, rounds=rounds, highlights=candidate)
        if len(rendered) > limit:
            break
        parts.append(sentence)
    return t(composer, locale, outcome=label, rounds=rounds, highlights=separator.join(parts))[:limit]


def _completion_candidate(
    runtime: Any, instance: Any, combat: Mapping[str, Any], outcome: str, locale: str,
) -> dict[str, str] | None:
    if outcome != "victory":
        return None
    binding = getattr(instance, "adventure_binding", None)
    if not isinstance(binding, Mapping) or binding.get("format") != ADVENTURE_GRAPH_FORMAT_V2:
        return None
    progress = adventure_runtime_state.progress(instance)
    if not isinstance(progress, Mapping):
        return None
    active = [str(item) for item in progress.get("active_nodes") or []]
    if not active:
        return None
    encounter_id = str(combat.get("encounter_instance_id") or "")
    if not encounter_id:
        return None
    try:
        bundle = runtime.load_adventure(instance, locale)
        if bundle is None or str(getattr(bundle.manifest, "format", "")) != ADVENTURE_GRAPH_FORMAT_V2:
            return None
        adventure = validate_graph_v2(bundle.adventure)
    except (AdventureGraphV2Error, ValueError, KeyError, TypeError):
        return None
    except Exception:  # noqa: BLE001 - an unusable binding never blocks an ending
        logger.warning("adventure graph unavailable for combat narration", exc_info=True)
        return None
    nodes = {
        str(node.get("id") or ""): node
        for node in adventure.get("nodes") or []
        if isinstance(node, Mapping)
    }
    adventure_id = str(progress.get("adventure_id") or adventure.get("id") or "")
    ignored = progress.get("ignored_completion_nodes")
    ignored_ids = {str(item) for item in ignored} if isinstance(ignored, list) else set()
    for node_id in active:
        if node_id in ignored_ids:
            continue
        node = nodes.get(node_id)
        if not isinstance(node, Mapping):
            continue
        raw_ref = str(node.get("encounter_ref") or "")
        if not raw_ref.startswith("encounter_profile:"):
            continue
        if v2_encounter_instance_id(adventure_id, node_id) != encounter_id:
            continue
        preset_id = raw_ref.partition(":")[2]
        reason = t(
            f"{_PREFIX}.completion_reason", locale, encounter_preset_id=preset_id,
        )[:500]
        return {"node_id": node_id, "reason": reason}
    return None


def _batch_actor_id(batch: Mapping[str, Any]) -> str:
    for event in batch.get("events") or []:
        if isinstance(event, Mapping) and event.get("type") == "intent.submitted":
            return str(event.get("actor_id") or "")
    return ""


def _battle_rounds(combat: Mapping[str, Any], window: list[Mapping[str, Any]]) -> int:
    try:
        rounds = int(combat.get("round") or 0)
    except (TypeError, ValueError):
        rounds = 0
    if rounds > 0:
        return rounds
    seen = 0
    for batch in window:
        for event in batch.get("events") or []:
            if isinstance(event, Mapping) and event.get("round") is not None:
                try:
                    seen = max(seen, int(event.get("round") or 0))
                except (TypeError, ValueError):
                    continue
    return seen or 1


def combat_narrative_projection(
    runtime: Any, instance: Any, batch: dict[str, Any], locale: str,
) -> dict[str, Any] | None:
    """Return the closing-batch narration projection, or ``None``."""

    if not isinstance(batch, Mapping):
        return None
    events = [event for event in batch.get("events") or [] if isinstance(event, Mapping)]
    ended = next((event for event in events if event.get("type") == "dnd2024.combat.ended"), None)
    if ended is None:
        return None
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, Mapping) else None
    combat = combat if isinstance(combat, Mapping) else {}
    enemies = combat.get("enemies") if isinstance(combat.get("enemies"), Mapping) else {}
    window = _ledger_window(instance)
    facts = _event_facts(instance, window)
    facts.extend(_final_state_facts(instance, combat))
    if not facts:
        return None
    outcome = str(combat.get("outcome") or ended.get("reason") or "")
    rounds = _battle_rounds(combat, window)
    ended_fact = {
        "type": "combat_ended",
        "reason": str(ended.get("reason") or outcome),
        "outcome": outcome,
        "rounds": rounds,
    }
    base = public_timeline_projection(batch, locale)
    old_response = str(base.get("gm_response") or "")
    suffix = f"\n{old_response}" if old_response else ""
    limit = max(1, MAX_SUMMARY_CHARS - len(suffix))
    summary = _summary_text(runtime, instance, enemies, locale, facts, outcome, rounds, limit)
    gm_response = (summary + suffix)[:MAX_SUMMARY_CHARS]
    handoff_events = _handoff_events(facts, ended_fact)
    target_ids: list[str] = []
    for fact in facts:
        candidates = [fact.get("actor_id"), fact.get("target_id"), *(fact.get("target_ids") or [])]
        for candidate in candidates:
            entity_id = str(candidate or "")
            if entity_id and entity_id not in target_ids:
                target_ids.append(entity_id)
    label = _outcome_label(outcome, locale)
    projection: dict[str, Any] = {
        "timeline_entry": {
            "action_text": str(base.get("action_text") or "")[:MAX_ACTION_CHARS],
            "gm_response": gm_response,
        },
        "handoff": {
            "intent_id": "combat-summary:" + str(batch.get("batch_id") or batch.get("intent_id") or ""),
            "actor_id": _batch_actor_id(batch) or "system",
            "action_id": "combat.summary",
            "action_name": t(
                f"{_PREFIX}.handoff_action", locale, outcome=label, rounds=rounds,
            ),
            "target_ids": target_ids[:MAX_TARGET_IDS],
            "events": handoff_events,
        },
    }
    completion = _completion_candidate(runtime, instance, combat, outcome, locale)
    if completion is not None:
        projection["completion"] = completion
    return projection
