"""The single hostile/non-hostile predicate for out-of-combat actions.

This module is pure: it reads the intent, spell metadata, spell effect
declarations and capability declarations, and returns a :class:`ScopeDecision`.
It never reads game state, rolls dice or writes anything.

The rule is a whitelist, not a blacklist:

* only ``cast_spell``, ``class_capability`` and ``activate_item`` are field
  intents;
* targets must be ``self``, ``player:<id>`` or ``companion:<id>``;
* a declared spell effect is allowed only when its mode is in
  ``FIELD_SPELL_MODES``; no declaration is the existing narrative channel and
  is allowed; declared hostile modes are refused as hostile; every other mode
  or a missing mode is unsupported (fail closed);
* a class capability is allowed only when every action kind is in
  ``FIELD_CAPABILITY_KINDS`` and its target set needs no enemy or battlefield
  position; hostile capabilities are refused as hostile.

Validation, the action dock projection and front-end guidance all call this
function instead of re-deriving the rules.  Ownership and existence checks
(does this player belong to this game? is this companion active?) belong to
the field validation layer; this predicate only separates hostile targets from
friendly ones and refuses malformed or unknown shapes.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

#: Decision kinds returned by :func:`classify`.
HOSTILE = "hostile"
FIELD = "field"
UNSUPPORTED = "unsupported"

#: Stable snake_case error codes promised to clients (never legacy UPPER_SNAKE).
HOSTILE_ACTION_REQUIRES_COMBAT = "hostile_action_requires_combat"
FIELD_ACTION_UNSUPPORTED = "field_action_unsupported"
SPELL_NOT_DECLARED_FOR_FIELD = "spell_not_declared_for_field"

#: The only intent types the field engine accepts.  Empty here means refused.
FIELD_INTENT_TYPES = frozenset({"cast_spell", "class_capability", "activate_item"})

#: Intent types that are hostile by definition and must go through initiative.
HOSTILE_INTENT_TYPES = frozenset({
    "attack", "multiattack", "save_action", "superior_hunters_prey",
})

#: Declared spell effect modes that settle deterministically out of combat.
#: ``revive`` belongs here: the revive spell family is an ally-only settled
#: effect, and out-of-combat casting has one implementation (the field engine).
FIELD_SPELL_MODES = frozenset({"healing", "buff", "temp_hp", "stabilize", "revive"})

#: Declared spell effect modes that target enemies or deal hostile effects.
HOSTILE_SPELL_MODES = frozenset({
    "spell_attack", "saving_throw", "area", "automatic_damage",
    "triggered_damage", "debuff",
})

#: Capability action kinds that are non-hostile and need no battle map.
#: Pinned against ``features.kinds.KIND_HANDLERS`` in the tests: every handler
#: is either field, hostile, or explicitly listed as unsupported.
FIELD_CAPABILITY_KINDS = frozenset({
    "bardic_grant",
    # Rock Gnome clockwork device: creation is a 10-minute activity, and the
    # touch activation / dismantle rows are field-safe as well.
    "clockwork_device_activate",
    "clockwork_device_create",
    "clockwork_device_dismantle",
    "divine_sense",
    "font_create_slot",
    "font_slot_to_points",
    "heal",
    "inspiration_slot_exchange",
    "lay_on_hands",
    "nature_magician",
    "restore_feature_use",
    "temp_hp",
    "wild_resurgence_to_slot",
    "wild_resurgence_to_use",
    "wild_shape_assume",
    "wild_shape_revert",
})

#: Capability action kinds that are hostile effects or hostile attacks.
HOSTILE_CAPABILITY_KINDS = frozenset({
    "abjure_foes",
    "breath_weapon",
    "divine_spark",
    "intimidating_presence",
    "quivering_palm_end",
    "repeat_spell",
    "turn_undead",
    "unarmed_strike",
})

#: Target sets a field capability may declare.  ``creature`` still passes
#: through the target-domain check first, so an ``enemy:`` target is hostile.
FIELD_CAPABILITY_TARGET_KINDS = frozenset({"none", "creature"})

#: Target sets that explicitly select enemies.
HOSTILE_CAPABILITY_TARGET_KINDS = frozenset({"hostile", "undead"})

_TARGET_PREFIXES = frozenset({"player", "companion"})
_ACTOR_PREFIXES = frozenset({"player", "companion"})
_REACTION_RE = re.compile(r"^(?:1\s+)?reaction\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ScopeDecision:
    """Result of :func:`classify`: verdict, stable error code and a reason tag."""

    kind: str
    code: str
    reason: str

    @property
    def allowed(self) -> bool:
        return self.kind == FIELD


def _field(reason: str) -> ScopeDecision:
    return ScopeDecision(FIELD, "", reason)


def _hostile(reason: str) -> ScopeDecision:
    return ScopeDecision(HOSTILE, HOSTILE_ACTION_REQUIRES_COMBAT, reason)


def _unsupported(reason: str) -> ScopeDecision:
    return ScopeDecision(UNSUPPORTED, FIELD_ACTION_UNSUPPORTED, reason)


def _value(source: Any, name: str, default: Any = None) -> Any:
    if isinstance(source, Mapping):
        return source.get(name, default)
    return getattr(source, name, default)


def _lookup(container: Any, *keys: str) -> Any:
    """Read one entry from a mapping or a catalog object exposing ``.get``."""

    if container is None:
        return None
    getter = getattr(container, "get", None)
    if not callable(getter):
        return None
    for key in keys:
        try:
            value = getter(key)
        except (KeyError, TypeError, ValueError):
            value = None
        if value is not None:
            return value
    return None


def _spell_id(spell_ref: str) -> str:
    return spell_ref[6:] if spell_ref.startswith("spell:") else spell_ref


def _is_reaction_casting(casting_time: Any) -> bool:
    return bool(_REACTION_RE.match(str(casting_time or "").strip()))


def _classify_actor_id(value: Any) -> ScopeDecision | None:
    if not isinstance(value, str) or not value:
        return _unsupported("actor_id_invalid")
    kind, separator, rest = value.partition(":")
    if separator != ":":
        return _unsupported("actor_id_invalid")
    if kind == "enemy":
        return _hostile("hostile_actor")
    if kind not in _ACTOR_PREFIXES:
        return _hostile("unknown_actor_prefix")
    if not rest or ":" in rest or any(char.isspace() for char in rest):
        return _unsupported("actor_id_invalid")
    return None


def _classify_target_id(value: Any) -> ScopeDecision | None:
    if not isinstance(value, str):
        return _unsupported("target_id_not_a_string")
    if not value:
        return _unsupported("target_id_empty")
    if value == "self":
        return None
    kind, separator, rest = value.partition(":")
    if separator != ":":
        return _hostile("unknown_target_prefix")
    if kind == "enemy":
        return _hostile("hostile_target")
    if kind not in _TARGET_PREFIXES:
        return _hostile("unknown_target_prefix")
    if not rest or ":" in rest or any(char.isspace() for char in rest):
        return _unsupported("malformed_target_id")
    return None


def _classify_targets(intent: Mapping[str, Any]) -> ScopeDecision | None:
    raw_ids = intent.get("target_ids")
    if raw_ids is not None:
        if not isinstance(raw_ids, (list, tuple)):
            return _unsupported("target_ids_not_a_list")
        for value in raw_ids:
            decision = _classify_target_id(value)
            if decision is not None:
                return decision
    raw_id = intent.get("target_id")
    if raw_id not in (None, ""):
        return _classify_target_id(raw_id)
    return None


def _classify_cast_spell(
    intent: Mapping[str, Any], *, spell_effects: Any, spells: Any,
    adjudication_spells: frozenset[str],
    revive_spells: frozenset[str] = frozenset(),
) -> ScopeDecision:
    spell_ref = intent.get("spell_ref")
    if not isinstance(spell_ref, str) or not spell_ref.strip():
        return _unsupported("spell_ref_missing")
    spell_ref = spell_ref.strip()
    bare = _spell_id(spell_ref)
    spell = _lookup(spells, spell_ref, bare, f"spell:{bare}")
    if not isinstance(spell, Mapping):
        return _unsupported("spell_unknown")
    if _is_reaction_casting(spell.get("casting_time")):
        return _unsupported("reaction_not_available_out_of_combat")
    effect = _lookup(spell_effects, bare, spell_ref, f"spell:{bare}")
    if effect is None:
        if bare in adjudication_spells:
            return _field("spell_adjudication")
        if bare in revive_spells:
            # R2: raise_dead / resurrection settle through the revive semantics
            # table, not a combat spell_effects row; the field validation branch
            # still refuses unimplemented forms whole.
            return _field("spell_revive")
        if intent.get("gm_override") is not None:
            # The GM may admit one undeclared spell out of combat; the flag's
            # shape, the GM identity and the reason are checked by the field
            # validator so a malformed flag is refused with its own code.
            return _field("spell_override")
        return ScopeDecision(
            UNSUPPORTED, SPELL_NOT_DECLARED_FOR_FIELD,
            SPELL_NOT_DECLARED_FOR_FIELD,
        )
    if not isinstance(effect, Mapping):
        return _unsupported("spell_effect_malformed")
    mode = effect.get("mode")
    if not isinstance(mode, str) or not mode:
        return _unsupported("spell_mode_missing")
    if mode in FIELD_SPELL_MODES:
        return _field(f"spell_mode_{mode}")
    if mode in HOSTILE_SPELL_MODES:
        return _hostile(f"spell_mode_{mode}")
    return _unsupported(f"spell_mode_{mode}")


def _classify_capability(
    intent: Mapping[str, Any], *, capabilities: Any,
) -> ScopeDecision:
    capability_id = intent.get("capability_id")
    if not isinstance(capability_id, str) or not capability_id.strip():
        return _unsupported("capability_id_missing")
    capability = _lookup(capabilities, capability_id.strip())
    if capability is None:
        return _unsupported("capability_unknown")
    if bool(_value(capability, "requires_hostile_target", False)):
        return _hostile("capability_requires_hostile_target")
    target_kind = _value(capability, "target_kind", "none")
    if not isinstance(target_kind, str) or not target_kind:
        target_kind = "none"
    if target_kind in HOSTILE_CAPABILITY_TARGET_KINDS:
        return _hostile(f"capability_target_kind_{target_kind}")
    actions = _value(capability, "actions", ())
    if isinstance(actions, (str, bytes)) or not isinstance(actions, (list, tuple)):
        return _unsupported("capability_actions_malformed")
    if not actions:
        return _unsupported("capability_actions_missing")
    kinds: list[str] = []
    for action in actions:
        kind = _value(action, "kind", "")
        if not isinstance(kind, str) or not kind:
            return _unsupported("capability_action_kind_missing")
        kinds.append(kind)
    if any(kind in HOSTILE_CAPABILITY_KINDS for kind in kinds):
        return _hostile("capability_kind_hostile")
    if any(kind not in FIELD_CAPABILITY_KINDS for kind in kinds):
        return _unsupported("capability_kind_unsupported")
    if target_kind not in FIELD_CAPABILITY_TARGET_KINDS:
        return _unsupported(f"capability_target_kind_{target_kind}")
    return _field("capability_field_safe")


def _classify_item(intent: Mapping[str, Any]) -> ScopeDecision:
    item_ref = intent.get("item_ref")
    if not isinstance(item_ref, str) or not item_ref.strip():
        return _unsupported("item_ref_missing")
    return _field("item_activation")


def classify(
    intent: Any,
    *,
    spell_effects: Any,
    spells: Any,
    capabilities: Any,
    adjudication_spells: frozenset[str] | None = None,
    revive_spells: frozenset[str] | None = None,
) -> ScopeDecision:
    """Classify one out-of-combat intent.

    ``spell_effects`` is the ``spell_effects`` table keyed by bare spell id;
    ``spells`` is either a mapping or a catalog exposing ``get(spell_ref)``;
    ``capabilities`` maps capability ids to declarations (objects or dicts)
    exposing ``actions``, ``target_kind`` and ``requires_hostile_target``.
    ``adjudication_spells`` is the closed set of bare spell ids that declare
    open-cast adjudication parts; ``None`` means the empty set (fail closed).

    The return value is always a :class:`ScopeDecision`; callers must branch on
    ``decision.kind`` (or ``decision.allowed``) rather than parsing ``reason``.
    """

    if not isinstance(intent, Mapping):
        return _unsupported("intent_not_object")
    intent_type = intent.get("type")
    if not isinstance(intent_type, str) or not intent_type:
        return _unsupported("intent_type_missing")
    if intent_type in HOSTILE_INTENT_TYPES:
        return _hostile(f"intent_type_{intent_type}")
    if intent_type == "spell.adjudication.resolve":
        # A GM reply is not tied to a hostile/ally target or the caster's
        # ownership; the validation layer gates it on ``submitted_by == gm``.
        return _field("spell_adjudication_resolve")
    if intent_type not in FIELD_INTENT_TYPES:
        return _unsupported("intent_type_unsupported")

    raw_actor = intent.get("actor_id")
    if raw_actor is not None:
        actor_decision = _classify_actor_id(raw_actor)
        if actor_decision is not None:
            return actor_decision

    target_decision = _classify_targets(intent)
    if target_decision is not None:
        return target_decision

    if intent_type == "cast_spell":
        return _classify_cast_spell(
            intent, spell_effects=spell_effects, spells=spells,
            adjudication_spells=adjudication_spells or frozenset(),
            revive_spells=revive_spells or frozenset(),
        )
    if intent_type == "class_capability":
        return _classify_capability(intent, capabilities=capabilities)
    return _classify_item(intent)
