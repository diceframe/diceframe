"""Legendary action runtime state, window helpers and turn-advance sharing.

Legendary actions are not reactions or actions: a stat block owns a uses pool
that refills at the start of its own turns, and a window that opens right after
another creature's turn ends.  Keeping the state math and candidate selection
here leaves ``resolution.py`` and ``availability.py`` as thin wiring while both
the window path and the no-window path share one ``advance_turn_events``.

This module is a leaf: it must not import the engine, resolution or validation
modules.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from copy import deepcopy
from typing import Any

from .check_modes import condition_flags
from .legendary_action_probe import legendary_option_legal, probe_targets
from .legendary_spellcasting import (
    legendary_spellcasting_blocker,
    legendary_spellcasting_profile,
)
from .obscurement import zone_speed_halved
from .primitives import (
    HEROIC_TRANSFER_DECISION,
    PROJECTED_ACTORS_KEY,
    CombatIntentError,
    actor_kind,
    combat_turn_slots,
)

LEGENDARY_WINDOW_OPENED = "dnd2024.legendary_window.opened"
LEGENDARY_WINDOW_UPDATED = "dnd2024.legendary_window.updated"
LEGENDARY_WINDOW_CLOSED = "dnd2024.legendary_window.closed"
LEGENDARY_ACTION_USED = "dnd2024.legendary_action.used"
OPTION_LIMIT_OWNER_TURN_START = "until_owner_turn_start"

#: Effect kinds the runtime can settle (LA-S2 adds save_action / spellcasting).
LEGENDARY_SUPPORTED_EFFECT_KINDS = frozenset({
    "attack", "save_action", "spellcasting",
})

BLOCKED_NOT_AUTOMATED = "not_automated"
BLOCKED_OPTION_SPENT = "option_spent"
BLOCKED_INSUFFICIENT_USES = "insufficient_uses"
BLOCKED_MISSING_SAVE_DC = "missing_save_dc"
BLOCKED_MISSING_ATTACK_BONUS = "missing_attack_bonus"
BLOCKED_NO_LEGAL_TARGET = "no_legal_target"


def legendary_action_actor(payload: Mapping[str, Any]) -> str:
    """The creature named by a legendary action window intent."""

    return str(payload.get("actor_id") or "")


def legendary_action_option(payload: Mapping[str, Any]) -> str:
    """The printed legendary action option named by the intent."""

    return str(payload.get("option_id") or "")


def legendary_action_target(payload: Mapping[str, Any]) -> str:
    """The target named by an attack legendary action intent."""

    return str(payload.get("target_id") or "")


def legendary_action_attack(payload: Mapping[str, Any]) -> Any:
    """The optional explicit attack id (None when the option has one attack)."""

    return payload.get("attack_id")


def legendary_action_intent_id(payload: Mapping[str, Any]) -> str:
    """The submitted id, used to key the nested decision of a displacement."""

    return str(payload.get("intent_id") or "")


def legendary_options(enemy: Mapping[str, Any]) -> list[dict[str, Any]]:
    raw = enemy.get("legendary_actions")
    if not isinstance(raw, list):
        return []
    return [row for row in raw if isinstance(row, dict)]


def legendary_max_uses(enemy: Mapping[str, Any]) -> int:
    value = enemy.get("legendary_action_uses")
    if isinstance(value, bool) or not isinstance(value, int):
        return 0
    return value


def legendary_option_by_id(
    enemy: Mapping[str, Any], option_id: str,
) -> dict[str, Any] | None:
    for option in legendary_options(enemy):
        if str(option.get("id") or "") == option_id:
            return option
    return None


def legendary_runtime_state(
    combat: Mapping[str, Any], actor_id: str, enemy: Mapping[str, Any],
) -> dict[str, Any]:
    """The stored pool for one enemy, or a default full pool for old saves."""

    table = combat.get("legendary_actions")
    state = table.get(actor_id) if isinstance(table, Mapping) else None
    if isinstance(state, Mapping):
        return {
            "uses_left": int(state.get("uses_left", 0) or 0),
            "options_used": list(state.get("options_used") or []),
        }
    return {"uses_left": legendary_max_uses(enemy), "options_used": []}


def legendary_option_blocker(
    engine: Any, option: Mapping[str, Any], state: Mapping[str, Any],
) -> str:
    """First reason this option cannot be chosen right now, or ``""``.

    Order is deliberate: an option the engine cannot settle is reported as
    ``not_automated`` even when its pool is also spent, because there is no
    version of it the table can click.  The spellcasting numeric blocker is
    filled in by S2.
    """

    effect = option.get("effect")
    effect = effect if isinstance(effect, Mapping) else {}
    kind = str(effect.get("kind") or "")
    if kind == "not_automated" or kind not in LEGENDARY_SUPPORTED_EFFECT_KINDS:
        return BLOCKED_NOT_AUTOMATED
    profile_blocker = ""
    if kind == "spellcasting":
        profile_blocker = legendary_spellcasting_blocker(
            legendary_spellcasting_profile(engine, effect), effect,
        )
        if profile_blocker == BLOCKED_NOT_AUTOMATED:
            return BLOCKED_NOT_AUTOMATED
    if (
        option.get("option_limit") == OPTION_LIMIT_OWNER_TURN_START
        and str(option.get("id") or "") in set(state.get("options_used") or [])
    ):
        return BLOCKED_OPTION_SPENT
    cost = int(option.get("cost") or 0)
    if cost > int(state.get("uses_left") or 0):
        return BLOCKED_INSUFFICIENT_USES
    return profile_blocker


def legendary_candidates(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    after_actor_id: str, *, window_id: str,
    exclude: Iterable[str] = (),
    events: Iterable[Mapping[str, Any]] = (),
) -> list[str]:
    """Enemy actors that may take a legendary action in this window, in order.

    A candidate must be another living, non-incapacitated enemy with a printed
    option that is usable *and executable* right now: the static blockers pass
    (not ``not_automated``, not option-locked, affordable from its remaining
    uses) and ``legendary_option_legal`` proves at least one legal submission
    against the live board (target in reach, legal displacement, ...).
    Creatures whose only options cannot be submitted never open a window and
    never block the turn.
    """

    excluded = {str(item) for item in exclude}
    event_list = list(events)
    projected = (
        project_combat_after_events(engine, instance, combat, event_list)
        if event_list else combat
    )
    order = [str(item) for item in (projected.get("initiative") or [])]
    enemies = projected.get("enemies") or {}
    result: list[str] = []
    for actor_id in order:
        if actor_id == str(after_actor_id) or actor_id in excluded:
            continue
        kind, raw_id = actor_kind(actor_id)
        if kind != "enemy":
            continue
        enemy = enemies.get(raw_id)
        if not isinstance(enemy, Mapping):
            continue
        options = legendary_options(enemy)
        if not options:
            continue
        if int(enemy.get("hp", 0) or 0) <= 0:
            continue
        conditions = set((enemy.get("conditions") or {}).keys())
        if "dead" in conditions:
            continue
        flags = condition_flags(
            engine.catalog.conditions, {code: {} for code in conditions},
        )
        if flags["incapacitated"]:
            continue
        state = legendary_runtime_state(projected, actor_id, enemy)
        usable = [
            option for option in options
            if legendary_option_blocker(engine, option, state) == ""
        ]
        if not usable:
            continue
        targets = probe_targets(engine, instance, projected, actor_id)
        if any(
            legendary_option_legal(
                engine, instance, projected,
                window_id=window_id,
                after_actor_id=str(after_actor_id),
                acted_actor_ids=excluded,
                actor_id=actor_id, option=option, targets=targets,
            )
            for option in usable
        ):
            result.append(actor_id)
    return result


def legendary_window_open_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    previous_actor: str, events: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]] | None:
    """Open the window after a turn ends, or ``None`` to advance as before."""

    window_id = (
        f"legendary-window:{previous_actor}:"
        f"{int(combat.get('turn_index', 0) or 0)}:"
        f"{int(combat.get('round', 0) or 0)}"
    )
    if legendary_candidates(
        engine, instance, combat, previous_actor, window_id=window_id,
        events=events,
    ) == []:
        return None
    return [{
        "type": LEGENDARY_WINDOW_OPENED,
        "window_id": window_id,
        "after_actor_id": str(previous_actor),
    }]


def pending_decisions_after(
    combat: Mapping[str, Any], events: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Blocking pending decisions left after ``events`` (existing minus cleared plus new)."""

    pending: dict[str, dict[str, Any]] = {}
    for row in combat.get("pending_decisions") or []:
        if (
            isinstance(row, Mapping)
            and row.get("decision_id")
            and str(row.get("kind") or "") != HEROIC_TRANSFER_DECISION
        ):
            pending[str(row["decision_id"])] = dict(row)
    for event in events:
        etype = event.get("type")
        decision_id = str(event.get("decision_id") or "")
        if etype == "dnd2024.decision.cleared":
            pending.pop(decision_id, None)
        elif etype == "dnd2024.decision.pending":
            if str(event.get("kind") or "") == HEROIC_TRANSFER_DECISION:
                continue
            pending[decision_id] = dict(event)
    return list(pending.values())


