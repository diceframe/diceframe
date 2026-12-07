"""Phase 2 Multi-Scenario State Machines & Deep Social Interactions for DiceFrame Worlds (/town).

Implements:
1. Upgraded TRPG Mystery:
   - Confront NPC face-to-face with a discovered clue (culprit break / alibi clear)
   - Culprit counterplay: plants a framing anonymous note on the physical bulletin board
2. Council Vote Game (inspired by my_ai_town Swordholder / council politics):
   - Phases: campaign -> speeches -> voting -> verdict
   - Player daytime lobbying (persuasion + trust) & visible inner-thought ballots
3. Unique Relic Hunt (inspired by my_ai_town Island Flare scarcity):
   - Single unique relic held in one resident's pocketItems
   - Trade / Steal / Ally actions + autonomous NPC theft/handover during ticks
4. Deep Avatar Social Links:
   - Possess any NPC (switch avatar skin + hide AI double)
   - Companion Follow ("Come with me" smooth live following in Phaser)
   - Scheduled Appointments (book location + time, overriding NPC schedule pathfinding)

Zero runtime CJK literals: all UI copy resolves cleanly through frontend copy.ts keys.
"""

from __future__ import annotations

import hashlib
import random
import secrets
import time
from typing import Any

from .gameplay import ensure_gameplay_state
from .living import add_weighted_memory, hydrate_living_state, post_bulletin_note
from .themes import get_scenario_template, get_theme

VALID_SCENARIO_KINDS = frozenset(
    {"mystery", "council_vote", "relic_hunt", "werewolf", "battle_royale", "slice_of_life"}
)
_COUNCIL_PHASES = ("campaign", "speeches", "voting", "verdict")
_COUNCIL_TOPICS = ("curfew_decree", "bridge_toll", "festival_steward", "archive_key")
_RELIC_KEYS = ("jade_seal", "brass_astrolabe", "starlight_compass", "crimson_key")
_WEREWOLF_PHASES = ("day_social", "dusk_vote", "night_action", "dawn_report")
_BR_SUPPLY_KINDS = ("blade", "medkit", "rations", "harpoon")


def _det_rng(seed_text: str) -> random.Random:
    digest = hashlib.sha256(seed_text.encode("utf-8")).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def _build_council_vote(town: dict[str, Any]) -> dict[str, Any]:
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    rng = _det_rng(f"council:{town.get('seed', '')}:{town.get('day', 1)}")
    candidates = [
        {"npcId": str(n["id"]), "name": str(n.get("name") or n["id"]), "roleTitle": str(n.get("roleTitle") or "")}
        for n in npcs[:3]
    ]
    return {
        "round": 1,
        "topicKey": _COUNCIL_TOPICS[rng.randrange(len(_COUNCIL_TOPICS))],
        "phase": "campaign",
        "candidates": candidates,
        "endorsements": {},  # voterNpcId -> candidateNpcId (lobbied by player)
        "ballots": [],       # [{voterId, voterName, candidateId, candidateName, reasonKey}]
        "winnerNpcId": "",
        "winnerName": "",
    }


def _build_relic_hunt(town: dict[str, Any]) -> dict[str, Any]:
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    rng = _det_rng(f"relic:{town.get('seed', '')}:{town.get('themeId', '')}")
    relic_key = _RELIC_KEYS[rng.randrange(len(_RELIC_KEYS))]
    holder_type = "hidden"
    holder_id = ""
    holder_name = ""
    if npcs:
        holder = npcs[rng.randrange(len(npcs))]
        holder_type = "npc"
        holder_id = str(holder["id"])
        holder_name = str(holder.get("name") or holder_id)
        pockets = holder.setdefault("pocketItems", [])
        if not any((isinstance(p, dict) and p.get("itemKey") == relic_key) or p == relic_key for p in pockets):
            pockets.append({"id": f"relic-{relic_key}", "itemKey": relic_key, "secret": True})
    return {
        "relicId": f"relic-{relic_key}",
        "relicKey": relic_key,
        "holderType": holder_type,
        "holderId": holder_id,
        "holderName": holder_name,
        "alliedHolderId": "",
        "transferLog": [],
    }


def _build_werewolf_game(town: dict[str, Any]) -> dict[str, Any]:
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    rng = _det_rng(f"werewolf:{town.get('seed', '')}:{town.get('id', '')}")
    ids = [str(n["id"]) for n in npcs]
    shuffled = list(ids)
    rng.shuffle(shuffled)
    role_pool = ["werewolf", "seer", "guard"] if len(shuffled) <= 4 else ["werewolf", "werewolf", "seer", "witch", "guard"]
    seats: list[dict[str, Any]] = []
    role_by_id: dict[str, str] = {}
    for i, nid in enumerate(shuffled):
        role_by_id[nid] = role_pool[i] if i < len(role_pool) else "villager"
    for seat_no, n in enumerate(npcs, start=1):
        nid = str(n["id"])
        seats.append(
            {
                "seatNo": seat_no,
                "npcId": nid,
                "name": str(n.get("name") or nid),
                "role": role_by_id.get(nid, "villager"),
                "alive": True,
                "eliminatedReason": "",
            }
        )
    return {
        "round": 1,
        "phase": "day_social",
        "hideRoles": True,
        "seats": seats,
        "ballots": [],
        "nightLog": [],
        "winner": "",
    }


def _build_battle_royale(town: dict[str, Any]) -> dict[str, Any]:
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    survivors: list[dict[str, Any]] = []
    for seat_no, n in enumerate(npcs, start=1):
        nid = str(n["id"])
        survivors.append(
            {
                "seatNo": seat_no,
                "npcId": nid,
                "name": str(n.get("name") or nid),
                "hp": 100,
                "alive": True,
                "weapon": "",
                "kills": 0,
            }
        )
    return {
        "tideRing": 1,
        "maxRings": 5,
        "rescueBoatArrived": False,
        "supplyDrops": [{"ring": 1, "itemKey": "rations"}],
        "survivors": survivors,
        "combatLog": [],
        "winnerNpcId": "",
        "winnerName": "",
    }


