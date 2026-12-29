"""Capability handlers for basic actions, buffs and long-lived effects.

The adapters reuse existing combat operations without importing the engine or
charging a second cost. The registry wires these effects into the intent path.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

from ..spells.font_of_magic import declaring_class_level
from .models import ResourceCost
from .resources import USAGE_SCOPE_LONG_REST, feature_usage_count, long_effects, resource_state

if TYPE_CHECKING:
    from .kinds import KindContext
    from .models import CapabilityAction, FeatureCapability


class EffectOperations(Protocol):
    def _feature_character(self, actor: dict[str, Any]) -> dict[str, Any]: ...

    def _capability_heal_events(
        self, combat: dict[str, Any], actor: dict[str, Any], capability: FeatureCapability,
        intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _capability_rage_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _basic_action_events(
        self, combat: dict[str, Any], intent_type: str, actor_id: str,
        *, spend_action: bool = True,
    ) -> list[dict[str, Any]]: ...

    def _temp_hp_grant_events(
        self, actor: dict[str, Any], feature_id: str, rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _species_temp_hp_events(
        self, actor: dict[str, Any], capability: FeatureCapability, rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _species_flight_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _species_large_form_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _validate_species_large_form(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: FeatureCapability,
    ) -> str: ...

    def _species_tremorsense_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _validate_species_tremorsense(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: FeatureCapability,
    ) -> str: ...

    def _validate_species_clockwork_create(
        self, instance: Any, actor: dict[str, Any], capability: FeatureCapability,
    ) -> str: ...

    def _species_clockwork_create_events(
        self, instance: Any, actor: dict[str, Any], capability: FeatureCapability,
        intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _validate_species_clockwork_activate(
        self, instance: Any, actor: dict[str, Any], capability: FeatureCapability,
    ) -> str: ...

    def _species_clockwork_activate_events(
        self, instance: Any, actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _validate_species_clockwork_dismantle(
        self, instance: Any, actor: dict[str, Any], capability: FeatureCapability,
    ) -> str: ...

    def _species_clockwork_dismantle_events(
        self, instance: Any, actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _species_teleport_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability, intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _validate_species_teleport(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: FeatureCapability, intent: dict[str, Any],
    ) -> str: ...

    def _validate_species_breath_weapon(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: FeatureCapability, intent: dict[str, Any],
    ) -> str: ...

    def _species_breath_weapon_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any],
        capability: FeatureCapability, intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _steady_aim_events(
        self, actor: dict[str, Any],
    ) -> list[dict[str, Any]]: ...

    def _self_invisible_events(
        self, actor: dict[str, Any], feature_id: str,
    ) -> list[dict[str, Any]]: ...

    def _resistance_all_events(
        self, instance: Any, combat: dict[str, Any], actor: dict[str, Any], feature_id: str,
    ) -> list[dict[str, Any]]: ...

    def _quivering_palm_end_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability, rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _holy_nimbus_events(
        self, instance: Any, actor_id: str, actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _dragon_wings_events(
        self, instance: Any, actor_id: str, actor: dict[str, Any], capability: FeatureCapability,
    ) -> list[dict[str, Any]]: ...

    def _validate_intimidating_presence(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability, intent: dict[str, Any],
    ) -> str: ...

    def _intimidating_presence_events(
        self, instance: Any, combat: dict[str, Any], actor_id: str,
        actor: dict[str, Any], capability: FeatureCapability, intent: dict[str, Any], rng: Any,
    ) -> list[dict[str, Any]]: ...

    def _validate_pact_weapon_bind(
        self, payload_field: str, instance: Any, actor: dict[str, Any],
        intent: dict[str, Any],
    ) -> str: ...

    def _pact_weapon_bind_events(
        self, payload_field: str, actor: dict[str, Any], intent: dict[str, Any],
        instance: Any = None,
    ) -> list[dict[str, Any]]: ...

    def _validate_pact_weapon_conjure(
        self, payload_field: str, instance: Any, actor: dict[str, Any],
        intent: dict[str, Any],
    ) -> str: ...

    def _pact_weapon_conjure_events(
        self, payload_field: str, actor: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]: ...


def basic_action(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._basic_action_events(
        context.combat, action.kind, context.actor_id, spend_action=False,
    )


def temp_hp(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    if capability.effect_source == "species":
        return context.operations._species_temp_hp_events(context.actor, capability, rng)
    return context.operations._temp_hp_grant_events(context.actor, capability.feature_id, rng)


def grant_flight(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_flight_events(
        context.instance, context.combat, context.actor_id, context.actor, capability,
    )


def validate_large_form(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_large_form(
        context.instance, context.combat, context.actor, capability,
    )


def large_form(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_large_form_events(
        context.instance, context.combat, context.actor_id, context.actor, capability,
    )


def validate_tremorsense(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_tremorsense(
        context.instance, context.combat, context.actor, capability,
    )


def tremorsense(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_tremorsense_events(
        context.instance, context.combat, context.actor_id, context.actor, capability,
    )


def teleport(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_teleport_events(
        context.instance, context.combat, context.actor_id, context.actor,
        capability, context.intent,
    )


def validate_teleport(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_teleport(
        context.instance, context.combat, context.actor, capability, context.intent,
    )


def validate_breath_weapon(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_breath_weapon(
        context.instance, context.combat, context.actor, capability, context.intent,
    )


def breath_weapon(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_breath_weapon_events(
        context.instance, context.combat, context.actor,
        capability, context.intent, rng,
    )


def invisible(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._self_invisible_events(context.actor, capability.feature_id)


def validate_pact_weapon_bind(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    """The weapon itself decides; the declaration only says "bond one"."""

    return context.operations._validate_pact_weapon_bind(
        capability.payload_field, context.instance, context.actor, context.intent,
    )


def bind_pact_weapon(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._pact_weapon_bind_events(
        capability.payload_field, context.actor, context.intent, context.instance,
    )


def validate_pact_weapon_conjure(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    """A conjured pact weapon must be a Simple or Martial Melee weapon type."""

    return context.operations._validate_pact_weapon_conjure(
        capability.payload_field, context.instance, context.actor, context.intent,
    )


def conjure_pact_weapon(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._pact_weapon_conjure_events(
        capability.payload_field, context.actor, context.intent,
    )


def resistance_all(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._resistance_all_events(
        context.instance, context.combat, context.actor, capability.feature_id,
    )


def validate_quivering_palm_end(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    # The combat actor projection omits expired entries. No authoritative
    # planes exist, so ending the vibrations still requires an explicit assertion.
    if "quivering_palm" not in long_effects(context.actor):
        return "no creature is under Quivering Palm"
    if context.intent.get("same_plane") is not True:
        return "Quivering Palm requires an explicit same-plane assertion"
    return ""


def quivering_palm_end(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._quivering_palm_end_events(
        context.instance, context.combat, context.actor_id, context.actor, capability, rng,
    )


def holy_nimbus(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._holy_nimbus_events(
        context.instance, context.actor_id, context.actor, capability,
    )


def dragon_wings(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._dragon_wings_events(
        context.instance, context.actor_id, context.actor, capability,
    )


def validate_intimidating_presence(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_intimidating_presence(
        context.instance, context.combat, context.actor_id, context.actor,
        capability, context.intent,
    )


def intimidating_presence(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._intimidating_presence_events(
        context.instance, context.combat, context.actor_id, context.actor, capability,
        context.intent, rng,
    )


def validate_restore_feature_use(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    character = context.operations._feature_character(context.actor)
    feature_id = capability.feature_id
    if feature_usage_count(character, feature_id, feature_id) < 1:
        return "this feature has no use left to restore"
    # Preserve the established pool diagnostic. The shared affordability
    # check still owns spell slot shortages and the declared price.
    for cost in capability.cost.resources:
        if isinstance(cost, ResourceCost):
            state = resource_state(character, cost.resource_id)
            if int(state.get("current", 0) or 0) < cost.amount:
                return f"not enough {cost.resource_id} to restore this feature"
    return ""


def restore_feature_use(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    character = context.operations._feature_character(context.actor)
    feature_id = capability.feature_id
    before = feature_usage_count(character, feature_id, feature_id, USAGE_SCOPE_LONG_REST)
    return [{
        "type": "dnd2024.feature_usage.restored", "actor_id": context.actor_id,
        "owner": feature_id, "feature_id": feature_id,
        "scope": USAGE_SCOPE_LONG_REST,
        "before_count": before,
        "reason": "restored",
    }]


def heal(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._capability_heal_events(
        context.combat, context.actor, capability, context.intent, rng,
    )


def rage(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._capability_rage_events(
        context.instance, context.combat, context.actor, context.intent,
    )


def rage_sustain(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    # Refresh the sustain flag, not the original Rage duration.
    return [{
        "type": "dnd2024.condition.sustained", "target_id": context.actor_id,
        "condition": "rage",
    }]


def action_surge(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    # This separate slot cannot pay for a Magic action.
    return [{
        "type": "dnd2024.economy.granted", "actor_id": context.actor_id,
        "grants": {"surge_action": 1},
        "flags": {"action_surge_used": True},
    }]


def wild_resurgence_to_use(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Spend a spell slot to regain one Wild Shape use (SRD p42).

    Only usable when every use is gone -- ``exhausted_resource_id`` on the
    declaration, not a check here.  The slot spend is marked ``exchange`` so it
    does not also consume this turn's "cast with a slot" credit.
    """

    return context.operations._wild_resurgence_events(
        context.instance, context.combat, context.intent,
    )


