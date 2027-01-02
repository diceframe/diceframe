"""Attack resolution: the attack roll, its declaration state, and its outcome.

One of the resolution mixins; the engine composes them. The class holds no
state of its own."""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any
from src.rulesets.dnd2024.character.builder import ability_modifier
from ..character.item_targets import first_owned_instance_id
from .effect_items import (
    ORDER_SOURCE_FEATURE,
    EffectSource,
    render_effect,
)
from .primitives import (
    CombatIntentError,
    attack_damage_parts,
    weapon_attack_is_ranged,
    two_handed_weapon_refs,
)
from .ability_rules import AbilityRuleContext
from .check_modes import (
    condition_check_bonus_rolls,
    condition_check_penalty_rolls,
    condition_flags,
    mode_from_sources,
)
from ..items.worn import worn_critical_defense
from .attack_crit import attack_hit_and_critical
from .equipment_view import worn_attack_bonus, worn_grants_weapon_proficiency
from .flanking import flanking_bonus_rolls, flanking_source
from src.rulesets.dnd2024.options import option_values
from src.rulesets.dnd2024.features.feat_parameters import (
    grapple_with_unarmed_damage,
)
from src.rulesets.dnd2024.features.attack_declarations import (
    BRUTAL_STRIKE, LIGHT_EXTRA_ATTACK, PACT_WEAPON_DAMAGE_KEY, SACRED_WEAPON,
    declaration_value,
light_extra_attack_source,
    unarmed_option,
)
from .multiattack_sequence import (
    EV_TRUNCATED as _ms_EV_TRUNCATED, attack_only_steps as _ms_attack_only_steps,
    is_continuation_intent as _ms_is_continuation_intent, is_step_mode as _ms_is_step_mode,
    sequence_id_for as _ms_sequence_id_for, started_event as _ms_started_event,
    step_event as _ms_step_event,
)
from .multiattack_parts import (
    multiattack_action_targets,
    multiattack_cast_placed,
    multiattack_cast_targets,
    multiattack_scope,
)
from .reaction_spells import effective_armor_class
from .revive_penalty import penalized_total
from .spellcasting_intent import (
    spellcasting_cast_payload,
    spellcasting_slot_level,
)
from .weapon_masteries import nick_active
from .triggered_attacks import wants_granted_attack


def _apply_damage_events(
    events: list[dict[str, Any]], target_id: str, hp: int, temp_hp: int,
) -> tuple[int, int]:
    """Replay this batch's HP / temp-HP events for one target.

    ``combat`` is a read-only snapshot until ``apply_batch``, so a Multiattack
    that asks "is the target still standing" between two parts has to apply the
    events it just produced itself.  Temp HP absorbs first, exactly like
    ``reducer_health.apply_hp_change``: without that, a target with 10 HP and
    20 temp HP would look defeated after the first 15-point hit and the rest of
    the sequence would be dropped incorrectly.
    """

    for event in events:
        if event.get("type") != "resource.changed":
            continue
        if str(event.get("target_id") or "") != str(target_id):
            continue
        resource = str(event.get("resource") or "hp")
        if resource == "temp_hp":
            temp_hp = max(temp_hp, int(event.get("amount", 0) or 0))
            continue
        if resource != "hp":
            continue
        delta = int(event.get("delta", 0) or 0)
        if delta < 0 and temp_hp > 0 and not event.get("healing"):
            absorbed = min(temp_hp, -delta)
            temp_hp -= absorbed
            delta += absorbed
        hp = max(0, hp + delta)
    return hp, temp_hp


