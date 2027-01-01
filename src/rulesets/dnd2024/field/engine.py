"""The field (out-of-combat) settlement path for D&D 2024.

``Dnd2024FieldEngine`` is a thin mixin in front of :class:`Dnd2024CombatEngine`:
while a combat is not active it takes over ``validate_intent`` and
``resolve_intent``, and while a combat is active every call goes straight to
``super()`` so in-combat behaviour is unchanged byte for byte.

The field path shares the combat action semantics -- the same event builders,
the same reducer, the same canonical state -- and changes only what the absence
of initiative means:

* the scope whitelist is :func:`field.scope.classify` (the single hostile /
  non-hostile predicate);
* there is no action economy and no battle map: economy events are filtered
  out of the batch and action-economy gates are skipped;
* the actor comes from ``submitted_by`` (a player acts only for their own
  character; a GM may host an AI-controlled seat or a companion as before),
  and the shared eligibility gate applies;
* the result carries ``time_cost_seconds`` for the service layer to move the
  world clock in the same transaction.

Standing effects get a world-clock deadline here (``field.expiry``): one
round is one minute outside initiative, and concentration is read from the
spell catalogue even when no spell effect is declared.  The sweep reuses the
combat predicates, so the same state never expires by two different rules.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from json import dumps
from typing import TYPE_CHECKING, Any

from src.engine.modules import ruleset_runtime
from src.engine.player_control import is_ai_controlled
from src.localization.messages import t
from src.rulesets.events import stable_batch_id

from ..character.attunement import AttunementError, canonical_item_ref
from ..combat.action_adapter import spell_target_limit
from ..combat.adjudication_spells import AdjudicationCombatRefusal
from ..combat.clockwork_devices import clockwork_capability_table
from ..combat.engine import Dnd2024CombatEngine
from ..combat.invocation_effects import cast_route_refusal
from ..combat.ongoing_effects import drop_world_clock_conditions
from ..combat.primitives import CombatIntentError, actor_kind, world_minutes
from ..combat.check_modes import condition_flags
from ..combat.disintegrate import revival_forbidden_refusal
from ..combat.revive_window import (
    effective_dead_minutes,
    revive_remains_refusal,
    revive_window_refusal,
)
from ..combat.reducer_common import canonical_actor_character
from ..features.attack_declarations import validate_uses
from ..features.combat import species_capability_projection
from ..items.activation import ItemActivationError, validate_activation_declaration
from ..items.activation_save import ACTIVATION_SAVE_MODES
from ..spells.adjudications import adjudication_entry, has_branch, spell_adjudication_ids
from ..spells.casting_time_modes import casting_time_mode_refusal, field_casting_time_seconds
from ..combat.turn_control import TurnControlRefusal
from ..spells.removal import remove_condition_refusal
from ..spells.wish import WishRefusal, has_wish_keys, wish_stress_tail_events
from ..spells.casting import free_cast_resource, spell_caster, spell_cost_events
from ..spells.feat_spells import concentration_holder
from ..spells.ritual import can_cast_as_ritual, spellbook_refs
from ..timeunits import (
    SECONDS_PER_ROUND,
    action_clock_advance_minutes,
)
from .adjudications import (
    AdjudicationRefusal,
    RESOLVE_INTENT_TYPE,
    adjudication_cast_events,
    adjudication_id_for,
    adjudication_resolve_events,
    validate_adjudication_cast,
    validate_adjudication_declaration_items,
    validate_adjudication_durations,
    validate_adjudication_holders,
    validate_adjudication_resolve,
)
from .availability import field_available_intents
from .communications import (
    COMM_INTENT_TYPES,
    CommRefusal,
    comm_intent_events,
    validate_comm_intent,
)
from .eligibility import field_action_eligible
from .expiry import (
    field_expiry_events,
    minutes_for_effect,
    minutes_for_narrative,
    narrative_is_permanent,
    needs_deadline,
    stamp_field_expiry,
)
from .facts import scene_intent_events, validate_scene_intent
from .facts_schema import SCENE_INTENT_TYPES, SceneFactError
from .override import (
    OverrideRefusal,
    override_cast_events,
    override_requested,
    validate_override_cast,
)
from .death_time import (
    DEATH_TIME_INTENT_TYPE,
    DeathTimeRefusal,
    death_time_events,
    validate_death_time_resolve,
)
from .revive import (
    RESURRECTION_TAX_MINUTES,
    REVIVE_SEMANTICS,
    UNSUPPORTED_MESSAGE,
    is_fully_implemented,
    revive_definition,
    revive_events,
)
from .wish import field_wish_cast_events, validate_wish_field_cast
from .scope import (
    FIELD_ACTION_UNSUPPORTED,
    FIELD_INTENT_TYPES,
    HOSTILE_ACTION_REQUIRES_COMBAT,
    SPELL_NOT_DECLARED_FOR_FIELD,
    UNSUPPORTED,
    ScopeDecision,
    classify,
)
from .world_effects import (
    CLEAR_INTENT_TYPE,
    SET_INTENT_TYPE,
    WORLD_EFFECT_INTENT_TYPES,
    WorldEffectRefusal,
    validate_world_effect_intent,
    world_effect_clear_events,
    world_effect_set_events,
)

#: Ritual casting adds ten minutes to the spell's casting time (SRD).
RITUAL_SURCHARGE_SECONDS = 10 * 60

#: Combat-only spell modifiers that are meaningless without turns.
_COMBAT_ONLY_SPELL_KEYS = (
    "metamagic", "overchannel", "spend_luck", "retarget_mark", "preserve_remains",
)

#: Economy / battle-map events that must never enter a field batch.  Resource,
#: condition, concentration, form and item events are kept.
_FIELD_DROPPED_EVENTS = frozenset({
    "dnd2024.weapon.swapped",
    "dnd2024.action.spent",
    "dnd2024.reaction.spent",
    "dnd2024.economy.granted",
    "dnd2024.turn_window.closed",
    "dnd2024.metamagic.applied",
    "dnd2024.metamagic.free_used",
    "dnd2024.capability.used",
    "dnd2024.attack.spent",
    "dnd2024.attack_roll.recorded",
    "dnd2024.attack_mark.set",
    "dnd2024.attack_mark.cleared",
    "dnd2024.movement.granted",
    "dnd2024.position.changed",
})

#: A neutral action economy used only to ask capability / item availability
#: outside combat: every slot is affordable, so only real gates can refuse.
_FIELD_ECONOMY = {
    "action": 1, "bonus_action": 1, "reaction": 1, "field_mode": True,
}

#: Events whose reducer writes the "already cast with a slot this turn" flag.
#: Outside combat that flag has no owner, so the reducer must not write it.
_ECONOMY_FLAG_EVENTS = frozenset({
    "dnd2024.spell.slot_spent",
    "dnd2024.spell.font_slot_spent",
})

_MESSAGES = {
    HOSTILE_ACTION_REQUIRES_COMBAT: "hostile actions require combat",
    FIELD_ACTION_UNSUPPORTED: "this action is not supported out of combat",
    SPELL_NOT_DECLARED_FOR_FIELD: "this spell is not declared for field play",
}


class _FieldRefusal(Exception):
    """Stable-code refusal for a field intent (not a generic validation error)."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message)
        self.code = code
        self.message = message or _MESSAGES.get(code, code)


