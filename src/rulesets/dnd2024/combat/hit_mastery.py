"""Weapon-mastery hit helpers: mastery lookup and Graze miss damage."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable

from .reaction_spells import attack_is_ranged
from .weapon_masteries import WEAPON_MASTERY_EFFECTS, WEAPON_MASTERY_FEATURE_ID

if TYPE_CHECKING:
    from ..features.resolver import Dnd2024ClassFeatureResolver


class CombatHitMasteryMixin:
    """Mastery effect lookup and the Graze miss-damage event chain."""

    __slots__ = ()

    if TYPE_CHECKING:
        features: Dnd2024ClassFeatureResolver
        _feature_character: Callable[[dict[str, Any]], dict[str, Any]]
        _resist_damage: Callable[[dict[str, Any], int, str], tuple[int, str]]
        _concentration_events: Callable[
            [Any, dict[str, Any], dict[str, Any], int, Any], list[dict[str, Any]]
        ]
        _distance: Callable[[dict[str, Any], str, str], int]
        _last_hostile_defeated: Callable[[dict[str, Any], dict[str, Any], int], bool]
        _ability_rule_damage_events: Any

    def _weapon_mastery_effect(
        self, actor: dict[str, Any], weapon: dict[str, Any],
    ) -> dict[str, Any] | None:
        """The declared mastery effect this attack may use, or ``None``.

        Unlock is the ``weapon_mastery`` feature; enemies have stat-block
        attacks without a mastery slot and never qualify.  A catalog property
        that is registered as ``unimplemented`` fails closed.
        """

        if actor["kind"] not in {"player", "companion"}:
            return None
        mastery_id = str(weapon.get("mastery") or "")
        effect = WEAPON_MASTERY_EFFECTS.get(mastery_id)
        if not effect or effect.get("kind") == "unimplemented":
            return None
        if not self.features.has_feature(
            self._feature_character(actor), WEAPON_MASTERY_FEATURE_ID,
        ):
            return None
        return effect

    @staticmethod
    def _mastery_effect_entry(mastery: dict[str, Any], actor_id: str) -> dict[str, Any]:
        """One mastery effect as the commit step needs it.

        Conditions are the simple case; push and topple keep their own kind
        because they need positions or a saving throw, and both of those are
        only authoritative at commit time (a Shield can still cancel the hit).
        """

        kind = str(mastery.get("kind") or "")
        if kind == "push":
            return {
                "kind": "push",
                "feet": int(mastery.get("feet") or 0),
                "size_at_most": str(mastery.get("size_at_most") or ""),
                "source_actor_id": actor_id,
            }
        if kind == "save_condition":
            return {
                "kind": "save_condition",
                "ability": str(mastery.get("ability") or "con"),
                "condition": str(mastery["condition"]),
                "duration": str(mastery.get("duration") or "until_stand"),
                "source_actor_id": actor_id,
            }
        if kind == "granted_attack":
            # Cleave 不在命中时产生任何效果：它授予的是"下一击"的资格，
            # 由 attack 意图上的 `cleave_from` 声明、由校验回答。
            return {}
        return {
            "condition": str(mastery["condition"]),
            "duration": str(mastery["duration"]),
            "source_actor_id": actor_id,
        }

    def _miss_mastery_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], weapon: dict[str, Any], modifier: int,
        damage_type: str, rng: Any,
    ) -> list[dict[str, Any]]:
        """Graze: fixed damage on a miss, with no damage dice.

        ``rolls`` stays empty (SP2 ordering: no extra die slot), the ability
        modifier floors at zero, and the damage still passes resistance,
        concentration and the victory check.
        """

        effect = self._weapon_mastery_effect(actor, weapon)
        if not effect or effect.get("kind") != "miss_damage":
            return []
        amount = max(0, int(modifier))
        if amount <= 0:
            return []
        damage, resistance = self._resist_damage(target, amount, damage_type)
        event = {
            "type": "resource.changed", "resource": "hp",
            "target_id": str(target["actor_id"]),
            "delta": -damage, "amount": damage, "damage_type": damage_type,
            "critical": False, "rolls": [],
            "source_actor_id": str(actor["actor_id"]),
        }
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        events: list[dict[str, Any]] = [event]
        events.extend(self._concentration_events(instance, combat, target, damage, rng))
        if self._last_hostile_defeated(combat, target, damage):
            events.append({"type": "dnd2024.combat.ended", "reason": "victory"})
        events.extend(self._ability_rule_damage_events(
            instance, combat, events, rng,
            melee=not attack_is_ranged(
                weapon,
                self._distance(combat, str(actor["actor_id"]), str(target["actor_id"])),
            ),
        ))
        return events
