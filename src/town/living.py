"""Living Agent Engine, RimWorld-Style Storyteller Director, Rumor Distortion & Bulletin Board.

Implements Phase 1 of the Worlds v5 Evolution Blueprint:
- Storyteller personalities: `peaceful`, `dramatic`, `randy`
- NPC soul layer: `traits`, `currentGoal`, `memoryStream` (weighted + candidate/supported/rejected),
  `coreBeliefs` (nightly reflection), `knownFacts` (information asymmetry & rumor distortion),
  `pocketItems`, and dynamic day/night + rain-shelter schedules
- Physical Town Bulletin Board (notes/anonymous letters read asynchronously by passing NPCs)
- Procedural Cast Gene-Forge (1-click ensemble with pre-wired rivalries, crushes, secrets)

Zero runtime CJK string literals: all localized labels resolve via frontend `copy.ts`.
"""

from __future__ import annotations

import hashlib
import random
import secrets
import time
from typing import Any

from .themes import get_npc_archetypes, list_sprite_wardrobe

VALID_STORYTELLERS = frozenset({"peaceful", "dramatic", "randy"})

TRAIT_POOL: tuple[str, ...] = (
    "gossiper",
    "secretive",
    "hotheaded",
    "frugal",
    "romantic",
    "night_owl",
    "curious",
    "loyal",
    "skeptic",
    "generous",
)

GOAL_POOL: tuple[str, ...] = (
    "gather_rumor",
    "earn_gold",
    "protect_secret",
    "seek_ally",
    "inspect_square",
    "rest_indoors",
)

POCKET_ITEM_KEYS: tuple[str, ...] = (
    "wax_seal_letter",
    "brass_key",
    "herbal_pouch",
    "ledger_scrap",
    "jade_token",
    "silver_locket",
)

_TRAIT_PHRASES: dict[str, str] = {
    "gossiper": "loves spreading gossip",
    "secretive": "guarded and secretive",
    "hotheaded": "quick-tempered",
    "frugal": "penny-pinching",
    "romantic": "sentimental and romantic",
    "night_owl": "active late at night",
    "curious": "nosy and observant",
    "loyal": "fiercely loyal to friends",
    "skeptic": "skeptical of rumors",
    "generous": "warm and generous",
}

_GOAL_PHRASES: dict[str, str] = {
    "gather_rumor": "gathering town rumors",
    "earn_gold": "earning extra coin",
    "protect_secret": "hiding a personal secret",
    "seek_ally": "winning over a trusted ally",
    "inspect_square": "checking on the town square",
    "rest_indoors": "taking a quiet break indoors",
    "keep_appointment": "heading to a scheduled meetup",
}

_SCHEDULE_PHRASES: dict[str, str] = {
    "morning_work": "morning chores and work",
    "midday_tavern": "midday meal and tea break",
    "afternoon_errand": "afternoon errands",
    "evening_social": "evening socializing",
    "night_rest": "late-night rest",
    "night_prowl": "late-night prowling",
}

_ITEM_PHRASES: dict[str, str] = {
    "wax_seal_letter": "a wax-sealed letter",
    "brass_key": "an old brass key",
    "herbal_pouch": "a scented herbal pouch",
    "ledger_scrap": "a torn ledger page",
    "jade_token": "a carved jade token",
    "silver_locket": "a tarnished silver locket",
    "jade_seal": "the unique Jade Seal relic",
    "brass_astrolabe": "the unique Brass Astrolabe relic",
    "starlight_compass": "the unique Starlight Compass relic",
    "crimson_key": "the unique Crimson Key relic",
}


def resolve_location_label(town: dict[str, Any], loc_id: str) -> str:
    """Resolve an internal location id into a human-readable landmark name."""
    clean = str(loc_id or "").strip()
    if not clean:
        return str(town.get("name") or "town square")
    for loc in town.get("locations") or []:
        if isinstance(loc, dict) and str(loc.get("id") or "") == clean:
            name = str(loc.get("name") or "").strip()
            if name:
                return name
    landmarks = (town.get("themeLabels") or {}).get("landmarks") or {}
    if isinstance(landmarks, dict) and landmarks.get(clean):
        return str(landmarks[clean])
    return clean.replace("_", " ")


