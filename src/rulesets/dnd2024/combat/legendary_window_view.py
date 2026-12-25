"""GM projection rows for the legendary action window (LA-S1).

Kept out of ``availability.py`` so that module only adds a single dispatch and
stays inside its size budget.  The row shape is the one frozen in the task spec
section 5.1; S2 attaches the same geometry/target metadata the save-action and
enemy-spellcasting rows already carry.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from .legendary_action_probe import legendary_option_legal, probe_targets
from .legendary_actions import (
    BLOCKED_NO_LEGAL_TARGET,
    legendary_candidates,
    legendary_option_blocker,
    legendary_options,
    legendary_runtime_state,
)
from .primitives import actor_kind


def legendary_window_rows(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    window: Mapping[str, Any], *, version: int,
) -> list[dict[str, Any]]:
    """Every candidate's options (including blocked ones) plus the skip row."""

    if str(window.get("phase") or "") != "choosing":
        return []
    window_id = str(window.get("window_id") or "")
    after_actor_id = str(window.get("after_actor_id") or "")
    acted = window.get("acted_actor_ids") or []
    candidates = legendary_candidates(
        engine, instance, combat, after_actor_id, window_id=window_id,
        exclude=acted,
    )
    enemies = combat.get("enemies") or {}
    rows: list[dict[str, Any]] = []
    for actor_id in candidates:
        kind, raw_id = actor_kind(actor_id)
        enemy = enemies.get(raw_id) if kind == "enemy" else None
        if not isinstance(enemy, Mapping):
            continue
        state = legendary_runtime_state(combat, actor_id, enemy)
        targets = [
            dict(target)
            for target in engine._hostile_targets(instance, combat, actor_id)
        ]
        probe_pool = probe_targets(engine, instance, combat, actor_id)
        for option in legendary_options(enemy):
            effect = option.get("effect")
            effect = effect if isinstance(effect, Mapping) else {}
            blocker = legendary_option_blocker(engine, option, state)
            if blocker == "" and not legendary_option_legal(
                engine, instance, combat,
                window_id=window_id, after_actor_id=after_actor_id,
                acted_actor_ids=acted, actor_id=actor_id,
                option=option, targets=probe_pool,
            ):
                blocker = BLOCKED_NO_LEGAL_TARGET
            row: dict[str, Any] = {
                "type": "legendary_action",
                "expected_version": int(version),
                "window_id": window_id,
                "actor_id": actor_id,
                "actor_name": str(enemy.get("name") or raw_id),
                "option_id": str(option.get("id") or ""),
                "label": str(option.get("name") or option.get("id") or ""),
                "cost": int(option.get("cost") or 0),
                "available": blocker == "",
                "blocked_reason": blocker,
                "uses_left": int(state["uses_left"]),
                "effect_kind": str(effect.get("kind") or "not_automated"),
                "targets": targets if str(effect.get("kind") or "") == "attack" else [],
            }
            if str(effect.get("kind") or "") == "attack":
                row["attack_ids"] = list(effect.get("attack_ids") or [])
                if isinstance(effect.get("displacement"), Mapping):
                    row["displacement"] = deepcopy(effect["displacement"])
            elif str(effect.get("kind") or "") == "spellcasting":
                row["spell"] = str(effect.get("spell") or "")
            rows.append(row)
    rows.append({
        "type": "legendary_action.skip",
        "expected_version": int(version),
        "window_id": window_id,
        # No printed name exists for the skip verb; clients render their own
        # localized label from this key instead of displaying an English one.
        "label_key": "combatLegendarySkip",
    })
    return rows
