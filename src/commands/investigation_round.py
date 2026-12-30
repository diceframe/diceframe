"""Bridge GM discovery proposals to domain owners, never to arbitrary state patches."""
from __future__ import annotations

import hashlib
import logging
from typing import Any

from src.commands.state_recap import item_counts
from src.engine import module_hooks
from src.engine.check_resolution import (
    build_check_resolution_ref,
    resolution_meets_requirement,
    target_ref_matches_expected,
)
from src.engine.investigation_projection import validate_keeper_candidate_grants
from src.engine.module_state import read_module_state
from src.engine.modules import (
    checks,
    investigation,
    npc_schedules,
    party_splits,
    perception,
    progression_state,
    puzzles,
)
from src.engine.world.contracts import clock_minutes
from src.localization.messages import t

logger = logging.getLogger("trpg")


def _reserved(game: Any) -> set[tuple[str, str]]:
    rewards = (row.get("reward") or {} for row in
               read_module_state(game, puzzles.MODULE_NAME).get("puzzles", {}).values())
    return {(str(r.get("grant_item_id")), str(r.get("grant_facet_id")))
            for r in rewards if isinstance(r, dict) and r.get("grant_item_id")}


def keeper_instructions(game: Any) -> str:
    """Static protocol hints for the host narrator."""
    language = getattr(game, "language", "")
    if not isinstance(getattr(game, "modules", None), dict):
        return ""
    text = t("commands.investigation_round.instructions", language)
    if game.modules.get(investigation.MODULE_NAME, {}).get("catalog"):
        text += " " + t("commands.investigation_round.catalog", language)
    if len(getattr(game, "players", {})) > 1:
        text += " " + t("commands.investigation_round.groups", language)
    return text


def keeper_context(game: Any) -> dict:
    """Bounded, untrusted game data belongs in the dynamic context, never the system prompt."""
    if not isinstance(getattr(game, "modules", None), dict):
        return {}
    slot = read_module_state(game, investigation.MODULE_NAME)
    reserved = _reserved(game)
    refs = []
    for iid, item in slot.get("catalog", {}).items():
        title = str(item.get("title") or iid)[:80]
        source_location = str(item.get("source_location") or "")[:80]
        for fid, facet in item.get("facets", {}).items():
            if (iid, fid) in reserved:
                continue
            entry: dict[str, Any] = {
                "item_id": iid,
                "facet_id": fid,
                "title": title,
                "label": str(facet.get("label") or fid)[:80],
                "source_location": source_location,
            }
            if facet.get("required_action_tag"):
                entry["required_action_tag"] = str(facet["required_action_tag"])[:64]
            if facet.get("required_skill"):
                entry["required_skill"] = str(facet["required_skill"])[:64]
            if facet.get("required_difficulty"):
                entry["required_difficulty"] = str(facet["required_difficulty"])[:32]
            if facet.get("prerequisite_facets"):
                entry["prerequisite_facets"] = [
                    str(prereq)[:128] for prereq in list(facet["prerequisite_facets"])[:8]
                ]
            if facet.get("blocked_after_minute") is not None:
                entry["blocked_after_minute"] = facet["blocked_after_minute"]
            refs.append(entry)
    facts = [[g.get("recipient_uid") or "*", g["item_id"], g["facet_id"],
              str(g.get("snapshot_title") or "")[:100]] for g in slot.get("grants", [])[-16:]]
    locks = [
        {
            "puzzle_id": str(p.get("puzzle_id") or "")[:64],
            "title": str(p.get("title") or "")[:100],
            "prompt": str(p.get("prompt") or "")[:200],
            "status": str(p.get("status") or "active"),
        }
        for p in puzzles.project_for_viewer(game, viewer_is_gm=True)["puzzles"][-12:]
    ]
    info: dict[str, Any] = {"held": facts, "puzzles": locks}
    schedule = npc_schedules.project_for_gm(game)
    if schedule["agendas"]:
        info["agendas"] = [
            {
                "agenda_id": str(r.get("agenda_id") or "")[:64],
                "npc_id": str(r.get("npc_id") or "")[:64],
                "location": str(r.get("location") or "")[:80],
                "start_minute": r.get("start_minute"),
                "end_minute": r.get("end_minute"),
                "status": str(r.get("status") or ""),
                "action_label": str(r.get("action_label") or "")[:120],
            }
            for r in list(schedule["agendas"].values())[:12]
        ]
    if schedule.get("traces"):
        info["agenda_traces"] = [
            {
                "agenda_id": str(tr.get("agenda_id") or "")[:64],
                "npc_id": str(tr.get("npc_id") or "")[:64],
                "location": str(tr.get("location") or "")[:80],
                "minute": tr.get("minute"),
                "kind": str(tr.get("kind") or ""),
                "text": str(tr.get("text") or "")[:120],
            }
            for tr in schedule["traces"][-12:]
            if isinstance(tr, dict)
        ]
    perc = perception.project_for_viewer(game, "", viewer_is_gm=True)
    if perc.get("overlays"):
        info["perception_overlays"] = [
            {
                "actor_uid": str(ov.get("actor_uid") or "")[:64],
                "kind": str(ov.get("kind") or "")[:40],
                "distorted_text": str(ov.get("distorted_text") or "")[:160],
                "reality_anchor": str(ov.get("reality_anchor") or "")[:160],
            }
            for ov in perc["overlays"][-12:]
            if isinstance(ov, dict)
        ]
    if refs:
        info["catalog"] = refs[:32]
    if len(getattr(game, "players", {})) > 1:
        groups = party_splits.project_for_viewer(game, "", viewer_is_gm=True)["groups"]
        info["groups"] = [[g["location"], g["member_uids"], g["clock_minute"]] for g in groups.values()]
    return {key: rows for key, rows in info.items() if rows}