def retrieve_top_memories(npc: dict[str, Any], *, current_day: int = 1, limit: int = 5) -> list[str]:
    """Score and retrieve an NPC's most salient memories by importance, confidence & recency."""
    scored: list[tuple[float, str]] = []
    seen: set[str] = set()

    for idx, mem in enumerate(npc.get("memoryStream") or []):
        if not isinstance(mem, dict):
            continue
        text = str(mem.get("text") or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        importance = max(1, min(10, int(mem.get("importance", 5))))
        day = int(mem.get("day", current_day))
        recency = max(0.0, 4.0 - abs(current_day - day) * 0.8 - idx * 0.12)
        conf = str(mem.get("confidence") or "candidate")
        conf_tag = ""
        if conf == "candidate":
            conf_tag = " [unverified rumor]"
        elif conf == "rejected":
            conf_tag = " [disproven]"
        score = importance * 1.6 + recency + (1.2 if conf == "supported" else 0.0)
        scored.append((score, f"Day {day}: {text}{conf_tag}"))

    for idx, raw in enumerate(npc.get("memories") or []):
        text = str(raw or "").strip()
        if not text or text in seen:
            continue
        seen.add(text)
        scored.append((8.5 - idx * 0.5, text))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [line for _score, line in scored[:limit]]


def describe_relation_human(src: dict[str, Any], partner: dict[str, Any]) -> str:
    """Turn raw numeric relation dict into plain natural language for LLM context."""
    rel = (src.get("relations") or {}).get(partner.get("id"))
    if not isinstance(rel, dict):
        return f"casual neighbors with {partner.get('name', 'them')} (neutral)"
    score = int(rel.get("score", 50))
    label = str(rel.get("label") or "").strip()
    if score >= 75:
        tone = "close and trusting"
    elif score >= 58:
        tone = "warm and friendly"
    elif score <= 30:
        tone = "hostile or deeply suspicious"
    elif score <= 44:
        tone = "tense and guarded"
    else:
        tone = "familiar acquaintances"
    return f"{tone} ({score}/100" + (f", {label})" if label else ")")


def build_npc_soul_brief(
    town: dict[str, Any],
    npc: dict[str, Any],
    *,
    partner: dict[str, Any] | None = None,
) -> str:
    """Render an NPC's living soul state (traits, goal, memories, beliefs, rumors, items) in plain language."""
    day = int(town.get("day", 1))
    name = str(npc.get("name") or npc.get("id") or "Resident")
    role = str(npc.get("roleTitle") or "").strip()
    persona = str(npc.get("personality") or "").strip()
    mood = str(npc.get("mood") or "neutral").strip()

    traits = [_TRAIT_PHRASES.get(str(t), str(t).replace("_", " ")) for t in (npc.get("traits") or []) if t]
    sched_key = str(npc.get("scheduleSlot") or "morning_work")
    sched_txt = _SCHEDULE_PHRASES.get(sched_key, sched_key.replace("_", " "))

    goal = npc.get("currentGoal") if isinstance(npc.get("currentGoal"), dict) else {}
    goal_key = str(goal.get("key") or "inspect_square")
    goal_txt = _GOAL_PHRASES.get(goal_key, goal_key.replace("_", " "))
    goal_loc = resolve_location_label(town, str(goal.get("targetLocationId") or ""))

    lines = [
        f"{name}" + (f" ({role})" if role else "") + f" | mood: {mood}",
        f"  Persona: {persona}" + (f" Traits: {', '.join(traits)}." if traits else ""),
        f"  Routine & Goal: {sched_txt}; currently {goal_txt} near {goal_loc}.",
    ]

    # Scheduled appointments for this resident
    appts = [
        a
        for a in ((town.get("socialLinks") or {}).get("appointments") or [])
        if isinstance(a, dict) and a.get("npcId") == npc.get("id")
    ]
    if appts:
        a0 = appts[0]
        ap_loc = resolve_location_label(town, str(a0.get("locationId") or ""))
        ap_min = int(a0.get("targetMinutes", 720)) % 1440
        lines.append(f"  Appointment: plans to meet at {ap_loc} around {ap_min // 60:02d}:{ap_min % 60:02d}.")

    # Pocket items (distinguishing secret possessions)
    pockets = npc.get("pocketItems") or []
    item_strs: list[str] = []
    for item in pockets[:3]:
        if isinstance(item, dict):
            ik = str(item.get("itemKey") or "").strip()
            if not ik:
                continue
            label = _ITEM_PHRASES.get(ik, ik.replace("_", " "))
            item_strs.append(f"{label} (secret)" if item.get("secret") else label)
        elif isinstance(item, str) and item.strip():
            item_strs.append(_ITEM_PHRASES.get(item.strip(), item.strip().replace("_", " ")))
    if item_strs:
        lines.append(f"  Carrying: {', '.join(item_strs)}.")

    # Nightly core beliefs
    beliefs = [str(b.get("text") or "").strip() for b in (npc.get("coreBeliefs") or [])[:2] if isinstance(b, dict) and b.get("text")]
    if beliefs:
        lines.append(f"  Core beliefs: {' ; '.join(beliefs)}")

    # Rumors & bulletin facts
    known_facts = npc.get("knownFacts") if isinstance(npc.get("knownFacts"), dict) else {}
    fact_notes: list[str] = []
    for fact in list(known_facts.values())[:2]:
        if isinstance(fact, dict) and fact.get("content"):
            src_name = str(fact.get("heardFrom") or "bulletin").strip()
            conf = str(fact.get("confidence") or "candidate")
            tag = "rumor" if conf == "candidate" else conf
            fact_notes.append(f"[{tag} via {src_name}] {str(fact['content'])[:90]}")
    if fact_notes:
        lines.append(f"  Heard notices/rumors: {' ; '.join(fact_notes)}")

    # Weighted top memories
    top_mems = retrieve_top_memories(npc, current_day=day, limit=4)
    if top_mems:
        lines.append(f"  Salient memories: {' | '.join(top_mems)}")

    whisper = str(npc.get("pendingWhisper") or "").strip()
    if whisper:
        lines.append(f"  Sudden inner impulse (act on this NOW): {whisper}")

    if partner is not None:
        lines.append(f"  Attitude toward {partner.get('name', 'partner')}: {describe_relation_human(npc, partner)}")

    return "\n".join(lines)


def _det_rng(seed_text: str) -> random.Random:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def hydrate_living_state(town: dict[str, Any], *, storyteller: str = "") -> dict[str, Any]:
    """Ensure every town & NPC carries v5 Living Agent fields without breaking legacy saves."""
    cur_st = str(storyteller or town.get("storyteller") or "dramatic").strip().lower()
    if cur_st not in VALID_STORYTELLERS:
        cur_st = "dramatic"
    town["storyteller"] = cur_st

    if "storytellerLog" not in town or not isinstance(town.get("storytellerLog"), list):
        town["storytellerLog"] = []
    if "bulletinBoard" not in town or not isinstance(town.get("bulletinBoard"), list):
        town["bulletinBoard"] = []

    seed_base = str(town.get("seed") or town.get("id") or "WORLD")
    locations = [str(l.get("id") or "") for l in (town.get("locations") or []) if isinstance(l, dict) and l.get("id")]
    default_loc = locations[0] if locations else "main_area"

    for idx, npc in enumerate(town.get("npcs") or []):
        if not isinstance(npc, dict):
            continue
        nid = str(npc.get("id") or f"npc-{idx}")
        rng = _det_rng(f"soul:{seed_base}:{nid}")
        if not isinstance(npc.get("traits"), list) or not npc["traits"]:
            picks = rng.sample(list(TRAIT_POOL), k=2)
            npc["traits"] = picks
        if not isinstance(npc.get("currentGoal"), dict):
            goal_key = GOAL_POOL[rng.randrange(len(GOAL_POOL))]
            target_loc = locations[rng.randrange(len(locations))] if locations else default_loc
            npc["currentGoal"] = {
                "key": goal_key,
                "targetLocationId": target_loc,
                "progress": rng.randint(15, 55),
            }
        if not isinstance(npc.get("memoryStream"), list):
            npc["memoryStream"] = []
        if not isinstance(npc.get("coreBeliefs"), list):
            npc["coreBeliefs"] = []
        if not isinstance(npc.get("knownFacts"), dict):
            npc["knownFacts"] = {}
        if not isinstance(npc.get("pocketItems"), list) or not npc["pocketItems"]:
            item_key = POCKET_ITEM_KEYS[(idx + rng.randrange(len(POCKET_ITEM_KEYS))) % len(POCKET_ITEM_KEYS)]
            npc["pocketItems"] = [{"id": f"pk-{nid}-1", "itemKey": item_key, "secret": idx % 2 == 0}]
        if not isinstance(npc.get("scheduleSlot"), str):
            npc["scheduleSlot"] = "morning_work"
    return town


def add_weighted_memory(
    npc: dict[str, Any],
    *,
    day: int,
    text: str,
    importance: int = 5,
    confidence: str = "candidate",
    source: str = "witness",
) -> None:
    """Append a weighted memory with Smallville importance retention & my_ai_town confidence."""
    clean = str(text or "").strip()[:180]
    if not clean:
        return
    stream: list[dict[str, Any]] = npc.setdefault("memoryStream", [])
    # Upgrade existing matching memory from candidate -> supported when corroborated
    for existing in stream:
        if existing.get("text") == clean:
            if existing.get("confidence") == "candidate" and source != "rumor":
                existing["confidence"] = "supported"
            existing["importance"] = min(10, max(int(existing.get("importance", 5)), importance) + 1)
            return

    stream.insert(
        0,
        {
            "id": f"mem-{secrets.token_hex(3)}",
            "day": int(day),
            "text": clean,
            "importance": max(1, min(10, int(importance))),
            "confidence": confidence if confidence in {"candidate", "supported", "rejected"} else "candidate",
            "source": source,
        },
    )
    # Retain up to 24 memories, never evicting core memories (importance >= 8) first
    if len(stream) > 24:
        pinned = [m for m in stream if int(m.get("importance", 5)) >= 8][:12]
        rest = [m for m in stream if m not in pinned][: 24 - len(pinned)]
        npc["memoryStream"] = pinned + rest


def run_nightly_reflection(town: dict[str, Any]) -> None:
    """Synthesize high-importance memories into persistent core beliefs on day transition."""
    hydrate_living_state(town)
    day = int(town.get("day", 1))
    for npc in town.get("npcs") or []:
        stream = npc.get("memoryStream") or []
        important = [m for m in stream if int(m.get("importance", 0)) >= 7]
        if not important:
            continue
        beliefs: list[dict[str, Any]] = npc.setdefault("coreBeliefs", [])
        top = important[0]
        summary = f"Day {day} reflection: {top['text']}"
        if not any(b.get("text") == summary for b in beliefs):
            beliefs.insert(0, {"day": day, "text": summary, "confidence": top.get("confidence", "supported")})
            del beliefs[6:]


def update_schedules_and_goals(town: dict[str, Any]) -> None:
    """Update each NPC's day/night schedule slot, rain shelter redirect & personal goal progress."""
    hydrate_living_state(town)
    mins = int(town.get("minutesOfDay", 480)) % 1440
    weather = str(town.get("weather") or "sunny")
    locs = [l for l in (town.get("locations") or []) if isinstance(l, dict) and l.get("id")]
    loc_ids = [str(l["id"]) for l in locs] or ["main_area"]
    indoor_ids = [
        str(l["id"])
        for l in locs
        if l.get("indoor") is True
        or l.get("customBuilding") is True
        or any(k in str(l["id"]).lower() for k in ("tea", "tavern", "inn", "smithy", "forge", "clinic", "store", "house", "hall", "shrine", "archive", "apothecary"))
    ] or loc_ids[:1]
    custom_indoor_ids = [str(l["id"]) for l in locs if l.get("customBuilding") is True]
    decor_kinds = {str(p.get("kind") or "").lower() for p in (town.get("decorProps") or []) if isinstance(p, dict)}
    has_social_fire = bool(decor_kinds & {"campfire", "brazier", "stone_table"})
    has_market_hub = bool(decor_kinds & {"stall", "build_store", "build_tavern"})
    social_hubs = [
        str(l["id"])
        for l in locs
        if any(k in str(l.get("buildingKind") or l.get("id") or "").lower() for k in ("tavern", "tea", "inn", "council", "shrine", "store"))
    ] or indoor_ids
    appts = {
        str(a.get("npcId")): str(a.get("locationId"))
        for a in ((town.get("socialLinks") or {}).get("appointments") or [])
        if isinstance(a, dict) and a.get("npcId") and a.get("locationId")
    }

    if 360 <= mins < 690:
        slot = "morning_work"
    elif 690 <= mins < 870:
        slot = "midday_tavern"
    elif 870 <= mins < 1110:
        slot = "afternoon_errand"
    elif 1110 <= mins < 1320:
        slot = "evening_social"
    else:
        slot = "night_rest"

    for idx, npc in enumerate(town.get("npcs") or []):
        traits = set(npc.get("traits") or [])
        npc["scheduleSlot"] = "night_prowl" if (slot == "night_rest" and "night_owl" in traits) else slot
        goal = npc.get("currentGoal") or {}
        if npc.get("id") in appts:
            goal["key"] = "keep_appointment"
            goal["targetLocationId"] = appts[npc["id"]]
            npc["statusText"] = "heading_to_appointment"
        elif weather == "rainy":
            # Rain drives outdoor residents indoors to shelter (including player-built custom buildings!)
            goal["targetLocationId"] = indoor_ids[idx % len(indoor_ids)]
            npc["statusText"] = "sheltering_from_rain"
        elif slot in {"midday_tavern", "evening_social"}:
            if slot == "evening_social" and has_social_fire and idx % 2 == 0:
                goal["targetLocationId"] = social_hubs[idx % len(social_hubs)]
                goal["key"] = "gather_rumor"
            elif slot == "midday_tavern" and has_market_hub and custom_indoor_ids:
                goal["targetLocationId"] = custom_indoor_ids[idx % len(custom_indoor_ids)]
            else:
                goal["targetLocationId"] = social_hubs[idx % len(social_hubs)]
        elif custom_indoor_ids and (idx + mins // 180) % 3 == 0:
            # Actively circulate residents into player-built custom landmarks
            goal["targetLocationId"] = custom_indoor_ids[idx % len(custom_indoor_ids)]
        else:
            goal["targetLocationId"] = loc_ids[(idx + mins // 180) % len(loc_ids)]
        prog = int(goal.get("progress", 20)) + (12 if weather != "rainy" else 6)
        if prog >= 100:
            rng = _det_rng(f"goal:{town.get('seed', '')}:{npc.get('id', '')}:{town.get('tickSeq', 0)}")
            goal["key"] = GOAL_POOL[rng.randrange(len(GOAL_POOL))]
            goal["progress"] = 10
        else:
            goal["progress"] = prog
        npc["currentGoal"] = goal


def post_bulletin_note(
    town: dict[str, Any],
    *,
    author_name: str,
    author_id: str = "player",
    title: str,
    content: str,
    is_anonymous: bool = False,
    is_rumor: bool = False,
) -> dict[str, Any]:
    """Pin a physical notice or anonymous letter to the town square bulletin board."""
    hydrate_living_state(town)
    clean_title = str(title or "").strip()[:60]
    clean_content = str(content or "").strip()[:280]
    if not clean_content:
        return {"ok": False, "code": "empty_bulletin"}
    note = {
        "id": f"bul-{int(time.time() * 1000):x}-{secrets.token_hex(2)}",
        "day": int(town.get("day", 1)),
        "authorId": "anonymous" if is_anonymous else str(author_id or "player"),
        "authorName": "Anonymous" if is_anonymous else str(author_name or "Traveler")[:28],
        "title": clean_title or "Town Notice",
        "content": clean_content,
        "isAnonymous": bool(is_anonymous),
        "isRumor": bool(is_rumor),
        "readByNpcIds": [],
        "createdAt": int(time.time() * 1000),
    }
    board: list[dict[str, Any]] = town.setdefault("bulletinBoard", [])
    board.insert(0, note)
    del board[20:]
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "note": note}


def process_bulletin_reading_and_rumors(town: dict[str, Any], tick_seq: int) -> dict[str, Any] | None:
    """Have 1 passing NPC read an unread physical bulletin note and optionally distort it as gossip."""
    hydrate_living_state(town)
    board = town.get("bulletinBoard") or []
    npcs = town.get("npcs") or []
    if not board or not npcs:
        return None

    reader = npcs[tick_seq % len(npcs)]
    unread = next((n for n in board if reader["id"] not in (n.get("readByNpcIds") or [])), None)
    if unread is None:
        return None

    unread.setdefault("readByNpcIds", []).append(reader["id"])
    traits = set(reader.get("traits") or [])
    day = int(town.get("day", 1))

    # Skeptics doubt anonymous notices; gossipers amplify them!
    conf = "candidate"
    text = f"[Bulletin] {unread['title']}: {unread['content']}"
    add_weighted_memory(reader, day=day, text=text, importance=7 if unread.get("isAnonymous") else 6, confidence=conf, source="bulletin")
    facts = reader.setdefault("knownFacts", {})
    facts[unread["id"]] = {
        "content": unread["content"],
        "confidence": conf,
        "distorted": "gossiper" in traits,
        "heardFrom": unread["authorName"],
    }

    # If reader is a gossiper, immediately whisper a distorted version to another resident!
    if "gossiper" in traits and len(npcs) > 1:
        listener = npcs[(tick_seq + 1) % len(npcs)]
        if listener["id"] != reader["id"]:
            rumor_text = f"[Rumor from {reader['name']}] {unread['title']} — {unread['content'][:90]}"
            add_weighted_memory(listener, day=day, text=rumor_text, importance=6, confidence="candidate", source="rumor")
            listener.setdefault("knownFacts", {})[unread["id"]] = {
                "content": unread["content"],
                "confidence": "candidate",
                "distorted": True,
                "heardFrom": reader["name"],
            }
    return {"readerId": reader["id"], "readerName": reader["name"], "noteId": unread["id"], "title": unread["title"]}


def evaluate_storyteller_twist(town: dict[str, Any], tick_seq: int) -> dict[str, Any] | None:
    """RimWorld-style Storyteller Director: injects organic weather, social & world twists."""
    hydrate_living_state(town)
    mode = str(town.get("storyteller") or "dramatic")
    rng = _det_rng(f"storyteller:{town.get('seed', '')}:{town.get('day', 1)}:{tick_seq}:{mode}")

    # Trigger probability per tick depends on storyteller personality
    chance = 0.14 if mode == "peaceful" else (0.28 if mode == "dramatic" else 0.48)
    if rng.random() > chance:
        return None

    if mode == "peaceful":
        pool = ("weather_clear", "market_breeze", "cozy_gathering", "friendly_bulletin")
    elif mode == "dramatic":
        pool = ("sudden_rain", "anonymous_tip", "rivalry_spark", "price_spike", "curfew_whisper")
    else:
        pool = ("sudden_rain", "weather_clear", "anonymous_tip", "rivalry_spark", "price_spike", "cozy_gathering", "surprise_windfall")

    # Preserve the player's chosen opening weather for the first 2 ticks before storyteller twists weather
    if tick_seq <= 2:
        pool = tuple(k for k in pool if k not in {"sudden_rain", "weather_clear"}) or ("anonymous_tip",)

    kind = pool[rng.randrange(len(pool))]
    day = int(town.get("day", 1))
    npcs = town.get("npcs") or []
    detail = ""

    if kind == "sudden_rain":
        town["weather"] = "rainy"
        detail = "weather_rainy"
    elif kind == "weather_clear":
        town["weather"] = "sunny"
        detail = "weather_sunny"
    elif kind == "price_spike":
        market = town.get("market") or []
        if market:
            item = market[rng.randrange(len(market))]
            item["price"] = max(10, int(round(int(item.get("price", 30)) * 1.35)))
            item["trend"] = "up"
            detail = str(item.get("itemId") or "market")
    elif kind == "anonymous_tip" and npcs:
        target = npcs[rng.randrange(len(npcs))]
        post_bulletin_note(
            town,
            author_name="Anonymous",
            author_id="storyteller",
            title=f"Whisper about {target['name']}",
            content=f"Someone spotted {target['name']} carrying a sealed parcel near dusk.",
            is_anonymous=True,
            is_rumor=True,
        )
        detail = str(target["name"])
    elif kind == "rivalry_spark" and len(npcs) >= 2:
        a = npcs[rng.randrange(len(npcs))]
        b = npcs[(rng.randrange(1, len(npcs)) + npcs.index(a)) % len(npcs)]
        for src, dst in ((a, b), (b, a)):
            rel = src.setdefault("relations", {}).setdefault(dst["id"], {"score": 50, "label": "tense", "targetName": dst["name"]})
            rel["score"] = max(5, int(rel.get("score", 50)) - 10)
            rel["label"] = "tense"
        detail = f"{a['name']} <-> {b['name']}"
    elif kind == "cozy_gathering" and npcs:
        for n in npcs[:3]:
            n["mood"] = "happy"
            n["trust"] = min(100, int(n.get("trust", 50)) + 4)
        detail = "plaza_warmth"
    elif kind == "surprise_windfall":
        town["gold"] = int(town.get("gold", 300)) + 45
        detail = "+45G"
    else:
        if npcs:
            author = npcs[rng.randrange(len(npcs))]
            post_bulletin_note(
                town,
                author_name=author["name"],
                author_id=author["id"],
                title=f"Note from {author['name']}",
                content=f"Fresh tea and rumors waiting at the square today.",
                is_anonymous=False,
            )
            detail = author["name"]

    event = {
        "id": f"st-{tick_seq}-{secrets.token_hex(2)}",
        "day": day,
        "tickSeq": tick_seq,
        "storyteller": mode,
        "kind": kind,
        "detail": detail,
    }
    st_log: list[dict[str, Any]] = town.setdefault("storytellerLog", [])
    st_log.insert(0, event)
    del st_log[20:]
    return event


def generate_procedural_cast(
    seed: str,
    *,
    count: int = 6,
    theme_id: str = "qingyun",
    language: str = "zh-CN",
) -> list[dict[str, Any]]:
    """One-click Procedural Cast Gene-Forge: generates a localized ensemble with pre-wired ties & traits."""
    rng = _det_rng(f"castforge:{seed}:{theme_id}")
    wardrobe = list_sprite_wardrobe()
    preferred = [w for w in wardrobe if w.get("worldId") == theme_id] or wardrobe
    pool = preferred + [w for w in wardrobe if w not in preferred]

    raw_archetypes = get_npc_archetypes(language)
    archetypes: list[tuple[str, str, str, str]] = [
        (str(row[0]), str(row[1]), str(row[2]), str(row[3]))
        for row in raw_archetypes
        if isinstance(row, list) and len(row) >= 4
    ]
    if not archetypes:
        archetypes = [
            ("Lin Mo", "Clockmaker", "Obsessed with precision; remembers every midnight visitor.", "Time rarely stands still here."),
            ("Rowan", "Cartographer", "Maps forgotten shortcuts and trades rumors for rare tea.", "No alley is truly empty."),
        ]
    rng.shuffle(archetypes)
    chosen = archetypes[: max(2, min(len(archetypes), count))]

    cast: list[dict[str, Any]] = []
    for idx, (name, role, persona, greet) in enumerate(chosen):
        skin = pool[idx % len(pool)] if pool else {}
        traits = rng.sample(list(TRAIT_POOL), k=2)
        cast.append(
            {
                "id": f"npc-forge-{idx + 1}-{secrets.token_hex(2)}",
                "name": name,
                "roleTitle": role,
                "personality": persona,
                "greeting": greet,
                "avatarUrl": str(skin.get("portraitUrl") or ""),
                "spriteSheetUrl": str(skin.get("spriteSheetUrl") or ""),
                "accentColor": ("#d4a656", "#34d399", "#818cf8", "#f472b6", "#f59e0b", "#38bdf8")[idx % 6],
                "traits": traits,
            }
        )
    return cast
