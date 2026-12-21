"""TRPG Core Gameplay Engine for DiceFrame Worlds (/town).

Implements:
- Fate Seed deterministic mystery/drama state (culprit, red herring, motive, clue graph)
- Doom Clock countdown & urgency tracking (disabled cleanly in Aquarium mode)
- Real TRPG Skill Check engine (d20 / d100 / narrative) with world-state consequences
- Formal Accusation & 4-Ending Resolver + Chronicle Summary
- Building Plots, Layer 1 Decor Props, Multi-Zone Atlas & Legacy Save Hydration

Zero runtime CJK literals: all UI strings resolve cleanly via frontend copy.ts keys.
"""

from __future__ import annotations

import hashlib
import random
import secrets
import time
from typing import Any

VALID_PLAY_MODES = frozenset({"trpg", "aquarium", "sandbox"})
VALID_RULE_SYSTEMS = frozenset({"d20", "d100", "narrative"})
VALID_SKILLS = ("perception", "insight", "persuasion", "stealth")
VALID_MOTIVE_KEYS = (
    "stolen_ledger",
    "broken_oath",
    "hidden_heirloom",
    "smuggled_relic",
    "secret_pact",
)
_ORIGIN_STAT_PRESETS: dict[str, dict[str, int]] = {
    "farmer": {"perception": 3, "insight": 2, "persuasion": 2, "stealth": 2},
    "merchant": {"perception": 2, "insight": 3, "persuasion": 4, "stealth": 1},
    "miner": {"perception": 4, "insight": 2, "persuasion": 1, "stealth": 3},
}


def _det_rng(seed_text: str) -> random.Random:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _clamp_stat(value: Any, default: int = 2) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        v = default
    return max(1, min(5, v))


def normalize_avatar_stats(raw: dict[str, Any] | None, *, origin: str = "farmer") -> dict[str, int]:
    preset = _ORIGIN_STAT_PRESETS.get(origin, _ORIGIN_STAT_PRESETS["farmer"])
    if not isinstance(raw, dict):
        return dict(preset)
    return {
        skill: _clamp_stat(raw.get(skill), preset[skill])
        for skill in VALID_SKILLS
    }


def build_default_building_plots(town: dict[str, Any]) -> list[dict[str, Any]]:
    """Create upgradable Layer-1 building plots anchored to the town's real locations."""
    locations = list(town.get("locations") or [])
    plots: list[dict[str, Any]] = []
    for idx, loc in enumerate(locations[:6]):
        if not isinstance(loc, dict):
            continue
        loc_id = str(loc.get("id") or f"loc-{idx}").strip()
        bx = int(loc.get("x", 320 + idx * 180))
        by = int(loc.get("y", 260 + (idx % 2) * 180))
        bw = max(96, min(280, int(loc.get("w", 160))))
        bh = max(96, min(240, int(loc.get("h", 140))))
        plots.append(
            {
                "id": f"plot-{loc_id}",
                "locationId": loc_id,
                "name": str(loc.get("name") or loc_id),
                "level": 1,
                "maxLevel": 3,
                "x": bx + bw // 2,
                "y": by + bh,
                "width": bw,
                "height": bh,
                "customImageUrl": "",
                "styleTag": "",
                "upgradeCostGold": 140,
                "upgradeCostWood": 6,
            }
        )
    return plots