def project_combat_after_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    """A shallow combat copy with every actor's HP/conditions/positions updated.

    Used only while planning the next events inside one authoritative batch:
    resolution reads distances, living actors and slots off this copy so a
    legendary action that kills the next actor actually skips them.  Enemies
    live in ``combat["enemies"]``; players, companions and summons live in the
    instance, so their post-event HP/temp HP/conditions are carried in a
    temporary overlay that ``_build_base_actor_view`` reads back.
    """

    from .spatial import position_delta

    projected: dict[str, Any] = dict(combat)
    enemies: dict[str, dict[str, Any]] = {}
    for enemy_id, entry in (combat.get("enemies") or {}).items():
        if isinstance(entry, Mapping):
            copied = dict(entry)
            copied["conditions"] = dict(entry.get("conditions") or {})
            enemies[str(enemy_id)] = copied
    projected["enemies"] = enemies
    overlay: dict[str, dict[str, Any]] = {}
    existing = combat.get(PROJECTED_ACTORS_KEY)
    if isinstance(existing, Mapping):
        for actor_id, saved_row in existing.items():
            if isinstance(saved_row, Mapping):
                overlay[str(actor_id)] = {
                    "hp": int(saved_row.get("hp", 0) or 0),
                    "temp_hp": int(saved_row.get("temp_hp", 0) or 0),
                    "conditions": deepcopy(dict(saved_row.get("conditions") or {})),
                }
    else:
        actor_ids: set[str] = {
            str(item) for item in (combat.get("initiative") or [])
        }
        try:
            actor_ids.update(
                str(target["actor_id"])
                for target in engine._all_targets(instance, combat)
            )
        except CombatIntentError:
            pass
        for actor_id in sorted(actor_ids):
            kind, _raw = actor_kind(actor_id)
            if kind == "enemy":
                continue
            try:
                view = engine._base_actor_view(instance, combat, actor_id)
            except CombatIntentError:
                continue
            overlay[actor_id] = {
                "hp": int(view.get("hp", 0) or 0),
                "temp_hp": int(view.get("temp_hp", 0) or 0),
                "conditions": deepcopy(dict(view.get("conditions") or {})),
            }
    positions = {
        str(key): int(value or 0)
        for key, value in (combat.get("positions") or {}).items()
    }
    spatial_positions: dict[str, Any] = {}
    raw_spatial = combat.get("spatial_position")
    if isinstance(raw_spatial, Mapping):
        spatial_positions = {
            str(key): (dict(value) if isinstance(value, Mapping) else value)
            for key, value in raw_spatial.items()
        }
    event_list = list(events)
    for event in event_list:
        etype = event.get("type")
        if etype == "resource.changed":
            target_id = str(event.get("target_id") or "")
            kind, raw_id = actor_kind(target_id)
            row: dict[str, Any] | None = None
            if kind == "enemy" and raw_id in enemies:
                row = enemies[raw_id]
            elif target_id in overlay:
                row = overlay[target_id]
            if row is None:
                continue
            resource = str(event.get("resource") or "hp")
            if resource == "temp_hp":
                row["temp_hp"] = max(
                    int(row.get("temp_hp", 0) or 0),
                    int(event.get("amount", 0) or 0),
                )
                continue
            if resource != "hp":
                continue
            delta = int(event.get("delta", 0) or 0)
            temp_hp = int(row.get("temp_hp", 0) or 0)
            if delta < 0 and temp_hp > 0 and not event.get("healing"):
                absorbed = min(temp_hp, -delta)
                temp_hp -= absorbed
                delta += absorbed
                row["temp_hp"] = temp_hp
            row["hp"] = max(0, int(row.get("hp", 0) or 0) + delta)
        elif etype in {"condition.applied", "condition.removed"}:
            target_id = str(event.get("target_id") or "")
            kind, raw_id = actor_kind(target_id)
            row = None
            if kind == "enemy" and raw_id in enemies:
                row = enemies[raw_id]
            elif target_id in overlay:
                row = overlay[target_id]
            if row is None:
                continue
            condition = str(event.get("condition") or "")
            conditions = row["conditions"]
            if etype == "condition.applied":
                conditions[condition] = {
                    key: value for key, value in event.items()
                    if key not in {"type", "target_id", "condition"}
                }
            else:
                conditions.pop(condition, None)
        elif etype == "dnd2024.position.changed":
            actor_id = str(event.get("actor_id") or "")
            if not actor_id:
                continue
            cell = event.get("target_cell")
            if isinstance(cell, Mapping):
                current = dict(spatial_positions.get(actor_id) or {})
                current["x"] = int(cell.get("x", 0) or 0)
                current["y"] = int(cell.get("y", 0) or 0)
                spatial_positions[actor_id] = current
            else:
                delta = position_delta(
                    {**combat, "positions": positions}, event,
                )
                positions[actor_id] = int(positions.get(actor_id, 0) or 0) + delta
    projected["positions"] = positions
    if spatial_positions:
        projected["spatial_position"] = spatial_positions
    if overlay:
        projected[PROJECTED_ACTORS_KEY] = overlay
    return projected