def sync_scenario_narrative(town: dict[str, Any], *, force: bool = False) -> None:
    """Keep town['scenario'] (title, hook, phases, clues) strictly aligned with town['scenarioKind'].

    Preserves user-authored custom / DF adventure scenarios. When scenarioKind matches the theme's
    native defaultScenarioKind, uses the theme's hand-crafted story; otherwise applies the matching
    rule template from `_scenarios.json` so e.g. Snow Village + Mystery never bleeds Werewolf lore.
    """
    cur_sc = town.get("scenario") if isinstance(town.get("scenario"), dict) else {}
    src = str(cur_sc.get("source") or "").strip().lower()
    if src in {"custom", "df_adventure", "ai"}:
        return

    kind = str(town.get("scenarioKind") or "mystery").strip().lower()
    if kind not in VALID_SCENARIO_KINDS:
        kind = "mystery"
    theme = get_theme(str(town.get("themeId") or "qingyun"))
    theme_default_kind = str(theme.get("defaultScenarioKind") or "mystery").strip().lower()
    theme_sc = theme.get("scenario") if isinstance(theme.get("scenario"), dict) else {}

    # Detect stale/mismatched saves created before scenario-first decoupling
    bound_kind = str(cur_sc.get("scenarioKind") or "").strip().lower()
    theme_title = str(theme_sc.get("title") or "").strip()
    is_mismatched_legacy = (
        not bound_kind
        and kind != theme_default_kind
        and bool(theme_title)
        and str(cur_sc.get("title") or "").strip() == theme_title
    )
    if not force and not is_mismatched_legacy and bound_kind == kind and cur_sc.get("title"):
        return
    if not force and not is_mismatched_legacy and not bound_kind and kind == theme_default_kind and cur_sc.get("title"):
        cur_sc["scenarioKind"] = kind
        return

    if kind == theme_default_kind and theme_sc.get("title"):
        next_sc = {
            "title": str(theme_sc.get("title") or town.get("name") or ""),
            "hook": str(theme_sc.get("hook") or ""),
            "phases": list(theme_sc.get("phases") or []),
            "phaseIndex": 0,
            "currentPhase": str((theme_sc.get("phases") or [""])[0]),
            "clues": [dict(c) for c in (theme_sc.get("clues") or []) if isinstance(c, dict)],
            "scenarioKind": kind,
        }
    else:
        tpl = get_scenario_template(kind)
        town_name = str(town.get("name") or theme.get("name") or "").strip()
        tpl_title = str(tpl.get("title") or kind).strip()
        phases = list(tpl.get("phases") or [])
        next_sc = {
            "title": f"{town_name} · {tpl_title}" if town_name else tpl_title,
            "hook": str(tpl.get("hook") or ""),
            "phases": phases,
            "phaseIndex": 0,
            "currentPhase": str(phases[0]) if phases else "",
            "clues": [dict(c) for c in (tpl.get("clues") or []) if isinstance(c, dict)],
            "scenarioKind": kind,
        }
    town["scenario"] = next_sc


def ensure_scenario_engines(town: dict[str, Any]) -> None:
    """Idempotently hydrate Phase 2 scenario state machines & social links."""
    ensure_gameplay_state(town)
    hydrate_living_state(town)

    kind = str(town.get("scenarioKind") or "mystery").strip().lower()
    if kind not in VALID_SCENARIO_KINDS:
        kind = "mystery"
    town["scenarioKind"] = kind
    sync_scenario_narrative(town, force=False)

    # Non-mystery modes own their own win conditions; never leak mystery Doom Clock / culprit_escaped
    if kind != "mystery":
        clock = town.get("doomClock")
        if isinstance(clock, dict) and clock.get("enabled"):
            town["doomClock"] = {"enabled": False, "total": 0, "remaining": 0, "urgency": "calm"}
        ending = town.get("endingState")
        if isinstance(ending, dict) and ending.get("endingKey") == "culprit_escaped":
            town["endingState"] = None

    if not isinstance(town.get("councilVote"), dict):
        town["councilVote"] = _build_council_vote(town)
    else:
        cv = town["councilVote"]
        cv.setdefault("round", 1)
        cv.setdefault("topicKey", _COUNCIL_TOPICS[0])
        cv.setdefault("phase", "campaign")
        cv.setdefault("candidates", [])
        cv.setdefault("endorsements", {})
        cv.setdefault("ballots", [])
        cv.setdefault("winnerNpcId", "")
        cv.setdefault("winnerName", "")

    if not isinstance(town.get("relicHunt"), dict):
        town["relicHunt"] = _build_relic_hunt(town)
    else:
        rh = town["relicHunt"]
        rh.setdefault("relicId", "relic-jade_seal")
        rh.setdefault("relicKey", "jade_seal")
        rh.setdefault("holderType", "hidden")
        rh.setdefault("holderId", "")
        rh.setdefault("holderName", "")
        rh.setdefault("alliedHolderId", "")
        rh.setdefault("transferLog", [])

    if not isinstance(town.get("socialLinks"), dict):
        town["socialLinks"] = {
            "possessNpcId": "",
            "companionNpcId": "",
            "appointments": [],
        }
    else:
        sl = town["socialLinks"]
        sl.setdefault("possessNpcId", "")
        sl.setdefault("companionNpcId", "")
        sl.setdefault("appointments", [])

    town.setdefault("clearedNpcIds", [])
    town.setdefault("confrontationLog", [])
    town.setdefault("culpritCounterplayCount", 0)
    town.setdefault("confrontationBonus", 0)

    if not isinstance(town.get("werewolfGame"), dict):
        town["werewolfGame"] = _build_werewolf_game(town)
    else:
        ww = town["werewolfGame"]
        ww.setdefault("round", 1)
        ww.setdefault("phase", "day_social")
        ww.setdefault("hideRoles", True)
        ww.setdefault("seats", [])
        ww.setdefault("ballots", [])
        ww.setdefault("nightLog", [])
        ww.setdefault("winner", "")

    if not isinstance(town.get("battleRoyale"), dict):
        town["battleRoyale"] = _build_battle_royale(town)
    else:
        br = town["battleRoyale"]
        br.setdefault("tideRing", 1)
        br.setdefault("maxRings", 5)
        br.setdefault("rescueBoatArrived", False)
        br.setdefault("supplyDrops", [])
        br.setdefault("survivors", [])
        br.setdefault("combatLog", [])
        br.setdefault("winnerNpcId", "")
        br.setdefault("winnerName", "")


