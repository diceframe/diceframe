"""Deterministic automatic choice for an open legendary action window (LA-S1).

The window must never wedge an automatic turn: when any candidate option is
provably legal it is returned, otherwise the whole window is skipped.  Every
candidate is trial-validated through the authoritative validator before it is
returned, so automatic play cannot submit something a human could not.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .legendary_actions import (
    legendary_candidates,
    legendary_option_blocker,
    legendary_options,
    legendary_runtime_state,
)
from .legendary_displacement import legendary_half_speed
from .primitives import CombatIntentError, actor_kind
from .spatial import distance_ft, is_grid, position_of


def _attack_range(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor_id: str, attack_id: str,
) -> int:
    actor = engine._actor_view(instance, combat, actor_id)
    attack = next(
        (
            item for item in actor.get("attacks") or []
            if isinstance(item, Mapping) and str(item.get("id") or "") == attack_id
        ),
        None,
    )
    if attack is None:
        return 5
    return int(attack.get("long_range") or attack.get("range") or 5)


def _grid_cells_within(
    combat: Mapping[str, Any], actor_id: str, budget_ft: int,
) -> list[dict[str, int]]:
    board = combat.get("board") or {}
    if not isinstance(board, Mapping) or "cell_size" not in board:
        return []
    cell_size = int(board["cell_size"])
    steps = budget_ft // cell_size
    if steps <= 0:
        return []
    start = position_of(combat, actor_id)
    result: list[dict[str, int]] = []
    for dx in range(-steps, steps + 1):
        for dy in range(-steps, steps + 1):
            if dx == 0 and dy == 0:
                continue
            if max(abs(dx), abs(dy)) > steps:
                continue
            result.append({
                "x": int(start.get("x", 0)) + dx,
                "y": int(start.get("y", 0)) + dy,
            })
    return result


def _candidate_payloads(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
    option: Mapping[str, Any], attack_id: str, target_id: str,
) -> list[dict[str, Any]]:
    effect = option.get("effect")
    effect = effect if isinstance(effect, Mapping) else {}
    displacement = effect.get("displacement")
    if not isinstance(displacement, Mapping):
        return [{}]
    kind = str(displacement.get("kind") or "")
    if kind == "move":
        budget = legendary_half_speed(engine, instance, combat, actor_id)
    elif kind == "teleport":
        budget = int(displacement.get("up_to_ft") or 0)
    else:
        return []
    if budget <= 0:
        return []
    attack_range = _attack_range(engine, instance, combat, actor_id, attack_id)
    if is_grid(combat):
        board = combat.get("board") or {}
        current = position_of(combat, actor_id)
        target_pos = position_of(combat, target_id)
        scored = []
        for cell in _grid_cells_within(combat, actor_id, budget):
            landing = {
                "x": cell["x"], "y": cell["y"],
                "footprint": current.get("footprint") or {"w": 1, "h": 1},
            }
            if distance_ft(board, landing, target_pos) > attack_range:
                continue
            scored.append((
                distance_ft(board, landing, target_pos),
                distance_ft(board, current, landing),
                cell["x"], cell["y"], cell,
            ))
        scored.sort(key=lambda row: row[:4])
        return [{"target_cell": row[4]} for row in scored[:24]]
    positions = combat.get("positions") or {}
    origin = int(positions.get(actor_id, 0) or 0)
    target = int(positions.get(target_id, 0) or 0)
    delta = target - origin
    direction = 1 if delta > 0 else -1 if delta < 0 else 1
    needed = max(0, abs(delta) - attack_range)
    if kind == "teleport" and needed <= 0:
        amount = min(5, budget)
    elif needed <= 0:
        amount = min(5, budget)
    else:
        amount = min(budget, needed)
    if amount <= 0:
        return []
    if needed > budget:
        # Could not get in range with the full displacement; still return the
        # longest move so the authoritative validator reports the illegal range.
        amount = budget
    key = "distance" if kind == "move" else "teleport_distance"
    return [{key: direction * amount}]


def automatic_legendary_action(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    window: Mapping[str, Any], version: int, gm_uid: str,
) -> dict[str, Any] | None:
    """Return one legal ``legendary_action`` or ``legendary_action.skip``."""

    if str(window.get("phase") or "") != "choosing":
        return None
    window_id = str(window.get("window_id") or "")
    candidates = legendary_candidates(
        engine, instance, combat, str(window.get("after_actor_id") or ""),
        exclude=window.get("acted_actor_ids") or [],
    )
    enemies = combat.get("enemies") or {}
    counter = 0
    for actor_id in candidates:
        kind, raw_id = actor_kind(actor_id)
        enemy = enemies.get(raw_id) if kind == "enemy" else None
        if not isinstance(enemy, Mapping):
            continue
        state = legendary_runtime_state(combat, actor_id, enemy)
        targets = [
            target for target in engine._hostile_targets(instance, combat, actor_id)
            if int(target.get("hp", 0) or 0) > 0 and not target.get("is_dead")
        ]
        targets.sort(key=lambda target: (
            engine._distance(combat, actor_id, str(target["actor_id"])),
            int(target.get("hp", 0) or 0),
            str(target["actor_id"]),
        ))
        for option in legendary_options(enemy):
            if legendary_option_blocker(engine, option, state) != "":
                continue
            effect = option.get("effect")
            effect = effect if isinstance(effect, Mapping) else {}
            if str(effect.get("kind") or "") != "attack":
                continue
            option_id = str(option.get("id") or "")
            for target in targets:
                target_id = str(target["actor_id"])
                for attack_id in effect.get("attack_ids") or []:
                    attack_id = str(attack_id)
                    for payload in _candidate_payloads(
                        engine, instance, combat, actor_id, option, attack_id,
                        target_id,
                    ):
                        counter += 1
                        intent: dict[str, Any] = {
                            "intent_id": (
                                f"auto:legendary:{version}:{window_id}:"
                                f"{actor_id}:{option_id}:{counter}"
                            ),
                            "type": "legendary_action",
                            "expected_version": int(version),
                            "submitted_by": gm_uid,
                            "window_id": window_id,
                            "actor_id": actor_id,
                            "option_id": option_id,
                            "attack_id": attack_id,
                            "target_id": target_id,
                            **payload,
                        }
                        try:
                            engine._validate(instance, intent)
                        except CombatIntentError:
                            continue
                        return intent
    return {
        "intent_id": f"auto:legendary:{version}:{window_id}:skip",
        "type": "legendary_action.skip",
        "expected_version": int(version),
        "submitted_by": gm_uid,
        "window_id": window_id,
    }
