"""Availability helpers extracted from ``availability.py`` (size ratchet)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from src.rulesets.dnd2024.items.composition import resolve_weapon_profile
from .check_modes import condition_flags
from .equipment_view import equipped_base_ref, weapon_identity
from .obscurement import LAND_AID_RANGE_FT
from .primitives import action_usage_available
from .spell_shapes import SPELL_MODE_SHAPES, shape_of
from .weapon_masteries import nick_active


def hide_conversion_entry(
    converted: dict[str, Any], gate: Mapping[str, Any], refusal: str,
) -> None:
    """S0-MM24: the ``hide`` row of a convert_action.

    Hide keeps its own preconditions (heavy obscuration / cover / enemy sight)
    and the declaration may add a light clause (Shadow Stealth); the row is
    available only when both hold, and the light refusal wins the reason text.
    """

    converted["available"] = bool(gate["allowed"]) and not refusal
    converted["unavailable_reason"] = refusal or str(gate["reason"])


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

    @staticmethod
    def _owns_zone_kind(
        combat: dict[str, Any], actor_id: str, kind: str,
    ) -> bool:
        """Whether this actor already has a zone of ``kind`` on the field.

        "Your zone", not "a zone": letting anyone's sanctuary satisfy the
        precondition is how a feature ends up moving someone else's Cube.
        """

        return any(
            isinstance(zone, dict)
            and str(zone.get("kind") or "") == kind
            and str(zone.get("owner_id") or "") == actor_id
            for zone in (combat.get("zones") or {}).values()
        )

    def _land_feature_actions(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Circle of the Land 的入口：只在真的能付得起时出现。

        引擎里有意图 ≠ 玩家能用。这里的判据与 validation 完全一致（特性、
        动作/附赠动作、Wild Shape 次数、自己回合），差别只是"能不能付"而不是
        "提交后会不会被拒"。
        """

        if str(actor.get("kind") or "") != "player":
            return []
        if condition_flags(
            self.catalog.conditions, actor.get("conditions") or {},
        )["incapacitated"]:
            # 失能者不能执行动作：校验层会拒绝，投影层就不该把入口摆出来。
            return []
        character = self._feature_character(actor)
        state = self.read_state(instance)
        combat_state = state.get("combat") or {}
        if str(combat_state.get("status") or "") != "active":
            return []
        economy = combat_state.get("economy") or {}
        version = int(state.get("version", 0) or 0)
        actions: list[dict[str, Any]] = []
        if (
            self.features.has_feature(character, "lands_aid")
            and int(economy.get("action", 0) or 0) > 0
        ):
            uses = self._class_resource_current(character, "wild_shape")
            if uses >= 1:
                actions.append({
                    "type": "land_aid", "label": "Land's Aid", "actor_id": actor_id,
                    "expected_version": version, "origin_limit_ft": LAND_AID_RANGE_FT,
                    "radius_ft": 10, "wild_shape_uses": uses,
                    "targets": self._all_targets(instance, combat),
                })
        # Nature's Sanctuary 不再有自己的意图：它是两条声明的 capability
        # （建立 / 移动），由上面的 class_capability 通用投影带出，这里的
        # 专用条目只会跟引擎里的分支各说一套。
        return actions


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


def companion_healing_options(
    actor: dict[str, Any], spells: Mapping[str, Any], effects: Mapping[str, Any],
    find_slot: Callable[[dict[str, Any], int], int | None],
) -> list[tuple[str, int]]:
    """companion 当前可用的确定性治疗法术（spell_ref, slot_level）。"""
    options: list[tuple[str, int]] = []
    for spell_ref in actor.get("spell_refs") or []:
        spell = spells.get(spell_ref)
        effect = effects.get(str(spell_ref).removeprefix("spell:"))
        if spell is None or effect is None or shape_of(effect) is not SPELL_MODE_SHAPES["healing"]:
            continue
        level = int(spell.get("level") or 0)
        if level == 0:
            # 这条阶梯一直只拿法术位治疗。`spell_slot_for` 把戏法记作 0 环，
            # 共用它之后不该顺带把治疗戏法也纳入自动施放。
            continue
        slot_level = find_slot(actor, level)
        if slot_level is not None:
            options.append((str(spell_ref), slot_level))
    return options
