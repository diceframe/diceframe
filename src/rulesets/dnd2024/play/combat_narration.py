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
from src.engine.modules import adventure_runtime_state, combat_transcript, ruleset_runtime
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
MAX_DIALOGUE_LINES = 6
MAX_DIALOGUE_LINE_CHARS = 120
MAX_DIALOGUE_CHARS = 300
MAX_ENTRY_CHARS = 800
MAX_HANDOFF_DIALOGUE_JSON_CHARS = 700
MAX_BEAT_FACT_CHARS = 80
MAX_BEAT_FACT_TOTAL_CHARS = 400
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


def _spell_label(runtime: Any, spell_ref: str, locale: str, instance: Any = None) -> str:
    spell_id = str(spell_ref or "").removeprefix("spell:")
    if not spell_id:
        return ""
    try:
        from ..projections import spell_catalog

        content_loader = getattr(runtime, "_content_bundle", None)
        bundle = (
            content_loader(locale, instance)
            if callable(content_loader)
            else runtime.load_bundle(locale)
        )
        entity = spell_catalog(bundle).get(f"spell:{spell_id}") or {}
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
            spell=_spell_label(runtime, str(fact.get("spell_ref") or ""), locale, instance=instance),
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


def _ending_dialogue(instance: Any) -> list[dict[str, str]]:
    rows = combat_transcript.entries(instance)[-MAX_DIALOGUE_LINES:]
    normalized: list[dict[str, str]] = []
    for row in rows:
        speaker = str(row.get("speaker_name") or row.get("speaker_id") or "").strip()
        text = " ".join(str(row.get("text") or "").split())[:MAX_DIALOGUE_LINE_CHARS]
        if speaker and text:
            normalized.append({"speaker": speaker, "text": text})
    while normalized and sum(len(row["text"]) for row in normalized) > MAX_DIALOGUE_CHARS:
        normalized.pop(0)
    return normalized


def _dialogue_rendered(dialogue: list[dict[str, str]], locale: str) -> list[str]:
    return [
        t(f"{_PREFIX}.dialogue_line", locale, speaker=row["speaker"], text=row["text"])
        for row in dialogue
    ]


def _bounded_dialogue(dialogue: list[dict[str, str]]) -> list[dict[str, str]]:
    rows = [dict(row) for row in dialogue]
    while rows and len(json.dumps(rows, ensure_ascii=False)) > MAX_HANDOFF_DIALOGUE_JSON_CHARS:
        rows.pop(0)
    return rows


def _compose_ending_response(
    summary: str, suffix: str, dialogue: list[dict[str, str]], locale: str,
) -> str:
    if not dialogue:
        return (summary + suffix)[:MAX_SUMMARY_CHARS]
    lines = _dialogue_rendered(dialogue, locale)
    while True:
        body = summary + "\n" + "\n".join(lines) + suffix if lines else summary + suffix
        if len(body) <= MAX_ENTRY_CHARS or not lines:
            return body[:MAX_ENTRY_CHARS]
        lines.pop(0)


def _human_speech_lines(
    instance: Any, events: list[Mapping[str, Any]],
) -> list[dict[str, str]]:
    lines: list[dict[str, str]] = []
    players = getattr(instance, "players", {}) or {}
    for event in events:
        if event.get("type") != "dnd2024.combat.message":
            continue
        actor_id = str(event.get("actor_id") or "")
        if not actor_id.startswith("player:"):
            continue
        text = str(event.get("text") or "").strip()[:500]
        if not text:
            continue
        uid = actor_id.removeprefix("player:")
        player = players.get(uid) if isinstance(players, Mapping) else None
        name = str((player or {}).get("character_name") or uid) if isinstance(player, Mapping) else uid
        lines.append({
            "speaker_id": actor_id, "speaker_name": name, "kind": "speech", "text": text,
        })
    return lines


def _event_hp(instance: Any, combat: Mapping[str, Any], entity_id: str) -> int | None:
    enemies = combat.get("enemies") if isinstance(combat.get("enemies"), Mapping) else {}
    if entity_id.startswith("enemy:"):
        enemy = enemies.get(entity_id.removeprefix("enemy:"))
        value = enemy.get("hp") if isinstance(enemy, Mapping) else None
    elif entity_id.startswith("player:"):
        uid = entity_id.removeprefix("player:")
        player = (getattr(instance, "players", {}) or {}).get(uid)
        sheet = player.get("character_sheet") if isinstance(player, Mapping) else None
        canonical = sheet.get("ruleset_character") if isinstance(sheet, Mapping) else None
        resources = canonical.get("resources") if isinstance(canonical, Mapping) else None
        value = resources.get("hp") if isinstance(resources, Mapping) else None
    else:
        value = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return None