def player_conditions_after_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]] = (),
) -> dict[str, set[str]]:
    """Player conditions used to choose the next actor, with event overlay."""

    event_list = list(events)
    result: dict[str, set[str]] = {}
    for raw_id in combat.get("initiative") or []:
        actor_id = str(raw_id)
        if not actor_id.startswith("player:"):
            continue
        try:
            view = engine._actor_view(instance, combat, actor_id)
            conditions = set((view.get("conditions") or {}).keys())
        except Exception:  # pragma: no cover - missing actor is treated as gone
            conditions = set()
        for event in event_list:
            if str(event.get("target_id") or "") != actor_id:
                continue
            etype = event.get("type")
            if etype == "condition.applied":
                conditions.add(str(event.get("condition") or ""))
            elif etype == "condition.removed":
                conditions.discard(str(event.get("condition") or ""))
        result[actor_id] = conditions
    return result


def legendary_combat_outcome(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    events: Iterable[Mapping[str, Any]],
) -> str | None:
    """Victory / party-incapacitated / party-defeated after a batch's effects."""

    event_list = list(events)
    projected = project_combat_after_events(engine, instance, combat, event_list)
    if not any(
        int(enemy.get("hp", 0) or 0) > 0
        for enemy in (projected.get("enemies") or {}).values()
        if isinstance(enemy, Mapping)
    ):
        return "victory"
    if not combat.get("initiative"):
        return None
    conditions = player_conditions_after_events(
        engine, instance, projected, event_list,
    )
    if conditions and not any(
        "dead" not in player and "stable" not in player
        for player in conditions.values()
    ):
        return (
            "party_incapacitated"
            if any(
                "stable" in player and "dead" not in player
                for player in conditions.values()
            )
            else "party_defeated"
        )
    return None


