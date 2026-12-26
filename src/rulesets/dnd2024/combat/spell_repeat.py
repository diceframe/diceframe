"""A spell that grants an action, read from the concentration instance.

A spell such as *Vampiric Touch* is not a class feature: it does not appear on
the character sheet, it exists only while the spell it belongs to is alive, and
it disappears the moment concentration ends.  What it grants, though, is the
same thing a class feature grants -- one action, at a declared price, resolved
through the same kind handler -- so it is a **second source** of capabilities,
not a second capability channel.

The source is the concentration instance the reducer already writes onto the
canonical character (``reducer_conditions._reduce_concentration_started``) and
the view already projects into the actor (``view._player_view``).  Nothing new
is stored, and nothing is written to the sheet: ending concentration removes the
capability because the instance it was derived from is gone.

Only actors that have a concentration instance can own one of these.  Enemies
currently have none (the reducer writes them for players and companions only),
which is a pre-existing boundary recorded in the task spec, not a decision made
here.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Mapping

from ..features.models import (
    CapabilityAction,
    CapabilityCost,
    CapabilityCostView,
    CombatCapabilityView,
    FeatureCapability,
)
from .clockwork_devices import (
    clockwork_device_views,
    declared_clockwork,
)
from .primitives import CombatIntentError, slot_available
from .summon_command import (
    capability_views as command_views,
    command_summon_events,
    declared as declared_command,
    expiry_events as command_expiry,
    validate_command_summon,
)
from .spell_constructs import (
    capability_views as construct_views,
    construct_maneuver_events,
    declared as declared_construct,
    expiry_events as construct_expiry,
    validate_construct_maneuver,
)

if TYPE_CHECKING:
    from ..features.resolver import Dnd2024ClassFeatureResolver
    from ..spells.catalog import Dnd2024SpellCatalog
    from .catalog import Dnd2024CombatCatalog

#: The ``capability_id`` namespace.  A prefix is how the two sources stay
#: distinguishable without a second registry: the feature catalog never returns
#: an id that starts with this, so ``declared`` answering after it is safe.
REPEAT_PREFIX = "spell_repeat:"

#: Costs this slice can charge for a repeat.  A reaction or a free repeat is a
#: different rule (and a different economy slot), so it must be added here
#: deliberately -- never spelled by a fallback.
REPEAT_COSTS = frozenset({"action", "bonus_action"})


def capability_id(spell_ref: str) -> str:
    """The capability id one spell's repeat is declared under."""

    return f"{REPEAT_PREFIX}{spell_ref}"


def _concentration(actor: Mapping[str, Any]) -> Mapping[str, Any] | None:
    instance = actor.get("concentration")
    return instance if isinstance(instance, Mapping) else None


def _repeat_effect(
    effects: Mapping[str, Mapping[str, Any]], spell_ref: str,
) -> Mapping[str, Any] | None:
    effect = effects.get(str(spell_ref).removeprefix("spell:"))
    if not isinstance(effect, Mapping):
        return None
    repeat = effect.get("repeat")
    return repeat if isinstance(repeat, Mapping) else None


def declared(
    effects: Mapping[str, Mapping[str, Any]],
    actor: Mapping[str, Any],
    wanted: str,
) -> FeatureCapability | None:
    """The capability a live concentration instance declares under ``wanted``.

    Returns ``None`` for every id this source does not own -- wrong prefix, a
    spell the actor is not concentrating on, a spell with no ``repeat``, or a
    price outside the closed set.  ``None`` is the same answer validation and
    resolution both use, so a forged id cannot take a different path than a
    legitimate one.
    """

    wanted = str(wanted or "")
    if not wanted.startswith(REPEAT_PREFIX):
        return None
    spell_ref = wanted[len(REPEAT_PREFIX):]
    instance = _concentration(actor)
    if instance is None or str(instance.get("spell_ref") or "") != spell_ref:
        return None
    repeat = _repeat_effect(effects, spell_ref)
    if repeat is None:
        return None
    cost = str(repeat.get("cost") or "")
    if cost not in REPEAT_COSTS:
        return None
    return FeatureCapability(
        id=wanted,
        # The spell is the grantor.  It is not a feature id and cannot collide
        # with one: the feature catalog is keyed by ``(owner, id)`` and this
        # value always carries the ``spell:`` prefix.
        feature_id=spell_ref,
        cost=CapabilityCost(slot=cost),
        requires_hostile_target=False,
        actions=(CapabilityAction(kind="repeat_spell"),),
        target_kind="creature",
    )


