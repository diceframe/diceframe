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
from ..combat.engine import Dnd2024CombatEngine
from ..combat.invocation_effects import cast_route_refusal
from ..combat.ongoing_effects import drop_world_clock_conditions
from ..combat.primitives import CombatIntentError, actor_kind
from ..combat.reducer_common import canonical_actor_character
from ..features.attack_declarations import validate_uses
from ..items.activation import ItemActivationError, validate_activation_declaration
from ..spells.casting import free_cast_resource, spell_caster, spell_cost_events
from ..spells.feat_spells import concentration_holder
from ..spells.narratives import narrative_entry, narrative_spell_ids
from ..spells.ritual import can_cast_as_ritual, spellbook_refs
from ..timeunits import (
    SECONDS_PER_ROUND,
    action_clock_advance_minutes,
    casting_time_to_seconds,
)
from .availability import field_available_intents
from .eligibility import field_action_eligible
from .expiry import (
    field_expiry_events,
    minutes_for_effect,
    minutes_for_narrative,
    narrative_is_permanent,
    needs_deadline,
    stamp_field_expiry,
)
from .facts import reduce_scene_event, scene_intent_events, validate_scene_intent
from .facts_schema import SCENE_INTENT_TYPES, SceneFactError
from .narratives import (
    MAX_PENDING,
    MAX_REASON,
    NarrativeRefusal,
    auto_facts_snapshot,
    confirmed_event,
    material_check,
    narrative_fact_events,
    pending_count,
    reduce_narrative_event,
    rejected_event,
    reservation_id_for,
    reservation_record,
    reserved_event,
    resolve_confirmed_facts,
    validate_declarations,
)
from .revive import UNSUPPORTED_MESSAGE, is_fully_implemented, revive_definition, revive_events
from .scope import (
    FIELD_ACTION_UNSUPPORTED,
    HOSTILE_ACTION_REQUIRES_COMBAT,
    UNSUPPORTED,
    ScopeDecision,
    classify,
)

#: Ritual casting adds ten minutes to the spell's casting time (SRD).
RITUAL_SURCHARGE_SECONDS = 10 * 60

#: Combat-only spell modifiers that are meaningless without turns.
_COMBAT_ONLY_SPELL_KEYS = ("metamagic", "overchannel", "spend_luck", "retarget_mark")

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
_FIELD_ECONOMY = {"action": 1, "bonus_action": 1, "reaction": 1}

#: Events whose reducer writes the "already cast with a slot this turn" flag.
#: Outside combat that flag has no owner, so the reducer must not write it.
_ECONOMY_FLAG_EVENTS = frozenset({
    "dnd2024.spell.slot_spent",
    "dnd2024.spell.font_slot_spent",
})

