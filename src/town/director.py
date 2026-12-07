"""Autonomous Living World Director for DiceFrame Worlds (/town).

Orchestrates WorldX + my_ai_town style autonomous simulation ticks:
- Picks dramatic pairs of NPCs (prioritizing pending God Whispers or recent World Events)
- Generates two-party dialogue + sparse private inner monologue (with 2-gram echo filter)
  via DiceFrame's shared AI provider catalog when configured, or theme-authored dramatic beats
- Propagates hearsay gossip, updates inter-NPC relationship graph, and records live spotlight events
- Supports isolated Sandbox Chat (roleplay without polluting main timeline)
"""

from __future__ import annotations

import json
import random
import re
import time
from pathlib import Path
from typing import Any

from .bridges import call_town_chat_completion, retrieve_lore_snippets
from .gameplay import ensure_gameplay_state, tick_doom_clock
from .kernel import apply_command
from .living import (
    GOAL_POOL,
    add_weighted_memory,
    build_npc_soul_brief,
    evaluate_storyteller_twist,
    hydrate_living_state,
    post_bulletin_note,
    process_bulletin_reading_and_rumors,
    resolve_location_label,
    run_nightly_reflection,
    update_schedules_and_goals,
)
from .themes import get_scenario_template, get_theme


def _format_clock(minutes_of_day: int) -> str:
    m = int(minutes_of_day) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"[\s\W_]+", "", str(text or "").lower())
    if len(clean) < 2:
        return set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def _thought_echoes_speech(thought: str, speech: str) -> bool:
    """my_ai_town 2-gram dedup filter: drop inner thoughts that merely repeat spoken words."""
    t_bg = _bigrams(thought)
    s_bg = _bigrams(speech)
    if not t_bg or not s_bg:
        return False
    overlap = len(t_bg & s_bg) / max(1, len(t_bg))
    return overlap >= 0.5


def _scenario_phase_index(minutes_of_day: int, total_phases: int) -> int:
    if total_phases <= 1:
        return 0
    if minutes_of_day < 660:
        return 0
    if minutes_of_day < 960:
        return min(1, total_phases - 1)
    if minutes_of_day < 1170:
        return min(2, total_phases - 1)
    return total_phases - 1


def _update_pair_relation(
    npc_a: dict[str, Any],
    npc_b: dict[str, Any],
    *,
    delta: int,
    tag: str,
) -> None:
    for src, dst in ((npc_a, npc_b), (npc_b, npc_a)):
        rels = src.setdefault("relations", {})
        entry = rels.get(dst["id"]) or {"score": 50, "label": tag or "acquaintance", "targetName": dst["name"]}
        entry["score"] = max(0, min(100, int(entry.get("score", 50)) + int(delta)))
        entry["targetName"] = dst["name"]
        if tag:
            entry["label"] = tag
        rels[dst["id"]] = entry


def _active_living_npcs(town: dict[str, Any]) -> list[dict[str, Any]]:
    """Return residents still active in the world (strictly excludes eliminated seats in Werewolf / Battle Royale)."""
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    sk = str(town.get("scenarioKind") or "mystery").strip().lower()
    if sk == "werewolf":
        seats = (town.get("werewolfGame") or {}).get("seats") or []
        dead = {str(s.get("npcId")) for s in seats if not s.get("alive")}
        return [n for n in npcs if str(n["id"]) not in dead]
    if sk == "battle_royale":
        survs = (town.get("battleRoyale") or {}).get("survivors") or []
        dead = {str(s.get("npcId")) for s in survs if not s.get("alive")}
        return [n for n in npcs if str(n["id"]) not in dead]
    return npcs


def _scenario_context_line(town: dict[str, Any]) -> str:
    """Summarize the active rule engine so LLM actors strictly roleplay the selected scenarioKind."""
    sk = str(town.get("scenarioKind") or "mystery").strip().lower()
    sc = town.get("scenario") or {}
    title = str(sc.get("title") or sk)
    if sk == "werewolf":
        ww = town.get("werewolfGame") or {}
        alive_names = [s["name"] for s in (ww.get("seats") or []) if s.get("alive")]
        return f"Active Rule Mode: WEREWOLF ({title}) | Round {ww.get('round', 1)} | Phase: {ww.get('phase', 'day_social')} | Alive: {', '.join(alive_names)}"
    if sk == "battle_royale":
        br = town.get("battleRoyale") or {}
        alive_names = [f"{s['name']}(HP {s.get('hp', 100)})" for s in (br.get("survivors") or []) if s.get("alive")]
        return f"Active Rule Mode: RISING-TIDE BATTLE ROYALE ({title}) | Tide Ring {br.get('tideRing', 1)}/{br.get('maxRings', 5)} | Survivors: {', '.join(alive_names)}"
    if sk == "council_vote":
        cv = town.get("councilVote") or {}
        cands = [c["name"] for c in (cv.get("candidates") or [])]
        return f"Active Rule Mode: COUNCIL VOTE ({title}) | Topic: {cv.get('topicKey', '')} | Phase: {cv.get('phase', 'campaign')} | Candidates: {', '.join(cands)}"
    if sk == "relic_hunt":
        rh = town.get("relicHunt") or {}
        return f"Active Rule Mode: UNIQUE RELIC HUNT ({title}) | Relic: {rh.get('relicKey', '')} | Rumored Holder: {rh.get('holderName', 'Unknown')}"
    if sk == "slice_of_life":
        return (
            f"Active Rule Mode: COZY SLICE OF LIFE ({title}) | Weather: {town.get('weather', 'sunny')} | "
            "Relaxed everyday town life — NO murder, NO mystery, NO doom clock, NO werewolf. "
            "Focus on cozy neighborhood banter, seasonal food, craftwork, market gossip, weather, and warm friendships."
        )
    fate = town.get("fateSeed") or {}
    found = sum(1 for c in (fate.get("clues") or []) if c.get("discovered"))
    total = len(fate.get("clues") or [])
    return f"Active Rule Mode: TRPG MYSTERY INVESTIGATION ({title}) | Clues Found: {found}/{total} | Phase: {sc.get('currentPhase', '')}"