def build_default_zones(town: dict[str, Any]) -> list[dict[str, Any]]:
    """Initialize a Multi-Zone Atlas: Main Overworld + Indoor Sanctuary / Custom Chamber."""
    theme_id = str(town.get("themeId") or "mistbrook")
    main_map = str(town.get("mapUrl") or f"/v2-assets/town-assets/worlds/{theme_id}/background.webp")
    main_tmj = str(town.get("tmjUrl") or f"/v2-assets/town-assets/worlds/{theme_id}/map.tmj")
    return [
        {
            "id": "main",
            "kind": "overworld",
            "nameKey": "zoneMain",
            "customName": str(town.get("name") or theme_id),
            "mapUrl": main_map,
            "tmjUrl": main_tmj,
            "worldWidth": int(town.get("worldWidth", 2752)),
            "worldHeight": int(town.get("worldHeight", 1536)),
            "isCustom": False,
        },
        {
            "id": "sanctuary",
            "kind": "interior",
            "nameKey": "zoneSanctuary",
            "customName": "",
            "mapUrl": main_map,
            "tmjUrl": main_tmj,
            "worldWidth": int(town.get("worldWidth", 2752)),
            "worldHeight": int(town.get("worldHeight", 1536)),
            "isCustom": False,
        },
    ]


def _build_fate_seed(town: dict[str, Any], seed_code: str) -> dict[str, Any]:
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    objects = [o for o in (town.get("interactiveObjects") or []) if isinstance(o, dict) and o.get("id")]
    rng = _det_rng(f"fate:{town.get('themeId', 'mistbrook')}:{seed_code}")

    if not npcs:
        return {
            "code": seed_code,
            "culpritNpcId": "",
            "redHerringNpcId": "",
            "motiveKey": VALID_MOTIVE_KEYS[0],
            "revealed": False,
            "clues": [],
        }

    ordered = list(npcs)
    rng.shuffle(ordered)
    culprit = ordered[0]
    red_herring = ordered[1] if len(ordered) > 1 else ordered[0]
    witness = ordered[2] if len(ordered) > 2 else ordered[-1]
    motive_key = VALID_MOTIVE_KEYS[rng.randrange(len(VALID_MOTIVE_KEYS))]

    clues: list[dict[str, Any]] = [
        {
            "id": "clue-culprit-tell",
            "targetType": "npc",
            "targetId": str(culprit["id"]),
            "targetName": str(culprit.get("name") or culprit["id"]),
            "skill": "insight",
            "dc": 13,
            "clueKey": "clue_nervous_alibi",
            "pointsToNpcId": str(culprit["id"]),
            "discovered": False,
            "discoveredByCheckId": "",
        },
        {
            "id": "clue-witness-whisper",
            "targetType": "npc",
            "targetId": str(witness["id"]),
            "targetName": str(witness.get("name") or witness["id"]),
            "skill": "persuasion",
            "dc": 11,
            "clueKey": "clue_midnight_sighting",
            "pointsToNpcId": str(culprit["id"]),
            "discovered": False,
            "discoveredByCheckId": "",
        },
        {
            "id": "clue-red-herring",
            "targetType": "npc",
            "targetId": str(red_herring["id"]),
            "targetName": str(red_herring.get("name") or red_herring["id"]),
            "skill": "stealth",
            "dc": 12,
            "clueKey": "clue_cleared_alibi",
            "pointsToNpcId": str(red_herring["id"]),
            "discovered": False,
            "discoveredByCheckId": "",
        },
    ]

    if objects:
        chosen_obj = objects[rng.randrange(len(objects))]
        clues.append(
            {
                "id": "clue-physical-evidence",
                "targetType": "object",
                "targetId": str(chosen_obj["id"]),
                "targetName": str(chosen_obj.get("name") or chosen_obj["id"]),
                "skill": "perception",
                "dc": 11,
                "clueKey": "clue_physical_trace",
                "pointsToNpcId": str(culprit["id"]),
                "discovered": False,
                "discoveredByCheckId": "",
            }
        )
    else:
        clues.append(
            {
                "id": "clue-scene-trace",
                "targetType": "scene",
                "targetId": "town_square",
                "targetName": str(town.get("name") or "Square"),
                "skill": "perception",
                "dc": 11,
                "clueKey": "clue_physical_trace",
                "pointsToNpcId": str(culprit["id"]),
                "discovered": False,
                "discoveredByCheckId": "",
            }
        )

    return {
        "code": seed_code,
        "culpritNpcId": str(culprit["id"]),
        "redHerringNpcId": str(red_herring["id"]),
        "motiveKey": motive_key,
        "revealed": False,
        "clues": clues,
    }