_MESSAGES = {
    HOSTILE_ACTION_REQUIRES_COMBAT: "hostile actions require combat",
    FIELD_ACTION_UNSUPPORTED: "this action is not supported out of combat",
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

    def _field_capability_table(self) -> dict[str, Any]:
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
        return cached

    def _field_decision(self, intent: Any) -> ScopeDecision | None:
        decision = classify(
            intent,
            spell_effects=self.catalog.spell_effects,
            spells=self.spells,
            capabilities=self._field_capability_table(),
            narrative_spells=narrative_spell_ids(self.bundle),
        )
        if decision.kind == UNSUPPORTED and decision.reason == "intent_type_unsupported":
            # Not a field intent and not hostile: combat.start, encounter.*,
            # end_turn and the rest keep their existing combat-engine handling.
            return None
        return decision

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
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
        state = self.read_state(instance)
        if self._field_combat_active(state):
            return super().validate_intent(instance, intent)
        decision = self._field_decision(intent)
        if decision is None:
            return super().validate_intent(instance, intent)
        if not decision.allowed:
            return _field_rejection(decision)
        try:
            self._validate_field_intent(instance, state, intent, decision)
        except _FieldRefusal as exc:
            return {"ok": False, "code": exc.code, "error": exc.message}
        except CombatIntentError as exc:
            return {"ok": False, "code": "INVALID_INTENT", "error": str(exc)}
        return {"ok": True}

    def resolve_intent(
        self, instance: Any, intent: dict[str, Any], rng: Any,
    ) -> dict[str, Any]:
        if isinstance(intent, dict) and str(intent.get("type") or "") in SCENE_INTENT_TYPES:
            return self._resolve_field_intent(instance, intent, rng)
        state = self.read_state(instance)
        if self._field_combat_active(state):
            return super().resolve_intent(instance, intent, rng)
        decision = self._field_decision(intent)
        if decision is None:
            return super().resolve_intent(instance, intent, rng)
        if not decision.allowed:
            return _field_rejection(decision)
        return self._resolve_field_intent(instance, intent, rng)

    # -- validation -------------------------------------------------------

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
        if str(intent.get("type") or "") == "cast_spell":
            early_entry = narrative_entry(self.bundle, str(intent.get("spell_ref") or ""))
            if early_entry is not None and intent.get("narrative_stage") in {"confirm", "reject"}:
                # GM confirmation / rejection is submitted by the GM on behalf
                # of the reserving player's actor, so it bypasses the actor
                # ownership gate and enforces its own GM-only check.
                self._validate_field_narrative_resolution(instance, state, intent, early_entry)
                return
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
            elif submitted_by != raw_id:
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
        normalized = _field_normalized_intent(intent, actor_id)
        intent_type = str(intent.get("type") or "")
        if intent_type == "cast_spell":
            entry = narrative_entry(self.bundle, str(normalized.get("spell_ref") or ""))
            if entry is not None:
                self._validate_field_narrative_reserve(
                    instance, state, combat, normalized, actor, canonical, entry,
                    decision,
                )
            else:
                self._validate_field_cast(
                    instance, combat, normalized, actor, canonical, decision,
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
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        actor: dict[str, Any], canonical: dict[str, Any],
        decision: ScopeDecision | None = None,
    ) -> None:
        spell_ref = str(intent.get("spell_ref") or "")
        spell = self.spells.get(spell_ref)
        if not isinstance(spell, dict):
            raise CombatIntentError("spell does not exist in the ruleset")
        if "rage" in (actor.get("conditions") or {}):
            raise CombatIntentError("you cannot cast spells while raging")
        if bool((actor.get("armor_training") or {}).get("untrained_armor_worn")):
            raise CombatIntentError("armor you are not trained in blocks spellcasting")
        for key in _COMBAT_ONLY_SPELL_KEYS:
            if intent.get(key):
                raise CombatIntentError(f"{key} is not available out of combat")
        error = validate_uses(
            self.features, self._feature_character(actor), intent, "cast_spell",
            attack_roll=False,
        )
        if error:
            raise CombatIntentError(error)
        effect = self.catalog.spell_effects.get(spell_ref.removeprefix("spell:"))
        if effect is not None and any(
            intent.get(key) is not None
            for key in ("narrative_stage", "declarations", "confirmed_facts", "reservation_id")
        ):
            raise _FieldRefusal(
                "narrative_stage_invalid",
                "narrative fields are only valid for narrative spells",
            )
        ritual = _field_ritual_flag(intent)
        if ritual:
            self._validate_field_ritual(
                canonical, spell_ref, spell, intent,
                prepared_refs=actor.get("spell_refs") or (),
            )
        elif spell_ref not in (actor.get("spell_refs") or []):
            raise CombatIntentError("spell is not prepared or known by the actor")
        if casting_time_to_seconds(str(spell.get("casting_time") or "")) is None:
            raise CombatIntentError(
                "this spell's casting time cannot be scheduled out of combat"
            )
        slot_level = intent.get("slot_level", 0 if ritual else spell["level"])
        if isinstance(slot_level, bool) or not isinstance(slot_level, int):
            raise CombatIntentError("slot_level must be an integer")
        if int(spell["level"]) == 0:
            if slot_level != 0:
                raise CombatIntentError("a cantrip does not use a spell slot")
        elif not ritual:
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
        refusal = cast_route_refusal(
            self.features, self._feature_character(actor), actor, slot_level,
            spell_ref, free_cast_resource(actor, spell_ref, int(spell["level"])),
            target_ids, actor_id,
        )
        if refusal:
            raise CombatIntentError(refusal)
        # The revive family is settled out of combat by the field engine too;
        # an unimplemented form is refused whole before any slot is spent.
        revive = revive_definition(spell_ref)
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
        if (
            bool(spell.get("concentration")) and effect is None
            and minutes_for_narrative(spell) is None
            and not narrative_is_permanent(spell)
        ):
            raise _FieldRefusal(
                FIELD_ACTION_UNSUPPORTED,
                "this concentration spell has no world-clock duration out of combat",
            )
        if effect is None:
            for target_id in target_ids:
                self._actor_view(instance, combat, target_id)
            return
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
            allowed_types = effect.get("target_creature_types")
            if allowed_types and str(target.get("creature_type") or "") not in allowed_types:
                raise CombatIntentError("the spell target's creature type is not eligible")

    # -- narrative spell reservations -------------------------------------

    def _validate_field_narrative_reserve(
        self, instance: Any, state: dict[str, Any], combat: dict[str, Any],
        intent: dict[str, Any], actor: dict[str, Any], canonical: dict[str, Any],
        entry: dict[str, Any], decision: ScopeDecision,
    ) -> None:
        stage = intent.get("narrative_stage")
        if stage is None:
            raise _FieldRefusal(
                "narrative_stage_required",
                "narrative spells require narrative_stage (reserve, confirm or reject)",
            )
        if stage != "reserve":
            raise _FieldRefusal(
                "narrative_stage_invalid",
                "this submission path only reserves narrative spells",
            )
        self._validate_field_cast(instance, combat, intent, actor, canonical, decision)
        try:
            validate_declarations(entry, intent)
        except NarrativeRefusal as exc:
            raise _FieldRefusal(exc.code, exc.message) from None
        if pending_count(state) >= MAX_PENDING:
            raise _FieldRefusal(
                "narrative_reservations_full",
                "there are too many pending narrative reservations in this game",
            )

    def _validate_field_narrative_resolution(
        self, instance: Any, state: dict[str, Any], intent: dict[str, Any],
        entry: dict[str, Any],
    ) -> None:
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        if str(intent.get("submitted_by") or "") != gm_uid:
            raise _FieldRefusal(
                "narrative_gm_only",
                "only the GM can confirm or reject a narrative reservation",
            )
        reservation_id = str(intent.get("reservation_id") or "")
        if not reservation_id:
            raise _FieldRefusal("reservation_missing", "reservation_id is required")
        record = reservation_record(state, reservation_id)
        if record is None:
            raise _FieldRefusal("reservation_missing", "the narrative reservation does not exist")
        if str(record.get("status") or "") != "pending":
            raise _FieldRefusal(
                "reservation_not_pending", "this narrative reservation is no longer pending",
            )
        if str(intent.get("actor_id") or "") != str(record.get("actor_id") or ""):
            raise _FieldRefusal("reservation_mismatch", "actor_id does not match the reservation")
        if str(intent.get("spell_ref") or "") != str(record.get("spell_ref") or ""):
            raise _FieldRefusal("reservation_mismatch", "spell_ref does not match the reservation")
        stage = str(intent.get("narrative_stage") or "")
        if stage == "reject":
            reason = intent.get("reason")
            if reason is not None and (
                not isinstance(reason, str) or len(reason.strip()) > MAX_REASON
            ):
                raise _FieldRefusal(
                    "narrative_reason_invalid",
                    f"reason must be a string of at most {MAX_REASON} characters",
                )
            return
        requested_slot = intent.get("slot_level")
        if (
            isinstance(requested_slot, bool) or not isinstance(requested_slot, int)
            or requested_slot != int(record.get("slot_level") or 0)
        ):
            raise _FieldRefusal("reservation_mismatch", "slot_level does not match the reservation")
        if bool(intent.get("ritual")) != bool(record.get("ritual")):
            raise _FieldRefusal("reservation_mismatch", "ritual does not match the reservation")
        if record.get("material_check") == "needs_gm" and intent.get("material_confirmed") is not True:
            raise _FieldRefusal(
                "material_not_confirmed",
                "the GM must confirm that the spell's material is available",
            )
        spell = self.spells.get(str(record.get("spell_ref") or ""))
        if not isinstance(spell, dict):
            raise _FieldRefusal("reservation_mismatch", "the reserved spell is unknown")
        try:
            resolve_confirmed_facts(
                record, spell, str(entry.get("id") or ""), intent.get("confirmed_facts"),
            )
        except NarrativeRefusal as exc:
            raise _FieldRefusal(exc.code, exc.message) from None
        actor_id = str(record.get("actor_id") or "")
        combat = state["combat"]
        actor = self._actor_view(instance, combat, actor_id)
        canonical = self._canonical_for_actor(instance, actor_id)
        if not field_action_eligible(self.catalog.conditions, canonical):
            raise CombatIntentError(
                "the actor cannot take field actions while dead, at 0 HP, or incapacitated"
            )
        synthetic = {
            "type": "cast_spell", "actor_id": actor_id,
            "spell_ref": str(record.get("spell_ref") or ""),
            "slot_level": int(record.get("slot_level") or 0),
            "ritual": bool(record.get("ritual")),
            "target_ids": [str(item) for item in (intent.get("target_ids") or [])],
        }
        self._validate_field_cast(instance, combat, synthetic, actor, canonical)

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
        reservation_result: dict[str, Any] | None = None
        if intent_type in SCENE_INTENT_TYPES:
            events.extend(scene_intent_events(
                instance, normalized, clock_minutes=self._logical_minutes(instance),
            ))
            time_cost_seconds = None
        elif intent_type == "cast_spell":
            spell_ref = str(normalized.get("spell_ref") or "")
            spell = self.spells.get(spell_ref) or {}
            entry = narrative_entry(self.bundle, spell_ref)
            if entry is not None:
                stage = str(normalized.get("narrative_stage") or "")
                if stage == "reserve":
                    reserve_events, reservation_result = self._field_narrative_reserve(
                        instance, combat, normalized, entry,
                    )
                    events.extend(reserve_events)
                    time_cost_seconds = None
                elif stage == "reject":
                    events.extend(self._field_narrative_reject(instance, normalized))
                    time_cost_seconds = None
                else:
                    base = casting_time_to_seconds(str(spell.get("casting_time") or ""))
                    if base is None:  # pragma: no cover - validation guards this
                        raise CombatIntentError("casting time cannot be scheduled out of combat")
                    ritual = bool(normalized.get("ritual"))
                    time_cost_seconds = base + (RITUAL_SURCHARGE_SECONDS if ritual else 0)
                    # The service advances the world clock by this many minutes
                    # in the same transaction; a deadline runs from cast finish.
                    clock_offset_minutes = action_clock_advance_minutes(time_cost_seconds)
                    events.extend(self._field_narrative_confirm(
                        instance, combat, normalized, entry,
                        clock_offset_minutes=clock_offset_minutes,
                    ))
            else:
                ritual = bool(normalized.get("ritual"))
                base = casting_time_to_seconds(str(spell.get("casting_time") or ""))
                if base is None:  # pragma: no cover - validation guards this
                    raise CombatIntentError("casting time cannot be scheduled out of combat")
                time_cost_seconds = base + (RITUAL_SURCHARGE_SECONDS if ritual else 0)
                # The service advances the world clock by this many minutes in the
                # same transaction; a deadline runs from when the cast *finishes*.
                clock_offset_minutes = action_clock_advance_minutes(time_cost_seconds)
                effect = self.catalog.spell_effects.get(spell_ref.removeprefix("spell:"))
                if revive_definition(spell_ref) is not None:
                    events.extend(self._field_revive_events(instance, combat, normalized))
                else:
                    events.extend(self._spell_events(instance, combat, normalized, rng))
                slot_level = (
                    0 if ritual else int(normalized.get("slot_level", spell["level"]) or 0)
                )
                stamp_field_expiry(
                    events,
                    now_minute=self._logical_minutes(instance) + clock_offset_minutes,
                    spell_ref=spell_ref, spell=spell, effect=effect,
                    slot_level=slot_level,
                )
        elif intent_type == "class_capability":
            events.extend(self._class_capability_events(instance, combat, normalized, rng))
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
        result: dict[str, Any] = {
            "ok": True,
            "event_batch": batch,
            "pending_decision": None,
            "time_cost_seconds": (
                None if time_cost_seconds is None else int(time_cost_seconds)
            ),
        }
        if reservation_result is not None:
            result["reservation"] = deepcopy(reservation_result)
        return result

    def _field_narrative_reserve(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        entry: dict[str, Any],
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """Record a free reservation and snapshot the facts the GM will see."""

        actor_id = str(intent["actor_id"])
        spell_ref = str(intent["spell_ref"])
        spell = self.spells.get(spell_ref)
        if not isinstance(spell, dict):
            raise CombatIntentError("spell does not exist in the ruleset")
        ritual = bool(intent.get("ritual"))
        slot_level = 0 if ritual else int(intent.get("slot_level", spell["level"]) or 0)
        actor = self._actor_view(instance, combat, actor_id)
        canonical = self._canonical_for_actor(instance, actor_id)
        try:
            declarations = validate_declarations(entry, intent)
        except NarrativeRefusal as exc:
            raise CombatIntentError(exc.message) from None
        now = self._logical_minutes(instance)
        auto_facts = auto_facts_snapshot(
            self.bundle, entry, spell, actor=actor, canonical=canonical,
            instance=instance, now_minute=now, slot_level=slot_level,
            ritual=ritual, declarations=declarations,
        )
        record: dict[str, Any] = {
            "reservation_id": reservation_id_for(str(intent.get("intent_id") or "")),
            "actor_id": actor_id,
            "spell_ref": spell_ref,
            "slot_level": slot_level,
            "ritual": ritual,
            "declarations": declarations,
            "auto_facts": auto_facts,
            "material_check": material_check(
                self.bundle, spell, actor, canonical, instance,
            ),
            "created_at_minute": now,
            "status": "pending",
        }
        return [reserved_event(record)], record

    def _field_narrative_reject(
        self, instance: Any, intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        record = reservation_record(
            self.read_state(instance), str(intent.get("reservation_id") or ""),
        )
        if record is None:  # pragma: no cover - validation guards this
            raise CombatIntentError("the narrative reservation does not exist")
        return [rejected_event(
            record, reason=str(intent.get("reason") or ""),
            rejected_at_minute=self._logical_minutes(instance),
        )]

    def _field_narrative_confirm(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
        entry: dict[str, Any], *, clock_offset_minutes: int = 0,
    ) -> list[dict[str, Any]]:
        actor_id = str(intent["actor_id"])
        spell_ref = str(intent["spell_ref"])
        spell = self.spells.get(spell_ref)
        if not isinstance(spell, dict):  # pragma: no cover - validation guards this
            raise CombatIntentError("spell does not exist in the ruleset")
        reservation_id = str(intent.get("reservation_id") or "")
        record = reservation_record(self.read_state(instance), reservation_id)
        if record is None:  # pragma: no cover - validation guards this
            raise CombatIntentError("the narrative reservation does not exist")
        try:
            facts, deviations = resolve_confirmed_facts(
                record, spell, str(entry.get("id") or ""), intent.get("confirmed_facts"),
            )
        except NarrativeRefusal as exc:
            raise CombatIntentError(exc.message) from None
        now = self._logical_minutes(instance)
        ritual = bool(record.get("ritual"))
        slot_level = int(record.get("slot_level") or 0)
        actor = self._actor_view(instance, combat, actor_id)
        canonical = self._canonical_for_actor(instance, actor_id)
        events: list[dict[str, Any]] = [confirmed_event(
            record, deviations=deviations,
            material_confirmed=bool(intent.get("material_confirmed")),
            confirmed_at_minute=now,
            confirmed_facts=(facts if intent.get("confirmed_facts") is not None else None),
        )]
        if not ritual:
            caster = spell_caster(actor, spell_ref)
            events.extend(spell_cost_events(caster, spell, slot_level))
        target_ids = _field_target_ids(intent, actor_id)
        if bool(spell.get("concentration")):
            if concentration_holder(deepcopy(canonical)).get("concentration"):
                events.append({
                    "type": "dnd2024.concentration.ended", "actor_id": actor_id,
                    "reason": "new_concentration_spell",
                })
            started: dict[str, Any] = {
                "type": "dnd2024.concentration.started", "actor_id": actor_id,
                "spell_ref": spell_ref, "target_ids": target_ids,
            }
            minutes = minutes_for_narrative(spell)
            if minutes is None:
                if not narrative_is_permanent(spell):  # pragma: no cover - validated
                    raise CombatIntentError("concentration has no world-clock duration")
            else:
                started["expires_at_minute"] = (
                    now + int(clock_offset_minutes) + minutes
                )
            events.append(started)
        cast_event: dict[str, Any] = {
            "type": "dnd2024.spell.cast", "actor_id": actor_id,
            "spell_ref": spell_ref, "slot_level": slot_level,
            "target_ids": target_ids, "context": "field",
            "reservation_id": reservation_id,
        }
        if ritual:
            cast_event["ritual"] = True
        events.append(cast_event)
        events.append({
            "type": "dnd2024.spell.narrative", "actor_id": actor_id,
            "spell_ref": spell_ref, "slot_level": slot_level,
            "reservation_id": reservation_id, "resolution": "narrative",
        })
        declarations = record.get("declarations")
        scene_id = "current"
        if isinstance(declarations, list) and declarations and isinstance(declarations[0], dict):
            scene_id = str(declarations[0].get("scene") or "current")
        try:
            events.extend(narrative_fact_events(
                facts, spell_ref=spell_ref, spell=spell,
                reservation_id=reservation_id, caster_id=actor_id,
                target_ids=target_ids, now_minute=now,
                clock_offset_minutes=clock_offset_minutes, scene_id=scene_id,
            ))
        except NarrativeRefusal as exc:
            raise CombatIntentError(exc.message) from None
        return events

    def _field_revive_events(
        self, instance: Any, combat: dict[str, Any], intent: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Settle a revive spell: pay the slot, cast, then revive the target."""

        actor_id = str(intent["actor_id"])
        spell_ref = str(intent["spell_ref"])
        spell = self.spells.get(spell_ref)
        definition = revive_definition(spell_ref)
        if not isinstance(spell, dict) or definition is None:
            raise CombatIntentError("spell does not exist in the ruleset")
        ritual = bool(intent.get("ritual"))
        slot_level = 0 if ritual else int(intent.get("slot_level", spell["level"]) or 0)
        target_ids = _field_target_ids(intent, actor_id)
        events: list[dict[str, Any]] = []
        if not ritual:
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
        return events

    # -- reducer ----------------------------------------------------------

    def _reduce_event(self, snapshot: dict[str, Any], event: dict[str, Any]) -> None:
        event_type = str(event.get("type") or "")
        if event_type.startswith("dnd2024.scene.") and reduce_scene_event(snapshot, event):
            return
        if event_type in {
            "dnd2024.spell.narrative_reserved",
            "dnd2024.spell.narrative_confirmed",
            "dnd2024.spell.narrative_rejected",
        }:
            if reduce_narrative_event(snapshot, event):
                return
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