def _check_target_matches_facet(
    bound_target: str,
    canonical_target: str,
    *,
    item: dict[str, Any],
    facet: dict[str, Any],
) -> bool:
    """Strictly verify a server-bound check target matches the proposed clue target."""
    got = str(bound_target or "").strip()
    if not got:
        return False
    facet_target = str(facet.get("target_ref") or "").strip()
    if facet_target:
        return got.casefold() in {canonical_target.casefold(), facet_target.casefold()}
    if target_ref_matches_expected(got, canonical_target):
        return True
    item_target = str(item.get("target_ref") or "").strip()
    return bool(item_target and got.casefold() == item_target.casefold())


def _checked_ref(
    game: Any,
    uid: str,
    item: dict[str, Any],
    facet: dict[str, Any],
    target: str,
    action_id: str,
    results: list,
    *,
    round_number: int | None = None,
) -> dict | None:
    """Never trust rolls, success, actor, or target in model output.

    Requires an explicit server-bound (actor_uid, action_id, target_ref) triple on
    the settled check; NEVER matches an unbound check merely by actor + skill and
    NEVER overwrites target_ref/action_id from the proposal.
    """
    clean_action_id = str(action_id or "").strip()
    if not clean_action_id:
        return None
    matches = []
    for check in results:
        if check.get("actor_uid") != uid or not check.get("check_id"):
            continue
        if str(check.get("actor_ref") or "").startswith("companion:"):
            continue
        bound_action_id = str(check.get("action_id") or "").strip()
        if not bound_action_id or bound_action_id != clean_action_id:
            continue
        bound_target = str(check.get("target_ref") or "").strip()
        if not bound_target or not _check_target_matches_facet(
            bound_target, target, item=item, facet=facet,
        ):
            continue
        if facet.get("required_skill") and not check.get("skill_key"):
            continue
        ref = build_check_resolution_ref(game, check, round_number=round_number)
        if ref["finalized"] and resolution_meets_requirement(
            ref, required_skill=str(facet.get("required_skill", "")),
            required_difficulty=str(facet.get("required_difficulty", "")),
            required_verdict_rank=int(facet.get("required_verdict_rank", 1)),
        )[0]:
            matches.append(ref)
    return matches[0] if len(matches) == 1 else None


def _reveal(
    game: Any,
    row: dict,
    uid: str,
    action_id: str,
    action: dict,
    results: list,
    *,
    round_number: int | None = None,
) -> None:
    iid, fid = row.get("item"), row.get("facet")
    if not isinstance(iid, str) or not isinstance(fid, str) or (iid, fid) in _reserved(game):
        return
    catalog = read_module_state(game, investigation.MODULE_NAME)["catalog"]
    item = catalog.get(iid)
    if not isinstance(item, dict):
        return
    facet = (item.get("facets") or {}).get(fid)
    if not isinstance(facet, dict):
        return
    ref = None
    if facet.get("requires_check"):
        ref = _checked_ref(
            game, uid, item, facet, f"{iid}:{fid}", action_id, results, round_number=round_number,
        )
        if not ref:
            logger.warning(
                "Investigation reveal rejected (check not satisfied): game=%s uid=%s item=%s facet=%s",
                getattr(game, "game_key", ""), uid, iid, fid,
            )
            return
    raw_tag = row.get("action_tag")
    if isinstance(raw_tag, str) and raw_tag.strip():
        action_tag = raw_tag.strip()
    elif isinstance(action.get("action_tag"), str) and str(action["action_tag"]).strip():
        action_tag = str(action["action_tag"]).strip()
    else:
        action_tag = str(action.get("target_text") or "").strip()
    cid = ref["check_id"] if ref else ""
    outcome = validate_keeper_candidate_grants(game, [{
        "item_id": iid, "facet_id": fid, "recipient_uid": uid, "check_id": cid,
        "source_action_id": action_id, "action_tag": action_tag,
    }], resolutions_by_check_id={cid: ref} if ref else {})
    if outcome.get("rejected"):
        logger.warning(
            "Investigation reveal rejected: game=%s uid=%s item=%s facet=%s rejected=%s",
            getattr(game, "game_key", ""), uid, iid, fid, outcome["rejected"],
        )