def set_scenario_kind(town: dict[str, Any], kind: str) -> dict[str, Any]:
    """Switch active scenario rule engine and synchronize narrative/phases/clues cleanly."""
    clean = str(kind or "mystery").strip().lower()
    if clean not in VALID_SCENARIO_KINDS:
        return {"ok": False, "code": "invalid_scenario_kind"}
    town["scenarioKind"] = clean
    ensure_scenario_engines(town)
    if clean == "council_vote" and not (town["councilVote"].get("candidates")):
        town["councilVote"] = _build_council_vote(town)
    if clean == "relic_hunt" and not (town["relicHunt"].get("holderId")):
        town["relicHunt"] = _build_relic_hunt(town)
    if clean == "werewolf" and not (town["werewolfGame"].get("seats")):
        town["werewolfGame"] = _build_werewolf_game(town)
    if clean == "battle_royale" and not (town["battleRoyale"].get("survivors")):
        town["battleRoyale"] = _build_battle_royale(town)
    sync_scenario_narrative(town, force=True)
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "scenarioKind": clean}


def confront_npc_with_clue(town: dict[str, Any], *, npc_id: str, clue_id: str) -> dict[str, Any]:
    """Present a discovered clue directly to a resident to trigger breakdown or alibi clearance."""
    ensure_scenario_engines(town)
    npc = next((n for n in (town.get("npcs") or []) if n.get("id") == npc_id), None)
    if npc is None:
        return {"ok": False, "code": "npc_not_found"}

    fate = town.get("fateSeed") or {}
    clues = fate.get("clues") or []
    clue = next((c for c in clues if c.get("id") == clue_id), None)
    if clue is None:
        return {"ok": False, "code": "clue_not_found"}
    if not clue.get("discovered"):
        return {"ok": False, "code": "clue_not_discovered"}

    culprit_id = str(fate.get("culpritNpcId") or "")
    day = int(town.get("day", 1))
    is_culprit = npc_id == culprit_id
    points_to_target = str(clue.get("pointsToNpcId") or "") == npc_id

    if is_culprit and points_to_target:
        outcome = "culprit_shaken"
        npc["mood"] = "angry"
        npc["trust"] = max(5, int(npc.get("trust", 50)) - 14)
        town["confrontationBonus"] = min(6, int(town.get("confrontationBonus", 0)) + 3)
        add_weighted_memory(
            npc,
            day=day,
            text=f"[Confrontation] Player presented direct evidence ({clue.get('clueKey')}); cover is slipping.",
            importance=10,
            confidence="supported",
            source="confrontation",
        )
    elif is_culprit:
        outcome = "culprit_deflected"
        npc["mood"] = "serious"
        npc["trust"] = max(10, int(npc.get("trust", 50)) - 8)
        town["confrontationBonus"] = min(6, int(town.get("confrontationBonus", 0)) + 1)
        add_weighted_memory(
            npc,
            day=day,
            text=f"[Confrontation] Player probed with {clue.get('clueKey')}; deflected for now.",
            importance=8,
            confidence="candidate",
            source="confrontation",
        )
    else:
        outcome = "alibi_confirmed"
        npc["mood"] = "surprised"
        npc["trust"] = max(15, int(npc.get("trust", 50)) - 4)
        cleared: list[str] = town.setdefault("clearedNpcIds", [])
        if npc_id not in cleared:
            cleared.append(npc_id)
        add_weighted_memory(
            npc,
            day=day,
            text=f"[Confrontation] Cleared alibi after player presented {clue.get('clueKey')}.",
            importance=7,
            confidence="supported",
            source="confrontation",
        )

    record = {
        "id": f"conf-{int(time.time() * 1000):x}-{secrets.token_hex(2)}",
        "day": day,
        "npcId": npc_id,
        "npcName": str(npc.get("name") or npc_id),
        "clueId": clue_id,
        "clueKey": str(clue.get("clueKey") or ""),
        "outcome": outcome,
    }
    log: list[dict[str, Any]] = town.setdefault("confrontationLog", [])
    log.insert(0, record)
    del log[20:]
    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "record": record}


def maybe_run_culprit_counterplay(town: dict[str, Any], tick_seq: int) -> dict[str, Any] | None:
    """If player has discovered clues, the hidden culprit may pin a framing anonymous tip."""
    ensure_scenario_engines(town)
    if town.get("endingState") or town.get("scenarioKind") != "mystery":
        return None
    if int(town.get("culpritCounterplayCount", 0)) >= 2:
        return None
    fate = town.get("fateSeed") or {}
    discovered = [c for c in (fate.get("clues") or []) if c.get("discovered")]
    if not discovered:
        return None
    culprit_id = str(fate.get("culpritNpcId") or "")
    red_id = str(fate.get("redHerringNpcId") or "")
    if not culprit_id or not red_id or culprit_id == red_id:
        return None

    rng = _det_rng(f"counterplay:{town.get('seed', '')}:{tick_seq}")
    if rng.random() > 0.35:
        return None

    red_npc = next((n for n in (town.get("npcs") or []) if n.get("id") == red_id), None)
    if red_npc is None:
        return None

    town["culpritCounterplayCount"] = int(town.get("culpritCounterplayCount", 0)) + 1
    post_bulletin_note(
        town,
        author_name="Anonymous",
        author_id="culprit_covert",
        title=f"Witness Note: {red_npc['name']}",
        content=f"Saw {red_npc['name']} burning a sealed letter behind the courtyard after dark.",
        is_anonymous=True,
        is_rumor=True,
    )
    return {"kind": "culprit_framed_red_herring", "framedNpcId": red_id, "framedNpcName": red_npc["name"]}