def _pick_scene_cast_and_spot(
    town: dict[str, Any],
    tick_seq: int,
) -> tuple[dict[str, Any], dict[str, Any], str, str] | None:
    """Pick (npc_a, npc_b, location_id, trigger_cause) grounded in whispers, ongoing threads, appointments & goals."""
    npcs = _active_living_npcs(town)
    if len(npcs) < 2:
        return None
    npc_by_id = {n["id"]: n for n in npcs}

    locs = [loc for loc in (town.get("locations") or []) if isinstance(loc, dict) and loc.get("id")]
    loc_ids = [str(loc["id"]) for loc in locs] or ["plaza", "tavern", "bridge", "smithy", "store", "farm"]
    loc_set = set(loc_ids)
    indoor_ids = [
        str(l["id"])
        for l in locs
        if l.get("indoor") is True
        or l.get("customBuilding") is True
        or any(
            k in str(l.get("id") or "").lower()
            for k in ("tea", "tavern", "inn", "smithy", "forge", "clinic", "store", "house", "hall", "shrine", "archive")
        )
    ] or loc_ids[:1]

    def _choose_spot(primary: dict[str, Any], fallback_idx: int) -> tuple[str, str]:
        if str(town.get("weather") or "sunny") == "rainy" and indoor_ids:
            goal_loc = str((primary.get("currentGoal") or {}).get("targetLocationId") or "")
            if goal_loc in indoor_ids:
                return goal_loc, "weather_shelter"
            return indoor_ids[fallback_idx % len(indoor_ids)], "weather_shelter"
        goal_loc = str((primary.get("currentGoal") or {}).get("targetLocationId") or "")
        if goal_loc in loc_set:
            return goal_loc, "personal_goal"
        cur_loc = str(primary.get("locationId") or "")
        if cur_loc in loc_set:
            return cur_loc, "daily_encounter"
        return loc_ids[fallback_idx % len(loc_ids)], "daily_encounter"

    # 1. Prioritize any NPC with an unread God Whisper so player interventions pay off on the very next tick!
    whispered = next((n for n in npcs if n.get("pendingWhisper")), None)
    if whispered is not None:
        others = [n for n in npcs if n["id"] != whispered["id"]]
        partner = others[tick_seq % len(others)]
        spot, _ = _choose_spot(whispered, tick_seq)
        return whispered, partner, spot, "god_whisper"

    # 2. Continue an unfinished high-drama conversation thread for 1 extra tick (caps at 2 consecutive ticks)
    thread = town.get("activeThread") if isinstance(town.get("activeThread"), dict) else None
    if thread and int(thread.get("turnsContinued", 0)) < 1:
        ta = npc_by_id.get(str(thread.get("npcAId") or ""))
        tb = npc_by_id.get(str(thread.get("npcBId") or ""))
        tloc = str(thread.get("locationId") or "")
        if ta is not None and tb is not None and ta["id"] != tb["id"] and tloc in loc_set:
            return ta, tb, tloc, "continuing_chat"

    # 3. Honor due/scheduled appointments so meetups actually play out on screen!
    appts = ((town.get("socialLinks") or {}).get("appointments") or [])
    cur_min = int(town.get("minutesOfDay", 480)) % 1440
    for appt in list(appts):
        if not isinstance(appt, dict) or appt.get("status") == "met":
            continue
        anpc = npc_by_id.get(str(appt.get("npcId") or ""))
        aloc = str(appt.get("locationId") or "")
        if anpc is None or aloc not in loc_set:
            continue
        target_m = int(appt.get("targetMinutes", cur_min)) % 1440
        diff = abs(cur_min - target_m)
        if min(diff, 1440 - diff) <= 45:
            partner_id = str(appt.get("partnerNpcId") or "")
            partner = npc_by_id.get(partner_id) if partner_id and partner_id != anpc["id"] else None
            if partner is None:
                others = [n for n in npcs if n["id"] != anpc["id"]]
                partner = others[tick_seq % len(others)]
            appt["status"] = "met"
            return anpc, partner, aloc, "scheduled_meetup"

    # 4. Pick fresh pair (avoiding exact repeat of last tick's pair when possible)
    last_ev = (town.get("liveEvents") or [None])[0]
    last_pair = {str(last_ev.get("speakerAId") or ""), str(last_ev.get("speakerBId") or "")} if isinstance(last_ev, dict) else set()
    rng = random.Random(int(town.get("day", 1)) * 131 + tick_seq * 97 + hash(town.get("seed", "")))
    first = npcs[tick_seq % len(npcs)]
    others = [n for n in npcs if n["id"] != first["id"]]
    non_repeat = [n for n in others if {first["id"], n["id"]} != last_pair] or others

    # Prefer residents aiming for the same landmark or sharing a relation edge
    first_goal_loc = str((first.get("currentGoal") or {}).get("targetLocationId") or "")
    same_spot = [n for n in non_repeat if str((n.get("currentGoal") or {}).get("targetLocationId") or "") == first_goal_loc]
    rels = first.get("relations") or {}
    linked = [n for n in non_repeat if n["id"] in rels]

    if same_spot and rng.random() < 0.55:
        second = rng.choice(same_spot)
    elif linked and rng.random() < 0.65:
        second = rng.choice(linked)
    else:
        second = rng.choice(non_repeat)

    spot, cause = _choose_spot(first, tick_seq)
    if (first.get("knownFacts") or second.get("knownFacts")) and cause == "daily_encounter":
        cause = "bulletin_rumor"
    return first, second, spot, cause