def _puzzle(game: Any, row: dict, title: str, quote: str) -> None:
    # Generated locks are public, never author rewards and cannot overwrite authored puzzles.
    solution = row.get("solution")
    if not isinstance(solution, str) or not 1 <= len(solution.strip()) <= 48 or solution.strip().casefold() in quote.casefold():
        return
    slot = read_module_state(game, puzzles.MODULE_NAME)
    pid = "lock_" + hashlib.sha256(title.encode("utf-8")).hexdigest()[:24]
    if len(slot["puzzles"]) >= 64 or pid in slot["puzzles"]:
        return
    if any(p["title"] == title for p in slot["puzzles"].values()):
        return
    puzzles.register_puzzle(game, {"puzzle_id": pid, "kind": "code_lock", "title": title,
                                   "prompt": quote, "solution": solution.strip()})


def _party_change(game: Any, row: dict, actions: dict, narration: str) -> None:
    # Require an explicit matching destination in each seat's current action. A single
    # player's suggestion cannot relocate others or select clocks or epochs.
    if len(actions) < 2 or set(actions) != set(game.players):
        return
    places = row.get("destinations")
    if not isinstance(places, dict) or places.keys() != actions.keys():
        return
    by_place: dict[str, list[str]] = {}
    for uid, place in places.items():
        if (not isinstance(place, str) or not 2 <= len(place.strip()) <= 80
                or place not in narration or place not in actions[uid].get("text", "")):
            return
        by_place.setdefault(place, []).append(uid)
    split = party_splits.project_for_viewer(game, "", viewer_is_gm=True)["split_active"]
    if split and len(by_place) == 1:
        party_splits.reunite_party(game, location=next(iter(by_place)))
    elif not split and len(by_place) > 1:
        groups = [{"group_id": f"group_{n}", "location": loc, "member_uids": members}
                  for n, (loc, members) in enumerate(by_place.items())]
        party_splits.split_party(game, groups, base_minute=clock_minutes(game.world_state.get("clock")) or 0)


def settle_discoveries(game: Any, data: dict, narration: str, actions: list, before: dict,
                       allowed: set[str] | None, *, opening: bool = False, deferred: bool = False,
                       replay_checks: list | None = None, round_number: int | None = None) -> None:
    if deferred or not isinstance(getattr(game, "modules", None), dict):
        return
    rows = {a["user_id"]: a for a in actions if a.get("user_id") in game.players
            and (allowed is None or a["user_id"] in allowed)}
    scene = str(module_hooks.narrative_view(game).get("scene") or "")[:128]
    turn = int(round_number) if round_number is not None else progression_state.round_value(game)
    remembered: set[tuple[str, str]] = set()
    for row in data.get("discoveries", []):
        uid, op = row.get("uid"), row.get("op")
        if op == "party" and not opening:
            _party_change(game, row, rows, narration)
            continue
        if not isinstance(uid, str) or uid not in (game.players if opening else rows):
            continue
        action = rows.get(uid, {})
        aid = str(action.get("action_id") or f"round:{turn}:{uid}")
        if op == "reveal" and not opening:
            results = replay_checks if replay_checks is not None else list(checks.last_checks(game))
            _reveal(game, row, uid, aid, action, results, round_number=round_number)
            continue
        quote, title = row.get("quote"), row.get("title")
        if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 120
                or not isinstance(quote, str) or not 3 <= len(quote.strip()) <= 1200
                or quote not in narration or title not in quote):
            continue
        if op == "record":
            investigation.record_excerpt(game, uid, title, quote, scene, aid)
            remembered.add((uid, title))
        elif op == "puzzle":
            _puzzle(game, row, title, quote)
    # A normal KEY_ITEM / planner receipt works even without a DISCOVERY tag.
    # Never turn rejected or merely proposed inventory changes into grants.
    for uid in rows:
        if uid not in before:
            continue
        old = before[uid].get("key_items", {})
        current = item_counts(game.get_character_sheet(uid).get("key_items", []))
        for name, count in current.items():
            if count > old.get(name, 0) and (uid, name) not in remembered:
                line = next((s.strip() for s in narration.splitlines() if name in s), name)
                investigation.record_excerpt(game, uid, name, line[:1200], scene, f"key:{turn}:{uid}")
