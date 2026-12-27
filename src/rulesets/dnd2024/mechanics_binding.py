"""dnd2024 binding for the sandboxed mechanics hooks (L3c)."""

from __future__ import annotations

from typing import Any

from src.plugin_host.mechanics.effects import EffectMatrix, TargetResolver
from src.plugin_host.mechanics.transaction import EffectApplier


class Dnd2024MechanicsBinding:
    """Binds the neutral hooks to dnd2024's effect matrix and applier."""

    runtime_id = "core:dnd2024"

    def matrix(self) -> EffectMatrix:
        from .mechanics_effects import DND2024_EFFECT_MATRIX

        return DND2024_EFFECT_MATRIX

    def effect_applier(self) -> EffectApplier:
        from .mechanics_applier import dnd2024_effect_applier

        return dnd2024_effect_applier()

    def target_resolver(self, instance: Any) -> TargetResolver:
        from .mechanics_applier import dnd2024_target_resolver

        return dnd2024_target_resolver(instance)


__all__ = ["Dnd2024MechanicsBinding"]