def advance_council_vote(
    town: dict[str, Any],
    *,
    action: str,
    candidate_id: str = "",
    target_npc_id: str = "",
) -> dict[str, Any]:
    """Drive the Council Vote scenario state machine: lobby, advance phase, tally ballots, or reset."""
    ensure_scenario_engines(town)
    cv = town["councilVote"]
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    act = str(action or "next_phase").strip().lower()
    day = int(town.get("day", 1))

    if act == "reset":
        fresh = _build_council_vote(town)
        fresh["round"] = int(cv.get("round", 1)) + 1
        town["councilVote"] = fresh
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "councilVote": fresh}

    if act == "lobby":
        voter = next((n for n in npcs if n["id"] == target_npc_id), None)
        cand = next((c for c in (cv.get("candidates") or []) if c["npcId"] == candidate_id), None)
        if voter is None or cand is None:
            return {"ok": False, "code": "invalid_lobby_target"}
        stats = town.get("avatarStats") or {}
        persuasion = int(stats.get("persuasion", 2))
        trust = int(voter.get("trust", 50))
        rng = _det_rng(f"lobby:{town.get('seed', '')}:{day}:{target_npc_id}:{candidate_id}:{len(cv.get('endorsements') or {})}")
        roll = rng.randint(1, 20) + persuasion * 2 + (trust - 50) // 10
        succeeded = roll >= 12
        if succeeded:
            cv.setdefault("endorsements", {})[voter["id"]] = cand["npcId"]
            voter["trust"] = min(100, trust + 5)
            add_weighted_memory(
                voter,
                day=day,
                text=f"[Council] Player persuaded me to back {cand['name']} in the vote.",
                importance=8,
                confidence="supported",
                source="council",
            )
        else:
            add_weighted_memory(
                voter,
                day=day,
                text=f"[Council] Player lobbied for {cand['name']}, but I remain unconvinced.",
                importance=5,
                confidence="candidate",
                source="council",
            )
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "succeeded": succeeded, "roll": roll, "councilVote": cv}

    # Advance council phase
    cur_phase = str(cv.get("phase") or "campaign")
    idx = _COUNCIL_PHASES.index(cur_phase) if cur_phase in _COUNCIL_PHASES else 0
    if idx >= len(_COUNCIL_PHASES) - 1:
        return {"ok": True, "councilVote": cv}

    next_phase = _COUNCIL_PHASES[idx + 1]
    cv["phase"] = next_phase

    if next_phase == "voting":
        cands = list(cv.get("candidates") or [])
        if not cands and npcs:
            cands = [{"npcId": n["id"], "name": n["name"], "roleTitle": n.get("roleTitle", "")} for n in npcs[:3]]
            cv["candidates"] = cands
        endorsements = cv.get("endorsements") or {}
        ballots: list[dict[str, Any]] = []
        tally: dict[str, int] = {c["npcId"]: 0 for c in cands}
        for voter in npcs:
            vid = voter["id"]
            traits = set(voter.get("traits") or [])
            if vid in endorsements and endorsements[vid] in tally:
                pick_id = endorsements[vid]
                reason = "persuaded_by_player"
            elif vid in tally and "ambitious" in traits:
                pick_id = vid
                reason = "self_interest"
            else:
                # Pick highest-relation candidate or deterministic preference
                rels = voter.get("relations") or {}
                best = max(
                    cands,
                    key=lambda c: (int((rels.get(c["npcId"]) or {}).get("score", 50)), c["npcId"] != vid),
                )
                pick_id = best["npcId"]
                reason = "skeptic_protest" if "skeptic" in traits else "loyal_friend"
            pick_obj = next((c for c in cands if c["npcId"] == pick_id), cands[0])
            tally[pick_obj["npcId"]] = tally.get(pick_obj["npcId"], 0) + 1
            ballots.append(
                {
                    "voterId": vid,
                    "voterName": str(voter.get("name") or vid),
                    "candidateId": pick_obj["npcId"],
                    "candidateName": pick_obj["name"],
                    "reasonKey": reason,
                }
            )
        cv["ballots"] = ballots
        if tally:
            winner_id = max(tally.items(), key=lambda kv: kv[1])[0]
            winner = next((c for c in cands if c["npcId"] == winner_id), cands[0])
            cv["winnerNpcId"] = winner["npcId"]
            cv["winnerName"] = winner["name"]

    elif next_phase == "verdict" and cv.get("winnerName"):
        post_bulletin_note(
            town,
            author_name="Town Council",
            author_id="council",
            title=f"Council Verdict: {cv['winnerName']}",
            content=f"By public ballot, {cv['winnerName']} won the council mandate ({cv.get('topicKey')}).",
            is_anonymous=False,
        )

    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "councilVote": cv}