def _field_rejection(decision: ScopeDecision) -> dict[str, Any]:
    return {
        "ok": False,
        "code": decision.code,
        "error": _MESSAGES.get(decision.code, decision.code),
    }


def _field_ritual_flag(intent: dict[str, Any]) -> bool:
    """``ritual`` must be a real boolean: it decides whether a slot is spent."""

    value = intent.get("ritual", False)
    if not isinstance(value, bool):
        raise CombatIntentError("ritual must be a boolean")
    return value


def _field_target_ids(intent: dict[str, Any], actor_id: str) -> list[str]:
    raw = intent.get("target_ids")
    values = raw if isinstance(raw, list) else [intent.get("target_id")]
    return [
        actor_id if str(item) == "self" else str(item)
        for item in values if str(item or "")
    ]


def _field_normalized_intent(intent: dict[str, Any], actor_id: str) -> dict[str, Any]:
    """Resolve the ``self`` target alias to the acting canonical actor id."""

    raw_ids = intent.get("target_ids")
    has_alias = intent.get("target_id") == "self" or (
        isinstance(raw_ids, list) and any(str(item) == "self" for item in raw_ids)
    )
    if not has_alias:
        return intent
    normalized = dict(intent)
    if normalized.get("target_id") == "self":
        normalized["target_id"] = actor_id
    if isinstance(raw_ids, list):
        normalized["target_ids"] = [
            actor_id if str(item) == "self" else item for item in raw_ids
        ]
    return normalized