def _recent_dialogue_digest(town: dict[str, Any], limit: int = 6) -> str:
    """Summarize the MOST RECENT town liveEvents (index 0 is newest!) so the LLM never repeats old lines."""
    lines: list[str] = []
    # liveEvents is stored newest-first via insert(0, event_obj)
    for ev in reversed((town.get("liveEvents") or [])[:limit]):
        turns = ev.get("turns") or []
        if not turns:
            continue
        loc_name = resolve_location_label(town, str(ev.get("locationId") or ""))
        snippets = [
            f"{t.get('speakerName', '?')}: {str(t.get('speech') or '').strip()[:64]}"
            for t in turns[:3]
            if str(t.get("speech") or "").strip()
        ]
        effect = ev.get("worldEffect") if isinstance(ev.get("worldEffect"), dict) else None
        eff_note = f" => [{effect.get('type')}: {effect.get('detail', '')}]" if effect and effect.get("type") else ""
        if snippets:
            lines.append(f"- [D{ev.get('day', 1)} {ev.get('timeText', '')} @ {loc_name}] " + " / ".join(snippets) + eff_note)
    return "\n".join(lines) if lines else "None yet (opening scene)."


def _apply_world_proposal(
    town: dict[str, Any],
    proposal: Any,
    *,
    npc_a: dict[str, Any],
    npc_b: dict[str, Any],
    tick_seq: int,
) -> dict[str, Any] | None:
    """Validate and execute an optional AI resident world-action proposal via authoritative kernel rules."""
    if not isinstance(proposal, dict):
        return None
    ptype = str(proposal.get("type") or "").strip().lower()
    if ptype in {"", "none", "null"}:
        return None

    locs = [loc for loc in (town.get("locations") or []) if isinstance(loc, dict) and loc.get("id")]
    loc_ids = {str(loc["id"]) for loc in locs}
    day = int(town.get("day", 1))
    cur_min = int(town.get("minutesOfDay", 480)) % 1440

    if ptype == "schedule_meetup":
        loc_id = str(proposal.get("locationId") or "").strip()
        if loc_id not in loc_ids:
            loc_id = next(iter(loc_ids), "")
        if not loc_id:
            return None
        mins_ahead = max(20, min(180, int(proposal.get("minutesAhead") or 45)))
        target_min = (cur_min + mins_ahead) % 1440
        loc_name = resolve_location_label(town, loc_id)
        sl = town.setdefault("socialLinks", {"possessNpcId": "", "companionNpcId": "", "appointments": []})
        appts = [a for a in (sl.get("appointments") or []) if a.get("npcId") != npc_a["id"]]
        appts.insert(
            0,
            {
                "id": f"appt-ai-{tick_seq}",
                "npcId": npc_a["id"],
                "npcName": npc_a["name"],
                "partnerNpcId": npc_b["id"],
                "partnerNpcName": npc_b["name"],
                "locationId": loc_id,
                "locationName": loc_name,
                "targetMinutes": target_min,
                "day": day,
                "status": "scheduled",
            },
        )
        sl["appointments"] = appts[:8]
        for actor in (npc_a, npc_b):
            goal = actor.setdefault("currentGoal", {"key": "keep_appointment", "targetLocationId": loc_id, "progress": 15})
            goal["key"] = "keep_appointment"
            goal["targetLocationId"] = loc_id
            goal["progress"] = 15
        time_str = _format_clock(target_min)
        memo = f"Agreed with {npc_b['name']} to meet at {loc_name} around {time_str}."
        add_weighted_memory(npc_a, day=day, text=memo, importance=8, confidence="supported", source="appointment")
        add_weighted_memory(
            npc_b,
            day=day,
            text=f"Agreed with {npc_a['name']} to meet at {loc_name} around {time_str}.",
            importance=8,
            confidence="supported",
            source="appointment",
        )
        return {
            "type": "schedule_meetup",
            "actorName": npc_a["name"],
            "targetName": npc_b["name"],
            "locationId": loc_id,
            "locationName": loc_name,
            "detail": time_str,
        }

    if ptype == "post_bulletin":
        # Throttle AI-authored notices to at most 1 per 3 ticks so the board stays readable
        last_bul_tick = int(town.get("_lastAiBulletinTick", -10))
        if tick_seq - last_bul_tick < 3:
            return None
        title = str(proposal.get("title") or "").strip()[:48]
        content = str(proposal.get("content") or "").strip()[:180]
        if not content:
            return None
        is_anon = bool(proposal.get("anonymous", False))
        res = post_bulletin_note(
            town,
            author_name=npc_a["name"],
            author_id=npc_a["id"],
            title=title or f"{npc_a['name']}",
            content=content,
            is_anonymous=is_anon,
            is_rumor=is_anon,
        )
        if not res.get("ok"):
            return None
        town["_lastAiBulletinTick"] = tick_seq
        return {
            "type": "post_bulletin",
            "actorName": "Anonymous" if is_anon else npc_a["name"],
            "targetName": "",
            "locationId": "",
            "locationName": "",
            "detail": title or content[:36],
        }

    if ptype == "verify_rumor":
        verdict = str(proposal.get("verdict") or "supported").strip().lower()
        if verdict not in {"supported", "rejected"}:
            verdict = "supported"
        note = str(proposal.get("note") or "").strip()[:120]
        updated = False
        for actor in (npc_a, npc_b):
            for mem in actor.get("memoryStream") or []:
                if isinstance(mem, dict) and mem.get("confidence") == "candidate":
                    mem["confidence"] = verdict
                    mem["importance"] = min(10, int(mem.get("importance", 6)) + 1)
                    updated = True
                    break
            for fact in (actor.get("knownFacts") or {}).values():
                if isinstance(fact, dict) and fact.get("confidence") == "candidate":
                    fact["confidence"] = verdict
                    updated = True
                    break
            if note:
                add_weighted_memory(actor, day=day, text=note, importance=8, confidence=verdict, source="verify")
        if not updated and not note:
            return None
        return {
            "type": "verify_rumor",
            "actorName": npc_a["name"],
            "targetName": npc_b["name"],
            "locationId": "",
            "locationName": "",
            "detail": note or verdict,
        }

    if ptype == "move_goal":
        loc_id = str(proposal.get("locationId") or "").strip()
        if loc_id not in loc_ids:
            return None
        goal_key = str(proposal.get("goalKey") or "inspect_square").strip()
        if goal_key not in GOAL_POOL:
            goal_key = "inspect_square"
        loc_name = resolve_location_label(town, loc_id)
        npc_a["currentGoal"] = {"key": goal_key, "targetLocationId": loc_id, "progress": 10}
        return {
            "type": "move_goal",
            "actorName": npc_a["name"],
            "targetName": "",
            "locationId": loc_id,
            "locationName": loc_name,
            "detail": loc_name,
        }

    return None


