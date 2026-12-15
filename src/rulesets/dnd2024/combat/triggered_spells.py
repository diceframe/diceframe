"""Melee-hit spell decisions, owned by the D&D combat authority.

The attack roll and its base damage dice are rolled once. Damage is held in
the existing pending-decision state until the actor casts or declines, so an
attack plus its added damage causes one concentration check and one victory
decision. Clients cannot supply the hit, critical, target, or damage context.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.spells.casting import free_cast_resource, spell_cost_events
from .cast_frame import cast_frame_events
from .effect_items import (
    ORDER_SMITE_OF_PROTECTION,
    EffectSource,
    render_effect,
)
from .effect_items import damage_item, extra_damage_item, normalize_spell_effect
from .spell_damage import damage_node_for
from .action_adapter import (
    double_dice_counts,
    formula_node_from_dice_formula,
    roll_damage_node,
    spell_formula_node,
)
from .primitives import (
    SMITE_OF_PROTECTION_CONDITION,
    SMITE_OF_PROTECTION_DURATION,
    CombatIntentError,
    actor_kind,
    size_at_most,
)


HIT_SPELL_DECISION = "melee_hit_spell"


def hit_spell_decision(combat: dict[str, Any], actor_id: str) -> dict[str, Any] | None:
    return next(
        (
            row
            for row in combat.get("pending_decisions", [])
            if row.get("kind") == HIT_SPELL_DECISION and row.get("actor_id") == actor_id
        ),
        None,
    )


class CombatTriggeredSpellsMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        # 由 `conditions` / `spell_resolution` / `ongoing_effects` 一侧提供；
        # 这里只给 mypy 一个形状，不重复实现。
        def _condition_immunity_blocker(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            condition_id: str,
        ) -> dict[str, str] | None: ...
        def _resist_damage(
            self, target: dict[str, Any], amount: int, damage_type: str,
        ) -> tuple[int, str]: ...
        def _spell_source(
            self, effect: Any, spell: Any, spell_ref: str, actor: Any,
            slot_level: int, plan: Any, intent: Any,
        ) -> Any: ...
        def _stamp_persistent_effect(
            self, instance: Any, applied: Any, entry: Any, target: Any,
            duration_code: str, slot_level: int, spell_level: int,
        ) -> None: ...

    def _hit_spell_offer(
        self, instance, combat, actor, weapon, target_id, damage_event, intent
    ):
        if (
            actor["kind"] not in {"player", "companion"}
            or not intent.get("intent_id")
            or self._current_actor(combat) != actor["actor_id"]
        ):
            return None
        if weapon.get("ranged") or self._distance(
            combat, actor["actor_id"], target_id
        ) > int(weapon.get("range", 5)):
            return None
        decision = {
            "decision_id": f"melee-hit:{intent['intent_id']}",
            "kind": HIT_SPELL_DECISION,
            "actor_id": actor["actor_id"],
            "target_id": target_id,
            "assigned_to": actor["id"]
            if actor["kind"] == "player"
            else str(instance.gm_uid),
            "options": ["decline"],
            "damage_event": deepcopy(damage_event),
            "critical": bool(damage_event.get("critical")),
            # F34c：Eldritch Smite 只在契约武器命中后出现。这是服务端事实，
            # 不进 `_PUBLIC_DECISION_FIELDS`——客户端没有可写的口子，窗口本身
            # 就是唯一的入口（见 `_available_spells` 的同一个判据）。
            "pact_weapon": bool(weapon.get("pact_weapon")),
        }
        choices = [
            row
            for row in self._available_spells(
                instance, actor, combat.get("economy", {}), decision
            )
            if row.get("mode") == "triggered_damage"
        ]
        return decision if choices else None

    def _spell_cost_events(
        self, actor, spell, slot_level, *, spend_action=True, quickened=False,
    ):
        # 反应法术（护盾术）不占用动作经济里的动作，由调用方另记 reaction.spent。
        # Quickened Spell 把这次施法的成本从动作换成附赠动作：换的是**哪一项**，
        # 不是"多扣一项"，所以仍只有一条 action.spent。
        as_bonus = quickened or str(spell["casting_time"]).startswith("Bonus Action")
        events = [
            {
                "type": "dnd2024.action.spent",
                "actor_id": actor["actor_id"],
                "resource": "bonus_action" if as_bonus else "action",
                "amount": 1,
            }
        ] if spend_action else []
        try:
            events.extend(spell_cost_events(actor, spell, slot_level))
        except ValueError as exc:
            raise CombatIntentError(str(exc)) from exc
        return events

    def _finish_hit_spell(
        self, instance, combat, decision, rng, extra_damage=None,
    ) -> tuple[list[dict[str, Any]], int]:
        """命中落地的一切，外加**这一击总共造成多少**。

        第二个返回值不是给调用方复用事件用的：命中触发法术要判断"目标是否
        被这一击打死"，而它只看得见自己那一段额外伤害。武器伤害、尾段伤害
        与法术额外伤害都算在 `total` 里，少算任何一段都会让法术状态的施加
        条件（"目标还活着吗"）答错。
        """

        target = self._actor_view(instance, combat, decision["target_id"])
        events = [
            {
                "type": "dnd2024.decision.cleared",
                "decision_id": decision["decision_id"],
            },
        ]
        attacker_id = str(decision.get("actor_id") or "")
        events.extend(self._commit_hit_damage(
            instance, combat, decision["damage_event"], rng,
            attacker_id=attacker_id,
        ))
        events.extend(self._multiattack_mark_events(
            self._actor_view(instance, combat, attacker_id), target,
        ))
        # 这条路径同样是"命中落地"：rider（光耀/神圣/原始打击）与命中后条件
        # （震慑击、散手技巧）在直通路径由 ``_resolve_committed_hit`` 结算，
        # 决策路径若漏掉它们，会变成"有至圣斩窗口的角色悄悄少了半个特性"。
        # 第二段伤害与 stat block rider 也在这一层结算：这条路径同样是"命中
        # 落地"，它若漏掉，有至圣斩窗口的攻击就会少打一段、也少了击倒。
        tail_events, tail_damage = self._hit_tail_events(
            instance, combat, attacker_id, target, decision["damage_event"], rng,
        )
        events.extend(tail_events)
        total = int(decision["damage_event"]["amount"]) + tail_damage
        if extra_damage:
            events.append(extra_damage)
            total += int(extra_damage["amount"])
        events.extend(self._concentration_events(instance, combat, target, total, rng))
        events.extend(self._hit_condition_events(
            instance, combat, attacker_id, target, decision["damage_event"], rng,
        ))
        events.extend(self._committed_punch_and_grab_events(
            instance, combat, attacker_id, target,
            decision["damage_event"], total, rng,
        ))
        events.extend(self._held_attack_hit_events(
            instance, combat, attacker_id, target, decision["damage_event"], rng,
        ))
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, attacker_id, target, total,
        ))
        if self._last_hostile_defeated(combat, target, total):
            events.append({"type": "dnd2024.combat.ended", "reason": "victory"})
        return events, total

    def _smite_of_protection_events(
        self, actor: dict[str, Any], spell_ref: str,
    ) -> list[dict[str, Any]]:
        """Half Cover for the aura, opened by an actual Divine Smite cast.

        The trigger is the cast, not the damage: a Smite whose damage is later
        cut by resistance still happened, while a declined hit-spell decision
        never reaches this method at all.  Nothing is paid here -- the feature
        costs no Channel use and no slot of its own.

        The condition sits on the Paladin rather than on each ally, because the
        benefit is positional: it comes from the aura and therefore has to be
        re-answered whenever anyone moves.
        """

        character = self._feature_character(actor)
        if not self.features.has_feature(
            character, "smite_of_protection", owner="subclass:oath_of_devotion",
        ):
            return []
        trigger = str(self.features.feature_value(
            character, "smite_of_protection", "cover_trigger_spell_id",
            "divine_smite",
        ) or "divine_smite")
        if str(spell_ref).removeprefix("spell:") != trigger:
            return []
        actor_id = str(actor["actor_id"])
        return render_effect(
            {"condition": {"code": SMITE_OF_PROTECTION_CONDITION},
             "lifetime": {"duration": SMITE_OF_PROTECTION_DURATION}},
            target_id=actor_id, source_actor_id=actor_id,
            source=EffectSource(
                feature_id="smite_of_protection",
                order=ORDER_SMITE_OF_PROTECTION,
                extra=(
                    # 触发它的法术是这次使用的事实，不是效应本体。
                    ("source_spell_ref", spell_ref),
                    ("cover_source_feature_id", str(self.features.feature_value(
                        character, "smite_of_protection", "cover_source_feature_id",
                        "aura_of_protection",
                    ) or "aura_of_protection")),
                    ("cover_armor_class_bonus", int(self.features.feature_value(
                        character, "smite_of_protection", "cover_armor_class_bonus", 2,
                    ) or 2)),
                    ("cover_dex_save_bonus", int(self.features.feature_value(
                        character, "smite_of_protection", "cover_dex_save_bonus", 2,
                    ) or 2)),
                ),
            ),
        )

    def _triggered_spell_events(self, instance, combat, intent, rng):
        actor = self._actor_view(instance, combat, intent["actor_id"])
        decision = hit_spell_decision(combat, actor["actor_id"])
        if decision is None:
            raise CombatIntentError("this spell requires a pending melee hit")
        spell = self.spells.get(intent["spell_ref"])
        effect = self.catalog.spell_effects[intent["spell_ref"].removeprefix("spell:")]
        slot = int(intent.get("slot_level", spell["level"]))
        # S0-EFFECT1 P4b：从效果项造节点，不再直接读 `effect["damage"]`。
        _, payload_items = normalize_spell_effect(effect)
        node = damage_node_for(
            damage_item(payload_items, intent["spell_ref"]),
            upcast_damage=effect.get("upcast_damage"),
            spell=spell, slot_level=slot, actor=actor,
        )
        target = self._actor_view(instance, combat, decision["target_id"])
        # 对某些生物多打一段（至圣斩对邪魔/亡灵）读**效果项**，不读原始声明：
        # 归一器已经把两个声明键写成 `{dice, type, vs_creature_types}`，结算再
        # 直读 `effect["extra_damage"]` 就是同一件事的第二份表示——改一处、
        # 另一处静默失效。
        extra = extra_damage_item(payload_items, intent["spell_ref"])
        if extra is not None and str(target.get("creature_type") or "") in (
            extra["extra_damage"].get("vs_creature_types") or ()
        ):
            node = {
                "op": "add",
                "args": [
                    node,
                    formula_node_from_dice_formula(extra["extra_damage"]["dice"]),
                ],
            }
        if decision["critical"]:
            # 重击翻的是"树里每个骰节点的**骰数**"（固定加值不动，见
            # `double_dice_counts`）。额外伤害段在上一行刚加进去，所以翻骰必须
            # 发生在它之后——改从效果项重建会丢掉那一段。
            node = double_dice_counts(node)
        damage, rolls = roll_damage_node(node, rng)
        # 额外伤害也是伤害：抗性与免疫在**这里**就该生效，否则免疫火焰的
        # 生物照吃满这一段，而它的 tick 却减半——同一个法术的两段待遇不同。
        damage, resistance = self._resist_damage(
            target, max(0, int(damage)), str(effect.get("damage_type") or ""),
        )
        events = cast_frame_events(
            self, actor, spell, intent["spell_ref"], slot, effect,
            [decision["target_id"]],
        )
        # 施法已成事实之后才开掩蔽：无论走真槽还是免费施法都到这一步，
        # 而"拒绝命中法术决策"根本不构成一次施放。
        events.extend(self._smite_of_protection_events(actor, intent["spell_ref"]))
        extra_event: dict[str, Any] = {
            "type": "resource.changed",
            "resource": "hp",
            "target_id": decision["target_id"],
            "delta": -damage,
            "amount": damage,
            "damage_type": effect["damage_type"],
            "critical": decision["critical"],
            "rolls": rolls,
        }
        if resistance:
            extra_event["resisted"] = True
            extra_event["resistance"] = resistance
        # 提前终止（"施法即结束"）不在这里结算：`cast_frame_events` 已经发过
        # 一次，同一个触发再发一遍会把刚开的专注连同它的状态一起收掉。
        landed, total_dealt = self._finish_hit_spell(
            instance, combat, decision, rng, extra_event,
        )
        events.extend(landed)
        # S0-SP8：命中触发法术也可以留下一条持续状态（灼热斩的"还在烧"）。
        # 位置在伤害之后：原文是"额外 1d6，然后其每个回合开始再 1d6"，状态
        # 不是伤害的前置条件。
        #
        # 两个前提都用**这一击的总和**判断：`total_dealt` 含武器伤害、尾段伤害
        # 与法术那一段，用自己那 1d6 去扣血会把"武器已经打死"误判成"还活着"，
        # 尸体上就会挂一条一分钟的燃烧。
        condition = str(effect.get("condition") or "")
        if effect.get("condition_optional") and not intent.get("spell_apply_condition"):
            # "you can give" 是可选：不选就不落。前端本片没有开关，默认不施加，
            # 由 GM/API 显式声明——替玩家默认倒地比不倒地更偏离原文。
            condition = ""
        size_limit = str(effect.get("condition_size_at_most") or "")
        if condition and size_limit and not size_at_most(
            str(target.get("size") or ""), size_limit,
        ):
            # Gargantuan 只是不倒地，伤害照常；没有 size 的目标按未知处理
            # （`size_at_most` 的既有语义：未知一律 False）。
            condition = ""
        if condition and int(target.get("hp", 0) or 0) - total_dealt > 0:
            blocker = self._condition_immunity_blocker(
                instance, combat, target, condition,
            )
            if blocker is not None:
                # 免疫的是条件的落地，不是这一击的伤害。没有豁免事件可挂，
                # 所以用 message 留痕——与 `spell_resolution` 同一句文案。
                scope = str(blocker.get("scope") or "")
                events.append({
                    "type": "dnd2024.combat.message",
                    "target_id": str(target["actor_id"]),
                    "text": f"{condition} has no effect on this creature",
                    "condition": condition,
                    "blocked_condition": condition,
                    ("blocked_by_aura" if scope == "aura" else "blocked_by_feature"): {
                        key: value for key, value in blocker.items() if key != "scope"
                    },
                })
            else:
                source = self._spell_source(
                    effect, spell, intent["spell_ref"], actor, slot, None, intent,
                )
                for item in normalize_spell_effect(effect)[1]:
                    if "condition" not in item:
                        continue
                    rendered_from = len(events)
                    events.extend(render_effect(
                        item, target_id=str(target["actor_id"]),
                        source_actor_id=str(actor["actor_id"]), source=source,
                        present_conditions=target.get("conditions") or (),
                    ))
                    # 到期时钟（十轮的寿命）与付款骰子都要在渲染之后贴：渲染器
                    # 只认目录声明的通用形状，"这目标、这一次施放"是这一层的。
                    for rendered in events[rendered_from:]:
                        if (
                            isinstance(rendered, dict)
                            and rendered.get("type") == "condition.applied"
                        ):
                            self._stamp_persistent_effect(
                                instance, rendered,
                                self.catalog.effects.get(str(rendered["condition"])) or {},
                                target, str(rendered.get("duration") or ""), slot,
                                int(spell["level"]),
                            )
        return events

    def _automatic_hit_spell(self, instance, combat, decision, version):
        kind, raw_id = actor_kind(decision["actor_id"])
        if kind == "player" and not is_ai_controlled(instance, raw_id):
            return None
        actor = self._actor_view(instance, combat, decision["actor_id"])
        spells = [
            row
            for row in self._available_spells(
                instance, actor, combat.get("economy", {}), decision
            )
            if row["mode"] == "triggered_damage"
        ]
        base = {
            "intent_id": f"auto:hit-spell:{version}:{decision['decision_id']}",
            "expected_version": version,
            "submitted_by": str(instance.gm_uid),
            "actor_id": actor["actor_id"],
        }
        if not spells:
            return {
                **base,
                "type": "decision.resolve",
                "decision_id": decision["decision_id"],
                "option": "decline",
            }
        spell = spells[0]
        return {
            **base,
            "type": "cast_spell",
            "spell_ref": spell["spell_ref"],
            "target_id": decision["target_id"],
            "slot_level": spell["available_slot_levels"][0],
        }
