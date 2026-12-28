"""Availability helpers extracted from ``availability.py`` (size ratchet)."""

from __future__ import annotations

from typing import Any

from src.rulesets.dnd2024.items.composition import resolve_weapon_profile
from .equipment_view import equipped_base_ref, weapon_identity
from .primitives import action_usage_available
from .weapon_masteries import nick_active


class CombatAvailabilityHelpersMixin:
    def _light_extra_attack_rows(
        self, instance: Any, actor: dict[str, Any], combat: dict[str, Any],
        economy: dict[str, Any], version: int,
    ) -> list[dict[str, Any]]:
        """The Light property's extra attack, as its own player action.

        Two rows at most, because the cost depends on the weapon picked in the
        dock: weapons without Nick spend the Bonus Action, and a Nick weapon
        spends nothing but is once per turn.  Merging them into one row would
        make the tile lie about its cost for one of the two cases.
        """

        if actor["kind"] not in {"player", "companion"}:
            return []
        record = (combat.get("light_attacks") or {}).get(str(actor["actor_id"]))
        if not isinstance(record, dict):
            return []
        if (
            int(record.get("round", -1)) != int(combat.get("round", 0) or 0)
            or int(record.get("turn_index", -1))
            != int(combat.get("turn_index", 0) or 0)
        ):
            return []
        light_refs = [
            str(used) for used in record.get("weapon_refs") or []
            if bool((resolve_weapon_profile(
                self.bundle, self.catalog.weapons, str(used),
                equipped_base_ref(actor, str(used)),
            ) or {}).get("light"))
        ]
        if not light_refs:
            return []
        offhand = [
            w for w in self._available_attacks(actor)
            if w.get("light") and any(
                weapon_identity(actor, self.bundle, ref)
                != weapon_identity(actor, self.bundle, w.get("weapon_ref") or "")
                for ref in light_refs)
        ]
        if not offhand:
            return []
        character = self._feature_character(actor)
        free = [w for w in offhand if nick_active(self.features, character, w)]
        paid = [w for w in offhand if w not in free]
        targets = self._hostile_targets(instance, combat, str(actor["actor_id"]))
        rows: list[dict[str, Any]] = []
        for group, cost, available, reason in (
            (paid, "bonus_action", int(economy.get("bonus_action", 0) or 0) > 0,
             "Bonus Action is already spent"),
            (free, "", not bool(record.get("nick_used")),
             "Nick already gave its extra attack this turn"),
        ):
            if not group:
                continue
            rows.append({
                "type": "light_attack",
                "label": "Light extra attack",
                "actor_id": str(actor["actor_id"]),
                "expected_version": version,
                "weapons": group,
                "targets": targets,
                "cost": cost,
                "nick": cost == "",
                "available": available,
                "unavailable_reason": "" if available else reason,
            })
        return rows


def usable_enemy_attacks(actor: dict[str, Any]) -> list[dict[str, Any]]:
    """The actor's attack profiles whose usage ledger still allows them.

    GAP-104: a spent recharge / per-day attack must disappear from both the
    candidate list and the movement goal, or a ranged attacker keeps walking
    to a range only its exhausted attack could use.
    """

    attacks: list[dict[str, Any]] = []
    for attack in actor.get("attacks") or []:
        if not isinstance(attack, dict):
            continue
        if isinstance(attack.get("usage_limits"), dict) and not action_usage_available(
            actor, str(attack.get("id") or ""),
        ):
            continue
        attacks.append(attack)
    return attacks