def interact_relic_hunt(town: dict[str, Any], *, action: str, target_npc_id: str = "") -> dict[str, Any]:
    """Trade, steal, or ally for the town's single unique scarce relic."""
    ensure_scenario_engines(town)
    rh = town["relicHunt"]
    act = str(action or "trade").strip().lower()
    day = int(town.get("day", 1))
    relic_key = str(rh.get("relicKey") or "jade_seal")

    if rh.get("holderType") == "player":
        return {"ok": True, "alreadyOwned": True, "succeeded": True, "relicHunt": rh}

    holder_id = str(target_npc_id or rh.get("holderId") or "")
    holder = next((n for n in (town.get("npcs") or []) if n.get("id") == holder_id), None)
    if holder is None or holder_id != rh.get("holderId"):
        return {"ok": False, "code": "not_relic_holder"}

    stats = town.get("avatarStats") or {}
    rng = _det_rng(f"relic_act:{town.get('seed', '')}:{day}:{act}:{len(rh.get('transferLog') or [])}")

    def _transfer_to_player(method: str) -> None:
        _remove_relic_from_pockets(holder, relic_key)
        rh["holderType"] = "player"
        rh["holderId"] = "player"
        rh["holderName"] = str((town.get("playerProfile") or {}).get("name") or "Player")
        rh.setdefault("transferLog", []).insert(
            0, {"day": day, "from": holder["name"], "to": rh["holderName"], "method": method}
        )

    if act == "trade":
        gold = int(town.get("gold", 0))
        if gold < 80:
            return {"ok": False, "code": "not_enough_gold"}
        roll = rng.randint(1, 20) + int(stats.get("persuasion", 2)) * 2
        if roll >= 11:
            town["gold"] = gold - 80
            holder["gold"] = int(holder.get("gold", 300)) + 80
            holder["trust"] = min(100, int(holder.get("trust", 50)) + 6)
            _transfer_to_player("trade")
            add_weighted_memory(holder, day=day, text=f"[Relic] Sold {relic_key} to the player for 80G.", importance=9, confidence="supported", source="relic")
            succeeded = True
        else:
            succeeded = False
    elif act == "steal":
        roll = rng.randint(1, 20) + int(stats.get("stealth", 2)) * 2
        if roll >= 14:
            _transfer_to_player("steal")
            add_weighted_memory(holder, day=day, text=f"[Relic] My {relic_key} vanished from my pocket!", importance=10, confidence="candidate", source="relic")
            succeeded = True
        else:
            holder["trust"] = max(5, int(holder.get("trust", 50)) - 22)
            holder["mood"] = "angry"
            add_weighted_memory(holder, day=day, text=f"[Relic] Caught player trying to pickpocket {relic_key}!", importance=10, confidence="supported", source="relic")
            succeeded = False
    elif act == "ally":
        roll = rng.randint(1, 20) + int(stats.get("insight", 2)) + int(stats.get("persuasion", 2))
        if roll >= 11:
            rh["alliedHolderId"] = holder["id"]
            holder["trust"] = min(100, int(holder.get("trust", 50)) + 14)
            holder["mood"] = "happy"
            rh.setdefault("transferLog", []).insert(
                0, {"day": day, "from": holder["name"], "to": holder["name"], "method": "ally_pact"}
            )
            add_weighted_memory(holder, day=day, text=f"[Relic] Formed an alliance with player to safeguard {relic_key}.", importance=9, confidence="supported", source="relic")
            succeeded = True
        else:
            succeeded = False
    else:
        return {"ok": False, "code": "invalid_relic_action"}

    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "succeeded": succeeded, "roll": roll, "relicHunt": rh}


def _remove_relic_from_pockets(npc: dict[str, Any], relic_key: str) -> None:
    """Remove a relic from pocketItems cleanly whether stored as dict or legacy string."""
    pockets = npc.get("pocketItems")
    if not isinstance(pockets, list):
        return
    npc["pocketItems"] = [
        item
        for item in pockets
        if not (
            item == relic_key
            or (isinstance(item, dict) and str(item.get("itemKey") or "") == relic_key)
        )
    ]


def _add_relic_to_pockets(npc: dict[str, Any], relic_key: str) -> None:
    """Ensure a relic exists in pocketItems in canonical dict shape without duplicates."""
    pockets = npc.setdefault("pocketItems", [])
    if any(
        item == relic_key or (isinstance(item, dict) and str(item.get("itemKey") or "") == relic_key)
        for item in pockets
    ):
        return
    pockets.append({"id": f"relic-{relic_key}", "itemKey": relic_key, "secret": True})


def maybe_run_relic_autonomous_shift(town: dict[str, Any], tick_seq: int) -> dict[str, Any] | None:
    """In Relic Hunt mode, ambitious/gossiper NPCs may autonomously snatch or trade the relic."""
    ensure_scenario_engines(town)
    if town.get("scenarioKind") != "relic_hunt":
        return None
    rh = town["relicHunt"]
    if rh.get("holderType") != "npc":
        return None
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]
    if len(npcs) < 2:
        return None
    rng = _det_rng(f"relic_shift:{town.get('seed', '')}:{tick_seq}")
    if rng.random() > 0.25:
        return None
    old_holder = next((n for n in npcs if n["id"] == rh.get("holderId")), None)
    others = [n for n in npcs if n["id"] != rh.get("holderId")]
    if not old_holder or not others:
        return None
    new_holder = others[rng.randrange(len(others))]
    relic_key = str(rh.get("relicKey") or "jade_seal")
    _remove_relic_from_pockets(old_holder, relic_key)
    _add_relic_to_pockets(new_holder, relic_key)
    rh["holderId"] = new_holder["id"]
    rh["holderName"] = new_holder["name"]
    day = int(town.get("day", 1))
    add_weighted_memory(
        old_holder,
        day=day,
        text=f"[Relic] Someone snatched {relic_key} from me — I suspect {new_holder['name']}.",
        importance=9,
        confidence="candidate",
        source="relic",
    )
    add_weighted_memory(
        new_holder,
        day=day,
        text=f"[Relic] Secretly obtained {relic_key} from {old_holder['name']}.",
        importance=9,
        confidence="supported",
        source="relic",
    )
    rh.setdefault("transferLog", []).insert(
        0, {"day": day, "from": old_holder["name"], "to": new_holder["name"], "method": "npc_snatch"}
    )
    del rh["transferLog"][16:]
    return {"from": old_holder["name"], "to": new_holder["name"], "relicKey": relic_key}


