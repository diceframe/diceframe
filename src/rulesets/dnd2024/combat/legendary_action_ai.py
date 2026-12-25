"""Deterministic automatic choice for an open legendary action window.

The window must never wedge an automatic turn: when any candidate option is
provably legal it is returned, otherwise the whole window is skipped.  Every
candidate is trial-validated through the authoritative validator before it is
returned, so automatic play cannot submit something a human could not.  The
payload shapes come from ``legendary_action_probe`` -- the same generator the
availability probe uses for attack / save_action / spellcasting options -- and
the area geometry is handed in by availability so this module never imports
``targeting``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .legendary_action_probe import option_probe_intents, probe_targets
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
    *, geometry: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return one legal ``legendary_action`` or ``legendary_action.skip``."""

    if str(window.get("phase") or "") != "choosing":
        return None
    window_id = str(window.get("window_id") or "")
    candidates = legendary_candidates(
        engine, instance, combat, str(window.get("after_actor_id") or ""),
        window_id=window_id, exclude=window.get("acted_actor_ids") or [],
    )
    enemies = combat.get("enemies") or {}
    counter = 0
    for actor_id in candidates:
        kind, raw_id = actor_kind(actor_id)
        enemy = enemies.get(raw_id) if kind == "enemy" else None
        if not isinstance(enemy, Mapping):
            continue
        state = legendary_runtime_state(combat, actor_id, enemy)
        targets = probe_targets(engine, instance, combat, actor_id)
        for option in legendary_options(enemy):
            if legendary_option_blocker(engine, option, state) != "":
                continue
            option_id = str(option.get("id") or "")
            for base in option_probe_intents(
                engine, instance, combat, window_id=window_id,
                actor_id=actor_id, option=option, targets=targets,
                geometry=geometry, safe_only=True,
            ):
                counter += 1
                intent: dict[str, Any] = {
                    "intent_id": (
                        f"auto:legendary:{version}:{window_id}:"
                        f"{actor_id}:{option_id}:{counter}"
                    ),
                    "expected_version": int(version),
                    "submitted_by": gm_uid,
                    **base,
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
