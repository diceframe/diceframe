"""Hit settlement: what lands after an attack roll, and what it costs the target."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any
from copy import deepcopy
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.features.resolver import ENEMY_REDUCED_TO_ZERO_HP
from src.rulesets.dnd2024.features.resources import (
    USAGE_SCOPE_LONG_REST,
    feature_usage_count,
)
from .equipment_view import worn_damage_bonus
from .effect_items import (
    ORDER_APPLICATION,
    ORDER_HURL_THROUGH_HELL,
    ORDER_RIDER,
    EffectSource,
    declared_condition_codes,
    duration_of,
    gate_of,
    normalize_effect_item,
    normalize_mastery_row,
    normalize_rider_items,
    render_effect,
    render_effect_items,
)
from .action_adapter import (
    attack_damage_node,
    damage_dice_count,
    dice_count,
    double_dice_counts,
    formula_node_from_dice_formula,
    reduce_dice_count,
    roll_damage_node,
    roll_damage_node_with_trace,
    spell_formula_node,
)
from .reaction_spells import attack_is_ranged
from .primitives import (
    SAVAGE_ATTACKER_DECISION,
    SPECIES_REACTION_HANDLED_KEY,
    SPECIES_RETALIATION_KEY,
    CombatIntentError,
    actor_kind as _actor_kind,
    attack_damage_parts,
    attack_kind_matches,
    attack_riders,
    rider_attack_kind,
    rider_condition,
    size_at_most,
    two_handed_weapon_refs,
)
from .check_modes import (
    HUNTERS_MARK_REF, apply_damage_roll_penalty, damage_penalty_terms,
    damage_roll_penalty, marked_target_id, owned_mark, roll_damage_roll_penalty,
)
from .hit_mastery import CombatHitMasteryMixin
from .weapon_riders import CombatWeaponRiderMixin
from ..items.weapon_riders import weapon_states_consumed
from src.rulesets.dnd2024.features.attack_declarations import (
    HELD_HIT_KEY,
    HURL,
    committed_hit_events,
    held_hit_declarations,
)

if TYPE_CHECKING:
    from ..features.resolver import Dnd2024ClassFeatureResolver
    from .catalog import Dnd2024CombatCatalog


class CombatHitResolutionMixin(CombatHitMasteryMixin, CombatWeaponRiderMixin):
    """Turn a committed hit into damage, riders, and the target's response."""

    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by the combat engine and its other mixins; no runtime state.
        @staticmethod
        def attack_ability(actor: dict[str, Any], weapon: dict[str, Any]) -> str: ...
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _all_targets(self, instance: Any, combat: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _attack_state_riders(
            self, character: Any, weapon: dict[str, Any], combat: dict[str, Any],
            actor_id: str, *, damage_type: str = "",
            conditions: dict[str, Any] | None = None,
            check: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]: ...
        def _brutal_effect_declarations(
            self, actor: dict[str, Any], intent: dict[str, Any], check: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _colossus_slayer_dice(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            target: dict[str, Any],
        ) -> str | None: ...
        def _concentration_events(
            self, instance: Any, combat: dict[str, Any],
            target: dict[str, Any], damage: int, rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _concentration_with_dool(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            damage: int, rng: Any, settlement: dict[str, Any] | None = None,
        ) -> list[dict[str, Any]]: ...
        def _critical_hit_move_events(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> list[dict[str, Any]]: ...
        def _damage_window_offer(
            self, instance: Any, combat: dict[str, Any], attacker: dict[str, Any],
            defender: dict[str, Any], damage_event: dict[str, Any],
            intent: dict[str, Any], *, exclude_bards: tuple[str, ...] = (),
            next_decision: dict[str, Any] | None = None,
            attack_melee: bool | None = None,
        ) -> dict[str, Any] | None: ...
        _ability_damage_events: Any
        _ability_on_hit_events: Any
        _ability_rule_context: Any
        _ability_rule_damage_events: Any
        _ability_rule_damage_with_victory: Any
        _ability_victory_events: Any
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        @staticmethod
        def _feature_used_this_turn(
            combat: dict[str, Any], actor_id: str, feature_id: str,
        ) -> bool: ...
        def _fiendish_resilience_type(self, target: dict[str, Any]) -> str: ...
        def _hit_condition_declarations(
            self, instance: Any, actor: dict[str, Any], weapon: dict[str, Any],
            intent: dict[str, Any], combat: dict[str, Any], granted_by: str = "",
        ) -> list[dict[str, Any]]: ...
        def _hit_condition_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _committed_punch_and_grab_events(
            self, instance: Any, combat: dict[str, Any], attacker_id: str,
            target: dict[str, Any], damage_event: dict[str, Any],
            total_damage: int, rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _multiattack_mark_events(
            self, actor: dict[str, Any], target: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _hit_reaction_offer(
            self, instance: Any, combat: dict[str, Any], attacker: dict[str, Any],
            defender: dict[str, Any], check: dict[str, Any], damage_event: dict[str, Any],
            intent: dict[str, Any], next_decision: dict[str, Any] | None = None,
            ranged: bool = False,
        ) -> dict[str, Any] | None: ...
        def _hit_trigger_offer(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            weapon: dict[str, Any], target_id: str,
            damage_event: dict[str, Any], intent: dict[str, Any],
        ) -> dict[str, Any] | None: ...
        def _deferred_species_retaliation_events(
            self, instance: Any, combat: dict[str, Any], defender: dict[str, Any],
            total_damage: int, payload: Any, rng: Any,
        ) -> list[dict[str, Any]]: ...
        @staticmethod
        def _last_hostile_defeated(
            combat: dict[str, Any], target: dict[str, Any], damage: int,
        ) -> bool: ...
        def _mark_damage_die(self, actor: dict[str, Any], effect: dict[str, Any]) -> int: ...
        def _natures_ward_source(self, target: dict[str, Any], damage_type: str) -> str: ...
        @staticmethod
        def _position(combat: dict[str, Any], actor_id: str) -> int: ...
        def _relentless_rage_marker(
            self, instance: Any, target: dict[str, Any],
        ) -> dict[str, Any] | None: ...
        def _saving_throw_check(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            actor_id: str, ability: str, dc: int, source_actor_id: str,
            events: list[dict[str, Any]], rng: Any, *, against_spell: bool = False,
            forced_outcome: str = "", purpose: Any = "",
        ) -> dict[str, Any]: ...
        def _sneak_attack_dice(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            target: dict[str, Any], weapon: dict[str, Any], check_mode: dict[str, Any],
        ) -> str | None: ...
        def _hit_settlement_tail(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            target: dict[str, Any], weapon: dict[str, Any], check: dict[str, Any],
            intent: dict[str, Any], rng: Any, damage_event: dict[str, Any],
            damage: int, tail: dict[str, Any], *,
            rule_ctx: Any = None, attack_melee: bool | None = None,
        ) -> list[dict[str, Any]]: ...
        catalog: Dnd2024CombatCatalog
        features: Dnd2024ClassFeatureResolver
        bundle: Any

    def _species_resistance_source(
        self, target: dict[str, Any], damage_type: str,
    ) -> str:
        """Static species resistance (S2) for ``damage_type``, or ``""``."""

        if target.get("kind") not in {"player", "companion"}:
            return ""
        return SpeciesTraitResolver(self.bundle).resistance_source(
            self._feature_character(target), damage_type,
        )

    def _resist_damage(
        self, target: dict[str, Any], amount: int, damage_type: str,
    ) -> tuple[int, str]:
        """Halve ``amount`` once when the target resists ``damage_type``.

        Resistance sources are server-authoritative in two places: the combat
        catalog's condition registry (static declarations such as rage and
        stoneskin) and each condition's metadata (written by choice-driven
        spells). A single set-membership test guarantees that multiple
        simultaneous sources never stack; the returned condition id names the
        source for the event, or ``""`` when nothing applies.

        Fiendish Resilience is the third source and the only one stored on the
        character rather than in a condition: the chosen type lives in
        ``features.fiendish_resilience.damage_type`` because it outlives the
        combat and is re-chosen at rest.  It is consulted only after every
        condition source declined, so it can never stack a second halving.
        """

        if amount <= 0 or not damage_type:
            return amount, ""
        # S0-MM1：怪物 stat block 自带的三档防御先于一切条件来源结算。校验层
        # 已保证同一类型不会同时出现在三组里，所以这里按"免疫 → 易伤 → 抗性"
        # 取一条就返回，仍然只有一次结算。
        if damage_type in (target.get("immune_damage_types") or ()):
            return 0, "statblock:immune"
        # IT-2：穿戴效果也在这一处结算。物品免疫必须排在易伤之前——反过来的话
        # 一条易伤声明就能抵掉免疫，那是印刷版没有的规则。
        worn = target.get("worn")
        worn = worn if isinstance(worn, dict) else {}
        worn_immunity = (worn.get("immunity") or {}).get(damage_type)
        if worn_immunity:
            return 0, f"item_immunity:{worn_immunity}"
        if damage_type in (target.get("vulnerable_damage_types") or ()):
            return amount * 2, "statblock:vulnerable"
        if damage_type in (target.get("resist_damage_types") or ()):
            return max(0, amount // 2), "statblock:resist"
        excepted = target.get("resist_all_except") or ()
        if excepted and damage_type not in excepted:
            return max(0, amount // 2), "statblock:resist"
        # 物品抗性与 statblock 三档同层（都是目标自身携带的静态事实），所以排在
        # 临时 condition 之前；数值上仍然只减半一次。
        worn_resistance = (worn.get("resistance") or {}).get(damage_type)
        if worn_resistance:
            return max(0, amount // 2), f"item_resistance:{worn_resistance}"
        # S2：物种静态抗性（龙裔祖先、矮人毒素）与物品抗性同层，排在临时
        # condition 之前；仍然只在这一个 return 里减半，多个来源不会叠两次。
        species_resistance = self._species_resistance_source(target, damage_type)
        if species_resistance:
            return max(0, amount // 2), species_resistance
        for condition_id, meta in (target.get("conditions") or {}).items():
            types = set((self.catalog.conditions.get(condition_id) or {}).get(
                "resist_damage_types"
            ) or [])
            if isinstance(meta, dict):
                types.update(
                    str(kind) for kind in meta.get("resist_damage_types") or []
                    if isinstance(kind, str) and kind
                )
                # 排除式声明（Superior Defense 的"除 Force 外全部"）。它和枚举
                # 写法互斥地放在同一处求值，仍然只有一次 return，所以多个来源
                # 不会把伤害连除两次。
                excepted = meta.get("resist_all_except")
                if isinstance(excepted, list) and damage_type not in excepted:
                    return amount // 2, condition_id
            if damage_type in types:
                return amount // 2, condition_id
        if self._fiendish_resilience_type(target) == damage_type:
            return amount // 2, "fiendish_resilience"
        ward = self._natures_ward_source(target, damage_type)
        if ward:
            return amount // 2, ward
        return amount, ""

    def _hit_settlement_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], weapon: dict[str, Any], check: dict[str, Any],
        intent: dict[str, Any], rng: Any, *, ability: str, modifier: int,
        damage_formula: str, damage_type: str, crit_on_hit: bool = False,
        exclude_bards: tuple[str, ...] = (), spent_reactions: tuple[str, ...] = (),
        granted_by: str = "",
        horde_breaker: bool = False,
        die_floor: int = 0,
        punch_and_grab: dict[str, Any] | None = None,
        rule_ctx: Any = None,
        attack_melee: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Damage construction and commit for an already-hit attack.

        Shared by the straight-through path and by check-window finishers.
        Only damage dice are rolled here; window dice are rolled at resolve
        time.  The straight-through sequence is byte-identical to the pre-slice
        engine because the same construction, offers, and commits run in the
        same order.
        """

        actor_id = str(actor["actor_id"])
        target_id = str(target["actor_id"])
        melee = bool(
            attack_melee if attack_melee is not None
            else not attack_is_ranged(
                weapon, self._distance(combat, actor_id, target_id),
            )
        )
        critical = bool(check.get("critical"))
        if crit_on_hit and not critical:
            critical = True
        if intent.get("unarmed_damage_type") and bool(weapon.get("unarmed")):
            # Empowered Strikes：徒手打击把伤害类型换成声明里的选项之一。
            # 合法值由 validation 在意图阶段限定，这里不做第二套白名单。
            damage_type = str(intent["unarmed_damage_type"])
        check_mode = {
            "mode": str(check.get("advantage_mode") or ""),
            "sources": list(check.get("advantage_sources") or []),
        }
        # 伤害骰经通用公式 AST 求值（Issue 212）：主骰 → 附加骰（魔化、
        # 偷袭，按调用方顺序）→ 属性修正；重击翻倍仍由本层在 AST 上显式表达。
        extra_dice: list[str] = []
        if "hexed" in target["conditions"] and target["conditions"]["hexed"].get(
            "source_actor_id"
        ) == actor_id:
            extra_dice.append("1d6")
        sneak_dice = self._sneak_attack_dice(
            instance, combat, actor, target, weapon, check_mode,
        )
        # 偷袭是否成立必须在扣骰之前记下：诡诈打击能把骰池花到 0 颗，那时
        # ``sneak_dice`` 变成 None，可这一回合的偷袭确实用过了。
        sneak_qualified = sneak_dice is not None
        # 命中条件提前到掷伤害之前算：诡诈打击的代价是"投掷伤害前扣骰"，
        # 而伤害在下面几行就掷了。这一步只读内容与 used_this_turn，不掷骰。
        conditions = self._hit_condition_declarations(
            instance, actor, weapon, intent, combat, granted_by,
        )
        cunning_skip = ""
        if conditions:
            spent = sum(
                int(effect.get("dice_cost") or 0)
                for row in conditions
                if isinstance(row, dict) and row.get("kind") == "cunning_strike"
                for effect in (row.get("effects") or [])
                if isinstance(effect, dict)
            )
            if spent:
                pool = dice_count(sneak_dice) if sneak_dice else 0
                if pool <= 0:
                    # 偷袭不成立（无优势无盟友 / 有劣势 / 武器非灵巧）：
                    # 盲声明落空不该白扣骰，也不该发半个效果。
                    cunning_skip = "no_sneak_attack"
                elif spent > pool:
                    cunning_skip = "budget"
                else:
                    sneak_dice = reduce_dice_count(sneak_dice, spent)
                if cunning_skip:
                    conditions = [
                        row for row in conditions
                        if not (isinstance(row, dict) and row.get("kind") == "cunning_strike")
                    ]
        if sneak_dice:
            extra_dice.append(sneak_dice)
        slayer_dice = self._colossus_slayer_dice(instance, combat, actor, target)
        if slayer_dice:
            extra_dice.append(slayer_dice)
        # 穿戴物品的伤害加值（IT-1）走常量通道：重击只翻骰，不翻常量。
        worn_bonus = worn_damage_bonus(actor, weapon)
        if worn_bonus:
            extra_dice.append(str(worn_bonus))
        # 主骰与附加骰分开掷：Savage Attacker 只重掷武器自己的骰，若整棵
        # AST 一起掷，重掷会把偷袭 / 印记一起换掉。RNG 顺序与 AST 顺序一致
        # （主骰 → 各附加骰），所以点数序列与合并掷法逐项相同。
        weapon_node = formula_node_from_dice_formula(damage_formula)
        if critical:
            weapon_node = double_dice_counts(weapon_node)
        weapon_dice = damage_dice_count(damage_formula) * (2 if critical else 1)
        weapon_total, weapon_rolls, floored = roll_damage_node_with_trace(
            weapon_node, rng, die_floor=die_floor, floored_dice=weapon_dice,
        )
        extra_total = 0
        extra_rolls: list[int] = []
        for extra in extra_dice:
            extra_node = formula_node_from_dice_formula(extra)
            if critical:
                extra_node = double_dice_counts(extra_node)
            part_total, part_rolls, _ = roll_damage_node_with_trace(extra_node, rng)
            extra_total += part_total
            extra_rolls.extend(part_rolls)
        rage_damage = 0
        if ability == "str" and "rage" in actor["conditions"]:
            # 狂暴加值只在力量攻击命中时附加到伤害，不影响攻击加值。
            rage_damage = int(self.features.feature_value(
                self._feature_character(actor), "rage", "rage_damage", 0,
            ) or 0)
        raw_damage = max(0, weapon_total + extra_total + modifier + rage_damage)
        actor_conditions = self._effective_conditions(instance, combat, actor)
        raw_damage, damage_penalty = apply_damage_roll_penalty(
            self.catalog.conditions, actor_conditions, raw_damage, rng,
        )
        rolls = [*weapon_rolls, *extra_rolls]
        damage, resistance = self._resist_damage(target, raw_damage, damage_type)
        damage_event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": target_id,
            "delta": -damage, "amount": damage, "damage_type": damage_type,
            "critical": critical, "rolls": rolls,
            # 谁打出的这一下：`ends_on_damage: "caster_or_allies"` 要按阵营比较
            # 施害者与施法者（`reducer_health.damage_ends_condition`），而伤害
            # 事件此前只有偶尔几个生产方带这个键。
            "source_actor_id": actor_id,
        }
        if damage_penalty:
            damage_event["damage_roll_penalty"] = damage_penalty
        if floored:
            # 只有真的抬升了才记字段：5、6 这种结果与没有专长完全一样，
            # 事件也必须逐字节一样（沿 S-P2 ``maximized`` 的"仅变化时携带"）。
            # 原始点数仍要留，日志才能说清哪几颗是"掷出 1，按 3 算"，
            # 而不是把 1 悄悄改写成 3 让人以为骰子变了。
            damage_event["damage_die_floor"] = die_floor
            damage_event["floored_rolls"] = [
                [rolled, effective] for rolled, effective in floored
            ]
        if resistance:
            damage_event["resisted"] = True
            damage_event["resistance"] = resistance
        if punch_and_grab:
            # Held like ``hit_riders``: the save and the grapple land only if
            # this hit actually commits.  Damage / reaction windows carry the
            # marker inside their decision, so it is never silently dropped.
            damage_event["punch_and_grab"] = dict(punch_and_grab)
        relentless = self._relentless_rage_marker(instance, target)
        if relentless:
            damage_event["relentless"] = relentless
        if sneak_qualified:
            # 延迟提交：只有这次命中伤害最终落地才记一次偷袭使用。
            # Shield 改判落空时不会走到提交辅助方法，因此不会记账。
            # 用 ``sneak_qualified`` 而不是 ``sneak_dice``：骰池被诡诈打击
            # 花到 0 颗时后者是 None，会凭空多给一次偷袭。
            damage_event["feature_use"] = {
                "actor_id": actor_id,
                "feature_id": "sneak_attack",
                "round": int(combat.get("round", 0)),
                "turn_index": int(combat.get("turn_index", 0)),
            }
        if slayer_dice:
            # 同一条延迟提交规则：命中被改判落空时这一回合的额度不消耗。
            marks = damage_event.setdefault("feature_uses", [])
            marks.append({
                "actor_id": actor_id,
                "feature_id": "colossus_slayer",
                "round": int(combat.get("round", 0)),
                "turn_index": int(combat.get("turn_index", 0)),
            })
        if horde_breaker:
            marks = damage_event.setdefault("feature_uses", [])
            marks.append({
                "actor_id": actor_id,
                "feature_id": "horde_breaker",
                "round": int(combat.get("round", 0)),
                "turn_index": int(combat.get("turn_index", 0)),
            })
        riders = self._hit_rider_declarations(
            instance, actor, weapon, intent, combat, target_id=target_id,
            damage_type=damage_type, check=check,
        )
        item_hit_riders, item_crit_riders, item_save_rows = (
            self._weapon_rider_declarations(
                actor, weapon, target, check, damage_type=damage_type,
                combat=combat,
            )
        )
        if item_hit_riders:
            riders = [*riders, *item_hit_riders]
        if riders:
            # 声明先挂在伤害事件上，掷骰留到真正提交时：Shield/Uncanny Dodge
            # 把命中改判落空时，不给这些骰子白掷一次的机会。
            damage_event["hit_riders"] = riders
        if item_crit_riders:
            damage_event["weapon_crit_riders"] = item_crit_riders
        if item_save_rows:
            damage_event["weapon_rider_saves"] = item_save_rows
        consumed_states = weapon_states_consumed(actor.get("conditions"), weapon)
        if consumed_states:
            # 延迟消耗：只有真正落地的命中才在 ``_submit_hit_damage`` 里发
            # ``condition.removed``；被护盾术改判落空时随事件一起丢弃。
            damage_event["weapon_state_consumed"] = consumed_states
        if cunning_skip:
            # 审计事件也随伤害事件走：Shield 把命中改判落空时这一击根本没
            # 造成伤害，没有什么要解释的。
            damage_event["cunning_strike_skipped"] = {
                "actor_id": actor_id, "reason": cunning_skip,
            }
        if conditions:
            damage_event["hit_condition_effects"] = conditions
        # "这一击声明了哪些攻击命中触发"随伤害事件走，和 hit_riders 同一个
        # 道理：决策路径（至圣斩窗口之后）拿不到原始意图，若只把触发挂在
        # 直通路径上，那条路径会悄悄少掉半个特性。
        triggers = held_hit_declarations(intent)
        if triggers:
            damage_event[HELD_HIT_KEY] = triggers
        brutal_effects = self._brutal_effect_declarations(actor, intent, check)
        if brutal_effects:
            damage_event["brutal_strike_effects"] = brutal_effects
        # 第二段伤害与 stat block 的附带效果都属于"命中之后才生效"的一类，
        # 因此和 hit_riders 一样先挂在伤害事件上：护盾术把命中改判落空时，
        # 它们一个都不能落地。
        extra_parts = attack_damage_parts(weapon)[1:]
        if extra_parts:
            damage_event["extra_damage_parts"] = extra_parts
        statblock_riders = attack_riders(weapon)
        if statblock_riders:
            damage_event["statblock_riders"] = statblock_riders
        mastery = self._weapon_mastery_effect(actor, weapon)
        if mastery is not None and str(mastery.get("on")) == "hit" and (
            not mastery.get("requires_damage") or damage > 0
        ):
            # Held like ``feature_use``: an attack that a reaction turns into a
            # miss must not leave its mastery effect behind.  The entry keeps the
            # mastery's own kind, because push and topple are not conditions.
            entry = self._mastery_effect_entry(mastery, actor_id)
            if entry and entry.get("kind") == "save_condition":
                # DC = 8 + 熟练加值 + 这次攻击用的属性调整。用攻击的权威
                # 属性函数而不是 check["modifier"]：后者含魔法加值，会把
                # DC 抬到一个规则里没有的数。
                ability = self.attack_ability(actor, weapon)
                entry["dc"] = (
                    8 + int(actor["proficiency_bonus"])
                    + ability_modifier(actor["abilities"][ability])
                )
            if entry:
                damage_event["mastery_effects"] = [entry]
        tail_ctx = {
            "weapon": deepcopy(weapon), "weapon_node": deepcopy(weapon_node),
            "weapon_dice": int(weapon_dice), "weapon_rolls": list(weapon_rolls),
            "extra_total": int(extra_total), "modifier": int(modifier),
            "rage_damage": int(rage_damage), "damage_type": str(damage_type),
            "die_floor": int(die_floor), "floored": list(floored),
            "exclude_bards": list(exclude_bards),
            "spent_reactions": list(spent_reactions),
        }
        return self._hit_settlement_tail(
            instance, combat, actor, target, weapon, check, intent, rng,
            damage_event, damage, tail_ctx,
            rule_ctx=rule_ctx, attack_melee=melee,
        )

    def _savage_attacker_offer(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        weapon: dict[str, Any], target_id: str, *, attempt_id: str,
        damage_event: dict[str, Any],
        weapon_node: dict[str, Any], weapon_dice: int,
        weapon_rolls: list[int], extra_total: int, modifier: int,
        rage_damage: int, damage_type: str, die_floor: int,
        next_decision: dict[str, Any] | None,
        attack_melee: bool | None = None,
    ) -> dict[str, Any] | None:
        """Offer Savage Attacker's "roll twice, keep one" on this weapon hit.

        The offer is made *before* the damage is revealed: the decision holds
        the damage event, and only ``use`` rolls the second set.  Rolling it
        here would put the alternate total where a player could read it and
        then decline -- strictly stronger than the printed feat.
        """

        if actor["kind"] not in {"player", "companion"}:
            return None
        kind_name, raw_id = _actor_kind(str(actor["actor_id"]))
        if kind_name == "player" and is_ai_controlled(instance, raw_id):
            # AI 托管还不答伤害窗口；挂起会让它的回合停在这里。放弃这次能力，
            # 而不是让它卡住——与"AI 不主动用资源型窗口"的既有取向一致。
            return None
        if int(actor.get("weapon_damage_rerolls_per_turn") or 0) <= 0:
            return None
        if weapon.get("unarmed"):
            return None
        if not weapon_rolls:
            # 没有骰可换（伤害全靠常数）时重掷没有意义。
            return None
        actor_id = str(actor["actor_id"])
        if self._feature_used_this_turn(combat, actor_id, "savage_attacker"):
            return None
        # 用这次攻击检定的 id 做决策标识：replay 走到同一击会得到同一个窗口，
        # 而不是第二个；也不必从 intent 里取字段。
        if not attempt_id:
            return None
        return {
            "decision_id": f"savage-attacker:{attempt_id}",
            "kind": SAVAGE_ATTACKER_DECISION,
            "actor_id": actor_id,
            "target_id": target_id,
            "assigned_to": (
                str(actor["id"]) if actor["kind"] == "player" else str(instance.gm_uid)
            ),
            # 与其它"用能力换结果"的窗口同一个词：前端已有 spend/decline
            # 两个按钮，不需要为这一个能力再长一个 use 分支。
            "options": ["spend", "decline"],
            "critical": bool(damage_event.get("critical")),
            # 选择发生在伤害揭示之前：公开投影会抹掉 amount/rolls。
            "conceal_damage": True,
            "damage_event": deepcopy(damage_event),
            # 私有续接参数：不在 ``_PUBLIC_DECISION_FIELDS`` 里，非 GM 看不到，
            # 所以玩家做决定前不会看到第二组骰。
            "reroll_plan": {
                "weapon_node": deepcopy(weapon_node),
                "weapon_dice": int(weapon_dice),
                "weapon_rolls": list(weapon_rolls),
                "extra_total": int(extra_total),
                "modifier": int(modifier),
                "rage_damage": int(rage_damage),
                "damage_type": damage_type,
                "die_floor": int(die_floor),
                "first_amount": int(damage_event.get("amount") or 0),
            },
            "attack_melee": bool(attack_melee),
            "next_decision": deepcopy(next_decision) if next_decision else None,
        }

    def _hit_rider_declarations(
        self, instance: Any, actor: dict[str, Any], weapon: dict[str, Any],
        intent: dict[str, Any], combat: dict[str, Any], *,
        damage_type: str = "", check: dict[str, Any] | None = None, target_id: str = "",
    ) -> list[dict[str, Any]]:
        """The extra damage this hit declares, as data the commit step rolls.

        Nothing is rolled here: the settlement runs before Shield/Uncanny
        Dodge can turn the hit into a miss, so rolling now would burn dice on
        a hit that never lands.  Each entry becomes a separate damage
        instance, because Radiant damage is resisted on its own even when the
        weapon's damage is not.
        """

        if actor["kind"] not in {"player", "companion"}:
            return []
        character = self._feature_character(actor)
        actor_id = str(actor["actor_id"])
        distance = self._distance(combat, actor_id, target_id) if target_id else None
        # Hunter's Mark 排在最前：它是法术效果，不是职业特性，所以走不经过
        # `feature_definition` 的那条装配路径；但它同样是一个独立伤害实例
        # （Force 抗性只作用于这一份），因此与 rider 同形。
        declarations: list[dict[str, Any]] = []
        mark_rider = self._mark_rider_row(actor, str(intent.get("target_id") or ""))
        if mark_rider is not None:
            declarations.append(mark_rider)
        # S0-SP10：施法者自己身上的状态也能给每一次命中加骰（Divine Favor）。
        # 顺序排在印记之后、特性之前：印记是"我标记了谁"，状态是"我此刻
        # 带着什么"，特性是"我是什么职业"——从具体到一般。
        declarations.extend(self._state_rider_rows(actor, weapon, distance))

        def parameter(feature_id: str, key: str) -> Any:
            return self.features.feature_value(character, feature_id, key, None)

        def declaration(
            feature_id: str, dice: str, damage_type: str, once_per_turn: bool,
        ) -> dict[str, Any]:
            definition = self.features.feature_definition(feature_id)
            return {
                "feature_id": feature_id,
                "owner": str(getattr(definition, "owner", "") or ""),
                "dice": dice,
                "damage_type": damage_type,
                "once_per_turn": once_per_turn,
            }

        # Radiant Strikes 没有 ``damage_types``/``once_per_turn``，走自己的
        # ``extra_damage`` 形状；它的攻击种类资格仍走共享判据。
        declared_kinds = {
            str(value) for value in parameter("radiant_strikes", "attack_kinds") or []
        }
        if self.features.has_feature(character, "radiant_strikes") \
                and attack_kind_matches(
                    declared_kinds, rider_attack_kind(weapon, distance),
                    pact_weapon=bool(weapon.get("pact_weapon")),
                ):
            formula = str(parameter("radiant_strikes", "extra_damage") or "")
            damage_type = str(parameter("radiant_strikes", "extra_damage_type") or "")
            if formula and damage_type:
                declarations.append(
                    declaration("radiant_strikes", formula, damage_type, False)
                )

        # 神圣打击 / 原初打击（S0-HT1）不再在这里自动附伤：它们与其它命中
        # 触发一样在统一窗口里由玩家选择，由 `combat/hit_triggers.py` 落成
        # rider 行并统一记一次 `feature.used`。
        declarations.extend(
            self._attack_state_riders(
                character, weapon, combat, actor_id, damage_type=damage_type,
                conditions=actor.get("conditions") or {}, check=check,
            )
        )
        return declarations

    def _state_rider_rows(
        self, actor: dict[str, Any], weapon: dict[str, Any],
        distance: int | None = None,
    ) -> list[dict[str, Any]]:
        """命中附伤来自**施法者自己带着的状态**（Divine Favor）。

        这是第四个来源，和另外三个各回答一个不同的问题：猎手印记住在目标
        身上（`_mark_rider_row`），特性骑手住在角色卡上（`feature_definition`），
        frenzy/brutal 住在这一击的意图里（`_attack_state_riders`）——而这条
        住在施法者当前的 `conditions` 里，随状态消失而消失，不需要第二个时钟。

        骰式在盖章时照抄进状态实例：这里在每一次攻击上跑，直接读实例即可，
        不需要在命中路径回查法术目录。
        """

        kind = rider_attack_kind(weapon, distance)
        rows: list[dict[str, Any]] = []
        for code, entry in (actor.get("conditions") or {}).items():
            payload = entry.get("hit_extra_damage") if isinstance(entry, dict) else None
            if not isinstance(payload, dict) or not payload.get("dice"):
                continue
            declared = {str(value) for value in payload.get("attack_kinds") or []}
            if not attack_kind_matches(declared, kind):
                continue
            source = str(payload.get("source_ref") or "")
            rows.append({
                "feature_id": source.removeprefix("spell:") or str(code),
                "owner": source,
                "source_actor_id": str(actor.get("actor_id") or ""),
                "dice": str(payload["dice"]),
                "damage_type": str(payload.get("damage_type") or ""),
                "once_per_turn": False,
            })
        return rows

    def _mark_rider_row(self, actor: dict[str, Any], target_id: str) -> dict[str, Any] | None:
        """The Hunter's Mark damage row for one hit, or ``None``.

        The mark is not a condition and not a feature: it is the caster's own
        concentration instance, so both halves of the question -- "is this the
        target I marked" and "is it still mine" -- are answered by one read.
        A second Ranger marking the same creature keeps their own instance, and
        an ally's attack reads no instance at all.

        Foe Slayer replaces the die, never the instance: the spell catalog keeps
        the printed d6 that every other reader of Hunter's Mark still uses.
        """

        if not owned_mark(actor) or marked_target_id(actor) != str(target_id):
            return None
        effect = self.catalog.spell_effects.get(
            HUNTERS_MARK_REF.removeprefix("spell:")
        ) or {}
        sides = self._mark_damage_die(actor, effect)
        return {
            "feature_id": "hunter_s_mark",
            "owner": HUNTERS_MARK_REF,
            "source_actor_id": str(actor.get("actor_id") or ""),
            "dice": f"1d{sides}",
            "damage_type": str(effect.get("mark_damage_type") or "force"),
            "once_per_turn": False,
        }

    def _hit_rider_events(
        self, combat: dict[str, Any], target: dict[str, Any],
        damage_event: dict[str, Any], rng: Any, *, attacker_id: str,
    ) -> tuple[list[dict[str, Any]], int]:
        """Roll and resist each declared rider as its own damage instance.

        Returns the events and the damage that actually landed, so the caller
        can hand the concentration save one DC computed from the whole hit
        rather than one save per instance.
        """

        declarations = damage_event.get("hit_riders")
        if not isinstance(declarations, list) or not declarations:
            return [], 0
        # The damage event is addressed to its target; the attacker is passed in
        # because the once-per-turn ledger is keyed by who made the attack.
        actor_id = str(attacker_id)
        critical = bool(damage_event.get("critical"))
        # 同一击的附加骰沿用主伤害骰已经掷过的减值骰式：本击的伤害掷骰
        # 已经证明过来源，不再回查条件表（本方法也拿不到 instance）。
        penalty_terms = damage_penalty_terms(damage_event.get("damage_roll_penalty"))
        events: list[dict[str, Any]] = []
        total = 0
        for row in declarations:
            if not isinstance(row, dict) or not row.get("dice"):
                continue
            event, damage = self._rider_damage_event(
                row, target, critical, rng, penalty_terms=penalty_terms,
            )
            if event is None:
                continue
            events.append(event)
            if row.get("once_per_turn"):
                events.append({
                    "type": "dnd2024.feature.used", "actor_id": actor_id,
                    "feature_id": str(row.get("feature_id") or ""),
                    "round": int(combat.get("round", 0)),
                    "turn_index": int(combat.get("turn_index", 0)),
                })
            total += damage
        return events, total

    def _spell_miss_half_event(
        self, instance: Any, combat: dict[str, Any],
        effect: dict[str, Any], spell: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], slot_level: int, rng: Any,
        *, damage_type: str = "",
    ) -> dict[str, Any] | None:
        """A missed attack spell that still splashes for half.

        Acid Arrow: "On a miss, the arrow splashes the target with acid for half
        as much of the initial damage only." Two things this pins down:

        * only the **initial** segment is rolled -- the delayed ``tick`` is
          stamped on the hit path alone, so a miss leaves no state behind;
        * the halving happens on the rolled pool before resistance, which is the
          same order ``_damage_instance_event(half=True)`` uses.
        """

        if not effect.get("half_on_miss") or not effect.get("damage"):
            return None
        node = spell_formula_node(
            str(effect["damage"]), effect.get("upcast_damage"), spell, slot_level, actor,
            cantrip_damage_scaling=bool(
                effect.get("cantrip_damage_scaling", True)
            ),
        )
        amount, rolls = roll_damage_node(node, rng)
        amount, damage_penalty = apply_damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(instance, combat, actor),
            int(amount), rng,
        )
        kind = str(damage_type or effect.get("damage_type") or "")
        damage, resistance = self._resist_damage(target, max(0, amount) // 2, kind)
        if damage <= 0:
            return None
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp",
            "target_id": str(target["actor_id"]), "delta": -damage, "amount": damage,
            "damage_type": kind, "critical": False, "rolls": rolls,
            "source_actor_id": str(actor["actor_id"]),
        }
        if damage_penalty:
            event["damage_roll_penalty"] = damage_penalty
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        return event

    def _damage_instance_event(
        self, dice: str, damage_type: str, target: dict[str, Any],
        critical: bool, rng: Any, *, half: bool = False,
        penalty_terms: Sequence[tuple[str, str]] = (),
    ) -> tuple[dict[str, Any] | None, int]:
        """One damage instance as its own resisted ``resource.changed``.

        Shared by every "not the main damage" producer — a second damage part,
        a hit rider, a Hunter's Mark die — so resistance is applied once per
        instance and every one of them produces the same event shape.
        ``penalty_terms`` are the dealer's active ``damage_roll_modifier``
        terms (Weakening Breath): every term is rolled once per instance,
        before halving and resistance, and floored at zero.
        """

        node = attack_damage_node(
            damage_formula=dice, modifier=0,
            critical=critical, extra_dice_formulas=[],
        )
        amount, rolls = roll_damage_node(node, rng)
        amount = max(0, amount)
        signed, damage_penalty = roll_damage_roll_penalty(penalty_terms, rng)
        if damage_penalty is not None:
            amount = max(0, amount + signed)
        if half:
            # "Success: Half damage" 落到一个独立掷出的骰池上再折半：取整口径
            # 与规则一致（向下取整），且绝不复用失败分支的骰值。
            amount //= 2
        if amount <= 0:
            return None, 0
        damage, resistance = self._resist_damage(target, amount, damage_type)
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp",
            "target_id": str(target["actor_id"]),
            "delta": -damage, "amount": damage, "damage_type": damage_type,
            "critical": critical, "rolls": rolls,
        }
        if damage_penalty:
            event["damage_roll_penalty"] = damage_penalty
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        return event, damage

    def _rider_damage_event(
        self, row: dict[str, Any], target: dict[str, Any],
        critical: bool, rng: Any, *, half: bool = False,
        penalty_terms: Sequence[tuple[str, str]] = (),
    ) -> tuple[dict[str, Any] | None, int]:
        """One rider row as its own resisted damage instance.

        Shared by the weapon-hit path (which rolls at commit time, after every
        window that could turn the hit into a miss) and the spell-attack path
        (which has no such window and rolls inline), so a Hunter's Mark that
        arrives with a weapon and one that arrives with a spell produce the
        same event shape and the same resistance boundary.
        """

        event, damage = self._damage_instance_event(
            str(row["dice"]), str(row.get("damage_type") or ""), target,
            critical, rng, half=half, penalty_terms=penalty_terms,
        )
        if event is None:
            return None, 0
        event.update({
            "feature_id": str(row.get("feature_id") or ""),
            "owner_ref": str(row.get("owner") or ""),
            # 谁打出的这一下：Superior Hunter's Prey 问的就是"你本回合对标记
            # 目标造成过伤害吗"，而伤害事件本身不携带施害者。
            "source_actor_id": str(row.get("source_actor_id") or ""),
        })
        return event, damage

    def _resolve_committed_hit(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], damage_event: dict[str, Any], damage: int, rng: Any,
        *, settle_attack_declarations: bool = False,
        deferred_retaliation: Any = None,
        rule_ctx: Any = None, attack_melee: bool | None = None,
    ) -> list[dict[str, Any]]:
        """Submit a final hit's damage and run its trailing consequences."""

        consequences, extra_damage = self._hit_tail_events(
            instance, combat, attacker_id, target, damage_event, rng,
        )
        events = list(self._submit_hit_damage(
            damage_event,
            instance=instance, combat=combat, attacker_id=attacker_id,
            target=target, rng=rng,
        ))
        events.extend(self._multiattack_mark_events(
            self._actor_view(instance, combat, attacker_id), target,
        ))
        events.extend(consequences)
        if damage_event.get("critical"):
            events.extend(
                self._critical_hit_move_events(instance, combat, attacker_id)
            )
        # 一次命中只有一个专注 DC：额外伤害实例与主伤害合并计算，而不是每个
        # 实例各掷一次豁免。
        total_damage = damage + extra_damage
        events.extend(
            self._concentration_with_dool(instance, combat, target, total_damage, rng)
        )
        events.extend(self._hit_condition_events(
            instance, combat, attacker_id, target, damage_event, rng,
        ))
        events.extend(self._committed_punch_and_grab_events(
            instance, combat, attacker_id, target, damage_event, total_damage, rng,
        ))
        # Keep the existing settlement boundary: direct attacks and the
        # separate hit-spell finisher settle final-hit subscribers. A standalone
        # damage-window finisher settles only its existing damage consequences.
        if settle_attack_declarations:
            events.extend(self._held_attack_hit_events(
                instance, combat, attacker_id, target, damage_event, rng,
            ))
        if damage_event.get(SPECIES_REACTION_HANDLED_KEY):
            for event in events:
                if (
                    event.get("type") == "resource.changed"
                    and event.get("resource") == "hp"
                    and str(event.get("target_id") or "") == str(target["actor_id"])
                ):
                    event[SPECIES_REACTION_HANDLED_KEY] = True
        # MONSTER-ABILITIES S1/S2：先按本次命中的所有 HP 伤害事件结算规则链
        # （归零→死亡→受击，共享预测账本），再做零血特性/目标死亡后的
        # `on_hit`，最后按预测 HP 判胜利；物种延迟反击排在零血特性之后。
        ctx = self._ability_rule_context(rule_ctx)
        events.extend(self._ability_rule_damage_events(
            instance, combat, events, rng, ctx=ctx, melee=attack_melee,
        ))
        target_id = str(target["actor_id"])
        if ctx.hp.get(target_id, int(target.get("hp", 0) or 0)) <= 0:
            events.extend(self._enemy_zero_hp_feature_events(
                instance, combat, attacker_id, target, total_damage,
            ))
        events.extend(self._deferred_species_retaliation_events(
            instance, combat, target, total_damage, deferred_retaliation, rng,
        ))
        events.extend(self._ability_on_hit_events(
            instance, combat, attacker_id=attacker_id, target_id=target_id,
            rng=rng, ctx=ctx, melee=attack_melee,
        ))
        events.extend(self._ability_victory_events(instance, combat, ctx, target=target))
        return events

    def _held_attack_hit_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Settle declarations from a final hit, never from a decision intent."""
        held = damage_event.get(HELD_HIT_KEY)
        if not isinstance(held, dict) or not held:
            return []
        return committed_hit_events(
            self, instance, combat, self._actor_view(instance, combat, attacker_id),
            target, held, rng,
        )

    def _hurl_through_hell_hit_events(
        self, instance: Any, combat: dict[str, Any], attacker: dict[str, Any],
        target: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Once per turn: a failed Charisma save hurls the target through Hell.

        要求了却不满足条件时直接失败——静默降级成一次普通命中会让客户端
        以为能力已经生效。
        """

        feature_id = HURL.id
        character = self._feature_character(attacker)
        attacker_id = str(attacker["actor_id"])
        if not self.features.has_feature(character, feature_id):
            raise CombatIntentError(
                "Hurl Through Hell is not available to this actor"
            )
        if self._feature_used_this_turn(combat, attacker_id, feature_id):
            raise CombatIntentError(
                "Hurl Through Hell was already used this turn"
            )
        used = feature_usage_count(character, feature_id, feature_id)
        limit = int(self.features.feature_value(
            character, feature_id, "uses_per_long_rest", 1,
        ) or 1)
        if used >= limit:
            raise CombatIntentError(
                "Hurl Through Hell has no use left until a long rest"
            )
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.feature.used", "actor_id": attacker_id,
            "feature_id": feature_id,
            "round": int((combat.get("economy") or {}).get("round", 0) or 0),
            "turn_index": int(
                (combat.get("economy") or {}).get("turn_index", 0) or 0
            ),
        }]
        events.append({
            "type": "dnd2024.feature_usage.changed",
            "actor_id": attacker_id,
            "owner": feature_id, "feature_id": feature_id,
            "scope": USAGE_SCOPE_LONG_REST,
            "before_count": used, "after_count": used + 1,
            "use_index": used + 1,
        })
        ability = str(self.features.feature_value(
            character, feature_id, "save_ability", "cha",
        ) or "cha")
        dc = int(attacker.get("spell_save_dc", 0) or 0)
        check = self._saving_throw_check(
            instance, combat, target, str(target["actor_id"]),
            ability, dc, attacker_id, events, rng,
        )
        check["source_feature"] = feature_id
        events.append(check)
        if check["success"]:
            return events
        declared = self.features.feature_value(
            character, feature_id, "damage_exempt_creature_types", None,
        )
        exempt = {str(code).lower() for code in (declared or ["fiend"])}
        creature_type = str(target.get("creature_type") or "").lower()
        if creature_type not in exempt:
            damage_type = str(self.features.feature_value(
                character, feature_id, "damage_type", "psychic",
            ) or "psychic")
            dice = str(self.features.feature_value(
                character, feature_id, "damage_dice", "8d10",
            ) or "8d10")
            damage, _total = self._damage_instance_event(
                dice, damage_type, target, False, rng,
                penalty_terms=damage_roll_penalty(
                    self.catalog.conditions,
                    self._effective_conditions(instance, combat, attacker),
                ),
            )
            if damage is not None:
                damage["feature_id"] = feature_id
                damage["source_actor_id"] = attacker_id
                events.append(damage)
        # 落什么由内容声明（`effect_items`，§7.3）。
        events.extend(render_effect_items(
            self.features.feature_effect_items(character, feature_id),
            feature_id,
            target_id=str(target["actor_id"]),
            source_actor_id=attacker_id,
            # "until the end of your next turn" 里的 your 是魔契师：归属是
            # 施法者，不是被失能的目标自己。
            order=ORDER_HURL_THROUGH_HELL,
            extra=(("banishment", "guided"),),
        ))
        return events

    def _hit_tail_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        *, multiplier: float = 1.0,
    ) -> tuple[list[dict[str, Any]], int]:
        """Everything a landed hit owes beyond its main damage instance.

        Three producers, one entry point: the attack's second damage part, the
        feature riders (Hunter's Mark, Radiant/Divine/Primal strikes) and the
        stat-block riders (prone / grapple / condition / push).  Every path that
        can land a hit calls this — the straight-through one, the post-roll
        decision finishers and the hit-triggered spell — because a hit that
        skipped it would silently lose half its text.

        ``multiplier`` is for the reactions that halve "the damage from that
        attack" (Uncanny Dodge): the reduction applies to every instance of the
        attack, not only to the first one, but never to damage a separate
        saving throw gates (``_weapon_rider_save_events``).
        """

        extra_events, extra_damage = self._extra_damage_events(
            combat, target, damage_event, rng, attacker_id=attacker_id,
        )
        rider_events, rider_damage = self._hit_rider_events(
            combat, target, damage_event, rng, attacker_id=attacker_id,
        )
        if multiplier != 1.0:
            for event in (*extra_events, *rider_events):
                if event.get("type") != "resource.changed":
                    continue
                scaled = int(int(event.get("amount", 0) or 0) * multiplier)
                event["amount"] = scaled
                event["delta"] = -scaled
            extra_damage = int(extra_damage * multiplier)
            rider_damage = int(rider_damage * multiplier)
        crit_events, crit_damage = self._weapon_rider_crit_events(
            instance, combat, attacker_id, target, damage_event, rng,
            multiplier=multiplier,
        )
        events = [*extra_events, *rider_events, *crit_events]
        events.extend(self._statblock_rider_events(
            instance, combat, attacker_id, target, damage_event, rng,
            events=events,
        ))
        save_events, save_damage = self._weapon_rider_save_events(
            instance, combat, attacker_id, target, damage_event, rng,
            events=events,
        )
        events.extend(save_events)
        if damage_event.get(SPECIES_REACTION_HANDLED_KEY):
            for event in events:
                if (
                    event.get("type") == "resource.changed"
                    and event.get("resource") == "hp"
                    and str(event.get("target_id") or "") == str(target["actor_id"])
                ):
                    event[SPECIES_REACTION_HANDLED_KEY] = True
        return events, extra_damage + rider_damage + crit_damage + save_damage

    def _extra_damage_events(
        self, combat: dict[str, Any], target: dict[str, Any],
        damage_event: dict[str, Any], rng: Any, *, attacker_id: str,
    ) -> tuple[list[dict[str, Any]], int]:
        """The second damage instance of an attack, resisted on its own.

        ``2d6+4 slashing plus 1d6 fire`` is one hit and two instances: taking
        resistance once on the sum would let a fire-resistant target halve the
        slashing too.  The dice are rolled here rather than at declaration time
        so a window that turns the hit into a miss wastes no roll.
        """

        parts = damage_event.get("extra_damage_parts")
        if not isinstance(parts, list) or not parts:
            return [], 0
        critical = bool(damage_event.get("critical"))
        penalty_terms = damage_penalty_terms(damage_event.get("damage_roll_penalty"))
        events: list[dict[str, Any]] = []
        total = 0
        for row in parts:
            if not isinstance(row, dict) or not row.get("dice"):
                continue
            event, landed = self._damage_instance_event(
                str(row["dice"]), str(row.get("type") or ""), target,
                critical, rng, penalty_terms=penalty_terms,
            )
            if event is None:
                continue
            event["source_actor_id"] = str(attacker_id)
            events.append(event)
            total += landed
        return events, total

    def _statblock_rider_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], damage_event: dict[str, Any], rng: Any,
        *, events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """What a stat-block hit does beyond damage, in declaration order.

        Three of the four kinds ask the same question first — is the target
        small enough for this rider — so the size gate lives here instead of in
        each kind.  A rider whose gate cannot be answered (the target's size is
        unknown) is skipped and said so: a wolf that silently knocks down a
        Huge dragon is worse than a wolf that does nothing.
        """

        riders = damage_event.get("statblock_riders")
        if not isinstance(riders, list) or not riders:
            return []
        # S0-EFFECT1 P2a：唯一应用点。事件里的 `source_rider` 由生产方声明
        # （见 `normalize_rider`），所以 `kind:"condition"+prone` 仍然写
        # `"condition"`，与接入前逐字节相同。
        pairs = normalize_rider_items(riders)
        if not pairs:
            return []
        return self._apply_effect_items(
            instance, combat, attacker_id, target, pairs, rng,
            events=events, order=ORDER_RIDER,
        )

    def _apply_effect_items(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], pairs: list[tuple[str, dict[str, Any]]],
        rng: Any, *, events: list[dict[str, Any]], order: tuple[str, ...],
        save_dc: int | None = None,
    ) -> list[dict[str, Any]]:
        """把效果项施加到一个目标上，按 item 列表的顺序。

        应用点之一：先过 ``gate``（体型 / 豁免），再交给 ``render_effect``
        渲染成既有事件。使用者：rider、武器精通、`save_action` 的结果行。
        这里要自己掷豁免，是因为它们的 DC 在声明里；法术的豁免在
        `spell_resolution` 已经掷过（还带着掩蔽、Careful Spell、Evasion 这些
        改写），所以法术那一侧直接调 `render_effect`，不重复掷——两条入口、
        同一个渲染器，判断"豁免结果是什么"仍然各归其位。

        ``order`` 由调用方给：这个应用点统一的是"先过 gate 再渲染"，**不是**
        "大家都按同一顺序写事件"。rider 的 `source_actor_id` 在 `duration`
        之前，武器精通在之后——两者都是既有事件的形状，合并任何一个都是
        改写存档。
        """

        target_id = str(target["actor_id"])
        applied: list[dict[str, Any]] = []
        for source, raw in pairs:
            item = normalize_effect_item(raw)
            if item is None:
                continue
            gate = gate_of(item)
            limit = str(gate.get("size_at_most") or "")
            if limit and not size_at_most(str(target.get("size") or ""), limit):
                applied.append({
                    "type": "dnd2024.rider.skipped", "target_id": target_id,
                    "source_actor_id": attacker_id,
                    "kind": source,
                    "reason": "size_gate",
                })
                continue
            save = gate.get("save")
            if isinstance(save, dict) and save.get("ability"):
                check = self._saving_throw_check(
                    instance, combat, target, target_id,
                    str(save["ability"]), int(save.get("dc") or 0),
                    attacker_id, [*events, *applied], rng,
                    purpose=declared_condition_codes([item]),
                )
                applied.append(check)
                if check["success"]:
                    continue
            expires_after = self._expires_after(combat, item, target_id, attacker_id)
            applied.extend(render_effect(
                item,
                source=EffectSource(
                    source_rider=source, order=order,
                    # S0-MM14：save_action 结果行上的重复豁免/升级链要记住
                    # 落那一刻的 DC（与施放侧同一个快照字段）。
                    save_dc=save_dc,
                ),
                target_id=target_id,
                source_actor_id=attacker_id,
                direction=self._push_direction(combat, target_id, attacker_id),
                expires_after=expires_after,
            ))
        return applied

    def _push_direction(
        self, combat: dict[str, Any], target_id: str, attacker_id: str,
    ) -> int:
        return 1 if self._position(combat, target_id) >= self._position(combat, attacker_id) else -1

    @staticmethod
    def _expires_after(
        combat: dict[str, Any], item: dict[str, Any], target_id: str, attacker_id: str,
    ) -> int | None:
        """同回合内挂上的 ``*_turn_end`` 要多撑一轮。

        挂在目标自己回合内：那一次"回合结束"就是本回合，不算数；
        挂在攻击者自己回合内：``attacker_next_turn_end`` 的第一轮同理。
        """

        duration = duration_of(item, "")
        actor_id = str((combat.get("economy") or {}).get("actor_id") or "")
        if duration == "target_turn_end" and actor_id == target_id:
            return 2
        if duration == "attacker_next_turn_end" and actor_id == attacker_id:
            return 2
        return None

    def _weapon_state_removed_events(
        self, codes: Any, attacker_id: str,
    ) -> list[dict[str, Any]]:
        """The ``condition.removed`` rows for consumed weapon states."""

        if not isinstance(codes, list) or not attacker_id:
            return []
        return [
            {
                "type": "condition.removed",
                "target_id": str(attacker_id),
                "condition": code,
                "reason": "weapon state hit",
            }
            for code in codes
            if isinstance(code, str) and code
        ]

    def _consume_weapon_states(
        self, damage_event: dict[str, Any], attacker_id: str,
    ) -> list[dict[str, Any]]:
        """End the marked ``ends_on: ["hit"]`` states once the hit lands.

        A hit reduced to 0 damage (Deflect Attacks) is still a hit, so the
        landing path calls this before the zero-damage branch; popping the
        marker keeps the later ``_submit_hit_damage`` idempotent.
        """

        return self._weapon_state_removed_events(
            damage_event.pop("weapon_state_consumed", None), attacker_id,
        )

    def _submit_hit_damage(
        self, damage_event: dict[str, Any], *,
        instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Commit a final hit's damage, then any deferred feature use.

        Hit damage is rolled once and held while the defender decides on
        Shield/Uncanny Dodge or the attacker decides on a hit-triggered spell.
        Only the paths that actually land the damage call this helper, so a
        reaction that turns the hit into a miss never records a feature use or
        applies a mastery condition.  The internal ``feature_use`` and
        ``mastery_effects`` metadata never reach the wire shape of
        ``resource.changed``.
        """

        event = deepcopy(damage_event)
        feature_use = event.pop("feature_use", None)
        # 一次命中可以同时消耗两项额度（例如潜行 + 巨像屠夫），所以除了单条
        # 的 feature_use 之外还要接受一组。
        extra_feature_uses = event.pop("feature_uses", None)
        mastery_effects = event.pop("mastery_effects", None)
        # Hit riders (Radiant/Divine/Primal strikes) are settled by
        # ``_hit_rider_events``: their dice are a separate damage instance, so
        # they can neither be merged into this event nor ride along on the wire.
        event.pop("hit_riders", None)
        event.pop("weapon_crit_riders", None)
        event.pop("weapon_rider_saves", None)
        event.pop("hit_condition_effects", None)
        event.pop("brutal_strike_effects", None)
        cunning_skip = event.pop("cunning_strike_skipped", None)
        weapon_state_events = self._weapon_state_removed_events(
            event.pop("weapon_state_consumed", None), attacker_id,
        )
        # 第二段伤害与 stat block rider 由 ``_resolve_committed_hit`` 结算：
        # 它们是独立事件，不能混进主伤害的线上形状。
        event.pop("extra_damage_parts", None)
        event.pop("statblock_riders", None)
        # Punch and Grab is settled by the commit hook, not by the wire event.
        event.pop("punch_and_grab", None)
        # 命中触发的声明只给决策路径用：待定的命中法术决策在创建时留了一份
        # 伤害事件的副本，这里从线上形状里摘掉，客户端不会看到一个它用不上的键。
        event.pop(HELD_HIT_KEY, None)
        events: list[dict[str, Any]] = [event]
        if isinstance(feature_use, dict):
            events.append({"type": "dnd2024.feature.used", **feature_use})
        if isinstance(cunning_skip, dict):
            events.append({"type": "dnd2024.cunning_strike.skipped", **cunning_skip})
        if isinstance(extra_feature_uses, list):
            for row in extra_feature_uses:
                if isinstance(row, dict) and row.get("feature_id"):
                    events.append({"type": "dnd2024.feature.used", **row})
        events.extend(weapon_state_events)
        if isinstance(mastery_effects, list):
            events.extend(self._mastery_commit_events(
                instance, combat, attacker_id, target, event["target_id"],
                mastery_effects, rng,
            ))
        return events

    def _commit_hit_damage(
        self, instance: Any, combat: dict[str, Any], damage_event: dict[str, Any],
        rng: Any, *, attacker_id: str = "",
    ) -> list[dict[str, Any]]:
        """``_submit_hit_damage`` with the context mastery effects need.

        Reaction and triggered-spell paths land a hit they did not compute, so
        they resolve the target here instead of threading it through every
        decision payload.  Inert for them: only weapon hits put ``mastery_effects``
        on the event, and those were built by the attacker's own path.
        """

        target = self._actor_view(instance, combat, str(damage_event["target_id"]))
        return self._submit_hit_damage(
            damage_event,
            instance=instance, combat=combat, attacker_id=attacker_id,
            target=target, rng=rng,
        )

    def _mastery_commit_events(
        self, instance: Any, combat: dict[str, Any], attacker_id: str,
        target: dict[str, Any], target_id: str,
        mastery_effects: list[Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Mastery effects that a committed hit actually lands.

        Called only after the hit is final, so a Shield or Uncanny Dodge that
        turned it into a miss never pushes anyone or rolls a save.  Conditions,
        pushes and save-or-condition all come through here for that reason.

        每条精通先归一成 v2 项再交给唯一应用点：体型门槛与豁免都在那里，
        所以"推不动太大的人"与"豁免成功就不倒"只有一处判断。
        """

        events: list[dict[str, Any]] = []
        for effect in mastery_effects:
            pair = normalize_mastery_row(effect)
            if pair is None:
                continue
            events.extend(self._apply_effect_items(
                instance, combat, attacker_id, target, [pair], rng,
                # 精通的两个分支（save_condition / apply_condition）在接入前
                # 都是 `duration` 在前，与 rider 相反。
                events=events, order=ORDER_APPLICATION,
            ))
        return events

    def _enemy_zero_hp_feature_events(
        self, instance: Any, combat: dict[str, Any], source_actor_id: str,
        target: dict[str, Any], damage_taken: int,
    ) -> list[dict[str, Any]]:
        """Temp-HP grants owned by the creature that reduced this enemy to 0 HP.

        Called at every final damage landing point with the damage that
        settlement actually delivered -- after resistance, saves and riders --
        so the trigger agrees with the existing defeat check. SRD 5.2.1 p76
        also grants the benefit when someone else defeats an enemy within
        the feature owner's declared range.

        Features opt in through the closed ``trigger`` / ``temp_hp_ability`` /
        ``temp_hp_class_ref`` / ``temp_hp_minimum`` payload; the engine never
        branches on a feature, class or subclass name.
        """

        if target.get("kind") != "enemy":
            return []
        dealt = int(damage_taken)
        hp_before = int(target.get("hp", 0) or 0)
        # A target already at 0 HP was defeated earlier and cannot be farmed;
        # damage that does not reach 0 is not a defeat at all.
        if dealt <= 0 or hp_before <= 0 or hp_before - dealt > 0:
            return []
        events: list[dict[str, Any]] = []
        for row in self._all_targets(instance, combat):
            recipient_id = str(row["actor_id"])
            kind, _raw = _actor_kind(recipient_id)
            if kind in {"player", "companion"}:
                events.extend(self._defeat_recipient_events(
                    instance, combat, source_actor_id, target, recipient_id,
                ))
        return events

    def _defeat_recipient_events(
        self, instance: Any, combat: dict[str, Any], source_actor_id: str,
        target: dict[str, Any], recipient_id: str,
    ) -> list[dict[str, Any]]:
        view = self._actor_view(instance, combat, recipient_id)
        character = self._feature_character(view)
        state = self.features.class_state(character)
        if state is None:
            # 没有职业的同伴残表不拥有任何职业特性。
            return []
        events: list[dict[str, Any]] = []
        for definition in self.features.features_for(character):
            parameters = definition.parameters
            if parameters.get("trigger") != ENEMY_REDUCED_TO_ZERO_HP:
                continue
            if recipient_id != source_actor_id:
                radius = parameters.get("other_defeat_range_ft")
                if radius is None or self._distance(
                    combat, recipient_id, str(target["actor_id"]),
                ) > radius:
                    continue
            ability = parameters.get("temp_hp_ability")
            class_ref = parameters.get("temp_hp_class_ref")
            minimum = parameters.get("temp_hp_minimum")
            if not isinstance(ability, str) or not isinstance(class_ref, str):
                continue
            if isinstance(minimum, bool) or not isinstance(minimum, int):
                continue
            class_id = class_ref.removeprefix("class:")
            if not class_id:
                continue
            if state[0] != class_id:
                # 授予生效却拿不到对应职业等级，说明目录与成长表已经不一致：
                # 任何"凑一个等级"的回退都会算错数值，必须显式失败。
                raise CombatIntentError(
                    f"{definition.id}.temp_hp_class_ref is {class_ref} but the "
                    f"owning character's class is {state[0]}"
                )
            modifier = ability_modifier(
                int((view.get("abilities") or {}).get(ability, 10) or 10)
            )
            amount = max(minimum, modifier + state[1])
            events.append({
                "type": "resource.changed", "resource": "temp_hp",
                "target_id": recipient_id, "source_actor_id": source_actor_id,
                "defeated_actor_id": str(target["actor_id"]),
                "delta": amount, "amount": amount, "rolls": [],
                "feature_id": definition.id, "owner": definition.owner,
                "ability": ability, "ability_modifier": modifier,
                "class_ref": class_ref, "class_level": state[1],
            })
        return events
