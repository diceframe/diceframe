"""Spell, metamagic and mark-declaration checks.

One of the validation mixins: the engine assembles them into
``CombatValidationMixin``; the class holds no state of its own."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from ..features.attack_declarations import validate_uses
from ..features.models import ClassFeatureError
from ..features.resources import OVERCHANNEL_FEATURE_ID, OVERCHANNEL_OWNER, OVERCHANNEL_SPELL_CLASS, feature_usage_count
from ..spells.metamagic import MetamagicError
from ..character.primitives import ability_modifier
from ..items.activation_spells import item_spell_effect, spell_reach
from ..items.charges import charges_of
from .primitives import designated_unaffected, slot_available, CombatIntentError, world_minutes
from .check_modes import condition_flags, owned_mark, vision_codes
from .environment import wall_cover_row
from .swallows import swallow_boundary, swallow_total_cover_row
from .spell_origin import resolve_spell_origin
from .obscurement import actor_light_tier
from .area_settlement import anchored_on_target
from .effect_items import area_settles_at_cast, settlement_damage
from .action_adapter import spell_caster_level, spell_target_limit
from .spell_shapes import Resolution, Side, Window, ZoneKind, shape_of
from ..spells.casting import free_cast_resource
from ..spells.removal import remove_condition_choices_of, remove_condition_refusal
from ..spells.sources import actor_spell_source
from .invocation_effects import cast_route_refusal
from . import apex, spatial
from .teleport import has_teleport_passengers, validate_teleport_cast
from .polymorph import carries_form_ref, validate_form_target
from .summoning import has_summon_cast_input, validate_summon_cast
from .spell_constructs import validate_construct_cast
from .preserve_remains import has_preserve_cast_input, validate_preserve_cast
from .disintegrate import revival_forbidden_refusal
from .revive_window import revive_remains_refusal, revive_window_refusal
from .adjudication_spells import (
    REFUSAL_MODIFIER_KEYS,
    AdjudicationCombatRefusal,
    validate_combat_adjudication_cast,
)
from ..spells.adjudications import adjudication_entry, has_branch
from ..spells.wish import (
    GM_TEXT_ROUTE,
    WishRefusal,
    has_wish_keys,
    normalize_wish_cast,
    replicate_spell_ref,
    replicated_cast_intent,
    wish_locked_in,
)


class CombatValidationSpellsMixin:
    """Spell, metamagic and mark-declaration checks."""

    __slots__ = ()

    if TYPE_CHECKING:
        _feature_character: Any
        features: Any
        bundle: Any
        spells: Any
        _actor_view: Any
        read_state: Any
        _canonical_for_actor: Any
        _require_range: Any
        _spell_effective_range: Any
        def _validate_lucky_spend(
            self, instance: Any, intent: dict[str, Any], actor: dict[str, Any],
        ) -> None:
            ...
        catalog: Any
        _distance: Any
        _potent_spellcasting_owner: Any

    @staticmethod
    def _downed_target_refusal(effect: Any, target: Any) -> str | None:
        """Refusal for a 0-HP target, or ``None`` when the mode still helps.

        Two rules share the predicate: stabilize requires a dying ally, and a
        downed target accepts only the modes that still act on it.  Field
        validation calls the same method, so out-of-combat casting cannot drift
        from the combat verdict.
        """

        mode = str(effect.get("mode") or "")
        conditions = target.get("conditions") or {}
        if mode == "stabilize" and not remove_condition_choices_of(effect) and (
            target.get("kind") != "player"
            or int(target.get("hp", 0) or 0) > 0
            or "stable" in conditions
        ):
            return "this spell requires a dying ally at 0 HP"
        if int(target.get("hp", 0) or 0) <= 0 and mode not in {
            "healing", "buff", "stabilize", "dispel", "revive",
        }:
            # 这不是第三份 `Side` 副本：`temp_hp` 与 `teleport` 都是友方
            # （`Side.ALLY`）却对倒下的目标无意义，而 `dispel` 是 `ANY`。
            # 这一格问的是"目标已倒地时这一族还起不起作用"，四格没有这一格。
            return "spell target is not active"
        return None

    def _validate_item_charges(
        self, maximum: int | None, charge_cost: int | None,
        canonical: dict[str, Any], instance_id: str,
    ) -> None:
        """充能这一轴的三种失败：没声明价、没初始化、不够扣。

        列表形状的 ``charge_cost`` 是**每条法术的**（0 = 不耗充能），所以
        "有充能池但这一条免费"必须直接放行，而不是当成"没声明价格"。
        """

        if maximum is None:
            if charge_cost:
                raise CombatIntentError("item has no charges")
            return
        if charge_cost is None:
            raise CombatIntentError("charged item activation requires charge_cost")
        current = charges_of(canonical, instance_id)
        if current is None:
            raise CombatIntentError("item charges are not initialized")
        if current < int(charge_cost):
            raise CombatIntentError("not enough charges")

    def _validate_item_spell_target(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target_id: str, entry: dict[str, Any], intent: dict[str, Any] | None = None,
    ) -> None:
        """An item casting a spell reaches as far as the spell, not as a hand.

        射程来自**这一条法术**的目录条目，而不是物品：同一根法杖上
        ``dispel_magic`` 够 120 尺、``light`` 只够触碰到的人，物品写一个数就会
        让其中一条撒谎。没有整数 ``range`` 的法术不能远程瞄准——fail closed，
        而不是替数据编一个射程。目标规则与 ``_validate_spell`` 共用同一行校验：
        物品施法不是绕过阵营、掩体或倒地判据的第二条通道。
        """

        automation = item_spell_effect(
            self.catalog.spell_effects.get(str(entry["spell"])), entry,
        )
        if not isinstance(automation, dict):
            raise CombatIntentError("spell is not deterministically automated yet")
        if entry.get("self_only") and target_id != str(actor["actor_id"]):
            raise CombatIntentError("this item can only target its user")
        maximum = spell_reach(automation)
        if maximum is None:
            raise CombatIntentError("this spell declares no range")
        self._validate_spell_target_row(
            instance, combat, actor, target_id, automation, shape_of(automation),
            maximum=maximum, intent=intent,
        )

    def _validate_spell_target_row(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        target_id: str, effect: dict[str, Any], shape: Any, *,
        maximum: int | None, space_id: str = "",
        observer: dict[str, Any] | None = None,
        intent: dict[str, Any] | None = None,
    ) -> None:
        """Every per-target rule of a spell, shared by ``cast_spell`` and items.

        ``maximum`` is the effective range in feet, or ``None`` for windows
        that never check range (``ON_HIT``).  Moving the loop body here keeps
        one copy of the wall / side / scope / downed / range judgements.
        ``space_id`` is the casting space (Gaze of Two Minds); a self-scoped
        spell still targets and measures from the caster.
        """

        caster_id = str(actor["actor_id"])
        anchor_id = caster_id if effect.get("target_scope") == "self" else (space_id or caster_id)
        target = self._actor_view(instance, combat, target_id)
        actor_side = str(actor.get("side") or "")
        target_side = str(target.get("side") or "")
        if wall_cover_row(combat, anchor_id, target_id) is not None:
            # 墙对攻击与法术是同一条判据：Total Cover 的原文就是"不能被
            # 直接指定为目标"，而绝大多数法术要求"你能看见的一个生物"。
            # 区域法术不在这里——它选的是源点，能不能铺过去属于 E3。
            raise CombatIntentError("a wall blocks the line to that target")
        if swallow_total_cover_row(combat, anchor_id, target_id) is not None:
            raise CombatIntentError("Total Cover blocks the line to that target")
        if shape.side is Side.ALLY:
            if target_side != actor_side:
                raise CombatIntentError("healing and beneficial spells require an allied target")
            if effect["mode"] == "revive":
                if target["kind"] != "player":
                    raise CombatIntentError("revive spells target players only")
                if "dead" not in target.get("conditions", {}):
                    raise CombatIntentError("revive spells require a dead target")
                remains_refusal = revive_remains_refusal(combat, target_id)
                if remains_refusal:
                    raise CombatIntentError(remains_refusal[1], code=remains_refusal[0])
                dust_refusal = revival_forbidden_refusal(
                    self._canonical_for_actor(instance, target_id),
                )
                if dust_refusal:
                    raise CombatIntentError(dust_refusal[1], code=dust_refusal[0])
                max_dead = effect.get("max_dead_minutes")
                if isinstance(max_dead, int) and not isinstance(max_dead, bool):
                    # S0-SP revive：有效死亡时长要扣掉遗体防腐暂停的分钟数。
                    # R2：死亡时间未知（缺 died_at）不再放行，报 death_time_unknown。
                    refusal = revive_window_refusal(
                        (target.get("conditions") or {}).get("dead") or {},
                        combat=combat, actor_id=target_id,
                        now_minute=world_minutes(instance),
                        max_dead_minutes=max_dead,
                    )
                    if refusal:
                        raise CombatIntentError(refusal[1], code=refusal[0])
            elif "dead" in target.get("conditions", {}):
                raise CombatIntentError("dead targets require a resurrection effect")
        elif target_side == actor_side and not (
            # 旧集合是 `{dispel, obscuring_zone}`：前者谁都不挑（`Side.ANY`），
            # 后者不区分敌我（区域只借目标坐标定圆心）。其余分辨率一律要求
            # 敌对目标。
            shape.side is Side.ANY or shape.zone is ZoneKind.OBSCURING
        ):
            # 区域法术只借用目标所在的坐标来定圆心，不区分敌我：
            # 一团雾盖住自己也盖住敌人。
            raise CombatIntentError("offensive spells require a hostile target")
        if effect.get("target_scope") == "self" and target_id != str(actor["actor_id"]):
            # 声明式 Self 约束：内容声明什么，这里就只校验什么，
            # 不再为具体法术 mode 复制特判。
            raise CombatIntentError("this spell can only target the caster")
        if effect["mode"] == "dispel" and "dead" in target.get("conditions", {}):
            # 解除魔法可对任意阵营，但死亡目标不在"生物"范围内。
            raise CombatIntentError("dead targets cannot be dispelled")
        downed_refusal = self._downed_target_refusal(effect, target)
        if downed_refusal is not None:
            raise CombatIntentError(downed_refusal)
        removal_refusal = remove_condition_refusal(
            effect, intent or {}, target.get("conditions") or {},
        )
        if removal_refusal is not None:
            raise CombatIntentError(removal_refusal[1], code=removal_refusal[0])
        allowed_types = effect.get("target_creature_types")
        if allowed_types and str(target.get("creature_type") or "") not in allowed_types:
            raise CombatIntentError("the spell target's creature type is not eligible")
        if maximum is not None:
            self._require_range(combat, anchor_id, target_id, maximum)
        if effect.get("marks_target") and not self._spell_target_visible(
            instance, combat, actor, target, observer=observer,
        ):
            # 只有"你能看见的一个生物"才能被标记；不可见目标在 30 尺内
            # 被 Blindsight 覆盖时算看得见，这正是 Feral Senses 的作用点。
            raise CombatIntentError("you cannot see the creature you are marking")
        if shape.form_target:
            validate_form_target(
                self, instance, combat, actor, target_id, effect, intent or {},
            )
        if shape.summon_target:
            validate_summon_cast(
                self, instance, combat, actor, effect, intent or {},
                range_ft=int(effect.get("range") or 0),
            )
        if "temp_hp" in effect and target.get("kind") in {"summon"}:
            raise CombatIntentError(
                "a summoned creature cannot gain temporary hit points"
            )

    def _validate_metamagic(
        self, intent: dict[str, Any], actor: dict[str, Any],
        spell: dict[str, Any], effect: dict[str, Any], combat: dict[str, Any],
    ) -> None:
        """Metamagic is priced and checked before anything is rolled.

        Validation and settlement both call ``metamagic.plan`` -- the difference
        is only that this one turns its refusal into a combat error, so a bad
        request never deducts a point or spends a slot.
        """

        if not (intent.get("metamagic") or []):
            return
        # 只有"命中触发"这一格会被拒：反应防御走的是挨打窗口，不在本方法的
        # 管辖里，写成 `window is not CAST` 会顺手把它也拒掉——那是另一个改动。
        if shape_of(effect).window is Window.ON_HIT:
            # 触发型法术（至圣斩等）走另一条结算路径，不经过 _spell_events 的
            # 效果处理；接受超魔只会"扣了点、什么也没改"，所以直接拒绝。
            raise CombatIntentError("metamagic cannot modify a triggered spell")
        character = self._feature_character(actor)
        if not self.features.has_feature(character, "metamagic"):
            raise CombatIntentError("this character has no Metamagic feature")
        try:
            plan = self._metamagic_plan(
                intent, character, spell, effect, combat,
                conditions=actor.get("conditions") or {},
            )
        except MetamagicError as exc:
            raise CombatIntentError(str(exc)) from None
        if shape_of(effect).zone is ZoneKind.SETTLED:
            # 瞬时区域在施放里就地结算：`cast_area_events` 把这次施放的 intent
            # 与超魔计划一起交给结算，所以 Empowered / Overchannel 真的会发生
            # （结算用同一棵伤害树、同一个掷骰函数，而且只掷一次）。
            # 之后才触发的区域不行：区域里存的是战场事实，不是"这次施放付了
            # 哪些点"，重掷与取满都无从谈起——那种接受才是"扣了点、什么也没改"。
            settles_at_cast = area_settles_at_cast(effect)
            # Empowered 重掷的是**伤害骰**。没有伤害的区域（睡眠术：只有一次
            # 豁免和几件状态）接受它等于"扣了点、什么也没改"——所以除了"在
            # 施放里结算"，还要"确有害伤"。
            rerolls_damage = settles_at_cast and settlement_damage(effect) is not None
            unsupported = [
                option for option in (
                    ("heightened_spell", "careful_spell")
                    if rerolls_damage
                    else ("empowered_spell", "heightened_spell", "careful_spell")
                ) if plan.has(option)
            ]
            if unsupported:
                raise CombatIntentError(
                    "metamagic cannot modify an area spell: "
                    + ", ".join(unsupported)
                )
            # Heightened / Careful 即使区域在施放里结算，仍然拒绝，但理由已经
            # 不是"结算看不见这份计划"——它看得见（上一条就是靠这个放行
            # Empowered）。真正的理由是**它们要指认一个生物**：
            #
            # * Heightened 让"你指定的那个目标"带劣势豁免；
            # * Careful 让"你指定的那几个"自动成功。
            #
            # 区域里站着谁是结算自己算出来的，施放意图命名的是区域的锚点。
            # 替玩家挑"这一个劣势""这一个自动成功"是引擎在替他做决定，而且
            # 玩家无法在意图里表达"我要给圈里第三个生物"——所以不是能力不足，
            # 是没有可以照办的指令。要放行它们，先得让意图能指名区域内的生物。
            named = [
                option for option in ("heightened_spell", "careful_spell")
                if plan.has(option)
            ]
            if named and settles_at_cast:
                raise CombatIntentError(
                    "metamagic cannot pick a creature inside an area: "
                    + ", ".join(named)
                )
        if plan.has("careful_spell"):
            # 原文：最多等于魅力调整值（至少 1 个）的生物，且必须是本法术的
            # 目标之一——否则 1 点就能让任意多个生物免疫。
            limit = max(1, ability_modifier(int(actor["abilities"].get("cha", 10))))
            chosen = list(plan.parameter("careful_spell") or ())
            if len(chosen) > limit:
                raise CombatIntentError(
                    f"Careful Spell can protect at most {limit} creatures"
                )
            declared = {
                str(intent.get("target_id") or ""),
                *[str(item) for item in intent.get("target_ids") or []],
            } - {""}
            if not set(chosen) <= declared:
                raise CombatIntentError(
                    "Careful Spell targets must be targets of this spell"
                )
        if plan.has("empowered_spell"):
            # Empowered Spell 的重掷数量上限是魅力调整值（至少一颗）。
            limit = max(1, ability_modifier(int(actor["abilities"].get("cha", 10))))
            count = int(plan.parameter("empowered_spell") or 0)
            if count > limit:
                raise CombatIntentError(
                    f"Empowered Spell can reroll at most {limit} dice"
                )

    def _metamagic_plan(
        self, intent: dict[str, Any], character: dict[str, Any],
        spell: dict[str, Any], effect: dict[str, Any], combat: dict[str, Any],
        conditions: dict[str, Any] | None = None,
    ) -> Any:
        from ..spells import metamagic

        known = self.features.metamagic_known(character)
        economy = combat.get("economy") or {}
        # `_feature_character` 只带特性切片，不带条件：Innate 是否激活必须问
        # actor view，否则 Incarnate 的双名额与 Apotheosis 的免费永远为假。
        active = "innate_sorcery" in (
            conditions if conditions is not None
            else (character.get("conditions") or {})
        )
        incarnate = (
            active and self.features.has_feature(character, "sorcery_incarnate")
        )
        apotheosis = (
            active and self.features.has_feature(character, "arcane_apotheosis")
        )
        return metamagic.plan(
            intent,
            spell=spell,
            effect=effect,
            known=known,
            points=int((character.get("resources") or {}).get("class", {})
                       .get("sorcery_points", {}).get("current", 0) or 0),
            incarnate=incarnate,
            apotheosis=apotheosis,
            free_used_this_turn=bool(economy.get("free_metamagic_used")),
            cast_level_one_plus_this_turn=bool(economy.get("cast_level_one_plus")),
        )

    def _spell_entity(self, spell_ref: str) -> dict[str, Any] | None:
        """与其它施法校验读同一本目录：`self.spells`，不是 bundle.get。

        `bundle.get("spell", id)` 对法术目录返回空，写在那里的门控永远不会触发。
        """

        if not spell_ref:
            return None
        return self.spells.get(spell_ref)

    def _class_resource_state(self, character: dict[str, Any], resource_id: str) -> dict[str, int]:
        state = (character.get("resources") or {}).get("class", {}).get(resource_id)
        if not isinstance(state, dict):
            return {"current": 0, "maximum": 0}
        return {
            "current": int(state.get("current", 0) or 0),
            "maximum": int(state.get("maximum", 0) or 0),
        }

    def _validate_repelling_blast(
        self, actor: dict[str, Any], intent: dict[str, Any], spell_ref: str,
        effect: dict[str, Any],
    ) -> None:
        """0-10 feet, on a bound attack cantrip; bigger targets are skipped later.

        The distance is the player's choice and stays theirs: an out-of-range
        number is refused rather than clamped, because moving a creature 10 feet
        when 15 was asked for is a different outcome, not a correction.  Size is
        not checked here -- one oversized target must not fail the whole cast
        when another target is small enough, so the per-hit path decides.
        """

        raw = intent.get("spell_push_ft")
        if raw is None:
            return
        if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
            raise CombatIntentError("spell_push_ft must be a non-negative integer")
        character = self._feature_character(actor)
        # 与 `invocation_effects` 同一套发现方式：按声明参数找载体，不认名字。
        carrier = next(
            (
                definition for definition in self.features.features_for(character)
                if "invocation_push_distance_ft" in definition.parameters
            ),
            None,
        )
        if carrier is None:
            raise CombatIntentError("no invocation can push with a spell here")
        if not self.features.owns_binding(character, carrier.id, spell_ref):
            raise CombatIntentError("that invocation is not bound to this cantrip")
        if shape_of(effect).resolution is not Resolution.ATTACK:
            raise CombatIntentError("this invocation needs a cantrip with an attack roll")
        cap = int(carrier.parameters.get("invocation_push_distance_ft", 0) or 0)
        if raw > cap:
            raise CombatIntentError(
                f"this invocation can push at most {cap} feet"
            )

    def _validate_spell_unaffected(
        self, instance: Any, combat: dict[str, Any], effect: dict[str, Any],
        target_ids: list[str], unaffected: list[str],
    ) -> None:
        if unaffected and not effect.get("designates_unaffected"):
            raise CombatIntentError(
                "this spell does not designate unaffected creatures"
            )
        if effect.get("designates_unaffected") and target_ids:
            raise CombatIntentError(
                "designate unaffected creatures with unaffected_ids, not target_ids"
            )
        for unaffected_id in unaffected:
            self._actor_view(instance, combat, unaffected_id)

    def _validate_spell_targets(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        intent: dict[str, Any], *, spell_ref: str, spell: dict[str, Any],
        effect: dict[str, Any], shape: Any, slot_level: int,
        target_ids: list[str], origin: Any,
        character_level: int = 1, plan: Any = None,
    ) -> None:
        # 目标数只有一份公式：戏法按角色等级多束，其余按升环与 Twinned
        # 加目标；校验与投影（面板/探索/野外）共用 `spell_target_limit`。
        required_count = spell_target_limit(
            effect, spell, slot_level,
            character_level=character_level,
            twinned=bool(plan is not None and plan.has("twinned_spell")),
        )
        has_duplicates = len(set(target_ids)) != len(target_ids)
        if shape.preserve_target:
            # Gentle Repose targets a remains scene object, not a creature:
            # its own plan answers existence, state and touch range.
            validate_preserve_cast(
                combat=combat, actor_id=str(actor["actor_id"]), effect=effect,
                payload=intent or {},
                range_ft=int(effect.get("range") or 0),
                now_minutes=world_minutes(instance),
            )
        if shape.construct_target:
            # A construct cast has no creature target count: it places the
            # construct and may optionally strike with it once.  Its placement,
            # cost and strike reach are checked together by the construct plan.
            validate_construct_cast(
                self, instance, combat, actor, effect, intent,
                spell_ref=spell_ref, slot_level=slot_level, plan=plan,
                target_ids=target_ids,
            )
        # 几何字段只属于"由几何决定覆盖"的法术。别的模式收到它们会被**静默
        # 忽略**（遮蔽区那条路根本不把 intent 交给几何），而"接受了却没生效"
        # 正是这个仓库反复要消灭的形态——所以宁可拒绝，并说清还没接。
        has_point, has_direction = spatial.has_placement_input(intent)
        if has_point or has_direction:
            # 收落点的只有 `SETTLED` 那一格：`OBSCURING` 还没接（说清"以后
            # 再接"，不假装收下），其余分辨率连几何都不该收到。
            if shape.zone is ZoneKind.OBSCURING:
                raise CombatIntentError(
                    "point placement is not wired for obscuring zones yet:"
                    " accept it later, or send no area_origin"
                )
            if shape.zone is not ZoneKind.SETTLED:
                raise CombatIntentError(
                    f"only area spells take a placement ({effect['mode']} does not)"
                )
        if shape.zone is ZoneKind.SETTLED:
            for rule in effect.get("settlements") or ():
                cap = rule.get("max_targets") if isinstance(rule, dict) else None
                if (
                    isinstance(cap, int) and not isinstance(cap, bool) and cap > 0
                    and str(rule.get("subject") or "") == "chosen"
                    and len(target_ids) > cap
                ):
                    raise CombatIntentError(
                        f"this spell affects at most {cap} chosen targets"
                    )
            # 区域法术的受影响者由几何决定，所以不再要求 1..N 个目标；但
            # `target_ids` 仍保留：`subject: chosen`（sleep 的 "of your choice"）
            # 要的就是"区域内、且被选中"的那几个人。
            if str(effect.get("origin_mode") or "center") == "face" and target_ids:
                # 贴面立方的源点就在施法者身上（"originating from you"）。报几个
                # 目标进来，`area_from_intent` 会拿第一个当锚点，把立方挪到别人
                # 脚下——同一个法术在两种写法下覆盖不同的人。所以在意图层就拒绝，
                # 而不是在几何层悄悄改回施法者。
                raise CombatIntentError(
                    "a cube that originates from you takes no targets:"
                    " it is anchored on the caster"
                )
            # 放置与朝向都问 `spatial`：几何问题只有一个答案，而且"意图里哪些
            # 字段是几何、它们的合法域是什么"也该由它回答。这里只负责把它的
            # 拒绝翻译成意图错误（进 CombatIntentError 才会在扣槽之前报）。
            #
            # 源点固定在施法者身上、**没有顶点可选**的形状先判：贴面立方的源点
            # **就是**施法者贴面那条边，自身居中的球/柱源点是格心。给落点等于
            # 悄悄把它挪走。这条要排在射程/边界之前，否则一个越界的落点会得到
            # "超出射程"这种让人以为"改近一点就行"的理由。
            #
            # 锥与线是这条例外的**唯一**一族：它们的顶点本来就落在 footprint 的
            # 边中点或角上，客户端指定具体是哪一个不算挪走源点——
            # `require_turned_apex` 会把落点锁死到那 8 个顶点，并拒绝张得开到自己
            # 格子的配对（S0-GEO6 D1）。
            if (
                has_point
                and not anchored_on_target(effect)
                and not apex.needs_point_apex(effect)
            ):
                raise CombatIntentError(
                    "an area that originates from you cannot be placed elsewhere"
                )
            try:
                _point, direction = spatial.require_area_placement(
                    combat, origin.space_id, intent,
                    int(effect.get("range") or 0),
                )
                # 转向形状的落点还要过"它是不是施法者 footprint 的顶点、会不会
                # 张开到自己格子"这两关。放在这里而不是 `spatial` 里，是因为
                # `apex` 复用 `spatial` 的几何基元——反向导入会成环，而架构审计
                # 把函数内导入也算进依赖图（S0-GEO6 §4）。
                apex.require_turned_apex(
                    combat, origin.space_id, effect, _point, direction,
                )
                # 「哪一侧」是墙自己的自由度，与落点、朝向并列，也在这里拒绝：
                # 一个非墙法术收到侧、或墙收到一个不是 left/right 的值，都要在
                # 扣槽之前说清，而不是留到结算时按缺省把伤害打到另一面。
                spatial.require_area_side(intent, effect)
            except spatial.SpatialError as exc:
                raise CombatIntentError(str(exc)) from None
            # 需要朝向的是"会转的东西"：贴面立方从一条边展开，锥与线从源点张开。
            # 居中的球/立方/圆柱不转，给了方向也没意义，所以不要求。这张表只有
            # `apex.needs_direction` 一份——面板的 `area_aim` 也读它。
            if apex.needs_direction(effect) and direction is None and spatial.is_grid(combat):
                # 棋盘上不知道朝哪边，区域就覆盖不了任何一格。几何层会抛
                # MISSING_AREA_DIRECTION，但那是施放之后的内部错误；在这里拒绝
                # 才能在扣槽之前说清"缺什么"。
                raise CombatIntentError(
                    "an area that turns needs direction_deg on a board"
                )
        elif not shape.construct_target and not shape.preserve_target and (
            not target_ids or len(target_ids) > required_count
            or (has_duplicates and not effect.get("repeat_targets"))
        ):
            raise CombatIntentError(f"spell requires 1 to {required_count} unique targets")
        self._validate_repelling_blast(actor, intent, spell_ref, effect)
        maximum = (
            None if shape.window is Window.ON_HIT
            # 射程是特性可能改写过的值（德鲁伊 15 的元素之怒），不是目录原文。
            else self._spell_effective_range(actor, spell, effect, plan)
        )
        for target_id in target_ids:
            # The construct's optional strike is judged against the construct's
            # space, not the caster's, so it is not a regular spell target row.
            if not shape.construct_target and not shape.preserve_target:
                self._validate_spell_target_row(
                    instance, combat, actor, target_id, effect, shape,
                    maximum=maximum, space_id=origin.space_id,
                    observer=origin.observer, intent=intent,
                )
        self._validate_cantrip_temp_hp_target(instance, combat, intent, actor, spell, effect)
        damage_choices = effect.get("damage_type_choice")
        if damage_choices and intent.get("damage_type") not in damage_choices:
            raise CombatIntentError("spell damage_type choice is required")
        resist_choices = effect.get("resist_choice")
        if resist_choices:
            if intent.get("resist_type") not in resist_choices:
                raise CombatIntentError("spell resist_type choice is required")
        elif intent.get("resist_type") is not None:
            raise CombatIntentError("this spell does not take a resist_type")

    def _validate_spell(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any],
        *, waive_requirements: bool = False,
    ) -> None:
        if actor["kind"] not in {"player", "companion"}:
            raise CombatIntentError("enemy spell profiles are not enabled for this actor")
        if "rage" in actor["conditions"]:
            raise CombatIntentError("you cannot cast spells while raging")
        if condition_flags(
            self.catalog.conditions, actor.get("conditions") or {},
        )["blocks_spellcasting"]:
            raise CombatIntentError("you cannot cast spells until you finish a long rest")
        if bool((actor.get("armor_training") or {}).get("untrained_armor_worn")):
            raise CombatIntentError("armor you are not trained in blocks spellcasting")
        origin = resolve_spell_origin(self, instance, combat, actor, intent)
        spell_ref = str(intent.get("spell_ref") or "")
        spell_source = actor_spell_source(actor, spell_ref)
        spell = self.spells.get(spell_ref, source=spell_source)
        effect = (
            self.catalog.spell_effect(spell_ref, source=spell_source)
            if spell is not None else None
        )
        if spell is None:
            if spell_source:
                raise CombatIntentError(
                    f"spell source is unavailable: {spell_ref} ({spell_source})"
                )
            raise CombatIntentError("spell is not deterministically automated yet")
        if effect is not None and has_wish_keys(intent):
            raise AdjudicationCombatRefusal(
                "wish_branch_not_allowed", "only wish accepts branch fields"
            )
        if effect is None:
            entry = adjudication_entry(self.bundle, spell_ref)
            if entry is None:
                raise CombatIntentError("spell is not deterministically automated yet")
            from ..field.adjudications import adjudication_target_ids

            for key in REFUSAL_MODIFIER_KEYS:
                if intent.get(key):
                    raise AdjudicationCombatRefusal(
                        "adjudication_modifiers_not_supported",
                        f"{key} is not supported for a spell adjudication",
                    )
            slot_level_value = intent.get("slot_level", spell["level"])
            if has_branch(entry):
                self._validate_combat_wish(
                    instance, combat, intent, actor, economy, spell, spell_ref,
                    entry, slot_level_value,
                )
                return
            if has_wish_keys(intent):
                raise AdjudicationCombatRefusal(
                    "wish_branch_not_allowed", "only wish accepts branch fields"
                )
            validate_combat_adjudication_cast(
                self, instance, combat, intent, actor, economy, spell,
                spell_ref, entry,
                slot_level=slot_level_value,
                target_ids=adjudication_target_ids(intent),
            )
            return
        if not waive_requirements and spell_ref not in actor["spell_refs"]:
            raise CombatIntentError("spell is not prepared or known by the actor")
        # 后面每一条判断都问形状，不再比 mode 字面量：分辨率、窗口、区域种类
        # 各是 `spell_shapes` 的一格，抄错在这里是 AttributeError 而不是
        # 静默落到下一个分支。
        shape = shape_of(effect)
        if not waive_requirements:
            self._validate_metamagic(intent, actor, spell, effect, combat)
        if shape.window is Window.ON_BEING_HIT:
            raise CombatIntentError("this spell is cast as a reaction when you are hit")
        if shape.window is Window.AFTER_DAMAGE:
            raise CombatIntentError(
                "this spell is cast as a reaction after you take damage"
            )
        if not waive_requirements:
            error = validate_uses(
                self.features, self._feature_character(actor), intent, "cast_spell",
                attack_roll=shape.resolution is Resolution.ATTACK,
            )
            if error:
                raise CombatIntentError(error)
        if shape.window is Window.ON_HIT:
            # 命中触发法术只在命中触发窗口里选择，不能经 cast_spell 直施。
            raise CombatIntentError(
                "triggered spells are chosen in the hit trigger window"
            )
        if intent.get("retarget_mark"):
            # 转移标记是一次独立的声明：它复用同一个法术实例，因此不走
            # 施法成本、目标数量与免费次数那一整套。
            self._validate_mark_retarget(instance, combat, intent, actor, economy, effect)
            return
        if not waive_requirements:
            if intent.get("spend_luck") and shape.resolution is not Resolution.ATTACK:
                raise CombatIntentError("spend_luck requires a spell attack roll")
            self._validate_lucky_spend(instance, intent, actor)
        plan = self._metamagic_plan(
            intent, self._feature_character(actor), spell, effect, combat,
            conditions=actor.get("conditions") or {},
        ) if intent.get("metamagic") and not waive_requirements else None
        # Quickened Spell 把"一个动作的施法"改成附赠动作：成本要按它读，
        # 否则玩家付了附赠动作却仍被要求有动作。
        quickened = bool(plan and plan.has("quickened_spell"))
        cost = "bonus_action" if (
            quickened or str(spell["casting_time"]).startswith("Bonus Action")
        ) else "action"
        if not waive_requirements and not slot_available(economy, cost):
            raise CombatIntentError(f"the {cost.replace('_', ' ')} has already been spent")
        # Quickened 的双向互斥都靠这一条：本回合只要施放过 1 环+ 法术（含免费
        # 施法与专长来源），就不能再 Quickened，也不能在被 Quickened 之后放。

        slot_level = intent.get("slot_level", spell["level"])
        if isinstance(slot_level, bool) or not isinstance(slot_level, int):
            raise CombatIntentError("slot_level must be an integer")
        if not waive_requirements and economy.get("quickened_cast") and slot_level >= 1:
            # Quickened 之后本回合不能再放 1 环+（戏法不受限）。
            raise CombatIntentError(
                "a level 1+ spell cannot be cast after Quickened Spell this turn"
            )
        if not waive_requirements:
            if spell["level"] == 0:
                if slot_level != 0:
                    raise CombatIntentError("a cantrip does not use a spell slot")
            else:
                if slot_level == 0:
                    if free_cast_resource(actor, spell_ref, int(spell["level"])) is None:
                        raise CombatIntentError("the free spell cast is not available")
                elif economy.get("slot_spell_cast"):
                    raise CombatIntentError("only one spell slot can be expended on a turn")
                if slot_level != 0 and slot_level < spell["level"]:
                    raise CombatIntentError("slot_level is lower than the spell level")
                if slot_level != 0 and int(actor["slots"].get(str(slot_level), 0) or 0) < 1 \
                        and int((actor.get("font_slots") or {}).get(str(slot_level), 0) or 0) < 1:
                    raise CombatIntentError("the selected spell slot is not available")
        raw_targets = intent.get("target_ids")
        target_values = raw_targets if isinstance(raw_targets, list) else [intent.get("target_id")]
        target_ids: list[str] = [
            str(item or "") for item in target_values if str(item or "")
        ]
        # 施放时指定"不受影响"的生物（Spirit Guardians）走自己的一列，不与
        # `target_ids` 混用：后者是"打谁/选谁"，而这里选的是"放过谁"。只有
        # 数据显式声明 `designates_unaffected` 的区域法术才收这个键。
        unaffected = designated_unaffected(intent)
        self._validate_spell_unaffected(instance, combat, effect, target_ids, unaffected)
        # 免槽行让法术"可以施放"，不等于学会了它（Armor of Shadows 的 Mage
        # Armor 只能免费放，且自限挂在**支付这次施法的**免槽行上，不挂在共用
        # 的法术效果上）。
        if not waive_requirements:
            refusal = cast_route_refusal(
                self.features, self._feature_character(actor), actor, slot_level,
                spell_ref, free_cast_resource(actor, spell_ref, int(spell["level"])),
                target_ids, str(actor["actor_id"]),
                light_tier=actor_light_tier(combat, str(actor["actor_id"])),
            )
            if refusal:
                raise CombatIntentError(refusal)
        self._validate_spell_targets(
            instance, combat, actor, intent, spell_ref=spell_ref, spell=spell,
            effect=effect, shape=shape, slot_level=slot_level,
            target_ids=target_ids, origin=origin,
            character_level=spell_caster_level(actor),
            plan=plan,
        )
        maximise = intent.get("overchannel")
        if maximise is not None and not isinstance(maximise, bool):
            raise CombatIntentError("overchannel must be a boolean")
        if maximise:
            character = self._feature_character(actor)
            if not self.features.has_feature(
                character, OVERCHANNEL_FEATURE_ID, owner=OVERCHANNEL_OWNER,
            ):
                raise CombatIntentError("overchannel is required to maximize damage")
            # 列表归属来自官方目录的 `class_refs`；学派不是门槛。
            if OVERCHANNEL_SPELL_CLASS not in spell["class_refs"]:
                raise CombatIntentError("overchannel only applies to Wizard spells")
            # 这一格仍按 mode 名判：它问的不是"怎么定结果"，而是"取满"这条
            # 专有规则允许哪几族（`triggered_damage` 也有 damage 键，但"取满"
            # 是那一次施放买的东西，触发窗口里没有这一次施放）。改成
            # resolution 会把触发型放进来。
            if effect["mode"] not in {
                "spell_attack", "saving_throw", "automatic_damage", "area",
            } or not (effect.get("damage") or settlement_damage(effect)):
                raise CombatIntentError("this spell does not deal damage")
            if shape.zone is ZoneKind.SETTLED and not area_settles_at_cast(effect):
                # 区域只在施放当下掷一次伤害；之后每一次触发掷的是同一个法术
                # 实例的新一次伤害，而"取满"是那一次施放买的东西。
                raise CombatIntentError(
                    "overchannel cannot maximize a zone that settles after the cast"
                )
            max_slot = int(self.features.feature_value(
                character, OVERCHANNEL_FEATURE_ID, "maximum_slot_level", 0,
                owner=OVERCHANNEL_OWNER,
            ) or 0)
            if not 1 <= int(slot_level) <= max_slot:
                raise CombatIntentError(
                    f"maximized casting requires a spell slot of level 1-{max_slot}"
                )
            # 坏计数必须在这里炸掉，不能落成"首次免费"。
            try:
                feature_usage_count(
                    character, OVERCHANNEL_OWNER, OVERCHANNEL_FEATURE_ID,
                )
            except ClassFeatureError as exc:
                raise CombatIntentError(str(exc)) from exc
        if carries_form_ref(intent) and not (shape.form_target or shape.summon_target):
            raise CombatIntentError("this spell does not change shape")
        if effect["mode"] == "teleport":
            # One plan answers validation and settlement: destination/range,
            # companions and the blocked-landing rule cannot drift apart.
            try:
                validate_teleport_cast(
                    combat, actor, effect, intent,
                    range_ft=int(effect["range"]),
                    origin_space_id=origin.space_id,
                    view_of=lambda target: self._actor_view(instance, combat, target),
                )
            except spatial.SpatialError as exc:
                raise CombatIntentError(str(exc)) from exc
        elif intent.get("teleport_distance") is not None:
            raise CombatIntentError("teleport distance is not valid for this spell")
        elif has_teleport_passengers(intent):
            raise CombatIntentError("teleport passengers is not valid for this spell")
        if has_summon_cast_input(intent) and not shape.summon_target:
            raise CombatIntentError("this spell does not summon")
        if has_preserve_cast_input(intent) and not shape.preserve_target:
            raise CombatIntentError("this spell does not preserve remains")

    def _validate_combat_wish(
        self, instance: Any, combat: dict[str, Any], payload: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any], spell: dict[str, Any],
        spell_ref: str, entry: dict[str, Any], slot_level_value: Any,
    ) -> None:
        from ..field.adjudications import (
            AdjudicationRefusal,
            adjudication_target_ids,
            validate_adjudication_cast,
        )

        canonical = self._canonical_for_actor(instance, str(actor["actor_id"])) or {}
        if (
            wish_locked_in(canonical.get("conditions"))
            or wish_locked_in(actor.get("conditions"))
        ):
            raise AdjudicationCombatRefusal("wish_locked", "you can never cast Wish again")
        validate_combat_adjudication_cast(
            self, instance, combat, payload, actor, economy, spell, spell_ref,
            entry, slot_level=slot_level_value,
            target_ids=adjudication_target_ids(payload), gm_request=False,
        )
        try:
            wish_cast = normalize_wish_cast(payload, entry=entry, spells=self.spells)
        except WishRefusal as exc:
            raise AdjudicationCombatRefusal(exc.code, exc.message) from None

        if wish_cast.option.get("route") == GM_TEXT_ROUTE:
            try:
                validate_adjudication_cast(
                    self.read_state(instance), entry, payload, gm_request=True,
                )
            except AdjudicationRefusal as exc:
                raise AdjudicationCombatRefusal(exc.code, exc.message) from None
            return

        dup_ref = replicate_spell_ref(wish_cast)
        dup_entry = adjudication_entry(self.bundle, dup_ref)
        dup_effect = self.catalog.spell_effects.get(dup_ref.removeprefix("spell:"))
        if dup_effect is None and not isinstance(dup_entry, dict):
            raise AdjudicationCombatRefusal(
                "wish_replicate_unsupported", "replicated spell is unsupported in combat"
            )
        if has_branch(dup_entry):
            raise AdjudicationCombatRefusal(
                "wish_replicate_unsupported", "replicated spell is unsupported in combat"
            )
        dup_spell = self.spells.get(dup_ref)
        if not isinstance(dup_spell, dict):
            raise AdjudicationCombatRefusal("wish_replicate_invalid", "replicated spell is missing")
        base_level = int(dup_spell["level"])
        dup_intent = replicated_cast_intent(
            wish_cast, actor_id=str(actor["actor_id"]), slot_level=base_level,
        )
        if dup_effect is not None:
            self._validate_spell(
                instance, combat, dup_intent, actor, economy, waive_requirements=True,
            )
            return
        if not isinstance(dup_entry, dict):
            raise AdjudicationCombatRefusal(
                "wish_replicate_unsupported", "replicated spell is unsupported in combat"
            )
        validate_combat_adjudication_cast(
            self, instance, combat, dup_intent, actor, economy, dup_spell,
            dup_ref, dup_entry, slot_level=base_level,
            target_ids=adjudication_target_ids(dup_intent), waive_requirements=True,
        )

    def _spell_target_visible(
        self, instance: Any, combat: dict[str, Any],
        actor: dict[str, Any], target: dict[str, Any],
        *, observer: dict[str, Any] | None = None,
    ) -> bool:
        """Whether the caster can see this creature right now.

        Visibility is not "is it invisible": it is "does its Invisible still
        hide it from *me*".  The registry owns the second half -- the negations
        that cancel ``invisible`` -- so this method asks the same list the
        attack matrix asks, at this distance, instead of inventing a second
        rule for spell targeting.  ``observer`` is who perceives right now
        (the linked creature under Gaze of Two Minds).
        """

        viewer = observer or actor
        if swallow_boundary(combat, str(viewer["actor_id"]), str(target["actor_id"])):
            return False
        target_conditions = target.get("conditions") or {}
        if "invisible" not in target_conditions:
            return True
        negations: set[str] = set()
        for declaration in (
            (self.catalog.conditions.get("invisible") or {}).get("attack_modes") or []
        ):
            negations.update(str(code) for code in declaration.get("negated_by") or [])
        viewer = observer or actor
        distance = self._distance(
            combat, str(viewer["actor_id"]), str(target["actor_id"]),
        )
        return bool(negations & vision_codes(self, viewer, distance=distance))

    def _validate_mark_retarget(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any], effect: dict[str, Any],
    ) -> None:
        """Every precondition of "move the mark" is checked before any event.

        The move is free on purpose: it reuses the instance, so it must not
        look like a second cast to validation, the reducer or the log.  What it
        does cost is the Bonus Action, and what it requires is that the spell
        it moves is still *this caster's* current instance.
        """

        if not effect.get("marks_target"):
            raise CombatIntentError("this spell has no mark to move")
        if not owned_mark(actor):
            raise CombatIntentError("there is no Hunter's Mark to move")
        if int(economy.get("bonus_action", 0) or 0) < 1:
            raise CombatIntentError("the bonus action has already been spent")
        raw = intent.get("target_ids")
        target_ids = [str(item) for item in raw] if isinstance(raw, list) else []
        if len(target_ids) != 1 or not target_ids[0]:
            raise CombatIntentError("the mark moves to exactly one creature")
        new_target_id = target_ids[0]
        current_id = str(owned_mark(actor).get("mark_target_id") or "")
        if not current_id:
            raise CombatIntentError("this Hunter's Mark has no target")
        if new_target_id == current_id:
            raise CombatIntentError("the mark is already on that creature")
        current = self._actor_view(instance, combat, current_id)
        if int(current.get("hp", 0) or 0) > 0:
            raise CombatIntentError(
                "the mark can only move after its target drops to 0 hit points"
            )
        target = self._actor_view(instance, combat, new_target_id)
        if int(target.get("hp", 0) or 0) <= 0:
            raise CombatIntentError("spell target is not active")
        if str(target.get("side") or "") == str(actor.get("side") or ""):
            # 与施放同一条边界：标记属于进攻性法术，不能落在盟友身上。
            raise CombatIntentError("Hunter's Mark marks a hostile creature")
        self._require_range(
            combat, str(actor["actor_id"]), new_target_id,
            int(effect.get("mark_retarget_range") or effect.get("range") or 0),
        )
        if not self._spell_target_visible(instance, combat, actor, target):
            raise CombatIntentError("you cannot see the new target")

    def _validate_cantrip_temp_hp_target(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], spell: dict[str, Any], effect: dict[str, Any],
    ) -> None:
        """Improved Blessed Strikes' temp HP grant, checked before any dice roll.

        Every clause of "when you cast a Cleric cantrip that deals damage, you
        can grant ... to yourself or one creature you can see within 60 feet"
        is a separate gate: the feature, the Potent Spellcasting option being
        the one actually chosen, a damaging cantrip, an ally, and the range.
        Granting on a hostile is refused: temporary hit points are a benefit,
        and "one creature" is never read as "any creature, including the one I
        am shooting".
        """

        raw = intent.get("cantrip_temp_hp_target_id")
        if raw is None:
            return
        if not isinstance(raw, str) or not raw:
            raise CombatIntentError("cantrip_temp_hp_target_id must be an actor id")
        character = self._feature_character(actor)
        if not self.features.has_feature(character, "improved_blessed_strikes"):
            raise CombatIntentError(
                "improved blessed strikes is required to grant temporary hit points"
            )
        if int(spell.get("level", 0) or 0) != 0 or not effect.get("damage"):
            raise CombatIntentError("the temporary hit points require a damaging cantrip")
        if self._potent_spellcasting_owner(actor, spell) != "class:cleric":
            raise CombatIntentError(
                "cleric potent spellcasting is required to grant the temporary hit points"
            )
        target = self._actor_view(instance, combat, raw)
        if str(target.get("side") or "") != str(actor.get("side") or ""):
            raise CombatIntentError(
                "the temporary hit points must go to the caster or an ally"
            )
        if "dead" in (target.get("conditions") or {}):
            raise CombatIntentError("the temporary hit point target is not active")
        if raw != str(actor["actor_id"]):
            self._require_range(
                combat, str(actor["actor_id"]), raw,
                int(self.features.feature_value(
                    character, "improved_blessed_strikes", "temp_hp_range_ft", 0,
                ) or 0),
            )
