"""S2-HI Long Rest overflow: Resourceful transfer offer (instance-aware).

The rest engine has no game instance, so a Long Rest's Resourceful grant runs
without knowing the other players.  This helper runs after the authoritative
rest result is produced and, only when the resting character already held
Heroic Inspiration before the rest and another player in the same game lacks
it, stores the optional ``heroic_inspiration_transfer`` pending decision in the
authoritative combat state.  It never blocks the rest; an unanswered decision
can be answered later or declined.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime
from src.engine.player_control import is_ai_controlled

from ..character.heroic_inspiration import grant_species_long_rest_inspiration


def _holds(character: Any) -> bool:
    if not isinstance(character, dict):
        return False
    canonical = character.get("ruleset_character")
    flag = canonical.get("heroic_inspiration") if isinstance(canonical, dict) else None
    return isinstance(flag, dict) and flag.get("granted") is True


def register_long_rest_transfer(
    runtime: Any, instance: Any, user_id: str, character_before: Any,
    rest: str, operation_id: str,
) -> dict[str, Any] | None:
    if rest != "long":
        return None
    if not isinstance(character_before, dict):
        return None
    canonical = character_before.get("ruleset_character")
    if not isinstance(canonical, dict):
        return None
    flag = canonical.get("heroic_inspiration")
    if not (isinstance(flag, dict) and flag.get("granted") is True):
        return None
    locale = str(canonical.get("locale") or "")
    content_loader = getattr(runtime, "_content_bundle", None)
    bundle = (
        content_loader(locale, instance) if callable(content_loader)
        else runtime.load_bundle(locale)
    )
    targets: list[str] = []
    players = getattr(instance, "players", None)
    if not isinstance(players, dict):
        return None
    active_humans = getattr(instance, "active_human_players", None)
    for uid in sorted(players):
        if uid == user_id:
            continue
        if active_humans is not None and uid not in active_humans:
            continue
        if is_ai_controlled(instance, uid):
            continue
        sheet = instance.get_character_sheet(uid)
        other = (sheet or {}).get("ruleset_character") if isinstance(sheet, dict) else None
        target_flag = other.get("heroic_inspiration") if isinstance(other, dict) else None
        if not (isinstance(target_flag, dict) and target_flag.get("granted") is True):
            targets.append(str(uid))
    if not targets:
        return None
    assigned_to = (
        str(getattr(instance, "gm_uid", "") or "")
        if is_ai_controlled(instance, user_id) else str(user_id)
    )
    events = grant_species_long_rest_inspiration(
        canonical, bundle,
        owner_id=str(user_id), eligible_target_ids=targets,
        decision_token=str(operation_id or ""), assigned_to=assigned_to,
    )
    decision = next(
        (
            {key: deepcopy(value) for key, value in event.items() if key != "type"}
            for event in events
            if event.get("type") == "dnd2024.decision.pending"
        ),
        None,
    )
    if decision is None:
        return None
    state = ruleset_runtime.state(instance)
    if not isinstance(state, dict):
        return None
    combat = state.get("combat")
    if not isinstance(combat, dict):
        combat = {}
        state["combat"] = combat
    if not isinstance(combat.get("pending_decisions"), list):
        combat["pending_decisions"] = []
    pending = combat["pending_decisions"]
    if not any(
        isinstance(item, dict) and item.get("decision_id") == decision["decision_id"]
        for item in pending
    ):
        pending.append(deepcopy(decision))
    return deepcopy(decision)