def _field_filter_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop economy events and stamp the audit context on spell casts."""

    filtered: list[dict[str, Any]] = []
    for event in events:
        event_type = str(event.get("type") or "")
        if event_type in _FIELD_DROPPED_EVENTS:
            continue
        if event_type == "dnd2024.spell.cast":
            event = {**event, "context": "field"}
        filtered.append(event)
    return filtered


class Dnd2024FieldMixin:
    """Field-action routing in front of the combat engine."""

    if TYPE_CHECKING:
        bundle: Any
        catalog: Any
        spells: Any
        features: Any
        _field_capabilities: dict[str, Any] | None

        def read_state(self, instance: Any) -> dict[str, Any]: ...
        def initialize_state(self, instance: Any) -> dict[str, Any]: ...
        def _actor_view(self, instance: Any, combat: dict[str, Any], actor_id: str) -> dict[str, Any]: ...
        def _companion(self, instance: Any, raw_id: str) -> dict[str, Any]: ...
        def _canonical_for_actor(self, instance: Any, actor_id: str) -> dict[str, Any]: ...
        def _declared_capability(self, actor: dict[str, Any], capability_id: str) -> Any: ...
        def _feature_character(self, actor: dict[str, Any]) -> dict[str, Any]: ...
        def _validate_class_capability(
            self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
            actor: dict[str, Any], economy: dict[str, Any],
        ) -> None: ...
        def _validate_item_activation(
            self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
            actor: dict[str, Any], economy: dict[str, Any],
        ) -> None: ...
        def _spell_events(
            self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _class_capability_events(
            self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _activate_item_events(
            self, instance: Any, combat: dict[str, Any], intent: dict[str, Any], rng: Any,
        ) -> list[dict[str, Any]]: ...
        def _reduce_event(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None: ...
        def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]: ...
        def resolve_intent(
            self, instance: Any, intent: dict[str, Any], rng: Any,
        ) -> dict[str, Any]: ...
        def _validate(self, instance: Any, intent: dict[str, Any]) -> None: ...

    # -- dispatch ---------------------------------------------------------

    @staticmethod
    def _field_combat_active(state: dict[str, Any]) -> bool:
        return str((state.get("combat") or {}).get("status") or "") == "active"

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        state = self.read_state(instance)
        actions = super().available_intents(instance, actor_id)
        if self._field_combat_active(state):
            return actions
        return [*actions, *field_available_intents(self, instance, actor_id)]

    def _field_capability_table(
        self, character: Any = None, actor: Any = None,
    ) -> dict[str, Any]:
        cached = self._field_capabilities
        if cached is None:
            found: dict[str, Any] = {}
            for definition in self.features.catalog.features_by_key.values():
                for capability in getattr(definition, "capabilities", ()) or ():
                    found[capability.id] = capability
            for definition in self.features.feat_definitions.values():
                for capability in getattr(definition, "capabilities", ()) or ():
                    found[capability.id] = capability
            cached = found
            self._field_capabilities = cached
        if not isinstance(character, Mapping) and not isinstance(actor, Mapping):
            return cached
        merged = dict(cached)
        if isinstance(character, Mapping):
            for owner in species_capability_projection(self.bundle, character)[0]:
                for capability in owner.capabilities:
                    merged.setdefault(capability.id, capability)
        if isinstance(actor, Mapping):
            merged.update(clockwork_capability_table(actor))
        return merged

    def _field_decision(self, instance: Any, intent: Any) -> ScopeDecision | None:
        character = None
        actor = None
        if isinstance(intent, Mapping):
            actor_id = intent.get("actor_id")
            if isinstance(actor_id, str) and actor_id:
                try:
                    character = self._canonical_for_actor(instance, actor_id)
                    actor = self._actor_view(
                        instance, self.read_state(instance)["combat"], actor_id,
                    )
                except CombatIntentError:
                    character = None
                    actor = None
        decision = classify(
            intent,
            spell_effects=self.catalog.spell_effects,
            spells=self.spells,
            capabilities=self._field_capability_table(character, actor),
            adjudication_spells=spell_adjudication_ids(self.bundle),
            revive_spells=frozenset(
                key.removeprefix('spell:') for key in REVIVE_SEMANTICS
            ),
        )
        if decision.kind == UNSUPPORTED and decision.reason == "intent_type_unsupported":
            # Not a field intent and not hostile: combat.start, encounter.*,
            # end_turn and the rest keep their existing combat-engine handling.
            return None
        return decision

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
        if (
            isinstance(intent, dict)
            and str(intent.get("type") or "") == RESOLVE_INTENT_TYPE
        ):
            state = self.read_state(instance)
            try:
                validate_adjudication_resolve(instance, state, intent)
            except AdjudicationRefusal as exc:
                return {"ok": False, "code": exc.code, "error": exc.message}
            return {"ok": True}
        if (
            isinstance(intent, dict)
            and str(intent.get("type") or "") in WORLD_EFFECT_INTENT_TYPES
        ):
            state = self.read_state(instance)
            try:
                validate_world_effect_intent(
                    state, intent, self.bundle, self.spells,
                    submitted_by=str(intent.get("submitted_by") or ""),
                    gm_uid=str(getattr(instance, "gm_uid", "") or ""),
                )
            except WorldEffectRefusal as exc:
                return {"ok": False, "code": exc.code, "error": exc.message}
            return {"ok": True}
        if (
            isinstance(intent, dict)
            and str(intent.get("type") or "") == DEATH_TIME_INTENT_TYPE
        ):
            state = self.read_state(instance)
            try:
                validate_death_time_resolve(instance, state, intent)
            except DeathTimeRefusal as exc:
                return {"ok": False, "code": exc.code, "error": exc.message}
            return {"ok": True}
        if isinstance(intent, dict) and str(intent.get("type") or "") in SCENE_INTENT_TYPES:
            try:
                validate_scene_intent(
                    instance, intent,
                    submitted_by=str(intent.get("submitted_by") or ""),
                    gm_uid=str(getattr(instance, "gm_uid", "") or ""),
                )
            except SceneFactError as exc:
                return {"ok": False, "code": exc.code, "error": str(exc)}
            except CombatIntentError as exc:
                return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
            return {"ok": True}
        if isinstance(intent, dict) and str(intent.get("type") or "") in COMM_INTENT_TYPES:
            state = self.read_state(instance)
            try:
                validate_comm_intent(instance, state, intent)
            except CommRefusal as exc:
                return {"ok": False, "code": exc.code, "error": exc.message}
            return {"ok": True}
        state = self.read_state(instance)
        if self._field_combat_active(state):
            try:
                self._validate(instance, intent)
            except (AdjudicationCombatRefusal, WishRefusal) as exc:
                return {"ok": False, "code": exc.code, "error": str(exc)}
            except TurnControlRefusal as exc:
                return {"ok": False, "code": exc.code, "error": str(exc)}
            except CombatIntentError as exc:
                return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
            return {"ok": True}
        if (
            isinstance(intent, Mapping)
            and str(intent.get("type") or "") in FIELD_INTENT_TYPES
        ):
            try:
                self._field_actor_scope(instance, state, intent)
            except CombatIntentError as exc:
                return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
        decision = self._field_decision(instance, intent)
        if decision is None:
            return super().validate_intent(instance, intent)
        if not decision.allowed:
            return _field_rejection(decision)
        try:
            self._validate_field_intent(instance, state, intent, decision)
        except (_FieldRefusal, WishRefusal) as exc:
            return {"ok": False, "code": exc.code, "error": exc.message}
        except CombatIntentError as exc:
            return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
        return {"ok": True}

    def _resolve_adjudication_intent(
        self, instance: Any, intent: dict[str, Any],
    ) -> dict[str, Any]:
        intent_id = str(intent.get("intent_id") or "")
        prior = next(
            (
                item for item in ruleset_runtime.event_ledger(instance)
                if item.get("intent_id") == intent_id
            ),
            None,
        )
        if prior is not None:
            expected = intent.get("expected_version")
            if (
                isinstance(expected, bool) or not isinstance(expected, int)
                or str(prior.get("batch_id") or "") != stable_batch_id(intent, expected)
            ):
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.combat.engine.intent_id_conflict"),
                }
            return {"ok": True, "event_batch": deepcopy(prior), "replayed": True}
        state = self.read_state(instance)
        try:
            validate_adjudication_resolve(instance, state, intent)
        except AdjudicationRefusal as exc:
            return {"ok": False, "code": exc.code, "error": exc.message}
        state = self.initialize_state(instance)
        resolved = adjudication_resolve_events(
            instance, state, intent, now_minute=int(self._logical_minutes(instance)),
        )
        events: list[dict[str, Any]] = [{
            "type": "intent.submitted", "intent_type": RESOLVE_INTENT_TYPE,
            "actor_id": str(resolved[0].get("actor_id") or "") if resolved else "",
            "submitted_by": str(intent.get("submitted_by") or ""),
            "context": "field",
        }, *resolved]
        expected = int(intent["expected_version"])
        batch = {
            "batch_id": stable_batch_id(intent, expected),
            "intent_id": intent_id,
            "intent_type": RESOLVE_INTENT_TYPE,
            "expected_version": expected,
            "result_version": expected + 1,
            "events": events,
            "source_ref": "srd-5.2.1:spell-adjudication",
        }
        return {
            "ok": True,
            "event_batch": batch,
            "pending_decision": None,
            "time_cost_seconds": None,
        }

    def _resolve_world_effect_intent(
        self, instance: Any, intent: dict[str, Any],
    ) -> dict[str, Any]:
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        if not gm_uid or str(intent.get("submitted_by") or "") != gm_uid:
            return {
                "ok": False,
                "code": "world_effect_gm_only",
                "error": "only the GM can record or clear world effects",
            }
        intent_id = str(intent.get("intent_id") or "")
        prior = next(
            (
                item for item in ruleset_runtime.event_ledger(instance)
                if item.get("intent_id") == intent_id
            ),
            None,
        )
        if prior is not None:
            expected = intent.get("expected_version")
            if (
                isinstance(expected, bool) or not isinstance(expected, int)
                or str(prior.get("batch_id") or "") != stable_batch_id(intent, expected)
            ):
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.combat.engine.intent_id_conflict"),
                }
            return {"ok": True, "event_batch": deepcopy(prior), "replayed": True}
        state = self.read_state(instance)
        try:
            action = validate_world_effect_intent(
                state, intent, self.bundle, self.spells,
                submitted_by=str(intent.get("submitted_by") or ""),
                gm_uid=str(getattr(instance, "gm_uid", "") or ""),
            )
        except WorldEffectRefusal as exc:
            return {"ok": False, "code": exc.code, "error": exc.message}
        self.initialize_state(instance)
        now_minute = int(self._logical_minutes(instance))
        intent_type = str(intent.get("type") or "")
        actor_id = ""
        try:
            if intent_type == SET_INTENT_TYPE:
                part = action["part"]
                spell = action["spell"]
                from_catalog = part.get("duration_from") == "catalog"
                events = world_effect_set_events(
                    action, now_minute=now_minute,
                    catalog_minutes=(
                        minutes_for_narrative(spell) if from_catalog else None
                    ),
                    catalog_permanent=(
                        narrative_is_permanent(spell) if from_catalog else False
                    ),
                )
                actor_id = str(action.get("actor_id") or "")
            elif intent_type == CLEAR_INTENT_TYPE:
                events = world_effect_clear_events(action, now_minute=now_minute)
            else:  # pragma: no cover - validation guards this
                raise CombatIntentError("not a world effect intent")
        except WorldEffectRefusal as exc:
            return {"ok": False, "code": exc.code, "error": exc.message}
        expected = int(intent["expected_version"])
        batch = {
            "batch_id": stable_batch_id(intent, expected),
            "intent_id": intent_id,
            "intent_type": intent_type,
            "expected_version": expected,
            "result_version": expected + 1,
            "events": [{
                "type": "intent.submitted", "intent_type": intent_type,
                "actor_id": actor_id,
                "submitted_by": str(intent.get("submitted_by") or ""),
                "context": "field",
            }, *events],
            "source_ref": "srd-5.2.1:world-effect",
        }
        return {
            "ok": True,
            "event_batch": batch,
            "pending_decision": None,
            "time_cost_seconds": None,
        }

    def _resolve_comm_intent(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        intent_id = str(intent.get("intent_id") or "")
        prior = next(
            (
                item for item in ruleset_runtime.event_ledger(instance)
                if item.get("intent_id") == intent_id
            ),
            None,
        )
        if prior is not None:
            expected = intent.get("expected_version")
            if (
                isinstance(expected, bool) or not isinstance(expected, int)
                or str(prior.get("batch_id") or "") != stable_batch_id(intent, expected)
            ):
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.combat.engine.intent_id_conflict"),
                }
            return {"ok": True, "event_batch": deepcopy(prior), "replayed": True}
        validation = self.validate_intent(instance, intent)
        if not validation["ok"]:
            return validation
        state = self.initialize_state(instance)
        resolved = comm_intent_events(
            instance, state, intent,
            at_minute=int(self._logical_minutes(instance)), rng=rng,
        )
        events: list[dict[str, Any]] = [{
            "type": "intent.submitted",
            "intent_type": str(intent.get("type") or ""),
            "actor_id": str(intent.get("actor_id") or ""),
            "submitted_by": str(intent.get("submitted_by") or ""),
            "context": "field",
        }, *resolved]
        expected = int(intent["expected_version"])
        batch = {
            "batch_id": stable_batch_id(intent, expected),
            "intent_id": intent_id,
            "intent_type": str(intent.get("type") or ""),
            "expected_version": expected,
            "result_version": expected + 1,
            "events": events,
            "source_ref": "srd-5.2.1:communication-links",
        }
        return {
            "ok": True,
            "event_batch": batch,
            "pending_decision": None,
            "time_cost_seconds": None,
        }

    def _resolve_death_time_intent(
        self, instance: Any, intent: dict[str, Any],
    ) -> dict[str, Any]:
        intent_id = str(intent.get("intent_id") or "")
        prior = next(
            (
                item for item in ruleset_runtime.event_ledger(instance)
                if item.get("intent_id") == intent_id
            ),
            None,
        )
        if prior is not None:
            expected = intent.get("expected_version")
            if (
                isinstance(expected, bool) or not isinstance(expected, int)
                or str(prior.get("batch_id") or "") != stable_batch_id(intent, expected)
            ):
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.combat.engine.intent_id_conflict"),
                }
            return {"ok": True, "event_batch": deepcopy(prior), "replayed": True}
        state = self.read_state(instance)
        try:
            validate_death_time_resolve(instance, state, intent)
        except DeathTimeRefusal as exc:
            return {"ok": False, "code": exc.code, "error": exc.message}
        events: list[dict[str, Any]] = [{
            "type": "intent.submitted", "intent_type": DEATH_TIME_INTENT_TYPE,
            "actor_id": str(intent.get("target_id") or ""),
            "submitted_by": str(intent.get("submitted_by") or ""),
            "context": "field",
        }, *death_time_events(
            instance, intent, now_minute=world_minutes(instance),
        )]
        expected = int(intent["expected_version"])
        batch = {
            "batch_id": stable_batch_id(intent, expected),
            "intent_id": intent_id,
            "intent_type": DEATH_TIME_INTENT_TYPE,
            "expected_version": expected,
            "result_version": expected + 1,
            "events": events,
            "source_ref": "srd-5.2.1:raise-dead",
        }
        return {
            "ok": True,
            "event_batch": batch,
            "pending_decision": None,
            "time_cost_seconds": None,
        }

    def resolve_intent(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        if (
            isinstance(intent, dict)
            and str(intent.get("type") or "") == DEATH_TIME_INTENT_TYPE
        ):
            return self._resolve_death_time_intent(instance, intent)
        if (
            isinstance(intent, dict)
            and str(intent.get("type") or "") == RESOLVE_INTENT_TYPE
        ):
            return self._resolve_adjudication_intent(instance, intent)
        if (
            isinstance(intent, dict)
            and str(intent.get("type") or "") in WORLD_EFFECT_INTENT_TYPES
        ):
            return self._resolve_world_effect_intent(instance, intent)
        if isinstance(intent, dict) and str(intent.get("type") or "") in SCENE_INTENT_TYPES:
            return self._resolve_field_intent(instance, intent, rng)
        if isinstance(intent, dict) and str(intent.get("type") or "") in COMM_INTENT_TYPES:
            return self._resolve_comm_intent(instance, intent, rng)
        state = self.read_state(instance)
        if self._field_combat_active(state):
            return super().resolve_intent(instance, intent, rng)
        if (
            isinstance(intent, Mapping)
            and str(intent.get("type") or "") in FIELD_INTENT_TYPES
        ):
            try:
                self._field_actor_scope(instance, state, intent)
            except CombatIntentError as exc:
                return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
        decision = self._field_decision(instance, intent)
        if decision is None:
            return super().resolve_intent(instance, intent, rng)
        if not decision.allowed:
            return _field_rejection(decision)
        return self._resolve_field_intent(instance, intent, rng)

    # -- validation -------------------------------------------------------

    def _field_actor_scope(
        self, instance: Any, state: dict[str, Any], intent: Mapping[str, Any],
    ) -> tuple[dict[str, Any], str, dict[str, Any], dict[str, Any]]:
        """Authorize ``submitted_by`` to act for ``actor_id`` before any
        dynamic capability lookup; returns (combat, actor_id, actor, canonical).
        """

        combat = state["combat"]
        actor_id = str(intent.get("actor_id") or "")
        kind, raw_id = actor_kind(actor_id)
        submitted_by = str(intent.get("submitted_by") or "")
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        if kind == "player":
            if raw_id not in instance.players:
                raise CombatIntentError("actor_id is invalid")
            if is_ai_controlled(instance, raw_id):
                if submitted_by != gm_uid:
                    raise CombatIntentError(
                        "only the GM can submit intents for an AI-hosted character"
                    )
            elif submitted_by != raw_id and not (
                gm_uid
                and submitted_by == gm_uid
                and str(intent.get("type") or "") == "cast_spell"
                and intent.get("gm_override") is not None
                and intent.get("gm_override") is not False
            ):
                raise CombatIntentError(
                    "a player can submit intents only for their own character"
                )
        elif kind == "companion":
            if submitted_by != gm_uid:
                raise CombatIntentError("only the GM can submit companion intents")
            self._companion(instance, raw_id)
        else:
            raise CombatIntentError("actor_id is invalid")
        actor = self._actor_view(instance, combat, actor_id)
        canonical = self._canonical_for_actor(instance, actor_id)
        if not field_action_eligible(self.catalog.conditions, canonical):
            raise CombatIntentError(
                "the actor cannot take field actions while dead, at 0 HP, or incapacitated"
            )
        return combat, actor_id, actor, canonical

    def _validate_field_intent(
        self, instance: Any, state: dict[str, Any], intent: Any, decision: ScopeDecision,
    ) -> None:
        if not isinstance(intent, dict):
            raise CombatIntentError("intent must be an object")
        intent_id = str(intent.get("intent_id") or "").strip()
        if not intent_id or len(intent_id) > 120:
            raise CombatIntentError("intent_id is required and must be at most 120 characters")
        try:
            dumps(intent, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        except (TypeError, ValueError):
            raise CombatIntentError("intent must be JSON serializable") from None
        expected = intent.get("expected_version")
        if isinstance(expected, bool) or not isinstance(expected, int):
            raise CombatIntentError("expected_version must be an integer")
        current = int(state.get("version", 0) or 0)
        if expected != current:
            raise CombatIntentError(
                f"state version conflict: expected {expected}, current {current}"
            )
        combat, actor_id, actor, canonical = self._field_actor_scope(
            instance, state, intent,
        )
        normalized = _field_normalized_intent(intent, actor_id)
        intent_type = str(intent.get("type") or "")
        if intent_type == "cast_spell":
            self._validate_field_cast(
                instance, state, combat, normalized, actor, canonical, decision,
            )
        elif intent_type == "class_capability":
            self._validate_field_capability(instance, combat, normalized, actor)
        else:
            self._validate_field_item(instance, combat, normalized, actor)

    def _validate_field_capability(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any],
    ) -> None:
        capability = self._declared_capability(
            actor, str(intent.get("capability_id") or ""),
        )
        if capability is None:
            raise CombatIntentError("class capability is not available to this actor")
        rider = intent.get("rider_move")
        if rider not in (None, 0):
            raise _FieldRefusal(
                FIELD_ACTION_UNSUPPORTED,
                "granted movement is not available out of combat",
            )
        # The shared gate answers ownership, resources, conditions, payload and
        # per-kind availability.  The neutral economy only opens the action
        # slot check; no combat turn is consumed or recorded.
        self._validate_class_capability(instance, combat, intent, actor, _FIELD_ECONOMY)

    def _validate_field_item(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any],
    ) -> None:
        declaration = None
        try:
            item_ref = canonical_item_ref(intent.get("item_ref"))
            item = self.bundle.get("item", item_ref.removeprefix("item:"))
            if isinstance(item, dict):
                declaration = validate_activation_declaration(item)
        except (AttunementError, ItemActivationError):
            declaration = None
        if declaration is not None and str(declaration.get("cost") or "") == "reaction":
            raise _FieldRefusal(
                FIELD_ACTION_UNSUPPORTED,
                "reaction activations are not available out of combat",
            )
        if declaration is not None and (
            declaration.get("spells")
            or str((declaration.get("effect") or {}).get("mode") or "") == "spell"
        ):
            # 物品施法走战斗结算（目标规则、掩体、先攻内的动作经济）；脱战
            # 这条路径没有战斗引擎的目标校验，不能在这里悄悄放出一发法术。
            raise _FieldRefusal(
                FIELD_ACTION_UNSUPPORTED,
                "item spell activations require combat",
            )
        if (
            declaration is not None
            and str((declaration.get("effect") or {}).get("mode") or "")
            in ACTIVATION_SAVE_MODES
        ):
            raise _FieldRefusal(
                FIELD_ACTION_UNSUPPORTED,
                "item save activations require combat",
            )
        self._validate_item_activation(instance, combat, intent, actor, _FIELD_ECONOMY)

    def _validate_field_ritual(
        self, canonical: dict[str, Any], spell_ref: str, spell: dict[str, Any],
        intent: dict[str, Any], *, prepared_refs: Any = (),
    ) -> None:
        if not bool(spell.get("ritual")):
            raise CombatIntentError("this spell has no Ritual tag")
        if not can_cast_as_ritual(
            prepared_refs=prepared_refs,
            spellbook_refs=spellbook_refs(canonical),
            spell_ref=spell_ref, spell=spell,
            ritual_adept=self.features.has_feature(canonical, "ritual_adept"),
        ):
            raise CombatIntentError(
                "ritual casting requires the spell prepared, or Ritual Adept "
                "with the spell in your spellbook"
            )
        requested = intent.get("slot_level", 0)
        if isinstance(requested, bool) or not isinstance(requested, int):
            raise CombatIntentError("slot_level must be an integer")
        if requested != 0:
            raise CombatIntentError("a ritual cast spends no spell slot")

    def _validate_field_cast(
        self, instance: Any, state: dict[str, Any], combat: dict[str, Any],
        intent: dict[str, Any], actor: dict[str, Any], canonical: dict[str, Any],
        decision: ScopeDecision, *, waive_requirements: bool = False,
    ) -> None:
        from ..spells.sources import actor_spell_source

        spell_ref = str(intent.get("spell_ref") or "")
        spell_source = actor_spell_source(actor, spell_ref)
        spell = self.spells.get(spell_ref, source=spell_source)
        if not isinstance(spell, dict):
            if spell_source:
                raise CombatIntentError(
                    f"spell source is unavailable: {spell_ref} ({spell_source})"
                )
            raise CombatIntentError("spell does not exist in the ruleset")
        if not has_branch(adjudication_entry(self.bundle, spell_ref)) and has_wish_keys(intent):
            raise WishRefusal("wish_branch_not_allowed", "only wish accepts branch fields")
        if "rage" in (actor.get("conditions") or {}):
            raise CombatIntentError("you cannot cast spells while raging")
        if condition_flags(
            self.catalog.conditions, actor.get("conditions") or {},
        )["blocks_spellcasting"]:
            raise CombatIntentError("you cannot cast spells until you finish a long rest")
        if bool((actor.get("armor_training") or {}).get("untrained_armor_worn")):
            raise CombatIntentError("armor you are not trained in blocks spellcasting")
        for key in _COMBAT_ONLY_SPELL_KEYS:
            if intent.get(key):
                raise CombatIntentError(f"{key} is not available out of combat")
        if not waive_requirements:
            error = validate_uses(
                self.features, self._feature_character(actor), intent, "cast_spell",
                attack_roll=False,
            )
            if error:
                raise CombatIntentError(error)
        effect = self.catalog.spell_effect(spell_ref, source=spell_source)
        entry = (
            adjudication_entry(self.bundle, spell_ref) if effect is None else None
        )
        revive = revive_definition(spell_ref)
        try:
            override = override_requested(intent)
            if override:
                validate_override_cast(
                    instance, intent, spell_ref=spell_ref,
                    effect=effect, entry=entry,
                )
        except OverrideRefusal as exc:
            raise _FieldRefusal(exc.code, exc.message) from None
        if override and revive is not None:
            raise _FieldRefusal(
                "spell_already_declared",
                f"{spell_ref} already has a settled or adjudication declaration",
            )
        if override and not str(actor.get("actor_id") or "").startswith("player:"):
            raise _FieldRefusal(
                "override_invalid", "gm_override can only target a player character"
            )
        ritual = _field_ritual_flag(intent)
        if ritual:
            if override:
                if not bool(spell.get("ritual")):
                    raise CombatIntentError("this spell has no Ritual tag")
                requested = intent.get("slot_level", 0)
                if isinstance(requested, bool) or not isinstance(requested, int):
                    raise CombatIntentError("slot_level must be an integer")
                if requested != 0:
                    raise CombatIntentError("a ritual cast spends no spell slot")
            else:
                self._validate_field_ritual(
                    canonical, spell_ref, spell, intent,
                    prepared_refs=actor.get("spell_refs") or (),
                )
        elif not override and not waive_requirements and spell_ref not in (actor.get("spell_refs") or []):
            raise CombatIntentError("spell is not prepared or known by the actor")
        mode_refusal = casting_time_mode_refusal(spell_ref.removeprefix("spell:"), intent)
        if mode_refusal is not None:
            raise _FieldRefusal(mode_refusal[0], mode_refusal[1])
        if not waive_requirements and field_casting_time_seconds(
            spell_ref.removeprefix("spell:"), str(spell.get("casting_time") or ""), intent,
        ) is None:
            raise CombatIntentError(
                "this spell's casting time cannot be scheduled out of combat"
            )
        slot_level = intent.get("slot_level", 0 if ritual else spell["level"])
        if isinstance(slot_level, bool) or not isinstance(slot_level, int):
            raise CombatIntentError("slot_level must be an integer")
        if int(spell["level"]) == 0:
            if slot_level != 0:
                raise CombatIntentError("a cantrip does not use a spell slot")
        elif not ritual and not waive_requirements:
            if slot_level == 0:
                if free_cast_resource(actor, spell_ref, int(spell["level"])) is None:
                    raise CombatIntentError("the free spell cast is not available")
            elif slot_level < int(spell["level"]):
                raise CombatIntentError("slot_level is lower than the spell level")
            if slot_level > 0 and int(
                (actor.get("slots") or {}).get(str(slot_level), 0) or 0
            ) < 1 and int(
                (actor.get("font_slots") or {}).get(str(slot_level), 0) or 0
            ) < 1:
                raise CombatIntentError("the selected spell slot is not available")
        actor_id = str(actor["actor_id"])
        target_ids = _field_target_ids(intent, actor_id)
        # Same route gate as combat: a free-cast row makes a spell castable,
        # it is not a licence to pay for it with a slot or reach someone else.
        # A GM override is an explicit exception to the declaration/catalog
        # route: the slot itself is still checked above.
        if not override and not waive_requirements:
            refusal = cast_route_refusal(
                self.features, self._feature_character(actor), actor, slot_level,
                spell_ref, free_cast_resource(actor, spell_ref, int(spell["level"])),
                target_ids, actor_id,
            )
            if refusal:
                raise CombatIntentError(refusal)
        # The revive family is settled out of combat by the field engine too;
        # an unimplemented form is refused whole before any slot is spent.
        if revive is not None:
            if not is_fully_implemented(revive):
                raise CombatIntentError(UNSUPPORTED_MESSAGE)
            spell_name = spell_ref.removeprefix("spell:")
            if len(target_ids) != 1:
                raise CombatIntentError(f"{spell_name} requires a dead ally")
            target_id = target_ids[0]
            if (
                not target_id.startswith("player:")
                or target_id.removeprefix("player:") not in instance.players
            ):
                raise CombatIntentError(f"{spell_name} requires a dead ally")
            conditions = self._canonical_for_actor(instance, target_id).get("conditions") or {}
            if "dead" not in conditions:
                raise CombatIntentError(f"{spell_name} requires a dead ally")
            remains_refusal = revive_remains_refusal(combat, target_id)
            if remains_refusal:
                raise _FieldRefusal(remains_refusal[0], remains_refusal[1])
            dust_refusal = revival_forbidden_refusal(
                self._canonical_for_actor(instance, target_id), spell_ref,
            )
            if dust_refusal:
                raise _FieldRefusal(dust_refusal[0], dust_refusal[1])
            max_dead = effect.get("max_dead_minutes") if isinstance(effect, dict) else None
            if max_dead is None:
                max_dead = revive.get("max_dead_minutes")
            if isinstance(max_dead, int) and not isinstance(max_dead, bool):
                refusal = revive_window_refusal(
                    conditions.get("dead") or {},
                    combat=combat, actor_id=target_id,
                    now_minute=world_minutes(instance), max_dead_minutes=max_dead,
                )
                if refusal:
                    raise _FieldRefusal(refusal[0], refusal[1])
            return
        if effect is None:
            if isinstance(entry, dict) and has_branch(entry):
                validate_wish_field_cast(
                    self, instance, state, combat, intent, actor, canonical, entry,
                )
                return
            if entry is None:
                if not override:
                    raise _FieldRefusal(
                        SPELL_NOT_DECLARED_FOR_FIELD,
                        "this spell is not declared for field play",
                    )
                if (
                    bool(spell.get("concentration"))
                    and minutes_for_narrative(spell) is None
                    and not narrative_is_permanent(spell)
                ):
                    raise _FieldRefusal(
                        FIELD_ACTION_UNSUPPORTED,
                        "this concentration spell has no world-clock duration out of combat",
                    )
                return
            try:
                validate_adjudication_cast(state, entry, intent)
                validate_adjudication_durations(entry, spell)
                validate_adjudication_holders(
                    instance, entry, actor_id=actor_id, target_ids=target_ids,
                )
                validate_adjudication_declaration_items(
                    instance, entry, intent, actor_id=actor_id,
                )
            except AdjudicationRefusal as exc:
                raise _FieldRefusal(exc.code, exc.message) from None
            except CommRefusal as exc:
                raise _FieldRefusal(exc.code, exc.message) from None
            if (
                bool(spell.get("concentration"))
                and minutes_for_narrative(spell) is None
                and not narrative_is_permanent(spell)
            ):
                raise _FieldRefusal(
                    FIELD_ACTION_UNSUPPORTED,
                    "this concentration spell has no world-clock duration out of combat",
                )
            return
        if isinstance(effect, dict):
            resist_choices = effect.get("resist_choice")
            if resist_choices:
                if intent.get("resist_type") not in resist_choices:
                    raise CombatIntentError("spell resist_type choice is required")
            elif intent.get("resist_type") is not None:
                raise CombatIntentError("this spell does not take a resist_type")
        # A standing field effect cannot borrow a turn boundary to end on.  A
        # turn-only / concentration-only code with no printed length is refused
        # rather than shipped as a permanent buff; instantaneous effects stay
        # legal because they leave no state to expire.
        if needs_deadline(effect) and minutes_for_effect(effect, spell, slot_level) is None:
            raise _FieldRefusal(
                FIELD_ACTION_UNSUPPORTED,
                "this effect has no world-clock duration out of combat",
            )
        required_count = spell_target_limit(
            effect, spell, slot_level,
            character_level=int((actor.get("build") or {}).get("level", 1) or 1),
        )
        if (
            not target_ids or len(target_ids) > required_count
            or (
                len(set(target_ids)) != len(target_ids)
                and not effect.get("repeat_targets")
            )
        ):
            raise CombatIntentError(f"spell requires 1 to {required_count} unique targets")
        actor_side = str(actor.get("side") or "")
        for target_id in target_ids:
            target = self._actor_view(instance, combat, target_id)
            if str(target.get("side") or "") != actor_side:
                raise CombatIntentError(
                    "healing and beneficial spells require an allied target"
                )
            if "dead" in (target.get("conditions") or {}):
                raise CombatIntentError("dead targets require a resurrection effect")
            if effect.get("target_scope") == "self" and target_id != actor_id:
                raise CombatIntentError("this spell can only target the caster")
            refusal = self._downed_target_refusal(effect, target)
            if refusal is not None:
                raise CombatIntentError(refusal)
            removal_refusal = remove_condition_refusal(
                effect, intent, target.get("conditions") or {},
            )
            if removal_refusal is not None:
                raise _FieldRefusal(removal_refusal[0], removal_refusal[1])
            allowed_types = effect.get("target_creature_types")
            if allowed_types and str(target.get("creature_type") or "") not in allowed_types:
                raise CombatIntentError("the spell target's creature type is not eligible")

    # -- resolution -------------------------------------------------------

    def _resolve_field_intent(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        intent_id = str(intent.get("intent_id") or "")
        prior = next(
            (
                item for item in ruleset_runtime.event_ledger(instance)
                if item.get("intent_id") == intent_id
            ),
            None,
        )
        if prior is not None:
            expected = intent.get("expected_version")
            if (
                isinstance(expected, bool) or not isinstance(expected, int)
                or str(prior.get("batch_id") or "") != stable_batch_id(intent, expected)
            ):
                return {
                    "ok": False,
                    "code": "INTENT_ID_CONFLICT",
                    "error": t("rulesets.dnd2024.combat.engine.intent_id_conflict"),
                }
            return {"ok": True, "event_batch": deepcopy(prior), "replayed": True}
        validation = self.validate_intent(instance, intent)
        if not validation["ok"]:
            return validation
        # Materialize the state skeleton only once the intent is accepted: a
        # refusal must leave the authoritative aggregate byte-for-byte alone.
        state = self.initialize_state(instance)
        combat = state["combat"]
        # Same pre-resolution sweep as the combat path: a buff that ran out
        # while the party was travelling must not be visible to this cast.
        expired = self._world_clock_expired_conditions(instance, combat)
        expiry_events: list[dict[str, Any]] = []
        if expired:
            expiry_events = self._world_clock_expiry_events(instance, combat)
            from src.engine.staged_transaction import fork_domain_state

            instance = fork_domain_state(instance)
            drop_world_clock_conditions(instance, expired)
            combat = ruleset_runtime.state(instance)["combat"]
        intent_type = str(intent.get("type") or "")
        actor_id = str(intent.get("actor_id") or "")
        events: list[dict[str, Any]] = [{
            "type": "intent.submitted", "intent_type": intent_type,
            "actor_id": actor_id,
            "submitted_by": str(intent.get("submitted_by") or ""),
            "context": "field",
        }]
        normalized = _field_normalized_intent(intent, actor_id)
        time_cost_seconds: int | None = SECONDS_PER_ROUND
        clock_offset_minutes = 0
        if intent_type in SCENE_INTENT_TYPES:
            events.extend(scene_intent_events(
                instance, normalized, clock_minutes=self._logical_minutes(instance),
            ))
            time_cost_seconds = None
        elif intent_type == "cast_spell":
            from ..spells.sources import actor_spell_source

            spell_ref = str(normalized.get("spell_ref") or "")
            caster_view = self._actor_view(instance, combat, actor_id)
            spell_source = actor_spell_source(caster_view, spell_ref)
            spell = self.spells.get(spell_ref, source=spell_source) or {}
            ritual = bool(normalized.get("ritual"))
            base = field_casting_time_seconds(
                spell_ref.removeprefix("spell:"), str(spell.get("casting_time") or ""), normalized,
            )
            if base is None:  # pragma: no cover - validation guards this
                raise CombatIntentError("casting time cannot be scheduled out of combat")
            time_cost_seconds = base + (RITUAL_SURCHARGE_SECONDS if ritual else 0)
            # The service advances the world clock by this many minutes in the
            # same transaction; a deadline runs from when the cast *finishes*.
            clock_offset_minutes = action_clock_advance_minutes(time_cost_seconds)
            effect = self.catalog.spell_effect(spell_ref, source=spell_source)
            slot_level = (
                0 if ritual else int(normalized.get("slot_level", spell["level"]) or 0)
            )
            stamp_args: tuple[str, Any, Any, int] = (spell_ref, spell, effect, slot_level)
            if effect is None and has_branch(adjudication_entry(self.bundle, spell_ref)):
                entry = adjudication_entry(self.bundle, spell_ref)
                cast_events, stamp_args = field_wish_cast_events(
                    self, instance, combat, normalized, rng,
                    entry=entry, spell=spell, slot_level=slot_level,
                    clock_offset_minutes=clock_offset_minutes,
                )
                events.extend(cast_events)
            elif revive_definition(spell_ref) is not None:
                events.extend(self._field_revive_events(instance, combat, normalized))
            elif effect is None:
                entry = adjudication_entry(self.bundle, spell_ref)
                if isinstance(entry, dict):
                    events.extend(adjudication_cast_events(
                        self, instance, combat, normalized, spell_ref=spell_ref,
                        spell=spell, entry=entry, slot_level=slot_level,
                        target_ids=_field_target_ids(normalized, actor_id),
                        clock_offset_minutes=clock_offset_minutes,
                        actor_id=actor_id,
                        adjudication_id=adjudication_id_for(
                            str(intent.get("intent_id") or ""), spell_ref,
                        ),
                        rng=rng,
                    ))
                else:
                    if not bool(normalized.get("gm_override")):
                        raise CombatIntentError("spell adjudication declaration is missing")
                    events.extend(override_cast_events(
                        self, instance, combat, normalized, spell_ref=spell_ref,
                        spell=spell, slot_level=slot_level,
                        target_ids=_field_target_ids(normalized, actor_id),
                        clock_offset_minutes=clock_offset_minutes,
                        actor_id=actor_id,
                        reason=str(normalized.get("reason") or "").strip(),
                    ))
            else:
                events.extend(self._spell_events(instance, combat, normalized, rng))
            stamp_field_expiry(
                events,
                now_minute=self._logical_minutes(instance) + clock_offset_minutes,
                spell_ref=stamp_args[0], spell=stamp_args[1], effect=stamp_args[2],
                slot_level=stamp_args[3],
            )
            events.extend(wish_stress_tail_events(
                self, instance, combat, self._actor_view(instance, combat, actor_id),
                events, slot_level=int(slot_level),
                base_level=int(spell.get("level") or 0), rng=rng,
            ))
        elif intent_type == "class_capability":
            events.extend(self._class_capability_events(instance, combat, normalized, rng))
            for event in events:
                seconds = event.get("creation_seconds")
                if isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0:
                    # 10-minute creation activity: the service advances the
                    # world clock by what the settled event declared.
                    time_cost_seconds = seconds
                    break
        else:
            events.extend(self._activate_item_events(instance, combat, normalized, rng))
        events = _field_filter_events(events)
        events.extend(field_expiry_events(
            self, instance, combat, include_world_clock=False,
        ))
        events[1:1] = expiry_events
        expected = int(intent["expected_version"])
        batch = {
            "batch_id": stable_batch_id(intent, expected),
            "intent_id": intent_id,
            "intent_type": intent_type,
            "expected_version": expected,
            "result_version": expected + 1,
            "events": events,
            "source_ref": "srd-5.2.1:p24-p27:playing-the-game",
        }
        return {
            "ok": True,
            "event_batch": batch,
            "pending_decision": None,
            "time_cost_seconds": (
                None if time_cost_seconds is None else int(time_cost_seconds)
            ),
        }

    def _field_revive_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        *, pay_cost: bool = True,
    ) -> list[dict[str, Any]]:
        """Settle a revive spell: pay the slot, cast, then revive the target."""

        from ..spells.sources import actor_spell_source

        actor_id = str(intent["actor_id"])
        spell_ref = str(intent["spell_ref"])
        caster_view = self._actor_view(instance, combat, actor_id)
        spell = self.spells.get(spell_ref, source=actor_spell_source(caster_view, spell_ref))
        definition = revive_definition(spell_ref)
        if not isinstance(spell, dict) or definition is None:
            raise CombatIntentError("spell does not exist in the ruleset")
        ritual = bool(intent.get("ritual"))
        slot_level = 0 if ritual else int(intent.get("slot_level", spell["level"]) or 0)
        target_ids = _field_target_ids(intent, actor_id)
        events: list[dict[str, Any]] = []
        if not ritual and pay_cost:
            caster = spell_caster(self._actor_view(instance, combat, actor_id), spell_ref)
            events.extend(spell_cost_events(caster, spell, slot_level))
        cast_event: dict[str, Any] = {
            "type": "dnd2024.spell.cast", "actor_id": actor_id, "spell_ref": spell_ref,
            "slot_level": slot_level, "target_ids": target_ids, "context": "field",
        }
        if ritual:
            cast_event["ritual"] = True
        events.append(cast_event)
        for target_id in target_ids:
            canonical = self._canonical_for_actor(instance, target_id)
            max_hp = int((canonical.get("resources") or {}).get("max_hp", 0) or 0)
            events.extend(revive_events(target_id, definition, max_hp))
            if definition.get("caster_cost") == "resurrection_tax":
                dead_meta = (canonical.get("conditions") or {}).get("dead") or {}
                elapsed = effective_dead_minutes(
                    dead_meta, combat=combat, actor_id=target_id,
                    now_minute=world_minutes(instance),
                )
                if elapsed is not None and elapsed >= RESURRECTION_TAX_MINUTES:
                    # 复活术是瞬时法术：这条状态不是可驱散的"法术效果"，
                    # 不给 source_spell_ref，由长休按目录声明显式清除。
                    events.append({
                        "type": "condition.applied", "target_id": actor_id,
                        "condition": "resurrection_tax",
                        "source": "spell:resurrection",
                    })
        return events

    # -- reducer ----------------------------------------------------------

    def _reduce_event(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        event_type = str(event.get("type") or "")
        if event_type == "dnd2024.spell.narrative":
            return
        if (
            event_type == "dnd2024.concentration.started"
            and isinstance(event.get("expires_at_minute"), int)
            and not isinstance(event.get("expires_at_minute"), bool)
        ):
            super()._reduce_event(snapshot, event)
            kind, raw_id = actor_kind(str(event.get("actor_id") or ""))
            if kind in {"player", "companion"}:
                holder = concentration_holder(
                    canonical_actor_character(snapshot, kind, raw_id),
                )
                instance = holder.get("concentration")
                if isinstance(instance, dict):
                    instance["expires_at_minute"] = int(event["expires_at_minute"])
            return
        if event_type in _ECONOMY_FLAG_EVENTS and not event.get("exchange"):
            combat = snapshot["ruleset_state"]["combat"]
            if str(combat.get("status") or "") != "active":
                # The slot itself is still spent; only the combat-turn flag is
                # suppressed, because no combat turn owns this cast.
                event = {**event, "exchange": True}
        super()._reduce_event(snapshot, event)


@dataclass(slots=True)
class Dnd2024FieldEngine(Dnd2024FieldMixin, Dnd2024CombatEngine):
    """Combat engine that also settles field actions while no combat is active."""

    _field_capabilities: dict[str, Any] | None = field(
        default=None, init=False, repr=False, compare=False,
    )


__all__ = ["Dnd2024FieldEngine", "Dnd2024FieldMixin", "RITUAL_SURCHARGE_SECONDS"]