def advance_turn_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    previous_actor: str, player_conditions: Mapping[str, set[str]], rng: Any,
) -> list[dict[str, Any]]:
    """The one turn-advance path shared by ``end_turn`` and the LA window.

    The caller owns earlier events (turn-end settlement or the closing LA
    window); this returns outstanding expiries, ``turn.advanced`` and the whole
    next turn-start chain.  It is extracted from ``_end_turn_events`` without
    changing the order or parameters.
    """

    previous_index = int(combat["turn_index"])
    slots = combat_turn_slots(combat)
    next_index = previous_index
    wraps = 0
    for _ in range(len(slots)):
        next_index = (next_index + 1) % len(slots)
        if next_index == 0:
            wraps += 1
        slot = slots[next_index]
        if slot.get("retired"):
            continue
        rounds = slot.get("rounds")
        if isinstance(rounds, list) and int(combat["round"]) + wraps not in rounds:
            continue
        candidate = engine._actor_view(instance, combat, str(slot["actor_id"]))
        if candidate["kind"] in {"enemy", "companion", "summon"} and candidate["hp"] <= 0:
            continue
        conditions = player_conditions.get(
            candidate["actor_id"], candidate["conditions"],
        )
        if "dead" in conditions or "stable" in conditions:
            continue
        break
    next_round = int(combat["round"]) + wraps
    next_actor = str(slots[next_index]["actor_id"])
    next_view = engine._actor_view(instance, combat, next_actor)
    return [
        *engine._superior_defense_expiry_events(instance, combat, next_round),
        *engine._world_clock_expiry_events(instance, combat),
        {
            "type": "dnd2024.turn.advanced",
            "round": next_round,
            "turn_index": next_index,
            "actor_id": next_actor,
            "slot_id": str(slots[next_index]["slot_id"]),
            "previous_actor_id": previous_actor,
            "economy": engine._fresh_economy(
                next_view,
                zone_speed_halved=zone_speed_halved(combat, next_actor),
            ),
        },
        *engine._turn_start_events(
            instance, combat, next_view, rng,
            boundary=engine._turn_start_boundary(
                round=next_round, turn_index=next_index,
                slot_id=str(slots[next_index]["slot_id"]),
            ),
        ),
    ]