def _clock_urgency(remaining: int, total: int) -> str:
    if total <= 0:
        return "calm"
    if remaining <= 0:
        return "expired"
    ratio = remaining / max(1, total)
    if ratio <= 0.25:
        return "critical"
    if ratio <= 0.55:
        return "rising"
    return "calm"


def initialize_gameplay_state(
    town: dict[str, Any],
    *,
    play_mode: str = "trpg",
    rule_system: str = "d20",
    doom_ticks: int | None = None,
    avatar_stats: dict[str, Any] | None = None,
    art_style: dict[str, Any] | None = None,
    custom_scenario: dict[str, Any] | None = None,
    custom_lore_entries: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Attach TRPG gameplay, Fate Seed, Doom Clock, plots, zones & 4-source lore to a town."""
    clean_mode = play_mode if play_mode in VALID_PLAY_MODES else "trpg"
    clean_rule = rule_system if rule_system in VALID_RULE_SYSTEMS else "d20"
    origin = str((town.get("playerProfile") or {}).get("origin") or "farmer")

    scenario_kind = str(town.get("scenarioKind") or "mystery").strip().lower()
    if doom_ticks is None:
        resolved_ticks = 0
    else:
        try:
            resolved_ticks = max(0, min(48, int(doom_ticks)))
        except (TypeError, ValueError):
            resolved_ticks = 0
    if clean_mode == "aquarium" or scenario_kind != "mystery":
        resolved_ticks = 0

    seed_code = str(town.get("seed") or "FATE-2026").strip()[:40]
    town["playMode"] = clean_mode
    town["ruleSystem"] = clean_rule
    town["avatarStats"] = normalize_avatar_stats(avatar_stats, origin=origin)
    town["fateSeed"] = _build_fate_seed(town, seed_code)
    town["doomClock"] = {
        "enabled": resolved_ticks > 0,
        "total": resolved_ticks,
        "remaining": resolved_ticks,
        "urgency": _clock_urgency(resolved_ticks, resolved_ticks),
    }
    town["checkLog"] = []
    town["endingState"] = None

    style_in = art_style if isinstance(art_style, dict) else {}
    town["artStyle"] = {
        "preset": str(style_in.get("preset") or "watercolor_rpg").strip()[:40],
        "prompt": str(style_in.get("prompt") or "").strip()[:280],
    }

    if isinstance(custom_scenario, dict) and str(custom_scenario.get("title") or "").strip():
        phases = [
            str(p).strip()[:80]
            for p in (custom_scenario.get("phases") or [])
            if str(p).strip()
        ][:4]
        town["scenario"] = {
            "title": str(custom_scenario.get("title") or "").strip()[:72],
            "hook": str(custom_scenario.get("hook") or "").strip()[:260],
            "phases": phases or ["Act I", "Act II", "Act III"],
            "phaseIndex": 0,
            "currentPhase": (phases or ["Act I"])[0],
            "source": str(custom_scenario.get("source") or "custom").strip()[:24],
        }

    normalized_lore: list[dict[str, Any]] = []
    for idx, entry in enumerate(custom_lore_entries or []):
        if not isinstance(entry, dict):
            continue
        title = str(entry.get("title") or entry.get("name") or f"Entry {idx + 1}").strip()[:80]
        content = str(entry.get("content") or "").strip()[:1200]
        if not content:
            continue
        raw_kw = entry.get("keywords")
        if isinstance(raw_kw, str):
            kws = [k.strip()[:40] for k in raw_kw.split(",") if k.strip()][:12]
        elif isinstance(raw_kw, list):
            kws = [str(k).strip()[:40] for k in raw_kw if str(k).strip()][:12]
        else:
            kws = []
        normalized_lore.append(
            {
                "id": str(entry.get("id") or f"lore-{secrets.token_hex(4)}"),
                "title": title,
                "keywords": kws,
                "content": content,
                "source": str(entry.get("source") or "manual")[:20],
            }
        )
    town["customLoreEntries"] = normalized_lore[:80]
    town["buildingPlots"] = build_default_building_plots(town)
    town["decorProps"] = []
    town["zones"] = build_default_zones(town)
    town["activeZoneId"] = "main"
    town["visitors"] = []
    return town


def ensure_gameplay_state(town: dict[str, Any]) -> dict[str, Any]:
    """Non-destructively hydrate legacy saves with TRPG & World Forge fields."""
    if "playMode" not in town:
        town["playMode"] = "sandbox" if town.get("sandboxEnabled") else "trpg"
    if "ruleSystem" not in town:
        town["ruleSystem"] = "d20"
    if "avatarStats" not in town or not isinstance(town.get("avatarStats"), dict):
        origin = str((town.get("playerProfile") or {}).get("origin") or "farmer")
        town["avatarStats"] = normalize_avatar_stats(None, origin=origin)
    if "fateSeed" not in town or not isinstance(town.get("fateSeed"), dict):
        town["fateSeed"] = _build_fate_seed(town, str(town.get("seed") or "FATE-2026"))
    if "doomClock" not in town or not isinstance(town.get("doomClock"), dict):
        town["doomClock"] = {
            "enabled": False,
            "total": 0,
            "remaining": 0,
            "urgency": "calm",
        }
    if "checkLog" not in town or not isinstance(town.get("checkLog"), list):
        town["checkLog"] = []
    if "endingState" not in town:
        town["endingState"] = None
    if "artStyle" not in town or not isinstance(town.get("artStyle"), dict):
        town["artStyle"] = {"preset": "watercolor_rpg", "prompt": ""}
    if "customLoreEntries" not in town or not isinstance(town.get("customLoreEntries"), list):
        town["customLoreEntries"] = []
    if "buildingPlots" not in town or not isinstance(town.get("buildingPlots"), list):
        town["buildingPlots"] = build_default_building_plots(town)
    if "decorProps" not in town or not isinstance(town.get("decorProps"), list):
        town["decorProps"] = []
    if "zones" not in town or not isinstance(town.get("zones"), list) or not town["zones"]:
        town["zones"] = build_default_zones(town)
    if not town.get("activeZoneId"):
        town["activeZoneId"] = str(town["zones"][0]["id"])
    if "visitors" not in town or not isinstance(town.get("visitors"), list):
        town["visitors"] = []
    return town


def _build_ending_state(
    town: dict[str, Any],
    *,
    ending_key: str,
    accused_npc_id: str,
    motive_note: str = "",
) -> dict[str, Any]:
    fate = town.get("fateSeed") or {}
    fate["revealed"] = True
    culprit_id = str(fate.get("culpritNpcId") or "")
    npcs = town.get("npcs") or []
    culprit_npc = next((n for n in npcs if n.get("id") == culprit_id), None)
    accused_npc = next((n for n in npcs if n.get("id") == accused_npc_id), None)
    clues = list(fate.get("clues") or [])
    discovered = [c for c in clues if c.get("discovered")]

    ending = {
        "endingKey": ending_key,
        "resolvedAt": int(time.time() * 1000),
        "day": int(town.get("day", 1)),
        "tickSeq": int(town.get("tickSeq", 0)),
        "accusedNpcId": accused_npc_id,
        "accusedNpcName": str((accused_npc or {}).get("name") or accused_npc_id),
        "culpritNpcId": culprit_id,
        "culpritNpcName": str((culprit_npc or {}).get("name") or culprit_id),
        "motiveKey": str(fate.get("motiveKey") or VALID_MOTIVE_KEYS[0]),
        "motiveNote": str(motive_note or "").strip()[:240],
        "cluesDiscovered": len(discovered),
        "cluesTotal": len(clues),
        "checksTaken": len(town.get("checkLog") or []),
    }
    town["endingState"] = ending
    return ending


def tick_doom_clock(town: dict[str, Any], delta: int = 1) -> dict[str, Any] | None:
    """Decrement Doom Clock only in mystery scenario when enabled; triggers expiry ending at 0."""
    ensure_gameplay_state(town)
    if str(town.get("scenarioKind") or "mystery").strip().lower() != "mystery":
        return None
    if town.get("endingState") is not None:
        return None
    clock = town["doomClock"]
    if not clock.get("enabled") or int(clock.get("total", 0)) <= 0:
        return None
    rem = max(0, int(clock.get("remaining", 0)) - max(1, int(delta)))
    clock["remaining"] = rem
    clock["urgency"] = _clock_urgency(rem, int(clock.get("total", 0)))
    if rem == 0:
        return _build_ending_state(town, ending_key="culprit_escaped", accused_npc_id="")
    return None


def perform_skill_check(
    town: dict[str, Any],
    *,
    target_type: str,
    target_id: str,
    skill: str,
    approach_text: str = "",
    rng_seed: int | None = None,
) -> dict[str, Any]:
    """Execute a TRPG skill check (d20 / d100 / narrative) with real world consequences."""
    ensure_gameplay_state(town)
    clean_skill = str(skill or "perception").strip().lower()
    if clean_skill not in VALID_SKILLS:
        return {"ok": False, "code": "invalid_skill"}
    clean_target_type = str(target_type or "scene").strip().lower()
    if clean_target_type not in {"npc", "object", "scene"}:
        return {"ok": False, "code": "invalid_target_type"}
    clean_target_id = str(target_id or "town_square").strip()[:64]
    clean_approach = str(approach_text or "").strip()[:200]

    npcs = town.get("npcs") or []
    target_npc = next((n for n in npcs if n.get("id") == clean_target_id), None) if clean_target_type == "npc" else None
    objects = town.get("interactiveObjects") or []
    target_obj = next((o for o in objects if o.get("id") == clean_target_id), None) if clean_target_type == "object" else None
    target_name = str(
        (target_npc or {}).get("name")
        or (target_obj or {}).get("name")
        or clean_target_id
    )

    fate = town["fateSeed"]
    clues: list[dict[str, Any]] = fate.get("clues") or []
    matching_clue = next(
        (
            c
            for c in clues
            if not c.get("discovered")
            and c.get("targetType") == clean_target_type
            and c.get("targetId") == clean_target_id
        ),
        None,
    )
    if matching_clue is None:
        # Allow any matching skill check on an undiscovered clue if player investigates generally
        matching_clue = next(
            (c for c in clues if not c.get("discovered") and c.get("skill") == clean_skill),
            None,
        )

    base_dc = int((matching_clue or {}).get("dc", 12))
    stats = town["avatarStats"]
    stat_val = int(stats.get(clean_skill, 2))
    rule_system = str(town.get("ruleSystem") or "d20")

    rng = random.Random(rng_seed) if rng_seed is not None else random.SystemRandom()

    if rule_system == "d100":
        die_sides = 100
        roll = rng.randint(1, 100)
        threshold = max(25, min(85, 35 + stat_val * 10))
        total = roll
        dc = threshold
        if roll <= 5:
            outcome = "crit_success"
        elif roll >= 96:
            outcome = "crit_failure"
        elif roll <= threshold:
            outcome = "success"
        else:
            outcome = "failure"
    elif rule_system == "narrative":
        die_sides = 0
        roll = 0
        total = stat_val
        dc = 2
        outcome = "crit_success" if stat_val >= 4 else "success"
    else:
        die_sides = 20
        roll = rng.randint(1, 20)
        total = roll + stat_val
        dc = base_dc
        if roll == 20:
            outcome = "crit_success"
        elif roll == 1:
            outcome = "crit_failure"
        elif total >= dc:
            outcome = "success"
        else:
            outcome = "failure"

    check_id = f"chk-{int(time.time() * 1000):x}-{secrets.token_hex(2)}"
    unlocked_clue: dict[str, Any] | None = None
    effect_key = "no_change"
    trust_delta = 0

    if outcome in {"crit_success", "success"}:
        if matching_clue is not None:
            matching_clue["discovered"] = True
            matching_clue["discoveredByCheckId"] = check_id
            unlocked_clue = dict(matching_clue)
            effect_key = "clue_unlocked"
        else:
            effect_key = "insight_gained"

        if target_npc is not None:
            trust_delta = 12 if outcome == "crit_success" else 6
            target_npc["trust"] = max(0, min(100, int(target_npc.get("trust", 50)) + trust_delta))
            target_npc["mood"] = "happy" if clean_skill == "persuasion" else "surprised"
            if outcome == "crit_success" and not target_npc.get("innerThought"):
                target_npc["innerThought"] = f"[{clean_skill}] {fate.get('motiveKey', 'secret')}"
    else:
        effect_key = "suspicion_raised" if outcome == "crit_failure" else "check_missed"
        if target_npc is not None:
            trust_delta = -12 if outcome == "crit_failure" else -5
            target_npc["trust"] = max(0, min(100, int(target_npc.get("trust", 50)) + trust_delta))
            target_npc["mood"] = "serious"
            memories = target_npc.setdefault("memories", [])
            memories.insert(0, f"Noticed an awkward {clean_skill} attempt.")
            del memories[10:]

    # Doom Clock ticks by 1 on normal check, +2 on crit failure
    clock_delta = 2 if outcome == "crit_failure" else 1
    expired_ending = tick_doom_clock(town, delta=clock_delta)

    record = {
        "id": check_id,
        "timestamp": int(time.time() * 1000),
        "day": int(town.get("day", 1)),
        "ruleSystem": rule_system,
        "skill": clean_skill,
        "targetType": clean_target_type,
        "targetId": clean_target_id,
        "targetName": target_name,
        "approach": clean_approach,
        "dieSides": die_sides,
        "roll": roll,
        "modifier": stat_val,
        "total": total,
        "dc": dc,
        "outcome": outcome,
        "effectKey": effect_key,
        "trustDelta": trust_delta,
        "unlockedClue": unlocked_clue,
    }
    log = town.setdefault("checkLog", [])
    log.insert(0, record)
    del log[40:]

    town["updatedAt"] = int(time.time() * 1000)
    return {
        "ok": True,
        "check": record,
        "ending": expired_ending,
    }


def resolve_accusation(
    town: dict[str, Any],
    *,
    accused_npc_id: str,
    motive_note: str = "",
) -> dict[str, Any]:
    """Resolve the scenario with a formal accusation or peaceful truce (mystery scenario only)."""
    ensure_gameplay_state(town)
    if str(town.get("scenarioKind") or "mystery").strip().lower() != "mystery":
        return {"ok": False, "code": "not_mystery_scenario"}
    clean_accused = str(accused_npc_id or "").strip()
    if not clean_accused:
        return {"ok": False, "code": "missing_accused_npc"}

    fate = town["fateSeed"]
    culprit_id = str(fate.get("culpritNpcId") or "")
    clues = list(fate.get("clues") or [])
    discovered_count = sum(1 for c in clues if c.get("discovered"))

    if clean_accused == "peace_pact":
        ending_key = "peaceful_pact"
    elif clean_accused == culprit_id and discovered_count >= 2:
        ending_key = "true_culprit_caught"
    elif clean_accused == culprit_id:
        ending_key = "lucky_arrest"
    else:
        ending_key = "wrong_accusation"

    ending = _build_ending_state(
        town,
        ending_key=ending_key,
        accused_npc_id=clean_accused,
        motive_note=motive_note,
    )
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "ending": ending}
