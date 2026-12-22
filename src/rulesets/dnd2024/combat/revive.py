"""Spell branches for ``stabilize`` and ``revive`` (leaf module).

Both branches live here so ``spell_resolution`` keeps its size budget while the
emitted event shapes stay in one place.  ``stabilize`` attaches the 1d4-hour
wake-up roll at the moment the target becomes stable (same rule as the
Stabilize action); ``revive`` only emits ``dnd2024.character.revived`` -- the
reducer owns the resulting state.
"""

from __future__ import annotations

from typing import Any

from .effect_items import ORDER_PLAIN, EffectSource, render_effect
from .primitives import world_minutes
from .stable_wake import stable_wake


def stabilize_spell_events(
    instance: Any, target_id: str, actor_id: str, rng: Any,
) -> list[dict[str, Any]]:
    """Spare the Dying's落地：目标获得 ``stable``，并当场掷出 1d4 小时苏醒时刻。"""

    wake = stable_wake(world_minutes(instance), rng)
    events: list[dict[str, Any]] = []
    for rendered in render_effect(
        {"condition": {"code": "stable"},
         "lifetime": {"duration": "until_healed"}},
        target_id=target_id, source_actor_id=actor_id,
        source=EffectSource(order=ORDER_PLAIN),
    ):
        if (
            rendered.get("type") == "condition.applied"
            and rendered.get("condition") == "stable"
        ):
            rendered.update(wake)
        events.append(rendered)
    return events


def revive_spell_events(target_id: str) -> list[dict[str, Any]]:
    """复活不是治疗：不经过 healing 管线、不发 resource.changed。"""

    return [{
        "type": "dnd2024.character.revived",
        "actor_id": target_id, "hp": 1,
    }]


__all__ = ["revive_spell_events", "stabilize_spell_events"]