def window_updated_event(
    window_id: str, *, phase: str, resume: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "type": LEGENDARY_WINDOW_UPDATED,
        "window_id": window_id,
        "phase": phase,
        "resume": deepcopy(resume),
    }


def window_settling_event(
    window_id: str, *, actor_id: str, after_move_attack: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if after_move_attack is None:
        resume: dict[str, Any] = {"kind": "advance"}
    else:
        resume = {"kind": "attack_after_move", **after_move_attack}
    return window_updated_event(window_id, phase="settling", resume=resume)


def legendary_finish_events(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    window: Mapping[str, Any], *, actor_id: str,
    all_events: Iterable[Mapping[str, Any]], rng: Any,
) -> list[dict[str, Any]]:
    """Close/reopen the window or advance the turn after an LA batch."""

    event_list = list(all_events)
    outcome = legendary_combat_outcome(engine, instance, combat, event_list)
    if outcome is not None:
        return [{"type": "dnd2024.combat.ended", "reason": outcome}]
    excluded = set(str(item) for item in (window.get("acted_actor_ids") or []))
    excluded.add(str(actor_id))
    remaining = legendary_candidates(
        engine, instance, combat, str(window.get("after_actor_id") or ""),
        window_id=str(window.get("window_id") or ""),
        exclude=excluded, events=event_list,
    )
    if remaining:
        if window.get("phase") == "settling":
            return [window_updated_event(
                str(window.get("window_id") or ""), phase="choosing", resume=None,
            )]
        return []
    projected = project_combat_after_events(engine, instance, combat, event_list)
    player_conditions = player_conditions_after_events(
        engine, instance, projected, event_list,
    )
    return [
        {
            "type": LEGENDARY_WINDOW_CLOSED,
            "window_id": str(window.get("window_id") or ""),
        },
        *advance_turn_events(
            engine, instance, projected,
            str(window.get("after_actor_id") or ""),
            player_conditions, rng,
        ),
    ]
