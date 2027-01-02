"""Intent validation stage for D&D 2024 combat."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from src.engine.player_control import is_ai_controlled

from .attachments import attachment_of
from ..character.attunement import attuned_instances, item_requires_attunement
from ..character.clockwork import is_clockwork_function
from ..character.item_condition import is_instance_broken
from ..character.item_targets import (
    ItemTargetError, item_definition_id, owned_instance_is_worn,
    resolve_owned_item_target,
    target_for_instance, split_target,
)
from .action_adapter import validate_damage_formula
from . import spatial
from . import terrain as terrain_rules
from .summon_command import validate_summon_control
from .summoning import (
    SUMMON_UNCOMMANDED_INTENTS, summon_owner_can_command, summon_owner_view,
    validate_summon_actor_intent, validate_summon_command,
)
from .chain_familiar import validate_familiar_attack
from ..features.attack_declarations import (
    BRUTAL_STRIKE, CUNNING_STRIKE_EFFECTS_KEY, LIGHT_EXTRA_ATTACK, SELECTION_KEY,
    STUNNING_STRIKE, declaration_value, selection_error, validate_cunning_strike,
    validate_uses, validate_weapon_selection,
)
from ..features.kinds import KIND_HANDLERS, KindContext
from ..features.models import ClassFeatureError
from ..forms import (
    FormState, FormStateError, bootstrap_known_forms, mode_for, restrictions,
)
from ..features.resources import (
    OVERCHANNEL_FEATURE_ID,
    OVERCHANNEL_OWNER,
    OVERCHANNEL_SPELL_CLASS,
    feature_usage_count,
    resource_state,
)
from ..items.activation import (
    ItemActivationError,
    activation_condition_is_active,
    activation_deactivate_declaration,
    activation_requires_held,
    activation_requires_worn,
    validate_activation_declaration,
    validate_consumable_declaration,
)
from ..items.activation_spells import resolve_item_activation
from ..items.charges import (
    ChargesError,
    charges_of,
    validate_charges_declaration,
    validate_destroy_declaration,
)
from ..spells.font_of_magic import declaring_class_level
from ..spells.font_of_magic import (
    FontOfMagicError,
    create_slot_plan,
    declaring_class_level,
    parse_created_slot_costs,
    slot_to_points_plan,
)
from ..spells.metamagic import MetamagicError
from ..spells.adjudications import adjudication_entry, branch_spell_ids, has_branch
from ..spells.wish import WishRefusal, has_wish_keys
from .adjudication_spells import AdjudicationCombatRefusal
from .item_cast import validate_wish_item_cast
from .item_save_effects import validate_item_save_target
from ..items.activation_save import ACTIVATION_SAVE_MODES
from ..character.primitives import ability_modifier
from .cover import COVER_LEVELS
from .obscurement import (
    LAND_AID_RANGE_FT,
    OBSCUREMENT_LEVELS,
    zone_speed_halved,
)
from ..features.feat_parameters import grapple_drag_free
from .primitives import (
    TRIGGER_WINDOW_DECISION,
    validate_reactions,
    save_action_target_ids,
    slot_available,
    CONDITION_CODES,
    GM_CONDITION_DURATIONS,
    INTENT_TYPES,
    SURFACE_CONTACTS,
    SURFACE_INTENT_FIELD,
    MAX_ATTACK_DAMAGE_PARTS,
    MAX_ATTACK_RIDERS,
    RELENTLESS_RAGE_DECISION,
    SAVAGE_ATTACKER_DECISION,
    SPECIES_DAMAGE_REACTION_DECISION,
    RIDER_DURATIONS,
    RIDER_KINDS,
    RIDER_PUSH_MAXIMUM_FT,
    RIDER_PUSH_MINIMUM_FT,
    LEGENDARY_RESISTANCE_DEFAULT_PER_DAY,
    reject_origin_override,
    stand_up_declaration,
    validate_statblock_text,
    PASSIVE_TRAITS,
    SIZE_CODES,
    TRAIT_IDS,
    TRAIT_PARAMS,
    CombatIntentError,
    actor_kind as _actor_kind,
    canonical as _canonical,
    rider_attack_kind,
    world_minutes,
    size_at_most,
    size_at_most_step,
)
from .check_modes import action_pool_available, condition_flags, effective_speed, marked_target_id, owned_mark, vision_codes
from .hands import apply_swap
from .check_windows import (
    CHECK_WINDOW_DECISION,
    DAMAGE_WINDOW_DECISION,
    LUCKY_RESOURCE,
)
from .readiness import required_encounter_player_ids
from .hit_triggers import HIT_TRIGGER_DECISION, validate_hit_trigger
from .reaction_spells import COUNTER_SPELL_DECISION, HIT_REACTION_DECISION
from .trigger_window_flow import validate_trigger_window
from .spell_healing import POWER_WORD_HEAL_DECISION
from .legendary_resistance import LEGENDARY_RESISTANCE_DECISION
from .validation_attack import CombatValidationAttackMixin
from .validation_encounter import CombatValidationEncounterMixin
from .validation_spells import CombatValidationSpellsMixin
from .validation_enemy_spellcasting import CombatEnemySpellcastingValidationMixin
from .validation_legendary_actions import CombatLegendaryActionValidationMixin
from .validation_forms import CombatValidationFormsMixin
from .validation_choices import CombatValidationChoicesMixin
from .validation_movement import CombatValidationMovementMixin
from .validation_setup import CombatValidationSetupMixin
from .validation_forms_enemy import validate_form_change
from .validation_conversion import validate_convert_action
from .validation_traits import validate_trait_rows
from .validation_move_grant import move_grant_distance, validate_grant_move
from .triggered_attacks import validate_rampage_intent, wants_granted_attack
from .validation_multiattack import validate_multiattack_action, validate_save_action
from .validation_swallow import (
    validate_swallow_escape_intent,
    validate_swallow_intent,
)
from ..statblock_validation import validate_enemy_profiles
from src.localization.messages import t
from .heroic_windows import (
    HEROIC_TRANSFER_DECISION,
    LEGACY_HEROIC_REROLL_DECISION,
    legacy_check_window_decision,
    legacy_reroll_surface,
)


_TURN_DECISION_ERRORS = {
    HIT_TRIGGER_DECISION: "resolve the hit trigger decision first",
    HIT_REACTION_DECISION: "waiting for the defender's reaction spell decision",
    COUNTER_SPELL_DECISION: "resolve the counter spell decision first",
    CHECK_WINDOW_DECISION: "resolve the pending check window first",
    DAMAGE_WINDOW_DECISION: "resolve the pending check window first",
    RELENTLESS_RAGE_DECISION: "resolve the relentless rage decision first",
    SAVAGE_ATTACKER_DECISION: "resolve the savage attacker decision first",
    POWER_WORD_HEAL_DECISION: "resolve the target's reaction decision first",
    LEGENDARY_RESISTANCE_DECISION: "resolve the legendary resistance decision first",
    SPECIES_DAMAGE_REACTION_DECISION: "resolve the species damage reaction first",
    TRIGGER_WINDOW_DECISION: "resolve the pending reaction window first",
}


def _capability_origin(intent: dict[str, Any]) -> int:
    """The battlefield coordinate a ``position``-targeted capability centres on."""

    origin = intent.get("origin")
    if isinstance(origin, bool) or not isinstance(origin, int):
        raise CombatIntentError("this capability needs an origin position")
    return origin


class CombatValidationMixin(
    CombatValidationEncounterMixin,
    CombatValidationAttackMixin,
    CombatValidationSpellsMixin,
    CombatEnemySpellcastingValidationMixin,
    CombatLegendaryActionValidationMixin,
    CombatValidationFormsMixin,
    CombatValidationChoicesMixin,
    CombatValidationMovementMixin,
    CombatValidationSetupMixin,
):
    """Validate combat declarations; composes the five validation mixins."""

    __slots__ = ()

    if TYPE_CHECKING:
        def _declared_capability(self, actor: Any, capability_id: str) -> Any: ...
        def _validate_species_damage_reaction(
            self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
            intent: dict[str, Any],
        ) -> None: ...

    @staticmethod
    def _validate_enemies(enemies: Any) -> None:
        validate_enemy_profiles(enemies)

    def _validate(self, instance: Any, intent: dict[str, Any]) -> None:
        if not isinstance(intent, dict):
            raise CombatIntentError("intent must be an object")
        intent_id = str(intent.get("intent_id") or "").strip()
        if not intent_id or len(intent_id) > 120:
            raise CombatIntentError("intent_id is required and must be at most 120 characters")
        intent_type = str(intent.get("type") or "")
        if intent_type not in INTENT_TYPES:
            raise CombatIntentError("intent type is not supported")
        reject_origin_override(intent, intent_type)
        state = self.read_state(instance)
        if intent_type == "ability_check":
            # 成本可变的检定不属于"动作经济块"，所以放在通用分支之前：
            # 挂在 hide 那段里会因为外层的动作成本守卫而永远不执行。
            self._validate_ability_check(instance, intent, state.get("combat", {}))
        expected = intent.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise CombatIntentError("expected_version must be an integer")
        if expected != state["version"]:
            raise CombatIntentError(
                f"state version conflict: expected {expected}, current {state['version']}"
            )
        error = selection_error(intent, intent_type)
        if error:
            raise CombatIntentError(error)
        combat = state["combat"]
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        submitted_by = str(intent.get("submitted_by") or "")
        if intent_type == "encounter.dismiss":
            # 撤销是 GM 的决定，先于一切状态判断：不是 GM 的人连"有没有请求"
            # 都不必从这里问出来。
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can dismiss a requested encounter")
            if combat.get("status") == "active":
                raise CombatIntentError("combat is already active")
            request = state.get("encounter_request")
            if not isinstance(request, dict) or request.get("status") != "pending":
                raise CombatIntentError("there is no requested encounter to dismiss")
            return
        if intent_type in {"encounter.ready", "encounter.unready"}:
            request = state.get("encounter_request")
            if combat.get("status") == "active":
                raise CombatIntentError("combat is already active")
            if not isinstance(request, dict) or request.get("status") != "pending":
                raise CombatIntentError("there is no pending encounter to prepare for")
            if submitted_by not in instance.players or submitted_by == gm_uid:
                raise CombatIntentError("only a non-GM party member can change readiness")
            if submitted_by not in required_encounter_player_ids(instance):
                raise CombatIntentError("only an active human party member can change readiness")
            ready_ids = {
                str(item) for item in request.get("ready_player_ids") or [] if str(item)
            }
            if intent_type == "encounter.ready" and submitted_by in ready_ids:
                raise CombatIntentError("the player is already ready")
            if intent_type == "encounter.unready" and submitted_by not in ready_ids:
                raise CombatIntentError("the player is not ready")
            return
        if intent_type == "combat.start":
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can start combat")
            if combat.get("status") == "active":
                raise CombatIntentError("combat is already active")
            if self.encounter_access.unprepared:
                # 活动冒险包内没有合法绑定：这是可解释的“尚未准备遭遇”，
                # 而不是让 GM 在通用目录里随手挑一个顶上。
                raise CombatIntentError(
                    "the active adventure has no bound encounter; declare a sandbox encounter explicitly"
                )
            if not self.encounter_access.can_start:
                raise CombatIntentError("the current story does not allow an encounter to start")
            declared_mode = str(intent.get("mode") or "")
            if declared_mode not in {"", "sandbox"}:
                # 客户端只能声明“这是 GM 主动准备的一场自由遭遇”，
                # 不能自己声明剧情模式或其它模式。
                raise CombatIntentError("encounter mode is invalid")
            preset_id = str(intent.get("encounter_preset_id") or "")
            guided_preset_id = (
                self.encounter_access.encounter_preset_id
                if self.encounter_access.mode == "story"
                else ""
            )
            if guided_preset_id:
                # 剧情已绑定遭遇：不接受在战斗开始页改用通用目录，也不接受
                # 用 "sandbox" 声明把这场战斗从冒险包里摘出去。
                if declared_mode == "sandbox":
                    raise CombatIntentError(
                        "the current story requires its assigned encounter preset"
                    )
                if preset_id != guided_preset_id:
                    raise CombatIntentError(
                        "the current story requires its assigned encounter preset"
                    )
                requested_instance_id = str(intent.get("encounter_instance_id") or "")
                if requested_instance_id and requested_instance_id != self.encounter_access.encounter_instance_id:
                    raise CombatIntentError("the story encounter identity is stale")
            elif preset_id and self._preset(preset_id) is None:
                raise CombatIntentError("encounter preset is not available")
            if not preset_id:
                self._validate_enemies(intent.get("enemies"))
                self._validate_encounter_budget(
                    instance, intent.get("enemies"),
                    requires_pricing=bool(intent.get("temporary_encounter")),
                )
                if bool(intent.get("temporary_encounter")):
                    # AI 临时遭遇确认：编辑并展开后的最终 payload 在权威入口
                    # 重走生成期同一套收紧范围与队伍安全上限。该标记只追加
                    # 校验，不存在“跳过校验”的语义，也不放宽既有边界。
                    self._validate_temporary_encounter_enemies(
                        instance, intent.get("enemies"),
                    )
            # With a preset, the resolver replaces any submitted enemy list
            # with the catalog entry. Enemy data is intentionally optional so
            # clients cannot smuggle a forged stat block into combat.
            self._validate_player_positions(instance, intent.get("player_positions"))
            self._validate_mounted_players(instance, intent.get("mounted_player_ids"))
            self._validate_initiative_choices(instance, intent)
            self._validate_surprise(instance, intent)
            if spatial.has_start_input(intent):
                try:
                    spatial.validate_start_input(intent)
                    board, grid_positions = spatial.start_input(intent)
                    from .species_effects import apply_party_size_footprints

                    apply_party_size_footprints(instance, board, grid_positions, intent)
                except spatial.SpatialError as exc:
                    raise CombatIntentError(str(exc)) from exc
            return
        if combat.get("status") != "active":
            pending_decision = None
            if intent_type == "decision.resolve":
                pending_decision = next(
                    (
                        item for item in combat.get("pending_decisions", [])
                        if item.get("decision_id") == intent.get("decision_id")
                    ),
                    None,
                )
            if not (
                isinstance(pending_decision, dict)
                and (
                    pending_decision.get("kind") in {
                        CHECK_WINDOW_DECISION, HEROIC_TRANSFER_DECISION,
                    }
                    or bool(legacy_reroll_surface(pending_decision))
                )
            ):
                raise CombatIntentError("combat is not active")
        if error := self._turn_decision_error(combat, intent_type):
            raise CombatIntentError(error)
        if intent_type == "combat.set_cover":
            # 掩护是桌子上的判断（"他躲在箱子后面"），所以只有 GM 能声明；
            # 客户端提交的是等级枚举，永远不是加值。
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can declare cover")
            target_id = str(intent.get("target_id") or "")
            level = str(intent.get("level") or "")
            if level not in COVER_LEVELS:
                raise CombatIntentError(
                    f"cover level must be one of {list(COVER_LEVELS)}"
                )
            kind, raw_id = _actor_kind(target_id)
            if kind == "player":
                if raw_id not in instance.players:
                    raise CombatIntentError("cover target actor does not exist")
            elif kind == "enemy":
                if raw_id not in (combat.get("enemies") or {}):
                    raise CombatIntentError("cover target actor does not exist")
            else:
                raise CombatIntentError("cover target must be a combat actor")
            return
        if intent_type == "combat.set_obscurement":
            # 遮蔽同样是桌子上的判断（"他站在黑烟里"），只有 GM 能声明；
            # 客户端提交的是等级枚举，永远不是派生布尔。
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can declare obscurement")
            target_id = str(intent.get("target_id") or "")
            level = str(intent.get("level") or "")
            if level not in OBSCUREMENT_LEVELS:
                raise CombatIntentError(
                    f"obscurement level must be one of {list(OBSCUREMENT_LEVELS)}"
                )
            kind, raw_id = _actor_kind(target_id)
            if kind == "player":
                if raw_id not in instance.players:
                    raise CombatIntentError("obscurement target actor does not exist")
            elif kind == "enemy":
                if raw_id not in (combat.get("enemies") or {}):
                    raise CombatIntentError("obscurement target actor does not exist")
            else:
                raise CombatIntentError("obscurement target must be a combat actor")
            return
        if intent_type == "combat.set_door":
            # 门是场地事实而不是谁的回合动作，所以校验住在移动 mixin：
            # 它改的是"能不能走过去"的答案。
            self._validate_set_door(combat, intent, submitted_by, gm_uid)
            return
        if intent_type == "combat.set_surface":
            # 表面接触是桌子上的判断（"他正站在石地上"），只有 GM 能声明；
            # 客户端提交的是枚举值，不是推导出的布尔或结果。
            if submitted_by != gm_uid:
                raise CombatIntentError(
                    t("rulesets.dnd2024.combat.engine.surface_gm_only")
                )
            target_id = str(intent.get("target_id") or "")
            surface = str(intent.get(SURFACE_INTENT_FIELD) or "")
            if surface not in SURFACE_CONTACTS:
                raise CombatIntentError(
                    t(
                        "rulesets.dnd2024.combat.engine.surface_invalid",
                        allowed=", ".join(SURFACE_CONTACTS),
                    )
                )
            kind, raw_id = _actor_kind(target_id)
            if kind == "player":
                if raw_id not in instance.players:
                    raise CombatIntentError(
                        t("rulesets.dnd2024.combat.engine.surface_target_missing")
                    )
            elif kind == "enemy":
                if raw_id not in (combat.get("enemies") or {}):
                    raise CombatIntentError(
                        t("rulesets.dnd2024.combat.engine.surface_target_missing")
                    )
            else:
                raise CombatIntentError(
                    t("rulesets.dnd2024.combat.engine.surface_target_missing")
                )
            return
        if intent_type == "gm_condition":
            # 状态是规则书事实，所以只有 GM 能裁定；客户端提交的是状态 id
            # 与动作，永远不是"这个状态会做什么"（那由 catalog 解释器回答）。
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can apply or remove a condition")
            target_id = str(intent.get("target_id") or "")
            condition = str(intent.get("condition") or "")
            action = str(intent.get("action") or "")
            if action not in {"apply", "remove"}:
                raise CombatIntentError("condition action must be apply or remove")
            if not condition:
                raise CombatIntentError("condition id is required")
            # 施加只认规则书状态：法术/特性/物品自己制造的效应不能手工授予，
            # 否则规则就会凭空多出一个来源。移除则宽松——摘掉什么都是清理动作。
            if action == "apply" and condition not in self.catalog.gm_appliable_conditions():
                raise CombatIntentError(
                    f"{condition} is not a condition the GM can apply"
                )
            duration = intent.get("duration")
            if duration is not None and (
                not isinstance(duration, str) or duration not in GM_CONDITION_DURATIONS
            ):
                # 时长是引擎的标记，不是自由文本：认不出的标记既不会到期，也不随
                # 战斗结束清除，状态会一直留在角色卡上。
                raise CombatIntentError(
                    "condition duration must be one of "
                    f"{sorted(GM_CONDITION_DURATIONS)}"
                )
            kind, raw_id = _actor_kind(target_id)
            if kind == "player":
                if raw_id not in instance.players:
                    raise CombatIntentError("condition target actor does not exist")
            elif kind == "enemy":
                if raw_id not in (combat.get("enemies") or {}):
                    raise CombatIntentError("condition target actor does not exist")
            else:
                raise CombatIntentError("condition target must be a combat actor")
            return
        if intent_type == "combat.message":
            if submitted_by not in instance.players:
                raise CombatIntentError("only a party member can send a combat message")
            text = str(intent.get("text") or "").strip()
            if not text or len(text) > 500:
                raise CombatIntentError("combat message must contain 1 to 500 characters")
            return
        if intent_type == "combat.end":
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can end combat")
            return
        if intent_type == "decision.resolve":
            decision = next(
                (
                    item for item in combat.get("pending_decisions", [])
                    if item.get("decision_id") == intent.get("decision_id")
                ),
                None,
            )
            if decision is None or intent.get("option") not in decision.get("options", []):
                raise CombatIntentError("pending decision or option is invalid")
            legacy_class = legacy_reroll_surface(decision)
            if decision.get("kind") in {CHECK_WINDOW_DECISION, DAMAGE_WINDOW_DECISION}:
                # A post-roll window may belong to someone who is not the
                # current actor, so ownership is exactly ``assigned_to``.
                if submitted_by != str(decision.get("assigned_to") or gm_uid):
                    raise CombatIntentError("only the window owner can resolve this check window")
                self._validate_check_window(instance, combat, decision, intent)
                return
            if legacy_class == "d20":
                # Old saves: the D20 reroll window maps one-to-one onto the
                # current check window; ownership and cost rules are shared.
                if submitted_by != str(decision.get("assigned_to") or gm_uid):
                    raise CombatIntentError("only the window owner can resolve this check window")
                self._validate_check_window(
                    instance, combat, legacy_check_window_decision(decision), intent,
                )
                return
            if legacy_class == "retired":
                # Old damage/healing/charge windows can only be finished with
                # the original roll; asking to reroll is refused and the
                # pending decision stays in state untouched.
                if submitted_by != str(decision.get("assigned_to") or gm_uid):
                    raise CombatIntentError("only the window owner can resolve this check window")
                if str(intent.get("option") or "") == "spend":
                    raise CombatIntentError(
                        t("rulesets.dnd2024.combat.engine.heroic_inspiration_window_retired")
                    )
                return
            if str(decision.get("kind") or "") == LEGACY_HEROIC_REROLL_DECISION:
                raise CombatIntentError(
                    t("rulesets.dnd2024.combat.engine.heroic_inspiration_window_unsupported")
                )
            if decision.get("kind") == RELENTLESS_RAGE_DECISION:
                # 归零存活是本人（或托管该席位的 GM）的决定；GM 始终可以
                # 代为处理，与其它托管决策同一条边界。
                kind, raw_id = _actor_kind(str(decision.get("actor_id") or ""))
                expected_owner = (
                    gm_uid
                    if kind == "companion"
                    or (kind == "player" and is_ai_controlled(instance, raw_id))
                    else str(decision.get("assigned_to") or gm_uid)
                )
                if submitted_by != expected_owner and submitted_by != gm_uid:
                    raise CombatIntentError(
                        "only the assigned actor can resolve this survival decision"
                    )
                return
            if decision.get("kind") == TRIGGER_WINDOW_DECISION:
                kind, raw_id = _actor_kind(str(decision.get("actor_id") or ""))
                expected_owner = (
                    gm_uid
                    if kind == "companion"
                    or (kind == "player" and is_ai_controlled(instance, raw_id))
                    else str(decision.get("assigned_to") or raw_id)
                )
                if submitted_by != expected_owner:
                    raise CombatIntentError(
                        "only the assigned actor can resolve this reaction"
                    )
                validate_trigger_window(self, instance, combat, decision, intent)
                return
            if decision.get("kind") == SPECIES_DAMAGE_REACTION_DECISION:
                kind, raw_id = _actor_kind(str(decision.get("actor_id") or ""))
                expected_owner = (
                    gm_uid
                    if kind == "companion"
                    or (kind == "player" and is_ai_controlled(instance, raw_id))
                    else str(decision.get("assigned_to") or raw_id)
                )
                if submitted_by != expected_owner:
                    raise CombatIntentError(
                        "only the assigned actor can resolve this species reaction"
                    )
                self._validate_species_damage_reaction(
                    instance, combat, decision, intent,
                )
                return
            if decision.get("kind") in {HIT_TRIGGER_DECISION, HIT_REACTION_DECISION}:
                kind, raw_id = _actor_kind(str(decision.get("actor_id") or ""))
                expected_owner = gm_uid if kind == "companion" or (kind == "player" and is_ai_controlled(instance, raw_id)) else decision.get("assigned_to")
                if submitted_by != expected_owner:
                    raise CombatIntentError("only the assigned actor can resolve this spell decision")
                if decision.get("kind") == HIT_REACTION_DECISION:
                    self._validate_hit_reaction(instance, combat, decision, intent)
                    return
                validate_hit_trigger(self, instance, combat, decision, intent)
                return
            if decision.get("kind") == POWER_WORD_HEAL_DECISION:
                kind, raw_id = _actor_kind(str(decision.get("actor_id") or ""))
                expected_owner = (
                    gm_uid
                    if kind in {"companion", "summon"}
                    or (kind == "player" and is_ai_controlled(instance, raw_id))
                    else str(decision.get("assigned_to") or gm_uid)
                )
                if submitted_by != expected_owner:
                    raise CombatIntentError(
                        "only the assigned actor can resolve this spell decision"
                    )
                return
            if decision.get("kind") == HEROIC_TRANSFER_DECISION:
                self._validate_heroic_transfer(instance, combat, decision, intent)
                return
            if submitted_by != str(decision.get("assigned_to") or gm_uid):
                raise CombatIntentError("only the assigned GM can resolve this reaction")
            # 借机攻击的最终资格由 resolution 的 _reaction_eligible 复查：
            # 开窗后威胁者失能 / 禁反应 / 反应耗尽时清除决策并继续移动。
            # 这里若提前按反应预算拒绝，最终复查将永远不可达。
            return
        if intent_type in {"legendary_action", "legendary_action.skip"}:
            self._validate_legendary_action(
                instance, combat, intent, submitted_by, gm_uid,
            )
            return
        from src.rulesets.dnd2024.combat import turn_control as turn_bridge
        turn_bridge.check_normal_turn_intent(self, instance, intent, combat, int(state["version"]))
        actor_id = str(intent.get("actor_id") or "")
        if actor_id != self._current_actor(combat):
            raise CombatIntentError("it is not this actor's turn")
        kind, raw_id = _actor_kind(actor_id)
        if not kind:
            raise CombatIntentError("actor_id is invalid")
        if kind == "player":
            if is_ai_controlled(instance, raw_id):
                # AI 托管席位由 GM/server automation authority 代为提交（与
                # companion 同一条自动链路）。席位一旦被真人接管就不再走这里。
                if submitted_by != gm_uid:
                    raise CombatIntentError(
                        "only the GM can submit intents for an AI-hosted character"
                    )
            elif submitted_by != raw_id:
                raise CombatIntentError("a player can submit intents only for their own character")
        if kind == "companion":
            # AI 队友由 GM/server automation authority 提交；玩家不能直接控制。
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can submit companion intents")
            if intent_type == "death_save":
                raise CombatIntentError("companions do not make death saves")
        if kind == "enemy" and submitted_by != gm_uid:
            raise CombatIntentError("only the GM can submit enemy intents")
        if kind == "summon":
            validate_summon_command(instance, raw_id, submitted_by, gm_uid)
            owner = summon_owner_view(instance, combat, raw_id, self._actor_view)
            owner_flags = (
                condition_flags(
                    self.catalog.conditions,
                    self._effective_conditions(instance, combat, owner),
                )
                if owner is not None else {}
            )
            if (
                intent_type not in SUMMON_UNCOMMANDED_INTENTS
                and not summon_owner_can_command(owner, owner_flags)
            ):
                raise CombatIntentError(
                    "an incapacitated owner cannot command its summon"
                )
        if intent_type == "land_aid":
            self._validate_land_feature(instance, intent, state)
        actor = self._actor_view(instance, combat, actor_id)
        if kind == "summon":
            validate_summon_actor_intent(actor, intent_type)
            validate_summon_control(instance, combat, raw_id, intent_type)
        if "dead" in actor["conditions"]:
            if intent_type == "end_turn":
                return
            raise CombatIntentError("a dead actor cannot act")
        if actor["hp"] <= 0 and intent_type != "death_save":
            if not (intent_type == "end_turn" and "stable" in actor["conditions"]):
                raise CombatIntentError("an unconscious actor can only make a death save")
        if actor["hp"] > 0 and intent_type == "death_save":
            raise CombatIntentError("death saves are only available at 0 HP")
        if intent_type == "death_save" and "stable" in actor["conditions"]:
            raise CombatIntentError("a stable actor does not make death saves")
        if intent_type == "death_save":
            self._validate_lucky_spend(instance, intent, actor)
        # 失能族只禁"动作"（动作/附赠动作/反应），移动不是动作：纯 incapacitated
        # （睡眠术）的单位仍可移动，只有 speed_zero（麻痹/昏迷）才门控 move。
        # 读的是有效条件：被光环抑制的 Frightened 不能继续禁动作。
        conditions = self._effective_conditions(instance, combat, actor)
        flags = condition_flags(self.catalog.conditions, conditions)
        detach_by_action = (
            intent_type == "detach"
            and str(intent.get("actor_id") or "") != str(intent.get("target_id") or "")
        )
        if flags["incapacitated"] and (intent_type in {
            "attack", "multiattack", "save_action", "spellcasting", "form.change", "escape",
            "stand_up", "cast_spell", "activate_item", "class_capability", "familiar_attack",
            "dash", "dodge", "disengage", "hide", "stabilize", "land_aid", "swallow",
            "teleport", "rampage",
        } or detach_by_action):
            raise CombatIntentError("an incapacitated actor cannot take actions")
        if flags["speed_zero"] and (
            intent_type in {"move", "swallow_escape"} or (intent_type == "detach" and not detach_by_action)
        ):
            raise CombatIntentError("an actor with speed zero cannot move")
        if intent_type == "move" and attachment_of(combat, str(actor["actor_id"])) is not None:
            raise CombatIntentError("an attached creature must detach before moving")
        economy = combat.get("economy") or {}
        turn_bridge.check_sequence_intent(self, instance, combat, intent, actor)
        if intent_type in {"dash", "dodge", "disengage", "hide"}:
            # 先验"这条能力到底授不授予这个动词"，再进入三选一与执行条件：
            # 非法 action_id 优先报错，不混入 Abjure Foes 或遮蔽门槛提示。
            self._validate_convert_intent(intent, intent_type, actor, combat)
        self._validate_turn_choice(
            intent, intent_type, actor, economy, conditions,
        )
        if intent_type in {
            "attack", "multiattack", "save_action", "spellcasting", "form.change",
            "dash", "dodge", "disengage", "hide", "stabilize", "swallow", "teleport",
            "rampage",
        }:
            # S0-MM9A / MM10A：按 intent_type 精确匹配声明的 kind 与 cost，
            # 不允许跨类型错配把其他动作误判为附赠动作。
            required = "action"
            expected_kind = (
                "save_action"
                if intent_type == "save_action"
                else "swallow"
                if intent_type == "swallow"
                else "spellcasting"
                if intent_type == "spellcasting"
                else "form_change"
                if intent_type == "form.change"
                else "convert_action"
                if intent_type in {"dash", "dodge", "disengage", "hide"}
                else "teleport"
                if intent_type == "teleport"
                else "rampage"
                if intent_type == "rampage"
                else ""
            )
            if expected_kind:
                declared = self._declared_action(actor, intent)
                if (
                    isinstance(declared, dict)
                    and str(declared.get("kind") or "") == expected_kind
                    and str(declared.get("cost") or "") == "bonus_action"
                    and (
                        expected_kind != "convert_action"
                        or intent_type in {str(v) for v in declared.get("grants") or []}
                    )
                ):
                    required = "bonus_action"
            has_action = action_pool_available(economy, required, intent_type)
            if intent_type in {"attack", "multiattack", "save_action"}:
                # Horde Breaker 的第二击不付动作：它由"本回合已经打过一次"
                # 这个事实买断，校验里另行证明。
                #
                # ``attacks_remaining`` 只兑现 Attack action 剩下的那几次攻击。
                # Multiattack 与存档型动作各自要有一次完整的动作：让它们也吃
                # 这份额度，会把"截断的 Multiattack 还剩 2 击"变成"还能再放
                # 两次吐息"。
                if intent.get("second_target_of"):
                    pass
                elif intent_type == "attack" and intent.get("cleave_from"):
                    # Cleave 的第二击与 Horde Breaker 同构：不付动作、不占
                    # `attacks_remaining`，前提与额度由各自的校验回答。
                    pass
                elif intent_type == "attack" and wants_granted_attack(intent):
                    # S0-MM23：命中授予的免费攻击同样不付动作池，名额由
                    # `granted_attacks` 台账里的那一份授予回答。
                    pass
                elif (
                    intent_type == "attack"
                    and declaration_value(intent, LIGHT_EXTRA_ATTACK) is True
                ):
                    # Light 追加攻击不是 Attack action 的一击，也不是靠
                    # ``attacks_remaining`` 兑现的那几次：它的成本是附赠动作
                    # （或 Nick 的"每回合一次"），由 `_validate_light_extra_attack`
                    # 单独结账。留在这道门里会让它在真实回合里永远不可达——
                    # 动作已经花掉了。
                    pass
                elif not has_action and not (
                    intent_type == "attack"
                    and int(economy.get("attacks_remaining", 0) or 0) >= 1
                ):
                    raise CombatIntentError(
                        "the Attack action is no longer available"
                        if intent_type == "attack"
                        else f"the {required.replace('_', ' ')} has already been spent"
                    )
            elif not has_action:
                raise CombatIntentError(
                    f"the {required.replace('_', ' ')} has already been spent"
                )
            if intent_type == "hide":
                gate = self.hide_preconditions(
                    instance, combat, str(actor["actor_id"]),
                )
                if not gate["allowed"]:
                    raise CombatIntentError(str(gate["reason"]))
        if intent_type == "familiar_attack":
            validate_familiar_attack(self, instance, combat, intent, actor, economy)
        if intent_type == "move":
            grant = self._validate_move_grant(intent, actor, economy)
            # "jumps 30 feet by spending 10"：几何按真实距离，扣费按声明。
            charged = (
                None if grant is None
                else (grant.get("cost_feet") if grant.get("cost_feet") is not None else None)
            )
            allowed = (
                None if grant is None
                else move_grant_distance(grant, int(economy.get("speed", 0) or 0))
            )
            toward_targets = (
                [
                    str(target["actor_id"])
                    for target in self._hostile_targets(instance, combat, str(actor["actor_id"]))
                ]
                if grant is not None and grant.get("toward") == "target"
                else None
            )
            if combat.get("position_mode") == spatial.POSITION_MODE_GRID:
                # S0-TERRAIN1：地面的价格在**门禁**这一侧算，与预算同源——
                # 同一段路，放行它的数和事件记的数必须是一个数。
                space = self._movement_space(instance, combat)
                try:
                    ground_ft = terrain_rules.gate_extra_ft(
                        combat, str(actor["actor_id"]), intent, instance,
                        space=space,
                    )
                except spatial.SpatialError as exc:
                    raise CombatIntentError(str(exc)) from exc
                try:
                    moved = spatial.check_move(
                        combat, str(actor["actor_id"]), intent,
                        budget_ft=int(economy.get("movement", 0) or 0),
                        approach_sources=self._restriction_sources(
                            conditions, "cannot_approach_source",
                        ),
                        toward_targets=toward_targets,
                        charge_ft=charged,
                        extra_ft=ground_ft,
                        space=space,
                    )
                except spatial.SpatialError as exc:
                    raise CombatIntentError(str(exc)) from exc
                # 没有 cost_feet 的 grant 用真实移动力付费，所以地面价也计入
                # 它买下的那段距离：15 尺额度走 15 尺泥地要付 30 尺，超出。
                actual = moved + (ground_ft if charged is None else 0)
                if allowed is not None and actual > allowed:
                    raise CombatIntentError(
                        "this move goes further than the action allows"
                    )
            else:
                distance = intent.get("distance")
                if isinstance(distance, bool) or not isinstance(distance, int) or distance == 0:
                    raise CombatIntentError("movement distance must be a non-zero integer")
                # Grappled 的第三条（Movable）：抓人者移动时可以拖着它走，
                # 但每尺多耗 1 尺——除非它 Tiny 或我比它更大。
                drag_id = str(intent.get("drag_target_id") or "")
                price = abs(distance)
                if drag_id:
                    self._validate_drag(instance, combat, actor, drag_id)
                    if self._drag_costs_extra(instance, combat, actor, drag_id):
                        price = abs(distance) * 2
                if allowed is not None:
                    if abs(distance) > allowed:
                        raise CombatIntentError(
                            "this move goes further than the action allows"
                        )
                    price = int(charged) if charged is not None else price
                if price > int(economy.get("movement", 0) or 0):
                    raise CombatIntentError("movement exceeds the remaining speed")
                if toward_targets is not None:
                    approached = any(
                        self._distance_after_move(
                            combat, actor["actor_id"], target_id, distance,
                        ) < self._distance(combat, actor["actor_id"], target_id)
                        for target_id in toward_targets
                    )
                    if not approached:
                        raise CombatIntentError(
                            "this move must bring the creature closer to a hostile target"
                        )
                for source_id in self._restriction_sources(conditions, "cannot_approach_source"):
                    before = self._distance(combat, actor["actor_id"], source_id)
                    after = self._distance_after_move(
                        combat, actor["actor_id"], source_id, distance,
                    )
                    if after < before:
                        raise CombatIntentError(
                            "a frightened creature cannot move closer to the source of its fear"
                        )
        if intent_type == "attack":
            self._validate_attack(instance, combat, intent, actor)
            self._validate_horde_breaker(instance, combat, intent, actor)
        if intent_type == "multiattack":
            self._validate_multiattack(instance, combat, intent, actor)
        if intent_type == "save_action":
            self._validate_save_action_intent(instance, combat, intent, actor)
        if intent_type == "spellcasting":
            self._validate_spellcasting_intent(instance, combat, intent, actor, economy)
        if intent_type == "form.change":
            self._validate_form_change_intent(combat, intent, actor)
        if intent_type == "teleport":
            self._validate_teleport_intent(instance, combat, intent, actor)
        if intent_type == "rampage":
            validate_rampage_intent(self, combat, intent, actor)

        if intent_type == "escape":
            self._validate_escape(intent, actor, economy)
        if intent_type == "detach":
            self._validate_detach(combat, intent, actor, economy)
        if intent_type == "swallow":
            validate_swallow_intent(self, instance, combat, intent, actor)
        if intent_type == "swallow_escape":
            validate_swallow_escape_intent(combat, intent, actor, economy)
        if intent_type == "stand_up":
            self._validate_stand_up(intent, actor, economy)
        if intent_type == "superior_hunters_prey":
            self._validate_superior_prey(instance, combat, intent, actor)
        if intent_type == "end_turn":
            self._validate_self_restoration(actor, intent)
        if intent_type == "class_capability":
            self._validate_class_capability(instance, combat, intent, actor, economy)
        if intent_type == "cast_spell":
            if actor.get("spellcasting_allowed") is False:
                raise CombatIntentError("this shape does not allow spellcasting")
            if intent.get("ritual"):
                # 仪式是 10 分钟的施法方式，战斗里没有这个时间；静默按普通施法
                # 处理等于偷偷免掉了那 10 分钟，所以显式拒绝而不是忽略字段。
                raise CombatIntentError("ritual casting is not available in combat")
            self._validate_shaped_spellcasting(instance, actor_id, intent)
            self._validate_spell(instance, combat, intent, actor, economy)
        if intent_type == "activate_item":
            self._validate_item_activation(instance, combat, intent, actor, economy)
        if intent_type == "stabilize":
            target = self._actor_view(instance, combat, str(intent.get("target_id") or ""))
            if target["kind"] != "player" or target["hp"] > 0 or "dead" in target["conditions"]:
                raise CombatIntentError("stabilize requires a living player at 0 HP")
            self._require_range(combat, actor_id, target["actor_id"], 5)

    @staticmethod
    def _turn_decision_error(combat: dict[str, Any], intent_type: str) -> str:
        if intent_type in {"decision.resolve", "combat.message"}:
            return ""
        pending_kinds = {row.get("kind") for row in combat.get("pending_decisions", [])}
        if LEGACY_HEROIC_REROLL_DECISION in pending_kinds:
            return _TURN_DECISION_ERRORS[CHECK_WINDOW_DECISION]
        pending_error = next(
            (message for kind, message in _TURN_DECISION_ERRORS.items() if kind in pending_kinds),
            "",
        )
        if pending_error:
            return pending_error
        window = combat.get("legendary_window")
        if (
            isinstance(window, dict)
            and intent_type not in {
                "legendary_action", "legendary_action.skip",
                "combat.message", "combat.end", "decision.resolve",
            }
        ):
            return "resolve the legendary action window first"
        return ""

    ABILITY_CHECK_COSTS = frozenset({"action", "bonus_action", "none"})

    _WILD_SHAPE_CR_BY_LEVEL = ((4, "1/4"), (8, "1/2"), (99, "1"))

    def _relaxed_capability_ids(self, actor: dict[str, Any]) -> frozenset[str]:
        """Every capability id a declared relaxation covers, for this actor."""

        character = self._feature_character(actor)
        owned = self.features.capability_owners_for(character)
        relaxed = self.features.relaxed_bonus_action_targets_for(character)
        return frozenset(
            capability.id
            for definition in owned
            if definition.id in relaxed
            for capability in definition.capabilities
        )

    def _validate_capability_payload(
        self, capability: Any, intent: dict[str, Any],
    ) -> None:
        """The extra value a capability needs beyond its target.

        ``payload_kind`` names the one field the intent must carry and
        ``payload_limit`` its closed range, so a payload the engine never reads
        cannot exist: declaring a rule and believing it are different things,
        and only the first one is what a declaration is for.  Bounds that need
        the character (does that slot exist, how many uses are left) belong to
        the kind handler's ``validate``, next to the effect that spends them.
        """

        kind = str(capability.payload_kind)
        # 字段名来自声明：这里不写 "form_ref" 这类字符串，既少一处漂移，
        # 也让"战斗层认识某个特性的词汇"这件事不会长回来。
        value = intent.get(capability.payload_field)
        if kind == "form":
            if not isinstance(value, str) or not value.strip():
                raise CombatIntentError("this capability needs a form_ref")
            return
        if kind == "slot_level":
            if isinstance(value, bool) or not isinstance(value, int):
                raise CombatIntentError("this capability needs a slot_level")
            if not 1 <= value <= 9:
                raise CombatIntentError("slot_level must be between 1 and 9")
            return
        if kind == "uses":
            if isinstance(value, bool) or not isinstance(value, int):
                raise CombatIntentError("this capability needs a use count")
            ceiling = int(capability.payload_limit or 0)
            if not 1 <= value <= max(1, ceiling):
                raise CombatIntentError(
                    f"uses must be between 1 and {max(1, ceiling)}"
                )
            return
        if kind == "shape":
            if not isinstance(value, str) or not value.strip():
                raise CombatIntentError("this capability needs a shape")
            return
        if kind == "device_function":
            if not isinstance(value, str) or not is_clockwork_function(value):
                raise CombatIntentError("this capability needs a valid device_function")
            return
        assert kind in {"item", "weapon"}, f"unknown capability payload: {kind}"
    def _validate_drag(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], drag_id: str,
    ) -> None:
        """Only the creature holding it may drag a Grappled target."""

        record = (combat.get("grapples") or {}).get(drag_id)
        if not isinstance(record, dict) or str(record.get("by") or "") != str(actor["actor_id"]):
            raise CombatIntentError("you can only drag a creature you are grappling")

    def _drag_costs_extra(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], drag_id: str,
    ) -> bool:
        """Whether dragging this creature costs the extra foot per foot.

        SRD: every foot costs 1 extra unless the Grappled creature is Tiny or
        the grappler's size is larger.  Unknown sizes take the price (fail
        closed -- free dragging is the exception, not the default).
        """

        target = self._actor_view(instance, combat, drag_id)
        if grapple_drag_free(
            self.features.feat_definitions, self._feature_character(actor),
        ):
            # Grappler 的 Fast Wrestler：目标"你的体型或更小"时免加价。
            # 它比规则自带的例外更宽，但价格只在这一处算。
            if size_at_most(
                str(target.get("size") or ""), str(actor.get("size") or ""),
            ):
                return False
        target_size = str(target.get("size") or "")
        if target_size == "tiny":
            return False
        actor_size = str(actor.get("size") or "")
        if actor_size not in SIZE_CODES or target_size not in SIZE_CODES:
            # 尺寸未知按"要加价"处理：免加价是例外，不是默认。
            return True
        return SIZE_CODES.index(actor_size) <= SIZE_CODES.index(target_size)

    def _validate_class_capability(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any],
    ) -> None:
        """Authoritative gate for feature-provided combat capabilities.

        The UI only ever offers capabilities the server reported as available;
        this check is what actually protects the boundary, so a forged
        capability id, a forged target, or a stale resource state is rejected
        here even when the button was never rendered.
        """

        if actor.get("kind") not in {"player", "companion"}:
            raise CombatIntentError("class capabilities are not available to this actor")
        capability_id = str(intent.get("capability_id") or "")
        if not capability_id:
            raise CombatIntentError("capability_id is required")
        via_fleet_step = intent.get("via_fleet_step")
        if via_fleet_step is not None and not isinstance(via_fleet_step, bool):
            raise CombatIntentError("via_fleet_step must be a boolean")
        if via_fleet_step:
            # 放宽关系写在授予者（Fleet Step）身上，所以这里读声明：只有它
            # 点名的那个能力的各个使用选项才能走"免槽"路径。按能力名判会把
            # 同一特性的另一个使用选项（花气档）漏掉。
            if capability_id not in self._relaxed_capability_ids(actor):
                raise CombatIntentError(
                    "Fleet Step can only grant the step it declares"
                )
            if not bool(economy.get("fleet_step_available")):
                raise CombatIntentError("Fleet Step is not available this turn")
        capability = self._declared_capability(actor, capability_id)
        if capability is not None:
            if capability.uses_per_long_rest:
                used = feature_usage_count(
                    self._feature_character(actor), capability.feature_id,
                    capability.feature_id,
                )
                if used >= capability.uses_per_long_rest:
                    raise CombatIntentError(
                        "this feature has no use left until a long rest"
                    )
            conditions = actor.get("conditions") or {}
            required = capability.requires_condition
            if required and required not in conditions:
                raise CombatIntentError(
                    f"{self.features.catalog.label(capability_id, capability_id)} requires "
                    f"the {self.features.catalog.label(required, required)} condition"
                )
            forbidden = capability.forbidden_condition
            if forbidden and forbidden in conditions:
                raise CombatIntentError(
                    f"{self.features.catalog.label(capability_id, capability_id)} cannot be "
                    f"used while {self.features.catalog.label(forbidden, forbidden)} is active"
                )
            feature_character = self._feature_character(actor)
            if (
                capability.requires_feature_id
                and not self.features.has_feature(
                    feature_character, capability.requires_feature_id,
                )
            ):
                # 第二条价格挂在更高的另一条特性上：能力属于低等级特性，所以
                # 这里要问"那条特性在不在"，而不是把等级写进引擎。
                raise CombatIntentError(
                    f"{self.features.catalog.label(capability_id, capability_id)} requires "
                    f"{self.features.catalog.label(capability.requires_feature_id, capability.requires_feature_id)}"
                )
            if capability.requires_active_form:
                # 形态是运行时事实（forms.active），不是角色身上的 condition。
                if not str(actor.get("form_ref") or ""):
                    raise CombatIntentError(
                        "this capability needs an active form"
                    )
            if capability.origin_limit_ft > 0 and capability.target_kind == "position":
                origin = _capability_origin(intent)
                actor_position = int(actor.get("position", 0) or 0)
                if abs(origin - actor_position) > capability.origin_limit_ft:
                    raise CombatIntentError(
                        "the origin is beyond this capability's range "
                        f"({capability.origin_limit_ft} feet)"
                    )
            if capability.requires_zone_kind:
                # "某个区域的移动"问的是**你那个**区域：只要战场上存在一块同类
                # Cube 就放行的话，别人放的区域会替你满足前置。
                wanted = str(capability.requires_zone_kind)
                owned_zones = [
                    zone for zone in (combat.get("zones") or {}).values()
                    if isinstance(zone, dict)
                    and str(zone.get("kind") or "") == wanted
                    and str(zone.get("owner_id") or "") == str(actor["actor_id"])
                ]
                if not owned_zones:
                    raise CombatIntentError(
                        f"this capability needs your {wanted} zone on the battlefield"
                    )
                if capability.origin_move_limit_ft > 0:
                    origin = _capability_origin(intent)
                    # 移动既有区域限制的是"新位置与旧位置的距离"，与施法者到
                    # 新位置的距离是两件事，所以两者各查一次。
                    old_origin = int(owned_zones[0].get("origin", 0) or 0)
                    if abs(origin - old_origin) > capability.origin_move_limit_ft:
                        raise CombatIntentError(
                            f"a moved zone may travel at most "
                            f"{capability.origin_move_limit_ft} feet at a time"
                        )
            if capability.payload_kind:
                self._validate_capability_payload(capability, intent)
            if capability.exhausted_resource_id:
                # 与池相反：还有余额时这条价格根本不成立。
                state = resource_state(
                    feature_character, capability.exhausted_resource_id,
                )
                if int(state.get("current", 0) or 0) > 0:
                    raise CombatIntentError(
                        f"{self.features.catalog.label(capability.exhausted_resource_id, capability.exhausted_resource_id)} "
                        "is not exhausted yet"
                    )
        rider_move = intent.get("rider_move")
        if rider_move is not None:
            allowed = capability is not None and capability_id in {
                "rage", "second_wind",
            }
            if not allowed:
                raise CombatIntentError(
                    "granted movement is not available for this capability"
                )
            if isinstance(rider_move, bool) or not isinstance(rider_move, int):
                raise CombatIntentError("granted movement must be an integer")
            if rider_move <= 0:
                raise CombatIntentError("granted movement must be positive")
            allowance = effective_speed(
                self.catalog.conditions, actor.get("conditions") or {},
                int(actor.get("speed", 30) or 30),
                zone_halved=zone_speed_halved(combat, str(actor["actor_id"])),
                worn=actor.get("worn"),
            ) // 2
            if rider_move > allowance:
                raise CombatIntentError("granted movement exceeds half your speed")
        if capability is not None:
            context = KindContext(self, instance, combat, actor, intent)
            for action in capability.actions:
                validate = KIND_HANDLERS[action.kind].validate
                if validate is not None:
                    reason = validate(capability, action, context)
                    if reason:
                        raise CombatIntentError(reason)
        choice = intent.get("open_hand_choice")
        if choice is not None:
            # Open Hand Technique 只在 Flurry of Blows 授予的攻击上成立；把它
            # 挂在普通徒手攻击上等于凭空多出一个免费 rider。
            if capability_id != "flurry_of_blows":
                raise CombatIntentError(
                    "open hand technique applies only to Flurry of Blows attacks"
                )
            character = self._feature_character(actor)
            if not self.features.has_feature(character, "open_hand_technique"):
                raise CombatIntentError(
                    "open hand technique is not available to this actor"
                )
            allowed = self.features.feature_value(
                character, "open_hand_technique", "flurry_hit_choices", [],
            ) or []
            if choice not in allowed:
                raise CombatIntentError(
                    "the declared open hand technique choice is not available"
                )
        # 按 (授予者, 能力) 建索引，不按能力 id 单独索引：专长与子职可能声明
        # 同名能力，只按 id 取会让"校验用的 capability"和"定价用的 view"来自
        # 不同的授予者。
        views = {
            (view.feature_id, view.id): view
            for view in self._available_class_capabilities(
                actor, economy, include_unavailable=True,
                language=str(getattr(instance, "language", "") or ""),
            )
        }
        view = (
            views.get((capability.feature_id, capability_id))
            if capability is not None else None
        )
        if view is None:
            raise CombatIntentError("class capability is not available to this actor")
        if not view.available:
            raise CombatIntentError(view.blocked_reason or "class capability is not available")
        if capability is None:  # pragma: no cover - availability already proved it
            raise CombatIntentError("class capability is not available to this actor")
        if SELECTION_KEY in intent and declaration_value(intent, STUNNING_STRIKE) and not any(
            KIND_HANDLERS[action.kind].grants_attack for action in capability.actions
        ):
            raise CombatIntentError("Stunning Strike requires a granted attack")
        context = KindContext(self, instance, combat, actor, intent)
        if capability.target_kind == "creature":
            self._validate_creature_targets(instance, combat, intent)
        for action in capability.actions:
            validate = KIND_HANDLERS[action.kind].validate_available
            if validate is not None:
                validate(capability, action, context)
        if capability.requires_hostile_target:
            hostile_ids = save_action_target_ids(intent)
            if not hostile_ids:
                raise CombatIntentError("this capability requires a living hostile target")
            for hostile_id in hostile_ids:
                target = self._actor_view(instance, combat, hostile_id)
                if (
                    str(target.get("side") or "") == str(actor.get("side") or "")
                    or target["hp"] <= 0
                ):
                    raise CombatIntentError("this capability requires a living hostile target")

    def _validate_creature_targets(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> None:
        """A capability that asks for a creature must name a real one.

        Kind validators add living/range rules of their own; this shared gate
        keeps ``target_kind: "creature"`` from slipping through without a
        target or with an actor id the encounter does not know.
        """

        targets = save_action_target_ids(intent)
        if not targets:
            raise CombatIntentError("this capability requires a creature target")
        for item in targets:
            if not item.strip():
                raise CombatIntentError("creature targets must be non-empty actor ids")
            self._actor_view(instance, combat, item)

    def _canonical_actor(self, instance: Any, actor: dict[str, Any]) -> dict[str, Any]:
        if actor["kind"] == "player":
            return _canonical(instance.get_character_sheet(actor["id"]))
        if actor["kind"] == "companion":
            return self._companion(instance, actor["id"]).get("ruleset_character") or {}
        raise CombatIntentError("item activation is not available to this actor")

    def _activation_payload(self, instance: Any, actor: dict[str, Any]) -> Any:
        if actor["kind"] == "player":
            return instance.get_character_sheet(actor["id"])
        return self._companion(instance, actor["id"])

    def _validate_item_activation(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], economy: dict[str, Any],
    ) -> None:
        if actor["kind"] not in {"player", "companion"}:
            raise CombatIntentError("item activation is not available to this actor")
        try:
            base_ref, _embedded = split_target(intent.get("item_ref"))
        except ItemTargetError as exc:
            raise CombatIntentError(str(exc)) from None
        item = self.bundle.get("item", item_definition_id(base_ref))
        if not isinstance(item, dict):
            raise CombatIntentError("item is not defined in the active bundle")
        form_mode = self._form_item_mode(instance, actor["actor_id"], base_ref)
        if form_mode == "merge":
            # merged 的含义就是"没有效果"，不是"在 UI 里藏起来"：连激活也不行。
            raise CombatIntentError(
                "that item has no effect while you are shape-shifted (merged)"
            )
        if form_mode == "drop":
            raise CombatIntentError(
                "that item was dropped when you shape-shifted"
            )
        try:
            declaration = validate_activation_declaration(item)
            maximum = validate_charges_declaration(item)
            consumable = validate_consumable_declaration(item)
            # 销毁判定在全部效果之后才掷骰；声明有误要在这里拒绝，
            # 不能等结算到一半才抛出。
            validate_destroy_declaration(item)
        except (ItemActivationError, ChargesError) as exc:
            raise CombatIntentError(str(exc)) from None
        if declaration is None:
            raise CombatIntentError("item cannot be activated")
        if consumable and actor["kind"] == "companion":
            # companion 还没有权威背包与原子扣件路径：在动作成本、充能和
            # consumed 事件之前拒绝，避免把 quantity 消耗留在玩家事件链之外。
            raise CombatIntentError(
                "companion consumable activation requires an authoritative backpack"
            )
        canonical = self._canonical_actor(instance, actor)
        payload = self._activation_payload(instance, actor)
        # Consumables are removed from the live inventory when the batch is
        # applied, so a consumable must prove an inventory instance here
        # instead of passing validation and failing after the roll.
        # 先解析实例再判停用：weapon_state 的状态按武器实例寻址（IT-26），
        # 不解析实例就分不清点亮的是不是这一把。
        try:
            instance_id, item_ref = resolve_owned_item_target(
                payload, canonical, intent.get("item_ref"),
                inventory_only=bool(consumable and actor["kind"] == "player"),
            )
        except ItemTargetError as exc:
            raise CombatIntentError(str(exc)) from None
        deactivate = activation_deactivate_declaration(declaration)
        active_condition = (
            activation_condition_is_active(
                actor.get("conditions"), item_ref, declaration,
                instance_id=instance_id,
            )
            if deactivate else ""
        )
        deactivating = bool(deactivate and active_condition)
        cost = str(deactivate["cost"]) if deactivating else declaration["cost"]
        if not slot_available(economy, cost):
            raise CombatIntentError(f"the {cost.replace('_', ' ')} has already been spent")
        # Quickened 的双向互斥都靠这一条：本回合只要施放过 1 环+ 法术（含免费
        # 施法与专长来源），就不能再 Quickened，也不能在被 Quickened 之后放。
        if (
            item_requires_attunement(self.bundle, item_ref)
            and instance_id not in attuned_instances(canonical)
        ):
            raise CombatIntentError("item requires attunement")
        if is_instance_broken(canonical, instance_id):
            raise CombatIntentError(t("rulesets.dnd2024.character.item_condition.item_broken", instance.language))
        if activation_requires_worn(declaration) and not owned_instance_is_worn(
            payload, canonical, instance_id, item_ref,
        ):
            raise CombatIntentError("item must be worn to activate")
        if (
            combat.get("status") == "active" and activation_requires_held(declaration)
            and target_for_instance(item_ref, instance_id) not in self.hands_for(combat, actor).values()
        ):
            raise CombatIntentError(t("rulesets.dnd2024.combat.engine.item_must_be_held", instance.language))
        if deactivating:
            selected, charge_cost = None, None
        else:
            try:
                # 选了哪条法术、哪条能不能放、这条要几充能：与动作坞问同一个函数。
                selected, charge_cost = resolve_item_activation(
                    declaration, intent, self.catalog.spell_effects,
                    branch_spells=branch_spell_ids(self.bundle),
                )
            except ItemActivationError as exc:
                raise CombatIntentError(str(exc)) from None
            self._validate_item_charges(maximum, charge_cost, canonical, instance_id)
        if selected is not None and condition_flags(
            self.catalog.conditions, actor.get("conditions") or {},
        )["blocks_spellcasting"]:
            raise CombatIntentError("you cannot cast spells until you finish a long rest")
        branch_entry = (
            adjudication_entry(self.bundle, str(selected.get("spell") or ""))
            if selected is not None else None
        )
        if isinstance(branch_entry, dict) and has_branch(branch_entry):
            try:
                validate_wish_item_cast(self, instance, combat, intent, actor, selected, branch_entry)
            except WishRefusal as exc:
                raise AdjudicationCombatRefusal(exc.code, exc.message) from None
            return
        if has_wish_keys(intent):
            raise AdjudicationCombatRefusal("wish_branch_not_allowed", "only branch spells take wish fields")
        raw_target = intent.get("target_id")
        if raw_target is not None and not isinstance(raw_target, str):
            raise CombatIntentError("target_id must be a string")
        target_id = str(raw_target or actor["actor_id"])
        if declaration["target"] == "self" and target_id != actor["actor_id"]:
            raise CombatIntentError("this item can only target its user")
        target = self._actor_view(instance, combat, target_id)
        if "dead" in (target.get("conditions") or {}):
            raise CombatIntentError("item cannot target a dead actor")
        if selected is not None:
            self._validate_item_spell_target(instance, combat, actor, target_id, selected, intent)
            return
        if str((declaration.get("effect") or {}).get("mode") or "") in ACTIVATION_SAVE_MODES:
            validate_item_save_target(
                self, instance, combat, actor, declaration,
                target_id=target_id, explicit_target=bool(raw_target),
                intent=intent,
            )
            return
        if target["kind"] not in {"player", "companion"}:
            raise CombatIntentError("item targets a party member or the user")
        if str(target.get("side") or "") != str(actor.get("side") or ""):
            raise CombatIntentError("item targets a party member or the user")
        distance = self._distance(combat, actor["actor_id"], target_id)
        if distance > 5:
            raise CombatIntentError(f"ally is out of item range ({distance} > 5 feet)")