def views(
    effects: Mapping[str, Mapping[str, Any]],
    spells: Any,
    actor: Mapping[str, Any],
    economy: Mapping[str, Any],
    *,
    include_unavailable: bool = False,
) -> tuple[CombatCapabilityView, ...]:
    """The live repeat as one availability row, or nothing.

    ``current`` is read off the same ``slot_available`` the commit check uses,
    so the panel never offers a button the server would then refuse.  An
    unpayable repeat is omitted unless the caller asked for the reason --
    "include_unavailable" is the caller's question, not this function's.
    """

    instance = _concentration(actor)
    if instance is None:
        return ()
    spell_ref = str(instance.get("spell_ref") or "")
    capability = declared(effects, actor, capability_id(spell_ref))
    if capability is None:
        return ()
    slot = capability.cost.slot
    usable = slot_available(economy, slot)
    if not usable and not include_unavailable:
        return ()
    spell = spells.get(spell_ref) or {}
    effect = effects.get(spell_ref.removeprefix("spell:")) or {}
    return (CombatCapabilityView(
        id=capability.id,
        feature_id=capability.feature_id,
        name=str(spell.get("name") or spell_ref),
        available=usable,
        blocked_reason="" if usable else f"no {slot} left this turn",
        requires_hostile_target=False,
        # "Needs a target" and "needs a hostile target" are two questions.
        # The panel only sends ``target_id`` when it is told a target exists;
        # this spell may target any creature, so only the first is true.
        requires_target=True,
        costs=(CapabilityCostView(
            kind=slot, name=slot, amount=1,
            current=1 if usable else 0, maximum=1,
        ),),
        target_kind="creature",
        range_ft=int(effect.get("range") or 0),
        range_kind=str(effect.get("range_kind") or ""),
    ),)


def self_heal_events(
    actor: Mapping[str, Any],
    actor_id: str,
    damage: int,
    fraction: float,
    spell_ref: str,
) -> list[dict[str, Any]]:
    """The caster's share of the damage just dealt.

    Derived from the damage actually dealt (after critical doubling and after
    resistance), never from a fresh roll: the rule is "half the amount of
    Necrotic damage dealt", not "half of the dice".  ``heal_from_damage`` keeps
    that provenance in the event so a reader can check the arithmetic without
    re-deriving the whole attack.
    """

    heal = int(int(damage) * float(fraction))
    if heal <= 0:
        return []
    conditions = actor.get("conditions") or {}
    blocked = "cannot_regain_hp" in conditions
    return [{
        "type": "resource.changed", "resource": "hp", "target_id": actor_id,
        "delta": 0 if blocked else heal, "amount": 0 if blocked else heal,
        "healing": True, "heal_from_damage": int(damage), "spell_ref": spell_ref,
        **({"blocked_by": "cannot_regain_hp"} if blocked else {}),
    }]


