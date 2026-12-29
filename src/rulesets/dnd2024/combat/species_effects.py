"""Species trait active and triggered mechanics resolved by the combat engine.

The capability chain already knows how to price and declare a capability; this
mixin turns the declared species rule's effect payload into the shared event
vocabulary (a Temporary HP grant, a timed long effect, a footprint change) and
answers the board-space question for ``large_form``.  Breath weapon validation
and settlement reuse the spell area geometry in ``species_breath``.  It never
names a species or trait id: every fact comes from the active rule's
``effects`` entry.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import TYPE_CHECKING, Any, Iterable

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.primitives import proficiency_bonus
from src.engine.player_control import is_ai_controlled
from src.localization.messages import t
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.species_rules import (
    SPECIES_RETALIATE_RANGE_FT,
    SPECIES_TELEPORT_RANGE_FT,
    SpeciesTraitResolver,
)
from src.rulesets.dnd2024.features.resources import effective_character_size

from .attack_budget import spend_attack_budget, starts_new_attack_budget
from .check_modes import apply_damage_roll_penalty, damage_roll_penalty
from .clockwork_devices import (
    activate_events as _clockwork_activate_events,
    create_events as _clockwork_create_events,
    dismantle_events as _clockwork_dismantle_events,
    validate_activate as _clockwork_validate_activate,
    validate_create as _clockwork_validate_create,
    validate_dismantle as _clockwork_validate_dismantle,
)
from .environment import declared_surface
from .footprints import space_available, with_size_footprints
from .primitives import (
    CombatIntentError,
    NDM_DICE_RE,
    SPECIES_DAMAGE_REACTION_DECISION,
    SPECIES_REACTION_HANDLED_KEY,
    SPECIES_REACTION_RESOLVED_KEY,
    SPECIES_RETALIATION_KEY,
    actor_kind,
    canonical as _canonical,
    world_minutes,
)
from .spatial import (
    SpatialError,
    fits_board,
    footprint_for_size,
    intent_swarm_ids,
    is_grid,
    normalize_positions,
)
from .species_breath import (
    breath_area,
    breath_area_effect,
    breath_area_snapshot,
    breath_targets,
    validate_breath_area,
)
from .teleport import teleport_plan


def _breath_intent_field(intent: dict[str, Any], key: str, default: Any = None) -> Any:
    """Read one submitted capability field without duplicating key literals."""

    return intent.get(key, default)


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


def mark_species_reaction_handled(value: Any) -> None:
    """Mark the attack-hit damage chain as already offered the species reaction.

    The hit-reaction window is built before the damage is committed; the
    reducer opens no second species reaction for a damage event that already
    passed through that window.  Nested decision chains carry their own copy
    of the held damage event, so the marker is applied recursively.
    """

    if not isinstance(value, dict):
        return
    if value.get("type") == "resource.changed" and value.get("resource") == "hp":
        value[SPECIES_REACTION_HANDLED_KEY] = True
    for key in ("damage_event", "next_decision"):
        nested = value.get(key)
        if isinstance(nested, dict):
            mark_species_reaction_handled(nested)


def carry_species_retaliation(
    source: Mapping[str, Any], target: dict[str, Any],
) -> None:
    """Copy a deferred Storm retaliation onto the next decision in the chain."""

    payload = source.get(SPECIES_RETALIATION_KEY)
    if isinstance(payload, Mapping) and SPECIES_RETALIATION_KEY not in target:
        target[SPECIES_RETALIATION_KEY] = deepcopy(dict(payload))


class CombatSpeciesEffectsMixin:
    """Species active effect handlers; composed into ``Dnd2024CombatEngine``."""

    __slots__ = ()

    if TYPE_CHECKING:
        bundle: Any
        catalog: Any
        _effective_conditions: Any

        def _feature_character(self, actor: dict[str, Any]) -> dict[str, Any]: ...
        def _normalize_combat_state(self, state: dict[str, Any]) -> dict[str, Any]: ...
        def _reaction_eligible(
            self, combat: dict[str, Any], actor: dict[str, Any], *,
            opportunity: bool = False,
        ) -> bool: ...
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
        def _spend_action_resource(
            self, combat: dict[str, Any], cost: str = "action", verb: str = "",
        ) -> str: ...
        def _relentless_rage_marker(
            self, instance: Any, target: dict[str, Any],
        ) -> dict[str, Any] | None: ...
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
        _attack_cost_event: Any
        _saving_throw_check: Any
        _damage_instance_event: Any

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

    def _species_breath_weapon_profile(
        self, actor: dict[str, Any], capability: Any,
    ) -> dict[str, Any]:
        return SpeciesTraitResolver(self.bundle).breath_weapon_profile(
            self._feature_character(actor), capability.id,
        ) or {}

    def _validate_species_breath_weapon(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: Any, intent: dict[str, Any],
    ) -> str:
        """Reject a breath use missing a shape, placement or an attack.

        Targets are not a client list: like an area spell, the player chooses
        the shape and aim and the area geometry decides who is inside.
        """

        del instance
        profile = self._species_breath_weapon_profile(actor, capability)
        if not profile:
            return t("rulesets.dnd2024.combat.engine.breath_weapon_unavailable")
        shape = str(_breath_intent_field(intent, "shape", "") or "")
        declared = [str(item) for item in (profile.get("shapes") or [])]
        if not shape:
            return t("rulesets.dnd2024.combat.engine.breath_weapon_shape_required")
        effect = breath_area_effect(shape)
        if shape not in declared or effect is None:
            return t("rulesets.dnd2024.combat.engine.breath_weapon_shape_invalid")
        if (
            _breath_intent_field(intent, "target_id") is not None
            or _breath_intent_field(intent, "target_ids") is not None
        ):
            return t(
                "rulesets.dnd2024.combat.engine.breath_weapon_targets_not_taken"
            )
        actor_id = str(actor["actor_id"])
        placement_error = validate_breath_area(combat, actor_id, effect, intent)
        if placement_error:
            return placement_error
        economy = combat.get("economy") or {}
        chosen = self._spend_action_resource(combat, verb="attack")
        if starts_new_attack_budget(economy, chosen):
            if int(economy.get(chosen, 0) or 0) < 1:
                return t("rulesets.dnd2024.combat.engine.breath_weapon_attack_unavailable")
        elif spend_attack_budget(economy, pact_weapon=False) is None:
            return t("rulesets.dnd2024.combat.engine.breath_weapon_pact_only")
        return ""

    def _species_breath_weapon_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: Any, intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """One Attack-action replacement: DEX save vs 8+CON+PB, half on success.

        The attack budget is paid through the same ``attack.spent`` event the
        normal Attack action emits, so the action opens once and breath spends
        exactly one of its attacks.  Each target rolls its own save and damage
        instance; the shape and ancestry-bound type ride the events.
        """

        profile = self._species_breath_weapon_profile(actor, capability)
        shape = str(_breath_intent_field(intent, "shape", "") or "")
        effect = breath_area_effect(shape)
        if not profile or effect is None:
            raise CombatIntentError(
                t("rulesets.dnd2024.combat.engine.breath_weapon_unavailable")
            )
        actor_id = str(actor["actor_id"])
        try:
            area = breath_area(self, combat, effect, intent, actor_id)
            targets = breath_targets(self, instance, combat, area, actor_id)
        except SpatialError as exc:
            raise CombatIntentError(str(exc)) from None
        area_snapshot = breath_area_snapshot(area)
        con_modifier = ability_modifier(
            int((actor.get("abilities") or {}).get("con", 10) or 10)
        )
        dc = 8 + con_modifier + int(actor.get("proficiency_bonus", 0) or 0)
        dice = str(profile.get("dice") or "1d10")
        damage_type = str(profile.get("damage_type") or "")
        events: list[dict[str, Any]] = [
            self._attack_cost_event(combat, actor, attack_action=True),
        ]
        defeated: set[str] = set()
        breath_penalty = damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(
                instance, combat, self._actor_view(instance, combat, actor_id),
            ),
        )
        for target_id in targets:
            target = self._actor_view(instance, combat, target_id)
            check = self._saving_throw_check(
                instance, combat, target, target_id, "dex", dc, actor_id,
                events, rng,
            )
            check.update({
                "source_action": "breath_weapon",
                "feature_id": capability.feature_id,
                "rule_id": capability.id,
                "breath_weapon_shape": shape,
                "breath_weapon_area": deepcopy(area_snapshot),
                "breath_weapon_damage_type": damage_type,
                "breath_weapon_dice": dice,
                "breath_weapon_dc": dc,
            })
            events.append(check)
            damage_event, _amount = self._damage_instance_event(
                dice, damage_type, target, False, rng,
                half=bool(check.get("success")),
                penalty_terms=breath_penalty,
            )
            if damage_event is not None:
                amount = int(damage_event.get("amount", 0) or 0)
                relentless = self._relentless_rage_marker(instance, target)
                if relentless:
                    damage_event["relentless"] = relentless
                damage_event.update({
                    "source_actor_id": actor_id,
                    "feature_id": capability.feature_id,
                    "rule_id": capability.id,
                    "source_action": "breath_weapon",
                })
                events.append(damage_event)
                events.extend(self._concentration_events(
                    instance, combat, target, amount, rng,
                ))
                hp_before = int(target.get("hp", 0) or 0)
                if (
                    target.get("kind") == "enemy"
                    and hp_before > 0 and hp_before - amount <= 0
                ):
                    defeated.add(target_id.removeprefix("enemy:"))
                    events.extend(self._enemy_zero_hp_feature_events(
                        instance, combat, actor_id, target, amount,
                    ))
        living = {
            enemy_id for enemy_id, enemy in (combat.get("enemies") or {}).items()
            if int(enemy.get("hp", 0) or 0) > 0
        }
        if living and living.issubset(defeated):
            events.append({"type": "dnd2024.combat.ended", "reason": "victory"})
        return events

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
                    "speed_from": str(effect.get("speed_from") or "walk"),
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

    def _validate_species_tremorsense(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: Any,
    ) -> str:
        """Stonecunning's Tremorsense requires stone the GM has confirmed."""

        del instance, capability
        actor_id = str(actor.get("actor_id") or "")
        if declared_surface(combat, actor_id) != "stone":
            return t(
                "rulesets.dnd2024.combat.engine.stonecunning_requires_stone_surface"
            )
        return ""

    def _species_tremorsense_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        """Grant a timed, non-visual Tremorsense on the character's long effects.

        The surface itself is an external fact the GM declares (``surfaces``);
        the effect only carries the sense declaration.  Existing consumers that
        ask "does this creature see?" match negated-by codes, so a Tremorsense
        row never cancels Invisible's attack modifiers or the obscurement ladder.
        """

        del combat
        effect = self._species_rule_effect(actor, capability, "tremorsense")
        range_ft = effect.get("range_ft")
        if (
            isinstance(range_ft, bool)
            or not isinstance(range_ft, int)
            or range_ft <= 0
        ):
            range_ft = 60
        raw_minutes = effect.get("minutes")
        minutes = (
            raw_minutes
            if isinstance(raw_minutes, int)
            and not isinstance(raw_minutes, bool)
            and raw_minutes > 0
            else 10
        )
        return [{
            "type": "dnd2024.long_effect.applied",
            "actor_id": actor_id,
            "effect_id": capability.feature_id,
            "effect": {
                "feature_id": capability.feature_id,
                "expires_at": world_minutes(instance) + minutes,
                "detail": {
                    "senses": [{"code": "tremorsense", "range_ft": range_ft}],
                    "source_ref": capability.feature_id,
                    "rule_id": capability.id,
                },
            },
        }]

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
            rule_id = str(rule.get("rule_id") or "")
            name = (
                labels.get(rule_id)
                or labels.get(trait_id)
                or rule_id
                or trait_id
            )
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
                    if self._distance(combat, defender_id, attacker_id) > (
                        SPECIES_RETALIATE_RANGE_FT
                    ):
                        continue
                    choices.append({
                        "feature_id": source_ref,
                        "name": name,
                        "mode": "reaction_defense",
                        "effect_kind": "retaliate_damage",
                        "retaliate_dice": dice,
                        "retaliate_damage_type": damage_type,
                        "retaliate_range_ft": SPECIES_RETALIATE_RANGE_FT,
                        "resource_id": resource_id,
                        "resource_amount": 1,
                        "source_kind": "species",
                    })
        return choices

    def _species_retaliate_damage_events(
        self, instance: Any, combat: dict[str, Any], defender_id: str,
        attacker_id: str, choice: Mapping[str, Any], rng: Any, *,
        pay_costs: bool = True,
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
        raw, damage_penalty = apply_damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(
                instance, combat,
                self._actor_view(instance, combat, defender_id),
            ),
            max(0, sum(rolls)), rng,
        )
        amount, resistance = self._resist_damage(target, raw, damage_type)
        events: list[dict[str, Any]] = []
        if pay_costs:
            events.append({
                "type": "dnd2024.reaction.spent", "actor_id": defender_id,
                "reason": "reaction_feature",
            })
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
        if damage_penalty:
            event["damage_roll_penalty"] = damage_penalty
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

    def _species_retaliation_after_damage_events(
        self, instance: Any, combat: dict[str, Any], defender: dict[str, Any],
        total_damage: int, choice: Mapping[str, Any], rng: Any, *,
        pay_costs: bool = True,
    ) -> list[dict[str, Any]]:
        """Storm's Thunder after the triggering damage has been committed.

        A defender dropped to 0 HP by the triggering damage cannot spend the
        reaction, and a lethal retaliation never rescues them: the hit lands
        normally and no reaction, pool use or thunder damage is emitted.
        """

        defender_id = str(defender["actor_id"])
        attacker_id = str(choice.get("attacker_id") or "")
        if not attacker_id or attacker_id == defender_id:
            return []
        hp = int(defender.get("hp", 0) or 0)
        temp_hp = max(0, int(defender.get("temp_hp", 0) or 0))
        hp_loss = max(0, total_damage - min(temp_hp, total_damage))
        if hp - hp_loss <= 0:
            return []
        range_ft = int(choice.get("retaliate_range_ft") or SPECIES_RETALIATE_RANGE_FT)
        if self._distance(combat, defender_id, attacker_id) > range_ft:
            return []
        return self._species_retaliate_damage_events(
            instance, combat, defender_id, attacker_id, choice, rng,
            pay_costs=pay_costs,
        )

    def _species_retaliation_payload(
        self, decision: dict[str, Any], choice: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {
            "feature_id": str(choice.get("feature_id") or ""),
            "resource_id": str(choice.get("resource_id") or ""),
            "resource_amount": int(choice.get("resource_amount") or 1),
            "retaliate_dice": str(choice.get("retaliate_dice") or ""),
            "retaliate_damage_type": str(choice.get("retaliate_damage_type") or ""),
            "retaliate_range_ft": int(
                choice.get("retaliate_range_ft") or SPECIES_RETALIATE_RANGE_FT
            ),
            "defender_id": str(decision.get("actor_id") or ""),
            "attacker_id": str(decision.get("attacker_id") or ""),
        }

    def _deferred_species_retaliation_events(
        self, instance: Any, combat: dict[str, Any], defender: dict[str, Any],
        total_damage: int, payload: Any, rng: Any,
    ) -> list[dict[str, Any]]:
        if not isinstance(payload, Mapping):
            return []
        if str(payload.get("defender_id") or "") != str(defender.get("actor_id") or ""):
            return []
        return self._species_retaliation_after_damage_events(
            instance, combat, defender, total_damage, payload, rng,
        )

    def _retaliate_damage_events(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        choice: Mapping[str, Any], events: list[dict[str, Any]], rng: Any,
    ) -> list[dict[str, Any]]:
        """Retaliate Damage: the hit lands first, then the reaction hits back.

        When a later hit-trigger / damage-window decision still holds the same
        hit, the retaliation is deferred onto that chain instead of firing
        before the damage exists; every chain finisher runs it through the
        same after-damage tail once the hit has actually committed.
        """

        defender_id = str(decision["actor_id"])
        attacker_id = str(decision["attacker_id"])
        next_decision = decision.get("next_decision")
        if isinstance(next_decision, dict):
            forwarded = deepcopy(next_decision)
            forwarded[SPECIES_RETALIATION_KEY] = self._species_retaliation_payload(
                decision, choice,
            )
            events.append({
                "type": "dnd2024.decision.pending", **forwarded,
            })
            return events
        damage_event = deepcopy(decision["damage_event"])
        amount = int(damage_event["amount"])
        defender = self._actor_view(instance, combat, defender_id)
        events.extend(self._commit_hit_damage(
            instance, combat, damage_event, rng, attacker_id=attacker_id,
        ))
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
        retaliation_choice = {**choice, "attacker_id": attacker_id}
        events.extend(self._species_retaliation_after_damage_events(
            instance, combat, defender, total, retaliation_choice, rng,
        ))
        return events

    # ------------------------------------------------------------------
    # Unified on-damaged reaction decision (reducer-opened)
    # ------------------------------------------------------------------

    def _validate_species_damage_reaction(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        request: dict[str, Any],
    ) -> None:
        option = str(request.get("option") or "")
        if option not in {"use", "decline"}:
            raise CombatIntentError("this reaction option is invalid")
        if option != "use":
            return
        defender_id = str(decision["actor_id"])
        defender = self._actor_view(instance, combat, defender_id)
        if not self._reaction_eligible(combat, defender):
            raise CombatIntentError("the reaction is not available")
        choice = next(
            (
                row for row in decision.get("features") or []
                if isinstance(row, Mapping)
            ),
            None,
        )
        if choice is None:
            raise CombatIntentError("this species reaction has no declared choice")
        resource_id = str(choice.get("resource_id") or "")
        if resource_id:
            state = (
                ((self._feature_character(defender).get("resources") or {})
                 .get("species") or {}).get(resource_id)
            )
            if not isinstance(state, dict) or int(state.get("current", 0) or 0) < 1:
                raise CombatIntentError("not enough species reaction uses")
        if str(choice.get("effect_kind") or "") == "retaliate_damage":
            attacker_id = str(decision.get("attacker_id") or "")
            range_ft = int(
                choice.get("retaliate_range_ft") or SPECIES_RETALIATE_RANGE_FT
            )
            if (
                not attacker_id
                or self._distance(combat, defender_id, attacker_id) > range_ft
            ):
                raise CombatIntentError("the attacker is out of retaliation range")

    def _finish_species_damage_reaction(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        request: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        defender_id = str(decision["actor_id"])
        option = str(request.get("option") or "")
        damage_event = deepcopy(decision["damage_event"])
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared",
            "decision_id": decision["decision_id"],
            "option": option,
        }]
        if option != "use":
            damage_event[SPECIES_REACTION_RESOLVED_KEY] = True
            events.append(damage_event)
            return events
        choice = next(
            (
                row for row in decision.get("features") or []
                if isinstance(row, Mapping)
            ),
            {},
        )
        effect_kind = str(choice.get("effect_kind") or "")
        defender = self._actor_view(instance, combat, defender_id)
        feature_id = str(choice.get("feature_id") or "")
        if effect_kind == "damage_reduction":
            formula = str(choice.get("reduction_dice") or "")
            segments = NDM_DICE_RE.match(formula)
            if segments is None:
                raise CombatIntentError("reduction dice are not an NdM formula")
            count, size = int(segments.group(1)), int(segments.group(2))
            rolls = [int(rng.randint(1, size)) for _ in range(count)]
            ability = str(choice.get("reduction_ability") or "con")
            modifier = ability_modifier(
                int((defender.get("abilities") or {}).get(ability, 10) or 10)
            )
            original = int(damage_event.get("amount", 0) or 0)
            reduction = max(0, sum(rolls) + modifier)
            final = max(0, original - reduction)
            events.append({
                "type": "dnd2024.reaction.spent", "actor_id": defender_id,
                "reason": "reaction_feature",
            })
            resource_id = str(choice.get("resource_id") or "")
            if resource_id:
                events.append({
                    "type": "dnd2024.class_resource.spent", "actor_id": defender_id,
                    "resource_id": resource_id,
                    "amount": int(choice.get("resource_amount") or 1),
                })
            events.append({
                "type": "dnd2024.damage.reduced", "actor_id": defender_id,
                "feature_id": feature_id, "original_amount": original,
                "reduction": reduction, "final_amount": final,
                "dice": formula, "rolls": rolls, "ability": ability,
                "ability_modifier": modifier, "class_level_bonus": 0,
            })
            if final > 0:
                damage_event["amount"] = final
                damage_event["delta"] = -final
                damage_event[SPECIES_REACTION_RESOLVED_KEY] = True
                events.append(damage_event)
            return events
        if effect_kind == "retaliate_damage":
            original = int(damage_event.get("amount", 0) or 0)
            damage_event[SPECIES_REACTION_RESOLVED_KEY] = True
            events.append(damage_event)
            choice_with_attacker = {
                **choice,
                "attacker_id": str(decision.get("attacker_id") or ""),
            }
            events.extend(self._species_retaliation_after_damage_events(
                instance, combat, defender, original, choice_with_attacker, rng,
            ))
            return events
        raise CombatIntentError("this species reaction is not supported")

    def _automatic_species_damage_reaction(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        version: int,
    ) -> dict[str, Any] | None:
        del combat
        kind, raw_id = actor_kind(str(decision.get("actor_id") or ""))
        if kind == "player" and not is_ai_controlled(instance, raw_id):
            return None
        return {
            "intent_id": (
                f"auto:species-reaction:{version}:{decision.get('decision_id', '')}"
            ),
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
            "decision_id": str(decision.get("decision_id") or ""),
            "option": "decline",
        }


    # -- Clockwork devices (Rock Gnome, Gnomish Lineage) -------------------

    def _validate_species_clockwork_create(
        self, instance: Any, actor: dict[str, Any], capability: Any,
    ) -> str:
        return _clockwork_validate_create(self, instance, actor, capability)

    def _species_clockwork_create_events(
        self, instance: Any, actor: dict[str, Any], capability: Any, intent: Any,
    ) -> list[dict[str, Any]]:
        return _clockwork_create_events(self, instance, actor, capability, intent)

    def _validate_species_clockwork_activate(
        self, instance: Any, actor: dict[str, Any], capability: Any,
    ) -> str:
        return _clockwork_validate_activate(self, instance, actor, capability)

    def _species_clockwork_activate_events(
        self, instance: Any, actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        return _clockwork_activate_events(self, instance, actor, capability)

    def _validate_species_clockwork_dismantle(
        self, instance: Any, actor: dict[str, Any], capability: Any,
    ) -> str:
        return _clockwork_validate_dismantle(self, instance, actor, capability)

    def _species_clockwork_dismantle_events(
        self, instance: Any, actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        return _clockwork_dismantle_events(self, instance, actor, capability)
