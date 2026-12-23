"""Pact of the Chain: chained familiar form whitelist and the forgo-attack reaction.

Three answers live here, all derived from declarations rather than feature ids:

* which extra stat-block forms the owner's invocation allows a familiar to take
  (``chain_familiar_forms`` -- the same parameter the summon plan trusts),
* whether one forgo-attack request is legal right now
  (``validate_familiar_attack`` -- reaching a living familiar that can still
  spend its Reaction, paying with one of the owner's own attacks, and a legal
  hostile target in the attack's range),
* the projection row the combat panel offers for that request
  (``familiar_attack_row``).

The forgo-attack itself is an ordinary attack made by the familiar, paid for
with the familiar's Reaction.  It is *not* an Opportunity Attack: the attack
resolution runs with ``opportunity=False`` and ``from_attack_action=False`` so
Opportunity-Attack-only rules (Escape the Horde, "no Opportunity Attacks")
never attach to it.  The cost events are ordered owner first, familiar second;
the familiar's generic ``attack.spent`` is replaced in place by the
``reaction.spent`` event that actually pays for it.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any

from src.engine.modules import ruleset_runtime

from .check_modes import action_pool_available
from .environment import wall_cover_row
from .primitives import CombatIntentError

#: Parameter keys that declare the forms beyond the spell's ordinary pool and
#: the single spell those forms are allowed for.
_CHAIN_FORMS_KEY = "chain_familiar_forms"
_CHAIN_SPELL_KEY = "chain_familiar_spell"
#: Closed payload field set for a ``familiar_attack`` intent.
_FAMILIAR_ATTACK_FIELDS = frozenset({
    "intent_id", "type", "expected_version", "submitted_by",
    "actor_id", "target_id", "attack_id",
})
#: The action-economy verb the owner pays with (the Attack action's verb).
_ATTACK_VERB = "attack"


def chain_familiar_declaration(
    features: Any, character: Mapping[str, Any] | None,
) -> tuple[str, tuple[str, ...]]:
    """``(spell_id, extra_forms)`` declared by the owned invocation.

    Both halves live on the same declaration: a whitelist without its spell
    would let any stat-block summon borrow the special forms, so the scope is
    read together and fails closed when either piece is missing.
    """

    for definition in features.features_for(character):
        raw = definition.parameters.get(_CHAIN_FORMS_KEY)
        if not raw:
            continue
        spell = str(definition.parameters.get(_CHAIN_SPELL_KEY) or "").strip()
        spell_id = spell.removeprefix("spell:")
        if not spell_id:
            return "", ()
        return spell_id, tuple(str(item) for item in raw)
    return "", ()


def chain_familiar_forms(
    features: Any, character: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    """The extra stat-block forms ``character`` may pick for its familiar.

    Empty when the character owns no active feature declaring both the spell
    and the extra forms.
    """

    return chain_familiar_declaration(features, character)[1]


def chain_familiar_forms_for_spell(
    features: Any, character: Mapping[str, Any] | None, spell_ref: str,
) -> tuple[str, ...]:
    """The extra forms only for the spell the declaration scoped them to."""

    spell_id, forms = chain_familiar_declaration(features, character)
    if not spell_id or not forms:
        return ()
    if str(spell_ref or "").removeprefix("spell:") != spell_id:
        return ()
    return forms


def _familiar_record(
    instance: Any, actor_id: str, spell_id: str,
) -> Mapping[str, Any] | None:
    """The single ``spell_id`` summon record owned by ``actor_id``, fail closed."""

    if not spell_id:
        return None
    state = ruleset_runtime.read_state(instance)
    party = state.get("party") if isinstance(state, Mapping) else None
    summons = party.get("summons") if isinstance(party, Mapping) else None
    if not isinstance(summons, Mapping):
        return None
    rows = [
        record for record in summons.values()
        if isinstance(record, Mapping)
        and str(record.get("owner_actor_id") or "") == actor_id
        and str(record.get("source_spell_ref") or "")
        == f"spell:{spell_id}"
    ]
    if not rows:
        return None
    if len(rows) > 1:
        raise CombatIntentError("your familiar is ambiguous")
    return rows[0]


def _chained_familiar(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any],
) -> tuple[Mapping[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """``(record, view, attacks)`` for the owner's one living familiar."""

    spell_id, forms = chain_familiar_declaration(
        engine.features, engine._feature_character(actor),
    )
    if (
        actor.get("kind") not in {"player", "companion"}
        or not spell_id
        or not forms
    ):
        raise CombatIntentError("this actor cannot command a chained familiar")
    record = _familiar_record(instance, str(actor["actor_id"]), spell_id)
    if record is None:
        raise CombatIntentError("you have no familiar to command")
    familiar_id = str(record.get("actor_id") or "")
    if not familiar_id or familiar_id not in (combat.get("initiative") or []):
        raise CombatIntentError("your familiar is not in this combat")
    familiar = engine._actor_view(instance, combat, familiar_id)
    attacks = engine._available_attacks(familiar)
    return record, familiar, attacks


