"""Species trait active / triggered mechanics resolved by the combat engine (S3a).

The capability chain already knows how to price and declare a capability; this
mixin turns the declared species rule's effect payload into the shared event
vocabulary (a Temporary HP grant, a timed long effect, a footprint change) and
answers the board-space question for ``large_form``.  It never names a species
or trait id: every fact comes from the active rule's ``effects`` entry.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Iterable, Mapping

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.primitives import proficiency_bonus
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.rulesets.dnd2024.features.resources import effective_character_size

from .footprints import space_available, with_size_footprints
from .primitives import CombatIntentError, actor_kind, canonical as _canonical, world_minutes
from .spatial import (
    SpatialError,
    footprint_for_size,
    intent_swarm_ids,
    is_grid,
    normalize_positions,
)


def party_size_overrides(
    instance: Any, actor_ids: Iterable[str], now_minutes: int,
) -> dict[str, str]:
    """Effective sizes for the player/companion actors among ``actor_ids``."""

    players = getattr(instance, "players", {}) or {}
    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, dict) else None
    companions = party.get("companions") if isinstance(party, dict) else None
    companions = companions if isinstance(companions, dict) else {}
    sizes: dict[str, str] = {}
    for actor_id in actor_ids:
        kind, raw_id = actor_kind(str(actor_id))
        if kind == "player":
            if raw_id not in players:
                continue
            try:
                canonical = _canonical(instance.get_character_sheet(raw_id))
            except CombatIntentError:
                continue
        elif kind == "companion":
            companion = companions.get(raw_id)
            if not isinstance(companion, dict) or not companion.get("active", True):
                continue
            canonical = companion.get("ruleset_character")
            if not isinstance(canonical, dict):
                continue
        else:
            continue
        sizes[str(actor_id)] = effective_character_size(canonical, now_minutes)
    return sizes


def apply_party_size_footprints(
    instance: Any, board: Mapping[str, Any],
    positions: dict[str, dict[str, Any]], intent: Mapping[str, Any],
) -> dict[str, dict[str, Any]]:
    """Resize grid positions for active party size effects before placement."""

    sizes = party_size_overrides(instance, list(positions), world_minutes(instance))
    if not sizes:
        return positions
    try:
        return normalize_positions(
            with_size_footprints(positions, sizes), board,
            share=intent_swarm_ids(intent),
        )
    except SpatialError as exc:
        raise CombatIntentError(str(exc)) from exc


class CombatSpeciesEffectsMixin:
    """Species active effect handlers; composed into ``Dnd2024CombatEngine``."""

    __slots__ = ()

    if TYPE_CHECKING:
        bundle: Any

        def _feature_character(self, actor: dict[str, Any]) -> dict[str, Any]: ...
        def _normalize_combat_state(self, state: dict[str, Any]) -> dict[str, Any]: ...

    def _normalize_projected_state(
        self, instance: Any, state: dict[str, Any],
    ) -> dict[str, Any]:
        normalized = self._normalize_combat_state(state)
        self._sync_effective_footprints(instance, normalized)
        return normalized

    def _species_rule_effect(
        self, actor: dict[str, Any], capability: Any, kind: str,
    ) -> dict[str, Any]:
        _rule, effect = SpeciesTraitResolver(self.bundle).active_rule_effect(
            self._feature_character(actor), capability.id, kind,
        )
        return effect

    def _species_temp_hp_events(
        self, actor: dict[str, Any], capability: Any, rng: Any,
    ) -> list[dict[str, Any]]:
        del rng
        effect = self._species_rule_effect(actor, capability, "temp_hp")
        amount = effect.get("amount")
        if amount == "proficiency_bonus":
            bonus = actor.get("proficiency_bonus")
            if isinstance(bonus, int) and not isinstance(bonus, bool) and bonus > 0:
                value = bonus
            else:
                character = self._feature_character(actor)
                value = proficiency_bonus(SpeciesTraitResolver.total_level(character))
        elif isinstance(amount, int) and not isinstance(amount, bool):
            value = amount
        else:
            value = 0
        amount = max(0, value)
        actor_id = str(actor["actor_id"])
        return [{
            "type": "resource.changed", "resource": "temp_hp",
            "target_id": actor_id, "source_actor_id": actor_id,
            "delta": amount, "amount": amount,
            "feature_id": capability.feature_id,
            "rule_id": capability.id,
        }]

    def _species_flight_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        del combat
        effect = self._species_rule_effect(actor, capability, "grant_flight")
        raw_minutes = effect.get("minutes")
        minutes = (
            raw_minutes
            if isinstance(raw_minutes, int) and not isinstance(raw_minutes, bool)
            and raw_minutes > 0
            else 10
        )
        ends_on = [
            str(reason) for reason in (effect.get("ends_on") or [])
            if isinstance(reason, str) and reason
        ]
        fly_speed = max(0, int(actor.get("speed", 0) or 0))
        return [{
            "type": "dnd2024.long_effect.applied",
            "actor_id": actor_id,
            "effect_id": capability.feature_id,
            "effect": {
                "feature_id": capability.feature_id,
                "expires_at": world_minutes(instance) + minutes,
                "detail": {
                    "fly_speed": fly_speed,
                    "ends_on": ends_on,
                    "source_ref": capability.feature_id,
                    "rule_id": capability.id,
                },
            },
        }]

    def _species_large_form_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        del combat
        effect = self._species_rule_effect(actor, capability, "large_form")
        raw_minutes = effect.get("minutes")
        minutes = (
            raw_minutes
            if isinstance(raw_minutes, int) and not isinstance(raw_minutes, bool)
            and raw_minutes > 0
            else 10
        )
        raw_bonus = effect.get("speed_bonus")
        speed_bonus = (
            raw_bonus
            if isinstance(raw_bonus, int) and not isinstance(raw_bonus, bool)
            and raw_bonus > 0
            else 0
        )
        check_advantage = [
            str(ability) for ability in (effect.get("check_advantage") or [])
            if isinstance(ability, str) and ability
        ]
        return [{
            "type": "dnd2024.long_effect.applied",
            "actor_id": actor_id,
            "effect_id": capability.feature_id,
            "effect": {
                "feature_id": capability.feature_id,
                "expires_at": world_minutes(instance) + minutes,
                "detail": {
                    "size": "large",
                    "speed_bonus": speed_bonus,
                    "check_advantage": check_advantage,
                    "source_ref": capability.feature_id,
                    "rule_id": capability.id,
                },
            },
        }]

    def _validate_species_large_form(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: Any,
    ) -> str:
        """Reject a Large form that cannot fit the board or its neighbours."""

        del instance, capability
        if not is_grid(combat):
            return ""
        actor_id = str(actor.get("actor_id") or "")
        positions = combat.get("spatial_position")
        if not isinstance(positions, dict):
            return ""
        position = positions.get(actor_id)
        if not isinstance(position, dict):
            return ""
        candidate = {**position, "footprint": footprint_for_size("large")}
        if not space_available(combat, actor_id, candidate):
            return "there is not enough room to become Large"
        return ""

    def _sync_effective_footprints(
        self, instance: Any, state: dict[str, Any],
    ) -> None:
        """Reconcile grid footprints with the actors' effective projected size.

        Large Form's footprint used to change only when its long effect event
        fired, while expiry is read lazily against the world clock.  This runs
        on projection/read and before resolving/applying a batch so the token
        never disagrees with the actor's projected size.
        """

        combat = state.get("combat")
        if not isinstance(combat, dict) or not is_grid(combat):
            return
        positions = combat.get("spatial_position")
        if not isinstance(positions, dict) or not positions:
            return
        sizes = party_size_overrides(
            instance, list(positions), world_minutes(instance),
        )
        for actor_id, size in sizes.items():
            position = positions.get(actor_id)
            if not isinstance(position, dict):
                continue
            candidate = {**position, "footprint": footprint_for_size(size)}
            if candidate == position:
                continue
            if space_available(combat, actor_id, candidate):
                positions[actor_id] = candidate
