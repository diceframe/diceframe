"""What an actor may do next: intents, forms, items, and the automatic pick."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Mapping
from src.engine.player_control import is_ai_controlled
from src.rulesets.dnd2024.items.composition import resolve_weapon_profile
from .equipment_view import equipped_base_ref, weapon_identity
from src.rulesets.dnd2024.features.attack_declarations import (
    cunning_strike_capacity,
    cunning_strike_options,
    sneak_attack_dice_count,
)
from src.rulesets.dnd2024.features import CombatCapabilityView, FeatureCapability
from src.rulesets.dnd2024.features.resources import resource_state
from .pact_conjure import conjure_weapon_options
from src.rulesets.dnd2024.forms import bootstrap_known_forms
from src.rulesets.dnd2024.spells.font_of_magic import declaring_class_level
from . import apex, spatial
from .summoning import summon_owner_actor_id, turn_intents_visible_to
from .summon_command import forced_automatic_intent, locked_summon_rows
from .capability_projection import project_capability_action
from .item_dock import project_item_activation_rows
from .terrain import diagonal_mode
from .weapon_masteries import WEAPON_MASTERY_FEATURE_ID, cleave_grant, nick_active
from .check_modes import (
    HUNTERS_MARK_REF,
    action_pool_available,
    condition_flags,
    mark_find_sources,
    owned_mark,
    sense_declarations,
)
from .check_windows import CHECK_WINDOW_DECISION, DAMAGE_WINDOW_DECISION, LUCKY_RESOURCE
from .clockwork_devices import clockwork_function_options
from .heroic_windows import legacy_check_window_decision, legacy_reroll_surface
from .chain_familiar import familiar_attack_row
from .granted_actions import granted_action_rows
from .triggered_attacks import granted_attack_rows, prepare_rampage_entry
from .primitives import (
    OPPORTUNITY_ATTACK_DECISION,
    SAVE_ACTION_MAX_TARGETS,
    SPECIES_DAMAGE_REACTION_DECISION,
    TRIGGER_WINDOW_DECISION,
    slot_available,
    CombatIntentError,
    action_available_in_form,
    actor_kind as _actor_kind,
    actor_side as _actor_side,
    auto_escape_for,
    canonical as _canonical,
    condition_escapes,
    player_actor as _player_actor,
    stand_up_declaration,
)
from .validation_move_grant import move_grant_distance
from .targeting import (
    AreaCandidate,
    area_candidates_for_effect,
    area_placements_for_effect,
    area_sides,
    placement_fields,
    ranked_area_candidates,
    safe_area_candidates,
    spell_slot_for,
    takes_chosen_targets,
)
from .area_settlement import anchored_on_target
from .attachments import attached_attacks, attachment_of, attachment_rows, filter_attached_attacks
from .swallows import automatic_swallow_intent, fill_swallow_entry, swallow_escape_rows
from .range_scope import attach_range_scopes
from .enemy_spellcasting_view import enemy_spellcasting_rows
from .enemy_spellcasting_ai import automatic_enemy_spellcasting
from .legendary_window_view import legendary_window_rows
from .legendary_action_ai import automatic_legendary_action
from .teleport_projection import attach_teleport_rows, companion_candidates
from .spell_origin import cast_origins
from .readiness import required_encounter_player_ids
from .hit_triggers import HIT_TRIGGER_DECISION
from .reaction_spells import COUNTER_SPELL_DECISION, HIT_REACTION_DECISION
from .spell_healing import (
    POWER_WORD_HEAL_DECISION,
    automatic_power_word_heal_intent,
)
from .legendary_resistance import LEGENDARY_RESISTANCE_DECISION
from .availability_helpers import companion_healing_options, usable_enemy_attacks
from .multiattack_parts import (
    multiattack_damage_type_rows, multiattack_part_usage_keys,
    multiattack_usage_blocked, usable_pool_attack_ids,
)
from .spellcasting_intent import spell_choice_payload
from .visibility import gm_pending_decisions, public_pending_decisions
from .trigger_window_flow import automatic_trigger_window_intent

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from src.rulesets.dnd2024.features import Dnd2024ClassFeatureResolver
    from src.rulesets.dnd2024.combat.catalog import Dnd2024CombatCatalog
    from src.rulesets.dnd2024.spells.catalog import Dnd2024SpellCatalog
    from src.rulesets.dnd2024.play.contracts import EncounterAccess
    from src.rulesets.bundle import LoadedRulesetBundle


class CombatAvailabilityMixin:
    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by the combat engine and its other mixins; no runtime state.
        def _light_extra_attack_rows(self, instance: Any, actor: dict[str, Any], combat: dict[str, Any], economy: dict[str, Any], version: int) -> list[dict[str, Any]]: ...
        def _land_feature_actions(self, instance: Any, combat: dict[str, Any], actor_id: str, actor: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _ai_player_automatic_intent(self, instance: Any, combat: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]: ...
        def _capability_targets(self, capability: Any, instance: Any, combat: dict[str, Any], actor_id: str, *, include_self: bool = False) -> list[dict[str, Any]]: ...
        def _wild_shape_form_options(self, instance: Any, actor: dict[str, Any]) -> list[dict[str, Any]]: ...
        @staticmethod
        def _action_usage(actor: dict[str, Any], action_id: str) -> dict[str, Any]: ...
        def _activation_payload(self, instance: Any, actor: dict[str, Any]) -> Any: ...
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _effective_conditions(
            self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        ) -> dict[str, Any]: ...
        def _all_targets(self, instance: Any, combat: dict[str, Any]) -> list[dict[str, Any]]: ...
        def _automatic_check_window(
            self, instance: Any, combat: dict[str, Any], decision: dict[str, Any], version: int,
        ) -> dict[str, Any] | None: ...
        def _automatic_damage_window(
            self, instance: Any, combat: dict[str, Any], decision: dict[str, Any], version: int,
        ) -> dict[str, Any] | None: ...
        def _automatic_species_damage_reaction(
            self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
            version: int,
        ) -> dict[str, Any] | None: ...
        def _automatic_hit_reaction(
            self, instance: Any, combat: dict[str, Any], decision: dict[str, Any], version: int,
        ) -> dict[str, Any] | None: ...
        def _automatic_hit_trigger(
            self, instance: Any, combat: dict[str, Any], decision: dict[str, Any],
            version: int,
        ) -> dict[str, Any] | None: ...
        def _available_attacks(self, actor: dict[str, Any]) -> list[dict[str, Any]]: ...
        def hands_for(self, combat: dict[str, Any], actor: dict[str, Any]) -> dict[str, Any]: ...
        def _available_spells(
            self, instance: Any, actor: dict[str, Any], economy: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _canonical_actor(self, instance: Any, actor: dict[str, Any]) -> dict[str, Any]: ...
        def _class_resource_current(self, character: dict[str, Any], resource_id: str) -> int: ...
        @staticmethod
        def _current_actor(combat: dict[str, Any]) -> str: ...
        @staticmethod
        def _is_heroic_transfer_decision(item: Any) -> bool: ...
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        def _feature_combat_capabilities(
            self, actor: dict[str, Any], economy: dict[str, Any],
            *, include_unavailable: bool = False,
        ) -> tuple[CombatCapabilityView, ...]: ...
        # S0-SP7：capability 的第二个来源（法术的专注实例）。投影与校验问
        # 同一个谓词，所以这两个方法一起声明，不各自去问特性目录。
        def _declared_capability(
            self, actor: dict[str, Any], capability_id: str,
        ) -> FeatureCapability | None: ...
        def _spell_repeat_views(
            self, actor: dict[str, Any], economy: dict[str, Any],
            *, include_unavailable: bool = False, language: str = "",
        ) -> tuple[CombatCapabilityView, ...]: ...
        def _construct_views(self, actor: dict[str, Any], economy: dict[str, Any], *, include_unavailable: bool = False) -> tuple[CombatCapabilityView, ...]: ...
        def _device_views(
            self, actor: dict[str, Any], economy: dict[str, Any],
            *, include_unavailable: bool = False, language: str = "",
        ) -> tuple[CombatCapabilityView, ...]: ...
        @staticmethod
        def _feature_used_this_turn(
            combat: dict[str, Any], actor_id: str, feature_id: str,
        ) -> bool: ...
        def _form_item_mode(
            self, instance: Any, actor_id: str, item_ref: str,
        ) -> str: ...
        def _bondable_instances(
            self, instance: Any, actor: dict[str, Any],
        ) -> list[dict[str, Any]]: ...
        def _hostile_targets(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> list[dict[str, Any]]: ...
        @staticmethod
        def _position(combat: dict[str, Any], actor_id: str) -> int: ...
        def _self_restoration_choice(
            self, actor: dict[str, Any],
        ) -> tuple[str, frozenset[str]] | None: ...
        def _statblock_by_ref(self, form_ref: str) -> dict[str, Any] | None: ...
        @staticmethod
        def _turn_decision_error(combat: dict[str, Any], intent_type: str) -> str: ...
        def _validate(self, instance: Any, intent: dict[str, Any]) -> None: ...
        def _window_pool_available(
            self, instance: Any, actor_id: str, resource_id: str,
        ) -> bool: ...
        bundle: LoadedRulesetBundle
        catalog: Dnd2024CombatCatalog
        encounter_access: EncounterAccess
        features: Dnd2024ClassFeatureResolver
        def hide_preconditions(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> dict[str, Any]: ...
        def initialize_state(self, instance: Any) -> dict[str, Any]: ...
        def read_state(self, instance: Any) -> dict[str, Any]: ...
        spells: Dnd2024SpellCatalog
        @staticmethod
        def stand_up_cost(
            actor: dict[str, Any], declared: dict[str, Any], *, speed: int | None = None,
        ) -> int: ...

    def _available_class_capabilities(
        self, actor: dict[str, Any], economy: dict[str, Any],
        *, include_unavailable: bool = False, language: str = "",
    ) -> tuple[CombatCapabilityView, ...]:
        """Feature capabilities with the actor's live conditions applied.

        A capability that requires a condition the actor does not hold, or that
        forbids one the actor currently holds, is never offered: Rage cannot be
        re-entered while raging, and Sustain Rage is meaningless outside it.
        """

        views = (
            *self._feature_combat_capabilities(
                actor, economy, include_unavailable=include_unavailable,
            ),
            # S0-SP7：法术也是 capability 的一个来源。它随专注实例生灭，
            # 所以与职业能力进同一张候选表，而不是另开一个面板。
            *self._spell_repeat_views(
                actor, economy, include_unavailable=include_unavailable,
                language=language,
            ),
            *self._construct_views(actor, economy, include_unavailable=include_unavailable),
            *self._device_views(
                actor, economy, include_unavailable=include_unavailable,
                language=language,
            ),
        )
        if not views:
            return views
        conditions = actor.get("conditions") or {}
        usable: list[CombatCapabilityView] = []
        for view in views:
            capability = self._declared_capability(actor, view.id)
            if capability is None:
                continue
            if (
                capability.requires_condition
                and capability.requires_condition not in conditions
            ):
                continue
            if (
                capability.forbidden_condition
                and capability.forbidden_condition in conditions
            ):
                continue
            # 同一回合第二次使用：与被 requires/forbidden_condition 过滤的能力
            # 同等处理——不出现在可用列表，伪造请求也走同一条拒绝。
            #
            # 两个来源都读：``<id>_used`` 是 handler 自己写的旧标记（Action
            # Surge 的 economy 沿用至今），``capabilities_used`` 是通道为每一条
            # ``once_per_turn`` 声明记的账，不需要 handler 配合。
            if capability.once_per_turn and (
                economy.get(f"{capability.id}_used")
                or capability.id in (economy.get("capabilities_used") or ())
            ):
                continue
            usable.append(view)
        return tuple(usable)

    def _capability_payload(
        self, capability: Any, instance: Any, actor: dict[str, Any],
    ) -> dict[str, Any] | None:
        """The candidate values for a capability's payload, or ``None``.

        The declaration names the payload kind; the *candidates* are runtime
        facts (which beasts this druid knows, which slots are unspent, how many
        uses are left).  Shipping them with the projection is what keeps a
        client from inventing a value the server would only reject later.
        """

        kind = str(capability.payload_kind or "")
        field = str(capability.payload_field or "")
        if kind == "form":
            options = self._wild_shape_form_options(instance, actor)
            return {"kind": kind, "field": field, "options": options} if options else None
        if kind == "slot_level":
            character = self._capability_character(instance, actor)
            slots = (
                (character.get("spellcasting") or {}).get("class") or {}
            ).get("slots_current") or {}
            levels = sorted(
                int(level) for level, count in slots.items()
                if str(level).isdigit() and int(count or 0) > 0
            )
            return (
                {"kind": kind, "field": field, "options": levels} if levels else None
            )
        if kind == "item":
            # Pact of the Blade：候选是"你装备着、能当契约刃"的每一个实例；
            # 同款两件各自是一条可区分的选项。
            bondable = self._bondable_instances(instance, actor)
            return (
                {"kind": kind, "field": field, "options": bondable}
                if bondable else None
            )
        if kind == "weapon":
            # S0-F34e：conjure 支路的候选是武器种类，不是已拥有实例。
            options = conjure_weapon_options(self.catalog, self.bundle)
            return (
                {"kind": kind, "field": field, "options": options}
                if options else None
            )
        if kind == "device_function":
            options = clockwork_function_options(
                str(getattr(instance, "language", "") or ""),
            )
            return (
                {"kind": kind, "field": field, "options": options}
                if options else None
            )
        if kind == "uses":
            character = self._capability_character(instance, actor)
            current = int(
                (resource_state(character, "wild_shape") or {}).get("current", 0) or 0
            )
            ceiling = int(capability.payload_limit or 0)
            top = min(current, ceiling) if ceiling else current
            return (
                {"kind": kind, "field": field, "options": list(range(1, top + 1))}
                if top >= 1 else None
            )
        return None

    def _capability_character(self, instance: Any, actor: dict[str, Any]) -> dict[str, Any]:
        _kind, raw_id = _actor_kind(str(actor.get("actor_id") or ""))
        return _canonical(instance.get_character_sheet(raw_id))

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        state = self.read_state(instance)
        combat = state["combat"]
        version = int(state["version"])
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        viewer_is_gm = actor_id == gm_uid
        if combat.get("status") != "active":
            actions: list[dict[str, Any]] = []
            request = state.get("encounter_request")
            # `request` 是那条待确认的请求；没有待确认的就是 None。
            if isinstance(request, dict) and request.get("status") != "pending":
                request = None
            if viewer_is_gm and request is not None:
                # 撤销入口跟着请求一起出现、一起消失：请求在等 GM 点头，也得让
                # GM 摇得了头。它不看 can_start——剧情不让开打的那一步，一个
                # 待确认的请求同样该能被撤掉，否则它会把后面的请求一直堵住。
                actions.append({
                    "type": "encounter.dismiss", "label": "Dismiss encounter",
                    "expected_version": version,
                })
            required_ids = set(required_encounter_player_ids(instance))
            if request is not None and actor_id in required_ids:
                ready_ids = {
                    str(item) for item in request.get("ready_player_ids") or [] if str(item)
                }
                ready = actor_id in ready_ids
                actions.append({
                    "type": "encounter.unready" if ready else "encounter.ready",
                    "label": "Cancel ready" if ready else "Ready",
                    "expected_version": version,
                })
            if actor_id != gm_uid or not self.encounter_access.can_start:
                return actions
            guided_preset_id = (
                self.encounter_access.encounter_preset_id
                if self.encounter_access.mode == "story"
                else ""
            )
            action = {
                "type": "combat.start", "label": "Start combat", "expected_version": version,
                "requires": ["encounter_preset_id"] if guided_preset_id else ["enemies"],
            }
            if guided_preset_id:
                action["encounter_preset_id"] = guided_preset_id
                action["encounter_instance_id"] = self.encounter_access.encounter_instance_id
            actions.append(action)
            return actions
        communication = [{
            "type": "combat.message", "label": "Combat message",
            "expected_version": version,
        }] if actor_id in instance.players else []
        gm_end_combat = (
            [{"type": "combat.end", "label": "End combat", "expected_version": version}]
            if viewer_is_gm
            else []
        )
        current = self._current_actor(combat)
        # 被命中时的反应法术（护盾术）与掷后检定窗口通常出现在敌人回合：
        # 防守方/窗口主人不必是当前行动者。
        reactions = [
            item for item in combat.get("pending_decisions", [])
            if item.get("kind") in {
                HIT_REACTION_DECISION, CHECK_WINDOW_DECISION, DAMAGE_WINDOW_DECISION,
                POWER_WORD_HEAL_DECISION,
                SPECIES_DAMAGE_REACTION_DECISION,
                TRIGGER_WINDOW_DECISION,
            } and item.get("assigned_to") == actor_id
            and not (item.get("kind") == TRIGGER_WINDOW_DECISION and is_ai_controlled(instance, actor_id))
        ]
        if reactions:
            return [*communication, {
                "type": "decision.resolve", "label": "Reaction spell",
                "expected_version": version,
                "decisions": public_pending_decisions(
                    reactions, viewer_id=actor_id, viewer_is_gm=viewer_is_gm,
                ),
            }, *gm_end_combat]
        if actor_id == gm_uid:
            # 反制/机会攻击等决策指派给 GM，可能出现在非自身回合（例如
            # 敌方回合触发反制窗口）。不能因“不是当前玩家”而对真实 GM 隐藏。
            gm_pending = [
                item for item in gm_pending_decisions(instance, combat, actor_id)
                if not self._is_heroic_transfer_decision(item)
            ]
            if gm_pending:
                return [*communication, {
                    "type": "decision.resolve", "label": "Resolve reaction",
                    "expected_version": version,
                    "decisions": public_pending_decisions(
                        gm_pending, viewer_id=actor_id, viewer_is_gm=viewer_is_gm,
                    ),
                }, *gm_end_combat]
        legendary_window = combat.get("legendary_window")
        if isinstance(legendary_window, dict):
            if not viewer_is_gm:
                return communication
            if (
                str(legendary_window.get("phase") or "choosing") != "choosing"
                or any(
                    not self._is_heroic_transfer_decision(item)
                    for item in (combat.get("pending_decisions") or [])
                )
            ):
                return [*communication, *gm_end_combat]
            return [
                *communication,
                *legendary_window_rows(
                    self, instance, combat, legendary_window, version=version,
                ),
                *gm_end_combat,
            ]
        if current.startswith("enemy:") and not viewer_is_gm:
            return communication
        requested = _player_actor(actor_id)
        if not turn_intents_visible_to(instance, current, requested, viewer_is_gm):
            return [*communication, *gm_end_combat]
        pending = [
            item for item in combat.get("pending_decisions", [])
            if item.get("assigned_to") == actor_id and not self._is_heroic_transfer_decision(item)
        ]
        if pending:
            # 命中触发窗口（hit_trigger）与其它待决窗口一样经 decision.resolve
            # 结算：候选与成本都在决策的公开投影里，不再另附 cast_spell 动作。
            return [*communication, {
                "type": "decision.resolve", "label": "Resolve reaction",
                "expected_version": version,
                "decisions": public_pending_decisions(
                    pending, viewer_id=actor_id, viewer_is_gm=viewer_is_gm,
                ),
            }, *gm_end_combat]
        if self._turn_decision_error(combat, "end_turn"):
            return [*communication, *gm_end_combat]
        actor = self._actor_view(instance, combat, current)
        end_turn_entry: dict[str, Any] = {
            "type": "end_turn", "label": "End turn", "actor_id": current,
            "expected_version": version,
        }
        if (locked := locked_summon_rows(self, instance, current, version)) is not None:
            return [*communication, *locked, *gm_end_combat]
        if "dead" in actor["conditions"]:
            return [*communication, end_turn_entry, *gm_end_combat]
        if actor["hp"] <= 0 and actor["kind"] == "player":
            if "stable" in actor["conditions"]:
                return [*communication, end_turn_entry, *gm_end_combat]
            return [*communication, {
                "type": "death_save", "label": "Death saving throw",
                "expected_version": version, "actor_id": current,
                "lucky_advantage_available": self._window_pool_available(
                    instance, current, LUCKY_RESOURCE,
                ),
            }, *gm_end_combat]
        economy = combat.get("economy", {})
        actions: list[dict[str, Any]] = []  # type: ignore[no-redef]
        # Light 追加攻击花的是附赠动作，所以它**不**受"动作是否已花"影响；
        # 放进下面的动作门禁里会让它永远不出现（动作先被普通攻击用掉）。
        actions.extend(
            self._light_extra_attack_rows(instance, actor, combat, economy, version)
        )
        cleave_row = self._cleave_row(instance, actor, combat, version)
        if cleave_row:
            actions.append(cleave_row)
        actions.extend(granted_attack_rows(self, instance, combat, actor, version))
        has_action = (
            action_pool_available(economy, "action", "attack")
            or int(economy.get("attacks_remaining", 0) or 0) > 0
        )
        if has_action:
            weapons = attached_attacks(self, combat, actor) if actor.get("can_attack", True) else []
            # GAP-104：充能/每日限次的攻击耗尽后不再出现在攻击候选里，
            # 与 save_action 用尽即隐藏同一口径。
            weapons = [
                weapon for weapon in weapons
                if not weapon.get("usage_limits")
                or self._action_usage(actor, str(weapon.get("id") or ""))["available"]
            ]
            if weapons:
                actions.append({
                    "type": "attack", "label": "Attack", "actor_id": current,
                    "expected_version": version, "weapons": weapons,
                    "targets": self._hostile_targets(instance, combat, current),
                    "lucky_advantage_available": self._window_pool_available(
                        instance, current, LUCKY_RESOURCE,
                    ),
                    **self._attack_state_options(actor, combat),
                })
            familiar_row = familiar_attack_row(self, instance, combat, actor, economy, version)
            if familiar_row:
                actions.append(familiar_row)
            hide_gate = self.hide_preconditions(instance, combat, current)
            actions.extend([
                {"type": "dash", "label": "Dash", "actor_id": current, "expected_version": version},
                {"type": "dodge", "label": "Dodge", "actor_id": current, "expected_version": version},
                {"type": "disengage", "label": "Disengage", "actor_id": current, "expected_version": version},
                {
                    "type": "hide", "label": "Hide", "actor_id": current,
                    "expected_version": version,
                    "available": bool(hide_gate["allowed"]),
                    "unavailable_reason": str(hide_gate["reason"]),
                },
            ])
            adjacent_downed = [
                target for target in self._all_targets(instance, combat)
                if target["kind"] == actor["kind"] and target["hp"] <= 0
                and not target["is_dead"]
                and self._distance(combat, current, target["actor_id"]) <= 5
            ]
            if adjacent_downed:
                actions.append({
                    "type": "stabilize", "label": "Stabilize", "actor_id": current,
                    "expected_version": version, "targets": adjacent_downed,
                })
        # S0-SP10：状态授予的动词（法术给的附赠动作 Dash）。与 stat block 的
        # 转换行同形，翻译逻辑在 `granted_actions` 里，因为它不持有引擎状态。
        actions.extend(granted_action_rows(
            self.catalog, actor, current=current, version=version, economy=economy,
            hide_gate=lambda: self.hide_preconditions(instance, combat, current),
        ))
        if actor["kind"] in {"enemy", "summon"}:
            targets = self._hostile_targets(instance, combat, current)
            for declaration in actor.get("actions") or []:
                if not isinstance(declaration, dict):
                    continue
                kind = str(declaration.get("kind") or "")
                action_id = str(declaration.get("id") or "")
                if not action_id or kind not in {
                    "multiattack", "save_action", "form_change", "grant_move",
                    "convert_action", "swallow", "teleport", "rampage",
                }:
                    continue
                if actor.get("can_attack") is False and kind == "multiattack":
                    continue
                if not action_available_in_form(declaration, actor.get("form")):
                    continue
                if kind in {"save_action", "convert_action", "teleport", "rampage"} and not self._action_usage(actor, action_id)["available"]:
                    continue
                # S0-MM9A：成本是声明的一部分，按动作/附赠动作各自门禁；主动作已花后
                # 附赠动作仍必须可见，附赠动作耗尽后则隐藏。
                action_cost = str(declaration.get("cost") or "action")
                if action_cost == "bonus_action":
                    if int(economy.get("bonus_action", 0) or 0) < 1:
                        continue
                elif not has_action:
                    continue
                if kind == "multiattack" and multiattack_usage_blocked(declaration, actor):
                    continue
                if kind == "convert_action":
                    # S0-MM10A：一次能力授予几个动词就列几条，type 用客户端真能发的
                    # 那个动词（不是 convert_action）。选中的永远是"哪一个动作"，
                    # 成本写在 action_id 指向的声明里。
                    for verb in declaration.get("grants") or []:
                        converted: dict[str, Any] = {
                            "type": str(verb),
                            "label": str(declaration.get("name") or action_id),
                            "actor_id": current,
                            "expected_version": version,
                            "action_id": action_id,
                            **({"cost": action_cost} if action_cost != "action" else {}),
                        }
                        if str(verb) == "hide":
                            # 转换不改变 Hide 的前提：没有遮蔽/掩护照样不可用。
                            gate = self.hide_preconditions(instance, combat, current)
                            converted["available"] = bool(gate["allowed"])
                            converted["unavailable_reason"] = str(gate["reason"])
                        actions.append(converted)
                    continue
                entry_type = (
                    "form.change" if kind == "form_change"
                    else "move" if kind == "grant_move"
                    else kind
                )
                entry: dict[str, Any] = {
                    "type": entry_type,
                    "label": str(declaration.get("name") or action_id),
                    "actor_id": current,
                    "expected_version": version,
                    "action_id": action_id,
                    "targets": targets,
                    **({"cost": action_cost} if action_cost != "action" else {}),
                }
                if kind == "swallow": fill_swallow_entry(combat, actor, declaration, entry)
                if kind == "rampage":
                    if not prepare_rampage_entry(
                        entry, declaration, combat, actor, self.catalog.conditions,
                    ):
                        continue
                if kind == "grant_move":
                    # 位移动作不是"换个目标"：界面要知道走多远、扣多少、引不引发借机攻击。
                    granted = move_grant_distance(
                        declaration, int(economy.get("speed", 0) or 0),
                    )
                    entry["targets"] = []
                    entry["distance_ft"] = granted
                    entry["provokes"] = declaration.get("provokes", True) is not False
                    if declaration.get("cost_feet") is not None:
                        entry["cost_feet"] = int(declaration["cost_feet"])
                    if declaration.get("toward") is not None:
                        entry["toward"] = str(declaration["toward"])
                if kind == "form_change":
                    # 形态切换没有目标，只有"变成什么"：投影出可选形态与当前
                    # 形态，界面不该自己去比对 id。
                    entry["forms"] = [
                        {
                            "id": str(row.get("id") or ""),
                            "size": str(row.get("size") or ""),
                            **({"speeds": dict(row["speeds"])} if row.get("speeds") else {}),
                        }
                        for row in declaration.get("forms") or []
                        if isinstance(row, dict)
                    ]
                    active_form = actor.get("form")
                    entry["current_form"] = (
                        str(active_form.get("form_id") or "")
                        if isinstance(active_form, dict) else ""
                    )
                    entry["targets"] = []
                if kind == "teleport":
                    entry["targets"] = []
                    entry["distance_ft"] = int(
                        (declaration.get("distance") or {}).get("feet") or 0,
                    )
                    if declaration.get("willing_ally_within_ft") is not None:
                        within = int(declaration["willing_ally_within_ft"])
                        entry["willing_ally_within_ft"] = within
                        entry["targets"] = companion_candidates(
                            combat, actor, {"companions": {"within_ft": within}},
                            roster=[
                                str(t["actor_id"])
                                for t in self._all_targets(instance, combat)
                            ],
                            view_of=lambda tid: self._actor_view(instance, combat, tid),
                        )
                if kind == "save_action":
                    excluded = [
                        str(code) for code in declaration.get("exclude_conditions") or ()
                        if str(code)
                    ]
                    required = [
                        str(code)
                        for code in declaration.get("requires_target_conditions") or ()
                        if str(code)
                    ]
                    if excluded or required:
                        # 投影和校验读同一份有效条件：已被同类效果命中的目标不能
                        # 出现在候选里，缺少前提条件的目标也一样。
                        def _allows(candidate: dict[str, Any]) -> bool:
                            conditions = self._effective_conditions(
                                instance, combat,
                                self._actor_view(instance, combat, str(candidate["actor_id"])),
                            )
                            return not any(
                                code in conditions for code in excluded
                            ) and all(code in conditions for code in required)

                        entry["targets"] = [
                            candidate for candidate in entry["targets"]
                            if _allows(candidate)
                        ]
                if kind == "save_action" and declaration.get("area") is not None:
                    # S0-MM8e：区域动作能一次点名多个目标，界面要知道这件事，
                    # 否则它只能照着"一次一个"去发意图。
                    entry["area"] = dict(declaration["area"])
                    entry["max_targets"] = SAVE_ACTION_MAX_TARGETS
                pool = declaration.get("pool")
                if isinstance(pool, dict):
                    # 面板要能渲染"从这几把里挑 N 次"，所以把池本身投影出去，
                    # 而不是让前端从 description 里猜。
                    names = {
                        str(item.get("id") or ""): str(item.get("name") or "")
                        for item in actor.get("attacks") or []
                        if isinstance(item, dict)
                    }
                    entry["pool"] = {
                        "attacks": [
                            {"id": attack_id, "name": names.get(attack_id, attack_id)}
                            for attack_id in usable_pool_attack_ids(pool, actor)
                        ],
                        "count": int(pool.get("count") or 0),
                        **({"at_least": pool["at_least"]} if pool.get("at_least") else {}),
                        **({"at_most": pool["at_most"]} if pool.get("at_most") else {}),
                    }
                choices = declaration.get("choice")
                if isinstance(choices, list):
                    entry["choice_ids"] = [
                        str(row.get("label") or "")
                        for row in choices
                        if isinstance(row, dict) and str(row.get("label") or "")
                    ]
                    # S0-MM8f：分支里若含一个已经用尽的动作（充能/日限），
                    # 那个分支现在就是不可选的。不投影的话界面会把它列成
                    # 可选，玩家选了之后才被结算层静默跳过。
                    blocked = [
                        str(row.get("label") or "")
                        for row in choices
                        if isinstance(row, dict)
                        and any(
                            not self._action_usage(actor, key)["available"]
                            for part in row.get("parts") or []
                            if isinstance(part, dict)
                            for key in multiattack_part_usage_keys(part)
                        )
                    ]
                    if blocked:
                        entry["unavailable_choice_ids"] = blocked
                if kind == "multiattack":
                    entry.update(multiattack_damage_type_rows(declaration, self.catalog.spell_effects))
                actions.append(entry)
        if actor["kind"] == "enemy":
            actions.extend(enemy_spellcasting_rows(
                self, instance, combat, actor, economy, version=version,
            ))
        spells = self._available_spells(instance, actor, economy)
        # 当前标记与"能不能转移"由服务端给出：客户端不该自己从专注里推断
        # "这个目标归零了没有"。这条入口不能跟着 ``spells`` 一起消失：免费
        # 次数与法术位都花光之后，转移标记仍是一次合法提交，而过去只有在
        # 还有法术可放时才投影这一行（S0-F18 §4.1.7）。
        mark = self._hunters_mark_state(instance, combat, actor)
        if spells or bool(mark and mark.get("can_retarget")):
            entry: dict[str, Any] = {  # type: ignore[no-redef]
                "type": "cast_spell", "label": "Cast a spell", "actor_id": current,
                "expected_version": version, "spells": spells,
                "targets": self._all_targets(instance, combat),
            }
            if mark is not None:
                entry["hunters_mark"] = mark
            senses = sense_declarations(self, actor)
            if senses:
                entry["senses"] = senses
            origins = cast_origins(self, instance, combat, actor)
            if origins:
                entry["origins"] = origins
            actions.append(entry)
        items = self._available_item_activations(instance, combat, actor, economy)
        if items:
            has_branch_item = any(
                any(s.get("branches") for s in (row.get("spells") or ()))
                for row in items
            )
            if has_branch_item:
                targets = self._all_targets(instance, combat)
            else:
                targets = self._party_targets(instance, combat)
                if any(str(row.get("target")) == "creature" for row in items):
                    # ``creature`` 的物品（魔杖打敌人）需要一份含敌人的候选表；
                    # 一条动作只有一份 ``targets``，所以名单放宽到"敌人也在里面"，
                    # 具体哪个物品能选谁由前端按 ``target`` 收窄，服务端校验仍是权威。
                    targets = targets + self._hostile_targets(instance, combat, current)
            actions.append({
                "type": "activate_item", "label": "Use an item", "actor_id": current,
                "expected_version": version, "items": items,
                "targets": targets,
            })
        # 职业特性提供的战斗能力（v1: Monk 的附赠徒手打击 / 疾风连击 /
        # 坚强防御 / 疾步如风）。服务端只暴露当前真实可用的 capability，因此
        # 不会出现空的「附赠动作」入口；按钮自带成本与目标要求。
        #
        # 失能者一条都不给：校验层把 class_capability 整体算作"动作"，摆出来
        # 就是一条按下去必被拒的按钮（Wild Shape 的入口以前单独判过这件事）。
        incapacitated = condition_flags(
            self.catalog.conditions, actor.get("conditions") or {},
        )["incapacitated"]
        offered_capabilities = (
            () if incapacitated else self._available_class_capabilities(
                actor, economy,
                language=str(getattr(instance, "language", "") or ""),
            )
        )
        for capability in offered_capabilities:
            # 同一行能力投影也供 field 入口使用，避免两处各自解释 payload /
            # 区域 / 形态前置，导致一个面板能点、另一个点了被拒。
            capability_entry = project_capability_action(
                self, capability, instance=instance, combat=combat,
                actor=actor, actor_id=current, version=version,
            )
            if capability_entry is None:
                continue
            actions.append(capability_entry)
        actions.extend(self._land_feature_actions(instance, combat, current, actor))
        if int(economy.get("movement", 0) or 0) > 0 and attachment_of(combat, current) is None:
            actions.append({
                "type": "move", "label": "Move", "actor_id": current,
                "expected_version": version, "movement_remaining": economy["movement"],
                # 预算与"这个预算买几尺"必须同源：面板据此画可达格，不再自己猜。
                "diagonal_mode": diagonal_mode(instance),
                "diagonal_steps": int(economy.get("diagonal_steps", 0) or 0),
            })
        # 挣脱与起身都是"从状态里长出来的动作"：面板不该自己推断能不能用、
        # 需要多少成本，所以两条入口都由注册表 + 实例现算。
        for escape in condition_escapes(self.catalog.conditions, actor["conditions"]):
            action = {
                "type": "escape", "label": "Escape", "actor_id": current,
                "expected_version": version,
                "condition": escape["condition"],
                "checks": escape["checks"],
                "cost": escape["cost"],
                "available": int(economy.get(escape["cost"], 0) or 0) > 0,
            }
            if escape["escape_dc"] is not None:
                action["escape_dc"] = escape["escape_dc"]
            grant = auto_escape_for(
                self.catalog.conditions, actor["conditions"],
                escape["condition"], actor["conditions"].get(escape["condition"]),
            )
            if grant is not None:
                action.update({
                    "cost": "movement", "movement_cost": grant["movement_ft"],
                    "auto_escape": grant["condition"],
                    "available": int(economy.get("movement", 0) or 0) >= grant["movement_ft"],
                })
            actions.append(action)
        actions.extend(attachment_rows(self, combat, actor, current, version, economy))
        actions.extend(swallow_escape_rows(combat, actor, current, version, economy))
        stand_up = stand_up_declaration(self.catalog.conditions, actor["conditions"])
        if stand_up is not None:
            effective_speed = economy.get("speed")
            cost = self.stand_up_cost(
                actor, stand_up,
                speed=int(effective_speed) if isinstance(effective_speed, int) else None,
            )
            actions.append({
                "type": "stand_up", "label": "Stand up", "actor_id": current,
                "expected_version": version,
                "condition": stand_up["condition"],
                "movement_cost": cost,
                "available": int(economy.get("movement", 0) or 0) >= cost,
            })
        # 回合末移除是一个"可选"越项：面板必须能看出可移除哪几项，否则
        # 玩家只能靠猜该传什么值；候选来自声明白名单与当前实有条件，服务端
        # 在 intent 边界仍会重验同一份事实。
        choice = self._self_restoration_choice(actor)
        if choice is not None:
            _feature_id, removable = choice
            options = sorted(
                code for code in (actor.get("conditions") or {}) if code in removable
            )
            if options:
                end_turn_entry["self_restoration_options"] = options
        actions.append(end_turn_entry)
        if actor_id == gm_uid:
            actions.append({
                "type": "combat.end", "label": "End combat", "expected_version": version,
            })
        scoped = attach_range_scopes(combat, actor, actions, self.catalog.spell_effects)
        return [
            *communication,
            *attach_teleport_rows(
                combat, actor, scoped, self.catalog.spell_effects,
                roster=[str(t["actor_id"]) for t in self._all_targets(instance, combat)],
                view_of=lambda target_id: self._actor_view(instance, combat, target_id),
            ),
        ]

    def _hunters_mark_state(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
    ) -> dict[str, Any] | None:
        """The current mark this actor owns, as the server sees it.

        ``can_retarget`` is only "the creature it names is down": the range,
        the visibility and the Bonus Action are re-proved at the intent
        boundary, so a stale panel can never talk its way into a move.
        """

        mark = owned_mark(actor)
        if not mark:
            return None
        target_id = str(mark.get("mark_target_id") or "")
        target = self._actor_view(instance, combat, target_id) if target_id else {}
        effect = self.catalog.spell_effects.get(
            HUNTERS_MARK_REF.removeprefix("spell:")
        ) or {}
        formula = str(effect.get("mark_damage") or "")
        sides = formula.rsplit("d", 1)[-1] if "d" in formula else ""
        upgrade = int(self.features.feature_value(
            self._feature_character(actor), "foe_slayer", "mark_damage_die", 0,
        ) or 0)
        return {
            "spell_ref": str(mark.get("spell_ref") or ""),
            "target_id": target_id,
            "target_hp": int(target.get("hp", 0) or 0),
            "damage_die": f"1d{upgrade or sides}",
            "expires_hours": mark.get("mark_expires_hours"),
            "can_retarget": bool(target_id) and int(target.get("hp", 0) or 0) <= 0,
        }

    def hunters_mark_find_advantage(
        self, instance: Any, actor_id: str, skill_id: str, target_id: str,
    ) -> list[dict[str, Any]]:
        """Advantage sources for a Wisdom check made to find a creature.

        The combat engine does not roll skill checks, so this is the authority
        an exploration-side check consumes: it answers with the same sourced
        list the attack matrix uses, which keeps "who is my quarry" in exactly
        one place instead of letting each caller re-read concentration.
        """

        state = self.read_state(instance)
        combat = state["combat"]
        actor = self._actor_view(instance, combat, f"player:{actor_id}")
        return mark_find_sources(self, actor, skill_id, target_id)

    def _attack_state_options(
        self, actor: dict[str, Any], combat: dict[str, Any],
    ) -> dict[str, Any]:
        """What this actor may declare before an attack roll, per the server.

        The client echoes these keys back as intent fields; the same facts are
        re-derived in validation, so a stale panel cannot submit a declaration
        the character no longer qualifies for.  Absent keys mean "this actor
        owns no such feature at all", which is why a plain Fighter's attack row
        carries neither.
        """

        if actor["kind"] not in {"player", "companion"}:
            return {}
        character = self._feature_character(actor)
        actor_id = str(actor["actor_id"])
        options: dict[str, Any] = {}

        def parameter(feature_id: str, key: str) -> Any:
            return self.features.feature_value(character, feature_id, key, None)

        condition = str(parameter("reckless_attack", "self_condition") or "")
        if condition:
            record = (combat.get("attack_rolls") or {}).get(actor_id)
            same_turn = (
                isinstance(record, dict)
                and int(record.get("round", -1)) == int(combat.get("round", 0))
                and int(record.get("turn_index", -1)) == int(combat.get("turn_index", 0))
            )
            options["reckless_attack"] = {
                "available": (
                    condition not in (actor.get("conditions") or {})
                    and not same_turn
                ),
                "condition": condition,
                "ability": str(parameter("reckless_attack", "ability") or ""),
            }

        if self.features.has_feature(character, "brutal_strike"):
            allowed = [str(value) for value in parameter(
                "brutal_strike", "effect_options",
            ) or []]
            if self.features.has_feature(character, "improved_brutal_strike"):
                allowed.extend(
                    str(value) for value in parameter(
                        "improved_brutal_strike", "additional_effect_options",
                    ) or []
                )
            class_state = self.features.class_state(character)
            level = int(class_state[1]) if class_state else 0
            cap = int(parameter("brutal_strike", "effects_per_use") or 0)
            if level >= int(parameter("brutal_strike", "upgrade_level") or 0):
                cap = int(
                    parameter("brutal_strike", "effects_per_use_upgrade") or cap
                )
            used = self._feature_used_this_turn(combat, actor_id, "brutal_strike")
            reckless_ready = bool(
                str(parameter("reckless_attack", "self_condition") or "")
                in (actor.get("conditions") or {})
                or (options.get("reckless_attack") or {}).get("available")
            )
            options["brutal_strike"] = {
                "available": bool(allowed and cap and reckless_ready and not used),
                "effects": allowed,
                "count": cap,
            }

        # 诡诈打击：面板要能显示"有哪些效果、每个几颗骰、这级能用几个、
        # 池里还剩几颗"，否则玩家只能盲选。空元组 = 没有这个特性，所以
        # 键的存在本身就说明可用。
        cunning = cunning_strike_options(self.features, character)
        if cunning:
            options["cunning_strike"] = {
                # 本回合的偷袭已经用掉时，这一击不可能再花骰：面板要能在
                # 提交前说明原因，而不是让玩家选完只收到一个 skipped。
                "available": not self._feature_used_this_turn(
                    combat, actor_id, "sneak_attack",
                ),
                "effects": [effect.id for effect in cunning],
                "count": cunning_strike_capacity(self.features, character),
                "costs": {effect.id: effect.dice_cost for effect in cunning},
                "dice": sneak_attack_dice_count(self.features, character),
                # 效果名来自 bundle 自己的 locale 表，客户端只做兜底，避免
                # 前后端各存一份"淬毒/摔绊"而在改名时不同步。
                "names": {
                    effect.id: effect.name for effect in cunning if effect.name
                },
            }
        mark_kind = str(parameter("studied_attacks", "mark_kind") or "")
        if mark_kind:
            marks = (
                ((combat.get("attack_marks") or {}).get(mark_kind) or {})
                .get(actor_id) or {}
            )
            options["studied_attacks"] = {
                "mark_kind": mark_kind,
                "targets": sorted(str(key) for key in marks),
            }
        return options

    def _available_item_activations(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        economy: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Project carried items this actor may legally activate right now.

        Only player seats expose a live backpack; companion item authority is
        intentionally left at the D3-11 boundary.  Illegal declarations,
        ownership, attunement, charge and duplicate problems are omitted
        instead of being shown as submittable actions.
        """

        if actor["kind"] != "player":
            return []
        return project_item_activation_rows(
            self.bundle,
            self._activation_payload(instance, actor),
            self._canonical_actor(instance, actor),
            economy,
            lambda item_ref: self._form_item_mode(
                instance, actor["actor_id"], item_ref,
            ),
            held_refs=self.hands_for(combat, actor).values() if combat.get("status") == "active" else None,
            spell_effects=self.catalog.spell_effects,
            spell_catalog=self.spells,
        )

    def _cleave_row(
        self, instance: Any, actor: dict[str, Any], combat: dict[str, Any],
        version: int,
    ) -> dict[str, Any] | None:
        """Cleave, offered only when the prerequisite is already true.

        The row carries ``cleave_from``: the panel posts an ordinary attack with
        that field, so the engine has one attack path instead of a second one
        for granted attacks.
        """

        if actor["kind"] not in {"player", "companion"}:
            return None
        if not self.features.has_feature(
            self._feature_character(actor), WEAPON_MASTERY_FEATURE_ID,
        ):
            return None
        actor_id = str(actor["actor_id"])
        round_index = int(combat.get("round", 0) or 0)
        turn_index = int(combat.get("turn_index", 0) or 0)
        granted = (combat.get("granted_attacks") or {}).get(actor_id) or {}
        if (
            granted.get("cleave")
            and int(granted.get("round", -1)) == round_index
            and int(granted.get("turn_index", -1)) == turn_index
        ):
            return None
        weapons = [w for w in attached_attacks(self, combat, actor) if cleave_grant(w)]
        if not weapons:
            return None
        hits = [
            row for row in combat.get("attack_history") or []
            if str(row.get("actor_id") or "") == actor_id
            and int(row.get("round", 0) or 0) == round_index
            and int(row.get("turn_index", 0) or 0) == turn_index
            and bool(row.get("hit"))
            and any(
                str(w.get("weapon_ref") or "") == str(row.get("weapon_ref") or "")
                for w in weapons
            )
        ]
        if not hits:
            return None
        original_id = str(hits[-1].get("target_id") or "")
        hit_weapon_ref = str(hits[-1].get("weapon_ref") or "")
        hit_weapon = next(
            (w for w in weapons if str(w.get("weapon_ref") or "") == hit_weapon_ref),
            weapons[0],
        )
        limit = int((cleave_grant(hit_weapon) or {}).get("target_within_ft") or 0)
        reach = int(hit_weapon.get("long_range") or hit_weapon.get("range", 5) or 5)
        targets = [
            target for target in self._hostile_targets(instance, combat, actor_id)
            if int(target["hp"]) > 0
            and str(target["actor_id"]) != original_id
            and self._distance(combat, str(target["actor_id"]), original_id) <= limit
            and self._distance(combat, actor_id, str(target["actor_id"])) <= reach
        ]
        if not targets:
            return None
        return {
            "type": "cleave",
            "label": "Cleave",
            "actor_id": actor_id,
            "expected_version": version,
            "weapons": weapons,
            "targets": targets,
            "cleave_from": original_id,
            "cost": "",
        }

    def _party_targets(
        self, instance: Any, combat: dict[str, Any],
    ) -> list[dict[str, Any]]:
        # 0 HP 的倒地队友仍是合法治疗目标；只有 dead 才由校验层拒绝。
        return [
            target for target in self._all_targets(instance, combat)
            if target.get("side") == "party" and not target.get("is_dead")
        ]

    def next_automatic_intent(self, instance: Any) -> dict[str, Any] | None:
        """Choose one bounded server-owned automatic operation.

        The method declares an intent only; validation, dice, events, and state
        mutation still pass through the same authoritative pipeline as player
        actions.

        Enemy and companion actors are server-owned.  An AI-hosted player seat
        (``player:<uid>`` whose control mode is ``ai`` at this moment) is served
        by the same deterministic ladder, under the same GM/server automation
        authority.  A ``human`` or ``unclaimed`` player seat still yields no
        automatic intent here: the server never plays a human's character.
        """

        state = self.read_state(instance)
        combat = state["combat"]
        if combat.get("status") != "active":
            return None
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        version = int(state.get("version", 0) or 0)
        pending = list(combat.get("pending_decisions") or [])
        if pending:
            decision = pending[0]
            if decision.get("kind") == HIT_TRIGGER_DECISION:
                return self._automatic_hit_trigger(instance, combat, decision, version)
            if decision.get("kind") == HIT_REACTION_DECISION:
                return self._automatic_hit_reaction(instance, combat, decision, version)
            if decision.get("kind") == CHECK_WINDOW_DECISION:
                # A window owned by a human seat yields no automatic intent:
                # the server never spends a player's resource for them.
                return self._automatic_check_window(instance, combat, decision, version)
            if decision.get("kind") == DAMAGE_WINDOW_DECISION:
                return self._automatic_damage_window(instance, combat, decision, version)
            if decision.get("kind") == TRIGGER_WINDOW_DECISION:
                return automatic_trigger_window_intent(instance, decision, version)
            if decision.get("kind") == SPECIES_DAMAGE_REACTION_DECISION:
                return self._automatic_species_damage_reaction(instance, combat, decision, version)
            if decision.get("kind") == COUNTER_SPELL_DECISION:
                # 反制是 GM 的人类判断；但 GM 自己在队伍里有角色时（单人局里
                # GM 就是施法者），由他替敌人决定等于施法者决定自己是否被反制。
                # 这时与借机攻击一致，由服务器替敌人确定性地选择反制。
                if gm_uid not in instance.players:
                    return None
                return {
                    "intent_id": f"auto:decision:{version}:{decision.get('decision_id', '')}",
                    "type": "decision.resolve",
                    "expected_version": version,
                    "submitted_by": gm_uid,
                    "decision_id": str(decision.get("decision_id") or ""),
                    "option": "counter",
                }
            if decision.get("kind") == POWER_WORD_HEAL_DECISION:
                return automatic_power_word_heal_intent(
                    self, instance, combat, decision, version,
                )
            if decision.get("kind") == LEGENDARY_RESISTANCE_DECISION:
                # 人类 GM 亲自决定是否花掉一次传奇抗性；无人类 GM（gm_uid 为空）
                # 的桌面与托管/无人桌面一样，由服务器确定性地选择使用（不自动放弃）。
                if gm_uid and not is_ai_controlled(instance, gm_uid):
                    return None
                return {
                    "intent_id": (
                        f"auto:legendary-resistance:{version}:"
                        f"{decision.get('decision_id', '')}"
                    ),
                    "type": "decision.resolve",
                    "expected_version": version,
                    "submitted_by": gm_uid,
                    "decision_id": str(decision.get("decision_id") or ""),
                    "option": "use",
                }
            legacy_class = legacy_reroll_surface(decision)
            if legacy_class == "d20":
                return self._automatic_check_window(
                    instance, combat, legacy_check_window_decision(decision), version,
                )
            if legacy_class == "retired":
                owner_kind, owner_uid = _actor_kind(str(decision.get("window_owner_id") or ""))
                if owner_kind == "player" and not is_ai_controlled(instance, owner_uid):
                    return None
                return {
                    "intent_id": f"auto:decision:{version}:{decision.get('decision_id', '')}",
                    "type": "decision.resolve",
                    "expected_version": version,
                    "submitted_by": gm_uid,
                    "decision_id": str(decision.get("decision_id") or ""),
                    "option": "decline",
                }
            if decision.get("kind") != OPPORTUNITY_ATTACK_DECISION:
                return None
            threats = [str(item) for item in decision.get("threat_actor_ids") or []]
            option = (
                "resolve"
                if "resolve" in decision.get("options", [])
                and any(actor_id.startswith("enemy:") for actor_id in threats)
                else "decline"
            )
            return {
                "intent_id": f"auto:decision:{version}:{decision.get('decision_id', '')}",
                "type": "decision.resolve",
                "expected_version": version,
                "submitted_by": gm_uid,
                "decision_id": str(decision.get("decision_id") or ""),
                "option": option,
            }
        legendary_window = combat.get("legendary_window")
        if isinstance(legendary_window, dict):
            return automatic_legendary_action(
                self, instance, combat, legendary_window, version, gm_uid,
                geometry=self._legendary_area_geometry(),
            )
        actor_id = self._current_actor(combat)
        actor_kind, actor_raw_id = _actor_kind(actor_id)
        if actor_kind not in {"enemy", "companion", "player", "summon"}:
            return None
        base = {
            "intent_id": (
                f"auto:{actor_kind}:{version}:{actor_id}"
            ),
            "expected_version": version,
            "submitted_by": gm_uid,
            "actor_id": actor_id,
        }
        end_turn = {**base, "intent_id": f"{base['intent_id']}:end", "type": "end_turn"}
        if actor_kind == "player":
            # AI 托管席位才由服务器代打；真人 / 未认领席位的回合仍然等着人来操作。
            if not is_ai_controlled(instance, actor_raw_id):
                return None
            return self._ai_player_automatic_intent(instance, combat, base)
        actor = self._actor_view(instance, combat, actor_id)
        flags = condition_flags(self.catalog.conditions, actor["conditions"])
        if flags["incapacitated"] and int(actor.get("hp", 0) or 0) > 0:
            # 失能单位不能执行动作，但它的回合照常存在（回合结束的重复豁免
            # 也靠 end_turn 触发）；直接结束回合，否则校验拒绝会卡住整条自动化。
            return end_turn
        if actor_kind == "summon" and (forced := forced_automatic_intent(self, instance, combat, actor_raw_id, base)) is not None:
            return forced
        if actor_kind == "companion":
            # AI 队友第一阶段：确定性优先级（治疗濒危 → 攻击 → 移动 → Dodge →
            # End Turn），由 GM/server automation authority 提交，走同一权威链。
            return self._allied_automatic_intent(instance, combat, base)
        targets = [
            target for target in self._hostile_targets(instance, combat, actor_id)
            if int(target.get("hp", 0) or 0) > 0
        ]
        targets.sort(key=lambda target: (
            self._distance(combat, actor_id, str(target["actor_id"])),
            int(target.get("hp", 0) or 0),
            str(target["actor_id"]),
        ))
        economy = combat.get("economy") or {}
        can_act = (
            action_pool_available(economy, "action", "attack")
            or int(economy.get("attacks_remaining", 0) or 0) > 0
        )
        can_attack = bool(actor.get("can_attack", True))
        if actor_kind == "enemy" and can_attack and targets:
            swallow_intent = automatic_swallow_intent(self, instance, combat, actor, targets, base)
            if swallow_intent is not None:
                return swallow_intent
            spell_intent = automatic_enemy_spellcasting(
                self, instance, combat, base, actor,
                {"area_sides": area_sides, "safe_area_candidates": safe_area_candidates,
                 "ranked_area_candidates": ranked_area_candidates,
                 "placement_fields": placement_fields},
            )
            if spell_intent is not None:
                return spell_intent
        if can_attack and can_act and targets:
            # 同一个落点判定，对敌人与盟友一视同仁：side 决定谁算"友军"，几何
            # 决定谁在圈里。敌人若带着区域法术，这里就是它第一次会用它们的地方。
            area_cast = self._automatic_area_spell(instance, combat, base, actor)
            if area_cast is not None:
                return area_cast
            target = targets[0]
            distance = self._distance(combat, actor_id, str(target["actor_id"]))
            usable_attacks = filter_attached_attacks(combat, actor_id, usable_enemy_attacks(actor))
            attacks = [
                attack for attack in usable_attacks
                if distance <= int(attack.get("long_range") or attack.get("range", 5) or 5)
            ]
            attacks.sort(key=lambda attack: (
                distance > int(attack.get("range", 5) or 5),
                -int(attack.get("attack_bonus", 0) or 0),
                str(attack.get("id") or ""),
            ))
            if attacks:
                return {
                    **base,
                    "intent_id": f"{base['intent_id']}:attack",
                    "type": "attack",
                    "target_id": str(target["actor_id"]),
                    "attack_id": str(attacks[0]["id"]),
                }
            movement = int(economy.get("movement", 0) or 0)
            if movement > 0 and not flags["speed_zero"] and attachment_of(combat, actor_id) is None:
                if spatial.is_grid(combat):
                    target_id = str(target["actor_id"])
                    desired_range = max(
                        (int(item.get("range", 5) or 5) for item in usable_attacks),
                        default=5,
                    )
                    needed = max(
                        0, self._distance(combat, actor_id, target_id) - desired_range,
                    )
                    cell = spatial.automatic_move_target(
                        combat, actor_id, target_id, movement, goal_ft=needed,
                        diagonal_mode=diagonal_mode(instance),
                        diagonal_taken=int(economy.get("diagonal_steps", 0) or 0),
                    )
                    if cell is not None:
                        return {
                            **base,
                            "intent_id": f"{base['intent_id']}:move",
                            "type": "move",
                            "target_cell": cell,
                        }
                else:
                    actor_position = self._position(combat, actor_id)
                    target_position = self._position(combat, str(target["actor_id"]))
                    desired_range = max(
                        (int(item.get("range", 5) or 5) for item in usable_attacks),
                        default=5,
                    )
                    needed = max(0, abs(target_position - actor_position) - desired_range)
                    distance_to_move = min(movement, needed)
                    if distance_to_move > 0:
                        signed = distance_to_move if target_position > actor_position else -distance_to_move
                        return {
                            **base,
                            "intent_id": f"{base['intent_id']}:move",
                            "type": "move",
                            "distance": signed,
                        }
            return {
                **base,
                "intent_id": f"{base['intent_id']}:dodge",
                "type": "dodge",
            }
        if actor_kind == "summon":
            # 无可用动作（或不能攻击）的召唤物按原文采取 Dodge。
            return {
                **base,
                "intent_id": f"{base['intent_id']}:dodge",
                "type": "dodge",
            }
        return {
            **base,
            "intent_id": f"{base['intent_id']}:end",
            "type": "end_turn",
        }

    def _allied_automatic_intent(
        self, instance: Any, combat: dict[str, Any], base: dict[str, Any],
        *, validated: bool = False,
    ) -> dict[str, Any]:
        """AI 己方角色（companion 与 AI 托管 PC）第一阶段确定性自动行动。

        优先级：治疗濒危己方 → 安全的区域施法（`_automatic_area_spell`）→ 普通
        射程内的武器攻击 → 单体攻击法术 → 远射程武器攻击 → 向目标移动 → Dodge
        → End Turn。只看这个 actor 自己的角色卡（装备/法术/HP/速度），intent 仍走
        validate/resolve/apply 同一权威链。``validated`` 时逐档过真校验，失败换
        下一档；companion 保持原调用方式。
        """
        def usable(candidate: dict[str, Any]) -> dict[str, Any] | None:
            if not validated:
                return candidate
            try:
                self._validate(instance, candidate)
            except CombatIntentError:
                return None
            return candidate

        actor_id = base["actor_id"]
        actor = self._actor_view(instance, combat, actor_id)
        economy = combat.get("economy") or {}
        can_act = (
            action_pool_available(economy, "action", "attack")
            or int(economy.get("attacks_remaining", 0) or 0) > 0
        )
        allies = [
            target for target in self._party_targets(instance, combat)
            if target["actor_id"] != actor_id
        ]
        if can_act:
            downed = [target for target in allies if int(target.get("hp", 0) or 0) <= 0]
            wounded = [
                target for target in allies
                if int(target.get("max_hp", 0) or 0) > 0
                and 0 < int(target.get("hp", 0) or 0) / int(target["max_hp"]) <= 0.4
            ]
            candidates = sorted(
                downed or wounded,
                key=lambda target: (
                    self._distance(combat, actor_id, str(target["actor_id"])),
                    str(target["actor_id"]),
                ),
            )
            for spell_ref, slot_level in sorted(companion_healing_options(
                actor, self.spells, self.catalog.spell_effects, spell_slot_for,
            )):
                effect = self.catalog.spell_effects.get(str(spell_ref).removeprefix("spell:"))
                reach = int((effect or {}).get("range") or 0)
                for target in candidates:
                    if self._distance(combat, actor_id, str(target["actor_id"])) > reach:
                        continue
                    if (chosen := usable({
                        **base, "intent_id": f"{base['intent_id']}:cast",
                        "type": "cast_spell", "spell_ref": spell_ref,
                        "slot_level": slot_level,
                        "target_ids": [str(target["actor_id"])],
                    })) is not None:
                        return chosen
            # 治疗之后、武器之前：一次安全的区域施法通常比一次武器攻击值得。
            area_cast = self._automatic_area_spell(instance, combat, base, actor)
            if area_cast is not None:
                return area_cast
            targets = [
                target for target in self._hostile_targets(instance, combat, actor_id)
                if int(target.get("hp", 0) or 0) > 0
            ]
            targets.sort(key=lambda target: (
                self._distance(combat, actor_id, str(target["actor_id"])),
                int(target.get("hp", 0) or 0),
                str(target["actor_id"]),
            ))
            if targets:
                target = targets[0]
                distance = self._distance(combat, actor_id, str(target["actor_id"]))
                weapons = [
                    weapon for weapon in attached_attacks(self, combat, actor)
                    if distance <= int(weapon.get("long_range") or weapon.get("range", 5) or 5)
                ]
                weapons.sort(key=lambda weapon: (
                    distance > int(weapon.get("range", 5) or 5),
                    # 契约武器优先：Thirsting 的额外攻击只能由它支付，先打别的
                    # 武器会把这份额度作废（托管席位于是只剩 end_turn）。
                    not weapon.get("pact_weapon"),
                    str(weapon.get("weapon_ref") or weapon.get("id") or ""),
                ))
                if weapons and distance <= int(weapons[0].get("range", 5) or 5):
                    if (chosen := usable({
                        **base, "intent_id": f"{base['intent_id']}:attack", "type": "attack",
                        "target_id": str(target["actor_id"]),
                        "weapon_ref": str(weapons[0].get("weapon_ref") or ""),
                    })) is not None:
                        return chosen
                attack_cast = self._automatic_attack_spell(instance, combat, base, actor, targets)
                if attack_cast is not None:
                    return attack_cast
                if weapons:
                    if (chosen := usable({
                        **base, "intent_id": f"{base['intent_id']}:attack", "type": "attack",
                        "target_id": str(target["actor_id"]),
                        "weapon_ref": str(weapons[0].get("weapon_ref") or ""),
                    })) is not None:
                        return chosen
                movement = int(economy.get("movement", 0) or 0)
                if movement > 0:
                    target_id = str(target["actor_id"])
                    desired_range = max(
                        (
                            int(weapon.get("range", 5) or 5)
                            for weapon in attached_attacks(self, combat, actor)
                        ),
                        default=5,
                    )
                    if spatial.is_grid(combat):
                        needed = max(
                            0, self._distance(combat, actor_id, target_id) - desired_range,
                        )
                        cell = spatial.automatic_move_target(
                            combat, actor_id, target_id, movement, goal_ft=needed,
                            diagonal_mode=diagonal_mode(instance),
                            diagonal_taken=int(economy.get("diagonal_steps", 0) or 0),
                        )
                        if cell is not None:
                            if (chosen := usable({
                                **base, "intent_id": f"{base['intent_id']}:move",
                                "type": "move", "target_cell": cell,
                            })) is not None:
                                return chosen
                    else:
                        actor_position = self._position(combat, actor_id)
                        target_position = self._position(combat, target_id)
                        needed = max(0, abs(target_position - actor_position) - desired_range)
                        distance_to_move = min(movement, needed)
                        if distance_to_move > 0:
                            signed = (
                                distance_to_move
                                if target_position > actor_position else -distance_to_move
                            )
                            if (chosen := usable({
                                **base, "intent_id": f"{base['intent_id']}:move",
                                "type": "move", "distance": signed,
                            })) is not None:
                                return chosen
            if (chosen := usable({**base, "intent_id": f"{base['intent_id']}:dodge", "type": "dodge"})) is not None:
                return chosen
        return {**base, "intent_id": f"{base['intent_id']}:end", "type": "end_turn"}

    def _automatic_attack_spell(
        self, instance: Any, combat: dict[str, Any], base: dict[str, Any],
        actor: dict[str, Any], targets: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """一发单体攻击法术/戏法：武器够不着正常射程时的替代档。

        候选、射程改写、可用槽位与动作经济全部复用 `_available_spells` 投影，
        这里只挑敌对目标并按真实校验试到第一个合法组合，不另写伤害评分。
        """
        actor_id = str(base["actor_id"])
        economy = combat.get("economy") or {}
        rows = [row for row in self._available_spells(instance, actor, economy)
                if str(row.get("mode") or "") in {"spell_attack", "saving_throw", "automatic_damage"}]
        rows.sort(key=lambda row: (int(row.get("level") or 0), str(row.get("spell_ref") or "")))
        for row in rows:
            reach = int(row.get("range") or 0)
            pool = [target for target in targets
                    if self._distance(combat, actor_id, str(target["actor_id"])) <= reach]
            slots = sorted(int(level) for level in row.get("available_slot_levels") or [])
            if not pool or not slots:
                continue
            count = max(1, int(row.get("target_count") or 1))
            cast = {
                **base,
                "intent_id": f"{base['intent_id']}:cast",
                "type": "cast_spell",
                "spell_ref": str(row["spell_ref"]),
                "slot_level": slots[0],
                "target_ids": [str(target["actor_id"]) for target in pool[:count]],
                **spell_choice_payload(row),
            }
            try:
                self._validate(instance, cast)
            except CombatIntentError:
                continue
            return cast
        return None

    def _area_spell_options(self, actor: dict[str, Any]) -> list[tuple[str, int]]:
        """这个 actor 能落点释放的区域法术（spell_ref, slot_level）。

        `subject: chosen` 的法术不在这里：它们的"落点"就是被点名的人，没有可选
        的自由度（睡眠术走原来的目标锚定）。剩下的两种自由度都收：源点在被点名
        生物身上的给**点**（`anchored_on_target`），源点在施法者身上的给**角**
        （`apex.needs_direction`，锥/线/贴面立方）。两者都假的（`origin_mode:
        self` 的球）没有任何可表达的选择，排除掉——那一档等于“照放不误”，正是
        §8.1 测到的自伤坑。判据只有 `apex` 一处，不在这里另写一份。
        """

        from ..spells.sources import actor_spell_source

        options: list[tuple[str, int]] = []
        for spell_ref in actor.get("spell_refs") or []:
            source = actor_spell_source(actor, str(spell_ref))
            spell = self.spells.get(spell_ref, source=source)
            effect = self.catalog.spell_effect(str(spell_ref), source=source)
            if spell is None or not isinstance(effect, Mapping):
                continue
            if str(effect.get("mode") or "") != "area" or takes_chosen_targets(effect):
                continue
            if not anchored_on_target(effect) and not apex.needs_direction(effect):
                # 源点在施法者身上、又不需要朝向（`origin_mode: self` 的球）：既没有
                # 点也没有角，这一档就是"照放不误"，而那是 §8.1 测到的自伤坑。
                continue
            slot_level = spell_slot_for(actor, int(spell.get("level") or 0))
            if slot_level is not None:
                options.append((str(spell_ref), slot_level))
        return options

    def _automatic_area_spell(
        self, instance: Any, combat: dict[str, Any], base: dict[str, Any],
        actor: dict[str, Any],
    ) -> dict[str, Any] | None:
        """一次落点已被共享几何判定为安全的区域施法。

        候选与判定都在 `targeting`：这里只决定"要不要用"和"用哪个法术"。返回
        `None` 表示换下一档（武器攻击），**不是**"照放不误"——以施法者为中心
        的火球是合法施放，正是 §8.1 测到的那个坑。

        敌我用 `side` 判，与 `_hostile_targets` 同一口径；施法者自己显式补进
        `allies`，因为它的自伤是这条规则要挡的第一件事。
        """

        if not spatial.is_grid(combat):
            return None
        actor_id = str(base["actor_id"])
        hostiles, allies = area_sides(
            self._all_targets(instance, combat),
            _actor_side(str(_actor_kind(actor_id)[0])), actor_id,
        )
        if len(hostiles) < 2:
            return None

        from ..spells.sources import actor_spell_source

        for spell_ref, slot_level in self._area_spell_options(actor):
            effect = self.catalog.spell_effect(
                str(spell_ref), source=actor_spell_source(actor, str(spell_ref)),
            )
            if not isinstance(effect, Mapping):
                continue
            # 候选表只知道几何，按"安全、命中多、离施法者近"排好序；射程与行动预算
            # 要过真校验才知道。排第一的点超出射程不等于这个法术放不了——远处
            # 一簇敌人会把命中更多的点排在前面，而近处明明有够得着的点。所以逐个
            # 点试到第一个合法的为止；全部被拒，才轮到下一个法术。拿到一个被拒的
            # 意图会让整轮自动化回滚（§8.4），所以是"选它之前"校验，不是提交后。
            for chosen in ranked_area_candidates(
                self._safe_area_candidates(combat, actor_id, effect, hostiles, allies),
            ):
                intent = {
                    **base,
                    "intent_id": f"{base['intent_id']}:area",
                    "type": "cast_spell",
                    "spell_ref": spell_ref,
                    "slot_level": slot_level,
                    **placement_fields(chosen, effect),
                }
                try:
                    self._validate(instance, intent)
                except CombatIntentError:
                    continue
                return intent
        return None

    def _safe_area_candidates(
        self, combat: dict[str, Any], actor_id: str, effect: Mapping[str, Any],
        hostiles: list[str], allies: list[str],
    ) -> list[AreaCandidate]:
        return safe_area_candidates(combat, actor_id, effect, hostiles, allies)

    def _legendary_area_geometry(self) -> dict[str, Any]:
        """Shared area-placement geometry for legendary option probing.

        Kept as a method so ``legendary_action_probe`` can generate
        save_action / spellcasting candidates without importing
        ``targeting`` (which would put that leaf back inside the combat
        cycle).
        """

        return {
            "area_sides": area_sides,
            "area_candidates": area_candidates_for_effect,
            "safe_area_candidates": safe_area_candidates,
            "ranked_area_candidates": ranked_area_candidates,
            "placement_fields": placement_fields,
        }

    def area_placements(
        self, instance: Any, actor_id: str, spell_ref: str,
    ) -> list[dict[str, Any]] | None:
        """Safe grid placements for an area spell; ``None`` if non-placeable."""

        combat = self.read_state(instance)["combat"]
        effect = self.catalog.spell_effects.get(str(spell_ref).removeprefix("spell:"))
        if not isinstance(effect, Mapping) or str(effect.get("mode") or "") != "area":
            return None
        return area_placements_for_effect(
            combat,
            actor_id,
            effect,
            self._all_targets(instance, combat),
            _actor_side(str(_actor_kind(actor_id)[0])),
        )
