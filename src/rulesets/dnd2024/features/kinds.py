"""Registry for player-initiated class capability effects, not reaction windows.

This module does not import the combat engine. Kind handlers can request narrow
combat operations for effects also used outside class capabilities (e.g. Hide).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

from . import activation_effects as effects
from . import activation_exchanges as exchanges
from . import activation_targets as targets

if TYPE_CHECKING:
    from .combat import CombatContext
    from .models import CapabilityAction, CombatCapabilityView, FeatureCapability


class CapabilityOperations(
    effects.EffectOperations, exchanges.ExchangeOperations, targets.TargetOperations, Protocol,
):
    def hide_preconditions(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
    ) -> dict[str, Any]: ...

    def _hide_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str, rng: Any,
        *, intent_id: str = "", spend_action: bool = True,
    ) -> list[dict[str, Any]]: ...

    def has_moved_this_turn(self, combat: dict[str, Any], actor_id: str) -> bool: ...

    def _innate_sorcery_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...
    def _canonical_for_actor(
        self, instance: Any, actor_id: str,
    ) -> dict[str, Any]: ...

    def _validate_wild_shape_form(
        self, intent: dict[str, Any], level: int,
    ) -> None: ...

    def _validate_known_form(
        self, character: dict[str, Any], level: int, form_ref: str,
    ) -> None: ...

    def _wild_resurgence_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _form_capability_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _nature_sanctuary_zone_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _wild_resurgence_slot_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _repeat_spell_events(
        self, capability: FeatureCapability, target_id: str, context: KindContext,
        rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _validate_repeat_spell_target(
        self, capability: FeatureCapability, target_id: str, actor_id: str,
        context: KindContext,
    ) -> None: ...

    def _validate_construct_maneuver(
        self, capability: FeatureCapability, context: KindContext,
    ) -> None: ...

    def _construct_maneuver_events(
        self, capability: FeatureCapability, context: KindContext, rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _validate_command_summon(
        self, capability: FeatureCapability, context: KindContext,
    ) -> None: ...

    def _command_summon_events(
        self, capability: FeatureCapability, context: KindContext, rng: Any,
    ) -> list[dict[str, Any]]: ...



@dataclass(frozen=True, slots=True)
class KindContext:
    operations: CapabilityOperations
    instance: Any
    combat: dict[str, Any]
    actor: dict[str, Any]
    intent: dict[str, Any]
    # Resolution only: all costs and effects already staged for this intent.
    prior_events: tuple[dict[str, Any], ...] = ()

    @property
    def actor_id(self) -> str:
        return str(self.actor["actor_id"])


@dataclass(frozen=True, slots=True)
class KindHandler:
    resolve: Callable[
        [FeatureCapability, CapabilityAction, KindContext, Any], list[dict[str, Any]],
    ]
    # Return an authoritative rejection reason, or an empty string if allowed.
    validate: Callable[[FeatureCapability, CapabilityAction, KindContext], str] | None = None
    # Check effect-specific targets/arguments after shared affordability has
    # been checked, but before payment. Raises the usual combat rejection.
    validate_available: Callable[[FeatureCapability, CapabilityAction, KindContext], None] | None = None
    # Additional display fields, never overrides for shared cost/authority fields.
    project: Callable[
        [FeatureCapability, CapabilityAction, CombatContext, CombatCapabilityView],
        Mapping[str, Any],
    ] | None = None
    requires_resource_cost: bool = False
    grants_attack: bool = False
    # Declarable only from a spell's concentration instance.  A class feature
    # that named this kind would load fine and then be refused at runtime by
    # the declaration predicate (which asks the feature catalog first), so the
    # declaration is refused here instead.
    spell_only: bool = False


def _validate_hide(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    gate = context.operations.hide_preconditions(context.instance, context.combat, context.actor_id)
    return "" if gate["allowed"] else str(gate["reason"])


def _resolve_hide(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._hide_events(
        context.instance, context.combat, context.actor_id, rng,
        spend_action=False,
    )


def _validate_steady_aim(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    if context.operations.has_moved_this_turn(context.combat, context.actor_id):
        return "you have already moved this turn"
    return ""


def _resolve_steady_aim(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    # 事件怎么拼归 combat：这层只声明"这个 kind 要什么"，不 import 它的形状
    # ——features 依赖 combat 会成环，把环藏进函数内 import 只是让它看不见。
    return context.operations._steady_aim_events(context.actor)


def _resolve_end_long_effect(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    # Prefer the declared effect id (e.g. Quivering Palm's dismiss capability
    # has its own id); keep the owning feature as the legacy default.
    return [{
        "type": "dnd2024.long_effect.ended",
        "actor_id": context.actor_id,
        "effect_id": action.effect_id or capability.feature_id,
        "reason": "dismissed",
    }]


def _validate_repeat_spell_target(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> None:
    # The rules for "another living creature within reach" belong to the
    # combat engine, which owns distances and actor views; this layer only
    # forwards so `features` stays free of a combat import.  The target is
    # named here because reading an intent key is this layer's job -- a combat
    # module that read it would be recorded as coupling debt.
    context.operations._validate_repeat_spell_target(
        capability, str(context.intent.get("target_id") or ""), context.actor_id,
        context,
    )


def _resolve_repeat_spell(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._repeat_spell_events(
        capability, str(context.intent.get("target_id") or ""), context, rng,
    )


def _validate_construct_maneuver(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> None:
    context.operations._validate_construct_maneuver(capability, context)


def _resolve_construct_maneuver(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._construct_maneuver_events(capability, context, rng)


def _validate_command_summon(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> None:
    context.operations._validate_command_summon(capability, context)


def _resolve_command_summon(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._command_summon_events(capability, context, rng)


KIND_HANDLERS: dict[str, KindHandler] = {
    "hide": KindHandler(resolve=_resolve_hide, validate=_validate_hide),
    "steady_aim": KindHandler(resolve=_resolve_steady_aim, validate=_validate_steady_aim),
    "end_long_effect": KindHandler(resolve=_resolve_end_long_effect),
    # S0-SP7: one more attack with a spell that is still running.  The
    # capability's grantor is the spell, not a feature, so this kind is also
    # the only one that may be declared from a concentration instance.
    "repeat_spell": KindHandler(
        resolve=_resolve_repeat_spell, validate_available=_validate_repeat_spell_target,
        spell_only=True,
    ),
    # S0-SUMMON S3: move a spell construct and repeat its strike.  Declared
    # only from a live construct record, never by a class feature.
    "construct_maneuver": KindHandler(
        resolve=_resolve_construct_maneuver,
        validate_available=_validate_construct_maneuver,
        spell_only=True,
    ),
    # S0-SUMMON S4: a Bonus Action command over the undead raised by a spell.
    "command_summon": KindHandler(
        resolve=_resolve_command_summon,
        validate_available=_validate_command_summon,
        spell_only=True,
    ),
    "dash": KindHandler(resolve=effects.basic_action),
    "dodge": KindHandler(resolve=effects.basic_action),
    "disengage": KindHandler(resolve=effects.basic_action),
    "temp_hp": KindHandler(resolve=effects.temp_hp),
    "grant_flight": KindHandler(resolve=effects.grant_flight),
    "large_form": KindHandler(
        resolve=effects.large_form, validate=effects.validate_large_form,
    ),
    "tremorsense": KindHandler(
        resolve=effects.tremorsense, validate=effects.validate_tremorsense,
    ),
    "clockwork_device_create": KindHandler(
        resolve=effects.clockwork_device_create,
        validate=effects.validate_clockwork_device_create,
    ),
    "clockwork_device_activate": KindHandler(
        resolve=effects.clockwork_device_activate,
        validate=effects.validate_clockwork_device_activate,
    ),
    "clockwork_device_dismantle": KindHandler(
        resolve=effects.clockwork_device_dismantle,
        validate=effects.validate_clockwork_device_dismantle,
    ),
    "teleport": KindHandler(
        resolve=effects.teleport, validate=effects.validate_teleport,
    ),
    "breath_weapon": KindHandler(
        resolve=effects.breath_weapon, validate=effects.validate_breath_weapon,
    ),
    "invisible": KindHandler(resolve=effects.invisible),
    # F34a：绑定一把已经拥有的近战武器。合法性由武器本身与角色持有清单回答，
    # 所以校验挂在 handler 上，而不是在 capability 声明里写四种拒绝理由。
    "bind_pact_weapon": KindHandler(
        resolve=effects.bind_pact_weapon, validate=effects.validate_pact_weapon_bind,
    ),
    # S0-F34e：conjure 支路选武器种类，服务端铸造实例并绑定；合法性同样由
    # 武器表与行动者回答。
    "conjure_pact_weapon": KindHandler(
        resolve=effects.conjure_pact_weapon, validate=effects.validate_pact_weapon_conjure,
    ),
    "resistance_all": KindHandler(resolve=effects.resistance_all),
    "quivering_palm_end": KindHandler(
        resolve=effects.quivering_palm_end, validate=effects.validate_quivering_palm_end,
    ),
    "holy_nimbus": KindHandler(resolve=effects.holy_nimbus),
    "dragon_wings": KindHandler(resolve=effects.dragon_wings),
    "intimidating_presence": KindHandler(
        resolve=effects.intimidating_presence,
        validate=effects.validate_intimidating_presence,
    ),
    "innate_sorcery": KindHandler(resolve=effects.innate_sorcery),
    "nature_magician": KindHandler(
        resolve=effects.nature_magician,
        validate=effects.validate_nature_magician,
    ),
    "wild_resurgence_to_use": KindHandler(
        resolve=effects.wild_resurgence_to_use,
        validate=effects.validate_wild_resurgence_slot,
    ),
    "wild_resurgence_to_slot": KindHandler(resolve=effects.wild_resurgence_to_slot),
    "natures_sanctuary": KindHandler(resolve=effects.natures_sanctuary),
    "natures_sanctuary_move": KindHandler(resolve=effects.natures_sanctuary_move),
    "wild_shape_assume": KindHandler(
        resolve=effects.wild_shape_assume,
        validate=effects.validate_wild_shape_assume,
    ),
    "wild_shape_revert": KindHandler(resolve=effects.wild_shape_revert),
    "restore_feature_use": KindHandler(
        resolve=effects.restore_feature_use, validate=effects.validate_restore_feature_use,
        requires_resource_cost=True,
    ),
    "rage_sustain": KindHandler(resolve=effects.rage_sustain),
    "action_surge": KindHandler(resolve=effects.action_surge),
    "heal": KindHandler(resolve=effects.heal),
    "rage": KindHandler(resolve=effects.rage),
    "unarmed_strike": KindHandler(
        resolve=targets.unarmed_strike, validate_available=targets.validate_unarmed_strike,
        grants_attack=True,
    ),
    "bardic_grant": KindHandler(
        resolve=targets.bardic_grant, validate_available=targets.validate_bardic_grant,
    ),
    "divine_spark": KindHandler(
        resolve=targets.divine_spark, validate_available=targets.validate_divine_spark,
    ),
    "turn_undead": KindHandler(
        resolve=targets.turn_undead, validate_available=targets.validate_turn_undead,
    ),
    "abjure_foes": KindHandler(
        resolve=targets.abjure_foes, validate_available=targets.validate_abjure_foes,
    ),
    "preserve_life": KindHandler(
        resolve=targets.preserve_life, validate_available=targets.validate_preserve_life,
    ),
    "lay_on_hands": KindHandler(
        resolve=targets.lay_on_hands, validate_available=targets.validate_lay_on_hands,
    ),
    "divine_sense": KindHandler(resolve=targets.divine_sense),
    "gaze_of_two_minds": KindHandler(
        resolve=targets.resolve_gaze_of_two_minds,
        validate_available=targets.validate_gaze_of_two_minds,
    ),
    "gaze_of_two_minds_maintain": KindHandler(
        resolve=targets.resolve_gaze_of_two_minds_maintain,
    ),
    "inspiration_slot_exchange": KindHandler(
        resolve=exchanges.inspiration_slot_exchange,
        validate_available=exchanges.validate_inspiration_slot_exchange,
    ),
    "font_slot_to_points": KindHandler(
        resolve=exchanges.font_of_magic, validate_available=exchanges.validate_font_slot_to_points,
    ),
    "font_create_slot": KindHandler(
        resolve=exchanges.font_of_magic, validate_available=exchanges.validate_font_create_slot,
    ),
}
