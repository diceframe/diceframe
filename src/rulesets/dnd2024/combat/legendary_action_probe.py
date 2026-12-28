"""Eligibility probe for legendary action options (LA-S1, extended in S2).

Window opening, GM projection and automatic play all need the same answer:
would the authoritative validator accept at least one submission of this
printed option against the live board?  Asking the real
``_validate_legendary_action`` (on a shallow trial combat with a synthetic
window) keeps ``available`` and candidate selection in lockstep with what a
submission accepts: an out-of-range option is neither marked available nor
enough to open a window.  This module is a leaf and imports no engine,
resolution or validation module; the area-placement geometry is borrowed from
the availability mixin by method call because ``targeting`` sits in the shared
combat cycle.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping, Sequence
from typing import Any

from .enemy_spellcasting_ai import (
    spell_conditions,
    spell_deals_damage,
    spell_has_hostile_output,
)
from .legendary_displacement import legendary_half_speed
from .legendary_spellcasting import legendary_spellcasting_profile
from .primitives import CombatIntentError, actor_kind, actor_side
from .spatial import distance_ft, is_grid, position_of
from .spell_area_facts import takes_chosen_targets
from .spell_shapes import ZoneKind
from .spellcasting_intent import spell_choice_payload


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


def spellcasting_displacement_payloads(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
    effect: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Landing payloads for a self-cast legendary option that also moves.

    Cloaked Flight casts Invisibility on itself and then flies up to half its
    Speed; there is no hostile target to anchor the probe on, so the payloads
    are the nearest free cells (grid) or both signed distances (theater).
    """

    displacement = effect.get("displacement")
    if not isinstance(displacement, Mapping):
        return []
    kind = str(displacement.get("kind") or "")
    if kind == "move":
        budget = legendary_half_speed(engine, instance, combat, actor_id)
    elif kind == "teleport":
        budget = int(displacement.get("up_to_ft") or 0)
    else:
        return []
    if budget <= 0:
        return []
    if is_grid(combat):
        board = combat.get("board") or {}
        cell_size = int(board.get("cell_size") or 5)
        max_steps = budget // cell_size
        if max_steps <= 0:
            return []
        start = position_of(combat, actor_id)
        payloads: list[dict[str, Any]] = []
        for ring in range(1, max_steps + 1):
            for dx in range(-ring, ring + 1):
                for dy in range(-ring, ring + 1):
                    if max(abs(dx), abs(dy)) != ring:
                        continue
                    if len(payloads) >= 24:
                        break
                    payloads.append({"target_cell": {
                        "x": int(start.get("x", 0)) + dx,
                        "y": int(start.get("y", 0)) + dy,
                    }})
                if len(payloads) >= 24:
                    break
            if len(payloads) >= 24:
                break
        # "up to half its Speed" includes staying in place (0 feet) even when
        # every other cell is walled off or occupied.
        payloads.append({"target_cell": {
            "x": int(start.get("x", 0)), "y": int(start.get("y", 0)),
        }})
        return payloads
    key = "distance" if kind == "move" else "teleport_distance"
    return [{key: budget}, {key: -budget}, {key: 0}]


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


