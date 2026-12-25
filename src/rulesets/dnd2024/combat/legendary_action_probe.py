"""Eligibility probe for legendary action options (LA-S1).

Window opening, GM projection and automatic play all need the same answer:
would the authoritative validator accept at least one submission of this
printed option against the live board?  Asking the real
``_validate_legendary_action`` (on a shallow trial combat with a synthetic
window) keeps ``available`` and candidate selection in lockstep with what a
submission accepts: an out-of-range option is neither marked available nor
enough to open a window.  This module is a leaf and imports no engine,
resolution or validation module.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from typing import Any

from .legendary_displacement import legendary_half_speed
from .primitives import CombatIntentError
from .spatial import distance_ft, is_grid, position_of


def attack_range(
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


def grid_cells_within(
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


def attack_displacement_payloads(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
    effect: Mapping[str, Any], attack_id: str, target_id: str,
) -> list[dict[str, Any]]:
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
    reach = attack_range(engine, instance, combat, actor_id, attack_id)
    if is_grid(combat):
        board = combat.get("board") or {}
        current = position_of(combat, actor_id)
        target_pos = position_of(combat, target_id)
        # "up to half its Speed" includes staying put: keep the current cell as
        # a candidate even when the budget is 0 or every other cell is blocked.
        cells = list(grid_cells_within(combat, actor_id, max(budget, 0)))
        cells.append({"x": int(current.get("x", 0)), "y": int(current.get("y", 0))})
        scored = []
        for cell in cells:
            landing = {
                "x": cell["x"], "y": cell["y"],
                "footprint": current.get("footprint") or {"w": 1, "h": 1},
            }
            if distance_ft(board, landing, target_pos) > reach:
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
    needed = max(0, abs(delta) - reach)
    key = "distance" if kind == "move" else "teleport_distance"
    payloads: list[dict[str, Any]] = []
    if budget > 0:
        amount = min(5, budget) if needed <= 0 else min(budget, needed)
        if amount > 0:
            if needed > budget:
                # Could not get in range with the full displacement; still
                # return the longest move so validation reports the illegal range.
                amount = budget
            payloads.append({key: direction * amount})
    if abs(delta) <= reach or budget <= 0:
        payloads.append({key: 0})
    return payloads


def probe_targets(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
) -> list[dict[str, Any]]:
    """Living hostile targets in deterministic order for candidate probing."""

    targets = [
        target for target in engine._hostile_targets(instance, combat, actor_id)
        if int(target.get("hp", 0) or 0) > 0
        and not target.get("is_dead")
        and "dead" not in (target.get("conditions") or {})
    ]
    targets.sort(key=lambda target: (
        engine._distance(combat, actor_id, str(target["actor_id"])),
        int(target.get("hp", 0) or 0),
        str(target["actor_id"]),
    ))
    return targets


def option_probe_intents(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    window_id: str, actor_id: str, option: Mapping[str, Any],
    targets: list[dict[str, Any]] | None = None,
) -> Iterator[dict[str, Any]]:
    """Every payload shape an option accepts, without gameplay identifiers."""

    effect = option.get("effect")
    effect = effect if isinstance(effect, Mapping) else {}
    if str(effect.get("kind") or "") != "attack":
        return
    option_id = str(option.get("id") or "")
    if targets is None:
        targets = probe_targets(engine, instance, combat, actor_id)
    for target in targets:
        target_id = str(target["actor_id"])
        for attack_id in effect.get("attack_ids") or []:
            attack_id = str(attack_id)
            for payload in attack_displacement_payloads(
                engine, instance, combat, actor_id, effect, attack_id, target_id,
            ):
                yield {
                    "type": "legendary_action",
                    "window_id": window_id,
                    "actor_id": actor_id,
                    "option_id": option_id,
                    "attack_id": attack_id,
                    "target_id": target_id,
                    **payload,
                }


def legendary_option_legal(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    window_id: str, after_actor_id: str, acted_actor_ids: Any,
    actor_id: str, option: Mapping[str, Any],
    targets: list[dict[str, Any]] | None = None,
) -> bool:
    """True when at least one submission of ``option`` would validate now."""

    trial = {
        **combat,
        "legendary_window": {
            "window_id": window_id,
            "after_actor_id": str(after_actor_id),
            "acted_actor_ids": [str(item) for item in acted_actor_ids],
            "phase": "choosing",
        },
    }
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    for intent in option_probe_intents(
        engine, instance, trial, window_id=window_id,
        actor_id=actor_id, option=option, targets=targets,
    ):
        payload = {
            "intent_id": "probe:legendary",
            "expected_version": 0,
            "submitted_by": gm_uid,
            **intent,
        }
        try:
            engine._validate_legendary_action(
                instance, trial, payload, gm_uid, gm_uid,
            )
        except CombatIntentError:
            continue
        return True
    return False
