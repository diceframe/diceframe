"""Spell casting resolution: the spell event pipeline and everything it settles with."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any

from src.rulesets.dnd2024.character.builder import ability_modifier
from ..items.worn import worn_ability_check_bonus, worn_ignored_cover_source
from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.features.resources import (
    OVERCHANNEL_FEATURE_ID, OVERCHANNEL_OWNER, USAGE_SCOPE_LONG_REST, feature_usage_count,
)
from .effect_items import (
    ORDER_PLAIN, ORDER_SPELL, EffectSource,
    damage_item, declared_condition_codes, normalize_spell_effect, render_effect,
)
from .d20_defer import defer_context_of, mark_rng
from .cast_frame import cast_frame_events
from .item_cast import item_caster_view
from .spell_damage import damage_node_for
from .spell_shapes import Resolution, Window, ZoneKind, shape_of
from .spell_repeat import self_heal_events
from .spell_healing import healing_spell_events
from .action_adapter import (
    double_dice_counts, formula_node_from_dice_formula, heal_ability_modifier_node,
    maximize_dice_nodes, roll_damage_node, spell_formula_node,
)
from .primitives import (
    CombatIntentError, actor_kind as _actor_kind, enemy_actor as _enemy_actor, world_minutes,
)
from .revive import revive_spell_events, stabilize_spell_events
from .check_modes import (
    HUNTERS_MARK_REF, condition_check_bonus_rolls, condition_check_penalty_fields,
    condition_flags, damage_penalty_terms, effective_speed, owned_mark,
)
from src.rulesets.dnd2024.features.attack_declarations import (
    committed_hit_events, held_hit_declarations,
)
from . import invocation_effects
from . import spell_overchannel
from .teleport import cast_teleport_events
from .polymorph import form_cast_events
from .summoning import cast_summon_events
from .preserve_remains import cast_preserve_events
from .spell_constructs import (
    construct_cast_events,
    construct_plan,
    strike_geometry_combat,
)
from .area_settlement import cast_area_events, move_entry_events, zone_created_event
from .obscurement import zone_speed_halved
from .spell_origin import resolve_spell_origin
from ..spells.casting import free_cast_resource
from ..spells.removal import condition_removal_event, remove_condition_choices_of
from ..spells.sources import actor_spell_source
from ..spells.adjudications import adjudication_entry
from .adjudication_spells import resolve_combat_adjudication_fallback
from .cover import cover_axis
from .reaction_spells import effective_armor_class
from .revive_penalty import penalized_total

if TYPE_CHECKING:
    from ..features.resolver import Dnd2024ClassFeatureResolver
    from ..spells.catalog import Dnd2024SpellCatalog
    from .catalog import Dnd2024CombatCatalog


# Potent Spellcasting is declared once per casting class with its own
# ``cantrip_source_class``; both declarations have to be asked separately.
POTENT_SPELLCASTING_OWNERS = ("class:cleric", "class:druid")


def _without_consumed_conditions(
    view: dict[str, Any], consumed: set[tuple[str, str]],
) -> dict[str, Any]:
    """Hide conditions an earlier attack roll of the same batch consumed.

    一次施法只产出一个事件批次，状态要到 ``apply_batch`` 才落地；多道射线在
    同一批次内循环时，每道都会读到施法前的条件集合。RAW 规定"你的下一次攻击
    掷骰"类条件在第一次掷骰后即消耗，因此循环用本函数的副本逐 beam 隐藏已消耗
    条件，既不提前改状态，也不让后续射线重复受益。
    """

    conditions = {
        code: entry
        for code, entry in (view.get("conditions") or {}).items()
        if (str(view.get("actor_id") or ""), str(code)) not in consumed
    }
    return {**view, "conditions": conditions}


class CombatSpellResolutionMixin:
    """Turn a validated cast into spell events, saving throws, and damage."""

    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by the combat engine and its other mixins; no runtime state.
        bundle: Any
        def _consume_save_markers(self, target_id: str, target: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _damage_roll(self, damage_node: Any, plan: Any, rng: Any, *, allow_metamagic: bool = True) -> Any: ...
        def _spell_damage_roll(self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], damage_node: Any, plan: Any, rng: Any, *, allow_metamagic: bool = True) -> Any: ...
        def _duration_for(self, effect: dict[str, Any], spell: dict[str, Any] | None, slot_level: int, plan: Any) -> Any: ...
        def _mark_duration_hours(self, effect: dict[str, Any], slot_level: int) -> int: ...
        _ability_rule_context: Any
        _ability_rule_damage_events: Any
        _ability_victory_events: Any
        _deferred_after_check: Any
        _deferred_stamp_check: Any
        _roll_id: Any
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _blessed_healer_events(
            self, actor: dict[str, Any], actor_id: str, slot_level: int,
            spell: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _canonical_for_actor(self, instance: Any, actor_id: str) -> dict[str, Any]: ...
        def _concentration_events(
            self, instance: Any, combat: dict[str, Any],
            target: dict[str, Any], damage: int, rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _condition_immunity_blocker(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            condition_id: str,
        ) -> dict[str, str] | None: ...
        def _consume_attack_conditions(
            self, actor_id: str, target_id: str, actor: dict[str, Any], target: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _cover_record(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            *, observer_id: str = "",
        ) -> dict[str, Any]: ...
        def _cover_save_bonus(
            self, instance: Any, combat: dict[str, Any], target: dict[str, Any],
            ability: str, *, axis: tuple[str, str] = ("horizontal", ""), observer_id: str = "",
        ) -> dict[str, Any]: ...
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        def _effective_conditions(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        ) -> dict[str, Any]: ...
        def _enemy_zero_hp_feature_events(
            self, instance: Any, combat: dict[str, Any], source_actor_id: str,
            target: dict[str, Any], damage_taken: int,
        ) -> list[dict[str, Any]]: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        def _healing_rider_events(
            self, actor: dict[str, Any], target_id: str, target: dict[str, Any],
            slot_level: int, spell: dict[str, Any], actor_id: str,
        ) -> list[dict[str, Any]]: ...
        def _logical_minutes(self, instance: Any) -> int: ...
        def _mark_rider_row(self, actor: dict[str, Any], target_id: str) -> dict[str, Any] | None: ...
        @staticmethod
        def _position(combat: dict[str, Any], actor_id: str) -> int: ...
        def _resist_damage(
            self, target: dict[str, Any], amount: int, damage_type: str,
        ) -> tuple[int, str]: ...
        def _rider_damage_event(
            self, row: dict[str, Any], target: dict[str, Any],
            critical: bool, rng: Any,
            *, penalty_terms: Sequence[tuple[str, str]] = (),
        ) -> tuple[dict[str, Any] | None, int]: ...
        def _saving_throw_check(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            actor_id: str, ability: str, dc: int, source_actor_id: str,
            events: list[dict[str, Any]], rng: Any, *, against_spell: bool = False,
            forced_outcome: str = "", purpose: Any = "",
        ) -> dict[str, Any]: ...
        @staticmethod
        def _spell_caster(actor: dict[str, Any], spell_ref: str) -> dict[str, Any]: ...
        def _spell_cost_events(self, actor, spell, slot_level, *, spend_action=True, quickened=False): ...
        def _spell_miss_half_event(
            self, instance: Any, combat: dict[str, Any],
            effect: dict[str, Any], spell: dict[str, Any], actor: dict[str, Any],
            target: dict[str, Any], slot_level: int, rng: Any, *, damage_type: str = "",
        ) -> dict[str, Any] | None: ...
        def _stamp_persistent_effect(
            self, instance: Any, applied: dict[str, Any], entry: dict[str, Any],
            target: dict[str, Any], duration_code: str, slot_level: int,
            spell_level: int, *, caster: dict[str, Any] | None = None,
        ) -> None: ...
        def _strength_total_replacement(
            self, target: dict[str, Any], ability: str, total: int,
        ) -> tuple[int, dict[str, Any]]: ...
        def _sundering_bonus(
            self, target: dict[str, Any], actor_id: str,
        ) -> tuple[int, str]: ...
        catalog: Dnd2024CombatCatalog
        features: Dnd2024ClassFeatureResolver
        spells: Dnd2024SpellCatalog

    @staticmethod
    def _spell_end_trigger_events(
        actor: dict[str, Any], trigger: str,
    ) -> list[dict[str, Any]]:
        """Events that end spells whose condition declares ``ends_on`` ``trigger``.

        Read from the *pre-resolution* actor view, so a condition applied by the
        very spell cast in this batch is never ended by that same cast: the old
        spell ends, the new one takes over intact.

        A condition owned by a concentration spell ends the whole spell: one
        ``dnd2024.concentration.ended`` per owner, and the existing reducer
        cascade removes every condition the owner had applied (to all targets).
        Conditions with no owner are removed individually.

        ``damage_dealt`` has exactly one call site, and it can only ever be a
        turn-boundary payout (see ``ongoing_effects._damage_dealt_end_events``):
        an attack roll and a spell cast both fire inside the batch that
        produces their damage, so a state they end is already gone before that
        damage lands.
        """

        events: list[dict[str, Any]] = []
        owners: set[str] = set()
        for condition_id, meta in (actor.get("conditions") or {}).items():
            if not isinstance(meta, dict):
                continue
            if trigger not in (meta.get("ends_on") or []):
                continue
            owner = str(meta.get("concentration_owner") or "")
            if not owner:
                events.append({
                    "type": "condition.removed", "target_id": actor["actor_id"],
                    "condition": condition_id,
                })
                continue
            if owner in owners:
                continue
            owners.add(owner)
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": owner,
                "reason": "spell_ended_early",
            })
        return events

    def _evasion_applies(self, target: dict[str, Any], ability: str) -> bool:
        """Whether Evasion rewrites this effect's damage branches.

        Evasion only matches the effect the declaration names -- a Dexterity
        save that already allows half damage on a success.  It is not a global
        halving of Dexterity saves, and an Incapacitated holder gets nothing.
        """

        if target.get("kind") not in {"player", "companion"}:
            return False
        flags = condition_flags(self.catalog.conditions, target.get("conditions") or {})
        if flags["incapacitated"]:
            return False
        character = self._feature_character(target)
        declared = self.features.feature_value(
            character, "evasion", "half_on_success_save", "",
        )
        return str(declared) == ability

    def _relentless_rage_marker(
        self, instance: Any, target: dict[str, Any],
    ) -> dict[str, Any] | None:
        """The state a damage event needs so the reducer can offer Relentless Rage.

        The declaration answers ``what`` (DC ladder, ability, HP formula); the
        target's own feature state answers ``which DC``.  Nothing is rolled and
        no decision is opened here: only a damage batch that would actually
        reach 0 HP (temp HP already absorbed) may open the window, and that is
        the reducer's boundary.
        """

        if target.get("kind") not in {"player", "companion"}:
            return None
        if "rage" not in (target.get("conditions") or {}):
            return None
        character = self._feature_character(target)
        if not self.features.has_feature(character, "relentless_rage"):
            return None
        base_dc = self.features.feature_value(
            character, "relentless_rage", "base_dc", 10,
        )
        step = self.features.feature_value(
            character, "relentless_rage", "dc_step", 5,
        )
        multiplier = self.features.feature_value(
            character, "relentless_rage", "hp_multiplier", 2,
        )
        ability = str(self.features.feature_value(
            character, "relentless_rage", "save_ability", "con",
        ) or "con")
        stored = (character.get("features") or {}).get("relentless_rage")
        stored_dc = stored.get("next_dc") if isinstance(stored, dict) else None
        dc = int(base_dc)
        if isinstance(stored_dc, int) and not isinstance(stored_dc, bool):
            dc = stored_dc
        class_level = 0
        rows = (character.get("build") or {}).get("class_levels") or []
        for row in rows:
            if isinstance(row, dict) and str(row.get("class_ref")) == "class:barbarian":
                raw_level = row.get("level")
                if isinstance(raw_level, int) and not isinstance(raw_level, bool):
                    class_level = raw_level
                break
        if class_level <= 0:
            return None
        kind, raw_id = _actor_kind(str(target.get("actor_id") or ""))
        human = kind == "player" and not is_ai_controlled(instance, raw_id)
        return {
            "dc": dc,
            "dc_step": int(step) if isinstance(step, int) else 5,
            "hp_amount": int(multiplier) * class_level,
            "save_ability": ability,
            "assigned_to": raw_id if human else str(getattr(instance, "gm_uid", "") or ""),
        }

    def _mark_retarget_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        effect: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Move the mark to a new creature without casting anything.

        Validation already proved every precondition (own instance, the marked
        creature at 0 HP, the new one visible and in range, a Bonus Action to
        spend); this method only builds the events, and it fails closed if the
        instance went away between the two steps.

        No ``spell_cast`` trigger fires and no cost is paid: the spell instance
        keeps its identity, so its remaining duration is untouched.
        """

        actor_id = str(intent["actor_id"])
        actor = self._actor_view(instance, combat, actor_id)
        mark = owned_mark(actor)
        if not mark:
            raise CombatIntentError("there is no Hunter's Mark to move")
        target_ids = intent.get("target_ids")
        target_id = str(target_ids[0]) if isinstance(target_ids, list) and target_ids else ""
        if not target_id:
            raise CombatIntentError("the mark needs a new target")
        if not effect.get("marks_target"):  # pragma: no cover - catalog guard
            raise CombatIntentError("only a mark instance can be moved")
        return [
            {
                "type": "dnd2024.action.spent", "actor_id": actor_id,
                "resource": "bonus_action", "amount": 1,
            },
            {
                "type": "dnd2024.concentration.retargeted",
                "actor_id": actor_id, "spell_ref": HUNTERS_MARK_REF,
                "target_id": target_id,
                "previous_target_id": str(mark.get("mark_target_id") or ""),
            },
        ]

    def _potent_spellcasting_owner(
        self, actor: dict[str, Any], spell: dict[str, Any],
    ) -> str:
        """Which class's Potent Spellcasting option covers this spell, if any.

        The id is declared twice -- ``class:cleric`` and ``class:druid`` -- with
        different ``cantrip_source_class`` values, so ownership has to be
        resolved per declaration: a Cleric's option never boosts a Druid cantrip
        even though both are called Potent Spellcasting, and a character holding
        both options must not have one silently answer for the other.
        """

        if int(spell.get("level", 0) or 0) != 0:
            return ""
        refs = spell.get("class_refs") or []
        character = self._feature_character(actor)
        for owner in POTENT_SPELLCASTING_OWNERS:
            if not self.features.has_feature(
                character, "potent_spellcasting", owner=owner,
            ):
                continue
            source = str(self.features.feature_value(
                character, "potent_spellcasting", "cantrip_source_class", "",
                owner=owner,
            ) or "")
            if source and source in refs:
                return owner
        return ""

    def _potent_spellcasting_bonus(
        self, actor: dict[str, Any], spell: dict[str, Any],
    ) -> int:
        """The Wisdom modifier a Potent Spellcasting option adds to this cantrip."""

        owner = self._potent_spellcasting_owner(actor, spell)
        if not owner:
            return 0
        character = self._feature_character(actor)
        ability = str(
            self.features.feature_value(
                character, "potent_spellcasting", "ability", "", owner=owner,
            ) or ""
        )
        if not ability:
            return 0
        return ability_modifier(actor["abilities"].get(ability, 10))

    @staticmethod
    def is_sorcerer_spell(spell: dict[str, Any]) -> bool:
        """Whether this spell is on the Sorcerer list.

        Innate Sorcery's +1 DC and attack Advantage are limited to "your
        Sorcerer spells", so the list membership -- not the caster's level -- is
        what decides.  A multiclass caster's Wizard spell keeps its own DC.
        """

        return "class:sorcerer" in (spell.get("class_refs") or ())

    def _spell_save_dc(self, actor: dict[str, Any], spell: dict[str, Any]) -> int:
        """The DC for *this* spell: base, plus Innate Sorcery when it applies."""

        base = int(actor.get("spell_save_dc", 0) or 0)
        if (
            self.is_sorcerer_spell(spell)
            and "innate_sorcery" in (actor.get("conditions") or {})
        ):
            return base + 1
        return base

    def _spell_effective_range(
        self, actor: dict[str, Any], spell: dict[str, Any], effect: dict[str, Any],
        metamagic_plan: Any = None,
    ) -> int:
        """``effect["range"]`` after the Druid 15 Elemental Fury upgrade.

        Only the Druid side grows: Improved Elemental Fury extends Druid cantrips
        whose base range is already 10 feet or more by 300 feet, so a Touch or
        Self cantrip keeps its range.  The upgrade is a property of the option
        the character chose, not of the class row, hence the same owner-scoped
        question Potent Spellcasting damage asks.
        """

        base = int(effect["range"])
        # 祈唤给的射程加值先落在"生效射程"上，Distant Spell 再对它翻倍：
        # 反过来的话 15 级 Eldritch Spear 只会多 30 尺。
        extended = base + invocation_effects.spear_range_bonus(
            self.features, self._feature_character(actor),
            str(spell.get("ref") or ""), base,
        )
        if metamagic_plan is not None and metamagic_plan.has("distant_spell"):
            # Distant Spell 只看声明出来的语义（`range_kind`），不读散文：
            # 射程 ≥5 尺翻倍；触及变 30 尺（Touch 的 `range` 也是 5，不能按
            # 数值翻倍成 10）；Self 不变——"自己"没有可以拉长的距离。
            kind = str(effect.get("range_kind") or "")
            if kind == "self":
                return base
            if kind == "touch":
                return 30
            if kind == "feet":
                return extended * 2
            return base
        if self._potent_spellcasting_owner(actor, spell) != "class:druid":
            return extended
        character = self._feature_character(actor)
        if not self.features.has_feature(character, "improved_elemental_fury"):
            return extended
        bonus = int(self.features.feature_value(
            character, "improved_elemental_fury", "range_bonus_ft", 0,
        ) or 0)
        minimum = int(self.features.feature_value(
            character, "improved_elemental_fury", "range_minimum_ft", 0,
        ) or 0)
        if not bonus or base < minimum:
            return extended
        return extended + bonus

    def _add_cantrip_damage_bonus(
        self, actor: dict[str, Any], spell: dict[str, Any], spell_ref: str,
        node: dict[str, Any],
    ) -> dict[str, Any]:
        """Add flat per-roll cantrip bonuses as one constant.

        Potent Spellcasting (a class option) and Agonizing Blast (an invocation
        bound to this cantrip) are the same shape: a flat modifier on every
        damage roll.  Summing them here keeps every damage branch calling one
        function instead of each growing another branch, and the constant keeps
        crits from doubling it.
        """

        bonus = self._potent_spellcasting_bonus(actor, spell)
        bonus += invocation_effects.agonizing_bonus(
            self.features, self._feature_character(actor), actor, spell, spell_ref,
        )
        if not bonus:
            return node
        return {
            "op": "add",
            "args": [node, {"op": "constant", "value": bonus}],
        }

    def _cantrip_temp_hp_events(
        self, actor: dict[str, Any], actor_id: str, spell: dict[str, Any],
        effect: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Cleric 14's Improved Blessed Strikes: temp HP after a damaging cantrip.

        The wording gates on the spell ("when you cast a Cleric cantrip that
        deals damage"), not on the outcome, so a target that saved against the
        cantrip still enables the grant.  The amount is twice the Wisdom
        modifier and lands once per casting, on the caster or on one creature
        within 60 feet -- ``_validate_spell`` has already proved both.
        """

        target_id = str(intent.get("cantrip_temp_hp_target_id") or "")
        if not target_id:
            return []
        if int(spell.get("level", 0) or 0) != 0 or not effect.get("damage"):
            return []
        if self._potent_spellcasting_owner(actor, spell) != "class:cleric":
            return []
        character = self._feature_character(actor)
        if not self.features.has_feature(character, "improved_blessed_strikes"):
            return []
        multiplier = int(self.features.feature_value(
            character, "improved_blessed_strikes", "temp_hp_ability_multiplier", 0,
        ) or 0)
        ability = str(self.features.feature_value(
            character, "potent_spellcasting", "ability", "", owner="class:cleric",
        ) or "")
        if not multiplier or not ability:
            return []
        amount = multiplier * ability_modifier(actor["abilities"].get(ability, 10))
        if amount <= 0:
            # 负的 Wisdom 修正不会产生"负临时 HP"：不授予，而不是扣血。
            return []
        return [{
            "type": "resource.changed", "resource": "temp_hp",
            "target_id": target_id, "delta": amount, "amount": amount,
            "source_actor_id": actor_id, "rolls": [],
            "granted_by_feature": "improved_blessed_strikes",
        }]

    def _maybe_overchannel(self, intent: dict[str, Any], node: dict[str, Any]) -> dict[str, Any]:
        """门控已由 _validate_spell 完成（fail closed）；此处只做变换。"""

        if not intent.get("overchannel"):
            return node
        return maximize_dice_nodes(node)

    def _obscuring_zone_event(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        effect: dict[str, Any], actor_id: str, spell_ref: str, slot_level: int,
        target_ids: list[str], spell: dict[str, Any] | None = None,
        plan: Any = None, area: dict[str, Any] | None = None, anchor_actor_id: str | None = None,
    ) -> dict[str, Any]:
        # 造区域事实与结算区域伤害分属两个读者，构造那半在 `area_settlement`。
        # `intent_id` 在这里读：意图键只在本层读、以参数下传，是本包的一条硬规矩
        # （`spell_repeat` 就是因为在新模块里读 `target_id` 才被判了新债务）。
        zone_id = f"{spell_ref}:{actor_id}:{str(intent.get('intent_id') or '')}"
        return zone_created_event(
            self, instance, combat, zone_id, effect, actor_id, spell_ref,
            slot_level, target_ids, spell, plan, area, anchor_actor_id=anchor_actor_id,
        )

    def _spell_source(
        self, effect: dict[str, Any], spell: dict[str, Any], spell_ref: str,
        actor: dict[str, Any], slot_level: int, plan: Any, intent: dict[str, Any],
        *, duration_text: str | None = None,
    ) -> EffectSource:
        """这次施放的来源快照：以谁的名义、多久、凭什么抵抗。

        这些值都由施放当刻决定（环阶、超魔法、施法属性），目录数据里没有，
        所以只能由来源算好交给渲染器——效果项本身不知道自己是法术。
        """

        # 物品施法（如 potion_of_speed）共用 source_spell_ref=spell:haste；
        # 未来做加速术迟缓（lethargy）须按物品来源区分，避免误伤药水。
        return EffectSource(
            ref=spell_ref,
            # 施放侧的历史键序：`duration` 在 `source_actor_id` 之前。
            order=ORDER_SPELL,
            # 无槽施放（戏法/免槽）记的是法术自身环阶，不是 0：解除魔法拿它
            # 判定"来源法术几环"，写 0 会让戏法变成自动被解除。
            level=int(slot_level) if int(slot_level) > 0 else int(spell["level"]),
            duration_text=(
                duration_text if duration_text is not None
                else self._duration_for(effect, spell, slot_level, plan).as_condition_text()
            ),
            # 每回合重复豁免：DC 是施放当刻的快照，之后施法者属性变化不影响。
            # 快照取的是**这个法术**的 DC：Innate Sorcery 的 +1 只对术士法术生
            # 效，若这里读基础 DC，首次豁免与后续豁免会差 1。
            save_dc=(
                self._spell_save_dc(actor, spell)
                if effect.get("save_repeat") is not None else None
            ),
            # 选择型抗性：施法时选定的伤害类型写进 condition 元数据，
            # 之后由结算期的抗性辅助读取（客户端不能直接写元数据）。
            resist_types=(
                (str(intent["resist_type"]),) if effect.get("resist_choice") else ()
            ),
        )

    def _metamagic_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor_id: str, spell: dict[str, Any], effect: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict[str, Any], Any]:
        """Settle the modifiers: pay the points, then hand back the effect.

        Transmuted Spell is applied by rewriting the *effect's* damage type on a
        copy, because every consumer below (damage, resistance, riders) reads
        that field and must see one answer.
        """

        from ..spells import metamagic

        if not (intent.get("metamagic") or []):
            return [], effect, None
        character = self._canonical_for_actor(instance, actor_id)
        stored = self.features.metamagic_known(character)
        known: dict[str, Any] = {option_id: {} for option_id in stored}
        economy = combat.get("economy") or {}
        active = "innate_sorcery" in (character.get("conditions") or {})
        plan = metamagic.plan(
            intent,
            spell=spell,
            effect=effect,
            known=known,
            points=int((character.get("resources") or {}).get("class", {})
                       .get("sorcery_points", {}).get("current", 0) or 0),
            incarnate=active and self.features.has_feature(
                character, "sorcery_incarnate",
            ),
            apotheosis=active and self.features.has_feature(
                character, "arcane_apotheosis",
            ),
            free_used_this_turn=bool(economy.get("free_metamagic_used")),
            cast_level_one_plus_this_turn=bool(economy.get("cast_level_one_plus")),
        )
        events: list[dict[str, Any]] = []
        if plan.cost:
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
                "resource_id": "sorcery_points", "amount": plan.cost,
            })
        if plan.free_used:
            events.append({
                "type": "dnd2024.metamagic.free_used", "actor_id": actor_id,
            })
        events.append({
            "type": "dnd2024.metamagic.applied", "actor_id": actor_id,
            "options": list(plan.applied), "cost": plan.cost,
        })
        if plan.has("transmuted_spell"):
            changed = dict(effect)
            changed["damage_type"] = plan.parameter("transmuted_spell")
            effect = changed
        return events, effect, plan

    def _spell_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
        *, repeat: bool = False, pay_cost: bool = True,
        cast_fixed: dict[str, Any] | None = None,
        construct: dict[str, Any] | None = None,
        spell_effect: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Settle one cast.  ``repeat`` is the second attack of a running spell:
        no slot, no earlier spell ended, no concentration instance started, and
        nothing reported as cast.  Everything after -- attack roll, damage,
        the target's concentration check -- is shared.

        ``pay_cost`` is ``False`` when somebody else already paid: an item
        activation spends the action and its own charge before calling in, so
        the cast itself must not spend a second action or a spell slot.  Only
        the cost block is skipped -- ``slot_level`` keeps its meaning (the item
        casts at the spell's own level), and every downstream rule still runs.

        ``construct`` is the live construct record of a maneuver repeat: the
        placement the strike is measured from (the copy is never re-placed).
        """

        actor_id = str(intent["actor_id"])
        spell_ref = str(intent["spell_ref"])
        # 起源专长授予的法术按专长自己的施法属性结算命中、DC 与治疗加值。
        actor = self._spell_caster(self._actor_view(instance, combat, actor_id), spell_ref)
        if cast_fixed:
            actor = item_caster_view(actor, cast_fixed)
        origin = resolve_spell_origin(
            self, instance, combat, actor, intent,
            active=pay_cost and not repeat and cast_fixed is None,
        )
        spell_source = actor_spell_source(actor, spell_ref) if cast_fixed is None else ""
        spell = self.spells.get(spell_ref, source=spell_source)
        if spell is None:  # pragma: no cover - validation guards this
            if spell_source:
                raise CombatIntentError(
                    f"spell source is unavailable: {spell_ref} ({spell_source})"
                )
            raise CombatIntentError("spell is missing")
        effect = (
            spell_effect if spell_effect is not None
            else self.catalog.spell_effect(spell_ref, source=spell_source)
        )
        if effect is None:
            return resolve_combat_adjudication_fallback(
                self, instance, combat, intent, actor, spell_ref=spell_ref, spell=spell,
                slot_level=int(intent.get("slot_level", spell["level"]) or 0),
                intent_id=str(intent.get("intent_id") or ""), pay_cost=pay_cost, rng=rng,
            )
        # 形状在装载期就定了（`_check_mode_shape`），读表而不是比字符串。
        shape = shape_of(effect)
        if shape.window is Window.ON_HIT:
            # ON_HIT 法术走命中触发窗口（combat/hit_triggers.py），直施 fail closed。
            raise CombatIntentError("triggered spells are chosen in the hit trigger window")
        if intent.get("retarget_mark"):
            # 转移标记复用原法术实例，不扣资源也不重置剩余时长。
            return self._mark_retarget_events(instance, combat, intent, effect)
        slot_level = int(intent.get("slot_level", spell["level"]) or 0)
        metamagic_events, effect, metamagic_plan = self._metamagic_events(
            instance, combat, intent, actor_id, spell, effect,
        )
        # 一次施法只有一个启用状态：所有目标、所有射线共享它。
        overchannel = bool(intent.get("overchannel"))
        target_ids = intent.get("target_ids")
        if not isinstance(target_ids, list):
            target_ids = [intent.get("target_id")]
        target_ids = [str(item) for item in target_ids if item]
        # 一次施放只允许一次 Empowered / Seeking：多目标与多射线共享标记。
        empowered_spent = False
        seeking_spent = False
        events: list[dict[str, Any]] = [
            *metamagic_events,
            *cast_frame_events(
                self, actor, spell, spell_ref, slot_level, effect, target_ids,
                repeat=repeat,
                quickened=bool(
                    metamagic_plan and metamagic_plan.has("quickened_spell")
                ),
                extended=bool(
                    metamagic_plan is not None
                    and metamagic_plan.has("extended_spell")
                ),
                overchannel=overchannel,
                prior_events=metamagic_events,
                pay_cost=pay_cost,
                origin_actor_id=origin.origin_actor_id,
            ),
        ]
        if shape.preserve_target:
            # Gentle Repose touches a remains scene object: the cast frame has
            # already paid action/slot, and the plan settles the freeze state.
            events.extend(cast_preserve_events(
                combat=combat, actor_id=actor_id, effect=effect, payload=intent,
                range_ft=int(effect.get("range") or 0),
                now_minutes=int(world_minutes(instance)),
            ))
            return events
        construct_record: dict[str, Any] | None = None
        if shape.construct_target and not repeat:
            # A construct cast places the object; the optional first strike is
            # the ordinary attack branch below (a repeat never re-places it).
            construct_outcome = construct_plan(
                self, combat, actor, effect, intent,
                spell_ref=spell_ref, slot_level=slot_level, plan=metamagic_plan,
                round_now=int(combat.get("round", 0) or 0),
                minute_now=int(self._logical_minutes(instance)),
            )
            construct_record = dict(construct_outcome["record"])
            events.extend(construct_cast_events(
                self, instance, combat, actor=actor, effect=effect,
                payload=intent, spell_ref=spell_ref, slot_level=slot_level,
                plan=metamagic_plan, outcome=construct_outcome))
        elif shape.construct_target and construct is not None:
            construct_record = dict(construct)
        if shape.zone is ZoneKind.SETTLED:
            events.extend(cast_area_events(
                self, instance, combat, intent, effect, actor_id, spell, rng,
                target_ids=target_ids, spell_ref=spell_ref, slot_level=slot_level,
                plan=metamagic_plan, caster=actor if cast_fixed else None,
                anchor_actor_id=origin.space_id,
            ))
            # 区域分支提前 return：Overchannel 的记账必须自己带上。
            if overchannel:
                events.extend(spell_overchannel.cost_events(
                    self, instance, combat, actor, actor_id, spell_ref,
                    slot_level, rng,
                ))
            return events
        if shape.zone is ZoneKind.OBSCURING:
            # 区域法术没有目标结算：落一个区域事实就结束。区域从"目标所在的
            # 那一点"展开并在施放瞬间定死，之后不随生物移动。
            events.append(self._obscuring_zone_event(
                instance, combat, intent, effect, actor_id, spell_ref, slot_level,
                target_ids, spell, metamagic_plan, anchor_actor_id=origin.space_id,
            ))
            return events
        # Lucky's advantage face declares one extra source for the first
        # spell attack roll of this cast; validation proves the pool.
        spend_luck = bool(intent.get("spend_luck")) and shape.resolution is Resolution.ATTACK
        if spend_luck:
            events.append({
                "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
                "resource_id": "lucky_points",
            })
        defeated_targets: set[str] = set()
        rule_damage_events: list[dict[str, Any]] = []
        # 多道射线/多目标按目标累计本次伤害：每束都用施法前的 HP 判断会漏掉
        # 几束合计才击倒的目标，全部敌人倒下时战斗也不会结束。
        dealt: dict[str, int] = {}
        # 真正恢复了 HP 的目标（被 ``cannot_regain_hp`` 拦住的不算）：法术
        # 治疗的两个 rider 都以"实际恢复"为前提，所以这份名单由结算过程
        # 自己记，而不是事后从事件猜。
        healed_targets: list[str] = []
        # 同一次施法的多道射线共用一个事件批次：已消耗条件只在局部隐藏，
        # 事件仍在批次末尾统一移除，状态写入时机不变。
        consumed_conditions: set[tuple[str, str]] = set()
        hit_declarations = held_hit_declarations(intent)
        # 一次施放只归一一次：三个伤害分支与末尾的条件/推挤读同一份 item 列表。
        _, effect_items = normalize_spell_effect(effect)
        # A construct's strike is measured from where the construct stands,
        # not from the caster (validation checks its reach from the same spot).
        strike_combat = combat
        strike_space = origin.space
        strike_space_id = origin.space_id
        if construct_record is not None:
            strike_combat = strike_geometry_combat(combat, actor_id, construct_record)
            strike_space = None
            strike_space_id = actor_id
        for ray_index, target_id in enumerate(target_ids):
            target = self._actor_view(instance, combat, target_id)
            mode = str(effect["mode"])
            succeeded = False
            # 光环免疫拦截要把来源写回本次豁免事件；非 saving_throw 路径为 None。
            save_check_index: int | None = None
            # 前两格按分辨率分派；后面那些 `elif mode == ...` 是按载荷族分派。
            if shape.resolution is Resolution.ATTACK or shape.construct_target:
                from .check_modes import attack_mode, spell_attack_is_ranged

                visible_actor = _without_consumed_conditions(actor, consumed_conditions)
                visible_target = _without_consumed_conditions(target, consumed_conditions)
                extras: list[dict[str, Any]] = []
                if spend_luck and ray_index == 0:
                    extras.append({"code": "lucky", "mode": "advantage"})
                if (
                    "innate_sorcery" in (visible_actor.get("conditions") or {})
                    and self.is_sorcerer_spell(spell)
                ):
                    # 原文限定"术士法术"：法师法术即使由同一个多职业角色施放，
                    # 也不吃这条优势。
                    extras.append({"code": "innate_sorcery", "mode": "advantage"})
                extra_sources = tuple(extras)
                check_mode = attack_mode(
                    self, instance, visible_actor, visible_target, False,
                    extra_sources=extra_sources, combat=strike_combat,
                    ranged=spell_attack_is_ranged(effect),
                    space=strike_space, observer=origin.observer,
                    ability=str(visible_actor.get("spell_ability") or ""),
                )
                defer_ctx = defer_context_of(rng)
                defer_seq = None
                defer_positions: list[int | None] = []
                if defer_ctx is not None and defer_ctx.pending_decision is None:
                    defer_seq = defer_ctx.next_seq()
                    defer_positions.append(mark_rng(rng))
                rolls = [int(rng.randint(1, 20))]
                if check_mode["mode"]:
                    if defer_seq is not None:
                        defer_positions.append(mark_rng(rng))
                    rolls.append(int(rng.randint(1, 20)))
                roll = max(rolls) if check_mode["mode"] == "advantage" else min(rolls)
                bonus = int(actor["spell_attack_bonus"])
                check_bonus_rolls = condition_check_bonus_rolls(
                    self.catalog.conditions,
                    self._effective_conditions(instance, combat, visible_actor),
                    "attack", rng,
                )
                # 加值骰逐掷骰各一枚：多道射线逐 beam 各掷一次。
                check_bonus = sum(row["roll"] for row in check_bonus_rolls)
                check_penalty, penalty_fields = condition_check_penalty_fields(
                    self.catalog.conditions,
                    self._effective_conditions(instance, combat, visible_actor),
                    "attack", rng,
                )
                # 破甲一击的 +5 说的是"另一次攻击掷骰"，不区分武器还是法术：
                # 只给武器路径加会让友军的 Fire Bolt 白打，而条件挂到自然过期。
                sundering_bonus, sundering_condition = self._sundering_bonus(
                    visible_target, actor_id,
                )
                # 法术攻击同样对着被掩蔽的 AC：掩蔽是目标的位置事实，不是武器攻击的特例。
                cover = self._cover_record(
                    instance, strike_combat, target, observer_id=strike_space_id,
                )
                ignored_ref = worn_ignored_cover_source(
                    visible_actor.get("worn"), "spell_attack:half",
                )
                cover_ignored = bool(ignored_ref) and str(cover["level"]) == "half"
                cover_ac = 0 if cover_ignored else int(cover["armor_class_bonus"])
                total = roll + bonus + check_bonus + sundering_bonus - check_penalty
                total, revive_penalty = penalized_total(actor, total)
                target_ac = effective_armor_class(
                    target, self.catalog.conditions,
                ) + cover_ac
                succeeded = roll != 1 and (roll == 20 or total >= target_ac)
                if defer_seq is not None and len(defer_positions) == len(rolls):
                    self._deferred_after_check(
                        instance, rng, actor_id,
                        {
                            "type": "check.resolved", "kind": "spell_attack",
                            "actor_id": actor_id, "target_id": target_id,
                            "rolls": list(rolls), "natural": roll,
                            "advantage_mode": check_mode["mode"],
                            "advantage_sources": check_mode["sources"],
                            "modifier": bonus, "check_bonus": check_bonus,
                            "check_bonus_rolls": check_bonus_rolls,
                            "total": total, "target": target_ac,
                            **({"revive_penalty": revive_penalty} if revive_penalty else {}),
                            "success": succeeded, "critical": roll == 20,
                        },
                        "spell_attack", defer_positions, defer_seq,
                        roll_id=self._roll_id(events, "spell_attack", actor_id),
                        target_id=target_id, stamp_event=False,
                    )
                seeking: dict[str, Any] | None = None
                if (
                    not succeeded
                    and not seeking_spent
                    and metamagic_plan is not None
                    and metamagic_plan.has("seeking_spell")
                ):
                    seeking_spent = True
                    # Seeking Spell：未命中时重掷 d20 并**必须采用新结果**。
                    # 只重掷那一颗，加值与掩蔽都不重来。
                    first = roll
                    roll = int(rng.randint(1, 20))
                    total = roll + bonus + check_bonus + sundering_bonus - check_penalty
                    total, revive_penalty = penalized_total(actor, total)
                    succeeded = roll != 1 and (roll == 20 or total >= target_ac)
                    seeking = {"before": first, "after": roll}
                critical = roll == 20
                if (
                    succeeded and not critical
                    and condition_flags(self.catalog.conditions, target["conditions"])["crit_on_hit_within_5"]
                    and self._distance(strike_combat, strike_space_id, target_id) <= 5
                ):
                    # 法术攻击也是攻击检定：5 尺内命中麻痹/昏迷目标自动重击。
                    critical = True
                if sundering_bonus and sundering_condition:
                    # 消费时机与武器路径一致：+5 已经加进这一掷，命中与否都算用过。
                    events.append({
                        "type": "condition.removed", "target_id": target_id,
                        "condition": sundering_condition,
                        "reason": "sundering_consumed",
                    })
                    consumed_conditions.add((target_id, sundering_condition))
                spell_check_event = {
                    "type": "check.resolved", "kind": "spell_attack", "actor_id": actor_id,
                    **({"seeking": seeking} if seeking else {}),
                    "target_id": target_id, "rolls": rolls, "natural": roll,
                    "advantage_mode": check_mode["mode"], "advantage_sources": check_mode["sources"],
                    "modifier": bonus,
                    "check_bonus": check_bonus, "check_bonus_rolls": check_bonus_rolls,
                    "total": total,
                    **({"sundering_bonus": sundering_bonus} if sundering_bonus else {}),
                    **({"revive_penalty": revive_penalty} if revive_penalty else {}),
                    **penalty_fields,
                    "target": target_ac, "success": succeeded, "critical": critical,
                    **(
                        {
                            "cover_bonus": int(cover["armor_class_bonus"]),
                            "cover_sources": cover["sources"],
                        }
                        if cover_ac else {}
                    ),
                    **(
                        {"cover_ignored": "half", "cover_ignored_by": ignored_ref}
                        if cover_ignored else {}
                    ),
                }
                if defer_seq is not None:
                    self._deferred_stamp_check(rng, defer_seq, spell_check_event)
                events.append(spell_check_event)
                if succeeded:
                    # S0-EFFECT1 P4b：与命中触发法术共用同一个"效果项 → 伤害节点"。
                    damage_node = damage_node_for(
                        damage_item(effect_items, spell_ref),
                        upcast_damage=effect.get("upcast_damage"),
                        spell=spell, slot_level=slot_level, actor=actor,
                        critical=critical,
                        cantrip_damage_scaling=bool(
                            effect.get("cantrip_damage_scaling", True)
                        ),
                    )
                    # Potent Spellcasting 是加值不是骰：先翻倍骰数再追加，
                    # 否则重击会把这个固定加值也一起翻倍。
                    if effect.get("add_spell_ability"):
                        damage_node = heal_ability_modifier_node(damage_node, actor)
                    damage_node = self._add_cantrip_damage_bonus(
                        actor, spell, spell_ref, damage_node,
                    )
                    damage_node = self._maybe_overchannel(intent, damage_node)
                    damage, rolls, empowered, damage_penalty = self._spell_damage_roll(
                        instance, combat, actor, damage_node, metamagic_plan, rng,
                        allow_metamagic=not empowered_spent,
                    )
                    empowered_spent = empowered_spent or bool(empowered)
                    if empowered:
                        events.append({
                            "type": "dnd2024.metamagic.rerolled",
                            "actor_id": actor_id, **empowered,
                        })
                    damage_type = str(
                        intent.get("damage_type") or effect.get("damage_type") or ""
                    )
                    damage, resistance = self._resist_damage(target, damage, damage_type)
                    damage_event = {
                        "type": "resource.changed", "resource": "hp", "target_id": target_id,
                        "delta": -damage, "amount": damage,
                        "damage_type": damage_type,
                        "critical": critical, "rolls": rolls,
                        "source_actor_id": actor_id,
                        **({"damage_roll_penalty": damage_penalty} if damage_penalty else {}),
                    }
                    if overchannel:
                        damage_event["overchannel"] = True
                    if resistance:
                        damage_event["resisted"] = True
                        damage_event["resistance"] = resistance
                    relentless = self._relentless_rage_marker(instance, target)
                    if relentless:
                        damage_event["relentless"] = relentless
                    events.append(damage_event)
                    rule_damage_events.append(damage_event)
                    if effect.get("heal_self_fraction"):
                        # 自愈由**本次命中的实际伤害**派生：暴击翻倍与抗性都在
                        # 上面结算完了，这里只取它们的结果；Hunter's Mark 的
                        # 额外伤害不算，原文说的是这条法术造成的伤害。
                        events.extend(self_heal_events(
                            actor, actor_id, damage, effect["heal_self_fraction"], spell_ref,
                        ))
                    # Repelling Blast：每次命中推一次，距离由玩家声明（校验
                    # 已确认 0-10、绑定这把戏法）。多道射线各自命中就各自推——
                    # 规则说的是"每次命中该戏法"；目标过大则这一次不推。
                    push_feature, push_ft = invocation_effects.repelling_push_ft(
                        self.features, self._feature_character(actor),
                        spell_ref, intent.get("spell_push_ft"),
                        str(target.get("size") or ""),
                    )
                    if push_ft:
                        direction = (
                            1 if self._position(combat, target_id)
                            >= self._position(combat, origin.space_id) else -1
                        )
                        pushed = {
                            "type": "dnd2024.position.changed", "actor_id": target_id,
                            "feet": push_ft, "away_from": origin.space_id,
                            "distance": direction * push_ft, "forced": True,
                            "source_rider": push_feature,
                        }
                        events.append(pushed)
                        # 被推开的人进圈要结算：强制移动与走过来是同一件事。
                        events.extend(move_entry_events(
                            self, instance, combat, pushed, rng=rng,
                        ))
                    # Hunter's Mark 认的是"任意攻击检定命中"，法术攻击也在内：
                    # 独立实例、独立抗性，但只算一次专注豁免。
                    mark_row = self._mark_rider_row(actor, target_id)
                    mark_event, mark_damage = (
                        self._rider_damage_event(
                            mark_row, target, critical, rng,
                            penalty_terms=damage_penalty_terms(damage_penalty),
                        )
                        if mark_row is not None else (None, 0)
                    )
                    if mark_event is not None:
                        events.append(mark_event)
                        rule_damage_events.append(mark_event)
                    events.extend(self._concentration_events(
                        instance, combat, target, damage + mark_damage, rng,
                    ))
                    dealt[target_id] = dealt.get(target_id, 0) + damage + mark_damage
                    total_dealt = dealt[target_id]
                    if (
                        target["kind"] == "enemy"
                        and target["hp"] - total_dealt <= 0
                        and target_id not in defeated_targets
                    ):
                        # 只有首次跨过 0 HP 的那一束触发；同批次后续射线照旧
                        # 产生伤害事件，但不再授予第二次临时 HP。
                        defeated_targets.add(target_id)
                        events.extend(self._enemy_zero_hp_feature_events(
                            instance, combat, actor_id, target, total_dealt,
                        ))
                    # A cast declares these effects for its first successful
                    # attack roll. A miss does not spend them; later rays do
                    # not get a fresh use from the unchanged actor snapshot.
                    if hit_declarations:
                        events.extend(committed_hit_events(
                            self, instance, combat, actor, target, hit_declarations, rng,
                        ))
                        hit_declarations = {}
                else:
                    # 未命中的攻击法术仍可能溅到一半（Acid Arrow 的"初始伤害的
                    # 一半，仅此而已"）。只有初始段：延迟 tick 在命中路径上才盖，
                    # 所以未命中不留任何状态。
                    miss = self._spell_miss_half_event(
                        instance, combat,
                        effect, spell, actor, target, slot_level, rng,
                        damage_type=str(intent.get("damage_type") or ""),
                    )
                    if miss is not None:
                        # 半伤仍是"受到伤害"：专注豁免、Relentless Rage
                        # 与击倒判定都必须走和其它落点相同的路径，否则
                        # Acid Arrow 溅射杀死最后一个敌人时战斗不会结束。
                        relentless = self._relentless_rage_marker(instance, target)
                        if relentless:
                            miss["relentless"] = relentless
                        events.append(miss)
                        rule_damage_events.append(miss)
                        miss_damage = int(miss.get("amount", 0) or 0)
                        events.extend(self._concentration_events(
                            instance, combat, target, miss_damage, rng,
                        ))
                        dealt[target_id] = dealt.get(target_id, 0) + miss_damage
                        total_dealt = dealt[target_id]
                        if (
                            target["kind"] == "enemy"
                            and target["hp"] - total_dealt <= 0
                            and target_id not in defeated_targets
                        ):
                            defeated_targets.add(target_id)
                            events.extend(self._enemy_zero_hp_feature_events(
                                instance, combat, actor_id, target, total_dealt,
                            ))
                consumed_events = self._consume_attack_conditions(
                    actor_id, target_id, visible_actor, visible_target,
                )
                consumed_conditions.update(
                    (str(event["target_id"]), str(event["condition"]))
                    for event in consumed_events
                )
                events.extend(consumed_events)
            elif shape.resolution is Resolution.SAVE:
                save_ability = str(effect["save"])
                spell_dc = self._spell_save_dc(actor, spell)
                base_dc = int(actor.get("spell_save_dc", 0) or 0)
                careful_targets = (
                    metamagic_plan.parameter("careful_spell")
                    if metamagic_plan and metamagic_plan.has("careful_spell") else ()
                )
                heightened = (
                    metamagic_plan.parameter("heightened_spell")
                    if metamagic_plan and metamagic_plan.has("heightened_spell") else ""
                )
                forced = ""
                careful_here = bool(careful_targets and target_id in careful_targets)
                if careful_here:
                    forced = "success"
                elif heightened and str(heightened) == target_id:
                    forced = "disadvantage"
                elif shape.form_target and target.get("side") == actor.get("side"):
                    forced = "failure"  # 同阵营按“自愿”近似（S4）
                check_event = self._saving_throw_check(
                    instance, combat, target, target_id, save_ability,
                    spell_dc, actor_id, events, rng,
                    # Magic Resistance 只对抗法术的豁免：这一处是唯一由法术
                    # 产出的豁免，其余的（呼吸、rider）不享受它。
                    against_spell=True,
                    forced_outcome=forced,
                    # 豁免目的是"避免这次施放会落下的状态"：由权威效果项推出。
                    purpose=declared_condition_codes(effect_items),
                )
                if spell_dc != base_dc:
                    # Innate Sorcery 的 +1 要能在日志里对账：`target` 是实际 DC，
                    # `dc_base` 是基础值。只把和写进 target 会让"为什么这次是 16
                    # 不是 15"无据可查。
                    check_event["dc_base"] = base_dc
                    check_event["innate_sorcery"] = True
                if not check_event.get("auto_failed"):
                    # 掩蔽只帮敏捷豁免，Indomitable Might 用力量值替换总值；
                    # 两者都只改总数，掷骰面与 check_bonus 保持原样。自动失败
                    # 的豁免没有掷骰，两者都不该凭空给它一个总数。
                    cover = self._cover_save_bonus(
                        instance, combat, target, save_ability,
                        # 效应自己声明"水平掩体与我无关"时不读等级。
                        axis=cover_axis(effect), observer_id=origin.space_id,
                    )
                    total = int(check_event["total"]) + int(cover["bonus"])
                    total, replacement = self._strength_total_replacement(
                        target, save_ability, total,
                    )
                    if int(cover["bonus"]):
                        check_event["cover_bonus"] = int(cover["bonus"])
                        check_event["cover_sources"] = cover["sources"]
                    check_event["cover_level"] = str(cover.get("level") or "none")
                    check_event["cover_interaction"] = cover_axis(effect)[0]
                    check_event.update(replacement)
                    check_event["total"] = total
                    check_event["success"] = total >= spell_dc
                    if check_event.get("legendary_resistance") is not None:
                        # 传奇抗性已改写为成功，后续复算不得覆盖回失败。
                        check_event["success"] = True
                succeeded = check_event["success"]
                save_check_index = len(events)
                events.append(check_event)
                # 无论成功、失败还是自动失败，这次豁免都算"用掉了"那份
                # "下一次豁免有劣势"：消费点就是豁免本身，不是回合边界。
                events.extend(self._consume_save_markers(target_id, target))
                if effect.get("damage"):
                    # 同一构造器：豁免分支也不自己读 payload。
                    damage_node = damage_node_for(
                        damage_item(effect_items, spell_ref),
                        upcast_damage=effect.get("upcast_damage"),
                        spell=spell, slot_level=slot_level, actor=actor,
                    )
                    # 加值先并入骰式，再走豁免减半与抗性：三者都只作用于
                    # 同一个总数，顺序不能倒。
                    damage_node = self._add_cantrip_damage_bonus(
                        actor, spell, spell_ref, damage_node,
                    )
                    damage_node = self._maybe_overchannel(intent, damage_node)
                    damage, rolls, empowered, damage_penalty = self._spell_damage_roll(
                        instance, combat, actor, damage_node, metamagic_plan, rng,
                        allow_metamagic=not empowered_spent,
                    )
                    empowered_spent = empowered_spent or bool(empowered)
                    if empowered:
                        events.append({
                            "type": "dnd2024.metamagic.rerolled",
                            "actor_id": actor_id, **empowered,
                        })
                    half_on_success = bool(effect.get("half_on_success"))
                    if half_on_success and self._evasion_applies(target, save_ability):
                        # Evasion 改写的是"这条允许敏捷豁免半伤"的效果分支，不是
                        # 所有敏捷豁免：成功 0、失败 floor(amount/2)，之后抗性
                        # 仍只应用一次（顺序固定，不能重复减半）。
                        damage = 0 if succeeded else damage // 2
                    elif succeeded and careful_here:
                        # Careful Spell：自动成功的那个生物"若成功本应半伤则
                        # 不受伤"，所以这里是 0 而不是减半。
                        damage = 0
                    elif succeeded:
                        damage = damage // 2 if half_on_success else 0
                    damage_type = str(effect.get("damage_type") or "force")
                    # 抗性在豁免减半之后结算（RAW 顺序：先修正，后抗性）。
                    damage, resistance = self._resist_damage(target, damage, damage_type)
                    if damage:
                        damage_event = {
                            "type": "resource.changed", "resource": "hp",
                            "target_id": target_id, "delta": -damage, "amount": damage,
                            "damage_type": damage_type,
                            "critical": False, "rolls": rolls,
                            "source_actor_id": actor_id,
                            **({"damage_roll_penalty": damage_penalty} if damage_penalty else {}),
                        }
                        if overchannel:
                            damage_event["overchannel"] = True
                        if resistance:
                            damage_event["resisted"] = True
                            damage_event["resistance"] = resistance
                        relentless = self._relentless_rage_marker(instance, target)
                        if relentless:
                            damage_event["relentless"] = relentless
                        events.append(damage_event)
                        rule_damage_events.append(damage_event)
                        events.extend(self._concentration_events(instance, combat, target, damage, rng))
                        dealt[target_id] = dealt.get(target_id, 0) + damage
                        total_dealt = dealt[target_id]
                        if (
                            target["kind"] == "enemy"
                            and target["hp"] - total_dealt <= 0
                            and target_id not in defeated_targets
                        ):
                            defeated_targets.add(target_id)
                            events.extend(self._enemy_zero_hp_feature_events(
                                instance, combat, actor_id, target, total_dealt,
                            ))
                events.extend(form_cast_events(self, instance, combat, actor_id, target_id, intent, effect, spell, slot_level, metamagic_plan) if shape.form_target and not succeeded else [])
            elif shape.summon_target:
                events.extend(cast_summon_events(
                    self, instance, combat, actor=actor, actor_id=actor_id,
                    effect=effect, payload=intent, spell_ref=spell_ref,
                    slot_level=slot_level, rng=rng,
                    range_ft=int(effect.get("range") or 0),
                    origin_space_id=origin.space_id,
                ))
                succeeded = True
            elif mode == "automatic_damage":
                damage_node = damage_node_for(
                    damage_item(effect_items, spell_ref),
                    upcast_damage=effect.get("upcast_damage"),
                    spell=spell, slot_level=slot_level, actor=actor,
                )
                damage_node = self._add_cantrip_damage_bonus(
                        actor, spell, spell_ref, damage_node,
                    )
                damage_node = self._maybe_overchannel(intent, damage_node)
                damage, rolls, empowered, damage_penalty = self._spell_damage_roll(
                    instance, combat, actor, damage_node, metamagic_plan, rng,
                    allow_metamagic=not empowered_spent,
                )
                empowered_spent = empowered_spent or bool(empowered)
                if empowered:
                    events.append({
                        "type": "dnd2024.metamagic.rerolled",
                        "actor_id": actor_id, **empowered,
                    })
                damage_type = str(effect.get("damage_type") or "force")
                damage, resistance = self._resist_damage(target, damage, damage_type)
                damage_event = {
                    "type": "resource.changed", "resource": "hp", "target_id": target_id,
                    "delta": -damage, "amount": damage,
                    "damage_type": damage_type,
                    "critical": False, "rolls": rolls,
                    "source_actor_id": actor_id,
                    **({"damage_roll_penalty": damage_penalty} if damage_penalty else {}),
                }
                if overchannel:
                    damage_event["overchannel"] = True
                if resistance:
                    damage_event["resisted"] = True
                    damage_event["resistance"] = resistance
                relentless = self._relentless_rage_marker(instance, target)
                if relentless:
                    damage_event["relentless"] = relentless
                events.append(damage_event)
                rule_damage_events.append(damage_event)
                events.extend(self._concentration_events(instance, combat, target, damage, rng))
                dealt[target_id] = dealt.get(target_id, 0) + damage
                total_dealt = dealt[target_id]
                if (
                    target["kind"] == "enemy"
                    and target["hp"] - total_dealt <= 0
                    and target_id not in defeated_targets
                ):
                    defeated_targets.add(target_id)
                    events.extend(self._enemy_zero_hp_feature_events(
                        instance, combat, actor_id, target, total_dealt,
                    ))
                succeeded = True
            elif mode == "healing":
                healing_events, restored = healing_spell_events(
                    self, instance=instance, combat=combat, actor=actor,
                    actor_id=actor_id, target_id=target_id, target=target,
                    effect=effect, effect_items=effect_items, spell=spell,
                    slot_level=slot_level, rng=rng,
                    intent_id=str(intent.get("intent_id") or ""),
                )
                events.extend(healing_events)
                if restored:
                    healed_targets.append(target_id)
                    events.extend(self._healing_rider_events(
                        actor, target_id, target, slot_level, spell, actor_id,
                    ))
                succeeded = True
            elif mode == "temp_hp":
                # 升环是固定加值，不走 spell_formula_node 的同面骰 upcast 参数。
                node = spell_formula_node(str(effect["temp_hp"]), None, spell, slot_level, actor)
                levels = slot_level - int(spell["level"])
                flat = int(effect.get("upcast_flat", 0) or 0)
                if flat and levels > 0:
                    node = {"op": "add", "args": [node, {"op": "constant", "value": flat * levels}]}
                # Fiendish Vigor：经它自己的免槽施放时骰面取最大（False Life
                # 固定 12）。是否走的是那个槽由角色卡上的免槽行回答，不看
                # "这次施法是不是免费的"——两种都免费时不能混为一谈。
                paid = (
                    free_cast_resource(actor, spell_ref, int(spell["level"]))
                    if int(slot_level or 0) == 0 else None
                )
                maximized = invocation_effects.temp_hp_maximized(
                    self.features, self._feature_character(actor),
                    list(actor.get("free_cast_slots") or []), slot_level,
                    spell_ref, str((paid or {}).get("free_slot_id") or ""),
                )
                if maximized:
                    node = maximize_dice_nodes(node)
                amount, rolls = roll_damage_node(node, rng)
                events.append({
                    "type": "resource.changed", "resource": "temp_hp", "target_id": target_id,
                    "delta": amount, "amount": amount, "rolls": rolls,
                    **({"maximized": True} if maximized else {}),
                })
                succeeded = True
            elif mode == "teleport":
                # 传送不是移动：事件无 movement_cost，不扣经济、不触发借机攻击。
                events.extend(cast_teleport_events(
                    self, instance, combat, actor=actor, actor_id=actor_id,
                    target_id=target_id, effect=effect, payload=intent,
                    range_ft=int(effect["range"]), origin_space_id=origin.space_id,
                    roll_damage=lambda formula: roll_damage_node(
                        spell_formula_node(formula, None, spell, slot_level, actor),
                        rng,
                    ),
                    rng=rng,
                ))
            elif mode == "dispel":
                # 逐 condition 判定：≤ 施放环阶自动终止；更高环阶走一次施法属性检定。
                # 专注来源整道终止（reducer 级联移除全部目标），非专注来源只移除本目标。
                dispelled_owners: set[str] = set()
                for condition_id, meta in list(target["conditions"].items()):
                    if not isinstance(meta, dict) or not meta.get("source_spell_ref"):
                        continue
                    source_level = int(meta.get("source_spell_level", 0) or 0)
                    if source_level > slot_level:
                        modifier = ability_modifier(actor["abilities"][actor["spell_ability"]])
                        item_bonus = worn_ability_check_bonus(actor)
                        roll = int(rng.randint(1, 20))
                        penalty, penalty_fields = condition_check_penalty_fields(
                            self.catalog.conditions,
                            self._effective_conditions(instance, combat, actor),
                            "ability_check", rng,
                        )
                        total = roll + modifier + item_bonus - penalty
                        total, revive_penalty = penalized_total(actor, total)
                        success = total >= 10 + source_level
                        event = {
                            "type": "check.resolved", "kind": "ability_check",
                            "actor_id": actor_id, "target_id": target_id,
                            "ability": actor["spell_ability"], "rolls": [roll],
                            "natural": roll, "modifier": modifier,
                            "check_bonus": 0, "check_bonus_rolls": [],
                            "total": total,
                            "target": 10 + source_level,
                            "success": success, "condition": condition_id,
                            **({"revive_penalty": revive_penalty} if revive_penalty else {}),
                            **penalty_fields,
                        }
                        if item_bonus:
                            event["ability_check_bonus"] = item_bonus
                        events.append(event)
                        if not success:
                            continue
                    owner = str(meta.get("concentration_owner") or "")
                    if not owner:
                        events.append({
                            "type": "condition.removed", "target_id": target_id,
                            "condition": condition_id, "reason": "dispelled",
                        })
                    elif owner not in dispelled_owners:
                        events.append({
                            "type": "dnd2024.concentration.ended", "actor_id": owner,
                            "reason": "dispelled",
                        })
                        dispelled_owners.add(owner)
            elif remove_condition_choices_of(effect):
                events.append(condition_removal_event(target_id, intent))
                succeeded = True
            elif mode == "stabilize":
                # Spare the Dying 的落点与稳定动作同一支形状（见 `revive.py`）。
                events.extend(stabilize_spell_events(instance, target_id, actor_id, rng))
                succeeded = True
            elif mode == "revive":
                events.extend(revive_spell_events(target_id))
                succeeded = True
            elif mode in {"buff", "debuff"}:
                # 标记类法术也走这条分支：它们不造成伤害、不施加条件，只把
                # "谁是我的目标"写进施法者的专注实例（已在上方落地）。
                succeeded = True
                if effect.get("cast_dash"):
                    # S0-SP10：原文第一句是"You take the Dash action"。施法本身
                    # 花了附赠动作，所以这一次必须白给——否则规则被吃掉一半。
                    # 速度取施放**当刻**的 `effective_speed`。注意此刻新状态还没
                    # 落进 `conditions`（`condition.applied` 在这之后才发），所以
                    # 量到的是施放**之前**那份：Expeditious Retreat 自己不改速度，
                    # 两者相等；哪天有一条状态同时给速度和 Dash，就得先落地再量。
                    events.append({
                        "type": "dnd2024.movement.granted", "actor_id": target_id,
                        "amount": effective_speed(
                            self.catalog.conditions, target.get("conditions") or {},
                            int(target.get("speed", 0) or 0),
                            zone_halved=zone_speed_halved(combat, target_id),
                            worn=target.get("worn"),
                        ),
                    })
            # S0-SP2：`condition` 可以是字符串，也可以是 {choices, picked} 对象
            # ——二选一的法术（Blindness/Deafness）只能这样表达。
            declared = effect.get("condition")
            if isinstance(declared, dict):
                candidates = [str(c) for c in declared.get("choices") or []]
                index = int(declared.get("picked", 0) or 0)
                condition = candidates[index] if 0 <= index < len(candidates) else ""
            else:
                condition = str(declared or "")
            # S0-SP3：成功豁免后仍有后果的法术（`ray_of_enfeeblement` 的"下次
            # 攻击劣势"）。成功分支的条件与失败分支不是同一个，时长也不同。
            success_condition = effect.get("condition_on_success")
            success_applies = (
                shape.resolution is Resolution.SAVE
                and succeeded and isinstance(success_condition, dict)
            )
            applied_success = success_condition if isinstance(success_condition, dict) else {}
            if success_applies:
                condition = str(applied_success.get("condition") or "")
            success_duration = str(applied_success.get("duration") or "") if success_applies else ""
            applied_duration = success_duration or self._duration_for(
                effect, spell, slot_level, metamagic_plan,
            ).as_condition_text()
            condition_applies = (
                # 这一行必须点名 mode：`Automatic` 那一格装的是十一个 mode
                # （`automatic_damage` 与 `healing`、`buff`、`triggered_damage`
                # 同格），resolution 分不出"命中即挂条件"与"治疗不挂条件"。
                # 下一行能写 `Resolution.SAVE`，是因为 `save` 那一格只有
                # `saving_throw` 一个 mode。四格是收敛，不是替代。
                (mode in {"spell_attack", "automatic_damage"} and succeeded)
                or (shape.resolution is Resolution.SAVE and not succeeded)
                or success_applies
                or mode in {"buff", "debuff"}
            )
            # 这次施放的来源快照。同一目标只算一次：条件与推挤共用它，
            # 逐 item 重算会把"施放当刻的 DC 快照"变成"看起来像快照的现算值"。
            spell_source = self._spell_source(
                effect, spell, spell_ref, actor, slot_level, metamagic_plan, intent,
                duration_text=applied_duration,
            )
            # 条件免疫：命中则根本不产生 condition.applied，并把拦截来源写回
            # 本次豁免事件（没有 check event 时改用一条 message 留痕）。
            # 豁免本身仍然是失败——被免疫的是条件的落地，不是掷骰结果。
            # 两个字段名区分"站在谁的灵光里"与"我自己带着免疫"：玩家看到的
            # 拦截原因不能只有一句"没生效"。
            # ``blocked`` is a bool in the healing branch above and the immunity
            # record here; mypy keeps the first inference, so both this
            # redeclaration and the dict below carry a waiver.  Giving the two
            # branches distinct names is the real fix, and it belongs with the
            # next change to this method rather than to a move.
            blocked: dict[str, str] | None = None  # type: ignore[no-redef]
            blocked_field = ""
            if condition and condition_applies:
                blocker = self._condition_immunity_blocker(
                    instance, combat, target, condition,
                )
                if blocker is not None:
                    scope = str(blocker.get("scope") or "")
                    blocked = {  # type: ignore[assignment]
                        key: value for key, value in blocker.items() if key != "scope"
                    }
                    blocked_field = (
                        "blocked_by_aura" if scope == "aura" else "blocked_by_feature"
                    )
            if blocked:
                if save_check_index is not None:
                    events[save_check_index]["blocked_condition"] = condition
                    events[save_check_index][blocked_field] = blocked
                else:
                    # 免疫不依赖豁免：buff/debuff/自动伤害同样经过这里。这些
                    # 路径没有 check event 可挂，但被吞掉的条件必须留痕，否则
                    # 只能靠怀疑；用既有 message 类型，不新增事件类型。
                    events.append({
                        "type": "dnd2024.combat.message", "target_id": target_id,
                        "text": f"{condition} has no effect on this creature",
                        "condition": condition,
                        "blocked_condition": condition,
                        blocked_field: blocked,
                    })
            elif condition and condition_applies:
                # 条件与移除由同一个渲染器落地：法术这一侧只回答"这次施放以谁的
                # 名义、多久、凭什么抵抗"，事件怎么拼不归它管。
                rendered_from = len(events)
                if success_applies:
                    # 成功豁免分支：条件与失败分支不同，由这里单独落地。
                    item: dict[str, Any] = {"condition": {"code": condition}}
                    if success_duration:
                        item["lifetime"] = {"duration": success_duration}
                    # 成功分支有自己的寿命（如"到施法者下回合结束"），不继承失败
                    # 分支的专注与重复豁免；这是它的独立生命周期（review R09/F12）。
                    events.extend(render_effect(
                        item, target_id=target_id, source_actor_id=actor_id,
                        source=spell_source,
                        present_conditions=target.get("conditions") or (),
                    ))
                else:
                    for item in effect_items:
                        if "condition" not in item and "remove_condition" not in item:
                            continue
                        events.extend(render_effect(
                            item, target_id=target_id, source_actor_id=actor_id,
                            source=spell_source,
                            present_conditions=target.get("conditions") or (),
                        ))
                # 记账：到期时钟（SP4 的 turns_remaining）与"这次施放对**这个**目标
                # 意味着什么"（AC 地板、下回合付款的骰子、小时级到期，SP5）都在
                # 渲染之后贴——渲染器只认目录声明的通用形状。
                for rendered in events[rendered_from:]:
                    if isinstance(rendered, dict) and rendered.get("type") == "condition.applied":
                        self._stamp_persistent_effect(
                            instance, rendered,
                            self.catalog.effects.get(str(rendered["condition"])) or {},
                            target, str(rendered.get("duration") or ""), slot_level,
                            int(spell["level"]), caster=actor,
                        )
            if succeeded and int(effect.get("push", 0) or 0):
                direction = 1 if self._position(combat, target_id) >= self._position(combat, origin.space_id) else -1
                for item in effect_items:
                    if "push" not in item:
                        continue
                    events.extend(render_effect(
                        item, target_id=target_id, source_actor_id=origin.space_id,
                        source=spell_source, direction=direction,
                    ))
        rule_ctx = self._ability_rule_context(None)
        events.extend(self._ability_rule_damage_events(
            instance, combat, rule_damage_events, rng, ctx=rule_ctx, melee=False,
        ))
        # 使用计数与自伤都落在法术效果之后、胜利判定之前：计数是这次施法的
        # 一部分，自伤是"施法后立即"的代价，二者都不该被战斗结束顺序吞掉。
        if overchannel:
            events.extend(spell_overchannel.cost_events(
                self, instance, combat, actor, actor_id, spell_ref,
                slot_level, rng,
            ))
        # 提升的祝福打击落在本次施法末：临时 HP 不是"命中后的效果"，它与
        # 目标是否真的掉血无关，所以不挂在任何单个目标的结算链上。
        events.extend(self._cantrip_temp_hp_events(actor, actor_id, spell, effect, intent))
        # Blessed Healer 按"这次施法"结算一次，所以落在目标循环之外：三个
        # 目标吃到的是一次治疗后的 2+环阶，而不是三份。
        if slot_level > 0 and any(
            target_id != actor_id for target_id in healed_targets
        ):
            events.extend(self._blessed_healer_events(
                actor, actor_id, slot_level, spell,
            ))
        if any(int(e.get("hp", 0) or 0) > 0 for e in combat.get("enemies", {}).values()):
            events.extend(self._ability_victory_events(instance, combat, rule_ctx))
        return events
