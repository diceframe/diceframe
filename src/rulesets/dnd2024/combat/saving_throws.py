"""Saving throws, ability checks, death saves and the resource/repeat-save handling around them.

One of the resolution mixins; the engine composes them. The class holds no
state of its own."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any
from src.engine.dice_identity import dice_for
from src.rulesets.dnd2024.character.builder import ability_modifier
from src.rulesets.dnd2024.character.species_rules import SpeciesTraitResolver
from ..features.resources import long_effect_active
from ..items.worn import (
    worn_ability_check_bonus, worn_advantage_sources, worn_disadvantage_sources,
    worn_save_advantage_sources, worn_save_bonus,
)
from .effect_items import (
    ORDER_APPLICATION,
    ORDER_PLAIN,
    ORDER_SPELL,
    EffectSource,
    declared_condition_codes,
    duration_of,
    normalize_outcome_row,
    render_effect,
    stamp_turn_duration_events,
)
from .invocation_effects import concentration_advantage
from .primitives import (
    LEGENDARY_RESISTANCE_DEFAULT_PER_DAY,
    CombatIntentError,
    ability_check_intent_id,
    ability_check_perceive_id,
    ability_check_skill,
    save_action_target_ids,
    trait_ids,
    trait_params,
    world_minutes,
)
from .stable_wake import stable_wake
from .ability_rules import AbilityRuleContext
from .legendary_resistance import legendary_resistance_outcome
from .check_modifiers import active_modifiers, check_total
from .check_modes import (
    check_disadvantage_sources,
    check_mode_sources,
    condition_check_bonus_rolls,
    condition_check_penalty_rolls,
    condition_flags,
    condition_saving_throw_bonus,
    d20_check_roll,
    mode_from_sources,
)
from .d20_defer import defer_context_of, mark_rng
from .revive_penalty import penalized_total

INDOMITABLE_MIGHT = "indomitable_might"


class CombatSavingThrowsMixin:
    """Saving throws, ability checks, death saves and the resource/repeat-save handling around them."""

    __slots__ = ()

    def _concentration_item_bonus(self, actor: dict[str, Any]) -> int:
        """The worn bonus on a concentration save; fourth path behind one reader.

        The ordinary save, death save and Relentless Rage save already read
        ``worn_save_bonus``.  Keeping the fourth path here means the concentration
        handler can stay in the engine without a second ``items.worn`` import.
        """

        return worn_save_bonus(actor)
    # S0-EFFECT1 P3：唯一应用点定义在 hit_resolution 的 mixin 上，这里声明给
    # 类型检查器；运行时同一个引擎实例上就有。
    _apply_effect_items: Any
    # Giggling Magic 等条件的有效条件快照由 conditions mixin 提供；同一引擎实例上有。
    _effective_conditions: Any

    if TYPE_CHECKING:
        _feature_character: Any
        features: Any
        bundle: Any
        catalog: Any
        _actor_view: Any
        _damage_instance_event: Any
        _declared_action: Any
        @staticmethod
        def _roll_id(
            events: list[dict[str, Any]], kind: str, actor_id: str,
        ) -> str:
            ...
        _ability_check_window_offer: Any
        _ability_check_reroll_offers: Any
        _concentration_reroll_offers: Any
        _repeat_save_reroll_offers: Any
        _heroic_finish_repeat_save: Any
        _skill_check_reroll_offers: Any
        _heroic_apply_save_action_branch: Any
        _death_save_reroll_offers: Any
        _save_action_reroll_offers: Any
        _relentless_hunter_holds: Any
        _cover_save_bonus: Any
        _saving_throw_aura_bonus: Any
        _consume_save_markers: Any
        _ability_damage_events: Any
        _ability_rule_context: Any
        _passive_save_sources: Any
        _save_window_offer: Any
        _death_save_check_window: Any
        _deferred_after_check: Any
        def _logical_minutes(self, instance: Any) -> int:
            ...
        def _end_turn_events(
            self, instance: Any, combat: dict[str, Any], rng: Any,
            intent: dict[str, Any] | None = None, *, settled_condition: str = "",
        ) -> list[dict[str, Any]]:
            ...

    def _skill_check_floor(
        self, actor: dict[str, Any], skill_id: str,
    ) -> tuple[int, list[dict[str, str]]]:
        """The d20 floor for one skill check, gated on real proficiency.

        Reliable Talent applies only to a check that "uses one of your skill or
        tool proficiencies".  The gate is read from the actor's ``skill_refs``,
        not from the derived number: ``+2`` cannot say whether it came from
        proficiency or from the ability modifier, and a floor on an untrained
        skill would silently turn every rogue into a specialist.
        """

        refs = {str(ref) for ref in actor.get("skill_refs") or []}
        if f"skill:{skill_id}" not in refs:
            return 0, []
        return self.features.ability_check_floor(self._feature_character(actor))

    def _legendary_resistance_events(
        self, actor: dict[str, Any], actor_id: str, succeeded: bool,
        events: list[dict[str, Any]], check_event: dict[str, Any],
    ) -> dict[str, Any]:
        """GAP-31: a failed save offers the GM a decision instead of rewriting it.

        Outside an authoritative resolution the shared helper keeps the old
        automatic behaviour; inside ``resolve_intent`` a failed save with uses
        left raises ``LegendaryResistancePending`` and the intent becomes a
        pending GM window.
        """

        return legendary_resistance_outcome(
            actor, actor_id, not succeeded, check_event, events,
        )

    def _saving_throw_sources(
        self, actor: dict[str, Any], ability: str, *, against_spell: bool = False,
        purpose: Any = "",
    ) -> list[dict[str, Any]]:
        """Every declared Advantage/Disadvantage source on one saving throw.

        Rage's Strength save and untrained armor are code facts of the combat
        authority; Danger Sense is read from its own declaration so a second
        ability would never need a new branch.  The aggregation stays in one
        place: two sources of Advantage still roll two dice, and Advantage plus
        Disadvantage collapses to a straight roll.  Species traits (S2) are
        appended last; ``purpose`` carries the condition the save is avoiding
        or ending so an ``against_condition`` row matches only there.
        """

        conditions = actor.get("conditions") or {}
        flags = condition_flags(self.catalog.conditions, conditions)
        sources: list[dict[str, Any]] = []
        if "rage" in conditions and ability == "str":
            sources.append({"code": "rage", "mode": "advantage"})
        if "next_save_disadvantage" in conditions:
            # Staggering Blow. It is a marker rather than a registry declaration
            # because no registry field can say "the *next* saving throw, then
            # gone": the consumption point is the save itself, not a turn
            # boundary, so the same code that reads it also removes it.
            sources.append({"code": "next_save_disadvantage", "mode": "disadvantage"})
        if bool(
            (actor.get("armor_training") or {}).get("untrained_armor_worn")
        ) and ability in {"str", "dex"}:
            sources.append({"code": "untrained_armor", "mode": "disadvantage"})
        if not flags["incapacitated"]:
            character = self._feature_character(actor)
            declared = self.features.feature_value(
                character, "danger_sense", "save_advantage_abilities", [],
            )
            if isinstance(declared, list) and ability in {str(item) for item in declared}:
                sources.append({"code": "danger_sense", "mode": "advantage"})
        if against_spell:
            # IT-12：穿戴物品的"对法术豁免有优势"（法术抗性披风）。读投影，
            # 同调与形态过滤已由它完成；来源带物品 ref，事件里可溯源。
            sources.extend(worn_advantage_sources(actor.get("worn"), "spell_save"))
        # IT-31：按本次豁免要避免/结束的条件码匹配穿戴优势（健康护身符对中毒）。
        sources.extend(worn_save_advantage_sources(actor.get("worn"), purpose))
        # S2：物种静态豁免优势（侏儒狡黠按属性；妖精血统/勇气/矮人体魄按
        # 豁免目的）。追加在既有来源之后，无物种行时事件形状一字不变。
        if actor.get("kind") in {"player", "companion"}:
            species_rows = SpeciesTraitResolver(self.bundle).save_advantage_sources(
                self._feature_character(actor), ability, purpose=purpose,
            )
            for row in species_rows:
                source_ref = str(row.get("source_ref") or "")
                if not source_ref:
                    continue
                sources.append({
                    "code": source_ref,
                    "mode": str(row.get("mode") or "advantage"),
                })
        return sources

    def _strength_total_replacement(
        self, target: dict[str, Any], ability: str, total: int,
    ) -> tuple[int, dict[str, Any]]:
        """Indomitable Might: judge with the Strength score when it is higher.

        The rule replaces the *total*, not the die, so the d20 face and
        ``rolls`` stay exactly what was rolled and the event carries both
        numbers: ``ordinary_total`` is what the roll and every modifier
        produced, ``replacement_score`` is the score that may stand in for it.
        Nothing is rolled and no die is added, so the RNG order of the batch is
        unchanged.

        Only Strength checks and Strength saving throws reach this: every call
        site passes the ability it actually rolled, and anything else comes
        back untouched, so attacks, initiative, damage, Dex/Con saves and death
        saves keep their own rules.  An auto-failed save has no total to
        replace and never reaches here either.
        """

        if ability != "str":
            return total, {}
        if not self.features.strength_total_replacement(
            self._feature_character(target),
        ):
            return total, {}
        score = int((target.get("abilities") or {}).get("str", 10) or 10)
        if total >= score:
            return total, {
                "ordinary_total": total,
                "replacement_score": score,
                "total_replaced": False,
                "feature_id": INDOMITABLE_MIGHT,
            }
        return score, {
            "ordinary_total": total,
            "replacement_score": score,
            "total_replaced": True,
            "feature_id": INDOMITABLE_MIGHT,
        }

    def _save_action_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """S0-MM3c: one save per target, then one of two declared outcomes.

        The save is the target's, rolled by the server; the damage comes from
        the branch the result selects.  Each part of that branch is its own
        resisted instance, so a fire breath that also dealt bludgeoning would
        not be halved as a lump.  ``usage_limits`` is settled in the same batch
        as the effect: an action that was spent must read as spent even if the
        target saved.

        S0-MM8e: an area action names several targets, and every one of them
        rolls its own save and takes its own outcome.  The action is spent once
        -- ``action.spent`` is emitted before the loop, not inside it.
        """

        actor_id = str(intent["actor_id"])
        actor = self._actor_view(instance, combat, actor_id)
        action = self._declared_action(actor, intent)
        if action is None:  # pragma: no cover - validation guards this
            raise CombatIntentError("save action profile is not available to the actor")
        action_id = str(action.get("id") or "")
        # S0-MM8e：一次动作可以影响多个目标，**每个目标各掷一次豁免、各吃一份
        # 结果行**。动作本身只花一次（`action.spent` 只发一条）。
        target_ids = save_action_target_ids(intent)
        events: list[dict[str, Any]] = [
            {
                "type": "dnd2024.action.spent", "actor_id": actor_id,
                "resource": self._spend_action_resource(
                    combat, str(action.get("cost") or "action"),
                ), "amount": 1,
            },
            {
                "type": "dnd2024.action.used", "actor_id": actor_id,
                "action_id": action_id,
                "usage_limits": deepcopy(action.get("usage_limits")),
            },
        ]
        rule_ctx = AbilityRuleContext()
        for index, target_id in enumerate(target_ids):
            if self._settle_save_action_for_target(
                instance, combat, action, action_id, actor_id, target_id, events, rng,
                rule_ctx,
                remaining_target_ids=target_ids[index + 1:],
            ):
                break
        return events

    def _settle_save_action_for_target(
        self, instance: Any, combat: dict[str, Any], action: dict[str, Any],
        action_id: str, actor_id: str, target_id: str,
        events: list[dict[str, Any]], rng: Any,
        rule_ctx: AbilityRuleContext | None = None, *,
        remaining_target_ids: list[str] | None = None,
        heroic_blocked: bool = False,
    ) -> bool:
        """One target's save and outcome rows, appended to ``events``.

        Nothing is spent here: the caller owns the action budget.  The plain
        ``save_action`` intent spends once and then calls this per target; a
        Multiattack part (S0-MM8f) has already bought the action, so it only
        settles the effect.  Returns ``True`` when a Heroic Inspiration reroll
        window now owns the outcome (its finisher resumes the remaining
        targets).
        """

        target = self._actor_view(instance, combat, target_id)
        fail_items = [
            item
            for row in (action.get("on_fail") or [])
            if isinstance(row, dict)
            for item in normalize_outcome_row(row)
        ]
        check = self._saving_throw_check(
            instance, combat, target, target_id,
            str(action.get("ability") or ""), int(action.get("dc") or 0),
            actor_id, events, rng,
            purpose=declared_condition_codes(fail_items),
            defer_window=False,
        )
        check["source_action"] = action_id
        if not heroic_blocked:
            windows = self._save_action_reroll_offers(
                instance, target, check,
                {
                    "surface": "save_action",
                    "actor_id": actor_id,
                    "target_id": target_id,
                    "action": deepcopy(action),
                    "action_id": action_id,
                    "remaining_target_ids": list(remaining_target_ids or ()),
                },
            )
            if windows:
                for window in windows:
                    events.append({"type": "dnd2024.decision.pending", **window})
                return True
        events.append(check)
        self._heroic_apply_save_action_branch(
            instance, combat, action, action_id, actor_id, target_id, target, check,
            events, rng, rule_ctx=rule_ctx,
        )
        return False

    @staticmethod
    def _spend_action_resource(
        combat: dict[str, Any], cost: str = "action", verb: str = "",
    ) -> str:
        """Which economy pool pays for a non-magical action.

        Action Surge grants a separate ``surge_action`` pool precisely so the
        Magic action can never spend it: spell costs only read ``action`` /
        ``bonus_action``.  A non-magical action therefore spends the surge pool
        first, keeping the ordinary action free for a later Magic action.

        S0-MV S2: a state may grant a restricted extra-action pool (Haste).
        It pays only the verbs its declaration lists, so callers pass the verb
        they are paying for; an empty verb never draws from it.

        S0-MM9A：动作可以声明自己花附赠动作（``cost: "bonus_action"``）。
        那是一个独立的池，没有 surge 的说法——Action Surge 给的是"多一个
        动作"，不是"多一个附赠动作"。
        """

        if cost == "bonus_action":
            return "bonus_action"
        economy = combat.get("economy", {}) or {}
        if verb and int(economy.get("extra_action", 0) or 0) > 0 and verb in {
            str(item) for item in economy.get("extra_action_verbs") or ()
        }:
            return "extra_action"
        if int(economy.get("surge_action", 0) or 0) > 0:
            return "surge_action"
        return "action"

    def _concentration_events(
        self, instance: Any, combat: dict[str, Any],
        target: dict[str, Any], damage: int, rng: Any,
        *, post_window: bool = False, allow_reroll_window: bool = True,
    ) -> list[dict[str, Any]]:
        if not target.get("concentration") or damage <= 0:
            return []
        if self._relentless_hunter_holds(target):
            # 破坏专注的豁免根本没发生：不掷骰、不留"豁免失败"的假记录。
            # 也不能改发一条 message——``_concentration_with_dool`` 把首事件
            # 不带 ``success`` 当成失败，会为一次不需要的豁免开窗口。
            return []
        dc = max(10, damage // 2)
        modifier = int(target["saving_throws"].get("con", 0) or 0)
        concentration = target.get("concentration")
        extended = bool(
            isinstance(concentration, dict) and concentration.get("extended")
        )
        advantage_sources: list[dict[str, str]] = []
        if extended:
            advantage_sources.append({"code": "extended_spell", "mode": "advantage"})
        concentration_feature = concentration_advantage(
            self.features, self._feature_character(target),
        )
        if concentration_feature:
            advantage_sources.append(
                {"code": concentration_feature, "mode": "advantage"},
            )
        # Cloud of Insects: Disadvantage on saving throws to maintain
        # Concentration.  The source list goes through the same net-mode
        # helper as every other d20 roll, so Advantage and Disadvantage
        # cancel instead of stacking.
        conditions = self._effective_conditions(instance, combat, target)
        disadvantage_sources = [
            {"code": condition_id, "mode": "disadvantage"}
            for condition_id in check_mode_sources(
                self.catalog.conditions, conditions,
                surface="concentration", mode="disadvantage",
            )
        ]
        mode = mode_from_sources([*advantage_sources, *disadvantage_sources])
        first = int(rng.randint(1, 20))
        second: int | None
        if mode:
            second = int(rng.randint(1, 20))
            roll = max(first, second) if mode == "advantage" else min(first, second)
        else:
            second = None
            roll = first
        check_bonus_rolls = condition_check_bonus_rolls(
            self.catalog.conditions, conditions, "saving_throw", rng,
        )
        save_penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions, conditions, "saving_throw", rng,
        )
        save_penalty = sum(row["roll"] for row in save_penalty_rolls)
        aura = self._saving_throw_aura_bonus(instance, combat, target)
        check_bonus = sum(row["roll"] for row in check_bonus_rolls)
        item_bonus = self._concentration_item_bonus(target)
        total = roll + modifier + check_bonus - save_penalty + int(aura["bonus"]) + item_bonus
        total, revive_penalty = penalized_total(target, total)
        success = total >= dc
        check_event: dict[str, Any] = {
            "type": "check.resolved", "kind": "concentration", "actor_id": target["actor_id"],
            "rolls": [value for value in (first, second) if value is not None],
            "natural": roll, "modifier": modifier,
            **({"advantage_sources": advantage_sources} if advantage_sources else {}),
            **({"disadvantage_sources": disadvantage_sources}
               if disadvantage_sources else {}),
            "check_bonus": check_bonus, "check_bonus_rolls": check_bonus_rolls,
            "aura_bonus": int(aura["bonus"]), "aura_sources": aura["sources"],
            **({"item_bonus": item_bonus} if item_bonus else {}),
            **({"revive_penalty": revive_penalty} if revive_penalty else {}),
            "total": total, "target": dc, "success": success,
            "roll_id": f"concentration:{target['actor_id']}:1",
        }
        if save_penalty:
            check_event["check_penalty"] = save_penalty
            check_event["check_penalty_rolls"] = save_penalty_rolls
        windows = (
            self._concentration_reroll_offers(
                instance, target, check_event,
                {
                    "surface": "concentration",
                    "actor_id": str(target["actor_id"]),
                    "target_id": str(target["actor_id"]),
                    "damage": int(damage),
                    "post_window": bool(post_window),
                },
            )
            if allow_reroll_window else []
        )
        if windows:
            return [
                {"type": "dnd2024.decision.pending", **window}
                for window in windows
            ]
        events: list[dict[str, Any]] = [check_event]
        if not success:
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": target["actor_id"],
                "reason": "failed_concentration_save",
            })
        return events

    def _ability_check_events(
        self, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], rng: Any, instance: Any = None,
    ) -> list[dict[str, Any]]:
        """A bare ability check, at whatever cost the caller declared.

        The arithmetic is the same one players already use (``ability_modifier``);
        what varies is only what the check costs.  Fighting this into ``hide`` or
        ``stabilize`` would have meant a third copy of the roll, which is exactly
        the duplication GAP-3 records.
        """

        ability = str(intent.get("ability") or "")
        dc = int(intent.get("dc") or 0)
        cost = str(intent.get("check_cost") or "action")
        actor_id = str(actor["actor_id"])
        events: list[dict[str, Any]] = []
        if cost != "none":
            events.append({
                "type": "dnd2024.action.spent", "actor_id": actor_id,
                "resource": cost, "amount": 1,
            })
        skill = ability_check_skill(intent)
        if skill:
            # IT-30：带技能的 ability_check 委托给唯一技能检定结算，不复制第二套
            # 修正/条件/重掷窗口逻辑；被观察者的 worn 劣势只进本次 sources。
            perceive_id = ability_check_perceive_id(intent)
            sources: list[dict[str, str]] = []
            if perceive_id and instance is not None:
                subject = self._actor_view(instance, combat, perceive_id)
                sources = worn_disadvantage_sources(
                    subject.get("worn"), f"skill:{skill}",
                )
            settled, check = self._skill_check_events(
                instance, combat, actor, rng,
                skill=skill, dc=dc, kind="ability_check", events=events,
                sources=sources, intent_id=ability_check_intent_id(intent),
            )
            if check is not None:
                settled.append(check)
            return settled
        modifier = ability_modifier(int((actor.get("abilities") or {}).get(ability, 10)))
        # 条件施加的检定劣势/罚骰都读有效条件集：被光环压制的条件不能让
        # 本次检定多一个劣势或罚骰（与攻击/法术检定同一口径）。
        conditions = (
            self._effective_conditions(instance, combat, actor)
            if instance is not None else (actor.get("conditions") or {})
        )
        # S0-SP2：条件施加的属性检定劣势；S3a：物种长时效果授予的属性检定
        # 优势（大型形态的力量检定）。无来源时仍只掷一颗骰，既有的骰序不变。
        declared: list[dict[str, Any]] = [
            {"code": condition_id, "mode": "disadvantage"}
            for condition_id in check_disadvantage_sources(
                self.catalog.conditions,
                conditions,
                surface="ability_check",
                ability=ability,
            )
        ]
        for source in SpeciesTraitResolver(self.bundle).check_advantage_event_sources(
            self._feature_character(actor), ability,
        ):
            if source not in declared:
                declared.append(source)
        rolls, roll, mode = d20_check_roll(declared, rng)
        penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions, conditions,
            "ability_check", rng,
        )
        penalty = sum(row["roll"] for row in penalty_rolls)
        item_bonus = worn_ability_check_bonus(actor)
        total = roll + modifier + item_bonus - penalty
        total, revive_penalty = penalized_total(actor, total)
        event: dict[str, Any] = {
            "type": "check.resolved", "kind": "ability_check", "actor_id": actor_id,
            "ability": ability, "rolls": rolls, "natural": roll,
            "modifier": modifier, "total": total, "target": dc,
            "success": total >= dc,
            "roll_id": self._roll_id(events, "ability_check", actor_id),
        }
        if item_bonus:
            event["ability_check_bonus"] = item_bonus
        if penalty:
            event["check_penalty"] = penalty
            event["check_penalty_rolls"] = penalty_rolls
        if revive_penalty:
            event["revive_penalty"] = revive_penalty
        if mode:
            event["advantage_mode"] = mode
            event["advantage_sources"] = declared
        if instance is not None:
            windows = self._ability_check_reroll_offers(instance, actor, event)
            if windows:
                for window in windows:
                    events.append({"type": "dnd2024.decision.pending", **window})
                return events
        events.append(event)
        return events

    def _skill_default_ability(self, skill: str) -> str:
        """The ability a skill's check normally uses, read from content.

        Reads the bundle's loaded map rather than ``bundle.list`` (which
        deep-copies every skill on every call) -- a skill check happens on the
        hot path of Hide, Search and several features.
        """

        entity = self.features.bundle.entities.get("skill", {}).get(skill) or {}
        return str(entity.get("ability_ref") or "").removeprefix("ability:")

    def _skill_check_bonus(
        self, actor: dict[str, Any], skill: str, base: int,
        *, conditions: dict[str, Any] | None = None,
    ) -> tuple[int, str, list[str]]:
        """The skill's bonus after content-declared replacements and adds.

        No declaration means no work: the fast path returns the derived value
        unchanged, so every existing skill check keeps exactly what it had.
        """

        character = self._feature_character(actor)
        parts = (character.get("proficiencies") or {}).get("skill_parts") or {}
        part = parts.get(skill) if isinstance(parts, dict) else None
        # 默认属性必须从**内容**读，不能只依赖 `skill_parts`：战斗 actor 视图
        # 不带 proficiencies，投影里的 parts 永远是空的。读内容还能让旧卡
        # （没有 parts）走反推路径时算出正确的熟练部分。
        default_ability = self._skill_default_ability(skill)
        rows = active_modifiers(
            self.features.check_modifiers(character, "skill_check"),
            skill=skill,
            ability=default_ability,
            conditions=(
                conditions if conditions is not None
                else (actor.get("conditions") or {})
            ),
        )
        if not rows:
            return base, default_ability, []
        total, effective, _modifier, bonus_sources = check_total(
            part,
            actor.get("abilities") or {},
            default_ability=default_ability or "int",
            fallback_total=base,
            rows=rows,
            proficiency_bonus=int(actor.get("proficiency_bonus", 0) or 0),
        )
        return total, effective, bonus_sources

    def _skill_check_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], rng: Any,
        *, skill: str, dc: int, kind: str, events: list[dict[str, Any]],
        sources: list[dict[str, Any]] | None = None, intent_id: str = "",
        context: dict[str, Any] | None = None, rely_on_sight: bool = False,
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """One d20 skill check: the only place a skill is rolled in combat.

        ``kind`` doubles as the event kind and the window settlement kind, which
        is what the pre-roll bonus windows key off (``"hide"``,
        ``"peerless_skill"``...).  Returns the events so far -- possibly ending
        in a pending window -- plus the check row, or ``None`` when a window now
        owns the outcome.

        The DC belongs to the caller: Hide passes a placeholder derived from the
        enemies' Wisdom, which is a registered gap rather than an accident here.
        """

        actor_id = str(actor["actor_id"])
        base_bonus = int(actor["skill_values"].get(skill, 0) or 0)
        conditions = self._effective_conditions(instance, combat, actor)
        bonus, check_ability, bonus_sources = self._skill_check_bonus(
            actor, skill, base_bonus, conditions=conditions,
        )
        declared = list(sources or ())
        # S0-SP2：条件施加的检定劣势。技能检定按"该技能用的属性"匹配——
        # Enfeebled 限定 Strength-based D20 Tests，所以 Acrobatics 用 Dex 时
        # 不吃这个劣势，Athletics 吃。
        for condition_id in check_disadvantage_sources(
            self.catalog.conditions,
            conditions,
            surface="skill_check",
            # 用**本次实际**的属性，不是技能的默认属性：Primal Knowledge 在
            # 狂暴时把 Acrobatics 之类做成力量检定，按默认属性匹配会让
            # Enfeebled 在那类检定上失效（或反过来误伤）。
            ability=check_ability or self._skill_default_ability(skill),
        ):
            declared.append({"code": condition_id, "mode": "disadvantage"})
        # IT-12：穿戴物品按作用域给该技能优势（如精灵靴的 stealth）。
        # 带限定词的轴（``skill:perception:sight``，鹰之眼）只在调用方显式声明
        # 本次检定依赖视觉时生效；无条件轴照常对全部该技能检定生效。
        scopes = [f"skill:{skill}"]
        if rely_on_sight:
            scopes.append(f"skill:{skill}:sight")
        declared.extend(worn_advantage_sources(actor.get("worn"), *scopes))
        for source in SpeciesTraitResolver(self.bundle).check_advantage_event_sources(
            self._feature_character(actor),
            check_ability or self._skill_default_ability(skill),
        ):
            if source not in declared:
                declared.append(source)
        rolls, natural, mode = d20_check_roll(declared, rng)
        floor, floor_sources = self._skill_check_floor(actor, skill)
        effective = max(natural, floor) if floor else natural
        penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions, conditions,
            "ability_check", rng,
        )
        penalty = sum(row["roll"] for row in penalty_rolls)
        item_bonus = worn_ability_check_bonus(actor, skill=skill)
        total = effective + bonus + item_bonus - penalty
        total, revive_penalty = penalized_total(actor, total)
        success = total >= dc
        event: dict[str, Any] = {
            "type": "check.resolved", "kind": kind, "actor_id": actor_id,
            # ``ability`` 历史上装的是技能名（大量消费者按现状读它），所以
            # 有效属性单独一个字段，不改变既有含义。
            "ability": skill, "rolls": rolls, "natural": effective,
            "modifier": bonus, "total": total, "target": dc, "success": success,
            "roll_id": self._roll_id(events, kind, actor_id),
        }
        if item_bonus:
            event["ability_check_bonus"] = item_bonus
        if penalty:
            event["check_penalty"] = penalty
            event["check_penalty_rolls"] = penalty_rolls
        if revive_penalty:
            event["revive_penalty"] = revive_penalty
        if check_ability:
            event["skill"] = skill
            event["effective_ability"] = check_ability
        if bonus_sources:
            event["check_modifier_sources"] = bonus_sources
        if floor:
            event["raw_d20"] = natural
            event["effective_d20"] = effective
            event["d20_floor"] = floor
            event["d20_floor_sources"] = floor_sources
        if mode:
            event["advantage_mode"] = mode
            event["advantage_sources"] = declared
        settlement = {"kind": kind, "intent_id": intent_id, **(context or {})}
        if instance is not None:
            windows = self._skill_check_reroll_offers(
                instance, actor, event, settlement,
            )
            if windows:
                for window in windows:
                    events.append({"type": "dnd2024.decision.pending", **window})
                return events, None
        window = self._ability_check_window_offer(
            instance, combat, actor, event, settlement,
        )
        if window is not None:
            events.append({"type": "dnd2024.decision.pending", **window})
            return events, None
        return events, event

    def _repeat_save_rows(
        self, actor: dict[str, Any], *, at: str = "holder_turn_end",
    ) -> list[tuple[str, dict[str, Any]]]:
        """The conditions that repeat a save at one edge of this actor's turn.

        ``at`` defaults to the end: every spell before S0-SP8 puts it there
        (``blindness_deafness``, ``hold_person``).  Searing Smite is the first
        that saves at the **start** -- "takes 1d6 Fire damage and then makes a
        Constitution saving throw" -- and a snapshot written without the key is
        an end-of-turn save, so old saves keep their behaviour without a
        migration.
        """

        rows: list[tuple[str, dict[str, Any]]] = []
        for condition_id, meta in (actor.get("conditions") or {}).items():
            if not isinstance(meta, dict):
                continue
            repeat = meta.get("save_repeat")
            if not isinstance(repeat, dict):
                continue
            if str(repeat.get("at") or "holder_turn_end") != at:
                continue
            if not str(repeat.get("ability") or "") or int(repeat.get("dc", 0) or 0) <= 0:
                continue
            rows.append((str(condition_id), deepcopy(meta)))
        return rows

    def _repeat_save_check(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        actor_id: str, meta: dict[str, Any], events: list[dict[str, Any]], rng: Any,
        *, condition_id: str = "",
    ) -> dict[str, Any]:
        """Roll one repeated save, without deciding what it does."""

        repeat = meta.get("save_repeat") or {}
        # 法术造成的重复豁免仍是对法术的豁免：条件快照带 ``source_spell_ref``
        # 就是来源为法术的权威标记（cast 路径写入），因此对法术豁免的穿戴优势
        # （法术抗性披风）与 Magic Resistance 在后续回合同样生效。非法术来源
        # 没有这个键，保持普通豁免。
        against_spell = bool(str(meta.get("source_spell_ref") or ""))
        check = self._saving_throw_check(
            instance, combat, actor, actor_id, str(repeat.get("ability") or ""),
            int(repeat.get("dc", 0) or 0), str(meta.get("source_actor_id") or ""), events, rng,
            against_spell=against_spell,
            # 重复豁免是"结束该状态"的那次检定：目的取自条件本身。
            purpose=condition_id,
            defer_window=False,
        )
        check["repeat_save"] = True
        return check

    def _holy_ward_applies(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        source_actor_id: str,
    ) -> bool:
        """Whether the aura holder is being forced to save by a Fiend or Undead."""

        if not source_actor_id:
            return False
        character = self._feature_character(actor)
        if long_effect_active(
            character, "holy_nimbus", world_minutes(instance),
        ) is None:
            return False
        try:
            source = self._actor_view(instance, combat, source_actor_id)
        except Exception:  # noqa: BLE001 - 来源可能是已离场的叙事对象
            return False
        # 名单来自特性参数：改内容不需要改代码。
        declared = self.features.feature_value(
            character, "holy_nimbus", "holy_ward_creature_types", None,
        )
        accepted = {
            str(code).lower() for code in (declared or ("fiend", "undead"))
        }
        return str(source.get("creature_type") or "").lower() in accepted

    def _saving_throw_check(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        actor_id: str, ability: str, dc: int, source_actor_id: str,
        events: list[dict[str, Any]], rng: Any, *, against_spell: bool = False,
        forced_outcome: str = "", purpose: Any = "", defer_window: bool = True,
    ) -> dict[str, Any]:
        """Shared save authority for spells, repeated saves and hit riders.

        Two stat-block traits attach here because this is the only place that
        knows a save is being rolled at all: Magic Resistance (Advantage when
        the effect is a spell) and Legendary Resistance (a failed save becomes
        a success, at the cost of one use).
        """

        # 这颗 d20 属于掷它的人，不属于提交 intent 的人。你放雷鸣波，哥布林掷
        # 豁免——那一掷在规则里是主持人的。承诺式流在这里分流：自己的骰留在自己的
        # 流上，别人的骰走一条独立流（确定性、与你的熵无关）。
        rng = dice_for(instance, rng, actor_id)
        modifier = int(actor["saving_throws"].get(ability, 0) or 0)
        auto_fail = ability in condition_flags(
            self.catalog.conditions, actor["conditions"],
        )["auto_fail_saves"]
        if auto_fail:
            return {
                "type": "check.resolved", "kind": "saving_throw",
                "actor_id": actor_id,
                "source_actor_id": source_actor_id,
                "ability": ability, "rolls": [], "natural": 0,
                "modifier": modifier, "check_bonus": 0, "check_bonus_rolls": [],
                "aura_bonus": 0, "aura_sources": [],
                "total": 0,
                "target": dc, "success": False, "auto_failed": True,
                "roll_id": self._roll_id(events, "saving_throw", actor_id),
            }
        if forced_outcome == "success":
            # Careful Spell：选中的生物直接成功，不掷骰。掷了会让"自动成功"
            # 看起来像一次运气好的豁免，日志里也就无法区分两者。
            return {
                "type": "check.resolved", "kind": "saving_throw",
                "actor_id": actor_id, "source_actor_id": source_actor_id,
                "ability": ability, "rolls": [], "natural": 0,
                "modifier": modifier, "check_bonus": 0, "check_bonus_rolls": [],
                "aura_bonus": 0, "aura_sources": [],
                "total": dc, "target": dc, "success": True,
                "auto_succeeded": True, "metamagic": "careful_spell",
                "roll_id": self._roll_id(events, "saving_throw", actor_id),
            }
        if forced_outcome == "failure":
            # Polymorph 对同阵营目标按"自愿"近似（allied = willing）：直接失败，
            # 不掷骰也不消耗熵，日志里与一次运气差的豁免分得开。
            return {
                "type": "check.resolved", "kind": "saving_throw",
                "actor_id": actor_id, "source_actor_id": source_actor_id,
                "ability": ability, "rolls": [], "natural": 0,
                "modifier": modifier, "check_bonus": 0, "check_bonus_rolls": [],
                "aura_bonus": 0, "aura_sources": [],
                "total": 0, "target": dc, "success": False, "auto_failed": True,
                "roll_id": self._roll_id(events, "saving_throw", actor_id),
            }
        save_sources = self._saving_throw_sources(
            actor, ability, against_spell=against_spell, purpose=purpose,
        )
        if forced_outcome == "disadvantage":
            # Heightened Spell：只改这一条豁免，不写到目标身上。
            save_sources = [
                *save_sources, {"code": "heightened_spell", "mode": "disadvantage"},
            ]
        if self._holy_ward_applies(instance, combat, actor, source_actor_id):
            # Holy Ward：光环持有者被邪魔或亡灵迫使的豁免有优势。来源生物
            # 类型来自权威视图，不由客户端声明。
            save_sources.append({"code": "holy_nimbus", "mode": "advantage"})
        # 被动态 `when.roll == "save"` 的 `modifier.roll` 来源（含迁移 trait
        # 的默认声明，见 `abilities/defaults.py`）。
        save_sources.extend(self._passive_save_sources(
            actor, against_spell=against_spell,
        ))
        # S0-SP2/S0-MV S2：条件施加的豁免优劣势（Enfeebled 限定 Strength-based
        # D20 Tests，Haste 给 Dexterity 豁免优势）。disadvantage 先追加，既有
        # 事件的来源顺序不变。
        for mode in ("disadvantage", "advantage"):
            for condition_id in check_mode_sources(
                self.catalog.conditions,
                actor.get("conditions") or {},
                surface="saving_throw",
                mode=mode,
                ability=ability,
            ):
                save_sources.append({"code": condition_id, "mode": mode})
        save_mode = mode_from_sources(save_sources)
        defer_ctx = defer_context_of(rng) if defer_window else None
        seq = None
        positions: list[int | None] = []
        if defer_ctx is not None and defer_ctx.pending_decision is None:
            seq = defer_ctx.next_seq()
            positions.append(mark_rng(rng))
        first = int(rng.randint(1, 20))
        if save_mode:
            if seq is not None:
                positions.append(mark_rng(rng))
            second = int(rng.randint(1, 20))
        else:
            second = None
        if save_mode == "advantage":
            roll = max(first, second if second is not None else first)
        elif save_mode == "disadvantage":
            roll = min(first, second if second is not None else first)
        else:
            roll = first
        check_bonus_rolls = condition_check_bonus_rolls(
            self.catalog.conditions, actor["conditions"], "saving_throw", rng,
        )
        save_penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions, actor["conditions"], "saving_throw", rng,
        )
        save_penalty = sum(row["roll"] for row in save_penalty_rolls)
        check_bonus = sum(row["roll"] for row in check_bonus_rolls)
        # S0-MV S2：状态给某次豁免的平坦加值/惩罚（Slow 的敏捷豁免 -2）。
        # 与骰式加值分开记，事件里能看出这一项从哪条状态来。
        flat_rows = condition_saving_throw_bonus(
            self.catalog.conditions, actor.get("conditions") or {}, ability,
        )
        flat_bonus = sum(int(row["bonus"]) for row in flat_rows)
        # 光环按本次回合末结算时的位置与失能状态求值，不用施放时快照；
        # 快照里只有 DC 和豁免属性，这两项不随移动变化。
        aura = self._saving_throw_aura_bonus(instance, combat, actor)
        cover = self._cover_save_bonus(instance, combat, actor, ability)
        # IT-2：穿戴物品的平坦加值。它是独立的一项而不是并进 ``modifier``：
        # ``modifier`` 是角色卡派生（属性+熟练），把穿戴态塞进去会让"脱下物品
        # 后 derived 不刷新"成为新 bug。来源追溯走 ``worn`` 投影，不另建列表。
        item_bonus = worn_save_bonus(actor)
        total = (
            roll + modifier + check_bonus - save_penalty + flat_bonus
            + int(aura["bonus"]) + int(cover["bonus"]) + item_bonus
        )
        total, revive_penalty = penalized_total(actor, total)
        total, replacement = self._strength_total_replacement(actor, ability, total)
        check_event = {
            "type": "check.resolved", "kind": "saving_throw",
            "actor_id": actor_id,
            "source_actor_id": source_actor_id,
            "ability": ability,
            "rolls": [value for value in (first, second) if value is not None],
            "natural": roll, "modifier": modifier,
            "check_bonus": check_bonus, "check_bonus_rolls": check_bonus_rolls,
            "aura_bonus": int(aura["bonus"]), "aura_sources": aura["sources"],
            "total": total, "target": dc,
            "success": total >= dc,
            "roll_id": self._roll_id(events, "saving_throw", actor_id),
            **replacement,
        }
        if save_penalty:
            check_event["check_penalty"] = save_penalty
            check_event["check_penalty_rolls"] = save_penalty_rolls
        if int(cover["bonus"]):
            check_event["cover_bonus"] = int(cover["bonus"])
            check_event["cover_sources"] = cover["sources"]
        # 条件性加键：没有穿戴物品的角色，事件形状与引入本片之前一字不变。
        if item_bonus:
            check_event["item_bonus"] = item_bonus
        if revive_penalty:
            check_event["revive_penalty"] = revive_penalty
        if flat_bonus:
            check_event["saving_throw_bonus"] = flat_bonus
            check_event["saving_throw_bonus_sources"] = flat_rows
        if save_sources:
            check_event["advantage_mode"] = save_mode
            check_event["advantage_sources"] = save_sources
        legendary = self._legendary_resistance_events(
            actor, actor_id, total >= dc, events, check_event,
        )
        if legendary["used"]:
            # 掷骰结果原样留着：日志要能看出"这一掷本来是失败的"。
            check_event["success"] = True
            check_event["legendary_resistance"] = legendary["remaining"]
        elif legendary.get("declined"):
            check_event["legendary_resistance_declined"] = True
        if seq is not None:
            self._deferred_after_check(
                instance, rng, actor_id, check_event, "saving_throw",
                positions, seq,
            )
        return check_event

    def _save_repeat_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str, rng: Any,
        *, pending: list[tuple[str, dict[str, Any]]] | None = None,
        at: str = "holder_turn_end",
    ) -> list[dict[str, Any]]:
        """Repeat a condition's save at one edge of the target's own turn.

        Only conditions whose metadata carries a ``save_repeat`` snapshot for
        this ``at`` participate: the ability and DC were frozen when the spell
        landed. A success removes just this target's condition; it never ends
        the caster's concentration, so other targets of an upcast spell keep
        theirs.

        A window pauses this loop rather than the whole turn: the rows it has
        not reached yet travel in the settlement, and the window finisher
        resumes from exactly there.
        """

        actor = self._actor_view(instance, combat, actor_id)
        rows = list(pending) if pending is not None else self._repeat_save_rows(actor, at=at)
        events: list[dict[str, Any]] = []
        while rows:
            condition_id, meta = rows.pop(0)
            check = self._repeat_save_check(
                instance, combat, actor, actor_id, meta, events, rng,
                condition_id=condition_id,
            )
            settlement = {
                "surface": "repeat_save", "condition": condition_id,
                "remaining": [list(row) for row in rows],
                "repeat_meta": deepcopy(meta),
                "target_id": actor_id,
                "source": str(meta.get("source_actor_id") or actor_id),
            }
            windows = self._repeat_save_reroll_offers(
                instance, actor, check, settlement,
            )
            if windows:
                for window in windows:
                    events.append({"type": "dnd2024.decision.pending", **window})
                return events
            window = self._save_window_offer(
                instance, combat, actor, check,
                settlement,
                "save", source=str(meta.get("source_actor_id") or actor_id),
                target_id=actor_id,
            )
            if window is not None:
                events.append({"type": "dnd2024.decision.pending", **window})
                return events
            events.append(check)
            events.extend(self._consume_save_markers(actor_id, actor))
            if check["success"]:
                events.append({
                    "type": "condition.removed", "target_id": actor_id,
                    "condition": condition_id, "reason": "save_repeat",
                })
                continue
            # 失败可以是"维持"（Hold Person）也可以是"升级"（Sleep：第二次失败
            # 改为昏迷）。升级项写在 `condition.applied.repeat_fail` 里，用的是
            # 同一套效果项与同一个渲染器——升级后的状态要带自己的来源与期限。
            events.extend(self._repeat_fail_events(
                actor_id, condition_id, meta, now_minute=self._logical_minutes(instance),
            ))
        return events

    def _repeat_fail_events(
        self, actor_id: str, condition_id: str, meta: dict[str, Any], *, now_minute: int,
    ) -> list[dict[str, Any]]:
        """Apply what a *failed* repeat save turns the condition into.

        The old instance is removed first: an escalation replaces the state, it
        does not stack a second one on top (Unconscious already implies
        Incapacitated). Whoever reads the log then sees one ending and one
        beginning, not two live conditions with different end times.
        """

        items = meta.get("repeat_fail")
        if not isinstance(items, list) or not items:
            return []
        events: list[dict[str, Any]] = [{
            "type": "condition.removed", "target_id": actor_id,
            "condition": condition_id, "reason": "save_repeat",
        }]
        for item in items:
            if not isinstance(item, dict):
                continue
            # 每项按**自己的** `lifetime` 算期限：升级后的状态通常比原来那条
            # 活得久（睡眠术：失能到回合结束，昏迷到法术结束）。沿用父条件的
            # 期限会让它在同一个时刻被清掉——升级了个寂寞。
            source = EffectSource(
                order=ORDER_SPELL,
                ref=str(meta.get("source_spell_ref") or ""),
                level=int(meta.get("source_spell_level") or 0),
                save_dc=int((meta.get("save_repeat") or {}).get("dc") or 0) or None,
                concentration_owner=str(meta.get("concentration_owner") or ""),
                duration_text=duration_of(item, str(meta.get("duration") or "combat")),
            )
            upgraded = render_effect(
                item, target_id=actor_id,
                source_actor_id=str(meta.get("source_actor_id") or actor_id),
                source=source,
            )
            if meta.get("source_rider") == "save_action":
                for event in upgraded:
                    event["source_rider"] = meta["source_rider"]
            stamp_turn_duration_events(upgraded, now_minute=now_minute)
            for event in upgraded:
                # S0-MM14：升级发生在持有者自己的回合末（重复豁免之后）。
                # 新状态的计数器从下一个回合末开始走，不能在同一批的
                # turn.advanced 里先扣掉一格——"昏迷 10 分钟"不该当场变 9:59。
                if (
                    event.get("type") == "condition.applied"
                    and event.get("turns_remaining") is not None
                    and not event.get("concentration_owner")
                ):
                    event["expires_after"] = 2
            events.extend(upgraded)
        return events

    def _death_save_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        actor_id = str(intent["actor_id"])
        actor = self._actor_view(instance, combat, actor_id)
        character = self._feature_character(actor)
        advantage_sources = list(
            self.features.feature_flag_source_rows(character, "death_save_advantage")
        )
        crit_threshold = int(self.features.min_feature_value(
            character, "death_save_crit_threshold", 20,
        ))
        # Lucky's advantage face is declared before the roll and consumed
        # unconditionally; validation proves the pool exists and has a point.
        spend_luck = bool(intent.get("spend_luck"))
        if spend_luck:
            # Lucky is a feat, not a class feature: it has no class owner to
            # report, and the pre-existing attack-roll provenance says the same.
            advantage_sources.append({"code": "lucky", "mode": "advantage"})
        disadvantage_sources = [
            {"code": condition_id, "mode": "disadvantage"}
            for condition_id in check_disadvantage_sources(
                self.catalog.conditions, actor.get("conditions") or {},
                surface="saving_throw",
            )
        ]
        death_sources = [
            {**source, "mode": "advantage"} for source in advantage_sources
        ] + disadvantage_sources
        mode = mode_from_sources(death_sources) if death_sources else ""
        first = int(rng.randint(1, 20))
        second = int(rng.randint(1, 20)) if mode else None
        if mode == "advantage":
            roll = max(first, second if second is not None else first)
        elif mode == "disadvantage":
            roll = min(first, second if second is not None else first)
        else:
            roll = first
        # A death saving throw is still a saving throw, so conditional d4s
        # (Bless) apply after the d20 faces and before the outcome is read.
        check_bonus_rolls = condition_check_bonus_rolls(
            self.catalog.conditions, actor["conditions"], "saving_throw", rng,
        )
        save_penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions, actor["conditions"], "saving_throw", rng,
        )
        save_penalty = sum(row["roll"] for row in save_penalty_rolls)
        check_bonus = sum(row["roll"] for row in check_bonus_rolls)
        # Aura of Protection covers death saves too.  The bonus is itemised
        # rather than folded into ``modifier`` so the event still shows a bare
        # d20 plus separately-attributable sources.
        aura = self._saving_throw_aura_bonus(instance, combat, actor)
        item_bonus = worn_save_bonus(actor)
        modifier = (
            int(actor["proficiency_bonus"])
            if self.features.saving_throw_proficiency_all(character) else 0
        )
        total = roll + modifier + check_bonus - save_penalty + int(aura["bonus"]) + item_bonus
        total, revive_penalty = penalized_total(actor, total)
        check_event = {
            "type": "check.resolved", "kind": "death_save", "actor_id": actor_id,
            "rolls": [value for value in (first, second) if value is not None],
            "natural": roll, "modifier": modifier,
            "check_bonus": check_bonus,
            "check_bonus_rolls": check_bonus_rolls, "bless_bonus": check_bonus,
            "aura_bonus": int(aura["bonus"]), "aura_sources": aura["sources"],
            "total": total,
            "target": 10,
            "success": roll != 1 and (roll >= crit_threshold or total >= 10),
            "roll_id": f"death_save:{actor_id}:1",
        }
        if save_penalty:
            check_event["check_penalty"] = save_penalty
            check_event["check_penalty_rolls"] = save_penalty_rolls
        if item_bonus:
            check_event["item_bonus"] = item_bonus
        if revive_penalty:
            check_event["revive_penalty"] = revive_penalty
        if mode:
            check_event["advantage_mode"] = mode
        if death_sources and not mode:
            check_event["cancelled"] = True
        if advantage_sources:
            check_event["advantage_sources"] = [
                {**source, "mode": "advantage"} for source in advantage_sources
            ]
        if disadvantage_sources:
            check_event["disadvantage_sources"] = disadvantage_sources
        if crit_threshold != 20:
            # Named for this save on purpose: ``crit_threshold`` already means
            # the attack crit range elsewhere in the same event shape.
            check_event["death_save_crit_threshold"] = crit_threshold
        events: list[dict[str, Any]] = []
        if spend_luck:
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
                "resource_id": "lucky_points",
            })
        windows = self._death_save_reroll_offers(instance, actor, check_event)
        if windows:
            for window in windows:
                events.append({"type": "dnd2024.decision.pending", **window})
            return events
        window = self._death_save_check_window(instance, combat, actor, check_event)
        if window is not None:
            # The save has been rolled but its failures are not yet applied:
            # nothing is irreversible until the window owner decides.
            events.append({"type": "dnd2024.decision.pending", **window})
            return events
        events.append(check_event)
        # 死亡豁免同样是豁免：劣势必在这里被用掉，不能留到"复活后的第一次豁免"。
        events.extend(self._consume_save_markers(actor_id, actor))
        events.extend(
            self._death_save_outcome_events(instance, combat, actor, check_event, rng)
        )
        return events

    def _death_save_outcome_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        check: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Apply a resolved death save to the stable/dead tally.

        Shared by the straight-through path and the window finisher; the only
        values a window can change are the save total and its success flag, so
        the natural-roll special cases stay authoritative here.
        """

        actor_id = str(actor["actor_id"])
        roll = int(check.get("natural", 0) or 0)
        crit_threshold = int(check.get("death_save_crit_threshold", 20) or 20)
        successes = int(actor["death_saves"].get("successes", 0) or 0)
        failures = int(actor["death_saves"].get("failures", 0) or 0)
        hp = 0
        if roll >= crit_threshold:
            hp = 1
            successes = failures = 0
        elif roll == 1:
            failures += 2
        elif bool(check.get("success")):
            successes += 1
        else:
            failures += 1
        stable = successes >= 3
        dead = failures >= 3
        settled_condition = "dead" if dead else "stable" if stable else ""
        record: dict[str, Any] = {
            "type": "dnd2024.death_save.resolved", "actor_id": actor_id,
            # §4.5.4 asks for the natural face, but
            # test_dark_ones_own_luck_adds_a_d10_to_a_failed_death_save
            # pins the window-boosted total here and sits outside this
            # slice's file whitelist.  Recorded as a deviation instead of
            # changing another slice's test.
            "roll": int(check.get("total", roll) or roll),
            "successes": min(successes, 3), "failures": min(failures, 3),
            "stable": stable, "dead": dead, "hp": hp,
        }
        if stable:
            # 1d4 小时在这儿掷：玩家当场看到骰面与"几小时后醒来"，重放也不重掷。
            # 等到时间推进再掷，骰子既没人看见，批量跨天还要回头补掷。
            record.update(stable_wake(world_minutes(instance), rng))
        return [
            record,
            *([] if hp else self._end_turn_events(
                instance, combat, rng, settled_condition=settled_condition,
            )),
        ]

    def _stabilize_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        actor = self._actor_view(instance, combat, str(intent["actor_id"]))
        target_id = str(intent["target_id"])
        roll = int(rng.randint(1, 20))
        medicine = int(actor["skill_values"].get("medicine", 0) or 0)
        floor, floor_sources = self._skill_check_floor(actor, "medicine")
        effective = max(roll, floor) if floor else roll
        item_bonus = worn_ability_check_bonus(actor)
        total, revive_penalty = penalized_total(actor, effective + medicine + item_bonus)
        success = total >= 10
        check: dict[str, Any] = {
            "type": "check.resolved", "kind": "medicine", "actor_id": actor["actor_id"],
            "target_id": target_id, "rolls": [roll], "natural": effective,
            "modifier": medicine, "total": total, "target": 10,
            "success": success,
            **({"ability_check_bonus": item_bonus} if item_bonus else {}),
            **({"revive_penalty": revive_penalty} if revive_penalty else {}),
        }
        if floor:
            check["raw_d20"] = roll
            check["effective_d20"] = effective
            check["d20_floor"] = floor
            check["d20_floor_sources"] = floor_sources
        events = [{
            "type": "dnd2024.action.spent", "actor_id": actor["actor_id"],
            "resource": self._spend_action_resource(combat), "amount": 1,
        }, check]
        if success:
            # "稳定"是稳定动作的机制结果，不是可配内容：item 在这里构造，
            # 但仍走同一个渲染器——出口只有一个，形状才只有一套。
            wake = stable_wake(world_minutes(instance), rng)
            for rendered in render_effect(
                {"condition": {"code": "stable"},
                 "lifetime": {"duration": "until_healed"}},
                target_id=target_id, source_actor_id=str(actor["actor_id"]),
                source=EffectSource(order=ORDER_PLAIN),
            ):
                # 骰是这次稳定的结果，不是"效果带的修饰"：贴在同一件事上，
                # 但贴在渲染之后，避免挤进 `ORDER_PLAIN` 那道键序检查。
                if rendered.get("condition") == "stable":
                    rendered.update(wake)
                events.append(rendered)
        return events

    def _finish_relentless_rage(
        self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Resolve the zero-HP survival window.

        Declining or failing submits the held damage, so the ordinary 0 HP
        consequences run exactly once.  A success replaces those consequences
        with ``hp = 2 x Barbarian level``; the Rage never ended, so nothing has
        to be restored afterwards and no healing trigger fires.  Every actual
        use -- success or failure -- raises the next DC; a decline does not.
        """

        actor_id = str(decision["actor_id"])
        damage_event = deepcopy(decision["damage_event"])
        events: list[dict[str, Any]] = [{
            "type": "dnd2024.decision.cleared", "decision_id": decision["decision_id"],
            "option": intent["option"],
        }]
        if intent["option"] != "use":
            events.append(damage_event)
            return events
        actor = self._actor_view(instance, combat, actor_id)
        ability = str(decision.get("save_ability") or "con")
        dc = int(decision["dc"])
        modifier = int(actor["saving_throws"].get(ability, 0) or 0)
        sources = self._saving_throw_sources(actor, ability)
        mode = mode_from_sources(sources)
        first = int(rng.randint(1, 20))
        second = int(rng.randint(1, 20)) if mode else None
        if mode == "advantage":
            natural = max(first, second if second is not None else first)
        elif mode == "disadvantage":
            natural = min(first, second if second is not None else first)
        else:
            natural = first
        bonus_rolls = condition_check_bonus_rolls(
            self.catalog.conditions, actor["conditions"], "saving_throw", rng,
        )
        save_penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions, actor["conditions"], "saving_throw", rng,
        )
        save_penalty = sum(row["roll"] for row in save_penalty_rolls)
        bonus = sum(row["roll"] for row in bonus_rolls)
        aura = self._saving_throw_aura_bonus(instance, combat, actor)
        item_bonus = worn_save_bonus(actor)
        total = natural + modifier + bonus - save_penalty + int(aura["bonus"]) + item_bonus
        total, revive_penalty = penalized_total(actor, total)
        success = total >= dc
        check: dict[str, Any] = {
            "type": "check.resolved", "kind": "saving_throw", "actor_id": actor_id,
            "ability": ability,
            "rolls": [value for value in (first, second) if value is not None],
            "natural": natural, "modifier": modifier,
            "check_bonus": bonus, "check_bonus_rolls": bonus_rolls,
            "aura_bonus": int(aura["bonus"]), "aura_sources": aura["sources"],
            "total": total, "target": dc, "success": success,
            "feature_id": "relentless_rage", "trigger": "zero_hp",
        }
        if save_penalty:
            check["check_penalty"] = save_penalty
            check["check_penalty_rolls"] = save_penalty_rolls
        if item_bonus:
            check["item_bonus"] = item_bonus
        if revive_penalty:
            check["revive_penalty"] = revive_penalty
        if sources:
            check["advantage_mode"] = mode
            check["advantage_sources"] = sources
        events.append(check)
        events.extend(self._consume_save_markers(actor_id, actor))
        # DC 递增写在 save 之后、结果之前：失败也是一次实际使用。
        events.append({
            "type": "dnd2024.feature_state.set", "actor_id": actor_id,
            "feature_id": "relentless_rage", "owner": "class:barbarian",
            "values": {"next_dc": dc + int(decision.get("dc_step") or 5)},
        })
        if not success:
            events.append(damage_event)
            return events
        maximum = int(actor.get("max_hp", 0) or 0)
        target_hp = int(decision.get("hp_amount", 0) or 0)
        if maximum > 0:
            target_hp = min(maximum, target_hp)
        events.append({
            "type": "resource.changed", "resource": "hp", "target_id": actor_id,
            "delta": target_hp - int(actor.get("hp", 0) or 0), "amount": 0,
            # ``healing`` 只用于拒绝临时 HP 吸收：这是"HP 改为某值"，不是伤害。
            "healing": True,
            "relentless_rage": True, "save_total": total, "dc": dc,
            "hp_after": target_hp,
        })
        return events
