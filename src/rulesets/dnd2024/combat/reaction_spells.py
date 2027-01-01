"""Being-hit reaction spells (Shield), owned by the D&D combat authority.

When an attack roll hits a party actor who can cast a ``reaction_defense``
spell, the attack roll and its damage are rolled once and held in a pending
decision assigned to the defender. Casting spends the defender's reaction and
a slot (or a free feat cast), applies the AC bonus condition, and re-checks the
same attack total against the raised AC; declining applies the held damage.
Clients never supply the attack total, the AC, or the damage.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.features.resources import resource_state
from .effect_items import (
    ORDER_SUSTAINED,
    ORDER_WARDING,
    EffectSource,
    render_effect,
)
from .action_economy import reaction_gate_reason
from .check_modes import (
    apply_damage_roll_penalty, condition_check_bonus_rolls,
    condition_check_penalty_rolls, condition_flags,
)
from .revive_penalty import penalized_total
from .primitives import (
    CombatIntentError,
    NDM_DICE_RE,
    actor_kind,
    enemy_actor,
    player_actor as _player_actor,
    weapon_attack_is_ranged,
)
from ..spells.casting import free_cast_resource
from ..spells.sources import actor_spell_source


HIT_REACTION_DECISION = "hit_reaction_spell"
COUNTER_SPELL_DECISION = "counter_spell"

#: 拨挡的减伤公式与增量都要是纯 NdM / 正整数，缺一项就不提供这条反应。
_DEFLECT_DICE_RE = NDM_DICE_RE

#: 挂在伤害事件上的"后续还要结算的东西"。它们尚未掷定，所以"减到 0"
#: 只在这一次伤害本身就是全部伤害时才成立。
_CARRYING_TAIL_KEYS = frozenset({
    "hit_riders", "extra_damage_parts", "brutal_strike_effects",
    "weapon_crit_riders",
})


def attack_is_ranged(
    weapon: dict[str, Any], distance: int | None = None,
) -> bool:
    """Whether this attack counts as ranged for the reaction windows.

    Both reaction decisions depend on it: a monster's Parry only blocks a melee
    attack, and Deflect Attacks redirects farther when the original attack was
    ranged.  The question is delegated to the single
    :func:`primitives.weapon_attack_is_ranged` classification (S0-RG2/RG3), so
    stat-block bows without a ``ranged`` flag, dual-form stat-block attacks and
    thrown melee weapons are answered exactly as the close-combat gate and the
    hit riders answer them: a thrown dagger past its reach is ranged, while a
    dagger fight in reach stays melee.  ``distance=None`` fails closed to the
    in-hand form for the dual-form weapons.
    """

    return weapon_attack_is_ranged(weapon, distance)

# 受击反应特性效果注册表：条目 = 参数名 + 声明的效果种类。
# 注册表之外不存在硬编码特性分支；新受击反应特性 = 注册表行 + 目录声明。
REACTION_FEATURE_EFFECTS: dict[str, dict[str, Any]] = {
    "uncanny_dodge": {
        "effect_kind": "damage_multiplier",
        "parameter": "damage_multiplier",
        "requires_sight": True,
    },
    # Hunter 15：与 Uncanny Dodge 是同一种运算（把这一次伤害按倍率缩放），
    # 区别只在它额外买下"同类型伤害直到本回合结束"，那一半由条件承担。
    "superior_hunters_defense": {
        "effect_kind": "damage_multiplier",
        "parameter": "damage_multiplier",
        "requires_sight": False,
        # 花掉倍率之后要在自己身上留一个持续抗性；没有这一项的特性和
        # Uncanny Dodge 一样只影响本次伤害。
        "sustained_condition": "hunters_defense",
    },
    "retaliation": {
        "effect_kind": "counterattack",
        "parameter": "counterattack_range",
        "requires_sight": False,
    },
    # Monk：把这一次攻击的伤害按固定值压下去，压到 0 之后还能花 Focus 打回去。
    # 13 级的 Deflect Energy 不是第二条实现——它只把伤害类型门禁放宽到任意类型，
    # 所以这里存"谁来放宽"，代码用变量而不是字面量去问特性。
    "deflect_attacks": {
        "effect_kind": "damage_reduction",
        "parameter": "reduction_dice",
        "requires_sight": False,
        "widens_to_all_types": "deflect_energy",
        "level_class": "class:monk",
    },
}


def effective_armor_class(
    target: dict[str, Any], registry: Mapping[str, Any] | None = None,
) -> int:
    """AC after the defensive spell conditions currently on the target.

    Three kinds of contribution, applied in the order the rules do:

    * **基础 AC 替换** (``mage_armor`` "base AC becomes 13 plus Dex") 先替换
      基础值，所以 ``shield_of_faith`` +2 与 ``shield`` +5 照常叠加；
    * **加值** (``shield_of_faith`` +2, ``shield`` +5) 叠在（可能已被替换的）
      基础 AC 上；
    * **最终下限** (``barkskin`` "AC cannot be less than 17") 在加值之后取
      较高者——基础 12 + 圣佑 +2 仍是 17，而不是 19。

    三种贡献都在施加时按目标算成一个数字写进实例（``armor_class_base_min`` /
    ``armor_class_min`` / ``armor_class_bonus``），所以这里读实例、不认状态名。
    ``registry`` 只服务盖章之前写下的旧存档：实例上没有 ``armor_class_bonus``
    时回查一次声明（S0-MV S1 之前的状态没有这个字段），新实例永远走实例值。
    """

    conditions = target.get("conditions") or {}
    bonus = 0
    for condition_id, row in conditions.items():
        if not isinstance(row, dict):
            continue
        value = row.get("armor_class_bonus")
        if not isinstance(value, int) or isinstance(value, bool):
            value = ((registry or {}).get(str(condition_id)) or {}).get("armor_class_bonus")
        if isinstance(value, int) and not isinstance(value, bool):
            bonus += value
    raw_unarmored_bonus = target.get("unarmored_ac_bonus")
    unarmored_item_bonus = (
        raw_unarmored_bonus
        if isinstance(raw_unarmored_bonus, int)
        and not isinstance(raw_unarmored_bonus, bool)
        and raw_unarmored_bonus > 0
        else 0
    )
    base = int(target["armor_class"]) - unarmored_item_bonus
    # Mage Armor replaces the unarmored base AC before item and spell bonuses land.
    for row in conditions.values():
        if not isinstance(row, dict):
            continue
        floor = row.get("armor_class_base_min")
        if isinstance(floor, int) and not isinstance(floor, bool) and floor > base:
            base = floor
    result = base + unarmored_item_bonus + bonus
    # Barkskin floors the *final* AC: bonuses cannot lift the wearer past it.
    for row in conditions.values():
        if not isinstance(row, dict):
            continue
        floor = row.get("armor_class_min")
        if isinstance(floor, int) and not isinstance(floor, bool) and floor > result:
            result = floor
    return result


class CombatReactionSpellsMixin:
    __slots__ = ()

    def _reaction_eligible(
        self, combat: dict[str, Any], actor: dict[str, Any], *,
        opportunity: bool = False, require_budget: bool = True,
    ) -> bool:
        """Whether ``actor`` may spend a reaction right now.

        Shared by reaction spells, hit-triggered features, counterspell,
        and opportunity attacks so every reaction path enforces the same
        HP / reaction-budget / incapacitated / reaction-blocked boundary at
        both window creation and final resolution.

        ``opportunity`` narrows the stop list to "no Opportunity Attacks".
        Two rules say exactly that -- Staggering Blow and Shocking Grasp -- and
        they do not take Shield or Counterspell away from the target.  Using
        one condition for both strengths made those two features stronger than
        the sentence they came from (S0-F15 §4.3.3), so the narrow block has
        its own code and only the opportunity-attack path reads it.

        ``require_budget`` is ``False`` only where no turn economy exists:
        out-of-combat Power Word Heal lets a prone target stand without a
        combat reaction pool, while the remaining eligibility gates stay.
        """

        return reaction_gate_reason(
            combat, actor, self.catalog.conditions,
            opportunity=opportunity, require_budget=require_budget,
        ) is None

    def _reaction_spell_choices(
        self, combat: dict[str, Any], defender: dict[str, Any],
    ) -> list[dict[str, Any]]:
        if defender["kind"] not in {"player", "companion"}:
            return []
        # 未受训护甲禁止一切施法，受击反应施法同样被挡。
        if bool((defender.get("armor_training") or {}).get("untrained_armor_worn")):
            return []
        if "shield" in defender["conditions"]:
            return []
        if not self._reaction_eligible(combat, defender):
            return []
        if "rage" in defender["conditions"]:
            return []
        if condition_flags(
            self.catalog.conditions, defender.get("conditions") or {},
        )["blocks_spellcasting"]:
            return []
        choices = []
        for ref in defender["spell_refs"]:
            source = actor_spell_source(defender, ref)
            spell = self.spells.get(ref, source=source)
            effect = self.catalog.spell_effect(ref, source=source)
            if spell is None or effect is None or effect["mode"] != "reaction_defense":
                continue
            slots = [
                int(level) for level, count in defender["slots"].items()
                if int(count) > 0 and int(level) >= int(spell["level"])
            ]
            if free_cast_resource(defender, ref, int(spell["level"])):
                slots.append(0)
            if slots:
                choices.append({
                    "spell_ref": ref, "name": spell["name"], "level": spell["level"],
                    "mode": effect["mode"], "available_slot_levels": sorted(slots),
                    "armor_class_bonus": int(effect["armor_class_bonus"]),
                })
        return choices

    def _enemy_reaction_choices(
        self, combat: dict[str, Any], defender: dict[str, Any], *, ranged: bool = False,
    ) -> list[dict[str, Any]]:
        """S0-MM6：stat block 自带的反应（目前只有 Parry）。

        与角色侧共用同一个反应额度与同一个"已花"判据，所以一只怪不可能既
        Parry 又用别的反应。
        """

        if defender["kind"] != "enemy" or ranged:
            # SRD：Parry 挡的是"one melee attack"。远程攻击不提供这一项。
            return []
        if "shield" in defender["conditions"]:
            return []
        # 规则要求"能看见攻击者"。敌人侧没有视野模型，用条件层能表达的部分
        # 兜住：目盲 / 失能 / 昏迷时不提供。这是 fail closed 的一半，另一半
        # （黑暗中看不见、手持武器）登记为未建模。
        if {"blinded", "incapacitated", "unconscious", "dead"} & set(defender["conditions"]):
            return []
        if not self._reaction_eligible(combat, defender):
            return []
        proficiency = int(defender.get("proficiency_bonus", 0) or 0)
        choices: list[dict[str, Any]] = []
        for row in defender.get("reactions") or []:
            if not isinstance(row, dict) or str(row.get("kind") or "") != "ac_bonus":
                continue
            declared = row.get("bonus")
            # 印刷值是固定数字时照原文用；写 ``proficiency`` 才去读 PB。
            # SRD 里七只 Parry 的数字恰好都等于 PB，但规则该按原文走。
            if isinstance(declared, int) and not isinstance(declared, bool):
                bonus = declared
            elif declared == "proficiency":
                bonus = proficiency
            else:
                continue
            if bonus <= 0:
                continue
            choices.append({
                "kind": "parry", "reaction_id": str(row.get("id") or ""), "bonus": bonus,
            })
        return choices

    def _reaction_feature_choices(
        self, combat: dict[str, Any], defender: dict[str, Any],
        attacker: dict[str, Any] | None = None,
        damage_event: dict[str, Any] | None = None,
        next_decision: dict[str, Any] | None = None,
        ranged: bool = False,
    ) -> list[dict[str, Any]]:
        """Class features the defender may spend their reaction on when hit.

        The reaction budget and the "already reacted" guards are the same ones
        the reaction-spell path uses: both consume ``combat["reactions"]``, so a
        character can never react twice in the same round through two paths.
        Ownership comes from the feature boundary (class level), never from a
        localized name.

        Effects come from :data:`REACTION_FEATURE_EFFECTS`; every entry reads
        its own parameter and applies its own guards.  A damage multiplier
        changes the landed damage, so it needs to see the attack; a
        counterattack happens after the damage landed and needs the attacker
        within its declared range plus a positive amount.  Missing or invalid
        parameters fail closed (the choice is simply not offered).
        """

        if defender["kind"] not in {"player", "companion"}:
            return []
        if "shield" in defender["conditions"]:
            return []
        if not self._reaction_eligible(combat, defender):
            return []
        choices: list[dict[str, Any]] = []
        character = self._feature_character(defender)
        for feature_id, effect in REACTION_FEATURE_EFFECTS.items():
            if not self.features.has_feature(character, feature_id):
                continue
            value = self.features.feature_value(
                character, feature_id, effect["parameter"], 0,
            )
            if effect["effect_kind"] == "damage_multiplier":
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not 0 < float(value) < 1
                ):
                    continue
            elif effect["effect_kind"] == "counterattack":
                if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                    continue
                if attacker is None or damage_event is None or next_decision is not None:
                    # 反击的前提是伤害已经落地：挂起的后续命中触发法术意味着
                    # 这份伤害还没有结算，此时不产出反击条目（时序矛盾）。
                    continue
                if int(damage_event.get("amount", 0) or 0) <= 0:
                    # 没有造成伤害就不触发（例如全额抗性后归零）。
                    continue
                if self._distance(
                    combat, defender["actor_id"], attacker["actor_id"],
                ) > int(value):
                    continue
            elif effect["effect_kind"] == "damage_reduction":
                reduced = self._damage_reduction_choice(
                    character, feature_id, effect, damage_event, ranged,
                )
                if reduced is None:
                    continue
                choices.append(reduced)
                continue
            else:  # pragma: no cover - the registry is closed
                continue
            if effect.get("requires_sight"):
                if "blinded" in defender["conditions"]:
                    continue
                if attacker is not None and "invisible" in (attacker.get("conditions") or {}):
                    continue
            choice: dict[str, Any] = {
                "feature_id": feature_id,
                "name": self.features.catalog.label(
                    feature_id, feature_id.replace("_", " ").title(),
                ),
                "mode": "reaction_defense",
                "effect_kind": effect["effect_kind"],
            }
            if effect["effect_kind"] == "damage_multiplier":
                choice["damage_multiplier"] = float(value)
                if effect.get("sustained_condition"):
                    choice["sustained_condition"] = str(effect["sustained_condition"])
            else:
                choice["counterattack_range"] = int(value)
            choices.append(choice)
        choices.extend(self._species_reaction_choices(
            combat, character, defender, attacker, damage_event,
        ))
        return choices

    @staticmethod
    def _declared_class_level(character: dict[str, Any], class_ref: str) -> int:
        """Levels in one class, not the character's total.

        Deflect's reduction scales with *Monk* level; a multiclass character
        would take a bigger reduction if this returned the sum.
        """

        build = (character or {}).get("build") or {}
        for row in build.get("class_levels") or []:
            if isinstance(row, dict) and str(row.get("class_ref") or "") == class_ref:
                return int(row.get("level", 0) or 0)
        return 0

    def _damage_reduction_choice(
        self, character: dict[str, Any], feature_id: str, effect: dict[str, Any],
        damage_event: dict[str, Any] | None, ranged: bool,
    ) -> dict[str, Any] | None:
        """The Deflect Attacks entry, or nothing when this hit cannot be deflected.

        Fails closed on every missing parameter: a reduction formula that is not
        ``NdM`` would otherwise be rolled as zero and silently make the reaction
        useless instead of refusing it.
        """

        if damage_event is None:
            return None
        if int(damage_event.get("amount", 0) or 0) <= 0:
            return None
        damage_type = str(damage_event.get("damage_type") or "")
        allowed = self.features.feature_value(
            character, feature_id, "deflect_damage_types", [],
        )
        if not (damage_type and isinstance(allowed, list) and damage_type in allowed):
            widener = str(effect.get("widens_to_all_types") or "")
            widened = bool(widener) and self.features.has_feature(character, widener) and (
                self.features.feature_value(
                    character, widener, "deflect_all_damage_types", False,
                ) is True
            )
            if not widened:
                return None
        dice = self.features.feature_value(character, feature_id, "reduction_dice", "")
        if not isinstance(dice, str) or not _DEFLECT_DICE_RE.match(dice):
            return None
        level = self._declared_class_level(
            character, str(effect.get("level_class") or ""),
        )
        return {
            "feature_id": feature_id,
            "name": self.features.catalog.label(
                feature_id, feature_id.replace("_", " ").title(),
            ),
            "mode": "reaction_defense",
            "effect_kind": "damage_reduction",
            "reduction_dice": dice,
            "reduction_ability": str(self.features.feature_value(
                character, feature_id, "reduction_ability", "dex",
            )),
            "reduction_level_scale": int(self.features.feature_value(
                character, feature_id, "reduction_level_scale", 0,
            ) or 0),
            "class_level": level,
            "redirect": {
                "focus_cost": int(self.features.feature_value(
                    character, feature_id, "redirect_focus_cost", 0,
                ) or 0),
                "dice_count": int(self.features.feature_value(
                    character, feature_id, "redirect_dice_count", 0,
                ) or 0),
                "ability": str(self.features.feature_value(
                    character, feature_id, "redirect_ability", "dex",
                )),
                "range": int(self.features.feature_value(
                    character, feature_id,
                    "redirect_range_ranged_ft" if ranged else "redirect_range_melee_ft",
                    0,
                ) or 0),
                "requires_total_cover": self.features.feature_value(
                    character, feature_id, "redirect_requires_total_cover", True,
                ) is True,
                "damage_type": damage_type,
            },
        }

    def _hit_reaction_offer(
        self, instance: Any, combat: dict[str, Any], attacker: dict[str, Any],
        defender: dict[str, Any], check: dict[str, Any], damage_event: dict[str, Any],
        intent: dict[str, Any], next_decision: dict[str, Any] | None = None,
        ranged: bool = False,
    ) -> dict[str, Any] | None:
        if attacker.get("side") == defender.get("side"):
            return None
        spells = self._reaction_spell_choices(combat, defender)
        features = self._reaction_feature_choices(
            combat, defender, attacker, damage_event, next_decision, ranged=ranged,
        )
        if any(
            row.get("source_kind") == "species"
            and row.get("effect_kind") in {"damage_reduction", "retaliate_damage"}
            for row in features
        ):
            from .species_effects import mark_species_reaction_handled

            mark_species_reaction_handled(damage_event)
            if isinstance(next_decision, dict):
                mark_species_reaction_handled(next_decision)
        parry = self._enemy_reaction_choices(combat, defender, ranged=ranged)
        if not spells and not features and not parry:
            return None
        kind, raw_id = actor_kind(defender["actor_id"])
        human = kind == "player" and not is_ai_controlled(instance, raw_id)
        source = str(intent.get("intent_id") or f"{attacker['actor_id']}:{combat.get('round', 0)}")
        attack_total = int(check["total"])
        armor_class = int(check["target"])
        is_critical = bool(check["critical"])
        damage_amount = int(damage_event.get("amount", 0) or 0)
        spell_previews = [
            {
                "spell_ref": str(s.get("spell_ref") or ""),
                "new_ac": armor_class + int(s.get("armor_class_bonus", 0) or 0),
                "blocks_hit": (int(check.get("natural", 0) or 0) != 20) and (attack_total < armor_class + int(s.get("armor_class_bonus", 0) or 0)),
            }
            for s in spells
        ]
        feature_previews: list[dict[str, Any]] = []
        for f in features:
            preview_item: dict[str, Any] = {
                "feature_id": str(f.get("feature_id") or ""),
                "effect_kind": str(f.get("effect_kind") or "damage_multiplier"),
            }
            mult = f.get("damage_multiplier")
            if mult is not None:
                mult_val = float(mult)
                preview_item["damage_multiplier"] = mult_val
                preview_item["reduced_damage"] = int(damage_amount * mult_val)
            elif f.get("reduction_dice"):
                preview_item["reduction_dice"] = str(f.get("reduction_dice"))
            if f.get("retaliate_dice"):
                preview_item["retaliate_dice"] = str(f.get("retaliate_dice"))
                preview_item["retaliate_damage_type"] = str(
                    f.get("retaliate_damage_type") or "",
                )
            if f.get("source_kind"):
                preview_item["source_kind"] = str(f.get("source_kind"))
            if f.get("resource_id"):
                preview_item["resource_id"] = str(f.get("resource_id"))
            feature_previews.append(preview_item)
        return {
            "decision_id": f"hit-reaction:{source}:{defender['actor_id']}",
            "kind": HIT_REACTION_DECISION,
            "actor_id": defender["actor_id"],
            "attacker_id": attacker["actor_id"],
            "assigned_to": raw_id if human else str(getattr(instance, "gm_uid", "") or ""),
            "options": [
                *(["cast"] if spells else []), *(["feature"] if features else []),
                *(["parry"] if parry else []), "decline",
            ],
            "attack_total": attack_total,
            "armor_class": armor_class,
            "critical": is_critical,
            "natural": int(check.get("natural", 0) or 0),
            "damage_event": deepcopy(damage_event),
            "outcome_preview": {
                "attack_total": attack_total,
                "armor_class": armor_class,
                "critical": is_critical,
                "damage_amount": damage_amount,
                "spells": spell_previews,
                "features": feature_previews,
            },
            # 拨挡的重定向要看原攻击是近战还是远程（5 尺 / 60 尺）。窗口建立
            # 时知道、结算时也必须拿到同一个答案，所以存在决策里。
            "attack_ranged": bool(ranged),
            "spells": spells,
            "features": features,
            "parry": parry[0] if parry else None,
            # A hit-triggered spell (for example Divine Smite) is offered only
            # after the defender has had the reaction opportunity.
            "next_decision": deepcopy(next_decision) if next_decision else None,
        }

    def _validate_hit_reaction(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any],
    ) -> None:
        option = intent.get("option")
        if option == "redirect":
            self._validate_redirect(instance, combat, decision, intent)
            return
        if option == "parry":
            defender = self._actor_view(instance, combat, str(decision["actor_id"]))
            choices = self._enemy_reaction_choices(
                combat, defender, ranged=bool(decision.get("attack_ranged")),
            )
            if not choices:
                raise CombatIntentError("this creature cannot parry this attack")
            return
        if option not in {"cast", "feature"}:
            return
        defender = self._actor_view(instance, combat, str(decision["actor_id"]))
        if option == "cast":
            choice = next(
                (
                    row for row in self._reaction_spell_choices(combat, defender)
                    if row["spell_ref"] == intent.get("spell_ref")
                ),
                None,
            )
            if choice is None:
                raise CombatIntentError("this reaction spell is not available")
            slot_level = intent.get("slot_level", choice["available_slot_levels"][0])
            if isinstance(slot_level, bool) or slot_level not in choice["available_slot_levels"]:
                raise CombatIntentError("the selected spell slot is not available")
            return
        attacker = self._actor_view(instance, combat, str(decision["attacker_id"]))
        choice = next(
            (
                row for row in self._reaction_feature_choices(
                    combat, defender, attacker,
                    decision.get("damage_event"), decision.get("next_decision"),
                    # 结算时重建同一份选项：近战还是远程必须与建窗时一致，
                    # 否则重定向的范围会在两次校验之间漂移。
                    ranged=bool(decision.get("attack_ranged")),
                )
                if row["feature_id"] == intent.get("feature_id")
            ),
            None,
        )
        if choice is None:
            raise CombatIntentError("this reaction feature is not available")

    def _finish_hit_reaction(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        defender_id = str(decision["actor_id"])
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared", "decision_id": decision["decision_id"],
            "option": intent["option"],
        }]
        armor_class = int(decision["armor_class"])
        if intent["option"] == "parry":
            # S0-MM6：Parry 只做一件事——把这一次命中改判。它不改伤害数值，
            # 所以不能走"减伤"那条路：落空就是没有伤害事件。
            parry = decision.get("parry") or {}
            bonus = int(parry.get("bonus") or 0)
            if bonus <= 0:
                raise CombatIntentError("this creature has no parry bonus")
            events.append({
                "type": "dnd2024.reaction.spent", "actor_id": defender_id,
                "reason": "parry",
            })
            armor_class += bonus
            hit = int(decision.get("natural", 0) or 0) == 20 or int(
                decision["attack_total"]
            ) >= armor_class
            events.append({
                "type": "check.resolved", "kind": "reaction_defense",
                "actor_id": str(decision["attacker_id"]), "target_id": defender_id,
                "reaction_id": str(parry.get("reaction_id") or "parry"),
                "total": int(decision["attack_total"]), "target": armor_class,
                "success": hit, "critical": bool(decision.get("critical")),
            })
            if not hit:
                return events
            # 仍然命中：后续结算必须与普通命中路径一致，否则命中触发法术、
            # 第二段伤害、rider、击杀触发都会被这一分支静默吞掉。
            next_decision = decision.get("next_decision")
            if isinstance(next_decision, dict):
                events.append({"type": "dnd2024.decision.pending", **deepcopy(next_decision)})
                return events
            damage_event = deepcopy(decision.get("damage_event") or {})
            events.extend(self._commit_hit_damage(
                instance, combat, damage_event, rng,
                attacker_id=str(decision["attacker_id"]),
            ))
            defender = self._actor_view(instance, combat, defender_id)
            events.extend(self._multiattack_mark_events(
                self._actor_view(instance, combat, str(decision["attacker_id"])), defender,
            ))
            tail_events, tail_damage = self._hit_tail_events(
                instance, combat, str(decision["attacker_id"]), defender, damage_event, rng,
            )
            events.extend(tail_events)
            total = int(damage_event.get("amount", 0) or 0) + tail_damage
            events.extend(self._committed_punch_and_grab_events(
                instance, combat, str(decision["attacker_id"]), defender,
                damage_event, total, rng,
            ))
            events.extend(self._concentration_events(instance, combat, defender, total, rng))
            events.extend(self._enemy_zero_hp_feature_events(
                instance, combat, str(decision["attacker_id"]), defender, total,
            ))
            events.extend(self._ability_settled_hit_rule_events(
                instance, combat, events, rng,
                attacker_id=str(decision["attacker_id"]), target_id=defender_id,
                melee=not bool(decision.get("attack_ranged")),
            ))
            return events
        if intent["option"] == "redirect":
            events.extend(self._finish_redirect(
                instance, combat, decision, intent, rng,
            ))
            return events
        if intent["option"] == "feature":
            choice = next(
                row for row in decision["features"]
                if row["feature_id"] == str(intent["feature_id"])
            )
            if str(choice.get("effect_kind") or "") == "counterattack":
                return self._counterattack_events(
                    instance, combat, decision, rng, events,
                )
            if str(choice.get("effect_kind") or "") == "retaliate_damage":
                return self._retaliate_damage_events(
                    instance, combat, decision, choice, events, rng,
                )
            if str(choice.get("effect_kind") or "") == "damage_reduction":
                return self._damage_reduction_events(
                    instance, combat, decision, choice, events, rng,
                )
            events.append({
                "type": "dnd2024.reaction.spent", "actor_id": defender_id,
                "reason": "reaction_feature",
            })
            damage_event = deepcopy(decision["damage_event"])
            amount = int(int(damage_event["amount"]) * float(choice["damage_multiplier"]))
            # 有些倍率特性还买下"同类型伤害直到本回合结束"：那是条件，不是第二条
            # 结算路径，所以在这里补一次 condition.applied 就够了。
            sustained = str(choice.get("sustained_condition") or "")
            if sustained:
                damage_type = str(damage_event.get("damage_type") or "")
                events.extend(render_effect(
                    {"condition": {"code": sustained},
                     "lifetime": {"duration": "turn"}},
                    target_id=defender_id, source_actor_id=defender_id,
                    source=EffectSource(
                        feature_id=str(choice["feature_id"]),
                        order=ORDER_SUSTAINED,
                        # 抗性列表总是出现（可为空），它是这条被买下的
                        # "同类型伤害"声明的一部分。
                        extra=((
                            "resist_damage_types", [damage_type] if damage_type else [],
                        ),),
                    ),
                ))
            next_decision = decision.get("next_decision")
            if isinstance(next_decision, dict):
                next_decision = deepcopy(next_decision)
                held = next_decision.get("damage_event")
                if isinstance(held, dict):
                    # 后续命中触发法术（如至圣斩）持有同一份基础伤害；
                    # 减半必须发生在它被结算之前，否则半伤会丢失。
                    held["amount"] = amount
                    held["delta"] = -amount
                events.append({"type": "dnd2024.decision.pending", **next_decision})
                return events
            damage_event["amount"] = amount
            damage_event["delta"] = -amount
            events.extend(self._commit_hit_damage(
                instance, combat, damage_event, rng,
                attacker_id=str(decision["attacker_id"]),
            ))
            defender = self._actor_view(instance, combat, defender_id)
            events.extend(self._multiattack_mark_events(
                self._actor_view(instance, combat, str(decision["attacker_id"])), defender,
            ))
            # 半伤类反应压的是"这次攻击的伤害"，因此第二段与 rider 同样按
            # 同一倍率缩放——只压主伤害会让"减半"变成"减了一部分"。
            tail_events, tail_damage = self._hit_tail_events(
                instance, combat, str(decision["attacker_id"]), defender,
                damage_event, rng, multiplier=float(choice["damage_multiplier"]),
            )
            events.extend(tail_events)
            total = amount + tail_damage
            events.extend(self._committed_punch_and_grab_events(
                instance, combat, str(decision["attacker_id"]), defender,
                damage_event, total, rng,
            ))
            events.extend(self._concentration_events(instance, combat, defender, total, rng))
            events.extend(self._enemy_zero_hp_feature_events(
                instance, combat, str(decision["attacker_id"]), defender, total,
            ))
            events.extend(self._ability_settled_hit_rule_events(
                instance, combat, events, rng,
                attacker_id=str(decision["attacker_id"]), target_id=defender_id,
                melee=not bool(decision.get("attack_ranged")),
            ))
            return events
        if intent["option"] == "cast":
            from ..spells.wish import wish_stress_tail_events

            defender = self._actor_view(instance, combat, defender_id)
            # 施放反应法术同样是一条 "spell_cast" 触发：被隐形术保护的防御者
            # 用护盾术反击时会终止自己的隐形术。
            cast_events: list[dict[str, Any]] = list(
                self._spell_end_trigger_events(defender, "spell_cast")
            )
            spell_ref = str(intent["spell_ref"])
            source = actor_spell_source(defender, spell_ref)
            spell = self.spells.get(spell_ref, source=source)
            effect = self.catalog.spell_effect(spell_ref, source=source)
            if spell is None or effect is None:
                raise CombatIntentError("reaction spell is no longer available")
            choice = next(
                row for row in decision["spells"] if row["spell_ref"] == spell_ref
            )
            slot_level = int(intent.get("slot_level", choice["available_slot_levels"][0]))
            bonus = int(effect["armor_class_bonus"])
            cast_events.append({
                "type": "dnd2024.reaction.spent", "actor_id": defender_id,
                "reason": "reaction_spell",
            })
            cast_events.extend(self._spell_cost_events(defender, spell, slot_level, spend_action=False))
            cast_events.append({
                "type": "dnd2024.spell.cast", "actor_id": defender_id, "spell_ref": spell_ref,
                "slot_level": slot_level, "target_ids": [defender_id],
            })
            cast_events.extend(render_effect(
                {"condition": {"code": str(effect["condition"])},
                 "lifetime": {
                     "duration": str(effect.get("condition_duration") or ""),
                 }},
                target_id=defender_id, source_actor_id=defender_id,
                source=EffectSource(order=ORDER_WARDING, extra=(
                    ("armor_class_bonus", bonus),
                )),
            ))
            events.extend(cast_events)
            events.extend(wish_stress_tail_events(
                self, instance, combat, defender, cast_events,
                slot_level=slot_level, base_level=int(spell.get("level") or 0), rng=rng,
            ))
            armor_class += bonus
            hit = int(decision.get("natural", 0) or 0) == 20 or int(decision["attack_total"]) >= armor_class
            events.append({
                "type": "check.resolved", "kind": "reaction_defense",
                "actor_id": str(decision["attacker_id"]), "target_id": defender_id,
                "spell_ref": spell_ref, "total": int(decision["attack_total"]),
                "target": armor_class, "success": hit,
                "critical": bool(decision.get("critical")),
            })
            if not hit:
                return events
        if isinstance(decision.get("redirect"), dict):
            # 重定向窗口被放弃：这次攻击的伤害**已经在第一段被减到 0**，反应
            # 也已经花掉。走到下面的"提交基础伤害"会把原始伤害重新打一次。
            return events
        next_decision = decision.get("next_decision")
        if isinstance(next_decision, dict):
            events.append({"type": "dnd2024.decision.pending", **deepcopy(next_decision)})
            return events
        # Shield 没有改变结果（或只是被放弃）：命中成立，最终提交基础伤害，
        # 连同延迟记录的特性使用。
        damage_event = deepcopy(decision["damage_event"])
        events.extend(self._commit_hit_damage(
            instance, combat, damage_event, rng,
            attacker_id=str(decision.get("attacker_id") or ""),
        ))
        defender = self._actor_view(instance, combat, defender_id)
        events.extend(self._multiattack_mark_events(
            self._actor_view(instance, combat, str(decision["attacker_id"])), defender,
        ))
        tail_events, tail_damage = self._hit_tail_events(
            instance, combat, str(decision["attacker_id"]), defender,
            damage_event, rng,
        )
        events.extend(tail_events)
        total = int(damage_event["amount"]) + tail_damage
        events.extend(self._committed_punch_and_grab_events(
            instance, combat, str(decision["attacker_id"]), defender,
            damage_event, total, rng,
        ))
        events.extend(self._concentration_events(instance, combat, defender, total, rng))
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, str(decision["attacker_id"]), defender, total,
        ))
        events.extend(self._ability_settled_hit_rule_events(
            instance, combat, events, rng,
            attacker_id=str(decision["attacker_id"]), target_id=defender_id,
            melee=not bool(decision.get("attack_ranged")),
        ))
        return events

    def _damage_reduction_events(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        choice: dict[str, Any], events: list[dict[str, Any]], rng: Any,
    ) -> list[dict[str, Any]]:
        """Pay one Reaction, roll the reduction, then either redirect or land it.

        The dice are rolled here and only here: a replay carries the recorded
        ``rolls`` on the event, so resolve never re-rolls.
        """

        defender_id = str(decision["actor_id"])
        attacker_id = str(decision["attacker_id"])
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
        defender = self._actor_view(instance, combat, defender_id)
        damage_event = deepcopy(decision["damage_event"])
        original = int(damage_event["amount"])
        formula = str(choice["reduction_dice"])
        segments = _DEFLECT_DICE_RE.match(formula)
        if segments is None:  # pragma: no cover - guarded when the choice was built
            raise CombatIntentError("deflect reduction dice are not an NdM formula")
        count, size = int(segments.group(1)), int(segments.group(2))
        rolls = [int(rng.randint(1, size)) for _ in range(count)]
        ability = str(choice.get("reduction_ability") or "dex")
        modifier = ability_modifier(int((defender.get("abilities") or {}).get(ability, 10) or 10))
        level_bonus = int(choice.get("class_level") or 0) * int(
            choice.get("reduction_level_scale") or 0
        )
        reduction = max(0, sum(rolls) + modifier + level_bonus)
        final = max(0, original - reduction)
        events.append({
            "type": "dnd2024.damage.reduced", "actor_id": defender_id,
            "feature_id": str(choice["feature_id"]),
            "original_amount": original, "reduction": reduction,
            "final_amount": final, "dice": formula, "rolls": rolls,
            "ability": ability, "ability_modifier": modifier,
            "class_level_bonus": level_bonus,
        })
        next_decision = decision.get("next_decision")
        if isinstance(next_decision, dict):
            # 命中之后的触发窗口（诗人的语出惊人、至圣斩之类）持有同一份伤害：
            # 不减伤就发出去，等于把它们从流程里吞掉。先把减后的值写回去。
            forwarded = deepcopy(next_decision)
            held = forwarded.get("damage_event")
            if isinstance(held, dict):
                held["amount"] = final
                held["delta"] = -final
            events.append({"type": "dnd2024.decision.pending", **forwarded})
            return events
        # 这次攻击已命中防守者（即便伤害随后被减到 0 或重定向，仍是一次命中）。
        events.extend(self._multiattack_mark_events(
            self._actor_view(instance, combat, attacker_id), defender,
        ))
        # 命中即消耗的武器状态（涂毒等）此刻落地：伤害被减到 0 也是命中，
        # 不能因为跳过 ``_commit_hit_damage`` 就留着状态下次再用。
        events.extend(self._consume_weapon_states(damage_event, attacker_id))
        damage_event["amount"] = final
        damage_event["delta"] = -final
        if final > 0:
            events.extend(self._commit_hit_damage(
                instance, combat, damage_event, rng,
                attacker_id=str(decision["attacker_id"]),
            ))
        defender = self._actor_view(instance, combat, defender_id)
        tail_events, tail_damage = self._hit_tail_events(
            instance, combat, attacker_id, defender, damage_event, rng,
        )
        events.extend(tail_events)
        total = final + tail_damage
        redirect = choice.get("redirect") or {}
        applied_weapon_condition = any(
            event.get("type") == "condition.applied" and event.get("source_rider") == "weapon_rider"
            for event in tail_events
        )
        if total == 0 and not applied_weapon_condition and not _CARRYING_TAIL_KEYS.intersection(damage_event):
            window = self._redirect_window(
                instance, combat, decision, choice, redirect, attacker_id, defender_id,
            )
            if window is not None:
                events.append({"type": "dnd2024.decision.pending", **window})
                return events
        events.extend(self._concentration_events(instance, combat, defender, total, rng))
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, attacker_id, defender, total,
        ))
        events.extend(self._ability_settled_hit_rule_events(
            instance, combat, events, rng,
            attacker_id=attacker_id, target_id=defender_id,
            melee=not bool(decision.get("attack_ranged")),
        ))
        return events

    def _redirect_window(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        choice: dict[str, Any], redirect: dict[str, Any],
        attacker_id: str, defender_id: str,
    ) -> dict[str, Any] | None:
        """The Focus-priced second decision, or nothing when it cannot be paid."""

        character = self._feature_character(self._actor_view(instance, combat, defender_id))
        focus = resource_state(character, "focus_points")
        cost = int(redirect.get("focus_cost") or 0)
        if cost <= 0 or int(focus.get("current", 0) or 0) < cost:
            return None
        ranged = bool(decision.get("attack_ranged"))
        span = int(redirect.get("range") or 0)
        if span <= 0:
            return None
        targets: list[dict[str, Any]] = []
        for row in self._all_targets(instance, combat):
            target_id = str(row["actor_id"])
            if target_id == defender_id or int(row.get("hp", 0) or 0) <= 0:
                continue
            if self._distance(combat, defender_id, target_id) > span:
                continue
            if redirect.get("requires_total_cover") and self.cover_level(
                instance, combat, target_id,
            ) == "total":
                continue
            targets.append({"actor_id": target_id, "name": str(row.get("name") or target_id)})
        if not targets:
            return None
        defender = self._actor_view(instance, combat, defender_id)
        die = str(defender.get("martial_arts_die") or "")
        # Monk 的 Focus save DC = 8 + 熟练加值 + 感知调整值，与既有 open_hand /
        # stunning_strike 的计算同源。
        dc = (
            8
            + int(defender.get("proficiency_bonus", 0) or 0)
            + ability_modifier(int((defender.get("abilities") or {}).get("wis", 10) or 10))
        )
        kind, raw_id = actor_kind(defender_id)
        human = kind == "player" and not is_ai_controlled(instance, raw_id)
        return {
            "decision_id": f"deflect-redirect:{decision['decision_id']}",
            "kind": HIT_REACTION_DECISION,
            "actor_id": defender_id,
            "attacker_id": attacker_id,
            "assigned_to": raw_id if human else str(getattr(instance, "gm_uid", "") or ""),
            "options": ["redirect", "decline"],
            "attack_ranged": ranged,
            "attack_total": int(decision.get("attack_total", 0) or 0),
            "armor_class": int(decision.get("armor_class", 0) or 0),
            "critical": bool(decision.get("critical")),
            "damage_event": deepcopy(decision.get("damage_event")),
            "spells": [],
            "features": [],
            "redirect": {
                "feature_id": str(choice["feature_id"]),
                "focus_cost": cost,
                "dice": f"{int(redirect.get('dice_count') or 0)}d{die.split('d')[-1]}" if "d" in die else "",
                "dice_count": int(redirect.get("dice_count") or 0),
                "ability": str(redirect.get("ability") or "dex"),
                "save_ability": str(redirect.get("ability") or "dex"),
                "save_dc": dc,
                "damage_type": str(redirect.get("damage_type") or ""),
                # 结算时要按同一口径复核：窗口建立后目标可能移动，也可能
                # 因为掩蔽变化而不再可被指定。
                "range_ft": span,
                "requires_total_cover": bool(redirect.get("requires_total_cover")),
                "targets": targets,
            },
        }

    def _validate_redirect(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any],
    ) -> None:
        """Re-check the redirect at resolution time, never at window time only."""

        window = decision.get("redirect")
        if not isinstance(window, dict):
            raise CombatIntentError("this decision has nothing to redirect")
        target_id = str(intent.get("redirect_target_id") or "")
        allowed = {str(row["actor_id"]) for row in window.get("targets") or []}
        if target_id not in allowed:
            raise CombatIntentError("the redirect target is not available")
        defender = self._actor_view(instance, combat, str(decision["actor_id"]))
        focus = resource_state(self._feature_character(defender), "focus_points")
        if int(focus.get("current", 0) or 0) < int(window.get("focus_cost") or 0):
            raise CombatIntentError("not enough Focus to redirect the attack")
        target = self._actor_view(instance, combat, target_id)
        if int(target.get("hp", 0) or 0) <= 0:
            raise CombatIntentError("the redirect target is no longer standing")
        defender_id = str(decision["actor_id"])
        if self._distance(combat, defender_id, target_id) > int(window.get("range_ft") or 0):
            raise CombatIntentError("the redirect target is out of range")
        if window.get("requires_total_cover") and self.cover_level(
            instance, combat, target_id,
        ) == "total":
            raise CombatIntentError("the redirect target is behind Total Cover")

    def _finish_redirect(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Spend the Focus, roll the target's save, then the redirect damage.

        The original attack's damage was already reduced to 0, so nothing else
        lands here -- this is a save-and-damage effect, not a second attack, and
        it must not wake Sneak Attack, a Smite rider or Retaliation.
        """

        defender_id = str(decision["actor_id"])
        window = decision["redirect"]
        target_id = str(intent["redirect_target_id"])
        defender = self._actor_view(instance, combat, defender_id)
        target = self._actor_view(instance, combat, target_id)
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.class_resource.spent", "actor_id": defender_id,
            "resource_id": "focus_points", "amount": int(window.get("focus_cost") or 0),
        }]
        ability = str(window.get("save_ability") or "dex")
        dc = int(window["save_dc"])
        # 走既有的豁免入口，而不是手搓一个 check.resolved：传说抗性、豁免加值
        # 来源与"重试投掷"这些规则都写在它里面，绕过去等于让重定向成为一条
        # 不受同一套豁免规则约束的旁路。
        # ``_saving_throw_check`` 返回的就是那条 check.resolved 事件，它不自己
        # 入列（调用方的 events 用于 roll_id 去重）。
        check = self._saving_throw_check(
            instance, combat, target, target_id, ability, dc, defender_id,
            events, rng,
        )
        events.append(check)
        if bool(check.get("success")):
            return events
        segments = _DEFLECT_DICE_RE.match(str(window.get("dice") or ""))
        count = int(segments.group(1)) if segments else int(window.get("dice_count") or 0)
        size = int(segments.group(2)) if segments else 6
        rolls = [int(rng.randint(1, size)) for _ in range(count)]
        bonus_ability = str(window.get("ability") or "dex")
        bonus = ability_modifier(
            int((defender.get("abilities") or {}).get(bonus_ability, 10) or 10)
        )
        raw = max(0, sum(rolls) + bonus)
        raw, damage_penalty = apply_damage_roll_penalty(
            self.catalog.conditions,
            self._effective_conditions(instance, combat, defender),
            raw, rng,
        )
        damage_type = str(window.get("damage_type") or "")
        amount, resistance = self._resist_damage(target, raw, damage_type)
        event: dict[str, Any] = {
            "type": "resource.changed", "resource": "hp", "target_id": target_id,
            "delta": -amount, "amount": amount,
            "damage_type": damage_type, "rolls": rolls,
            "feature_id": str(window.get("feature_id") or ""),
            "source_actor_id": defender_id,
        }
        if damage_penalty:
            event["damage_roll_penalty"] = damage_penalty
        if resistance:
            event["resisted"] = True
            event["resistance"] = resistance
        events.append(event)
        # 重定向造成的伤害同样是"伤害来源是武僧"的一次结算：被重定向的目标
        # 要掷专注，把它打到 0 HP 也要触发击杀类特性。少这两步会让一条规则
        # 只在攻击路径上成立。
        events.extend(self._concentration_events(instance, combat, target, amount, rng))
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, defender_id, target, amount,
        ))
        events.extend(self._ability_rule_damage_events(
            instance, combat, events, rng, melee=False,
        ))
        return events

    def _counterattack_events(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        rng: Any, events: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Retaliation: land the full damage first, then make one melee attack.

        The counterattack is a complete melee attack resolved through the same
        ``_attack_events`` chain as every other attack: its own attack roll
        (with the shared advantage / bonus-die pipeline), its own damage dice,
        resistance, and bookkeeping.  Only its cost differs -- it spends the
        defender's reaction instead of the attack action, so the generic attack
        cost event is replaced in place (the opportunity-attack precedent).
        """

        defender_id = str(decision["actor_id"])
        attacker_id = str(decision["attacker_id"])
        damage_event = deepcopy(decision["damage_event"])
        amount = int(damage_event["amount"])
        events.extend(self._commit_hit_damage(
            instance, combat, damage_event, rng,
            attacker_id=str(decision.get("attacker_id") or ""),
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
        concentration_events = self._concentration_events(instance, combat, defender, total, rng)
        events.extend(concentration_events)
        events.extend(self._enemy_zero_hp_feature_events(
            instance, combat, attacker_id, defender, total,
        ))
        events.extend(self._ability_settled_hit_rule_events(
            instance, combat, events, rng,
            attacker_id=attacker_id, target_id=defender_id,
            melee=not bool(decision.get("attack_ranged")),
        ))
        hp = int(defender.get("hp", 0) or 0)
        temp_hp = max(0, int(defender.get("temp_hp", 0) or 0))
        hp_loss = max(0, total - min(temp_hp, total))
        if hp - hp_loss <= 0:
            # 伤害先扣除临时生命值；只有剩余伤害把防守者打到 0 HP 才倒地。
            # 倒在 0 HP 的防守者不能花反应反击，反应预算保留，也不发生攻击。
            return events
        melee_attacks = [
            attack for attack in self._available_attacks(defender)
            if int(attack.get("range") or 0) <= 5
        ]
        if not melee_attacks:
            # 没有近战档案的防守者无法反击：不臆造档案，也不支付反应。
            return events
        attack_intent: dict[str, Any] = {
            "intent_id": f"{decision['decision_id']}:retaliation",
            "actor_id": defender_id,
            "target_id": attacker_id,
            "weapon_ref": str(melee_attacks[0]["weapon_ref"]),
        }
        counter_actor = defender
        counter_target = self._actor_view(instance, combat, attacker_id)
        if any(
            event["type"] == "dnd2024.concentration.ended"
            and str(event["actor_id"]) == defender_id
            for event in concentration_events
        ):
            # The hit ended the defender's concentration.  The reducer has not
            # applied that yet, so derive the post-damage view here: conditions
            # owned by the ended concentration (Bless, Bane, ...) must not feed
            # the counterattack's own check or damage.
            counter_actor = deepcopy(defender)
            counter_target = deepcopy(counter_target)
            counter_actor["concentration"] = None
            for view in (counter_actor, counter_target):
                conditions = view.get("conditions") or {}
                view["conditions"] = {
                    condition_id: meta for condition_id, meta in conditions.items()
                    if not (
                        isinstance(meta, dict)
                        and str(meta.get("concentration_owner") or "") == defender_id
                    )
                }
        counterattack = self._attack_events(
            instance, combat, attack_intent, rng,
            actor_view=counter_actor, target_view=counter_target,
            # Retaliation is a reaction attack, not the Attack action.
            from_attack_action=False,
        )
        cost_index = next(
            index for index, event in enumerate(counterattack)
            if event["type"] == "dnd2024.attack.spent"
        )
        counterattack[cost_index] = {
            "type": "dnd2024.reaction.spent", "actor_id": defender_id,
            "reason": "retaliation",
        }
        events.extend(counterattack)
        return events

    def _counter_spell_window(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Open the counter window when an enemy can interrupt this casting.

        The caster submits the cast; the decision payload keeps a server-side
        deep copy of the whole intent so the decline path can replay it and the
        counter path can inspect the cost.  Clients can never write it.
        """

        spell_ref = str(intent.get("spell_ref") or "")
        caster = self._actor_view(instance, combat, str(intent["actor_id"]))
        source = actor_spell_source(caster, spell_ref)
        spell = self.spells.get(spell_ref, source=source)
        effect = self.catalog.spell_effect(spell_ref, source=source)
        if spell is None or effect is None:
            return None
        if str(effect.get("mode") or "") in {"triggered_damage", "reaction_defense"}:
            return None
        # Subtle Spell 会抹掉成分：施法与反制必须问同一个权威，否则玩家可以
        # 声称无声施法、而窗口仍按目录里的 V/S/M 判定"可以反制"。
        components = spell.get("components") or []
        if intent.get("metamagic"):
            from ..spells import metamagic as metamagic_rules

            try:
                plan = metamagic_rules.plan(
                    intent,
                    spell=spell,
                    effect=effect,
                    known={str(row.get("option_id")): {} for row in intent["metamagic"]},
                    points=10 ** 6,
                    incarnate=True,
                    apotheosis=False,
                    free_used_this_turn=True,
                    cast_level_one_plus_this_turn=False,
                )
            except metamagic_rules.MetamagicError:
                plan = None
            if plan is not None:
                components = list(metamagic_rules.effective_components(spell, plan))
        if not (set(components) & {"V", "S", "M"}):
            return None
        caster_id = str(intent.get("actor_id") or "")
        threats = []
        for enemy_id, enemy in (combat.get("enemies") or {}).items():
            threat_id = enemy_actor(str(enemy_id))
            if int(enemy.get("hp", 0) or 0) <= 0:
                continue
            if int(enemy.get("counterspell_dc", 0) or 0) <= 0:
                continue
            threat = self._actor_view(instance, combat, threat_id)
            if not self._reaction_eligible(combat, threat):
                continue
            if self._distance(combat, caster_id, threat_id) > 60:
                continue
            threats.append(threat_id)
        if not threats:
            return None
        # 单威胁简化（RAW 允许多敌各自反应，结果冗余）：actor_id 排序取第一。
        threat_id = sorted(threats)[0]
        return {
            "decision_id": f"decision:{intent['intent_id']}",
            "kind": COUNTER_SPELL_DECISION,
            "assigned_to": str(getattr(instance, "gm_uid", "") or ""),
            "options": ["counter", "decline"],
            "threat_actor_ids": [threat_id],
            "cast_intent": deepcopy(intent),
        }

    def _finish_counter_spell(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        from .adjudication_spells import resolve_top_level_cast_events

        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared", "decision_id": decision["decision_id"],
            "option": intent["option"],
        }]
        cast_intent = decision["cast_intent"]
        if intent["option"] != "counter":
            events.extend(resolve_top_level_cast_events(self, instance, combat, cast_intent, rng))
            return events
        threat_id = str(decision["threat_actor_ids"][0])
        caster_id = str(cast_intent["actor_id"])
        threat = self._actor_view(instance, combat, threat_id)
        if not self._reaction_eligible(combat, threat):
            # 窗口打开后威胁者失去反应资格（失能 / 禁反应 / 反应已耗尽 / 倒地）：
            # 反制无法兑现，按放弃处理并完整重放原施法。
            events.extend(resolve_top_level_cast_events(self, instance, combat, cast_intent, rng))
            return events
        events.append({
            "type": "dnd2024.reaction.spent", "actor_id": threat_id,
            "reason": "counterspell",
        })
        caster = self._actor_view(instance, combat, caster_id)
        dc = int(threat.get("counterspell_dc", 0) or 0)
        modifier = int(caster["saving_throws"].get("con", 0) or 0)
        auto_failed = "con" in condition_flags(
            self.catalog.conditions, caster["conditions"],
        )["auto_fail_saves"]
        if auto_failed:
            check_event = {
                "type": "check.resolved", "kind": "saving_throw",
                "actor_id": caster_id, "source_actor_id": threat_id,
                "ability": "con", "rolls": [], "natural": 0, "modifier": modifier,
                "check_bonus": 0, "check_bonus_rolls": [],
                "total": 0, "target": dc, "success": False,
                "auto_failed": True, "counterspell": True,
            }
            succeeded = False
        else:
            roll = int(rng.randint(1, 20))
            check_bonus_rolls = condition_check_bonus_rolls(
                self.catalog.conditions, caster["conditions"], "saving_throw", rng,
            )
            save_penalty_rolls = condition_check_penalty_rolls(
                self.catalog.conditions, caster["conditions"], "saving_throw", rng,
            )
            save_penalty = sum(row["roll"] for row in save_penalty_rolls)
            check_bonus = sum(row["roll"] for row in check_bonus_rolls)
            total = roll + modifier + check_bonus - save_penalty
            total, revive_penalty = penalized_total(caster, total)
            succeeded = total >= dc
            check_event = {
                "type": "check.resolved", "kind": "saving_throw",
                "actor_id": caster_id, "source_actor_id": threat_id,
                "ability": "con", "rolls": [roll], "natural": roll,
                "modifier": modifier,
                "check_bonus": check_bonus, "check_bonus_rolls": check_bonus_rolls,
                "total": total,
                **({"revive_penalty": revive_penalty} if revive_penalty else {}),
                "target": dc, "success": succeeded, "counterspell": True,
            }
            if save_penalty:
                check_event["check_penalty"] = save_penalty
                check_event["check_penalty_rolls"] = save_penalty_rolls
        events.append(check_event)
        if succeeded:
            events.extend(resolve_top_level_cast_events(self, instance, combat, cast_intent, rng))
            return events
        # 反制失败：动作/附赠动作浪费，法术位与免费施放资源都不消耗（2024 规则）。
        caster = self._actor_view(instance, combat, caster_id)
        spell_ref = str(cast_intent["spell_ref"])
        spell = self.spells.get(spell_ref, source=actor_spell_source(caster, spell_ref)) or {}
        events.append({
            "type": "dnd2024.action.spent", "actor_id": caster_id,
            "resource": "bonus_action"
            if str(spell["casting_time"]).startswith("Bonus Action")
            else "action",
            "amount": 1,
        })
        events.append({
            "type": "dnd2024.spell.countered", "actor_id": caster_id,
            "spell_ref": str(cast_intent["spell_ref"]), "countered_by": threat_id,
        })
        return events

    def _automatic_hit_reaction(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any], version: int,
    ) -> dict[str, Any] | None:
        kind, raw_id = actor_kind(str(decision["actor_id"]))
        if kind == "player" and not is_ai_controlled(instance, raw_id):
            return None
        base = {
            "intent_id": f"auto:hit-reaction:{version}:{decision['decision_id']}",
            "type": "decision.resolve",
            "expected_version": version,
            "submitted_by": str(getattr(instance, "gm_uid", "") or ""),
            "decision_id": str(decision["decision_id"]),
        }
        # 只有加 AC 能让这次攻击落空时才代为施放，避免白白消耗法术位；
        # 否则有减伤特性就代为使用（不花法术位），都没有才放弃。
        useful = [
            row for row in decision.get("spells") or []
            if int(decision.get("natural", 0) or 0) != 20
            and int(decision["attack_total"]) < int(decision["armor_class"]) + int(row["armor_class_bonus"])
        ]
        if useful:
            choice = useful[0]
            return {
                **base, "option": "cast", "spell_ref": choice["spell_ref"],
                "slot_level": choice["available_slot_levels"][0],
            }
        features = [
            row for row in (decision.get("features") or [])
            if str(row.get("source_kind") or "") != "species"
        ]
        if features and int((decision.get("damage_event") or {}).get("amount", 0) or 0) > 0:
            # 反击的期望收益高于减半（原始伤害全额落地、防守者可能存活），
            # 因此 AI 优先选择反击条目；存活守卫在结算内兜底，不会白花反应。
            choose = next(
                (row for row in features if row.get("effect_kind") == "counterattack"),
                features[0],
            )
            return {**base, "option": "feature", "feature_id": choose["feature_id"]}
        return {**base, "option": "decline"}