def _resolve_turn_speaker(
    raw_speaker: Any,
    idx: int,
    npc_a: dict[str, Any],
    npc_b: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Map LLM speaker field reliably to (speaker, listener) so one character never talks to themselves."""
    token = str(raw_speaker or "").strip()
    upper = token.upper()
    a_name = str(npc_a.get("name") or "").strip()
    b_name = str(npc_b.get("name") or "").strip()
    if upper == "A" or upper.startswith("A:") or upper.startswith("A ") or token == npc_a.get("id") or (a_name and token == a_name):
        return npc_a, npc_b
    if upper == "B" or upper.startswith("B:") or upper.startswith("B ") or token == npc_b.get("id") or (b_name and token == b_name):
        return npc_b, npc_a
    return (npc_a, npc_b) if idx % 2 == 0 else (npc_b, npc_a)


async def _try_llm_scene(
    *,
    config_state: dict[str, Any],
    data_dir: Path,
    town: dict[str, Any],
    npc_a: dict[str, Any],
    npc_b: dict[str, Any],
    location_id: str,
    trigger_cause: str,
    scenario_beat: dict[str, Any] | None,
    language: str,
) -> dict[str, Any] | None:
    usage = town.setdefault("aiUsage", {"callsToday": 0, "dailyCallLimit": 240, "totalTokens": 0})
    effective_limit = max(240, int(usage.get("dailyCallLimit", usage.get("dailyCap", 240))))
    if int(usage.get("callsToday", 0)) >= effective_limit:
        return None

    lore_snippets = retrieve_lore_snippets(
        data_dir,
        list(town.get("lorebookWorldIds") or []),
        f"{npc_a['name']} {npc_b['name']} {town.get('name', '')}",
        custom_entries=list(town.get("customLoreEntries") or []),
        max_entries=3,
    )
    lore_block = "\n".join(f"- {s['name']}: {s['content']}" for s in lore_snippets) or "None"
    recent_event = str(((town.get("gazette") or [{}])[0]).get("text") or "")
    recent_dialogues = _recent_dialogue_digest(town, limit=6)
    lang_hint = "Simplified Chinese" if language.startswith("zh") else "English"
    location_name = resolve_location_label(town, location_id)

    # Human-readable list of town landmarks so proposals reference real location IDs
    loc_catalog = ", ".join(
        f"{loc['id']} ({resolve_location_label(town, str(loc['id']))})"
        for loc in (town.get("locations") or [])[:8]
        if isinstance(loc, dict) and loc.get("id")
    ) or f"{location_id} ({location_name})"

    # Recent bulletin board notices (up to 2)
    board_notes = [
        f"- [{n.get('authorName', 'Anonymous')}] {n.get('title', '')}: {str(n.get('content') or '')[:90]}"
        for n in (town.get("bulletinBoard") or [])[:2]
        if isinstance(n, dict) and n.get("content")
    ]
    board_block = "\n".join(board_notes) or "None"

    beat_line = ""
    if isinstance(scenario_beat, dict) and scenario_beat.get("eventKey"):
        beat_line = (
            f"BREAKING TOWN EVENT JUST HAPPENED: mode={scenario_beat.get('kind')}, "
            f"phase={scenario_beat.get('phase')}, event={scenario_beat.get('eventKey')}, "
            f"focus={scenario_beat.get('actorName') or scenario_beat.get('detail') or 'the town'}. "
            "Both characters should react naturally to this event!\n"
        )

    cause_hints = {
        "god_whisper": "Character A just felt a sudden inner impulse/whisper and brings it up.",
        "continuing_chat": "Both characters are continuing their unfinished conversation from a moment ago — dig deeper instead of restarting.",
        "scheduled_meetup": "They met here on purpose for a scheduled appointment — address why they agreed to meet.",
        "weather_shelter": "It is raining and they ducked indoors together.",
        "bulletin_rumor": "One of them read or heard about a notice/rumor in town.",
        "personal_goal": "Character A came here pursuing their current goal and bumped into B.",
    }
    cause_hint = cause_hints.get(trigger_cause, "They crossed paths during their daily routine.")

    soul_a = build_npc_soul_brief(town, npc_a, partner=npc_b)
    soul_b = build_npc_soul_brief(town, npc_b, partner=npc_a)

    system_prompt = (
        f"You are the living-world drama director of '{town.get('name', 'Town')}'.\n"
        f"{_scenario_context_line(town)}\n"
        f"Reply STRICTLY in {lang_hint} as a single raw JSON object (no markdown fences) with keys:\n"
        '{"turns":[{"speaker":"A","speech":"...","innerThought":"...","mood":"neutral|happy|surprised|serious"},'
        '{"speaker":"B","speech":"...","innerThought":"...","mood":"neutral|happy|surprised|serious"},'
        '{"speaker":"A","speech":"(optional 3rd turn if conversation flows naturally)","innerThought":"","mood":"neutral"}],'
        '"hearsay":"1-sentence concrete development or town gossip from this exchange",'
        '"topicCause":"short 3-8 char reason why this exchange happened",'
        '"relationDelta":-8..8,"relationLabel":"2-4 char relation label","dramaScore":1..10,'
        '"continueConversation":false,'
        '"proposal":null}\n'
        "Optional proposal (use ONLY when the conversation genuinely leads to a concrete action, otherwise null):\n"
        '- {"type":"schedule_meetup","locationId":"<valid_id>","minutesAhead":45}\n'
        '- {"type":"post_bulletin","title":"...","content":"...","anonymous":false}\n'
        '- {"type":"verify_rumor","verdict":"supported|rejected","note":"1-sentence verified fact"}\n'
        '- {"type":"move_goal","locationId":"<valid_id>","goalKey":"gather_rumor|earn_gold|protect_secret|seek_ally|inspect_square|rest_indoors"}\n'
        "Strict rules:\n"
        "1. Dialogue MUST fit the Active Rule Mode, current scene cause, and each character's real memories, goal, beliefs, rumors, or carried items.\n"
        "2. Ground at least one line in a concrete detail (a specific memory, rumor, item, goal, weather, or recent town event). "
        "NEVER open with generic greetings or repeat lines/topics from Recent town conversations.\n"
        "3. Provide 2 or 3 crisp turns alternating A and B (speaker='A' then 'B', optionally 'A'). Keep each speech <=54 chars.\n"
        "4. innerThought reveals unspoken motive, contrast, or hidden emotion (<=36 chars) and must NOT repeat the spoken sentence.\n"
        "5. Set continueConversation=true ONLY if this exchange leaves an urgent unresolved cliffhanger worth 1 follow-up beat."
    )
    user_prompt = (
        f"Scene spot: {location_name} (id={location_id}) | Clock: Day {town.get('day', 1)} {_format_clock(int(town.get('minutesOfDay', 480)))}, weather={town.get('weather', 'sunny')}.\n"
        f"Why they are talking now: {cause_hint}\n"
        f"{beat_line}"
        f"Available town locations: {loc_catalog}\n"
        f"Character A:\n{soul_a}\n"
        f"Character B:\n{soul_b}\n"
        f"Town bulletin board:\n{board_block}\n"
        f"Latest gazette headline: {recent_event or 'None'}\n"
        f"Recent town conversations (chronological, newest last — DO NOT repeat or rehash these; advance the plot or shift to a new angle):\n{recent_dialogues}\n"
        f"World lore:\n{lore_block}"
    )

    llm_out = await call_town_chat_completion(
        config_state=config_state,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        max_tokens=1536,
    )
    if llm_out is None:
        return None
    raw, model_name, tokens = llm_out
    try:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
        parsed = json.loads(cleaned)
        turns_in = parsed.get("turns") or []
        if not isinstance(turns_in, list) or len(turns_in) == 0:
            return None
        turns: list[dict[str, Any]] = []
        for idx, t in enumerate(turns_in[:3]):
            if not isinstance(t, dict):
                continue
            sp, listener = _resolve_turn_speaker(t.get("speaker"), idx, npc_a, npc_b)
            speech = str(t.get("speech") or "").strip()[:140]
            thought = str(t.get("innerThought") or "").strip()[:100]
            if thought and _thought_echoes_speech(thought, speech):
                thought = ""
            mood = str(t.get("mood") or "neutral")
            if mood not in {"neutral", "happy", "surprised", "serious"}:
                mood = "neutral"
            if speech:
                turns.append({
                    "speakerId": sp["id"],
                    "speakerName": sp["name"],
                    "roleTitle": sp.get("roleTitle", ""),
                    "listenerId": listener["id"],
                    "listenerName": listener["name"],
                    "speech": speech,
                    "innerThought": thought,
                    "mood": mood,
                })
        if not turns:
            return None
        usage["callsToday"] = int(usage.get("callsToday", 0)) + 1
        usage["totalTokens"] = int(usage.get("totalTokens", 0)) + tokens
        return {
            "mode": "llm",
            "model": model_name,
            "locationId": location_id,
            "turns": turns,
            "hearsay": str(parsed.get("hearsay") or "").strip()[:120],
            "topicCause": str(parsed.get("topicCause") or "").strip()[:24],
            "continueConversation": bool(parsed.get("continueConversation", False)),
            "proposal": parsed.get("proposal") if isinstance(parsed.get("proposal"), dict) else None,
            "relationDelta": max(-10, min(10, int(parsed.get("relationDelta", 2)))),
            "relationLabel": str(parsed.get("relationLabel") or "").strip()[:12],
            "dramaScore": max(1, min(10, int(parsed.get("dramaScore", 6)))),
        }
    except Exception:
        return None


async def advance_world_tick(
    town: dict[str, Any],
    *,
    config_state: dict[str, Any],
    data_dir: Path,
    language: str = "zh-CN",
) -> dict[str, Any]:
    """Advance living world simulation by one dramatic beat."""
    ensure_gameplay_state(town)
    hydrate_living_state(town)
    theme = get_theme(str(town.get("themeId") or "mistbrook"))
    tick_seq = int(town.get("tickSeq", 0)) + 1
    town["tickSeq"] = tick_seq
    tick_doom_clock(town, delta=1)

    # Advance clock (+22 min per dramatic tick) and auto-wrap day seamlessly
    next_min = int(town.get("minutesOfDay", 450)) + 22
    if next_min >= 1380:
        apply_command(town, {"type": "sleep"})
        run_nightly_reflection(town)
    else:
        town["minutesOfDay"] = next_min

    # Living Agent Engine: Storyteller twists + auto scenario milestones -> schedules & rain shelter -> bulletin rumors
    from .scenarios import (
        auto_advance_scenario_beat,
        ensure_scenario_engines,
        maybe_run_culprit_counterplay,
        maybe_run_relic_autonomous_shift,
    )

    ensure_scenario_engines(town)
    evaluate_storyteller_twist(town, tick_seq)
    maybe_run_culprit_counterplay(town, tick_seq)
    maybe_run_relic_autonomous_shift(town, tick_seq)
    scenario_beat = auto_advance_scenario_beat(town, tick_seq)
    update_schedules_and_goals(town)
    process_bulletin_reading_and_rumors(town, tick_seq)

    # Update scenario phase banner based on tick progression or clock
    scenario = town.setdefault("scenario", dict(theme.get("scenario") or {}))
    phases = list(scenario.get("phases") or [])
    if phases:
        if town.get("engineMode") in {"hd21", "worldx21"}:
            p_idx = min(len(phases) - 1, (tick_seq - 1) // 2)
        else:
            p_idx = _scenario_phase_index(int(town.get("minutesOfDay", 450)), len(phases))
        scenario["phaseIndex"] = p_idx
        scenario["currentPhase"] = phases[p_idx]

    cast_pick = _pick_scene_cast_and_spot(town, tick_seq)
    if cast_pick is None:
        return {"ok": False, "code": "not_enough_npcs"}
    npc_a, npc_b, location_id, trigger_cause = cast_pick

    scene_data = await _try_llm_scene(
        config_state=config_state,
        data_dir=data_dir,
        town=town,
        npc_a=npc_a,
        npc_b=npc_b,
        location_id=location_id,
        trigger_cause=trigger_cause,
        scenario_beat=scenario_beat,
        language=language,
    )

    if scene_data is None:
        # Strict scenario-first beat selection: prefer theme beats when matching default kind,
        # and ALWAYS fall back to _scenarios.json beats so themes without authored beats never loop greetings!
        active_kind = str(town.get("scenarioKind") or "mystery").strip().lower()
        theme_default_kind = str(theme.get("defaultScenarioKind") or "mystery").strip().lower()
        beats = (
            list(theme.get("scripted_beats") or theme.get("drama_beats") or [])
            if active_kind == theme_default_kind
            else []
        )
        if not beats:
            beats = list(get_scenario_template(active_kind).get("beats") or [])
        beat = beats[(tick_seq - 1) % len(beats)] if beats else None
        if beat is not None:
            npc_map = {n["id"]: n for n in _active_living_npcs(town)}
            ba = npc_map.get(str(beat.get("speakerId") or beat.get("speaker_a") or ""))
            bb = npc_map.get(str(beat.get("listenerId") or beat.get("speaker_b") or ""))
            beat_loc = str(beat.get("locationId") or beat.get("location") or location_id)
            # If a whisper is pending, force the whispered NPC to lead with their whispered impulse
            if npc_a.get("pendingWhisper"):
                whisper_txt = str(npc_a["pendingWhisper"])
                scene_data = {
                    "mode": "whisper_script",
                    "model": "",
                    "locationId": beat_loc,
                    "turns": [
                        {
                            "speakerId": npc_a["id"],
                            "speakerName": npc_a["name"],
                            "roleTitle": npc_a.get("roleTitle", ""),
                            "speech": str(beat.get("speech") or beat.get("speech_a") or npc_a.get("greeting", "")),
                            "innerThought": whisper_txt[:80],
                            "mood": "surprised",
                            "action": str(beat.get("action") or ""),
                        },
                        {
                            "speakerId": npc_b["id"],
                            "speakerName": npc_b["name"],
                            "roleTitle": npc_b.get("roleTitle", ""),
                            "speech": str(beat.get("speech_b") or npc_b.get("greeting", "")),
                            "innerThought": str(beat.get("thought_b") or ""),
                            "mood": str(beat.get("mood_b") or "serious"),
                            "action": "",
                        },
                    ],
                    "hearsay": str(beat.get("hearsay") or beat.get("action") or ""),
                    "relationDelta": int(beat.get("relation_delta", 4)),
                    "relationLabel": str(beat.get("relation_label") or ""),
                    "dramaScore": 8,
                    "clueUnlocked": str(beat.get("clueUnlocked") or ""),
                    "ambientMoves": list(beat.get("ambientMoves") or []),
                }
            elif "speakerId" in beat or "speech" in beat:
                if ba is not None:
                    npc_a = ba
                if bb is not None and bb["id"] != npc_a["id"]:
                    npc_b = bb
                if beat.get("targetPixelX") is not None and beat.get("targetPixelY") is not None:
                    npc_a["pixelX"] = int(beat["targetPixelX"])
                    npc_a["pixelY"] = int(beat["targetPixelY"])
                scene_data = {
                    "mode": "script",
                    "model": "",
                    "locationId": beat_loc,
                    "targetPixelX": beat.get("targetPixelX"),
                    "targetPixelY": beat.get("targetPixelY"),
                    "turns": [
                        {
                            "speakerId": npc_a["id"],
                            "speakerName": npc_a["name"],
                            "roleTitle": npc_a.get("roleTitle", ""),
                            "listenerId": npc_b["id"],
                            "listenerName": npc_b["name"],
                            "speech": str(beat.get("speech") or ""),
                            "innerThought": str(beat.get("innerThought") or ""),
                            "mood": str(beat.get("mood") or "serious"),
                            "action": str(beat.get("action") or ""),
                        }
                    ],
                    "hearsay": str(beat.get("hearsay") or beat.get("action") or ""),
                    "relationDelta": int(beat.get("relation_delta", 3)),
                    "relationLabel": str(beat.get("relation_label") or ""),
                    "dramaScore": int(beat.get("drama_score", 7)),
                    "clueUnlocked": str(beat.get("clueUnlocked") or ""),
                    "ambientMoves": list(beat.get("ambientMoves") or []),
                }
            else:
                if ba is not None and bb is not None:
                    npc_a, npc_b = ba, bb
                scene_data = {
                    "mode": "script",
                    "model": "",
                    "locationId": beat_loc,
                    "turns": [
                        {
                            "speakerId": npc_a["id"],
                            "speakerName": npc_a["name"],
                            "roleTitle": npc_a.get("roleTitle", ""),
                            "listenerId": npc_b["id"],
                            "listenerName": npc_b["name"],
                            "speech": str(beat.get("speech_a") or ""),
                            "innerThought": str(beat.get("thought_a") or ""),
                            "mood": str(beat.get("mood_a") or "neutral"),
                        },
                        {
                            "speakerId": npc_b["id"],
                            "speakerName": npc_b["name"],
                            "roleTitle": npc_b.get("roleTitle", ""),
                            "listenerId": npc_a["id"],
                            "listenerName": npc_a["name"],
                            "speech": str(beat.get("speech_b") or ""),
                            "innerThought": str(beat.get("thought_b") or ""),
                            "mood": str(beat.get("mood_b") or "neutral"),
                        },
                    ],
                    "hearsay": str(beat.get("hearsay") or ""),
                    "relationDelta": int(beat.get("relation_delta", 3)),
                    "relationLabel": str(beat.get("relation_label") or ""),
                    "dramaScore": int(beat.get("drama_score", 6)),
                    "clueUnlocked": str(beat.get("clueUnlocked") or ""),
                    "ambientMoves": list(beat.get("ambientMoves") or []),
                }
        else:
            scene_data = {
                "mode": "script",
                "model": "",
                "locationId": location_id,
                "turns": [
                    {
                        "speakerId": npc_a["id"],
                        "speakerName": npc_a["name"],
                        "roleTitle": npc_a.get("roleTitle", ""),
                        "speech": str(npc_a.get("greeting") or "..."),
                        "innerThought": "",
                        "mood": "neutral",
                    }
                ],
                "hearsay": "",
                "relationDelta": 2,
                "relationLabel": "",
                "dramaScore": 5,
            }

    # Clear pending whisper once consumed
    npc_a["pendingWhisper"] = ""

    # Apply memories, speech history, inner thought, mood, relation shift, and hearsay diffusion
    clock_str = _format_clock(int(town.get("minutesOfDay", 450)))
    day_num = int(town.get("day", 1))
    npc_by_id = {n["id"]: n for n in town.get("npcs") or []}

    for turn in scene_data["turns"]:
        sp = npc_by_id.get(turn["speakerId"])
        if sp is None:
            continue
        sp["mood"] = turn["mood"]
        if turn["innerThought"]:
            sp["innerThought"] = turn["innerThought"]
        partner = npc_b if sp["id"] == npc_a["id"] else npc_a
        hist = sp.setdefault("speechHistory", [])
        hist.insert(0, {
            "id": f"sp-{tick_seq}-{sp['id']}",
            "day": day_num,
            "timeText": clock_str,
            "partnerId": partner["id"],
            "partnerName": partner["name"],
            "location": scene_data["locationId"],
            "speech": turn["speech"],
            "innerThought": turn["innerThought"],
        })
        del hist[14:]

    _update_pair_relation(
        npc_a,
        npc_b,
        delta=int(scene_data["relationDelta"]),
        tag=str(scene_data["relationLabel"]),
    )

    hearsay = str(scene_data.get("hearsay") or "").strip()
    if hearsay:
        for target in (npc_a, npc_b):
            mem = target.setdefault("memories", [])
            mem.insert(0, f"Day {day_num} {clock_str}: {hearsay}")
            del mem[10:]
            add_weighted_memory(target, day=day_num, text=hearsay, importance=7, confidence="supported", source="witness")
        # Diffuse gossip to 1 bystander resident (WorldX hearsay spread + Smallville weighted memory)
        bystanders = [n for n in town.get("npcs") or [] if n["id"] not in {npc_a["id"], npc_b["id"]}]
        if bystanders:
            listener = bystanders[tick_seq % len(bystanders)]
            lmem = listener.setdefault("memories", [])
            lmem.insert(0, f"[Hearsay] Day {day_num}: {hearsay}")
            del lmem[10:]
            add_weighted_memory(listener, day=day_num, text=hearsay, importance=5, confidence="candidate", source="rumor")
        gazette = town.setdefault("gazette", [])
        gazette.insert(0, {
            "id": f"ev-{int(time.time() * 1000)}-{tick_seq}",
            "day": day_num,
            "tag": "social",
            "text": hearsay,
        })
        del gazette[24:]

    # Unlock scenario clue if triggered
    clue_id = str(scene_data.get("clueUnlocked") or "").strip()
    unlocked_clue_title = ""
    if clue_id:
        for clue in scenario.get("clues") or []:
            if isinstance(clue, dict) and clue.get("id") == clue_id:
                clue["unlocked"] = True
                unlocked_clue_title = str(clue.get("title") or "")
                break

    # Apply subtle living needs drift + ambient moves for bystanders
    ambient_moves = list(scene_data.get("ambientMoves") or [])
    for move in ambient_moves:
        target_npc = npc_by_id.get(str(move.get("npcId") or ""))
        if target_npc is not None:
            if move.get("locationId"):
                target_npc["locationId"] = str(move["locationId"])
            if move.get("pixelX") is not None and move.get("pixelY") is not None:
                target_npc["pixelX"] = int(move["pixelX"])
                target_npc["pixelY"] = int(move["pixelY"])
    npc_a["locationId"] = scene_data["locationId"]
    npc_b["locationId"] = scene_data["locationId"]

    for idx_n, npc_item in enumerate(town.get("npcs") or []):
        needs = npc_item.setdefault("needs", {"energy": 75, "social": 65, "curiosity": 70, "peace": 68})
        is_star = npc_item["id"] in {npc_a["id"], npc_b["id"]}
        needs["energy"] = max(15, min(100, int(needs.get("energy", 75)) - (3 if is_star else 1)))
        needs["social"] = max(10, min(100, int(needs.get("social", 65)) + (8 if is_star else -2)))
        needs["curiosity"] = max(10, min(100, int(needs.get("curiosity", 70)) + ((tick_seq + idx_n) % 5 - 2)))

    # Apply optional AI resident proposal through authoritative world kernel rules
    world_effect = _apply_world_proposal(
        town,
        scene_data.get("proposal"),
        npc_a=npc_a,
        npc_b=npc_b,
        tick_seq=tick_seq,
    )

    # Track optional 1-step multi-tick conversation continuation (strictly capped to prevent loops)
    prev_thread = town.get("activeThread") if isinstance(town.get("activeThread"), dict) else None
    same_prev = (
        prev_thread is not None
        and {str(prev_thread.get("npcAId") or ""), str(prev_thread.get("npcBId") or "")} == {npc_a["id"], npc_b["id"]}
    )
    if scene_data.get("continueConversation") and not same_prev:
        town["activeThread"] = {
            "npcAId": npc_a["id"],
            "npcBId": npc_b["id"],
            "locationId": scene_data["locationId"],
            "turnsContinued": 0,
        }
    elif same_prev and prev_thread is not None:
        prev_thread["turnsContinued"] = int(prev_thread.get("turnsContinued", 0)) + 1
        town["activeThread"] = None
    else:
        town["activeThread"] = None

    event_obj = {
        "id": f"live-{tick_seq}-{int(time.time() * 1000)}",
        "tickSeq": tick_seq,
        "day": day_num,
        "timeText": clock_str,
        "locationId": scene_data["locationId"],
        "speakerAId": npc_a["id"],
        "speakerBId": npc_b["id"],
        "turns": scene_data["turns"],
        "hearsay": hearsay,
        "topicCause": str(scene_data.get("topicCause") or trigger_cause),
        "triggerCause": trigger_cause,
        "worldEffect": world_effect,
        "scenarioBeat": scenario_beat,
        "clueUnlocked": clue_id,
        "clueTitle": unlocked_clue_title,
        "ambientMoves": ambient_moves,
        "dramaScore": int(scene_data["dramaScore"]),
        "providerMode": scene_data["mode"],
        "model": scene_data.get("model", ""),
    }
    live_events = town.setdefault("liveEvents", [])
    live_events.insert(0, event_obj)
    del live_events[40:]
    town["activeSpotlight"] = event_obj

    # Append compact frame to timelineHistory for true Replay Mode
    history = town.setdefault("timelineHistory", [])
    history.append({
        "tickSeq": tick_seq,
        "day": day_num,
        "timeText": clock_str,
        "phase": str(scenario.get("currentPhase") or ""),
        "event": event_obj,
        "npcLocations": {n["id"]: str(n.get("locationId") or "main_area") for n in town.get("npcs") or []},
    })
    if len(history) > 60:
        del history[:-60]

    return {"ok": True, "event": event_obj, "state": town}


async def run_sandbox_chat(
    town: dict[str, Any],
    *,
    config_state: dict[str, Any],
    data_dir: Path,
    npc_id: str,
    disguise: str,
    message: str,
    history: list[dict[str, str]],
    language: str = "zh-CN",
) -> dict[str, Any]:
    """WorldX-style isolated Sandbox Chat: interrogates an NPC's live memories without mutating main save."""
    npc = next((n for n in town.get("npcs") or [] if n.get("id") == npc_id), None)
    if npc is None:
        return {"ok": False, "code": "unknown_npc"}

    lore_snippets = retrieve_lore_snippets(
        data_dir,
        list(town.get("lorebookWorldIds") or []),
        f"{npc['name']} {message}",
        max_entries=3,
        custom_entries=list(town.get("customLoreEntries") or []),
    )
    lang_hint = "Simplified Chinese" if language.startswith("zh") else "English"
    lore_txt = "\n".join(f"- {s['name']}: {s['content']}" for s in lore_snippets) or "None"
    scenario_ctx = _scenario_context_line(town)
    usage = town.setdefault("aiUsage", {"callsToday": 0, "dailyCallLimit": 240, "totalTokens": 0})
    effective_limit = max(240, int(usage.get("dailyCallLimit", usage.get("dailyCap", 240))))
    cap_ok = int(usage.get("callsToday", 0)) < effective_limit
    soul_brief = build_npc_soul_brief(town, npc)

    sys_prompt = (
        f"You are {npc['name']} ({npc.get('roleTitle', '')}) in {town.get('name', 'Town')}.\n"
        f"{scenario_ctx}\n"
        f"Your living character profile:\n{soul_brief}\n"
        f"Current private inner thought: {npc.get('innerThought', '')}\n"
        f"Lore:\n{lore_txt}\n"
        f"The user approaches you disguised as: {disguise}.\n"
        f"Reply strictly in {lang_hint} as raw JSON (no markdown fences): "
        f'{{"reply":"<=80 chars in-character response","innerThought":"<=36 chars private reaction","mood":"neutral|happy|surprised|serious"}}'
    )
    msgs: list[dict[str, str]] = [{"role": "system", "content": sys_prompt}]
    for h in history[-6:]:
        role = "assistant" if h.get("role") == "assistant" else "user"
        msgs.append({"role": role, "content": str(h.get("content") or "")[:200]})
    msgs.append({"role": "user", "content": message[:300]})
    llm_out = (
        await call_town_chat_completion(
            config_state=config_state,
            messages=msgs,
            max_tokens=1536,
        )
        if cap_ok
        else None
    )
    if llm_out is not None:
        raw, model_name, tokens_used = llm_out
        usage["callsToday"] = int(usage.get("callsToday", 0)) + 1
        usage["totalTokens"] = int(usage.get("totalTokens", 0)) + int(tokens_used or 0)
        try:
            cleaned = raw.strip()
            if cleaned.startswith("```"):
                cleaned = cleaned.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
            start = cleaned.find("{")
            end = cleaned.rfind("}")
            if start != -1 and end > start:
                cleaned = cleaned[start : end + 1]
            parsed = json.loads(cleaned)
            reply = str(parsed.get("reply") or "").strip()
            thought = str(parsed.get("innerThought") or "").strip()
            if reply:
                return {
                    "ok": True,
                    "providerMode": "llm",
                    "model": model_name,
                    "reply": reply,
                    "innerThought": "" if _thought_echoes_speech(thought, reply) else thought,
                    "mood": str(parsed.get("mood") or "neutral"),
                }
        except Exception:
            pass

    # Clean fallback reflecting live memories & inner thought
    mem_hint = str((npc.get("memories") or [npc.get("greeting", "")])[0])
    return {
        "ok": True,
        "providerMode": "fallback",
        "model": "",
        "reply": str(npc.get("greeting") or mem_hint),
        "innerThought": str(npc.get("innerThought") or ""),
        "mood": str(npc.get("mood") or "neutral"),
    }