class CombatAttackResolutionMixin:
    """Attack resolution: the attack roll, its declaration state, and its outcome."""

    __slots__ = ()

    if TYPE_CHECKING:
        _ally_within: Any
        _passive_attack_sources: Any
        _defensive_tactics_sources: Any
        _feature_character: Any
        features: Any
        def _brutal_strike_dice(self, character: Any) -> str:
            ...
        @staticmethod
        def _feature_used_this_turn(
            combat: dict[str, Any], actor_id: str, feature_id: str,
        ) -> bool:
            ...
        _actor_view: Any
        _action_usage: Any
        _declared_action: Any
        _multiattack_parts: Any
        _settle_save_action_for_target: Any
        _attack_check_window_offer: Any
        _attack_cost_event: Any
        _consume_attack_conditions: Any
        _cover_record: Any
        _declared_attack: Any
        _distance: Any
        _effective_conditions: Any
        _failed_attack_window_offer: Any
        _hit_settlement_events: Any
        _attack_reroll_offers: Any
        _attack_post_roll_events: Any
        _punch_and_grab_marker: Any
        _unarmed_option_events: Any
        _miss_mastery_events: Any
        _multiattack_mark_events: Any
        @staticmethod
        def _roll_id(
            events: list[dict[str, Any]], kind: str, actor_id: str,
        ) -> str:
            ...
        _sacred_weapon_bonus: Any
        _sacred_weapon_bonus_value: Any
        _sacred_weapon_events: Any
        _spell_end_trigger_events: Any
        _enemy_cast_part_events: Any
        spells: Any
        catalog: Any

    @staticmethod
    def attack_ability(actor: dict[str, Any], weapon: dict[str, Any]) -> str:
        """Which ability modifier this weapon attack uses.

        One authority for a rule that used to be written twice: the attack
        resolver chose it and the pre-roll preview guessed it separately, so a
        preview could show a different ability than the roll used.  A real
        ranged weapon is Dexterity; Finesse picks the better of the two;
        Thrown melee weapons keep the melee ability (2024 Thrown); and a
        feature-declared ``ability_choice`` (Martial Arts) covers Unarmed
        Strikes and Monk weapons without the combat layer naming a class.
        Form attacks (Wild Shape stat-block attacks) use the stat block's own
        bonuses instead of a character ability, so every caller -- the roll
        itself and the pre-roll preview alike -- must read ``""``.
        """

        if weapon.get("source") == "form":
            return ""
        abilities = actor.get("abilities") or {}
        if bool(weapon.get("ranged")):
            return "dex"
        ability = "str"
        if weapon.get("finesse"):
            ability = max(
                ("str", "dex"),
                key=lambda key: ability_modifier(abilities.get(key, 10)),
            )
        choices = [
            str(key) for key in weapon.get("ability_choice") or []
            if str(key) in abilities
        ]
        if choices:
            ability = max(
                choices, key=lambda key: ability_modifier(abilities.get(key, 10)),
            )
        return ability

    @staticmethod
    def attack_range_disadvantage(weapon: dict[str, Any], distance: int) -> bool:
        """Whether this attack is past its normal range but still in long range.

        S0-MM8j：同时有近战与远程两档的攻击（"reach 5 ft. or range 20/60 ft."），
        ``range`` 是贴身触及。超出触及就是在用远程那一档，边界要换成 ``ranged``
        的两档——否则 10 尺投矛会被判成"长射程劣势"。
        """

        normal = int(weapon.get("thrown_range") or weapon.get("range", 5) or 5)
        maximum = int(
            weapon.get("long_range") or weapon.get("thrown_range")
            or weapon.get("range", 5) or 5
        )
        ranged = weapon.get("ranged")
        if isinstance(ranged, dict):
            melee = int(weapon.get("range", 5) or 5)
            far_short = int(ranged.get("range") or 0)
            far_long = int(ranged.get("long_range") or far_short)
            if far_short > 0 and int(distance) > melee:
                normal, maximum = far_short, max(far_long, melee)
        return normal < int(distance) <= maximum

    def _attack_check_mode(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target: dict[str, Any], range_disadvantage: bool, *,
        ability: str, declared_reckless: bool, spend_luck: bool = False,
        use_grant: bool = True, opportunity: bool = False, melee: bool = False,
        options: dict[str, str | int] | None = None,
    ) -> dict[str, Any]:
        """Every Advantage/Disadvantage source on a weapon attack roll.

        The registry supplies condition-borne sources (including the
        target-side Advantage that Reckless grants to attackers), and this
        method adds the code facts that are not conditions: Lucky's declared
        face, Reckless's *Strength-only* self-Advantage, untrained armor, and
        the table rule for Flanking.

        ``melee`` is passed in rather than derived here: this method never sees
        the weapon, and guessing "is it melee" from ``range_disadvantage``
        would silently grant Flanking to a bow at point-blank range.

        ``options`` is the already-read rules-option slot.  The caller reads it
        once for the whole attack (the bonus die below needs the same values);
        leaving it out costs a full deep copy of the ruleset state, event
        ledger included, on every attack.

        Reckless cannot live in the condition registry because the registry
        cannot say "only Strength rolls": a Dexterity Barbarian would get
        Advantage on every attack it makes.  The ability comes from the
        declaration, so a second feature offering the same shape only needs
        its own declaration.
        """

        from .check_modes import attack_mode, mode_from_sources

        extra: list[dict[str, Any]] = []
        if spend_luck:
            extra.append({"code": "lucky", "mode": "advantage"})
        character = self._feature_character(actor)
        condition = str(self.features.feature_value(
            character, "reckless_attack", "self_condition", "",
        ) or "")
        declared_ability = str(self.features.feature_value(
            character, "reckless_attack", "ability", "",
        ) or "")
        if condition and declared_ability and declared_ability == ability and (
            declared_reckless or condition in (actor.get("conditions") or {})
        ):
            extra.append({"code": "reckless", "mode": "advantage"})
        # Studied Attacks 的标记是"攻击者 -> 目标"的一条状态，不是条件：
        # 它跟着攻击者走、只对同一个目标生效，挂在目标身上会让所有攻击者
        # 一起受益。
        mark_kind = str(self.features.feature_value(
            character, "studied_attacks", "mark_kind", "",
        ) or "")
        if mark_kind and self._studied_mark(
            combat, str(actor["actor_id"]), str(target["actor_id"]),
        ):
            extra.append({
                "code": "studied_attacks",
                "mode": str(self.features.feature_value(
                    character, "studied_attacks", "mode", "",
                ) or "advantage"),
            })
        # 被动态 `when.roll == "attack"` 的 `modifier.roll` 来源（含迁移 trait
        # 的默认声明，见 `abilities/defaults.py`）按有效规则序追加。
        extra.extend(self._passive_attack_sources(
            instance, combat, actor, target, melee=melee,
        ))
        # 猎人 7 的防御战术：两个选项都是"这一掷"的事实，不是条件，来源在
        # 各自的模块里合成（`combat/defensive_tactics.py`）。
        extra.extend(
            self._defensive_tactics_sources(
                combat, actor, target, opportunity=opportunity,
            )
        )
        # 桌规夹击：成立条件是"两个位置事实 + 这一桌开了它"，不是任何一方
        # 身上的状态，所以注入来源而不是往条件注册表里塞一条隐式条件。
        extra.extend(
            flanking_source(
                self, instance, combat, actor, target, melee=melee,
                options=options if options is not None else option_values(instance),
            )
        )
        check_mode = attack_mode(
            self, instance, actor, target, range_disadvantage,
            use_grant=use_grant, extra_sources=tuple(extra), combat=combat,
            ranged=not melee, ability=ability,
        )
        # 未受训护甲：武器/徒手攻击（力/敏掷骰）具有劣势。这里内联而不进
        # check_modes，因为 spell_attack 也用 attack_mode 但走施法属性，不能误伤。
        if bool((actor.get("armor_training") or {}).get("untrained_armor_worn")):
            sources = [
                *check_mode["sources"],
                {"code": "untrained_armor", "mode": "disadvantage"},
            ]
            check_mode = {"mode": mode_from_sources(sources), "sources": sources}
        return check_mode

    def _attack_declaration_state(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        intent: dict[str, Any], weapon: dict[str, Any], ability: str,
        target_id: str,
    ) -> dict[str, Any]:
        """Read the pre-roll declarations this intent makes, already qualified.

        This is "may the declaration take effect", not "is the submission
        legal": validation owns rejection, and the internal attack paths
        (Opportunity Attacks, grant-provided attacks) never carry these
        fields.  Every gate fails closed, so a directly called resolution
        cannot hand out an effect the character has not earned.
        """

        state: dict[str, Any] = {
            "reckless": False, "reckless_condition": "", "reckless_duration": "",
            "brutal": False, "brutal_effects": [], "brutal_dice": "",
            "track_roll": False, "studied_consumed": False, "studied_kind": "",
            "target_id": str(target_id),
        }
        if actor["kind"] not in {"player", "companion"}:
            return state
        character = self._feature_character(actor)
        actor_id = str(actor["actor_id"])

        def parameter(feature_id: str, key: str) -> Any:
            return self.features.feature_value(character, feature_id, key, None)

        if self.features.has_feature(character, "reckless_attack"):
            condition = str(parameter("reckless_attack", "self_condition") or "")
            duration = str(parameter("reckless_attack", "condition_duration") or "")
            declared = bool(intent.get("reckless_attack"))
            # 只在"本回合第一次掷骰之前的真实声明"时落条件；声明与否由
            # validation 校验，这里的 already 检查防的是同一回合重复声明：
            # 重挂一次会让到期时间被无意延长。声明本身不限于力量攻击——
            # 规则只把 Advantage *给予*力量掷骰，没说不许在敏捷攻击时声明。
            if (
                declared and condition and duration
                and condition not in (actor.get("conditions") or {})
            ):
                state["reckless"] = True
                state["reckless_condition"] = condition
                state["reckless_duration"] = duration
            # 每次*自己回合内*的攻击掷骰都记一笔，Reckless 的"第一次"窗口靠它
            # 判定。反应里打出的攻击（借机攻击、Retaliation）不算：它们既开不了
            # 也关不了这个窗口，记下来只会让每个既有反应攻击多出一个与规则无关
            # 的事件。
            own_turn = str(
                (combat.get("economy") or {}).get("actor_id") or ""
            ) == actor_id
            state["track_roll"] = own_turn

        mark_kind = str(parameter("studied_attacks", "mark_kind") or "")
        if mark_kind and self._studied_mark(combat, actor_id, str(target_id)):
            state["studied_consumed"] = True
            state["studied_kind"] = mark_kind

        if declaration_value(intent, BRUTAL_STRIKE) and self.features.has_feature(
            character, "brutal_strike",
        ):
            required = str(parameter("brutal_strike", "requires_declaration") or "")
            ready = state["reckless"]
            if required and not ready:
                ready = str(parameter(required, "self_condition") or "") in (
                    actor.get("conditions") or {}
                )
            dice = self._brutal_strike_dice(character)
            upgrade_level = int(parameter("brutal_strike", "upgrade_level") or 0)
            class_state = self.features.class_state(character)
            level = int(class_state[1]) if class_state else 0
            allowed = [str(value) for value in parameter(
                "brutal_strike", "effect_options",
            ) or []]
            if self.features.has_feature(character, "improved_brutal_strike"):
                allowed.extend(
                    str(value) for value in parameter(
                        "improved_brutal_strike", "additional_effect_options",
                    ) or []
                )
            cap = int(parameter("brutal_strike", "effects_per_use") or 0)
            if level >= upgrade_level:
                cap = int(
                    parameter("brutal_strike", "effects_per_use_upgrade") or cap
                )
            submitted = intent.get("brutal_strike_effects")
            effects = [str(value) for value in submitted or []]
            if (
                ready and dice and parameter("brutal_strike", "ability") == ability
                and len(effects) <= cap
                and len(set(effects)) == len(effects)
                and all(value in allowed for value in effects)
                and not self._feature_used_this_turn(combat, actor_id, "brutal_strike")
            ):
                state["brutal"] = True
                state["brutal_effects"] = effects
                state["brutal_dice"] = dice
        return state

    def _attack_declaration_events(
        self, combat: dict[str, Any], actor_id: str, target_id: str,
        declaration: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """The events a pre-roll declaration owes, in the order it owes them."""

        events: list[dict[str, Any]] = []
        round_index = int(combat.get("round", 0))
        turn_index = int(combat.get("turn_index", 0))
        if declaration["reckless"]:
            # "Until the start of your next turn" is an expiry the engine
            # resolves by comparing this field to whoever's turn begins, so it
            # has to name the declarer even though the target is also the
            # declarer.  Without it the condition would never come off.
            events.extend(render_effect(
                {"condition": {"code": declaration["reckless_condition"]},
                 "lifetime": {"duration": declaration["reckless_duration"]}},
                target_id=actor_id, source_actor_id=actor_id,
                source=EffectSource(order=ORDER_SOURCE_FEATURE, extra=(
                    ("source_feature", "reckless_attack"),
                )),
            ))
        if declaration["track_roll"]:
            events.append({
                "type": "dnd2024.attack_roll.recorded", "actor_id": actor_id,
                "round": round_index, "turn_index": turn_index,
            })
        if declaration["brutal"]:
            # 选择在掷骰之前就被消耗：未命中也是花掉了这次 Brutal Strike，
            # 不能改投另一次攻击。记账放在这里，命中结算就不再重复记账。
            events.append({
                "type": "dnd2024.feature.used", "actor_id": actor_id,
                "feature_id": "brutal_strike",
                "round": round_index, "turn_index": turn_index,
            })
        if declaration["studied_consumed"]:
            # 标记在掷骰前消费：命中与未中都结束旧标记，未中时再由
            # ``_studied_mark_events`` 建一个新的，两次不互相叠加。
            events.append({
                "type": "dnd2024.attack_mark.cleared", "actor_id": actor_id,
                "kind": declaration["studied_kind"], "target_id": target_id,
            })
        return events

    def _studied_mark(
        self, combat: dict[str, Any], actor_id: str, target_id: str,
    ) -> dict[str, Any] | None:
        """One attacker's Studied Attacks mark against one creature."""

        marks = combat.get("attack_marks")
        if not isinstance(marks, dict):
            return None
        studied = marks.get("studied")
        if not isinstance(studied, dict):
            return None
        per_actor = studied.get(str(actor_id))
        if not isinstance(per_actor, dict):
            return None
        row = per_actor.get(str(target_id))
        return row if isinstance(row, dict) else None

    def _studied_mark_events(
        self, actor: dict[str, Any], target_id: str,
    ) -> list[dict[str, Any]]:
        """Create the mark a missed attack leaves behind."""

        if actor["kind"] not in {"player", "companion"}:
            return []
        character = self._feature_character(actor)
        kind = str(self.features.feature_value(
            character, "studied_attacks", "mark_kind", "",
        ) or "")
        expiry = str(self.features.feature_value(
            character, "studied_attacks", "expiry", "",
        ) or "")
        if not kind or not expiry:
            return []
        return [{
            "type": "dnd2024.attack_mark.set", "actor_id": str(actor["actor_id"]),
            "kind": kind, "target_id": str(target_id),
            # 1 表示"撑过攻击者的下一个回合"：回合开始递减，见 engine 的到期逻辑。
            "turns_remaining": 1, "expiry": expiry,
        }]

    def _sundering_bonus(
        self, target: dict[str, Any], actor_id: str,
    ) -> tuple[int, str]:
        """The flat bonus another creature's Sundering Blow lends this roll.

        Read from the *condition* the Barbarian left behind, never from the
        attacker's own features: the beneficiary is "another creature", which
        by definition does not own Improved Brutal Strike.  Returns ``(0, "")``
        for the creature that applied it, so the Barbarian never spends its own
        setup on its own next swing.
        """

        # 受益者不需要拥有任何特性，只看目标身上留下了什么。
        for condition_id, stored in (target.get("conditions") or {}).items():
            if not isinstance(stored, dict):
                continue
            if str(stored.get("source_feature") or "") != "improved_brutal_strike":
                continue
            if str(stored.get("source_actor_id") or "") == str(actor_id):
                continue
            bonus = int(stored.get("attack_bonus") or 0)
            if bonus:
                return bonus, str(condition_id)
        return 0, ""

    def _multiattack_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """One intent, N attacks, one action.

        The action is bought once: the first part that does anything opens the
        budget (``attacks_per_action`` = total) and every following attack
        spends from it, which is exactly how the Attack action's extra attacks
        are paid.  Because a save-action part may come first ("uses Roar, then
        makes two Claw attacks"), that part buys the action when it is the
        batch's first work; otherwise a batch that truncates before reaching its
        first attack would get the action for free.
        Two things can end a Multiattack early, and both say so in the ledger
        rather than silently dropping the rest: the target being defeated, and a
        decision window opening (a Shield that must be answered before the next
        die can be rolled).  In the window case the untouched attacks stay
        available, so the GM can finish them as ordinary attacks.
        """

        actor_id = str(intent["actor_id"])
        target_id = str(intent["target_id"])
        actor = self._actor_view(instance, combat, actor_id)
        action = self._declared_action(actor, intent)
        if action is None:  # pragma: no cover - validation guards this
            raise CombatIntentError("multiattack profile is not available to the actor")
        if _ms_is_step_mode(intent):
            return self._multiattack_sequence_start(
                instance, combat, intent, rng, actor, action,
            )
        # 一次 Multiattack 的每一击/动作段共享同一份规则本地账本：前一段用掉
        # 的 per_turn/recharge 规则，后一段在同一批内必须看得到（见 ability_rules）。
        rule_ctx = AbilityRuleContext()
        parts = self._multiattack_parts(actor, action, intent)
        # S0-MM14 C2：替换项自己的目标与施法几何；`target_id` 仍是攻击目标。
        scope = multiattack_scope(intent)
        # 攻击上限只数攻击：动作型 part（S0-MM8f）不占攻击次数。
        total = sum(count for kind, _payload, count in parts if kind == "attack")
        target = self._actor_view(instance, combat, target_id)
        # 目标在批次内可能被前面的 part 打倒：快照不会自己动，所以要在这里
        # 按已产出的事件把 HP / 临时 HP 重放一遍。
        target_hp = int(target["hp"])
        target_temp_hp = int(target.get("temp_hp", 0) or 0)
        events: list[dict[str, Any]] = []
        # 每一击都在自己的局部 list 里计数，于是每击的攻击检定都会拿到
        # ``attack:<actor>:0``。整批里同名 id 会让重掷推导与前端对不上，
        # 所以收集完按 (kind, actor) 重排一次序号。动作型 part 的豁免检定也走
        # 同一份序号，否则两段动作会各出一个 ``saving_throw:<actor>:0``。
        roll_seq: dict[tuple[str, str], int] = {}
        # Multiattack 在单次批次里连续结算多击：前几击落账的攻击标记（如
        # Hunter 的 Multiattack Defense）必须在同一批次的后续攻击里立即可见，
        # 同时保持对调用方 ``combat`` 的只读不变性。
        working_combat = combat
        made = 0
        # 同一个动作在一次连击里可能出现两次（"Antennae twice"），而账本要到
        # apply_batch 才落，所以本地记一份"这一批已经用了几次"。
        used_this_batch: dict[str, int] = {}
        # 动作只买一次。首个 part 可能是动作型（"uses Roar, then makes two
        # Claw attacks"），由它买单；之后的第一击不能再从经济里扣第二次。
        action_paid = False
        for kind, payload, count in parts:
            if kind in {"action", "cast"}:
                placed = (
                    kind == "cast"
                    and multiattack_cast_placed(scope, payload["entry"])
                )
                if kind == "action":
                    targets = multiattack_action_targets(scope, target_id)
                else:
                    targets = multiattack_cast_targets(
                        scope, target_id, payload["entry"],
                    )
                # 目标在前面几击里已经倒下就不再对它结算；区域替换仍打到其余
                # 活着的目标，一个都不剩才按目标已倒收尾（不白烧日限/充能）。
                # 自施法或带落点几何的施法没有"目标全倒"这回事：空地落点与
                # 只作用于施法者自己的法术本来就允许空目标表。
                alive_targets = [
                    item for item in targets
                    if not (item == target_id and target_hp <= 0)
                ]
                if not alive_targets and not placed:
                    events.append({
                        "type": "dnd2024.multiattack.truncated",
                        "actor_id": actor_id, "action_id": str(action.get("id") or ""),
                        "reason": "target_defeated", "attacks_made": made,
                        "attacks_left": max(total - made, 0),
                    })
                    return events
                if not action_paid:
                    # 这一 part 是本批次做的第一件事，动作由它买断：即使它立刻
                    # 把人打倒或挂起决策窗口，也已经精确花掉 1 次 Action。
                    events.append(self._attack_cost_event(
                        combat, actor, verb="", attack_action=False,
                        attacks_per_action=total,
                    ))
                    action_paid = True
                if kind == "action":
                    part_events = self._multiattack_action_part_events(
                        instance, working_combat, payload, actor_id,
                        alive_targets, int(count), rng, used_this_batch, rule_ctx,
                    )
                else:
                    part_events = self._multiattack_cast_part_events(
                        instance, working_combat, payload, actor_id,
                        alive_targets, scope, rng, used_this_batch,
                    )
                self._stamp_check_roll_ids(part_events, roll_seq)
                events.extend(part_events)
                target_hp, target_temp_hp = _apply_damage_events(
                    part_events, target_id, target_hp, target_temp_hp,
                )
                if any(
                    event.get("type") == "dnd2024.decision.pending"
                    for event in part_events
                ):
                    events.append({
                        "type": "dnd2024.multiattack.truncated",
                        "actor_id": actor_id, "action_id": str(action.get("id") or ""),
                        "reason": "pending_decision", "attacks_made": made,
                        "attacks_left": max(total - made, 0),
                    })
                    return events
                if any(
                    event.get("type") == "dnd2024.combat.ended"
                    for event in part_events
                ):
                    return events
                continue
            attack = payload
            for _ in range(count):
                if target_hp <= 0:
                    events.append({
                        "type": "dnd2024.multiattack.truncated",
                        "actor_id": actor_id, "action_id": str(action.get("id") or ""),
                        "reason": "target_defeated", "attacks_made": made,
                        "attacks_left": total - made,
                    })
                    return events
                attempt = {
                    **intent,
                    "attack_id": str(attack.get("id") or ""),
                    # 一次 Multiattack 里不存在"换手/双手"这类声明：它们属于
                    # 玩家武器的意图面，随 intent 复制会把上次攻击的选择带进
                    # 第二击。
                }
                # 动作型 part 已买单时，第一击不再支付，但仍从同一份额度里扣
                # 下一次；其后的每一击照常记一笔 ``attack.spent``。
                pays = not (action_paid and made == 0)
                # 任一击被拒绝即整批拒绝：这里不吞异常，抛出的事件批次不会
                # 落地，前几击也不落账（任务书 §2 的原子性要求）。
                part_events = self._attack_events(
                    instance, working_combat, attempt, rng,
                    attacks_in_action=(
                        total if made == 0 and not action_paid else 0
                    ),
                    spend_attack_action=pays,
                    # Multiattack is its own action, not the Attack action.
                    from_attack_action=False,
                    multiattack=True,
                    rule_ctx=rule_ctx,
                    used_this_batch=used_this_batch,
                )
                if made == 0:
                    action_paid = True
                self._stamp_check_roll_ids(part_events, roll_seq)
                for event in part_events:
                    event_type = event.get("type")
                    if event_type == "dnd2024.attack_mark.set":
                        if working_combat is combat:
                            working_combat = {
                                **combat,
                                "attack_marks": deepcopy(combat.get("attack_marks") or {}),
                            }
                        marks = working_combat.setdefault("attack_marks", {})
                        kind_marks = marks.setdefault(str(event.get("kind") or ""), {})
                        actor_marks = kind_marks.setdefault(str(event.get("actor_id") or ""), {})
                        actor_marks[str(event.get("target_id") or "")] = {
                            "turns_remaining": int(event.get("turns_remaining", 0) or 0),
                            "expiry": str(event.get("expiry") or ""),
                            "round": int(working_combat.get("round", 0) or 0),
                            "turn_index": int(working_combat.get("turn_index", 0) or 0),
                        }
                    elif event_type == "dnd2024.attack_mark.cleared":
                        if working_combat is combat:
                            working_combat = {
                                **combat,
                                "attack_marks": deepcopy(combat.get("attack_marks") or {}),
                            }
                        marks = working_combat.get("attack_marks") or {}
                        per_kind = marks.get(str(event.get("kind") or ""))
                        per_actor = (
                            per_kind.get(str(event.get("actor_id") or ""))
                            if isinstance(per_kind, dict) else None
                        )
                        if isinstance(per_actor, dict):
                            per_actor.pop(str(event.get("target_id") or ""), None)
                events.extend(part_events)
                made += 1
                target_hp, target_temp_hp = _apply_damage_events(
                    part_events, target_id, target_hp, target_temp_hp,
                )
                if any(
                    event.get("type") == "dnd2024.decision.pending"
                    for event in part_events
                ):
                    events.append({
                        "type": "dnd2024.multiattack.truncated",
                        "actor_id": actor_id, "action_id": str(action.get("id") or ""),
                        "reason": "pending_decision", "attacks_made": made,
                        "attacks_left": total - made,
                    })
                    return events
        return events

    def _multiattack_sequence_start(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        rng: Any, actor: dict[str, Any], action: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """C03: resolve the first attack step of a pausable Multiattack.

        The batch buys the action once through ``attack.spent`` with the full
        remaining budget; the other steps stay in the persisted sequence
        envelope and are continued by ordinary ``attack`` intents.
        """

        actor_id = str(actor["actor_id"])
        target_id = str(intent["target_id"])
        sequence_id = _ms_sequence_id_for(
            actor_id, str(intent.get("intent_id") or ""),
            intent.get("expected_version"),
        )
        steps = _ms_attack_only_steps(
            actor, action, intent, sequence_id=sequence_id,
        )
        target = self._actor_view(instance, combat, target_id)
        target_hp = int(target["hp"])
        target_temp_hp = int(target.get("temp_hp", 0) or 0)
        attempt = {**intent, "attack_id": steps[0]["attack_id"]}
        part_events = self._attack_events(
            instance, combat, attempt, rng,
            attacks_in_action=len(steps),
            spend_attack_action=True,
            from_attack_action=False,
            multiattack=True,
            rule_ctx=AbilityRuleContext(),
            used_this_batch={},
        )
        events = list(part_events)
        events.append(_ms_started_event(
            sequence_id=sequence_id,
            actor_id=actor_id,
            action_id=str(action.get("id") or ""),
            target_id=target_id,
            steps=steps,
        ))
        target_hp, _temp_hp = _apply_damage_events(
            part_events, target_id, target_hp, target_temp_hp,
        )
        if any(
            event.get("type") == "dnd2024.combat.ended"
            for event in part_events
        ):
            return events
        remaining = len(steps) - 1
        if remaining <= 0:
            return events
        if target_hp <= 0:
            reason = "target_defeated"
        elif any(
            event.get("type") == "dnd2024.decision.pending"
            for event in part_events
        ):
            reason = "pending_decision"
        else:
            reason = ""
        if reason:
            events.append({
                "type": _ms_EV_TRUNCATED,
                "actor_id": actor_id,
                "action_id": str(action.get("id") or ""),
                "reason": reason,
                "attacks_made": 1,
                "attacks_left": remaining,
            })
        return events

    def _multiattack_action_part_events(
        self, instance: Any, combat: dict[str, Any], action: dict[str, Any],
        actor_id: str, target_ids: list[str], count: int, rng: Any,
        used_this_batch: dict[str, int], rule_ctx: Any = None,
    ) -> list[dict[str, Any]]:
        """One save action inside a Multiattack ("makes two Claws and uses X").

        The action is already bought by the Multiattack, so nothing spends an
        action here; the usage ledger is still charged, because "uses Roar" that
        is 3/Day must read as spent.

        S0-MM14 C2: an area action part settles every listed living target per
        use (each rolls its own save); the allowance is still charged once per
        use.  Targets that fell to earlier parts of this batch are dropped.

        An action that has run out is **skipped, not fatal**: SRD prints
        "The sphinx makes two Claw attacks and uses Roar." without any
        "if available", yet Roar is 3/Day -- the fourth such Multiattack cannot
        be executed as written.  We do the attacks and leave an auditable
        ``part_skipped`` event rather than refusing the whole turn, which would
        leave the creature unable to act at all.
        """

        produced: list[dict[str, Any]] = []
        action_id = str(action.get("id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        target_hp: dict[str, int] = {}
        target_temp_hp: dict[str, int] = {}
        for item in target_ids:
            target = self._actor_view(instance, combat, item)
            target_hp[item] = int(target["hp"])
            target_temp_hp[item] = int(target.get("temp_hp", 0) or 0)
        raw_limits = action.get("usage_limits")
        limits: dict[str, Any] = raw_limits if isinstance(raw_limits, dict) else {}
        for _ in range(max(count, 1)):
            # 账本要到 apply_batch 才落，所以"这一批还能用几次"必须在这里自己算：
            # 只读一次快照会让 count=2 + 1/日 的动作连做两次。
            if not self._action_still_available(actor, action_id, limits, used_this_batch):
                produced.append({
                    "type": "dnd2024.multiattack.part_skipped",
                    "actor_id": actor_id, "action_id": action_id,
                    "reason": "usage_exhausted",
                })
                break
            used_this_batch[action_id] = used_this_batch.get(action_id, 0) + 1
            start = len(produced)
            produced.append({
                "type": "dnd2024.action.used", "actor_id": actor_id,
                "action_id": action_id,
                "usage_limits": deepcopy(action.get("usage_limits")),
            })
            living = [item for item in target_ids if target_hp.get(item, 0) > 0]
            pending = False
            ended = False
            for index, item in enumerate(living):
                if self._settle_save_action_for_target(
                    instance, combat, action, action_id, actor_id, item,
                    produced, rng, rule_ctx,
                    remaining_target_ids=living[index + 1:],
                ):
                    pending = True
                    break
                if any(
                    event.get("type") == "dnd2024.combat.ended"
                    for event in produced[start:]
                ):
                    ended = True
                    break
            resolved = produced[start:]
            for item in target_ids:
                target_hp[item], target_temp_hp[item] = _apply_damage_events(
                    resolved, item, target_hp[item], target_temp_hp[item],
                )
            if pending:
                # 未决窗口不能在它答完之前继续掷豁免：剩余次数到此为止。
                break
            if ended:
                break
            if all(target_hp.get(item, 0) <= 0 for item in target_ids):
                # count=2 的第一段已经打倒全部目标：第二段不再对着尸体掷豁免，
                # 也不能再烧一次日限。
                produced.append({
                    "type": "dnd2024.multiattack.part_skipped",
                    "actor_id": actor_id, "action_id": action_id,
                    "reason": "target_defeated",
                })
                break
        return produced

    def _multiattack_cast_part_events(
        self, instance: Any, combat: dict[str, Any], payload: dict[str, Any],
        actor_id: str, target_ids: list[str], scope: dict[str, Any], rng: Any,
        used_this_batch: dict[str, int],
    ) -> list[dict[str, Any]]:
        """One fixed cast from a Multiattack replacement branch (S0-MM14 C2).

        The Multiattack already paid for the action, so the shared stat-block
        cast tail only charges usage and settles the spell.  An exhausted
        spellcasting action or per-spell allowance is skipped with a ledger
        event, matching how an exhausted save-action part is handled.
        """

        action = payload["action"]
        entry = payload["entry"]
        spell_id = str(payload["spell_id"])
        action_id = str(action.get("id") or "")
        actor = self._actor_view(instance, combat, actor_id)
        raw_limits = action.get("usage_limits")
        limits: dict[str, Any] = raw_limits if isinstance(raw_limits, dict) else {}
        if not self._action_still_available(actor, action_id, limits, used_this_batch):
            return [{
                "type": "dnd2024.multiattack.part_skipped",
                "actor_id": actor_id, "action_id": action_id,
                "reason": "usage_exhausted",
            }]
        spell_key = f"{action_id}:{spell_id}"
        entry_limits = entry.get("usage_limits")
        if isinstance(entry_limits, dict) and not self._action_still_available(
            actor, spell_key, entry_limits, used_this_batch,
        ):
            return [{
                "type": "dnd2024.multiattack.part_skipped",
                "actor_id": actor_id, "action_id": action_id,
                "reason": "usage_exhausted",
            }]
        used_this_batch[action_id] = used_this_batch.get(action_id, 0) + 1
        used_this_batch[spell_key] = used_this_batch.get(spell_key, 0) + 1
        spell = self.spells.get(f"spell:{spell_id}")
        slot_level = (
            spellcasting_slot_level(entry, spell)
            if isinstance(spell, dict) else None
        )
        if slot_level is None:
            raise CombatIntentError("this spellcasting entry has no valid slot level")
        return self._enemy_cast_part_events(
            instance, combat, actor_id=actor_id, action=action,
            action_id=action_id, spell_id=spell_id, entry=entry,
            slot_level=slot_level, payload=spellcasting_cast_payload(scope),
            target_ids=target_ids, rng=rng,
        )

    def _action_still_available(
        self, actor: dict[str, Any], action_id: str,
        limits: dict[str, Any], used_this_batch: dict[str, int],
    ) -> bool:
        """Whether the action may be used once more **in this batch**.

        The ledger only moves on ``apply_batch``, so a second use in the same
        Multiattack would otherwise read the stale snapshot and be granted.
        """

        usage = (actor.get("usage") or {}).get(action_id) or {}
        if not bool(usage.get("available", True)):
            return False
        already = int(usage.get("used", 0) or 0) + int(used_this_batch.get(action_id, 0) or 0)
        if "recharge" in limits and int(used_this_batch.get(action_id, 0) or 0) > 0:
            # 充能动作用掉即不可用，直到持有者回合开始掷回。
            return False
        if "per_day" in limits:
            return already < int(limits["per_day"])
        return True

    @staticmethod
    def _stamp_check_roll_ids(
        events: list[dict[str, Any]], roll_seq: dict[tuple[str, str], int],
    ) -> None:
        """Give every d20 roll in one part a batch-unique ``roll_id``.

        A save action numbers its checks inside its own local list, so two
        action parts (or one part with ``count=2`` when the checks are re-read)
        would otherwise both produce ``saving_throw:<actor>:0``.  The sequence
        is keyed by (kind, actor), which is enough to tell an attack roll from
        a save in the same batch and keeps the ids deterministic.
        """

        for event in events:
            if event.get("type") != "check.resolved":
                continue
            key = (str(event.get("kind") or ""), str(event.get("actor_id") or ""))
            seq = roll_seq.get(key, 0)
            event["roll_id"] = f"{key[0]}:{key[1]}:{seq}"
            roll_seq[key] = seq + 1

    def _great_weapon_fighting_die_floor(
        self, actor: dict[str, Any], weapon: dict[str, Any], intent: dict[str, Any],
    ) -> int:
        """Great Weapon Fighting's die floor for *this* attack, or 0.

        The declaration answers whether the character owns the style and what
        the floor is; the predicates that make it apply belong here, next to
        the weapon and the grip: a melee weapon (``ranged`` false), not
        unarmed, and actually held with two hands.  Answering it once, into
        ``settlement``, also means the check-window finisher applies the same
        rule instead of deriving a second opinion.

        The floor reads the held profile rather than the attack's distance, so
        a thrown use keeps its melee profile here; the grip predicate below is
        what decides two-handedness.
        """

        floor = int(actor.get("two_handed_melee_damage_die_minimum") or 0)
        if floor <= 0:
            return 0
        if weapon.get("ranged") or weapon.get("unarmed"):
            return 0
        weapon_ref = str(weapon.get("weapon_ref") or "")
        two_handed = weapon_ref in two_handed_weapon_refs(
            actor, self.catalog.weapons,
        ) or (
            bool(intent.get("two_handed")) and bool(weapon.get("damage_two_handed"))
        )
        return floor if two_handed else 0

    def _punch_and_grab(self, actor: dict[str, Any]) -> bool:
        """Whether this character has Grappler's Punch and Grab."""

        return bool(grapple_with_unarmed_damage(
            self.features.feat_definitions, self._feature_character(actor),
        ))

    #: Feature ledger id for Punch and Grab's once-per-turn budget.
    PUNCH_AND_GRAB = "punch_and_grab"

    def _punch_and_grab_ready(
        self, combat: dict[str, Any], actor: dict[str, Any],
        from_attack_action: bool,
    ) -> bool:
        """Whether Punch and Grab may modify this Unarmed Strike.

        SRD 5.2.1 p87: the benefit applies only to an Unarmed Strike made *as
        part of the Attack action*, and only once per turn.  Keeping both facts
        here means the straight-through path and the check-window finisher
        cannot disagree about either one.
        """

        return bool(
            from_attack_action
            and self._punch_and_grab(actor)
            and not self._feature_used_this_turn(
                combat, str(actor["actor_id"]), self.PUNCH_AND_GRAB,
            )
        )

    def _settle_unarmed_window_hit(
        self,
        instance: Any,
        combat: dict[str, Any],
        actor: dict[str, Any],
        target: dict[str, Any],
        weapon: dict[str, Any],
        check: dict[str, Any],
        intent: dict[str, Any],
        rng: Any,
        *,
        option: str,
        from_attack_action: bool,
        settle_kwargs: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], bool]:
        """Settle an unarmed grapple/shove hit resolved via check windows."""

        if option == "grapple" and self._punch_and_grab_ready(
            combat, actor, from_attack_action,
        ):
            damage_events = self._hit_settlement_events(
                instance, combat, actor, target, weapon, check, intent, rng,
                punch_and_grab=self._punch_and_grab_marker(intent),
                **settle_kwargs,
            )
            stopped = any(
                event.get("type") in {
                    "dnd2024.decision.pending", "dnd2024.combat.ended",
                }
                for event in damage_events
            )
            return damage_events, stopped
        return self._unarmed_option_events(
            instance, combat, actor, target, weapon, check, intent, rng,
            option=option,
        ), False

    def _attack_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
        *, spend_attack_action: bool = True,
        horde_breaker: bool = False,
        actor_view: dict[str, Any] | None = None,
        target_view: dict[str, Any] | None = None,
        granted_by: str = "",
        attacks_in_action: int = 0,
        opportunity: bool = False,
        from_attack_action: bool | None = None,
        multiattack: bool = False,
        rule_ctx: Any = None,
        used_this_batch: dict[str, int] | None = None,
    ) -> list[dict[str, Any]]:
        if from_attack_action is None:
            # Only a real Attack action qualifies for Punch and Grab.  Internal
            # attack paths (Opportunity Attacks, Martial Arts / Flurry of
            # Blows, Retaliation) are reactions or bonus-action grants, never
            # the Attack action, and they say so through these parameters.
            from_attack_action = bool(
                spend_attack_action and not opportunity and not granted_by
            )
        actor_id = str(intent["actor_id"])
        target_id = str(intent["target_id"])
        actor = (
            actor_view if actor_view is not None
            else self._actor_view(instance, combat, actor_id)
        )
        target = (
            target_view if target_view is not None
            else self._actor_view(instance, combat, target_id)
        )
        ability = ""
        sacred_bonus = 0
        if actor["kind"] in {"player", "companion"}:
            # Companion 是"己方角色"：武器与徒手攻击走玩家同一套目录/能力确定性链，
            # 不走 enemy attack profile。
            weapon = self._declared_attack(actor, intent)
            if weapon is None:  # pragma: no cover - validation guards this
                raise CombatIntentError("attack profile is not available to the actor")
            distance = self._distance(combat, actor_id, target_id)
            # 形态攻击的加值来自 stat block（狼的 Bite 是 +4），不是由角色的
            # 属性与熟练推出来的：变形后你就是用野兽的攻击表在打。
            if weapon.get("source") == "form":
                modifier = int(weapon.get("damage_modifier", 0) or 0)
                attack_bonus = int(weapon.get("attack_bonus", 0) or 0)
                # 形态攻击走 MM3 起统一的伤害段读取：catalog 的 beast 是
                # damage: [{dice, type}]，旧存档与冒险包还是平坦字符串。
                form_parts = attack_damage_parts(weapon)
                damage_formula = str(form_parts[0]["dice"]) if form_parts else ""
                damage_type = str(form_parts[0]["type"]) if form_parts else ""
                is_ranged_weapon = bool(weapon.get("ranged"))
                sacred_bonus = 0
                range_disadvantage = self.attack_range_disadvantage(weapon, distance)
            else:
                # 属性与射程劣势都由共用函数判定：validation、掷骰后的预演和这里
                # 读的是同一份规则，否则"面板显示敏捷、结算按力量"这种裂缝永远
                # 只在某个分支上出现。
                is_ranged_weapon = bool(weapon.get("ranged"))
                ability = self.attack_ability(actor, weapon)
                modifier = ability_modifier(actor["abilities"][ability])
                if (
                    weapon.get("unarmed")
                    or weapon.get("pact_weapon")
                    or f"weapon_category:{weapon.get('category')}" in actor["weapon_category_refs"]
                    or worn_grants_weapon_proficiency(actor, weapon)
                ):
                    # 徒手打击是每个 player-like actor 都会使用的天然攻击：熟练
                    # 加值始终生效，不依赖 weapon_category 熟练列表。契约刃同理
                    # 但理由不同：SRD 写的是"*until the bond ends*, you have
                    # proficiency with the weapon"——那是绑定给的一份熟练，不是
                    # 角色的职业熟练，所以解绑后必须立刻消失。穿戴物品授予的
                    # 单武器熟练（如射手护腕的长弓/短弓）同样只作为装备态事实
                    # 在此处生效，不写回 canonical 角色卡。
                    proficiency = actor["proficiency_bonus"]
                else:
                    proficiency = 0
                attack_bonus = modifier + proficiency
                if is_ranged_weapon:
                    # 战斗风格专长的远程武器加值是特性投影字段：只在真远程武器
                    # 生效，投掷近战武器不适用（与上方 Thrown 语义划分一致）。
                    attack_bonus += int(actor.get("ranged_attack_bonus") or 0)
                # 穿戴物品的加值（IT-1/IT-16）：this_weapon 只属于用这件物品
                # 发动的攻击，weapon:<id> 按武器身份给同一类武器的每次攻击。
                # 投影里的武器引用带实例后缀（``item:x@inst-N``），而 worn 表
                # 按物品定义逐条记录，所以查表前先剥掉实例段。
                attack_bonus += worn_attack_bonus(actor, weapon)
                # 一次攻击的伤害是一到两段。玩家武器只有一段，形态（野兽的
                # ``attacks[]``）可以带第二段；同一个读取函数让两条路都不用
                # 关心数据形状。
                parts = attack_damage_parts(weapon)
                damage_formula = str(parts[0]["dice"]) if parts else ""
                damage_type = str(parts[0]["type"]) if parts else ""
                if intent.get("two_handed"):
                    # 两用武器双手持用换用更大的骰式；validation 已保证只有声明
                    # damage_two_handed 的武器才允许声明该意图。
                    damage_formula = str(weapon.get("damage_two_handed") or damage_formula)
                # 圣洁武器只祝福被绑定的那一把：加值是攻击检定上的独立加成，
                # 不改属性、不改熟练，也不波及同名的另一把武器。
                sacred_bonus = self._sacred_weapon_bonus(
                    actor, str(weapon.get("weapon_ref") or ""),
                )
                if not sacred_bonus and declaration_value(intent, SACRED_WEAPON):
                    # 激活与首次攻击是同一个动作：绑定状态要到批次落地才存在，
                    # 但这一掷已经吃到了它的加值。
                    sacred_bonus, _ability = self._sacred_weapon_bonus_value(actor)
                if sacred_bonus:
                    attack_bonus += sacred_bonus
                    if str(intent.get("sacred_weapon_damage") or "") == "radiant":
                        # 选择只改本次该武器的伤害类型：武器骰不变、数量不变，
                        # 也不会把别的 rider 的既定类型一起改写。
                        damage_type = "radiant"
                pact_damage = str(intent.get(PACT_WEAPON_DAMAGE_KEY) or "")
                if pact_damage and weapon.get("pact_weapon"):
                    # 契约刃的三选一同走"只改这一骰"的位置：骰式、骰数与 rider
                    # 的既定类型都不动。`pact_weapon` 标记只在绑定武器上存在，
                    # 所以这里不需要再比一次 ref——校验用的是同一个标记。
                    damage_type = pact_damage
                range_disadvantage = self.attack_range_disadvantage(weapon, distance)
        else:
            weapon = next(item for item in actor["attacks"] if item["id"] == intent["attack_id"])
            modifier = int(weapon.get("damage_modifier", 0) or 0)
            attack_bonus = int(weapon["attack_bonus"])
            parts = attack_damage_parts(weapon)
            # 第一段是"主伤害"：重击阈值、抗性与日志都按它记账，第二段在
            # 提交时作为独立实例结算。缺省空串而不是 bludgeoning——数据没有
            # 说类型时，引擎不该替它挑一个。
            damage_formula = str(parts[0]["dice"]) if parts else ""
            damage_type = str(parts[0]["type"]) if parts else ""
            distance = self._distance(combat, actor_id, target_id)
            range_disadvantage = self.attack_range_disadvantage(weapon, distance)
        # GAP-104：带 Recharge / 每日限次的攻击档案与动作共用同一本使用账。
        # 借机攻击只借攻击档案、不耗"动作"的限次（规则限的是那个动作）。
        attack_limits = (
            weapon.get("usage_limits")
            if actor["kind"] == "enemy"
            and not opportunity
            and (multiattack or spend_attack_action)
            and isinstance(weapon.get("usage_limits"), dict)
            else None
        )
        attack_usage_event: dict[str, Any] | None = None
        if attack_limits is not None:
            attack_id = str(weapon.get("id") or "")
            usage_batch = used_this_batch if used_this_batch is not None else {}
            if not self._action_still_available(
                actor, attack_id, attack_limits, usage_batch,
            ):
                raise CombatIntentError("this attack is not available yet")
            usage_batch[attack_id] = int(usage_batch.get(attack_id, 0) or 0) + 1
            attack_usage_event = {
                "type": "dnd2024.action.used", "actor_id": actor_id,
                "action_id": attack_id,
                "usage_limits": deepcopy(attack_limits),
            }
        from .check_modes import attack_mode, mode_from_sources

        # 掷骰之前的声明：Reckless / Brutal / Studied 的资格在这里只被"读取"，
        # 合法性由 validation 保证；这里再问一次是因为借机攻击与特性授予的攻击
        # 也会走本函数，而它们的意图里根本不带这些字段。
        declaration = self._attack_declaration_state(
            instance, combat, actor, intent, weapon, ability, target_id,
        )
        # Lucky's advantage face is declared before the roll: it adds one
        # source and is consumed unconditionally (validation proves the pool).
        spend_luck = bool(intent.get("spend_luck"))
        # Whether this roll is a ranged attack is positional for thrown and
        # dual-form weapons, and stat-block bows carry no ``ranged`` flag.
        # ``weapon_attack_is_ranged`` is the same call the preview makes, and
        # ``rider_attack_kind`` delegates to it so the riders agree.
        melee = not weapon_attack_is_ranged(weapon, distance)
        # 桌规槽一次读到底：同一次攻击要问两次（优势来源、额外骰），而每次都
        # 是整槽深拷贝（含事件台账）。
        options = option_values(instance)
        check_mode = self._attack_check_mode(
            instance, combat, actor, target, range_disadvantage,
            ability=ability,
            declared_reckless=declaration["reckless"],
            spend_luck=spend_luck, use_grant=spend_attack_action,
            opportunity=opportunity, melee=melee, options=options,
        )
        if declaration["brutal"]:
            # 放弃全部 Advantage：来源仍写进事件留痕，但这一掷只掷一颗 d20。
            # 存在任何 Disadvantage 时 validation 已拒绝声明，所以"单骰"在这里
            # 是唯一正确的形态，不需要再猜哪一份 Advantage 该被删掉。
            check_mode = {"mode": "", "sources": check_mode["sources"]}
        advantage, disadvantage = check_mode["mode"] == "advantage", check_mode["mode"] == "disadvantage"
        first = int(rng.randint(1, 20))
        second = int(rng.randint(1, 20)) if advantage or disadvantage else None
        natural = max(first, second) if advantage and second else min(first, second) if disadvantage and second else first
        check_bonus_rolls = [
            *condition_check_bonus_rolls(
                self.catalog.conditions,
                self._effective_conditions(instance, combat, actor), "attack", rng,
            ),
            # 桌规额外骰排在条件骰之后。顺序固定，同 seed 才能复现同一份骰迹；
            # 夹击是"有盟友在那边"这一个事实，不按盟友数量发骰。
            *flanking_bonus_rolls(
                self, instance, combat, actor, target, melee=melee, rng=rng,
                options=options,
            ),
        ]
        check_bonus = sum(row["roll"] for row in check_bonus_rolls)
        # Giggling Magic: 1d6/1d8 subtracted from the D20 Test on attack rolls.
        check_penalty_rolls = condition_check_penalty_rolls(
            self.catalog.conditions,
            self._effective_conditions(instance, combat, actor), "attack", rng,
        )
        check_penalty = sum(row["roll"] for row in check_penalty_rolls)
        # Sundering Blow：另一个生物对该目标的第一次攻击 +5。攻击者本人
        # 不受益，所以这里必须比对施加者；条件本身是唯一的（同一条件下一次
        # 只能挂一份），因此"一次攻击最多 +5"由数据形状保证。
        sundering_bonus, sundering_condition = self._sundering_bonus(target, actor_id)
        total = natural + attack_bonus + check_bonus + sundering_bonus - check_penalty
        total, revive_penalty = penalized_total(actor, total)
        # 掩蔽是位置事实，不是目标身上的状态：同一只生物走出灵光就失去它，
        # 走回来（效果尚未到期）又恢复。查询与光环豁免加值同源。
        cover = self._cover_record(
            instance, combat, target, observer_id=actor_id,
        )
        target_ac = effective_armor_class(
            target, self.catalog.conditions,
        ) + int(cover["armor_class_bonus"])
        # 精通重击 / 高效重击只拓宽武器与徒手攻击的重击阈值：取已拥有特性中
        # 最小的阈值，缺省 20。天然 1 的失手判定继续由下方 hit 组合表达。
        crit_threshold = self.features.min_feature_value(
            self._feature_character(actor), "crit_threshold", 20,
        )
        crit_on_hit_eligible = bool(
            condition_flags(self.catalog.conditions, target["conditions"])["crit_on_hit_within_5"]
            and distance <= 5
        )
        # 命中与重击的唯一结论函数：天然 20 必中属骰面而非重击，精金甲只剥重击。
        hit, critical, crit_on_hit = attack_hit_and_critical(
            natural, total, target_ac, crit_threshold=crit_threshold,
            crit_on_hit_eligible=crit_on_hit_eligible,
            critical_defense=worn_critical_defense(target.get("worn")),
        )
        # Nick 只改写 Light 词条那一次；Dual Wielder 自己那一次（source 为
        # ``dual_wielder``）固定花附赠动作，不被 Nick 免费。
        nick_here = bool(
            declaration_value(intent, LIGHT_EXTRA_ATTACK)
            and light_extra_attack_source(intent) == "light"
            and nick_active(self.features, self._feature_character(actor), weapon)
        )
        granted_free = wants_granted_attack(intent)
        events: list[dict[str, Any]] = [
            # 提前终止先于消耗支付落账：预约的是"发起攻击检定"这一事实，
            # 命中与否、动作是否还能支付都不影响它（借机攻击同样触发）。
            *self._spell_end_trigger_events(actor, "attack_roll"),
            *([self._attack_cost_event(
                combat, actor,
                resource=(
                    ""
                    if nick_here
                    else "bonus_action"
                    if declaration_value(intent, LIGHT_EXTRA_ATTACK) else ""
                ),
                nick_extra=nick_here,
                verb="attack" if from_attack_action else "",
                attack_action=not multiattack,
                free=bool(nick_here or intent.get("cleave_from") or granted_free),
                cleave_extra=bool(intent.get("cleave_from")),
                weapon=weapon,
                # Multiattack 的第一次攻击为"这一次动作"开一张总额度，后续
                # 每一击都从同一份额度里扣：动作只付一次，次数不重复付。
                attacks_per_action=attacks_in_action,
            )] if spend_attack_action else []),
        ]
        if granted_free and spend_attack_action:
            events.append({
                "type": "dnd2024.attack.grant_used",
                "actor_id": actor_id,
                "attack_id": str(weapon.get("id") or ""),
                "target_id": target_id,
            })
        if attack_usage_event is not None:
            events.append(attack_usage_event)
        events.extend(self._attack_declaration_events(
            combat, actor_id, target_id, declaration,
        ))
        if declaration_value(intent, SACRED_WEAPON):
            # 激活不是独立动作：它占用的是这次真实 Attack action 的首个攻击，
            # 所以支付与绑定都落在这个攻击的同一批事件里。
            events.extend(self._sacred_weapon_events(
                instance, actor, str(weapon.get("weapon_ref") or ""),
            ))
        if sundering_bonus and sundering_condition:
            # 消费时机是"被这次攻击用掉"，与命中与否无关：+5 已经加进了这一掷。
            events.append({
                "type": "condition.removed", "target_id": target_id,
                "condition": sundering_condition, "reason": "sundering_consumed",
            })
        ammo_ref = weapon.get("ammunition_item_ref")
        if ammo_ref and actor["kind"] == "player":
            ammo_instance = first_owned_instance_id(
                instance.get_character_sheet(actor["id"]), str(ammo_ref),
            )
            event: dict[str, Any] = {
                "type": "dnd2024.item.consumed",
                "actor_id": actor_id,
                "item_ref": str(ammo_ref),
                "amount": 1,
            }
            if ammo_instance:
                event["instance_id"] = ammo_instance
            events.append(event)
        if spend_luck:
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
                "resource_id": "lucky_points",
            })
        check_event = {
            "type": "check.resolved", "kind": "attack", "actor_id": actor_id,
            "advantage_mode": check_mode["mode"], "advantage_sources": check_mode["sources"],
            "target_id": target_id, "rolls": [value for value in (first, second) if value],
            "natural": natural, "modifier": attack_bonus,
            "check_bonus": check_bonus, "check_bonus_rolls": check_bonus_rolls,
            "total": total, "target": target_ac, "success": hit, "critical": critical,
            "roll_id": self._roll_id(events, "attack", actor_id),
        }
        if check_penalty:
            # 与 check_bonus 对称，只在真有罚骰时加键：既有事件形状不变。
            check_event["check_penalty"] = check_penalty
            check_event["check_penalty_rolls"] = check_penalty_rolls
        if revive_penalty:
            check_event["revive_penalty"] = revive_penalty
        if crit_threshold != 20:
            # 默认 20 时不写字段，避免对既有事件消费方的无谓扰动。
            check_event["crit_threshold"] = crit_threshold
        if sundering_bonus:
            # 单独成项：modifier 仍是攻击者本来的加值，+5 不并进去，
            # 否则事件里再也看不出这一掷吃过破甲一击。
            check_event["sundering_bonus"] = sundering_bonus
        if sacred_bonus:
            # 圣洁武器是真实攻击加值（已计入 modifier），这里只留一份可审计的
            # 来源，让日志看得出这一掷里有多少来自被祝福的武器。
            check_event["sacred_weapon_bonus"] = sacred_bonus
        if int(cover["armor_class_bonus"]):
            # AC 已经包含掩蔽，这里同样只留来源：否则日志里 target 变了却
            # 看不出是谁给的掩蔽。
            check_event["cover_bonus"] = int(cover["armor_class_bonus"])
            check_event["cover_sources"] = cover["sources"]
        if declaration["brutal"]:
            # 记录"这次放弃了 Advantage"这一事实。advantage_mode 留空是因为
            # 真的只掷了一颗骰；来源列表保留，让审计看得出放弃了哪几份。
            check_event["brutal_strike"] = True
        if crit_on_hit:
            # 这是"命中之后"才升级的重击，不是 d20 本身掷出的重击。标记出来，
            # 掷后窗口才知道扣减总数可以把它退回普通命中甚至失手；不标记的话
            # ``critical`` 会被当成必中，Cutting Words 就永远改不成 miss。
            check_event["critical_upgrade"] = True
        rage_sustain = bool(
            target["kind"] == "enemy" and "rage" in actor["conditions"]
            and str((combat.get("economy") or {}).get("actor_id") or "") == str(actor_id)
        )
        if intent.get("cleave_from") or (
            declaration_value(intent, LIGHT_EXTRA_ATTACK)
            and actor["kind"] in {"player", "companion"}
            and not bool(actor.get("light_extra_attack_ability_damage"))
        ):
            # Light 追加攻击与 Cleave 的第二击都不吃属性调整值，但负值仍然
            # 生效（规则原文："unless that modifier is negative"），所以这里
            # 只压掉正数。
            # 唯一例外是 Two-Weapon Fighting 风格，由角色投影回答。
            modifier = min(0, modifier)
        settlement = {
            "actor_id": actor_id, "target_id": target_id,
            "weapon": deepcopy(weapon), "ability": ability, "modifier": modifier,
            "damage_formula": damage_formula, "damage_type": damage_type,
            "crit_on_hit": crit_on_hit, "rage_sustain": rage_sustain,
            "exclude_bards": [], "spent_reactions": [],
            "remaining_windows": [], "intent": deepcopy(intent),
            # 攻击检定的窗口收尾与直通路径共用这一份事实：Punch and Grab 只属于
            # Attack action。
            "from_attack_action": bool(from_attack_action),
            # 一次算好，直通与窗口结清两条路径都读同一份，避免第二个判定点。
            "die_floor": self._great_weapon_fighting_die_floor(actor, weapon, intent),
            "crit_threshold": crit_threshold,
            "crit_on_hit_eligible": crit_on_hit_eligible,
            "granted_by": granted_by,
            "horde_breaker": horde_breaker,
        }
        windows = self._attack_reroll_offers(instance, actor, check_event, settlement)
        if windows:
            for window in windows:
                events.append({"type": "dnd2024.decision.pending", **window})
            result = events
        else:
            result = self._attack_post_roll_events(
                instance, combat, actor, target, weapon, check_event, settlement,
                events, rng, rule_ctx=rule_ctx,
            )
        if _ms_is_continuation_intent(intent):
            result.append(_ms_step_event(intent, actor_id=actor_id))
        return result
