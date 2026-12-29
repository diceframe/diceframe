"""Neutral bridge between mechanics hooks and a ruleset's effect vocabulary (L3c).

``MechanicsHookService`` validates the guest protocol; a runtime binding adds
the ruleset-owned effect matrix, target resolver and applier.  ``WebUI`` and
the transaction coordinator only talk to this protocol; each ruleset supplies
its own implementation (for dnd2024: ``Dnd2024MechanicsBinding``).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Protocol

from src.plugin_host.mechanics.effects import EffectMatrix, TargetResolver
from src.plugin_host.mechanics.events import EventMapper
from src.plugin_host.mechanics.transaction import EffectApplier, MechanicsActionAdmission


class MechanicsRuntimeBinding(Protocol):
    """Ruleset-owned mechanics specifics for one bound runtime id."""

    runtime_id: str

    def matrix(self) -> EffectMatrix: ...

    def effect_applier(self) -> EffectApplier: ...

    def target_resolver(
        self, instance: Any, *, actor_ref: str = "", viewer_is_gm: bool = False,
    ) -> TargetResolver: ...

    def admit_action(
        self, instance: Any, *, requester_id: str, requester_is_gm: bool,
    ) -> MechanicsActionAdmission: ...

    def combat_indices(self, instance: Any) -> tuple[int, int]: ...

    def entity_resolver(
        self, instance: Any, *, actor_ref: str = "", viewer_is_gm: bool = False,
    ) -> Callable[[str], Mapping[str, Any] | None]: ...

    def event_mapper(self) -> EventMapper: ...


__all__ = ["MechanicsRuntimeBinding"]
