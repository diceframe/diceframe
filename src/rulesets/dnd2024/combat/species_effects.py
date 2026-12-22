"""Species trait active / triggered mechanics resolved by the combat engine (S3a).

The capability chain already knows how to price and declare a capability; this
mixin turns the declared species rule's effect payload into the shared event
vocabulary (a Temporary HP grant, a timed long effect, a footprint change) and
answers the board-space question for ``large_form``.  It never names a species
or trait id: every fact comes from the active rule's ``effects`` entry.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import TYPE_CHECKING, Any

from src.rulesets.dnd2024.character.species_rules import (
    SPECIES_TELEPORT_RANGE_FT,
    SpeciesTraitResolver,
)

from .primitives import CombatIntentError, NDM_DICE_RE, world_minutes
from .spatial import (
    SpatialError,
    fits_board,
    footprint_for_size,
    is_grid,
    occupied_cells,
    swarm_actor_ids,
)
from .teleport import teleport_plan


class CombatSpeciesEffectsMixin:
    """Species active effect handlers; composed into ``Dnd2024CombatEngine``."""

    __slots__ = ()

    if TYPE_CHECKING:
        bundle: Any

        def _feature_character(self, actor: dict[str, Any]) -> dict[str, Any]: ...
        def _actor_view(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> dict[str, Any]: ...
        def _distance(
            self, combat: dict[str, Any], first: str, second: str,
        ) -> int: ...
        def _resist_damage(
            self, target: dict[str, Any], amount: int, damage_type: str,
        ) -> tuple[int, str]: ...
        def _concentration_events(
            self, instance: Any, combat: dict[str, Any],
            target: dict[str, Any], damage: int, rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _enemy_zero_hp_feature_events(
            self, instance: Any, combat: dict[str, Any], source_actor_id: str,
            target: dict[str, Any], damage_taken: int,
        ) -> list[dict[str, Any]]: ...
        @staticmethod
        def _last_hostile_defeated(
            combat: dict[str, Any], target: dict[str, Any], damage: int,
        ) -> bool: ...
        def _commit_hit_damage(
            self, instance: Any, combat: dict[str, Any],
            damage_event: dict[str, Any], rng: Any, *, attacker_id: str = "",
        ) -> list[dict[str, Any]]: ...
        def _multiattack_mark_events(
            self, actor: dict[str, Any], target: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _hit_tail_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
            *, multiplier: float = 1.0,
        ) -> tuple[list[dict[str, Any]], int]: ...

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
            value = int(bonus) if isinstance(bonus, int) and not isinstance(bonus, bool) else 2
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
        board = combat.get("board")
        if not isinstance(board, dict) or not fits_board(board, candidate):
            return "there is not enough room to become Large"
        sharing = swarm_actor_ids(combat)
        if actor_id in sharing:
            return ""
        claimed: set[tuple[int, int]] = set()
        for other_id, other in positions.items():
            if str(other_id) == actor_id or not isinstance(other, dict):
                continue
            if str(other_id) in sharing:
                continue
            claimed.update(occupied_cells(other))
        if claimed & occupied_cells(candidate):
            return "there is not enough room to become Large"
        return ""

    def _species_teleport_plan(
        self, combat: dict[str, Any], actor: dict[str, Any], capability: Any,
        payload: Any,
    ) -> dict[str, Any]:
        """The landing plan shared by validation and settlement.

        The species ``teleport`` effect carries no parameters of its own; the
        reach is the declaration's ``origin_limit_ft`` (fixed 30 feet), and a
        species teleport never carries passengers.
        """

        range_ft = int(capability.origin_limit_ft or 0) or SPECIES_TELEPORT_RANGE_FT
        return teleport_plan(
            combat, actor, {}, payload,
            range_ft=range_ft,
            origin_space_id=str(actor["actor_id"]),
            view_of=lambda _target: {},
        )

    def _validate_species_teleport(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: Any, intent: dict[str, Any],
    ) -> str:
        del instance
        payload = intent
        try:
            self._species_teleport_plan(combat, actor, capability, payload)
        except SpatialError as exc:
            return str(exc)
        return ""

    def _species_teleport_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any, intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        del instance
        payload = intent
        try:
            plan = self._species_teleport_plan(combat, actor, capability, payload)
        except SpatialError as exc:
            raise CombatIntentError(str(exc)) from exc
        if plan["grid"]:
            return [{
                "type": "dnd2024.position.changed", "actor_id": actor_id,
                "target_cell": plan["caster_cell"], "forced": True,
            }]
        return [{
            "type": "dnd2024.position.changed", "actor_id": actor_id,
            "distance": int(plan["distance"]), "forced": True,
        }]

    def _species_reaction_choices(
        self, combat: dict[str, Any], character: dict[str, Any],
        defender: dict[str, Any], attacker: dict[str, Any] | None,
        damage_event: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Species ``on_damaged_reaction`` options offered by the shared pool.

        The pool is the authoritative state: a species option is only offered
        when its ``uses.resource_id`` pool still has a charge.  ``damage_event``
        is the incoming hit damage; a species reaction only exists when damage
        is actually being taken.
        """

        if attacker is None or damage_event is None:
            return []
        if int(damage_event.get("amount", 0) or 0) <= 0:
            return []
        resolver = SpeciesTraitResolver(self.bundle)
        labels = resolver.trait_labels(character)
        resources = character.get("resources")
        resources = resources if isinstance(resources, Mapping) else {}
        species_state = resources.get("species")
        species_state = species_state if isinstance(species_state, Mapping) else {}
        defender_id = str(defender["actor_id"])
        attacker_id = str(attacker["actor_id"])
        choices: list[dict[str, Any]] = []
        for rule in resolver.active_rules(character):
            if str(rule.get("trigger") or "") != "on_damaged_reaction":
                continue
            uses = rule.get("uses")
            resource_id = (
                str(uses.get("resource_id") or "") if isinstance(uses, Mapping) else ""
            )
            if not resource_id:
                continue
            pool = species_state.get(resource_id)
            if not isinstance(pool, Mapping) or int(pool.get("current", 0) or 0) < 1:
                continue
            source_ref = str(rule.get("source_ref") or "")
            trait_id = str(rule.get("trait_id") or "")
            name = labels.get(trait_id) or trait_id.replace("_", " ").title()
            for effect in rule.get("effects") or []:
                if not isinstance(effect, Mapping):
                    continue
                kind = str(effect.get("kind") or "")
                if kind == "damage_reduction_reaction":
                    dice = str(effect.get("dice") or "")
                    if not NDM_DICE_RE.match(dice):
                        continue
                    choices.append({
                        "feature_id": source_ref,
                        "name": name,
                        "mode": "reaction_defense",
                        "effect_kind": "damage_reduction",
                        "reduction_dice": dice,
                        "reduction_ability": str(effect.get("ability") or "con"),
                        "reduction_level_scale": 0,
                        "class_level": 0,
                        "redirect": {},
                        "resource_id": resource_id,
                        "resource_amount": 1,
                        "source_kind": "species",
                    })
                elif kind == "retaliate_damage":
                    dice = str(effect.get("dice") or "")
                    if not NDM_DICE_RE.match(dice):
                        continue
                    damage_type = str(effect.get("damage_type") or "")
                    if not damage_type:
                        continue
                    if self._distance(combat, defender_id, attacker_id) > 60:
                        continue
                    choices.append({
                        "feature_id": source_ref,
                        "name": name,
                        "mode": "reaction_defense",
                        "effect_kind": "retaliate_damage",
                        "retaliate_dice": dice,
                        "retaliate_damage_type": damage_type,
                        "retaliate_range_ft": 60,
                        "resource_id": resource_id,
                        "resource_amount": 1,
                        "source_kind": "species",
                    })
        return choices

    def _species_retaliate_damage_events(
        self, instance: Any, combat: dict[str, Any], defender_id: str,
        attacker_id: str, choice: Mapping[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Spend the reaction and shared pool, roll the retaliation dice."""

        formula = str(choice.get("retaliate_dice") or "")
        segments = NDM_DICE_RE.match(formula)
        if segments is None:  # pragma: no cover - guarded when the choice was built
            raise CombatIntentError("retaliation dice are not an NdM formula")
        count, size = int(segments.group(1)), int(segments.group(2))
        rolls = [int(rng.randint(1, size)) for _ in range(count)]
        damage_type = str(choice.get("retaliate_damage_type") or "thunder")
        target = self._actor_view(instance, combat, attacker_id)
        amount, resistance = self._resist_damage(target, sum(rolls), damage_type)
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.reaction.spent", "actor_id": defender_id,
            "reason": "reaction_feature",
        }]
        resource_id = str(choice.get("resource_id") or "")
        if resource_id:
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": defender_id,
                "resource_id": resource_id,
                "amount": int(choice.get("resource_amount") or 1),
            })
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": attacker_id,
            "delta": -amount, "amount": amount, "damage_type": damage_type,
            "rolls": rolls, "feature_id": str(choice.get("feature_id") or ""),
            "source_actor_id": defender_id,
        }
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        events.append(event)
        events.extend(self._concentration_events(instance, combat, target, amount, rng))
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, defender_id, target, amount,
        ))
        if self._last_hostile_defeated(combat, target, amount):
            events.append({"type": "dnd2024.combat.ended", "reason": "victory"})
        return events

    def _retaliate_damage_events(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        choice: Mapping[str, Any], events: list[dict[str, Any]], rng: Any,
    ) -> list[dict[str, Any]]:
        """Retaliate Damage: the hit lands first, then the reaction hits back."""

        defender_id = str(decision["actor_id"])
        attacker_id = str(decision["attacker_id"])
        next_decision = decision.get("next_decision")
        if isinstance(next_decision, dict):
            events.extend(self._species_retaliate_damage_events(
                instance, combat, defender_id, attacker_id, choice, rng,
            ))
            events.append({
                "type": "dnd2024.decision.pending", **deepcopy(next_decision),
            })
            return events
        damage_event = deepcopy(decision["damage_event"])
        amount = int(damage_event["amount"])
        events.extend(self._commit_hit_damage(
            instance, combat, damage_event, rng, attacker_id=attacker_id,
        ))
        defender = self._actor_view(instance, combat, defender_id)
        events.extend(self._multiattack_mark_events(
            self._actor_view(instance, combat, attacker_id), defender,
        ))
        tail_events, tail_damage = self._hit_tail_events(
            instance, combat, attacker_id, defender, damage_event, rng,
        )
        events.extend(tail_events)
        total = amount + tail_damage
        events.extend(self._concentration_events(instance, combat, defender, total, rng))
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, attacker_id, defender, total,
        ))
        hp = int(defender.get("hp", 0) or 0)
        temp_hp = max(0, int(defender.get("temp_hp", 0) or 0))
        hp_loss = max(0, total - min(temp_hp, total))
        if hp - hp_loss <= 0:
            # 倒下的人不能再花反应：原始伤害照常落地，反击不发生。
            return events
        events.extend(self._species_retaliate_damage_events(
            instance, combat, defender_id, attacker_id, choice, rng,
        ))
        return events