def save_action_payloads(
    targets: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    return [{"target_ids": [str(target["actor_id"])]} for target in targets]


def _resolve_geometry(
    engine: Any, geometry: Mapping[str, Any] | None,
) -> Mapping[str, Any] | None:
    if geometry is not None:
        return geometry
    factory = getattr(engine, "_legendary_area_geometry", None)
    return factory() if callable(factory) else None


def _probe_all_targets(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
) -> list[dict[str, Any]]:
    """Living actors on every side, for human-facing availability probes."""

    rows = [
        target for target in engine._all_targets(instance, combat)
        if int(target.get("hp", 0) or 0) > 0
        and not target.get("is_dead")
        and "dead" not in (target.get("conditions") or {})
    ]
    rows.sort(key=lambda target: (
        engine._distance(combat, actor_id, str(target["actor_id"])),
        str(target["actor_id"]),
    ))
    return rows


def spellcasting_payloads(
    engine: Any, instance: Any, combat: Mapping[str, Any], actor_id: str,
    effect: Mapping[str, Any], profile: Any,
    targets: Sequence[Mapping[str, Any]], geometry: Mapping[str, Any] | None,
    *, safe_only: bool = False,
) -> list[dict[str, Any]]:
    spell_effect = profile.spell_effect
    if not isinstance(spell_effect, Mapping) or profile.shape is None:
        return []
    # Hostile-output and already-conditioned filters are automatic-play
    # heuristics; a human GM's availability probe must still offer buffs and
    # control spells whose target already carries a condition.
    if safe_only and not spell_has_hostile_output(spell_effect):
        return []
    shape = profile.shape
    if shape.zone is ZoneKind.SETTLED:
        if is_grid(combat) and not takes_chosen_targets(spell_effect):
            geometry = _resolve_geometry(engine, geometry)
            if geometry is None:
                return []
            hostiles_side, allies_side = geometry["area_sides"](
                engine._all_targets(instance, combat),
                actor_side(actor_kind(actor_id)[0]),
                actor_id,
            )
            if safe_only:
                safe = geometry["safe_area_candidates"](
                    combat, actor_id, spell_effect, hostiles_side, allies_side,
                )
                chosen_iter = geometry["ranked_area_candidates"](
                    safe, min_hostiles=1,
                )
            else:
                chosen_iter = iter(geometry["area_candidates"](
                    combat, actor_id, spell_effect, hostiles_side, allies_side,
                ))
            return [
                geometry["placement_fields"](chosen, spell_effect)
                for chosen in chosen_iter
            ]
        if is_grid(combat):
            # Grid placed-area spells with chosen subjects need both geometry
            # and named targets; they remain outside this probe for now.
            return []
        if str(spell_effect.get("origin_mode") or "center") == "face":
            return [{}]
        # Theater has no placed origin: a settled area spell is validated as
        # its named targets, exactly as the manual form submits it.
    elif shape.zone is not None:
        return []
    scope = str(
        effect.get("target_scope") or profile.entry.get("target_scope") or ""
    )
    if scope == "self":
        return [{}]
    conditions = (
        set() if spell_deals_damage(spell_effect)
        else spell_conditions(spell_effect)
    )
    candidate_targets = (
        targets if safe_only else _probe_all_targets(engine, instance, combat, actor_id)
    )
    payloads: list[dict[str, Any]] = []
    for target in candidate_targets:
        target_id = str(target["actor_id"])
        if safe_only and conditions:
            target_conditions = engine._actor_view(
                instance, combat, target_id,
            ).get("conditions") or {}
            if conditions & set(target_conditions):
                continue
        payloads.append({"target_ids": [target_id]})
    return payloads


def option_probe_intents(
    engine: Any, instance: Any, combat: Mapping[str, Any], *,
    window_id: str, actor_id: str, option: Mapping[str, Any],
    targets: list[dict[str, Any]] | None = None,
    geometry: Mapping[str, Any] | None = None,
    safe_only: bool = False,
) -> Iterator[dict[str, Any]]:
    """Every payload shape an option accepts, without gameplay identifiers."""

    effect = option.get("effect")
    effect = effect if isinstance(effect, Mapping) else {}
    effect_kind = str(effect.get("kind") or "")
    option_id = str(option.get("id") or "")
    base: dict[str, Any] = {
        "type": "legendary_action",
        "window_id": window_id,
        "actor_id": actor_id,
        "option_id": option_id,
    }
    if targets is None:
        targets = probe_targets(engine, instance, combat, actor_id)
    if effect_kind == "attack":
        for target in targets:
            target_id = str(target["actor_id"])
            for attack_id in effect.get("attack_ids") or []:
                attack_id = str(attack_id)
                for payload in attack_displacement_payloads(
                    engine, instance, combat, actor_id, effect, attack_id,
                    target_id,
                ):
                    yield {
                        **base,
                        "attack_id": attack_id,
                        "target_id": target_id,
                        **payload,
                    }
        return
    if effect_kind == "save_action":
        for payload in save_action_payloads(targets):
            yield {**base, **payload}
        return
    if effect_kind == "spellcasting":
        profile = legendary_spellcasting_profile(engine, effect)
        if not profile.automated:
            return
        choices = spell_choice_payload(profile.spell_effect)
        if isinstance(effect.get("displacement"), Mapping):
            # 自施法 + 位移：没有敌对目标可锚，探针只给落点载荷。
            for payload in spellcasting_displacement_payloads(
                engine, instance, combat, actor_id, effect,
            ):
                yield {**base, **choices, **payload}
            return
        for payload in spellcasting_payloads(
            engine, instance, combat, actor_id, effect, profile, targets,
            geometry, safe_only=safe_only,
        ):
            yield {**base, **choices, **payload}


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
