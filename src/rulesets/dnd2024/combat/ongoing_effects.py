"""Persistent and turn-limited class effects, including weapon and self buffs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.engine.modules import ruleset_runtime

from ..character.builder import ability_modifier
from ..character.derivation import proficiency_bonus
from ..character.item_targets import (
    ItemTargetError,
    canonical_equipment_items,
    item_definition_id,
    resolve_item_target_in,
    split_target,
    target_for_instance,
)
from ..items.composition import resolve_item, resolve_weapon_profile
from ..features.attack_declarations import (
    PACT_OF_THE_BLADE,
    PACT_WEAPON_DAMAGE_KEY,
    SACRED_WEAPON,
    declaration_value,
)
from ..features.capability_range import capability_range_lookup
from ..features.resources import long_effect_active, resource_state
from .action_adapter import (
    formula_node_from_dice_formula,
    roll_damage_node,
    spell_ability_modifier,
    spell_formula_node,
)
from .effect_items import (
    ORDER_INTIMIDATING_PRESENCE,
    ORDER_NATURES_VEIL,
    ORDER_RAGE,
    ORDER_SACRED_WEAPON,
    ORDER_STEADY_AIM_ADVANTAGE,
    ORDER_STEADY_AIM_SLOW,
    ORDER_SUPERIOR_DEFENSE,
    EffectSource,
    render_effect,
    render_effect_items,
)
from ..timeunits import duration_turns, rounds_to_minutes
from .check_modes import extra_action_can_pay
from .pact_conjure import validate_conjure_payload
from .primitives import (
    PERSISTENT_RAGE_DURATION,
    RAGE_MAX_ROUNDS,
    SACRED_WEAPON_CONDITION,
    SACRED_WEAPON_DURATION,
    SUPERIOR_DEFENSE_CONDITION,
    SUPERIOR_DEFENSE_DURATION,
    WORLD_CLOCK_DURATIONS,
    CombatIntentError,
    actor_kind as _actor_kind,
    canonical as _canonical,
    stamp_expiry_tier,
    world_minutes,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from src.rulesets.bundle import LoadedRulesetBundle

    from ..features.resolver import Dnd2024ClassFeatureResolver

#: 已经有专属到期处理器的状态码，通用世界时钟扫描必须跳过它们。
_OWN_EXPIRY_HANDLERS = WORLD_CLOCK_DURATIONS | {SUPERIOR_DEFENSE_CONDITION}


def world_clock_expired_codes(conditions: Any, now: int) -> set[str]:
    """The world-clock states that have run out, as of ``now``.

    到期判定只写这一处：战斗的每次意图清扫（``_world_clock_expired_conditions``）
    与脱战的意图清扫（``exploration.engine``）都调它，所以"什么时候算过期"
    不会在两个引擎里各说各话。三条口径：

    * 只认 ``int`` 的 ``expires_at_minute``——``bool`` 会被读成 1 分钟；
    * ``now >= expires_at_minute`` 即到期（恰好等于到期分钟就失效）；
    * 有专属处理器的码不归这里管（``_OWN_EXPIRY_HANDLERS``）：它们各自到期，
      两处都删同一份就是重复记账。
    """

    if not isinstance(conditions, dict):
        return set()
    return {
        str(code)
        for code, meta in conditions.items()
        if (
            isinstance(meta, dict)
            and code not in _OWN_EXPIRY_HANDLERS
            and isinstance(meta.get("expires_at_minute"), int)
            and not isinstance(meta.get("expires_at_minute"), bool)
            and now >= meta["expires_at_minute"]
        )
    }


def _duration_minutes(duration_code: str) -> int:
    """How many world minutes a duration code covers; ``0`` when it is no length.

    The world clock is the second half of the expiry decision: ``stamp_expiry_tier``
    answers "does a turn counter own this", and this answers "how long does the
    printed text run". Both read the same code -- the one the emitted event
    carries -- so the two clocks can never disagree about a single cast.

    Derived from ``duration_turns`` rather than from the ``SpellDuration`` object:
    the code is what the event says, and upcasting / Extended Spell have already
    been folded into it by the time the text was produced. ``None`` (no length:
    ``concentration``, ``end_of_next_turn``) is "no clock", never "zero minutes".
    """

    turns = duration_turns(duration_code)
    return rounds_to_minutes(turns) if turns else 0


def stamp_persistent_effect(
    applied: dict[str, Any], entry: dict[str, Any], target: dict[str, Any],
    duration_code: str, slot_level: int, *, now_minute: int, spell_level: int,
    caster: dict[str, Any] | None = None,
) -> None:
    """Put a spell-made state's *facts* on the instance being applied.

    The catalog declares what an effect means; the instance carries what it
    means **for this target, this cast**. Four facts need resolving now
    because the reader cannot (or should not) look them up later:

    * ``armor_class_base_min`` / ``armor_class_min`` -- ``plus_dex`` depends
      on whose skin it is, and the AC path runs on every attack, so it must
      not query the catalog. The two keys are different mechanisms: the first
      replaces the base AC, the second floors the final AC;
    * ``tick`` -- the dice, the spell level and the slot level are known at
      cast time; the handler that runs at the holder's turn end should not
      have to guess which level the spell was cast at. A **temp HP** tick
      (Heroism) bakes the caster's spellcasting ability modifier for the same
      reason: ``caster`` is the one thing the turn boundary cannot look up;
    * ``expires_at_minute`` -- an hour-long buff ends on the world clock,
      not on a turn counter. Without this it has no ending at all (GAP-59);
    * ``bright_light_radius`` (S0-SP9) -- the declaration's own scale, copied
      so the event stream can say "this thing is lit" without a second clock
      to put it out. Reported, never consulted: no rule in the repo reads it.

    Two Acid Arrows on one target is the reason ``ticks`` is a list: the
    condition map is keyed by code, so a second application would otherwise
    overwrite the first one's pending damage.

    Both cast paths call this, combat's spell resolution and exploration's
    buff branch, because every reader looks at the instance alone. Stamped on
    one path and not the other, an AC floor works in the fight it was cast in
    and does nothing in the one after it was cast on the road -- which is how
    an 8-hour Mage Armor is normally used. ``now_minute`` is the caller's
    world clock; the two engines read it through different owners.
    """

    # 到期档位（`expiring` 写轮计数器）与下面的世界时钟是同一件事的两半，
    # 所以放在这里一起决定，调用点只做一次。
    stamp_expiry_tier(applied, duration_code)
    for field in ("armor_class_base_min", "armor_class_min"):
        floor = entry.get(field)
        if not isinstance(floor, dict):
            continue
        value = int(floor.get("base", 0) or 0)
        if floor.get("plus_dex"):
            abilities = target.get("abilities") or {}
            value += ability_modifier(int(abilities.get("dex", 10) or 10))
        applied[field] = value
    bonus = entry.get("armor_class_bonus")
    if isinstance(bonus, int) and not isinstance(bonus, bool):
        # S0-MV S1：平加值也烤进实例，AC 路径按实例求和、不认状态名。
        applied["armor_class_bonus"] = bonus
    tick = entry.get("tick")
    if isinstance(tick, dict):
        # 没有法术环阶就不能记录一条 tick：`spell_formula_node` 会把环阶 0
        # 当成戏法，按**受害者**的角色等级放大骰数。缺失元数据时宁可拒绝
        # 这次施放，也不让一段延迟伤害凭空变成另一种法术。
        if (
            isinstance(spell_level, bool)
            or not isinstance(spell_level, int)
            or spell_level < 0
        ):
            raise CombatIntentError(
                "a persistent spell effect needs a valid spell level"
            )
        existing = (target.get("conditions") or {}).get(str(applied["condition"]))
        pending = list(existing.get("ticks") or []) if isinstance(existing, dict) else []
        edge = str(tick.get("at") or "")
        if tick.get("temp_hp") is not None:
            # 回合边界上授予临时生命值（Heroism）：量是"施法者的施法属性调整
            # 值"，那是盖章当刻施法者的事实——读实例的那一侧手里只有受害者的
            # 视图，没有施法者可查。目录已经把值域关成 `spell_ability`。
            if str(tick.get("temp_hp") or "") != "spell_ability" or caster is None:
                raise CombatIntentError(
                    "a temp HP tick needs its caster's spellcasting ability"
                )
            row = {
                "at": edge,
                "temp_hp": spell_ability_modifier(caster),
                "source_actor_id": str(applied.get("source_actor_id") or ""),
            }
        else:
            row = {
                "at": edge,
                "damage": str(tick.get("damage") or ""),
                "damage_type": str(tick.get("damage_type") or ""),
                "upcast_damage": str(tick.get("upcast_damage") or ""),
                "slot_level": int(slot_level),
                # 法术环阶与槽位环阶分开记：升环用槽位，戏法判定只看法术本身。
                "spell_level": int(spell_level),
                "source_actor_id": str(applied.get("source_actor_id") or ""),
            }
        if tick.get("persist"):
            # S0-SP8：付完这一次之后条件还留不留。只在为真时写：`acid_arrow`
            # 的 tick 行因此仍是七个键，存档形状与行为都不变（缺键 = 付完即删）。
            row["persist"] = True
            # 一条 `persist` 行不是"一次性付款凭据"，而是**一条状态**：同名
            # 条件只有一个时长、一次豁免清空。让它按发数累积，就把"N 份伤害、
            # 1 次豁免"焊在一起——三刀下去，每回合 3d6，而豁免成功一次全清。
            # 所以同一时点上重掷只刷新（行被替换，`turns_remaining` 与槽位由
            # 新事件整条覆盖），不叠层。`acid_arrow` 的行没有 `persist`，
            # 两发酸液仍然各付各的：那才是凭据该有的样子。
            pending = [
                kept for kept in pending
                if not (
                    isinstance(kept, dict)
                    and kept.get("persist")
                    and kept.get("at") == edge
                )
            ]
        pending.append(row)
        applied["ticks"] = pending
    if (
        not applied.get("concentration_owner")
        and "turns_remaining" not in applied
    ):
        # 分钟与小时都按世界时钟到期。带回合计数器的（一分钟以内）已经
        # 由 `turns_remaining` 记账，上面那一条把它们排除，免得同一段
        # 时长有两套时钟。
        minutes = _duration_minutes(duration_code)
        if minutes:
            applied["expires_at_minute"] = now_minute + minutes
    radius = entry.get("bright_light_radius")
    if radius is not None:
        # S0-SP9：这条状态让它自己发亮。与 Sacred Weapon 同口径——**只报事实、
        # 不参与判定**：仓库里至今没有一条读光照的规则（遮蔽、视线、黑暗视觉
        # 都另算），所以写进事件让视图讲清"它在发亮"，而不是发明一套判定。
        # 贴在 `condition.applied` 上，光就随状态一起消失，不需要第二个时钟。
        applied["bright_light_radius"] = int(radius)
    hazard = entry.get("hit_extra_damage")
    if isinstance(hazard, dict):
        # S0-SP10：状态给每一次命中加的骰（Divine Favor）。骰式**原样搬进实例**：
        # 读它的地方是每一次攻击命中，那里没有 spell 可查；而这张状态不随槽位
        # 变化（Divine Favor 在 2024 与 2014 都没有 higher-level 条目），所以
        # "烤成字符串"就是照抄声明——升环公式在这里没有位置，别为一个不存在的
        # 升环留一条没人走的支路。
        applied["hit_extra_damage"] = {
            "dice": str(hazard.get("dice") or ""),
            "damage_type": str(hazard.get("damage_type") or ""),
            "attack_kinds": [str(kind) for kind in hazard.get("attack_kinds") or ()],
            # 谁给的：命中抬头的 `owner_ref` 用它，和猎手印记一样是 `spell:` 引用。
            "source_ref": str(entry.get("source_ref") or ""),
        }


def drop_world_clock_conditions(
    instance: Any, expired: dict[str, set[str]],
) -> None:
    """Remove expired states from a working copy of the live aggregate.

    Called only on the isolated ``fork_domain_state`` copy used to resolve one
    intent. Player and companion states live on the character sheet / party
    record; enemy states live in the combat slot. Nothing here emits events --
    the batch still carries one ``condition.removed`` per pair.
    """

    for actor_id, codes in expired.items():
        kind, raw_id = _actor_kind(actor_id)
        if kind == "player":
            sheet = (
                instance.players.get(raw_id) or {}
            ).get("character_sheet") or {}
            canonical = sheet.get("ruleset_character")
            if not isinstance(canonical, dict):
                canonical = sheet if sheet.get("rule_binding") else {}
            conditions = canonical.get("conditions")
        elif kind == "companion":
            state = ruleset_runtime.state(instance)
            companion = (
                ((state.get("party") or {}).get("companions") or {}).get(raw_id)
                or {}
            )
            conditions = (companion.get("ruleset_character") or {}).get(
                "conditions",
            )
        else:
            state = ruleset_runtime.state(instance)
            enemy = (
                ((state.get("combat") or {}).get("enemies") or {}).get(raw_id)
                or {}
            )
            conditions = enemy.get("conditions")
        if not isinstance(conditions, dict):
            continue
        for code in codes:
            conditions.pop(code, None)


class CombatOngoingEffectsMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        # Implemented by the shared combat authority and view mixins.
        features: Dnd2024ClassFeatureResolver
        bundle: LoadedRulesetBundle
        catalog: Any
        _ability_rule_damage_events: Any
        _logical_minutes: Callable[[Any], int]
        _feature_character: Callable[[dict[str, Any]], dict[str, Any]]
        _actor_view: Callable[[Any, dict[str, Any], str], dict[str, Any]]
        _combat_actor_ids: Callable[[Any, dict[str, Any]], list[str]]
        _distance: Callable[[dict[str, Any], str, str], int]
        _strength_total_replacement: Callable[[dict[str, Any], str, int], tuple[int, dict[str, Any]]]
        _condition_immunity_blocker: Callable[[Any, dict[str, Any], dict[str, Any], str], dict[str, str] | None]
        _condition_gain_cleanup_events: Callable[[Any, dict[str, Any], str], list[dict[str, Any]]]
        _rider_move_events: Callable[[dict[str, Any], dict[str, Any], str, dict[str, Any]], list[dict[str, Any]]]
        def _saving_throw_check(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
            actor_id: str, ability: str, dc: int, source_actor_id: str, events: list[dict[str, Any]], rng: Any,
            *, against_spell: bool = False, forced_outcome: str = "", purpose: Any = "") -> dict[str, Any]: ...
        _resist_damage: Callable[[dict[str, Any], int, str], tuple[int, str]]
        _spell_end_trigger_events: Callable[[dict[str, Any], str], list[dict[str, Any]]]
        _concentration_events: Callable[
            [Any, dict[str, Any], dict[str, Any], int, Any], list[dict[str, Any]]
        ]
        _enemy_zero_hp_feature_events: Callable[
            [Any, dict[str, Any], str, dict[str, Any], int], list[dict[str, Any]]
        ]
        _relentless_rage_marker: Callable[
            [Any, dict[str, Any]], dict[str, Any] | None
        ]
        _last_hostile_defeated: Callable[
            [dict[str, Any], dict[str, Any], int], bool
        ]

        def _damage_instance_event(
            self, dice: str, damage_type: str, target: dict[str, Any],
            critical: bool, rng: Any, *, half: bool = False,
        ) -> tuple[dict[str, Any] | None, int]: ...

    def _persistent_rage_opening_events(
        self, view: dict[str, Any], character: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Persistent Rage: refill every expended Rage use, once per Long Rest."""

        if not self.features.has_feature(character, "persistent_rage"):
            return []
        charge = resource_state(character, "persistent_rage")
        if int(charge.get("current", 0) or 0) < 1:
            return []
        rages = resource_state(character, "rages")
        maximum = int(rages.get("maximum", 0) or 0)
        actor_id = str(view["actor_id"])
        events: list[dict[str, Any]] = []
        if maximum > 0:
            events.append({
                "type": "dnd2024.class_resource.refilled", "actor_id": actor_id,
                "resource_id": "rages", "target": maximum,
            })
        events.append({
            "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
            "resource_id": "persistent_rage", "amount": 1,
        })
        return events

    def _capability_rage_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        actor_id = str(actor["actor_id"])
        events: list[dict[str, Any]] = []
        # Entering Rage ends concentration before applying its condition.
        if actor.get("concentration"):
            events.append({
                "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                "reason": "rage",
            })
        # 时长由另一条特性（Persistent Rage）改写，所以在这里选好再交出去：
        # item 表达的是"这次狂暴多久"，不是"狂暴默认多久"。
        lasted = (
            PERSISTENT_RAGE_DURATION
            if self.features.has_feature(self._feature_character(actor), "persistent_rage")
            else "rage"
        )
        events.extend(render_effect(
            {"condition": {"code": "rage"},
             "lifetime": {"duration": lasted, "rounds": RAGE_MAX_ROUNDS}},
            target_id=actor_id, source_actor_id=actor_id,
            source=EffectSource(
                order=ORDER_RAGE,
                extra=(
                    ("sustained_this_turn", False),
                    ("established", False),
                ),
            ),
        ))
        # Gaining immunity also ends conditions that are already active.
        events.extend(self._condition_gain_cleanup_events(instance, actor, "rage"))
        events.extend(self._rider_move_events(combat, actor, "rage", intent))
        return events

    def _temp_hp_grant_events(
        self, actor: dict[str, Any], feature_id: str, rng: Any,
    ) -> list[dict[str, Any]]:
        """A self-only Temporary Hit Point grant paid by an action.

        Tireless rolls its own die and adds the ability modifier.  The reducer
        already owns the one rule that matters here -- keep the higher of the
        old and the new pool, never touch Hit Points, Unconscious or stable --
        so this method produces only the roll and the amount.  A lower result
        therefore still costs the action and the charge, which is what the rule
        says: the die was rolled, not negotiated.
        """

        character = self._feature_character(actor)
        dice = str(self.features.feature_value(
            character, feature_id, "temp_hp_dice", "",
        ) or "")
        ability = str(self.features.feature_value(
            character, feature_id, "temp_hp_dice_ability", "",
        ) or "")
        minimum = int(self.features.feature_value(
            character, feature_id, "temp_hp_dice_minimum", 1,
        ) or 1)
        node = formula_node_from_dice_formula(dice)
        modifier = (
            ability_modifier(int((actor.get("abilities") or {}).get(ability, 10) or 10))
            if ability else 0
        )
        rolled, rolls = roll_damage_node(node, rng)
        amount = max(minimum, rolled + modifier)
        actor_id = str(actor["actor_id"])
        return [{
            "type": "resource.changed", "resource": "temp_hp",
            "target_id": actor_id, "source_actor_id": actor_id,
            "delta": amount, "amount": amount, "rolls": rolls,
            "feature_id": feature_id, "ability": ability,
            "ability_modifier": modifier, "rolled": rolled,
        }]

    def _steady_aim_events(self, actor: dict[str, Any]) -> list[dict[str, Any]]:
        """Steady Aim 的两条状态：优势没有 `source_actor_id`，减速有。

        两条顺序不同是历史事实（见 `ORDER_STEADY_AIM_*`），所以各渲染一次，
        而不是拼成一张表再统一排序。
        """

        actor_id = str(actor["actor_id"])
        return [
            *render_effect(
                {"condition": {"code": "next_attack_advantage"},
                 "lifetime": {"duration": "combat"}},
                target_id=actor_id, source_actor_id="",
                source=EffectSource(order=ORDER_STEADY_AIM_ADVANTAGE),
            ),
            *render_effect(
                {"condition": {"code": "steady_aim_slow"},
                 "lifetime": {"duration": "caster_turn_end"}},
                target_id=actor_id, source_actor_id=actor_id,
                source=EffectSource(order=ORDER_STEADY_AIM_SLOW),
            ),
        ]

    def _self_invisible_events(
        self, actor: dict[str, Any], feature_id: str,
    ) -> list[dict[str, Any]]:
        """Nature's Veil: Invisible until the end of the actor's next turn.

        ``caster_next_turn_end`` with two rounds is exactly that span: the
        actor's own turn end takes it to one, the next one to zero.  Nothing
        else ends it -- attacking or being attacked does not, because the SRD
        text grants a fixed span and the generic visibility rules already
        answer who can see whom.

        落什么由内容声明（`effect_items`，§7.3）；这个 handler 只回答"以谁的
        名义"。声明缺失就报错，不做默认值兜底——一条静默不生效的隐形比一条
        报错的隐形难查得多。
        """

        character = self._feature_character(actor)
        items = self.features.feature_effect_items(character, feature_id)
        if not items:
            raise CombatIntentError(
                f"{feature_id} declares no effect_items; the invisible capability needs one"
            )
        actor_id = str(actor["actor_id"])
        events: list[dict[str, Any]] = []
        for item in items:
            events.extend(render_effect(
                item,
                target_id=actor_id,
                source_actor_id=actor_id,
                source=EffectSource(
                    feature_id=feature_id, order=ORDER_NATURES_VEIL,
                ),
            ))
        return events

    def _resistance_all_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        feature_id: str,
    ) -> list[dict[str, Any]]:
        """Superior Defense: Resistance to every damage type except a named few.

        The condition carries the *exclusion* instead of an enumerated list of
        every type: a damage type added to the catalog later must be resisted by
        default, and a copied list would silently be one entry short.

        两个时钟仍由这里算：战斗轮不推进世界时钟、休息不推进轮数，哪一个先到
        就结束——那是战场事实，不是效应本体。效应本身（条件码、排除列表、
        结束条件、轮数）由内容声明。
        """

        character = self._feature_character(actor)
        items = [
            item for item in self.features.feature_effect_items(character, feature_id)
            if isinstance(item.get("condition"), dict)
        ]
        if not items:
            raise CombatIntentError(
                f"{feature_id} declares no condition effect; "
                "Superior Defense needs one"
            )
        rounds = int((items[0].get("lifetime") or {}).get("rounds") or 0)
        minutes = int(self.features.feature_value(
            character, feature_id, "duration_minutes", 1,
        ) or 1)
        now = self._logical_minutes(instance)
        actor_id = str(actor["actor_id"])
        return render_effect_items(
            items, feature_id,
            target_id=actor_id,
            source_actor_id=actor_id,
            order=ORDER_SUPERIOR_DEFENSE,
            # 轮数落成这一支的历史键名 `duration_rounds`。
            rounds_key="duration_rounds",
            extra=(
                ("duration_minutes", minutes),
                ("expires_at_minute", now + minutes),
                ("expires_at_round", int(combat.get("round", 1) or 1) + rounds),
            ),
        )

    def _stamp_persistent_effect(
        self, instance: Any, applied: dict[str, Any], entry: dict[str, Any],
        target: dict[str, Any], duration_code: str, slot_level: int,
        spell_level: int, *, caster: dict[str, Any] | None = None,
    ) -> None:
        """The combat cast's stamp: the same facts, against this world clock."""

        stamp_persistent_effect(
            applied, entry, target, duration_code, slot_level,
            now_minute=self._logical_minutes(instance),
            spell_level=spell_level,
            caster=caster,
        )

    def _superior_defense_expiry_events(
        self, instance: Any, combat: dict[str, Any], round_number: int | None = None,
    ) -> list[dict[str, Any]]:
        """End Superior Defense when either of its two limits has passed.

        A combat round is six seconds, so ten rounds are one minute on the
        battlefield; the world clock is the only thing that measures time
        outside it.  Both limits are read and whichever expired first ends the
        effect, so it never outlives its minute by hiding behind ``combat.ended``.

        ``round_number`` is supplied only when a turn just advanced.  Every
        combat intent sweeps the clock limit too, which is what removes a
        leftover buff carried out of an earlier fight without inventing a
        second expiry mechanism.  An actor whose view cannot be built any more
        is simply skipped: it left the fight, and its conditions went with it.
        """

        now = self._logical_minutes(instance)
        events: list[dict[str, Any]] = []
        for actor_id in combat.get("initiative") or []:
            identifier = str(actor_id)
            try:
                view = self._actor_view(instance, combat, identifier)
            except CombatIntentError:
                continue
            condition = (view.get("conditions") or {}).get(SUPERIOR_DEFENSE_CONDITION)
            if not isinstance(condition, dict):
                continue
            expires_round = condition.get("expires_at_round")
            expired = (
                round_number is not None
                and isinstance(expires_round, int) and not isinstance(expires_round, bool)
                and round_number > expires_round
            )
            if not expired:
                expires_at = condition.get("expires_at_minute")
                expired = (
                    isinstance(expires_at, int) and not isinstance(expires_at, bool)
                    and now >= expires_at
                )
            if not expired:
                continue
            events.append({
                "type": "condition.removed", "target_id": identifier,
                "condition": SUPERIOR_DEFENSE_CONDITION,
                "reason": "one minute passed",
            })
        return events

    def _persistent_tick_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str, rng: Any,
        *, prior_events: Sequence[dict[str, Any]] = (),
        at: str = "holder_turn_end",
    ) -> list[dict[str, Any]]:
        """Settle a spell-made state's damage at one of the holder's two edges.

        Acid Arrow is the carrier for ``holder_turn_end``: "2d4 Acid damage at
        the end of its next turn".  Searing Smite is the carrier for
        ``holder_turn_start``: "at the start of each of its turns, the target
        takes 1d6 Fire damage".  Heroism is the carrier for a *grant* at the
        same edge: "gains Temporary Hit Points equal to your spellcasting
        ability modifier at the start of each of its turns" -- its row says
        ``temp_hp`` instead of dice, and pays a temp HP grant rather than
        damage (the amount was baked at cast time).  The state was written
        when the spell landed; this is where it pays out.  Rolling happens
        **here**, not in the reducer's expiry sweep: that layer has no rng,
        and it removes conditions by silent ``pop`` (GAP-60), so a damage roll
        there would be both non-deterministic and unlogged.

        ``at`` selects the edge, and a row whose ``at`` differs is skipped --
        two rows on one condition (a start tick and an end tick) must not both
        fire at the same moment.

        Whether the condition survives is the row's ``persist``.  Acid Arrow's
        condition exists only to carry that one payment, so it is removed after
        the tick fires; Searing Smite's carries a repeated save and its own
        ten-round life, so it is kept and the save (run by the caller, after
        this) decides.  A condition with any surviving row at this edge is kept.

        ``prior_events`` is the same edge's earlier output.  A repeat save that
        already removed the condition in this very tick must not be paid as
        well -- the save that ended it is the reason there is nothing left to
        damage.
        """

        skip = {
            str(event.get("condition") or "")
            for event in prior_events
            if event.get("type") == "condition.removed"
        }
        try:
            target = self._actor_view(instance, combat, actor_id)
        except CombatIntentError:
            return []
        events: list[dict[str, Any]] = []
        # 延迟伤害也要像其它落点一样：专注豁免、Relentless Rage 标记、
        # 击倒与战斗结束都按**本次结算累计**的伤害判定。
        total_dealt = 0
        defeat_source = ""
        defeated = False
        # 谁在这次结算里真的把伤害打了出去。同一批只记一次：两条 tick 由
        # 同一个人付，答案只能是"他打了伤害"这一个事实，不能变成两条
        # `concentration.ended`。
        dealt_by: set[str] = set()
        for condition_id, meta in list((target.get("conditions") or {}).items()):
            if not isinstance(meta, dict):
                continue
            if skip and str(condition_id) in skip:
                continue
            ticks = meta.get("ticks")
            if not isinstance(ticks, list) or not ticks:
                continue
            # `paid` 与 `keep` 是两个问题：这条条件在这个时点有没有付款、
            # 付完还留不留。一个开始 tick 的条件在回合结束被读到时，一次
            # 都没进循环——那不是"付完了，可以删"，是"这个时点不属于它"。
            paid = False
            keep = False
            for row in ticks:
                if not isinstance(row, dict) or row.get("at") != at:
                    continue
                paid = True
                keep = keep or bool(row.get("persist"))
                grant = row.get("temp_hp")
                if grant is not None:
                    # 这一行是"回合边界给临时生命值"（Heroism），不是伤害：量已经
                    # 在盖章时烤成整数（施法者的施法属性调整值），这里没有骰可掷。
                    # 0 点不产生事件，但这一行照样算"已付款"——重复豁免与条件
                    # 寿命照旧由 persist / 时长决定。
                    if (
                        isinstance(grant, bool)
                        or not isinstance(grant, int)
                        or grant <= 0
                    ):
                        continue
                    events.append({
                        "type": "resource.changed", "resource": "temp_hp",
                        "target_id": actor_id,
                        "source_actor_id": str(row.get("source_actor_id") or ""),
                        "delta": grant, "amount": grant,
                    })
                    continue
                spell_level = row.get("spell_level")
                if (
                    isinstance(spell_level, bool)
                    or not isinstance(spell_level, int)
                    or spell_level < 0
                ):
                    # 旧状态或缺字段时 fail closed：不把缺失的法术环阶当成
                    # 0 环戏法，再按受害者的角色等级放大骰数。跳过这一条，
                    # 条件仍会在下面正常移除。
                    continue
                node = spell_formula_node(
                    str(row.get("damage") or ""), row.get("upcast_damage") or None,
                    {"level": spell_level}, int(row.get("slot_level", 0) or 0),
                    target,
                )
                amount, rolls = roll_damage_node(node, rng)
                damage_type = str(row.get("damage_type") or "")
                damage, resistance = self._resist_damage(
                    target, max(0, int(amount)), damage_type,
                )
                if damage <= 0:
                    continue
                event: dict[str, Any] = {
                    "type": "resource.changed", "resource": "hp",
                    "target_id": actor_id, "delta": -damage, "amount": damage,
                    "damage_type": damage_type, "critical": False, "rolls": rolls,
                    # 付款人是当初写下这条 tick 的人（`source_actor_id` 在行上）。
                    "source_actor_id": str(row.get("source_actor_id") or ""),
                }
                if resistance:
                    event["resisted"] = True
                    event["resistance"] = resistance
                relentless = self._relentless_rage_marker(instance, target)
                if relentless:
                    event["relentless"] = relentless
                events.append(event)
                events.extend(self._concentration_events(
                    instance, combat, target, damage, rng,
                ))
                # `damage_dealt` 的调用点。攻击检定与施法各自的批次里已经先
                # 触发过一次（`attack_roll` / `spell_cast`），只有回合边界上
                # 的持续伤害是"没有攻击、也没有施法"的伤害：它由几个回合前
                # 施放的效应在别人回合的边界上付出来。付款人不是当前行动者，
                # 是写下这条 tick 的人。
                dealer_id = str(row.get("source_actor_id") or "")
                if dealer_id and dealer_id not in dealt_by:
                    dealt_by.add(dealer_id)
                    events.extend(
                        self._damage_dealt_end_events(instance, combat, dealer_id),
                    )
                total_dealt += damage
                defeat_source = dealer_id
                if (
                    target.get("kind") == "enemy"
                    and int(target.get("hp", 0) or 0) - total_dealt <= 0
                    and not defeated
                ):
                    defeated = True
                    events.extend(self._enemy_zero_hp_feature_events(
                        instance, combat, defeat_source, target, total_dealt,
                    ))
            if not paid:
                continue
            if keep:
                # S0-SP8：这条状态有自己的寿命（`turns_remaining`）和延续方式
                # （回合开始的豁免）。付完款就删会把"还烧不烧"这个判决一起
                # 删掉，目标从此既不再受伤也不再有豁免。
                continue
            events.append({
                "type": "condition.removed", "target_id": actor_id,
                "condition": condition_id, "reason": "tick resolved",
            })
        if defeated and self._last_hostile_defeated(combat, target, total_dealt):
            events.append({"type": "dnd2024.combat.ended", "reason": "victory"})
        return events + self._ability_rule_damage_events(instance, combat, events, rng, melee=False)

    def _damage_dealt_end_events(
        self, instance: Any, combat: dict[str, Any], dealer_id: str,
    ) -> list[dict[str, Any]]:
        """The ``damage_dealt`` call site: this creature has just dealt damage.

        Only a persistent tick needs it: an attack roll and a spell cast already
        fire inside the batch that produces their damage, so a weapon hit or a
        cast never reaches here.  A payout on someone else's turn boundary has
        neither behind it, and it is the first point that can say who dealt it.

        The view is the dealer's *pre-resolution* one for the same reason the
        other codes read it there: a state this very payout stamped must not be
        ended by the damage of the payout that stamped it.
        """

        try:
            view = self._actor_view(instance, combat, dealer_id)
        except CombatIntentError:
            return []
        return self._spell_end_trigger_events(view, "damage_dealt")

    def _world_clock_expired_conditions(
        self, instance: Any, combat: dict[str, Any],
    ) -> dict[str, set[str]]:
        """Expired world-clock states, keyed by actor.

        One sweep answers two questions, so the two answers can never disagree:
        which ``condition.removed`` events to emit, and which conditions the
        *resolution of this intent* must no longer see. The caller stages the
        second half on its working copy; the event batch is the first half.
        """

        now = self._logical_minutes(instance)
        expired: dict[str, set[str]] = {}
        for actor_id in self._combat_actor_ids(instance, combat):
            identifier = str(actor_id)
            try:
                view = self._actor_view(instance, combat, identifier)
            except CombatIntentError:
                continue
            codes = world_clock_expired_codes(view.get("conditions"), now)
            if codes:
                expired[identifier] = codes
        return expired

    def _world_clock_expiry_events(
        self, instance: Any, combat: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """End states whose printed hours have run out.

        ``superior_defense`` keeps its own handler because it has two limits and
        one of them is counted in rounds. This one covers the plain "8 hours" /
        "1 hour" buffs: no turn counter (they are not measured in rounds), no
        maintainer (no concentration), and `combat.ended` does not clear them
        either -- so without this sweep they have no ending at all (GAP-59).

        The roster is everyone on the battlefield, not ``initiative``: a buff
        that ran out between two fights has to go in the batch that starts the
        next one. Gated on the turn order, the sweep first ran one intent later,
        and that intent -- an attack rolled against the expired floor, or the
        player recasting the buff -- was resolved with the old instance still
        in the state.
        """

        return [
            {
                "type": "condition.removed", "target_id": actor_id,
                "condition": code, "reason": "duration expired",
            }
            for actor_id, codes in self._world_clock_expired_conditions(
                instance, combat,
            ).items()
            for code in sorted(codes)
        ]

    def _quivering_palm_end_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any, rng: Any,
    ) -> list[dict[str, Any]]:
        """Quivering Palm: ending the vibrations is its own action.

        目标与到期都存在角色级 `long_effects` 里：振动可能持续好几天，跨战斗、
        跨存档。"同一位面"没有权威系统，这个入口**不判定**——不默认成功，
        也不假装知道；文档与测试都按 `guided` 记录。
        """

        character = self._feature_character(actor)
        feature_id = capability.feature_id
        effect = long_effect_active(
            character, "quivering_palm", world_minutes(instance),
        )
        if effect is None:
            raise CombatIntentError("no creature is under Quivering Palm")
        detail = effect.get("detail") or {}
        target_id = str(detail.get("target_id") or "")
        if not target_id:
            raise CombatIntentError("the vibration has no recorded target")
        save_ability = str(self.features.feature_value(
            character, feature_id, "save_ability", "con",
        ) or "con")
        dc_ability = str(self.features.feature_value(
            character, feature_id, "dc_ability", "wis",
        ) or "wis")
        dice = str(self.features.feature_value(
            character, feature_id, "damage_dice", "10d12",
        ) or "10d12")
        abilities = actor.get("abilities") or {}
        level = int((character.get("build") or {}).get("level", 1) or 1)
        dc = (
            8
            + (int(abilities.get(dc_ability, 10) or 10) - 10) // 2
            + proficiency_bonus(level)
        )
        target = self._actor_view(instance, combat, target_id)
        # 走与法术、重复豁免同一个权威函数：自动失败（麻痹/昏迷）、光环、
        # 掩护、条件加值与 roll_id 都在里面，手写一份就全丢了。
        events: list[dict[str, Any]] = []
        check = self._saving_throw_check(
            instance, combat, target, target_id,
            save_ability, dc, actor_id, events, rng,
        )
        check["feature_id"] = feature_id
        check["channel_effect"] = "quivering_palm"
        # 位面由调用方断言，不由引擎判定：没有权威系统时，把这条事实原样
        # 写进事件，让日志能看出它来自哪里。
        check["plane_asserted"] = True
        events.append(check)
        saved = bool(check["success"])
        events.append({
            "type": "dnd2024.long_effect.ended",
            "actor_id": actor_id,
            "effect_id": "quivering_palm",
            "reason": "ended",
        })
        # 抗性与免疫走与其它伤害同一个实例函数：力场抗性必须生效。
        damage_type = str(self.features.feature_value(
            character, feature_id, "damage_type", "force",
        ) or "force")
        damage, _total = self._damage_instance_event(
            dice, damage_type, target, False, rng, half=saved,
        )
        if damage is not None:
            damage["feature_id"] = feature_id
            damage["source_actor_id"] = actor_id
            damage["reason"] = "quivering_palm"
            events.append(damage)
        return events

    def _holy_nimbus_events(
        self, instance: Any, actor_id: str, actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        """Holy Nimbus: a ten-minute emanation, recorded as a long effect.

        光环的范围与伤害由特性参数声明（`aura_range_ft` + `turn_start_aura_damage`），
        这里只负责"它现在生效"这个事实。住在 long_effects 而不是条件里：
        十分钟会跨战斗。
        """

        character = self._feature_character(actor)
        feature_id = capability.feature_id
        minutes = int(self.features.feature_value(
            character, feature_id, "duration_minutes", 10,
        ) or 10)
        radius = int(self.features.feature_value(
            character, feature_id, "aura_range_ft", 30,
        ) or 30)
        return [{
            "type": "dnd2024.long_effect.applied",
            "actor_id": actor_id,
            "effect_id": feature_id,
            "effect": {
                "feature_id": feature_id,
                "expires_at": world_minutes(instance) + minutes,
                "detail": {"bright_light_radius": radius},
            },
        }]

    def _dragon_wings_events(
        self, instance: Any, actor_id: str, actor: dict[str, Any], capability: Any,
    ) -> list[dict[str, Any]]:
        """Dragon Wings: a one-hour Fly Speed as a character-level effect.

        住在 `long_effects` 而不是条件里：战斗结束会清掉按回合计时的条件，
        而这是一小时的物理事实。到期按世界时钟的绝对分钟判定。
        """

        character = self._feature_character(actor)
        feature_id = capability.feature_id
        minutes = int(self.features.feature_value(
            character, feature_id, "duration_minutes", 60,
        ) or 60)
        fly = int(self.features.feature_value(
            character, feature_id, "fly_speed_ft", 60,
        ) or 60)
        return [{
            "type": "dnd2024.long_effect.applied",
            "actor_id": actor_id,
            "effect_id": feature_id,
            "effect": {
                "feature_id": feature_id,
                "expires_at": world_minutes(instance) + minutes,
                "detail": {"fly_speed": fly},
            },
        }]

    def _validate_intimidating_presence(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any, intent: dict[str, Any],
    ) -> str:
        """Fail closed on empty, duplicate, self, unknown or all-out-of-range targets."""

        raw_targets = intent.get("target_ids")
        if not isinstance(raw_targets, list) or not raw_targets:
            return "Intimidating Presence requires at least one target"
        targets: list[str] = []
        for item in raw_targets:
            if not isinstance(item, str) or not item.strip():
                return "Intimidating Presence target_ids must be non-empty actor ids"
            targets.append(item)
        if len(set(targets)) != len(targets):
            return "Intimidating Presence cannot target the same creature twice"
        character = self._feature_character(actor)
        range_ft = capability_range_lookup(
            str(capability.id),
            lambda key, default: self.features.feature_value(
                character, capability.feature_id, key, default,
            ),
        )
        eligible = 0
        for target_id in targets:
            if target_id == actor_id:
                return "Intimidating Presence cannot target yourself"
            target = self._actor_view(instance, combat, target_id)
            if (
                int(target.get("hp", 0) or 0) > 0
                and self._distance(combat, actor_id, target_id) <= range_ft
            ):
                eligible += 1
        if eligible < 1:
            return "Intimidating Presence requires at least one living target within range"
        return ""

    def _intimidating_presence_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: Any, intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]:
        """Intimidating Presence: a 30-foot emanation, one Wisdom save each.

        DC 是 8 + 力量调整 + 熟练，不是法术 DC——这条特性由蛮子的威压而不是
        施法能力驱动。范围在服务端按距离判定：客户端可以把任意 id 塞进
        target_ids，"我觉得他在 30 尺内"不是事实。

        失败者恐惧一分钟，并在自己每个回合末重复豁免；成功只结束自己的效果，
        不影响同一次使用里的其他目标。
        """

        character = self._feature_character(actor)
        feature_id = capability.feature_id
        save_ability = str(self.features.feature_value(
            character, feature_id, "save_ability", "wis",
        ) or "wis")
        # 落什么由内容声明；`save_ability` / `dc_ability` / `target_range_ft`
        # 依旧是参数——它们回答"对谁、掷什么、多难"，不是"落什么"。
        items = [
            item for item in self.features.feature_effect_items(character, feature_id)
            if isinstance(item.get("condition"), dict)
        ]
        if not items:
            raise CombatIntentError(
                f"{feature_id} declares no condition effect; "
                "Intimidating Presence needs one"
            )
        condition = str(items[0]["condition"].get("code") or "")
        range_ft = capability_range_lookup(
            str(capability.id),
            lambda key, default: self.features.feature_value(
                character, feature_id, key, default,
            ),
        )
        dc_ability = str(self.features.feature_value(
            character, feature_id, "dc_ability", "str",
        ) or "str")
        abilities = actor.get("abilities") or {}
        dc = (
            8
            + ability_modifier(int(abilities.get(dc_ability, 10) or 10))
            + int(actor.get("proficiency_bonus", 0) or 0)
        )
        events: list[dict[str, Any]] = []
        unique_targets = list(dict.fromkeys(
            str(item) for item in (intent.get("target_ids") or [])
            if isinstance(item, str) and item
        ))
        for target_id in unique_targets:
            if target_id == actor_id:
                continue
            if self._distance(combat, actor_id, target_id) > range_ft:
                continue
            target = self._actor_view(instance, combat, target_id)
            if int(target.get("hp", 0) or 0) <= 0:
                continue
            # 统一走共享豁免入口：魔抗/优势劣势、圣武士保护光环、Bless/Bane 骰与
            # 传说抗性都在其中结算，不再绕开豁免管线手写 d20。
            check = self._saving_throw_check(
                instance, combat, target, target_id,
                save_ability, dc, actor_id, events, rng, purpose=condition,
            )
            check["feature_id"] = feature_id
            check["channel_effect"] = "intimidating_presence"
            check_index = len(events)
            events.append(check)
            if bool(check.get("success")):
                continue
            blocker = self._condition_immunity_blocker(
                instance, combat, target, condition,
            )
            if blocker is not None:
                scope = str(blocker.get("scope") or "")
                events[check_index]["blocked_condition"] = condition
                events[check_index][
                    "blocked_by_aura" if scope == "aura" else "blocked_by_feature"
                ] = {key: value for key, value in blocker.items() if key != "scope"}
                continue
            # "每回合重掷"进 item 的 upkeep，DC 快照由来源给；两者齐了才落
            # `save_repeat`。`channel_effect` 是这条通道的身份，不是载荷。
            events.extend(render_effect_items(
                items, feature_id,
                target_id=target_id,
                source_actor_id=actor_id,
                order=ORDER_INTIMIDATING_PRESENCE,
                save_dc=dc,
                extra=(("channel_effect", "intimidating_presence"),),
            ))
        return events

    # ---- Pact of the Blade -------------------------------------------------
    #
    # The bond names one carried ref.  Everything below re-derives that from
    # the sheet instead of trusting the panel: the candidate list is a
    # convenience, and a client that submits a ref it was never offered must be
    # refused for the same reason the panel hid it.

    def _bondable_instances(
        self, instance: Any, actor: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Every equipped melee weapon instance this actor may bond right now.

        A pact weapon is a Simple or Martial *Melee* weapon the character has
        equipped.  Two copies of the same weapon are two distinct options;
        the other qualification rules stay server-side.
        """

        kind, raw_id = _actor_kind(str(actor["actor_id"]))
        if kind != "player" or raw_id not in (getattr(instance, "players", {}) or {}):
            return []
        sheet = instance.get_character_sheet(raw_id)
        canonical = _canonical(sheet)
        options: list[dict[str, Any]] = []
        for entry in canonical_equipment_items(canonical):
            if entry.get("conjured"):
                # 规则集生成的 conjured 实例只属于 conjure 绑定，不是可绑定持有物。
                continue
            ref = str(entry.get("item_ref") or "")
            base_ref = str(entry.get("base_item_ref") or "")
            weapon = resolve_weapon_profile(
                self.bundle, self.catalog.weapons, ref, base_ref,
            )
            if weapon is None or bool(weapon.get("ranged")):
                continue
            if str(weapon.get("category") or "") not in {"simple", "martial"}:
                continue
            instance_id = str(entry.get("instance_id") or "")
            item = resolve_item(self.bundle, ref, base_ref) or {}
            options.append({
                "item_ref": ref,
                "instance_id": instance_id,
                "item_target": (
                    target_for_instance(ref, instance_id) if instance_id else ref
                ),
                "name": str(item.get("name") or weapon.get("name") or ref),
            })
        return options

    def _resolve_pact_bind(
        self, payload_field: str, instance: Any, actor: dict[str, Any],
        intent: dict[str, Any],
    ) -> tuple[str, str, str]:
        raw = str(intent.get(payload_field) or "")
        if not raw.startswith("item:"):
            return "", "", "a pact weapon must be a simple or martial weapon"
        try:
            base, _embedded = split_target(raw)
        except ItemTargetError as exc:
            return "", "", str(exc)
        weapon = self.catalog.weapons.get(item_definition_id(base))
        if weapon is None:
            # 通用附魔层（Weapon +N）按已装备实例的基座武器类别判定。
            base_item = ""
            kind, raw_id = _actor_kind(str(actor["actor_id"]))
            if kind == "player" and raw_id in (getattr(instance, "players", {}) or {}):
                sheet = instance.get_character_sheet(raw_id)
                base_item = next((
                    str(entry.get("base_item_ref") or "")
                    for entry in canonical_equipment_items(_canonical(sheet))
                    if str(entry.get("item_ref") or "") == base
                    and not entry.get("conjured")
                    and entry.get("base_item_ref")
                ), "")
            weapon = resolve_weapon_profile(
                self.bundle, self.catalog.weapons, base, base_item,
            ) if base_item else None
        if weapon is None:
            return "", "", "a pact weapon must be a simple or martial weapon"
        if bool(weapon.get("ranged")):
            return "", "", "a pact weapon must be a melee weapon"
        if str(weapon.get("category") or "") not in {"simple", "martial"}:
            return "", "", "a pact weapon must be a simple or martial weapon"
        kind, raw_id = _actor_kind(str(actor["actor_id"]))
        if kind != "player" or raw_id not in (getattr(instance, "players", {}) or {}):
            return "", "", "a pact weapon must be a weapon you own"
        sheet = instance.get_character_sheet(raw_id)
        items = canonical_equipment_items(_canonical(sheet))
        entries = [
            {
                "instance_id": entry.get("instance_id"),
                "item_ref": str(entry.get("item_ref") or ""),
            }
            for entry in items
            if not entry.get("conjured")
        ]
        try:
            resolved = resolve_item_target_in(entries, raw)
        except ItemTargetError as exc:
            return "", "", str(exc)
        if resolved is None:
            return "", "", "the pact weapon is not in your equipment"
        return (
            str(resolved.get("instance_id") or ""),
            str(resolved.get("item_ref") or ""),
            "",
        )

    def _validate_pact_weapon_bind(
        self, payload_field: str, instance: Any, actor: dict[str, Any],
        intent: dict[str, Any],
    ) -> str:
        """Why this weapon cannot become the pact weapon, or ``""``."""

        _instance, _ref, error = self._resolve_pact_bind(
            payload_field, instance, actor, intent,
        )
        return error

    def _pact_weapon_bind_events(
        self, payload_field: str, actor: dict[str, Any], intent: dict[str, Any],
        instance: Any = None,
    ) -> list[dict[str, Any]]:
        """Record the bond.  Re-binding is the SRD's own way to end the old one."""

        item_ref = ""
        instance_id = ""
        if instance is not None:
            instance_id, item_ref, error = self._resolve_pact_bind(
                payload_field, instance, actor, intent,
            )
            if error:
                raise CombatIntentError(error)
        if not item_ref:
            raw = str(intent.get(payload_field) or "")
            item_ref = raw.split("@", 1)[0]
        return [{
            "type": "dnd2024.pact_weapon.bound",
            "actor_id": str(actor["actor_id"]),
            "item_ref": item_ref,
            **({"instance_id": instance_id} if instance_id else {}),
        }]

    def _validate_pact_weapon_conjure(
        self, payload_field: str, instance: Any, actor: dict[str, Any],
        intent: dict[str, Any],
    ) -> str:
        """Why this weapon type cannot be conjured as the pact weapon, or ``""``."""

        kind, raw_id = _actor_kind(str(actor["actor_id"]))
        if kind != "player" or raw_id not in (getattr(instance, "players", {}) or {}):
            return "only a player can conjure a pact weapon"
        _ref, error = validate_conjure_payload(self.catalog, payload_field, intent)
        return error

    def _pact_weapon_conjure_events(
        self, payload_field: str, actor: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Conjure and bond one weapon type; the reducer mints its instance."""

        item_ref, error = validate_conjure_payload(self.catalog, payload_field, intent)
        if error:
            raise CombatIntentError(error)
        return [{
            "type": "dnd2024.pact_weapon.conjured",
            "actor_id": str(actor["actor_id"]),
            "item_ref": item_ref,
        }]

    def _validate_pact_weapon_damage(
        self, intent: dict[str, Any], actor: dict[str, Any], weapon: dict[str, Any],
    ) -> None:
        """The three-way damage choice applies to the bonded weapon only.

        Declared per attack rather than stored: the SRD gives the choice
        "whenever you attack with the bonded weapon", so nothing about "this
        weapon deals Psychic" may survive into the next swing.  The closed set
        comes from the declaration, not from the engine -- the same field tells
        the panel what to offer.
        """

        choice = intent.get(PACT_WEAPON_DAMAGE_KEY)
        if choice is None:
            return
        if not weapon.get("pact_weapon"):
            raise CombatIntentError("this attack does not use the pact weapon")
        character = self._feature_character(actor)
        allowed = [
            str(value) for value in (
                self.features.feature_value(
                    character, PACT_OF_THE_BLADE, "pact_weapon_damage_types",
                    ["necrotic", "psychic", "radiant"],
                ) or []
            )
        ]
        if str(choice) not in allowed:
            raise CombatIntentError(
                "the declared pact weapon damage type is not available"
            )

    def _validate_sacred_weapon(
        self, intent: dict[str, Any], actor: dict[str, Any],
        weapon: dict[str, Any], combat: dict[str, Any],
    ) -> None:
        """Sacred Weapon is declared on an attack, not as its own action.

        Two facts are re-derived here rather than trusted from the panel: that
        this is the *first* attack of a real Attack action (a Channel use
        cannot be bolted on to the second swing of a round, nor to an
        opportunity attack), and that the weapon being imbued is the very
        weapon this attack uses -- a Melee weapon the actor is carrying.
        """

        declared = declaration_value(intent, SACRED_WEAPON)
        damage_choice = intent.get("sacred_weapon_damage")
        if declared in (None, False) and damage_choice is None:
            return
        character = self._feature_character(actor)
        if not self.features.has_feature(character, "sacred_weapon"):
            raise CombatIntentError("sacred weapon is not available to this actor")
        weapon_ref = str(weapon.get("weapon_ref") or "")
        binding = (actor.get("conditions") or {}).get(SACRED_WEAPON_CONDITION)
        bound_here = (
            isinstance(binding, dict)
            and str(binding.get("weapon_ref") or "") == weapon_ref
        )
        if declared not in (None, False):
            if declared is not True:
                raise CombatIntentError("activate_sacred_weapon must be a boolean")
            if weapon.get("ranged") or weapon.get("unarmed"):
                raise CombatIntentError(
                    "sacred weapon imbues a Melee weapon you are holding"
                )
            economy = combat.get("economy") or {}
            if int(economy.get("attacks_remaining", 0) or 0) > 0:
                raise CombatIntentError(
                    "sacred weapon is imbued when you take the Attack action, "
                    "not after its first attack"
                )
            if (
                int(economy.get("action", 0) or 0) < 1
                and int(economy.get("surge_action", 0) or 0) < 1
                and not extra_action_can_pay(economy, "attack")
            ):
                raise CombatIntentError("sacred weapon requires the Attack action")
            pool = resource_state(character, "channel_divinity")
            if int(pool.get("current", 0) or 0) < 1:
                raise CombatIntentError("channel divinity is already spent")
        if damage_choice is not None:
            if not bound_here and declared is not True:
                raise CombatIntentError(
                    "this weapon carries no sacred weapon bond"
                )
            allowed = [
                str(value) for value in (
                    self.features.feature_value(
                        character, "sacred_weapon", "weapon_damage_type_choices",
                        ["normal", "radiant"],
                    ) or []
                )
            ]
            if str(damage_choice) not in allowed:
                raise CombatIntentError(
                    "the declared sacred weapon damage type is not available"
                )

    def _sacred_weapon_binding(self, actor: dict[str, Any]) -> dict[str, Any]:
        """The weapon this Paladin has imbued right now, or ``{}``.

        The binding is one condition on the holder, never a flag on the weapon:
        a second activation replaces it, and ending it is a single removal.
        """

        meta = (actor.get("conditions") or {}).get(SACRED_WEAPON_CONDITION)
        return meta if isinstance(meta, dict) else {}

    def _sacred_weapon_bonus(
        self, actor: dict[str, Any], weapon_ref: str,
    ) -> int:
        """The attack bonus this weapon_ref carries, or zero.

        Matching is by canonical ref: the same weapon *type* in someone else's
        hands, or a second copy of it in this one, is not the imbued weapon.
        """

        binding = self._sacred_weapon_binding(actor)
        if not binding:
            return 0
        if str(binding.get("weapon_ref") or "") != str(weapon_ref or ""):
            return 0
        return int(binding.get("bonus", 0) or 0)

    def _sacred_weapon_bonus_value(
        self, actor: dict[str, Any],
    ) -> tuple[int, str]:
        """The bonus this Paladin's Sacred Weapon grants, and its ability.

        Read from the sheet every time instead of from the stored binding: the
        activation attack itself is answered before the condition exists, and
        both answers must be the same number.
        """

        character = self._feature_character(actor)
        ability = str(self.features.feature_value(
            character, "sacred_weapon", "weapon_attack_bonus_ability", "cha",
        ) or "cha")
        minimum = int(self.features.feature_value(
            character, "sacred_weapon", "weapon_attack_bonus_minimum", 1,
        ) or 1)
        return (
            max(
                minimum,
                ability_modifier(
                    int((actor.get("abilities") or {}).get(ability, 10) or 10)
                ),
            ),
            ability,
        )

    def _sacred_weapon_events(
        self, instance: Any, actor: dict[str, Any], weapon_ref: str,
    ) -> list[dict[str, Any]]:
        """Imbue one held Melee weapon: pay a Channel use, then record the bond.

        Order matters for audit: the old binding (if any) is ended *before* the
        new one exists, so no reader ever sees two bounds at once.
        """

        actor_id = str(actor["actor_id"])
        character = self._feature_character(actor)
        feature_id = "sacred_weapon"
        bonus, ability = self._sacred_weapon_bonus_value(actor)
        minutes = int(self.features.feature_value(
            character, feature_id, "weapon_binding_minutes", 10,
        ) or 10)
        choices = [
            str(value) for value in (
                self.features.feature_value(
                    character, feature_id, "weapon_damage_type_choices",
                    ["normal", "radiant"],
                ) or []
            ) if str(value)
        ]
        events: list[dict[str, Any]] = []
        if self._sacred_weapon_binding(actor):
            events.append({
                "type": "condition.removed", "target_id": actor_id,
                "condition": SACRED_WEAPON_CONDITION, "reason": "sacred_weapon_recast",
            })
        events.append({
            "type": "dnd2024.class_resource.spent", "actor_id": actor_id,
            "resource_id": str(self.features.feature_value(
                character, feature_id, "channel_resource_id", "channel_divinity",
            ) or "channel_divinity"),
            "amount": 1,
            "feature_id": feature_id,
        })
        # 条件码、时长与光照声明由内容给；武器引用、加成与类型选择是这次
        # 使用的事实，走 extra。
        items = [
            item for item in self.features.feature_effect_items(character, feature_id)
            if isinstance(item.get("condition"), dict)
        ]
        if not items:
            raise CombatIntentError(
                f"{feature_id} declares no condition effect; Sacred Weapon needs one"
            )
        events.extend(render_effect_items(
            items, feature_id,
            target_id=actor_id,
            source_actor_id=actor_id,
            order=ORDER_SACRED_WEAPON,
            extra=(
                ("duration_minutes", minutes),
                ("expires_at_minute", self._logical_minutes(instance) + minutes),
                ("weapon_ref", weapon_ref),
                ("bonus", bonus),
                ("ability", ability),
                ("damage_type_choices", choices),
            ),
        ))
        return events