def _beat_projection(
    runtime: Any, instance: Any, events: list[Mapping[str, Any]], locale: str,
) -> dict[str, Any] | None:
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, Mapping) else None
    combat = combat if isinstance(combat, Mapping) else {}
    enemies = combat.get("enemies") if isinstance(combat.get("enemies"), Mapping) else {}

    def name(entity_id: str) -> str:
        return _display_name(instance, entity_id, enemies)

    def fit(text: str) -> str:
        return text.strip()[:MAX_BEAT_FACT_CHARS]

    if any(
        isinstance(event, Mapping)
        and event.get("type") == "dnd2024.decision.pending"
        and event.get("conceal_damage")
        for event in events
    ):
        events = [event for event in events if event.get("type") != "resource.changed"]

    critical = next((
        event for event in events
        if event.get("type") == "check.resolved"
        and str(event.get("kind") or "") in _ATTACK_KINDS
        and event.get("success") and event.get("critical")
    ), None)
    if critical is not None:
        fact = fit(t(
            f"{_PREFIX}.beat_critical_hit", locale,
            actor=name(str(critical.get("actor_id") or "")),
            target=name(str(critical.get("target_id") or "")),
        ))
        return {"key": "critical_hit", "facts": [fact] if fact else []}

    downed_actor = ""
    defeated_actor = ""
    for event in events:
        if event.get("type") != "resource.changed" or str(event.get("resource") or "") != "hp":
            continue
        if event.get("conceal_damage") or int(event.get("delta") or 0) >= 0:
            continue
        target_id = str(event.get("target_id") or "")
        if not target_id:
            continue
        hp = _event_hp(instance, combat, target_id)
        if hp is None or hp > 0:
            continue
        if target_id.startswith("enemy:"):
            if not defeated_actor:
                defeated_actor = target_id
        elif target_id.startswith(("player:", "companion:")):
            if not downed_actor:
                downed_actor = target_id
    if downed_actor:
        fact = fit(t(f"{_PREFIX}.beat_downed", locale, actor=name(downed_actor)))
        return {"key": "downed", "facts": [fact] if fact else []}
    if defeated_actor:
        fact = fit(t(f"{_PREFIX}.beat_defeated", locale, actor=name(defeated_actor)))
        return {"key": "defeated", "facts": [fact] if fact else []}

    cast = next((event for event in events if event.get("type") == "dnd2024.spell.cast"), None)
    if cast is not None:
        fact = fit(t(
            f"{_PREFIX}.beat_spell_cast", locale,
            actor=name(str(cast.get("actor_id") or "")),
            spell=_spell_label(runtime, str(cast.get("spell_ref") or ""), locale, instance=instance),
        ))
        return {"key": "spell_cast", "facts": [fact] if fact else []}

    death_save = next((
        event for event in events
        if event.get("type") == "dnd2024.death_save.resolved"
        and (int(event.get("failures") or 0) > 0 or event.get("stable") or event.get("dead"))
    ), None)
    if death_save is not None:
        fact = fit(t(
            f"{_PREFIX}.beat_death_save", locale,
            actor=name(str(death_save.get("actor_id") or "")),
        ))
        return {"key": "death_save", "facts": [fact] if fact else []}
    return None


def combat_narrative_projection(
    runtime: Any, instance: Any, batch: dict[str, Any], locale: str,
) -> dict[str, Any] | None:
    """Return the batch narration projection, or ``None``."""

    if not isinstance(batch, Mapping):
        return None
    events = [event for event in batch.get("events") or [] if isinstance(event, Mapping)]
    if any(event.get("type") == "dnd2024.combat.started" for event in events):
        return {"transcript_reset": True}
    ended = next((event for event in events if event.get("type") == "dnd2024.combat.ended"), None)
    if ended is not None:
        state = ruleset_runtime.read_state(instance)
        combat = state.get("combat") if isinstance(state, Mapping) else None
        combat = combat if isinstance(combat, Mapping) else {}
        enemies = combat.get("enemies") if isinstance(combat.get("enemies"), Mapping) else {}
        window = _ledger_window(instance)
        facts = _event_facts(instance, window)
        facts.extend(_final_state_facts(instance, combat))
        if not facts:
            return {"transcript_clear": True}
        dialogue = _ending_dialogue(instance)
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
        gm_response = _compose_ending_response(summary, suffix, dialogue, locale)
        handoff_events = _handoff_events(facts, ended_fact)
        target_ids: list[str] = []
        for fact in facts:
            candidates = [fact.get("actor_id"), fact.get("target_id"), *(fact.get("target_ids") or [])]
            for candidate in candidates:
                entity_id = str(candidate or "")
                if entity_id and entity_id not in target_ids:
                    target_ids.append(entity_id)
        label = _outcome_label(outcome, locale)
        handoff: dict[str, Any] = {
            "intent_id": "combat-summary:" + str(batch.get("batch_id") or batch.get("intent_id") or ""),
            "actor_id": _batch_actor_id(batch) or "system",
            "action_id": "combat.summary",
            "action_name": t(
                f"{_PREFIX}.handoff_action", locale, outcome=label, rounds=rounds,
            ),
            "target_ids": target_ids[:MAX_TARGET_IDS],
            "events": handoff_events,
        }
        bounded_dialogue = _bounded_dialogue(dialogue)
        if bounded_dialogue:
            handoff["dialogue"] = bounded_dialogue
        projection: dict[str, Any] = {
            "timeline_entry": {
                "action_text": str(base.get("action_text") or "")[:MAX_ACTION_CHARS],
                "gm_response": gm_response,
            },
            "handoff": handoff,
            "transcript_clear": True,
        }
        completion = _completion_candidate(runtime, instance, combat, outcome, locale)
        if completion is not None:
            projection["completion"] = completion
        return projection
    if str(batch.get("intent_type") or "") == "combat.message":
        lines = _human_speech_lines(instance, events)
        if lines:
            return {"transcript_lines": lines}
        return None
    beat = _beat_projection(runtime, instance, events, locale)
    if beat is not None:
        return {"beat": beat}
    return None