def _attack_long_range(attack: Mapping[str, Any]) -> int:
    return int(attack.get("long_range") or attack.get("range", 5) or 5)


def _owner_can_attack(economy: Mapping[str, Any]) -> bool:
    """Whether one of the owner's own attacks can be forgone right now."""

    return bool(
        action_pool_available(economy, "action", _ATTACK_VERB)
        or int(economy.get("attacks_remaining", 0) or 0) >= 1
    )


def _owner_attack_cost_event(
    engine: Any, combat: dict[str, Any], actor: Mapping[str, Any],
) -> dict[str, Any]:
    """What forgoing one of the owner's attacks costs.

    A bonded pact weapon brings its own attack allowance (Thirsting Blade), so
    the price is priced as an attack with that weapon; every other attack uses
    the class table's number.
    """

    weapon = (
        {"pact_weapon": True} if actor.get("pact_weapon_ref") else None
    )
    return engine._attack_cost_event(
        combat, actor, verb=_ATTACK_VERB, attack_action=True, weapon=weapon,
    )


def validate_familiar_attack(
    engine: Any, instance: Any, combat: dict[str, Any],
    payload: Mapping[str, Any], actor: Mapping[str, Any],
    economy: Mapping[str, Any],
) -> None:
    """Refuse a ``familiar_attack`` intent before anything is rolled or paid."""

    if set(payload) - _FAMILIAR_ATTACK_FIELDS:
        raise CombatIntentError("familiar_attack intent has unknown field(s)")
    _record, familiar, attacks = _chained_familiar(
        engine, instance, combat, actor,
    )
    familiar_id = str(familiar["actor_id"])
    if not engine._reaction_eligible(combat, familiar, opportunity=False):
        raise CombatIntentError("the familiar cannot take a reaction")
    if not _owner_can_attack(economy):
        raise CombatIntentError("the Attack action is no longer available")
    target_id = str(payload.get("target_id") or "")
    target = engine._actor_view(instance, combat, target_id)
    if str(target.get("side") or "") == str(familiar.get("side") or "") or target["hp"] <= 0:
        raise CombatIntentError("attack target must be a living hostile actor")
    if wall_cover_row(combat, familiar_id, target_id) is not None:
        raise CombatIntentError("a wall blocks the line to that target")
    attack_id = str(payload.get("attack_id") or "")
    attack = next(
        (item for item in attacks if str(item.get("id") or "") == attack_id),
        None,
    )
    if attack is None:
        raise CombatIntentError("the familiar has no such attack")
    distance = engine._distance(combat, familiar_id, target_id)
    long_range = _attack_long_range(attack)
    if distance > long_range:
        raise CombatIntentError(
            f"target is out of range ({distance} > {long_range} feet)"
        )


