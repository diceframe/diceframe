"""dnd2024 binding for the sandboxed mechanics hooks (L3c)."""

from __future__ import annotations

from typing import Any

from src.plugin_host.mechanics.effects import EffectMatrix, TargetResolver
from src.plugin_host.mechanics.events import EventMapper
from src.plugin_host.mechanics.transaction import EffectApplier, MechanicsActionAdmission


class Dnd2024MechanicsBinding:
    """Binds the neutral hooks to dnd2024's effect matrix and applier."""

    runtime_id = "core:dnd2024"

    def __init__(self, runtime: Any = None) -> None:
        self._runtime = runtime

    def matrix(self) -> EffectMatrix:
        from .mechanics_effects import DND2024_EFFECT_MATRIX

        return DND2024_EFFECT_MATRIX

    def effect_applier(self) -> EffectApplier:
        from .mechanics_applier import dnd2024_effect_applier

        return dnd2024_effect_applier(runtime=self._runtime)

    def target_resolver(
        self, instance: Any, *, actor_ref: str = "", viewer_is_gm: bool = False,
    ) -> TargetResolver:
        from .mechanics_applier import dnd2024_target_resolver

        return dnd2024_target_resolver(
            instance, actor_ref=actor_ref, viewer_is_gm=viewer_is_gm,
        )

    def admit_action(
        self, instance: Any, *, requester_id: str, requester_is_gm: bool,
    ) -> MechanicsActionAdmission:
        from .mechanics_applier import dnd2024_admit_action

        return dnd2024_admit_action(
            instance, requester_id=requester_id, requester_is_gm=requester_is_gm,
        )

    def combat_indices(self, instance: Any) -> tuple[int, int]:
        from .mechanics_applier import dnd2024_combat_indices

        return dnd2024_combat_indices(instance)

    def entity_resolver(
        self, instance: Any, *, actor_ref: str = "", viewer_is_gm: bool = False,
    ):
        from .mechanics_applier import dnd2024_entity_resolver

        return dnd2024_entity_resolver(
            instance, actor_ref=actor_ref, viewer_is_gm=viewer_is_gm,
        )

    def event_mapper(self) -> EventMapper:
        from .mechanics_events import map_dnd2024_batch

        return map_dnd2024_batch


__all__ = ["Dnd2024MechanicsBinding"]
