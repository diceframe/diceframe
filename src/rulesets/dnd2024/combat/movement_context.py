"""Per-actor facts for sharing space and hiding behind creatures.

``movement_space`` is a leaf module and cannot read character sheets; the
engine projects the few facts a movement or Hide check needs once per request:
side, size, whether the actor has the Incapacitated family, and the species
declarations for passing through larger creatures and for hiding behind them.
Keeping the projection here keeps ``view.py`` within its size budget and gives
the gate, the price, the reachable projection and Hide one source for the
same actor facts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..character.species_rules import SpeciesTraitResolver
from .check_modes import condition_flags
from .primitives import CombatIntentError, actor_kind


class CombatMovementContextMixin:
    """Resolves creature-space facts for positioned actors on demand."""

    __slots__ = ()

    if TYPE_CHECKING:
        bundle: Any
        catalog: Any

        def _build_base_actor_view(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> tuple[dict[str, Any], dict[str, Any] | None]: ...

    def _movement_space(
        self, instance: Any, combat: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        """Space facts for every actor that has a grid position.

        An actor whose view cannot be built is omitted rather than guessed:
        the movement rules treat a missing fact as blocking and difficult.
        """

        positions = combat.get("spatial_position")
        if not isinstance(positions, dict):
            return {}
        facts: dict[str, dict[str, Any]] = {}
        resolver = SpeciesTraitResolver(self.bundle)
        for actor_id in positions:
            key = str(actor_id)
            fact = self._actor_space_fact(instance, combat, key, resolver)
            if fact is not None:
                facts[key] = fact
        return facts

    def _actor_space_fact(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        resolver: SpeciesTraitResolver,
    ) -> dict[str, Any] | None:
        character: dict[str, Any] | None = None
        kind, raw_id = actor_kind(actor_id)
        zero_hp = False
        if kind == "enemy":
            enemies = combat.get("enemies") or {}
            enemy = enemies.get(raw_id) if isinstance(enemies, dict) else None
            if not isinstance(enemy, dict):
                return None
            form = enemy.get("form")
            form = form if isinstance(form, dict) else {}
            side = "enemy"
            size = str(form.get("size") or enemy.get("size") or "")
            conditions = enemy.get("conditions")
            zero_hp = int(enemy.get("hp", 0) or 0) <= 0
        else:
            try:
                view, character = self._build_base_actor_view(
                    instance, combat, actor_id,
                )
            except CombatIntentError:
                return None
            side = str(view.get("side") or "")
            size = str(view.get("size") or "")
            conditions = view.get("conditions")
        conditions = conditions if isinstance(conditions, dict) else {}
        flags = condition_flags(self.catalog.conditions, conditions)
        pass_larger = False
        creature_obscurement = False
        if isinstance(character, dict) and character:
            pass_larger = bool(resolver.creature_space_passage_source(character))
            creature_obscurement = bool(
                resolver.creature_obscurement_source(character)
            )
        return {
            "side": side,
            "size": size,
            "incapacitated": bool(flags.get("incapacitated")),
            "dead": zero_hp or "dead" in conditions or "defeated" in conditions,
            "invisible": "invisible" in conditions,
            "pass_larger": pass_larger,
            "creature_obscurement": creature_obscurement,
        }