def set_social_link(
    town: dict[str, Any],
    *,
    action: str,
    npc_id: str = "",
    location_id: str = "",
    target_minutes: int | None = None,
) -> dict[str, Any]:
    """Manage Possess NPC, Companion Follow, and Scheduled Appointments."""
    ensure_scenario_engines(town)
    sl = town["socialLinks"]
    act = str(action or "").strip().lower()
    npcs = town.get("npcs") or []
    target = next((n for n in npcs if n.get("id") == npc_id), None) if npc_id else None

    if act == "possess":
        if target is None:
            return {"ok": False, "code": "npc_not_found"}
        sl["possessNpcId"] = target["id"]
        if sl.get("companionNpcId") == target["id"]:
            sl["companionNpcId"] = ""
    elif act == "unpossess":
        sl["possessNpcId"] = ""
    elif act == "follow":
        if target is None:
            return {"ok": False, "code": "npc_not_found"}
        if sl.get("possessNpcId") == target["id"]:
            return {"ok": False, "code": "cannot_follow_possessed"}
        sl["companionNpcId"] = target["id"]
    elif act == "unfollow":
        sl["companionNpcId"] = ""
    elif act == "appoint":
        if target is None:
            return {"ok": False, "code": "npc_not_found"}
        locs = [str(l.get("id") or "") for l in (town.get("locations") or []) if isinstance(l, dict) and l.get("id")]
        loc_id = str(location_id or (locs[0] if locs else "plaza")).strip()
        loc_obj = next((l for l in (town.get("locations") or []) if l.get("id") == loc_id), None)
        cur_m = int(town.get("minutesOfDay", 480))
        t_min = int(target_minutes) if target_minutes is not None else ((cur_m + 60) % 1440)
        appts: list[dict[str, Any]] = [
            a for a in (sl.get("appointments") or []) if a.get("npcId") != target["id"]
        ]
        appt = {
            "id": f"appt-{secrets.token_hex(3)}",
            "npcId": target["id"],
            "npcName": str(target.get("name") or target["id"]),
            "locationId": loc_id,
            "locationName": str((loc_obj or {}).get("name") or loc_id),
            "targetMinutes": max(0, min(1439, t_min)),
            "day": int(town.get("day", 1)),
            "status": "scheduled",
        }
        appts.insert(0, appt)
        sl["appointments"] = appts[:8]
        # Immediately redirect NPC's live goal to head to the meeting point
        goal = target.setdefault("currentGoal", {"key": "keep_appointment", "targetLocationId": loc_id, "progress": 10})
        goal["key"] = "keep_appointment"
        goal["targetLocationId"] = loc_id
        target["statusText"] = "heading_to_appointment"
    elif act == "cancel_appointment":
        sl["appointments"] = [a for a in (sl.get("appointments") or []) if a.get("npcId") != npc_id]
    else:
        return {"ok": False, "code": "invalid_social_action"}

    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "socialLinks": sl}


def _check_werewolf_winner(ww: dict[str, Any]) -> str:
    alive = [s for s in (ww.get("seats") or []) if s.get("alive")]
    wolves = [s for s in alive if s.get("role") == "werewolf"]
    goods = [s for s in alive if s.get("role") != "werewolf"]
    if not wolves:
        return "villagers_win"
    if len(wolves) >= len(goods):
        return "wolves_win"
    return ""


def advance_werewolf_game(
    town: dict[str, Any],
    *,
    action: str = "next_phase",
    target_npc_id: str = "",
    hide_roles: bool | None = None,
) -> dict[str, Any]:
    """Run one deterministic phase of the AI Werewolf council & night game."""
    ensure_scenario_engines(town)
    if str(town.get("scenarioKind") or "mystery").strip().lower() != "werewolf":
        return {"ok": False, "code": "scenario_kind_mismatch"}
    ww = town["werewolfGame"]
    act = str(action or "next_phase").strip().lower()

    if act == "toggle_hide":
        ww["hideRoles"] = (not bool(ww.get("hideRoles", True))) if hide_roles is None else bool(hide_roles)
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "werewolfGame": ww}

    if act == "reset":
        town["werewolfGame"] = _build_werewolf_game(town)
        town["minutesOfDay"] = 600
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "werewolfGame": town["werewolfGame"]}

    if ww.get("winner"):
        return {"ok": True, "werewolfGame": ww}

    phase = str(ww.get("phase") or "day_social")
    seats = ww.get("seats") or []
    alive = [s for s in seats if s.get("alive")]
    rng = _det_rng(f"ww_step:{town.get('seed', '')}:{ww.get('round', 1)}:{phase}:{len(alive)}")

    if phase == "day_social":
        ww["phase"] = "dusk_vote"
        town["minutesOfDay"] = 1080  # 18:00 dusk council bell
    elif phase == "dusk_vote":
        # Tally ballots from every living resident (+ optional player nudge on target_npc_id)
        counts: dict[str, int] = {}
        ballots: list[dict[str, Any]] = []
        for voter in alive:
            cands = [s for s in alive if s["npcId"] != voter["npcId"]]
            if not cands:
                continue
            if target_npc_id and any(c["npcId"] == target_npc_id for c in cands) and rng.random() < 0.45:
                pick = next(c for c in cands if c["npcId"] == target_npc_id)
            elif voter.get("role") == "werewolf":
                non_wolves = [c for c in cands if c.get("role") != "werewolf"]
                pick = non_wolves[rng.randrange(len(non_wolves))] if non_wolves else cands[0]
            else:
                pick = cands[rng.randrange(len(cands))]
            counts[pick["npcId"]] = counts.get(pick["npcId"], 0) + 1
            ballots.append(
                {
                    "voterId": voter["npcId"],
                    "voterName": voter["name"],
                    "targetId": pick["npcId"],
                    "targetName": pick["name"],
                }
            )
        ww["ballots"] = ballots
        exiled_name = ""
        if counts:
            top_id = max(counts.keys(), key=lambda cid: counts[cid])
            for s in seats:
                if s["npcId"] == top_id:
                    s["alive"] = False
                    s["eliminatedReason"] = "exiled_by_vote"
                    exiled_name = s["name"]
                    break
        ww.setdefault("nightLog", []).insert(
            0, {"round": ww["round"], "event": "vote_exile", "targetName": exiled_name}
        )
        del ww["nightLog"][18:]
        ww["winner"] = _check_werewolf_winner(ww)
        if not ww["winner"]:
            ww["phase"] = "night_action"
            town["minutesOfDay"] = 1320  # 22:00 nightfall
    elif phase == "night_action":
        alive_now = [s for s in seats if s.get("alive")]
        non_wolves = [s for s in alive_now if s.get("role") != "werewolf"]
        guard = next((s for s in alive_now if s.get("role") == "guard"), None)
        guarded_id = alive_now[rng.randrange(len(alive_now))]["npcId"] if guard and alive_now else ""
        victim_name = ""
        if non_wolves:
            victim = non_wolves[rng.randrange(len(non_wolves))]
            if victim["npcId"] != guarded_id:
                victim["alive"] = False
                victim["eliminatedReason"] = "night_wolf_attack"
                victim_name = victim["name"]
        ww.setdefault("nightLog", []).insert(
            0,
            {
                "round": ww["round"],
                "event": "night_attack" if victim_name else "peaceful_night",
                "targetName": victim_name,
            },
        )
        del ww["nightLog"][18:]
        ww["winner"] = _check_werewolf_winner(ww)
        ww["phase"] = "dawn_report"
        town["minutesOfDay"] = 450  # 07:30 dawn
    else:
        ww["round"] = int(ww.get("round", 1)) + 1
        ww["phase"] = "day_social"
        town["day"] = int(town.get("day", 1)) + 1
        town["minutesOfDay"] = 600

    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "werewolfGame": ww}


