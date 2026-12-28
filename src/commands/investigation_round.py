"""Bridge GM discovery proposals to domain owners, never to arbitrary state patches."""
from __future__ import annotations

from typing import Any

from src.commands.state_recap import item_counts
from src.engine import module_hooks
from src.engine.check_resolution import build_check_resolution_ref, resolution_meets_requirement
from src.engine.investigation_projection import validate_keeper_candidate_grants
from src.engine.module_state import read_module_state
from src.engine.modules import checks, investigation, progression_state
from src.localization.messages import t


def keeper_instructions(game: Any) -> str:
    """Static protocol hints for the host narrator."""
    language = getattr(game, "language", "")
    if not isinstance(getattr(game, "modules", None), dict):
        return ""
    text = t("commands.investigation_round.instructions", language)
    if game.modules.get(investigation.MODULE_NAME, {}).get("catalog"):
        text += " " + t("commands.investigation_round.catalog", language)
    return text


def keeper_context(game: Any) -> dict:
    """Bounded, untrusted game data belongs in the dynamic context, never the system prompt."""
    if not isinstance(getattr(game, "modules", None), dict):
        return {}
    slot = read_module_state(game, investigation.MODULE_NAME)
    refs = []
    for iid, item in slot.get("catalog", {}).items():
        for fid, facet in item.get("facets", {}).items():
            refs.append([iid, fid, str(item.get("source_location") or "")[:80],
                         facet.get("required_action_tag", ""), facet.get("required_skill", "")])
    facts = [[g.get("recipient_uid") or "*", g["item_id"], g["facet_id"],
              str(g.get("snapshot_title") or "")[:100]] for g in slot.get("grants", [])[-16:]]
    info: dict[str, Any] = {"held": facts}
    if refs:
        info["catalog"] = refs[:32]
    return {key: rows for key, rows in info.items() if rows}


def _checked_ref(game: Any, uid: str, facet: dict, target: str, action_id: str, results: list) -> dict | None:
    """Never trust rolls, success, actor, or a resolution id in model output."""
    matches = []
    for check in results:
        if check.get("actor_uid") != uid or not check.get("check_id"):
            continue
        if str(check.get("actor_ref") or "").startswith("companion:"):
            continue
        if check.get("target_ref") and check["target_ref"] != target:
            continue
        if check.get("action_id") and check["action_id"] != action_id:
            continue
        if facet.get("required_skill") and not check.get("skill_key"):
            continue
        if not check.get("target_ref") and not facet.get("required_skill"):
            continue
        ref = build_check_resolution_ref(game, check, action_id=action_id, target_ref=target)
        if ref["finalized"] and resolution_meets_requirement(
            ref, required_skill=str(facet.get("required_skill", "")),
            required_difficulty=str(facet.get("required_difficulty", "")),
            required_verdict_rank=int(facet.get("required_verdict_rank", 1)),
        )[0]:
            matches.append(ref)
    return matches[0] if len(matches) == 1 else None


def _reveal(game: Any, row: dict, uid: str, action_id: str, action: dict, results: list) -> None:
    iid, fid = row.get("item"), row.get("facet")
    if not isinstance(iid, str) or not isinstance(fid, str):
        return
    catalog = read_module_state(game, investigation.MODULE_NAME)["catalog"]
    facet = catalog.get(iid, {}).get("facets", {}).get(fid)
    if not facet:
        return
    ref = None
    if facet.get("requires_check"):
        ref = _checked_ref(game, uid, facet, f"{iid}:{fid}", action_id, results)
        if not ref:
            return
    cid = ref["check_id"] if ref else ""
    validate_keeper_candidate_grants(game, [{
        "item_id": iid, "facet_id": fid, "recipient_uid": uid, "check_id": cid,
        "source_action_id": action_id, "action_tag": str(action.get("target_text") or ""),
    }], resolutions_by_check_id={cid: ref} if ref else {})


def settle_discoveries(game: Any, data: dict, narration: str, actions: list, before: dict,
                       allowed: set[str] | None, *, opening: bool = False, deferred: bool = False,
                       replay_checks: list | None = None) -> None:
    if deferred or not isinstance(getattr(game, "modules", None), dict):
        return
    rows = {a["user_id"]: a for a in actions if a.get("user_id") in game.players
            and (allowed is None or a["user_id"] in allowed)}
    scene = str(module_hooks.narrative_view(game).get("scene") or "")[:128]
    turn = progression_state.round_value(game)
    remembered: set[tuple[str, str]] = set()
    for row in data.get("discoveries", []):
        uid, op = row.get("uid"), row.get("op")
        if not isinstance(uid, str) or uid not in (game.players if opening else rows):
            continue
        action = rows.get(uid, {})
        aid = str(action.get("action_id") or f"round:{turn}:{uid}")
        if op == "reveal" and not opening:
            results = replay_checks if replay_checks is not None else list(checks.last_checks(game))
            _reveal(game, row, uid, aid, action, results)
            continue
        quote, title = row.get("quote"), row.get("title")
        if (not isinstance(title, str) or not 1 <= len(title.strip()) <= 120
                or not isinstance(quote, str) or not 3 <= len(quote.strip()) <= 1200
                or quote not in narration or title not in quote):
            continue
        if op == "record":
            investigation.record_excerpt(game, uid, title, quote, scene, aid)
            remembered.add((uid, title))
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