def familiar_attack_events(
    engine: Any, instance: Any, combat: dict[str, Any],
    payload: Mapping[str, Any], rng: Any,
) -> list[dict[str, Any]]:
    """Settle one forgo-attack request: owner cost, then the familiar's attack."""

    actor = engine._actor_view(instance, combat, str(payload["actor_id"]))
    familiar = _chained_familiar(engine, instance, combat, actor)[1]
    familiar_id = str(familiar["actor_id"])
    events: list[dict[str, Any]] = [
        _owner_attack_cost_event(engine, combat, actor),
    ]
    attack_events = engine._attack_events(
        instance, combat,
        {
            "intent_id": str(payload.get("intent_id") or ""),
            "actor_id": familiar_id,
            "target_id": str(payload["target_id"]),
            "attack_id": str(payload["attack_id"]),
        },
        rng,
        actor_view=familiar,
        # A normal attack paid with the familiar's Reaction -- explicitly not
        # an Opportunity Attack, so opportunity-only modifiers never apply.
        opportunity=False,
        from_attack_action=False,
        spend_attack_action=True,
    )
    for index, event in enumerate(attack_events):
        if (
            event.get("type") == "dnd2024.attack.spent"
            and str(event.get("actor_id") or "") == familiar_id
        ):
            attack_events[index] = {
                "type": "dnd2024.reaction.spent",
                "actor_id": familiar_id,
                "reason": "pact_of_the_chain",
            }
            break
    else:  # pragma: no cover - spend_attack_action=True always emits one
        raise CombatIntentError("the familiar attack did not pay its reaction")
    events.extend(attack_events)
    return events


def familiar_attack_row(
    engine: Any, instance: Any, combat: Mapping[str, Any],
    actor: Mapping[str, Any], economy: Mapping[str, Any], version: int,
) -> dict[str, Any] | None:
    """The panel row for one legal forgo-attack, or ``None`` when unavailable."""

    if actor.get("kind") not in {"player", "companion"}:
        return None
    if not chain_familiar_forms(engine.features, engine._feature_character(actor)):
        return None
    try:
        _record, familiar, attacks = _chained_familiar(
            engine, instance, combat, actor,
        )
    except CombatIntentError:
        return None
    if not engine._reaction_eligible(combat, familiar, opportunity=False):
        return None
    if not _owner_can_attack(economy) or not attacks:
        return None
    familiar_id = str(familiar["actor_id"])
    targets: list[dict[str, Any]] = []
    for target in engine._hostile_targets(instance, combat, familiar_id):
        if int(target.get("hp", 0) or 0) <= 0:
            continue
        target_id = str(target.get("actor_id") or "")
        if not target_id:
            continue
        if wall_cover_row(combat, familiar_id, target_id) is not None:
            continue
        distance = engine._distance(combat, familiar_id, target_id)
        reachable = [
            item for item in attacks
            if isinstance(item, Mapping)
            and distance <= _attack_long_range(item)
        ]
        if not reachable:
            continue
        row = deepcopy(target)
        row["distance_ft"] = distance
        targets.append(row)
    if not targets:
        return None
    return {
        "type": "familiar_attack",
        "label": "Familiar Attack",
        "actor_id": str(actor["actor_id"]),
        "expected_version": int(version),
        "familiar": {
            "actor_id": familiar_id,
            "name": str(familiar.get("name") or ""),
            "hp": int(familiar.get("hp", 0) or 0),
            "max_hp": int(familiar.get("max_hp", 0) or 0),
        },
        "attacks": [
            {
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or ""),
                "attack_bonus": int(item.get("attack_bonus", 0) or 0),
                "damage": deepcopy(item.get("damage") or []),
                "range": int(item.get("range", 5) or 5),
                "long_range": int(
                    item.get("long_range") or item.get("range", 5) or 5
                ),
            }
            for item in attacks if isinstance(item, Mapping)
        ],
        "targets": deepcopy(targets),
    }