def wild_resurgence_to_slot(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Spend one Wild Shape use for a level 1 slot (SRD p42).

    The two spends are declared in ``cost.resources``; this only creates the
    slot and records the once-per-long-rest direction, so the resource events
    are not emitted twice.
    """

    return context.operations._wild_resurgence_slot_events(
        context.instance, context.combat, context.intent,
    )


def validate_wild_resurgence_slot(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    """A spell slot of the declared level has to actually be unspent.

    ``payload_kind: slot_level`` only fixes the closed range (1..9).  Whether
    that level exists on this character is a fact about the character, so it is
    answered here, next to the event that spends it.
    """

    from ...dnd2024.combat.primitives import CombatIntentError  # local: avoid a cycle

    try:
        character = context.operations._canonical_for_actor(
            context.instance, str(context.intent["actor_id"]),
        )
        level = int(context.intent.get("slot_level") or 0)
        slots = (
            (character.get("spellcasting") or {}).get("class") or {}
        ).get("slots_current") or {}
        if int(slots.get(str(level), 0) or 0) < 1:
            raise CombatIntentError(f"no level {level} spell slot is available")
    except CombatIntentError as exc:
        return str(exc)
    return ""


def validate_nature_magician(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    """You cannot convert more uses than you still have.

    ``payload_limit`` caps the declaration at 4; the remaining bound is the
    character's current Wild Shape count, which the spend event would otherwise
    reject at apply time as "already spent" -- a confusing way to say this.
    """

    from ...dnd2024.combat.primitives import CombatIntentError  # local: avoid a cycle

    try:
        character = context.operations._canonical_for_actor(
            context.instance, str(context.intent["actor_id"]),
        )
        uses = int(context.intent.get("uses") or 0)
        current = int(resource_state(character, "wild_shape").get("current", 0) or 0)
        if uses > current:
            raise CombatIntentError(
                f"you only have {current} Wild Shape uses left"
            )
    except CombatIntentError as exc:
        return str(exc)
    return ""


def validate_wild_shape_assume(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    """Beast form, CR ceiling, flight, equipment modes -- before any spend.

    These used to hang off the ``form.assume`` intent's own validator.  On the
    capability channel the rejection has to happen here: raising during resolve
    would surface as a server error instead of a refused intent.
    """

    from ...dnd2024.combat.primitives import CombatIntentError  # local: avoid a cycle

    try:
        character = context.operations._canonical_for_actor(
            context.instance, str(context.intent["actor_id"]),
        )
        level = declaring_class_level(character, "druid")
        context.operations._validate_wild_shape_form(context.intent, level)
        context.operations._validate_known_form(
            character, level, str(context.intent.get("form_ref") or ""),
        )
    except CombatIntentError as exc:
        return str(exc)
    return ""


def wild_shape_assume(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Become a stat-block form (SRD p42)."""

    return context.operations._form_capability_events(
        context.instance, context.combat, {**context.intent, "mode": "assume"},
    )


def wild_shape_revert(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Return to your own body (SRD p42)."""

    return context.operations._form_capability_events(
        context.instance, context.combat, {**context.intent, "mode": "revert"},
    )


def natures_sanctuary(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Place the 15-foot Cube (SRD p43)."""

    return context.operations._nature_sanctuary_zone_events(
        context.instance, context.combat, context.intent,
    )


def natures_sanctuary_move(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Move the existing Cube as a Bonus Action."""

    return context.operations._nature_sanctuary_zone_events(
        context.instance, context.combat, {**context.intent, "mode": "move"},
    )


def nature_magician(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any = None,
) -> list[dict[str, Any]]:
    """Archdruid's Nature Magician: N Wild Shape uses become a 2N-level slot (SRD p43).

    The spend is not a fixed cost (N comes from the payload), so it happens
    here rather than in ``cost.resources``; the once-per-long-rest ledger is
    the ``archdruid`` resource, checked through ``pool_resource_id``.

    The events are built here rather than in a `combat/` helper: one kind, one
    real implementation (§6.12 keeps a machine-checked eye on that).
    """

    uses = int(context.intent.get("uses") or 0)
    return [
        {"type": "dnd2024.class_resource.spent", "actor_id": context.actor_id,
         "resource_id": "wild_shape", "amount": uses},
        # 两次长休之间一次：与 Wild Resurgence 的 use_to_slot 分账。
        {"type": "dnd2024.class_resource.spent", "actor_id": context.actor_id,
         "resource_id": "archdruid", "amount": 1},
        {"type": "dnd2024.spell.font_slot_created", "actor_id": context.actor_id,
         "slot_level": 2 * uses, "source": "archdruid_nature_magician"},
    ]


def innate_sorcery(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext, rng: Any,
) -> list[dict[str, Any]]:
    # The shared cost block has already paid. This only records which of the
    # two prices was paid, because Arcane Apotheosis and the audit both
    # distinguish "one use" from "two sorcery points".
    return context.operations._innate_sorcery_events(
        context.instance, context.combat, context.intent, capability,
    )


def validate_clockwork_device_create(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_clockwork_create(
        context.instance, context.actor, capability,
    )


def clockwork_device_create(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_clockwork_create_events(
        context.instance, context.actor, capability, context.intent,
    )


def validate_clockwork_device_activate(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_clockwork_activate(
        context.instance, context.actor, capability,
    )


def clockwork_device_activate(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_clockwork_activate_events(
        context.instance, context.actor, capability,
    )


def validate_clockwork_device_dismantle(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
) -> str:
    return context.operations._validate_species_clockwork_dismantle(
        context.instance, context.actor, capability,
    )


def clockwork_device_dismantle(
    capability: FeatureCapability, action: CapabilityAction, context: KindContext,
    rng: Any,
) -> list[dict[str, Any]]:
    return context.operations._species_clockwork_dismantle_events(
        context.instance, context.actor, capability,
    )
