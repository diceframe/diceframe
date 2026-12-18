"""Gaze of Two Minds: establish and maintain the sensory link.

The link lives as a condition on the caster whose meta names the linked
creature.  Both capability handlers share one emission shape; the spell
origin resolver in ``spell_origin`` reads the same condition for casting.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .effect_items import ORDER_GAZE_OF_TWO_MINDS, EffectSource, render_effect
from .primitives import (
    CombatIntentError,
    GAZE_OF_TWO_MINDS_CONDITION,
    GAZE_OF_TWO_MINDS_DURATION,
    save_action_target_ids,
)
from .spell_origin import link_state

if TYPE_CHECKING:
    from collections.abc import Callable

    from ..features.resolver import Dnd2024ClassFeatureResolver

GAZE_DEFAULT_TURNS = 2


class CombatGazeOfTwoMindsMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        features: Dnd2024ClassFeatureResolver
        _actor_view: Callable[[Any, dict[str, Any], str], dict[str, Any]]
        _distance: Callable[[dict[str, Any], str, str], int]
        _feature_character: Callable[[dict[str, Any]], dict[str, Any]]
        _capability_range: Callable[[dict[str, Any], Any], int]

    def _validate_gaze_of_two_minds(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], capability: Any,
    ) -> None:
        actor_id = str(actor["actor_id"])
        targets = save_action_target_ids(intent)
        if len(targets) != 1 or not targets[0].strip():
            raise CombatIntentError("a willing creature is required")
        target_id = targets[0]
        if target_id == actor_id:
            raise CombatIntentError("a willing creature is required")
        target = self._actor_view(instance, combat, target_id)
        if str(target.get("side") or "") != str(actor.get("side") or ""):
            raise CombatIntentError("a willing creature is required")
        if int(target.get("hp", 0) or 0) <= 0 or "dead" in (target.get("conditions") or {}):
            raise CombatIntentError("a willing creature is required")
        reach = self._capability_range(actor, capability)
        if self._distance(combat, actor_id, target_id) > reach:
            raise CombatIntentError(
                "Gaze of Two Minds requires touching the creature (within 5 feet)"
            )

    def _gaze_link_events(
        self, actor: dict[str, Any], capability: Any, linked_id: str,
    ) -> list[dict[str, Any]]:
        turns = int(self.features.feature_value(
            self._feature_character(actor), capability.feature_id,
            "gaze_duration_turns", GAZE_DEFAULT_TURNS,
        ) or GAZE_DEFAULT_TURNS)
        actor_id = str(actor["actor_id"])
        return render_effect(
            {
                "condition": {
                    "code": GAZE_OF_TWO_MINDS_CONDITION,
                    "meta": {"linked_actor_id": str(linked_id)},
                },
                "lifetime": {
                    "duration": GAZE_OF_TWO_MINDS_DURATION,
                    "rounds": turns,
                },
            },
            target_id=actor_id,
            source_actor_id=actor_id,
            source=EffectSource(
                feature_id=capability.feature_id,
                order=ORDER_GAZE_OF_TWO_MINDS,
            ),
        )

    def _gaze_of_two_minds_events(
        self, actor: dict[str, Any], capability: Any, intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        targets = save_action_target_ids(intent)
        if len(targets) != 1 or not targets[0].strip():
            raise CombatIntentError("a willing creature is required")
        return self._gaze_link_events(actor, capability, targets[0])

    def _gaze_of_two_minds_maintain_events(
        self, actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        link = link_state(actor)
        if link is None:
            raise CombatIntentError("Gaze of Two Minds is not active")
        return self._gaze_link_events(actor, capability, link["linked_actor_id"])