def advance_battle_royale(
    town: dict[str, Any],
    *,
    action: str = "advance_ring",
) -> dict[str, Any]:
    """Advance rising-tide Battle Royale by one ring/clash with supply drops & survivor eliminations."""
    ensure_scenario_engines(town)
    if str(town.get("scenarioKind") or "mystery").strip().lower() != "battle_royale":
        return {"ok": False, "code": "scenario_kind_mismatch"}
    br = town["battleRoyale"]
    act = str(action or "advance_ring").strip().lower()

    if act == "reset":
        town["battleRoyale"] = _build_battle_royale(town)
        town["minutesOfDay"] = 480
        town["updatedAt"] = int(time.time() * 1000)
        return {"ok": True, "battleRoyale": town["battleRoyale"]}

    if br.get("winnerNpcId"):
        return {"ok": True, "battleRoyale": br}

    survivors = br.get("survivors") or []
    alive = [s for s in survivors if s.get("alive")]
    ring = int(br.get("tideRing", 1))
    rng = _det_rng(f"br_step:{town.get('seed', '')}:{ring}:{len(alive)}")

    # 1. Supply crate washes ashore & random survivor claims gear
    if alive:
        drop_item = _BR_SUPPLY_KINDS[rng.randrange(len(_BR_SUPPLY_KINDS))]
        finder = alive[rng.randrange(len(alive))]
        if drop_item in {"blade", "harpoon"}:
            finder["weapon"] = drop_item
        elif drop_item == "medkit":
            finder["hp"] = min(100, int(finder.get("hp", 80)) + 30)
        br.setdefault("supplyDrops", []).insert(0, {"ring": ring, "itemKey": drop_item, "claimedBy": finder["name"]})
        del br["supplyDrops"][10:]
        br.setdefault("combatLog", []).insert(
            0, {"ring": ring, "event": "supply_claimed", "actor": finder["name"], "target": "", "itemKey": drop_item}
        )

    # 2. Clash between two survivors as tide pushes them toward the summit!
    if len(alive) >= 2:
        pair = rng.sample(alive, 2)
        attacker, defender = pair[0], pair[1]
        dmg = 42 + (22 if attacker.get("weapon") else 0) + rng.randrange(25)
        defender["hp"] = max(0, int(defender.get("hp", 100)) - dmg)
        if defender["hp"] <= 0:
            defender["alive"] = False
            attacker["kills"] = int(attacker.get("kills", 0)) + 1
            br.setdefault("combatLog", []).insert(
                0,
                {
                    "ring": ring,
                    "event": "eliminated",
                    "actor": attacker["name"],
                    "target": defender["name"],
                    "itemKey": attacker.get("weapon") or "fists",
                },
            )
        else:
            br.setdefault("combatLog", []).insert(
                0,
                {
                    "ring": ring,
                    "event": "skirmish",
                    "actor": attacker["name"],
                    "target": defender["name"],
                    "itemKey": str(dmg),
                },
            )
        del br["combatLog"][20:]

    # 3. Advance rising tide ring & check lone survivor / rescue boat arrival!
    still_alive = [s for s in survivors if s.get("alive")]
    next_ring = min(int(br.get("maxRings", 5)), ring + 1)
    br["tideRing"] = next_ring
    town["minutesOfDay"] = (int(town.get("minutesOfDay", 480)) + 240) % 1440
    if next_ring >= int(br.get("maxRings", 5)) or len(still_alive) <= 1:
        br["rescueBoatArrived"] = True
        if still_alive:
            champ = max(still_alive, key=lambda s: (int(s.get("hp", 0)), int(s.get("kills", 0))))
            br["winnerNpcId"] = champ["npcId"]
            br["winnerName"] = champ["name"]
            br.setdefault("combatLog", []).insert(
                0, {"ring": next_ring, "event": "boat_escape", "actor": champ["name"], "target": "", "itemKey": ""}
            )

    town["updatedAt"] = int(time.time() * 1000)
    return {"ok": True, "battleRoyale": br}


def _push_scenario_gazette(town: dict[str, Any], tag: str, text: str) -> None:
    gazette = town.setdefault("gazette", [])
    gazette.insert(
        0,
        {
            "id": f"sc-{int(time.time() * 1000)}-{secrets.token_hex(2)}",
            "day": int(town.get("day", 1)),
            "tag": tag,
            "text": text[:160],
        },
    )
    del gazette[24:]