class CombatSpellRepeatMixin:
    """The one predicate both capability callers ask, plus its handler bodies."""

    __slots__ = ()

    if TYPE_CHECKING:
        # Supplied by the combat engine and its other mixins; no runtime state.
        def _actor_view(
            self, instance: Any, combat: dict[str, Any], actor_id: str,
        ) -> dict[str, Any]: ...
        def _distance(self, combat: dict[str, Any], first: str, second: str) -> int: ...
        @staticmethod
        def _feature_character(actor: dict[str, Any]) -> dict[str, Any]: ...
        def _spell_events(
            self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
            *, repeat: bool = False,
        ) -> list[dict[str, Any]]: ...
        catalog: Dnd2024CombatCatalog
        features: Dnd2024ClassFeatureResolver
        spells: Dnd2024SpellCatalog

    def _declared_capability(
        self, actor: dict[str, Any], capability_id_wanted: str,
    ) -> FeatureCapability | None:
        """The declaration for ``capability_id``, whichever source owns it.

        Validation, resolution and the availability projection all call this
        instead of asking the feature catalog directly.  One predicate is what
        keeps a forged id from being rejected by one caller and accepted by
        another.
        """

        feature_capability = self.features.declared_capability(
            self._feature_character(actor), capability_id_wanted,
        )
        if feature_capability is not None:
            return feature_capability
        construct_capability = declared_construct(
            self.catalog.spell_effects, actor, capability_id_wanted,
        )
        if construct_capability is not None:
            return construct_capability
        command_capability = declared_command(
            self.catalog.spell_effects, actor, capability_id_wanted,
        )
        if command_capability is not None:
            return command_capability
        clockwork_capability = declared_clockwork(actor, capability_id_wanted)
        if clockwork_capability is not None:
            return clockwork_capability
        return declared(self.catalog.spell_effects, actor, capability_id_wanted)

    def _construct_views(
        self, actor: dict[str, Any], economy: dict[str, Any],
        *, include_unavailable: bool = False,
    ) -> tuple[CombatCapabilityView, ...]:
        return construct_views(
            self.catalog.spell_effects, self.spells, actor, economy,
            include_unavailable=include_unavailable,
        )

    def _device_views(
        self, actor: dict[str, Any], economy: dict[str, Any],
        *, include_unavailable: bool = False, language: str = "",
    ) -> tuple[CombatCapabilityView, ...]:
        return clockwork_device_views(
            actor, economy,
            include_unavailable=include_unavailable, language=language,
        )

    def _validate_construct_maneuver(
        self, capability: FeatureCapability, context: Any,
    ) -> None:
        validate_construct_maneuver(self, capability, context)

    def _construct_maneuver_events(
        self, capability: FeatureCapability, context: Any, rng: Any,
    ) -> list[dict[str, Any]]:
        return construct_maneuver_events(self, capability, context, rng)

    def _validate_command_summon(
        self, capability: FeatureCapability, context: Any,
    ) -> None:
        validate_command_summon(self, capability, context)

    def _command_summon_events(
        self, capability: FeatureCapability, context: Any, rng: Any,
    ) -> list[dict[str, Any]]:
        return command_summon_events(self, capability, context, rng)

    def _spell_repeat_views(
        self, actor: dict[str, Any], economy: dict[str, Any],
        *, include_unavailable: bool = False, language: str = "",
    ) -> tuple[CombatCapabilityView, ...]:
        if actor.get("kind") not in {"player", "companion"}:
            return ()
        repeat_views = views(
            self.catalog.spell_effects, self.spells, actor, economy,
            include_unavailable=include_unavailable,
        )
        commands = command_views(
            self.catalog.spell_effects, self.spells, actor, economy,
            include_unavailable=include_unavailable, language=language,
        )
        return (*repeat_views, *commands)

    def _repeat_spell_effect(self, capability: FeatureCapability) -> dict[str, Any]:
        effect = self.catalog.spell_effects.get(
            str(capability.feature_id).removeprefix("spell:"),
        )
        if not isinstance(effect, dict):  # pragma: no cover - declaration guards this
            raise CombatIntentError("this spell has no declared effect")
        return effect

    def _validate_repeat_spell_target(
        self, capability: FeatureCapability, target_id: str, actor_id: str, context: Any,
    ) -> None:
        """The repeat targets another living creature within the spell's reach.

        The target arrives as an argument rather than being read off the intent:
        naming an intent key belongs to the declaration layer, and this package
        records every such read as coupling debt.  Reach is the declaration's
        ``range`` (5 feet for a touch spell), checked before the Action is spent.
        """

        if not target_id:
            raise CombatIntentError("this spell's repeat needs a target")
        if target_id == actor_id:
            raise CombatIntentError("this spell's repeat targets another creature")
        target = self._actor_view(context.instance, context.combat, target_id)
        if int(target.get("hp", 0) or 0) <= 0:
            raise CombatIntentError("this spell's repeat needs a living target")
        reach = int(self._repeat_spell_effect(capability).get("range") or 0)
        if reach and self._distance(context.combat, actor_id, target_id) > reach:
            raise CombatIntentError(
                f"this spell's repeat reaches {reach} feet"
            )

    def _repeat_spell_events(
        self, capability: FeatureCapability, target_id: str, context: Any, rng: Any,
    ) -> list[dict[str, Any]]:
        """One more attack with the spell already running.

        It goes through the ordinary spell pipeline with ``repeat`` set: same
        attack roll, same damage, same concentration checks on the target, but
        no slot, no new concentration, and no "spell cast" event -- the spell
        was cast when it started, not now.
        """

        spell_ref = str(capability.feature_id)
        spell = self.spells.get(spell_ref) or {}
        repeat_intent = {
            "actor_id": context.actor_id,
            "spell_ref": spell_ref,
            "target_ids": [target_id],
            # The spell's own level, not a slot level: nothing is spent, and
            # the damage formula reads it only to know which upcast step is
            # zero.
            "slot_level": int(spell.get("level") or 0),
        }
        return self._spell_events(
            context.instance, context.combat, repeat_intent, rng, repeat=True,
        )


# The engine imports its expiry hooks through this module so that adding a new
# expiry source does not grow ``engine.py`` past the size ratchet.
def construct_expiry_events(
    engine: Any, instance: Any, combat: dict[str, Any], *, end_concentration: Any,
) -> list[dict[str, Any]]:
    return construct_expiry(
        engine, instance, combat, end_concentration=end_concentration,
    )


def combat_expiry_events(
    engine: Any, instance: Any, combat: dict[str, Any], *, end_concentration: Any,
) -> list[dict[str, Any]]:
    """Every non-zone combat expiry: constructs, then expired summon control."""

    events = construct_expiry(
        engine, instance, combat, end_concentration=end_concentration,
    )
    events.extend(command_expiry(engine, instance, combat))
    return events
