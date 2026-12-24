"""Deterministic automatic choice for an open legendary action window (LA-S1).

The window must never wedge an automatic turn: when any candidate option is
provably legal it is returned, otherwise the whole window is skipped.  Every
candidate is trial-validated through the authoritative validator before it is
returned, so automatic play cannot submit something a human could not.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .legendary_action_probe import attack_displacement_payloads
from .legendary_actions import (
    legendary_candidates,
    legendary_option_blocker,
    legendary_options,
    legendary_runtime_state,
)
from .primitives import CombatIntentError, actor_kind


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
        window_id=window_id,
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
                    for payload in attack_displacement_payloads(
                        engine, instance, combat, actor_id, effect,
                        attack_id, target_id,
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
