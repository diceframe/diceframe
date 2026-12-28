"""Magic-weapon hit/crit riders (IT-20): settlement side.

The item data and pure readers live in ``items.weapon_riders``; this mixin
turns those rows into the same damage-instance / effect-item vocabulary the
rest of hit settlement already uses.  Hit riders ride the existing
``hit_riders`` channel so they are rolled as separate resisted instances,
doubled by critical hits, and halved by Uncanny Dodge like any other attack
rider.  Natural-20 riders are a separate channel because they fire once per
qualifying attack roll, not per critical flag.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from ..items.weapon_riders import (
    item_weapon_riders,
    rider_damage_type,
    rider_matches_target,
    rider_save_effect_item,
    rider_save_world_minutes,
)
from .check_modes import damage_penalty_terms
from .effect_items import (
    ORDER_WEAPON_RIDER,
    EffectSource,
    declared_condition_codes,
    render_effect,
)
from .primitives import attack_kind_matches, rider_attack_kind


class CombatWeaponRiderMixin:
    """Declarations and trailing events for item-carried weapon riders."""

    __slots__ = ()

    if TYPE_CHECKING:
        def _rider_damage_event(
            self, row: dict[str, Any], target: dict[str, Any],
            critical: bool, rng: Any,
            *, penalty_terms: Sequence[tuple[str, str]] = (),
        ) -> tuple[dict[str, Any] | None, int]: ...
        def _saving_throw_check(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            actor_id: str, ability: str, dc: int, source_actor_id: str,
            events: list[dict[str, Any]], rng: Any, *,
            against_spell: bool = False, forced_outcome: str = "",
            purpose: Any = "",
        ) -> dict[str, Any]: ...
        def _condition_immunity_blocker(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            condition_id: str,
        ) -> dict[str, str] | None: ...
        def _distance(
            self, combat: dict[str, Any], first: str, second: str,
        ) -> int: ...
        def _expires_after(
            self, combat: dict[str, Any], item: dict[str, Any],
            target_id: str, attacker_id: str,
        ) -> int | None: ...
        def _logical_minutes(self, instance: Any) -> int: ...

    def _weapon_rider_declarations(
        self, actor: dict[str, Any], weapon: dict[str, Any],
        target: dict[str, Any], check: dict[str, Any], *,
        damage_type: str, combat: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        """Item rider rows for this hit as (hit rows, crit rows, save rows).

        ``combat`` is required (keyword-only): the positional attack form
        (thrown at range vs in hand) is read from it.  A default of ``None``
        would let a new caller forget the argument and silently downgrade a
        ranged-weapon rider to the in-hand form; an explicit argument makes
        that omission a TypeError instead of a quiet rules error.
        """

        actor_id = str(actor.get("actor_id") or "")
        target_id = str(target.get("actor_id") or "")
        target_kind = str(target.get("creature_type") or "").lower()
        distance = (
            self._distance(combat, actor_id, target_id)
            if target_id else None
        )
        attack_kind = rider_attack_kind(weapon, distance)
        pact_weapon = bool(weapon.get("pact_weapon"))
        hit_rows: list[dict[str, Any]] = []
        crit_rows: list[dict[str, Any]] = []
        save_rows: list[dict[str, Any]] = []
        for item_ref, row in item_weapon_riders(actor.get("worn"), weapon):
            if row.get("charge_cost") is not None:
                # 耗充能行由命中触发窗口按玩家选择结算，被动通道绝不自动触发它；
                # 否则每一次命中都会白送附伤而不扣充能。
                continue
            if not rider_matches_target(row, target_kind):
                continue
            declared_kinds = row.get("attack_kinds")
            if isinstance(declared_kinds, list) and not attack_kind_matches(
                {str(value) for value in declared_kinds}, attack_kind,
                pact_weapon=pact_weapon,
            ):
                # 形态限定（如“远程攻击命中”）：与特性命中附伤同一判据，
                # 投掷武器在近战距离出手时是 `melee_weapon`，不触发。
                continue
            trigger = str(row.get("on") or "")
            dice = str(row.get("dice") or "")
            if not dice:
                continue
            resolved_type = rider_damage_type(row, damage_type)
            if trigger == "hit":
                hit_rows.append({
                    "feature_id": "weapon_rider",
                    "owner": item_ref,
                    "dice": dice,
                    "damage_type": resolved_type,
                    "once_per_turn": False,
                    "source_actor_id": actor_id,
                })
                save = row.get("save")
                if isinstance(save, Mapping):
                    carried: dict[str, Any] = {
                        "ability": str(save.get("ability") or ""),
                        "dc": int(save.get("dc") or 0),
                        "condition": str(save.get("condition") or ""),
                        "duration": str(save.get("duration") or ""),
                    }
                    if save.get("repeat_save"):
                        carried["repeat_save"] = str(save["repeat_save"])
                    save_rows.append({"owner": item_ref, "save": carried})
            elif trigger == "crit":
                # 原文是 "roll a 20 on the d20"：只看掷出的自然 20，不跟
                # crit_threshold / 麻痹自动重击走。
                if int(check.get("natural") or 0) != 20:
                    continue
                crit_rows.append({
                    "feature_id": "weapon_rider",
                    "owner": item_ref,
                    "dice": dice,
                    "damage_type": resolved_type,
                    "source_actor_id": actor_id,
                    "gain_temp_hp": row.get("gain_temp_hp") is True,
                })
        return hit_rows, crit_rows, save_rows

    def _weapon_rider_crit_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        *, multiplier: float = 1.0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Natural-20 riders as their own resisted damage instances."""

        rows = damage_event.get("weapon_crit_riders")
        if not isinstance(rows, list) or not rows:
            return [], 0
        events: list[dict[str, Any]] = []
        total = 0
        for row in rows:
            if not isinstance(row, Mapping) or not row.get("dice"):
                continue
            penalty_terms = damage_penalty_terms(
                damage_event.get("damage_roll_penalty")
            )
            event, damage = self._rider_damage_event(
                dict(row), target, False, rng, penalty_terms=penalty_terms,
            )
            if event is None:
                continue
            if multiplier != 1.0:
                scaled = int(int(event.get("amount", 0) or 0) * multiplier)
                event["amount"] = scaled
                event["delta"] = -scaled
                damage = scaled
            events.append(event)
            total += damage
            if row.get("gain_temp_hp") is True and damage > 0:
                events.append({
                    "type": "resource.changed", "resource": "temp_hp",
                    "target_id": str(attacker_id),
                    "delta": damage, "amount": damage, "rolls": [],
                    "source_actor_id": str(attacker_id),
                    "feature_id": "weapon_rider",
                    "owner_ref": str(row.get("owner") or ""),
                })
        return events, total

    def _weapon_rider_save_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        *, events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Saves attached to item hit riders, rendered as condition events."""

        rows = damage_event.get("weapon_rider_saves")
        if not isinstance(rows, list) or not rows:
            return []
        applied: list[dict[str, Any]] = []
        target_id = str(target["actor_id"])
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            save = row.get("save")
            if not isinstance(save, Mapping):
                continue
            effect = rider_save_effect_item(save)
            minutes = rider_save_world_minutes(save)
            extra: tuple[tuple[str, Any], ...] = ()
            if minutes > 0:
                # 1 小时是印出来的世界时钟期限：战斗回合不推进世界钟，到期由
                # 世界时钟清扫（与法术的 1 小时 buff 同一个 `expires_at_minute`）。
                extra = ((
                    "expires_at_minute",
                    self._logical_minutes(instance) + minutes,
                ),)
            check = self._saving_throw_check(
                instance, combat, target, target_id,
                str(save.get("ability") or ""), int(save.get("dc") or 0),
                attacker_id, [*events, *applied], rng,
                purpose=declared_condition_codes([effect]),
            )
            applied.append(check)
            if check.get("success"):
                continue
            code = str(save.get("condition") or "")
            blocker = self._condition_immunity_blocker(
                instance, combat, target, code,
            )
            if blocker is not None:
                # 豁免失败但目标免疫这个条件：不落 condition.applied，在豁免
                # 事件上记下被谁拦住（与其它条件施加通道同一形状）。
                scope = str(blocker.get("scope") or "")
                check["blocked_condition"] = code
                check[
                    "blocked_by_aura" if scope == "aura" else "blocked_by_feature"
                ] = {key: value for key, value in blocker.items() if key != "scope"}
                continue
            applied.extend(render_effect(
                effect,
                source=EffectSource(
                    source_rider="weapon_rider",
                    order=ORDER_WEAPON_RIDER,
                    feature_id=str(row.get("owner") or ""),
                    # 重复豁免的 DC 快照由 EffectSource 带给渲染器；没有
                    # repeat_save 的条目渲染器不写这个键，旧事件形状不变。
                    save_dc=int(save.get("dc") or 0) or None,
                    extra=extra,
                ),
                target_id=target_id,
                source_actor_id=attacker_id,
                expires_after=self._expires_after(
                    combat, effect, target_id, attacker_id,
                ),
            ))
        return applied