def auto_advance_scenario_beat(town: dict[str, Any], tick_seq: int) -> dict[str, Any] | None:
    """Autonomously advance timed scenario milestones so spectator play always progresses smoothly.

    Players can still manually intervene or trigger phases early at any time.
    Returns a structured scenarioBeat dict when a milestone fires, or None on regular ticks.
    """
    ensure_scenario_engines(town)
    kind = str(town.get("scenarioKind") or "mystery").strip().lower()
    day = int(town.get("day", 1))
    npcs = [n for n in (town.get("npcs") or []) if isinstance(n, dict) and n.get("id")]

    if kind == "werewolf":
        ww = town.get("werewolfGame") or {}
        if ww.get("winner") or tick_seq < 3 or tick_seq % 3 != 0:
            return None
        prev_phase = str(ww.get("phase") or "day_social")
        res = advance_werewolf_game(town, action="next_phase")
        if not res.get("ok"):
            return None
        ww_now = town["werewolfGame"]
        latest_log = (ww_now.get("nightLog") or [{}])[0]
        event_kind = str(latest_log.get("event") or ww_now.get("phase") or "phase_shift")
        target_name = str(latest_log.get("targetName") or "")
        for n in npcs:
            if target_name and event_kind in {"vote_exile", "night_attack"}:
                note = (
                    f"[Werewolf R{ww_now.get('round', 1)}] {target_name} was exiled by dusk ballot."
                    if event_kind == "vote_exile"
                    else f"[Werewolf R{ww_now.get('round', 1)}] {target_name} fell during the night."
                )
                add_weighted_memory(n, day=day, text=note, importance=9, confidence="supported", source="scenario")
            elif prev_phase == "day_social":
                add_weighted_memory(
                    n,
                    day=day,
                    text=f"[Werewolf R{ww_now.get('round', 1)}] The dusk bell rang for the village vote.",
                    importance=7,
                    confidence="supported",
                    source="scenario",
                )
        if target_name:
            _push_scenario_gazette(town, "scenario", f"[Werewolf R{ww_now.get('round', 1)}] {event_kind}: {target_name}")
        return {
            "kind": "werewolf",
            "phase": str(ww_now.get("phase") or ""),
            "eventKey": event_kind if target_name or event_kind == "peaceful_night" else str(ww_now.get("phase") or ""),
            "actorName": target_name,
            "winner": str(ww_now.get("winner") or ""),
            "round": int(ww_now.get("round", 1)),
        }

    if kind == "council_vote":
        cv = town.get("councilVote") or {}
        cur_phase = str(cv.get("phase") or "campaign")
        if cur_phase == "verdict":
            if tick_seq >= 6 and tick_seq % 4 == 0:
                advance_council_vote(town, action="reset")
                fresh = town["councilVote"]
                return {
                    "kind": "council_vote",
                    "phase": "campaign",
                    "eventKey": "new_round",
                    "actorName": "",
                    "detail": str(fresh.get("topicKey") or ""),
                    "round": int(fresh.get("round", 1)),
                }
            return None
        if tick_seq < 3 or tick_seq % 3 != 0:
            return None
        res = advance_council_vote(town, action="next_phase")
        if not res.get("ok"):
            return None
        cv_now = town["councilVote"]
        next_phase = str(cv_now.get("phase") or "")
        winner_name = str(cv_now.get("winnerName") or "")
        for n in npcs:
            msg = (
                f"[Council] {winner_name} won the ballot on {cv_now.get('topicKey', '')}."
                if next_phase == "verdict" and winner_name
                else f"[Council] The assembly moved to {next_phase} for {cv_now.get('topicKey', '')}."
            )
            add_weighted_memory(n, day=day, text=msg, importance=8, confidence="supported", source="council")
        _push_scenario_gazette(town, "scenario", f"[Council] {next_phase}" + (f": {winner_name}" if winner_name else ""))
        return {
            "kind": "council_vote",
            "phase": next_phase,
            "eventKey": next_phase,
            "actorName": winner_name,
            "detail": str(cv_now.get("topicKey") or ""),
            "round": int(cv_now.get("round", 1)),
        }

    if kind == "battle_royale":
        br = town.get("battleRoyale") or {}
        if br.get("winnerNpcId") or tick_seq < 3 or tick_seq % 3 != 0:
            return None
        res = advance_battle_royale(town, action="advance_ring")
        if not res.get("ok"):
            return None
        br_now = town["battleRoyale"]
        latest = (br_now.get("combatLog") or [{}])[0]
        ev_key = str(latest.get("event") or "ring_advance")
        actor = str(latest.get("actor") or "")
        target = str(latest.get("target") or "")
        for n in npcs:
            summary = f"[Tide Ring {br_now.get('tideRing', 1)}] {ev_key}: {actor}" + (f" vs {target}" if target else "")
            add_weighted_memory(n, day=day, text=summary, importance=8, confidence="supported", source="scenario")
        _push_scenario_gazette(town, "scenario", f"[Tide {br_now.get('tideRing', 1)}/{br_now.get('maxRings', 5)}] {actor} {ev_key} {target}".strip())
        return {
            "kind": "battle_royale",
            "phase": f"ring_{br_now.get('tideRing', 1)}",
            "eventKey": ev_key,
            "actorName": actor,
            "targetName": target,
            "winner": str(br_now.get("winnerName") or ""),
            "round": int(br_now.get("tideRing", 1)),
        }

    if kind == "slice_of_life":
        mins = int(town.get("minutesOfDay", 480)) % 1440
        if 360 <= mins < 690:
            slot_key = "morning_market"
        elif 690 <= mins < 930:
            slot_key = "midday_tea"
        elif 930 <= mins < 1170:
            slot_key = "afternoon_craft"
        else:
            slot_key = "evening_hearth"
        last_slot = str(town.get("_lastCozyBeatSlot") or "")
        if slot_key == last_slot:
            return None
        town["_lastCozyBeatSlot"] = slot_key
        host = npcs[(day + tick_seq) % len(npcs)] if npcs else None
        host_name = str(host.get("name") or "") if host else ""
        cozy_notes = {
            "morning_market": f"{host_name} opened the morning stalls with fresh seasonal produce and warm bread.",
            "midday_tea": f"{host_name} brewed a fresh pot of tea and invited neighbors to share local stories.",
            "afternoon_craft": f"{host_name} set up afternoon craftwork and traded tips with passersby.",
            "evening_hearth": f"{host_name} lit the evening lanterns as neighbors gathered around the warm hearth.",
        }
        note_txt = cozy_notes[slot_key]
        for n in npcs[:3]:
            add_weighted_memory(n, day=day, text=note_txt, importance=6, confidence="supported", source="daily_life")
        _push_scenario_gazette(town, "social", note_txt)
        return {
            "kind": "slice_of_life",
            "phase": slot_key,
            "eventKey": slot_key,
            "actorName": host_name,
            "round": day,
        }

    return None
