"""PR-2 of field actions: one hostile/non-hostile predicate.

``field.scope.classify`` is the single decision table shared by validation,
the action-dock projection and front-end guidance.  The tests pin:

* field intent whitelist and target domain prefixes (including forged and
  differently-cased prefixes);
* every declared spell effect mode in the shipped catalogue -- allowed,
  hostile, or explicitly unsupported (fail closed);
* the narrative channel for spells with no effect declaration;
* capability kinds against ``KIND_HANDLERS`` so no new handler silently
  defaults to allowed or hostile;
* stable snake_case error codes.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from src.rulesets.dnd2024.features.kinds import KIND_HANDLERS
from src.rulesets.dnd2024.field.scope import (
    FIELD,
    FIELD_ACTION_UNSUPPORTED,
    FIELD_CAPABILITY_KINDS,
    FIELD_CAPABILITY_TARGET_KINDS,
    FIELD_INTENT_TYPES,
    FIELD_SPELL_MODES,
    HOSTILE,
    HOSTILE_ACTION_REQUIRES_COMBAT,
    HOSTILE_CAPABILITY_KINDS,
    HOSTILE_CAPABILITY_TARGET_KINDS,
    HOSTILE_INTENT_TYPES,
    HOSTILE_SPELL_MODES,
    SPELL_NOT_DECLARED_FOR_FIELD,
    UNSUPPORTED,
    ScopeDecision,
    classify,
)
from src.webui.errors import LEGACY_DECLARED_CODES, validate_error_code

ROOT = Path(__file__).resolve().parents[2]
CONTENT = ROOT / "templates" / "rulesets" / "dnd2024_srd" / "content"
SNAKE = re.compile(r"^[a-z][a-z0-9]*(?:_[a-z0-9]+)*$")

#: Every mode in the shipped ``spell_effects`` table and its disposition.
EXPECTED_SPELL_MODES: dict[str, str] = {
    "healing": FIELD,
    "buff": FIELD,
    "temp_hp": FIELD,
    "stabilize": FIELD,
    "spell_attack": HOSTILE,
    "saving_throw": HOSTILE,
    "area": HOSTILE,
    "automatic_damage": HOSTILE,
    "triggered_damage": HOSTILE,
    "debuff": HOSTILE,
    "obscuring_zone": UNSUPPORTED,
    "teleport": UNSUPPORTED,
    "dispel": UNSUPPORTED,
    "revive": FIELD,
    "reaction_defense": UNSUPPORTED,
    "form": UNSUPPORTED,
    "summon": UNSUPPORTED,
    "construct": UNSUPPORTED,
}

#: Handlers that are neither field-safe nor hostile by themselves.
EXPECTED_UNSUPPORTED_CAPABILITY_KINDS = frozenset({
    "action_surge",
    "bind_pact_weapon",
    "command_summon",
    "conjure_pact_weapon",
    "construct_maneuver",
    "dash",
    "disengage",
    "dodge",
    "dragon_wings",
    "end_long_effect",
    "gaze_of_two_minds",
    "grant_flight",
    "gaze_of_two_minds_maintain",
    "hide",
    "holy_nimbus",
    "innate_sorcery",
    "invisible",
    "large_form",
    "natures_sanctuary",
    "natures_sanctuary_move",
    "preserve_life",
    "rage",
    "rage_sustain",
    "resistance_all",
    "steady_aim",
    "teleport",
})


def _load(name: str) -> Any:
    return json.loads((CONTENT / name).read_text(encoding="utf-8"))


def _spell_effects() -> dict[str, dict[str, Any]]:
    return dict(_load("combat_catalogs/srd_combat_core.json")["spell_effects"])


def _spells() -> dict[str, dict[str, Any]]:
    return {
        f"spell:{row['id']}": row
        for row in _load("spell_catalogs/srd_spells.json")["spells"]
    }


def _capabilities() -> dict[str, dict[str, Any]]:
    raw = _load("class_feature_catalogs/srd_class_features.json")
    found: dict[str, dict[str, Any]] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if isinstance(node.get("capabilities"), list):
                for capability in node["capabilities"]:
                    found[capability["id"]] = capability
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(raw)
    return found


@pytest.fixture(scope="module")
def spell_effects() -> dict[str, dict[str, Any]]:
    return _spell_effects()


@pytest.fixture(scope="module")
def spells() -> dict[str, dict[str, Any]]:
    return _spells()


@pytest.fixture(scope="module")
def capabilities() -> dict[str, dict[str, Any]]:
    return _capabilities()


def _cast(spell_ref: str, *targets: str, **extra: Any) -> dict[str, Any]:
    return {
        "type": "cast_spell",
        "actor_id": "player:u1",
        "spell_ref": spell_ref,
        "target_ids": list(targets),
        **extra,
    }


def _decide(
    intent: Any,
    *,
    spell_effects: dict[str, Any] | None = None,
    spells: dict[str, Any] | None = None,
    capabilities: dict[str, Any] | None = None,
    narrative_spells: frozenset[str] | None = None,
) -> ScopeDecision:
    return classify(
        intent,
        spell_effects=spell_effects if spell_effects is not None else {},
        spells=spells if spells is not None else {},
        capabilities=capabilities if capabilities is not None else {},
        narrative_spells=narrative_spells,
    )


# ---------------------------------------------------------------- error codes


def test_error_codes_are_snake_case_and_not_legacy() -> None:
    for code in (HOSTILE_ACTION_REQUIRES_COMBAT, FIELD_ACTION_UNSUPPORTED):
        assert SNAKE.match(code)
        assert validate_error_code(code) == code
        assert code not in LEGACY_DECLARED_CODES


def test_classified_decisions_carry_their_stable_codes(
    spell_effects: dict[str, Any], spells: dict[str, Any], capabilities: dict[str, Any],
) -> None:
    field = classify(
        _cast("spell:cure_wounds", "player:u1"),
        spell_effects=spell_effects, spells=spells, capabilities=capabilities,
    )
    hostile = classify(
        _cast("spell:fireball", "enemy:goblin"),
        spell_effects=spell_effects, spells=spells, capabilities=capabilities,
    )
    unsupported = classify(
        _cast("spell:misty_step"),
        spell_effects=spell_effects, spells=spells, capabilities=capabilities,
    )
    assert (field.kind, field.code) == (FIELD, "")
    assert field.allowed is True
    assert (hostile.kind, hostile.code) == (HOSTILE, HOSTILE_ACTION_REQUIRES_COMBAT)
    assert hostile.allowed is False
    assert (unsupported.kind, unsupported.code) == (
        UNSUPPORTED, FIELD_ACTION_UNSUPPORTED,
    )
    assert unsupported.allowed is False


# ------------------------------------------------------------- intent types


@pytest.mark.parametrize("intent_type", sorted(FIELD_INTENT_TYPES))
def test_field_intent_types_are_the_three_action_families(intent_type: str) -> None:
    assert intent_type in {"cast_spell", "class_capability", "activate_item"}


@pytest.mark.parametrize("intent_type", sorted(HOSTILE_INTENT_TYPES))
def test_hostile_intent_types_are_refused_as_hostile(intent_type: str) -> None:
    decision = _decide({"type": intent_type, "actor_id": "player:u1"})
    assert decision.kind == HOSTILE
    assert decision.code == HOSTILE_ACTION_REQUIRES_COMBAT


@pytest.mark.parametrize(
    "intent_type",
    ["move", "end_turn", "dash", "dodge", "disengage", "hide", "death_save",
     "ability_check", "combat.start", "exploration.cast_spell"],
)
def test_non_whitelisted_intent_types_are_unsupported(intent_type: str) -> None:
    decision = _decide({"type": intent_type, "actor_id": "player:u1"})
    assert decision.kind == UNSUPPORTED
    assert decision.code == FIELD_ACTION_UNSUPPORTED


@pytest.mark.parametrize("intent", [None, [], "cast_spell", {}, {"type": ""}])
def test_malformed_intents_are_unsupported(intent: Any) -> None:
    assert _decide(intent).kind == UNSUPPORTED


# --------------------------------------------------------------- target domain


@pytest.mark.parametrize(
    "targets",
    [
        ["self"],
        ["player:u1"],
        ["companion:wolf1"],
        ["player:u1", "companion:wolf1"],
    ],
)
def test_friendly_targets_are_field(
    spell_effects: dict[str, Any], spells: dict[str, Any], capabilities: dict[str, Any],
    targets: list[str],
) -> None:
    decision = classify(
        _cast("spell:cure_wounds", *targets),
        spell_effects=spell_effects, spells=spells, capabilities=capabilities,
    )
    assert decision.kind == FIELD


@pytest.mark.parametrize(
    "targets",
    [
        ["enemy:goblin"],
        ["Enemy:goblin"],
        ["ENEMY:goblin"],
        ["Player:u1"],
        ["COMPANION:wolf1"],
        ["boss"],
        ["player:u1", "enemy:goblin"],
        [" player:u1"],
        ["self "],
        ["SELF"],
        ["self:u1"],
    ],
)
def test_hostile_or_unknown_target_prefixes_are_refused(
    spell_effects: dict[str, Any], spells: dict[str, Any], capabilities: dict[str, Any],
    targets: list[str],
) -> None:
    decision = classify(
        _cast("spell:cure_wounds", *targets),
        spell_effects=spell_effects, spells=spells, capabilities=capabilities,
    )
    assert decision.kind == HOSTILE
    assert decision.code == HOSTILE_ACTION_REQUIRES_COMBAT


def test_malformed_target_shapes_are_unsupported(
    spell_effects: dict[str, Any], spells: dict[str, Any], capabilities: dict[str, Any],
) -> None:
    for targets in (
        [""], [1], "player:u1",
        ["player:"], ["companion:"], ["player:enemy:goblin"],
    ):
        intent = _cast("spell:cure_wounds")
        intent["target_ids"] = targets
        decision = classify(
            intent,
            spell_effects=spell_effects, spells=spells, capabilities=capabilities,
        )
        assert decision.kind == UNSUPPORTED, targets


def test_single_target_id_is_checked_too(
    spell_effects: dict[str, Any], spells: dict[str, Any], capabilities: dict[str, Any],
) -> None:
    intent = _cast("spell:cure_wounds")
    intent["target_id"] = "enemy:goblin"
    decision = classify(
        intent, spell_effects=spell_effects, spells=spells, capabilities=capabilities,
    )
    assert decision.kind == HOSTILE


def test_actor_domain_rejects_enemy_and_malformed_ids(
    spell_effects: dict[str, Any], spells: dict[str, Any], capabilities: dict[str, Any],
) -> None:
    for actor, expected in (
        ("player:u1", FIELD),
        ("companion:wolf1", FIELD),
        ("enemy:goblin", HOSTILE),
        ("Enemy:goblin", HOSTILE),
        ("player:", UNSUPPORTED),
        ("u1", UNSUPPORTED),
    ):
        intent = _cast("spell:cure_wounds")
        intent["actor_id"] = actor
        decision = classify(
            intent,
            spell_effects=spell_effects, spells=spells, capabilities=capabilities,
        )
        assert decision.kind == expected, actor


# ------------------------------------------------------------------ spell modes


def test_every_shipped_spell_effect_mode_has_an_explicit_disposition(
    spell_effects: dict[str, Any],
) -> None:
    assert set(FIELD_SPELL_MODES) | set(HOSTILE_SPELL_MODES) <= set(EXPECTED_SPELL_MODES)
    assert not set(FIELD_SPELL_MODES) & set(HOSTILE_SPELL_MODES)
    observed = {str(effect.get("mode")) for effect in spell_effects.values()}
    assert observed == set(EXPECTED_SPELL_MODES)


@pytest.mark.parametrize(("mode", "expected"), sorted(EXPECTED_SPELL_MODES.items()))
def test_declared_spell_modes_classify_by_whitelist(mode: str, expected: str) -> None:
    effects = {"probe": {"mode": mode}}
    spells = {"spell:probe": {"id": "probe", "casting_time": "Action"}}
    decision = _decide(
        _cast("spell:probe", "player:u1"), spell_effects=effects, spells=spells,
    )
    assert decision.kind == expected
    assert decision.reason == f"spell_mode_{mode}"


def test_unknown_spell_mode_fails_closed() -> None:
    decision = _decide(
        _cast("spell:probe"),
        spell_effects={"probe": {"mode": "future_mode"}},
        spells={"spell:probe": {"casting_time": "Action"}},
    )
    assert decision.kind == UNSUPPORTED


@pytest.mark.parametrize("effect", [{"mode": ""}, {"mode": None}, {}, "healing"])
def test_malformed_or_missing_mode_is_unsupported(effect: Any) -> None:
    decision = _decide(
        _cast("spell:probe"),
        spell_effects={"probe": effect},
        spells={"spell:probe": {"casting_time": "Action"}},
    )
    assert decision.kind == UNSUPPORTED


def test_spell_without_effect_declaration_uses_narrative_channel(
    spell_effects: dict[str, Any], spells: dict[str, Any],
) -> None:
    assert "message" not in spell_effects
    declared = _decide(
        _cast("spell:message", "player:u1"), spell_effects=spell_effects, spells=spells,
        narrative_spells=frozenset({"message"}),
    )
    assert declared.kind == FIELD
    assert declared.reason == "spell_narrative"
    refused = _decide(
        _cast("spell:message", "player:u1"), spell_effects=spell_effects, spells=spells,
    )
    assert refused.kind == UNSUPPORTED
    assert refused.code == SPELL_NOT_DECLARED_FOR_FIELD


def test_unknown_and_missing_spell_refs_are_unsupported(
    spell_effects: dict[str, Any], spells: dict[str, Any],
) -> None:
    for spell_ref in ("spell:not_a_spell", "not_a_spell", "", "   "):
        intent = _cast(spell_ref)
        decision = _decide(intent, spell_effects=spell_effects, spells=spells)
        assert decision.kind == UNSUPPORTED


def test_spell_lookup_accepts_bare_and_prefixed_keys() -> None:
    effect = {"mode": "healing"}
    row = {"id": "probe", "casting_time": "Action"}
    for spells in ({"probe": row}, {"spell:probe": row}):
        decision = _decide(
            _cast("spell:probe", "player:u1"),
            spell_effects={"probe": effect}, spells=spells,
        )
        assert decision.kind == FIELD


def test_reaction_casting_has_no_field_entry(
    spell_effects: dict[str, Any], spells: dict[str, Any],
) -> None:
    decision = _decide(
        _cast("spell:shield"), spell_effects=spell_effects, spells=spells,
    )
    assert decision.kind == UNSUPPORTED
    assert decision.reason == "reaction_not_available_out_of_combat"


def test_reaction_is_refused_even_with_an_allowed_effect_mode() -> None:
    decision = _decide(
        _cast("spell:probe"),
        spell_effects={"probe": {"mode": "healing"}},
        spells={"spell:probe": {
            "casting_time": "Reaction, which you take when hit",
        }},
    )
    assert decision.kind == UNSUPPORTED
    assert decision.reason == "reaction_not_available_out_of_combat"


# --------------------------------------------------------------- capabilities


def test_capability_kind_partition_matches_the_handler_registry() -> None:
    assert not FIELD_CAPABILITY_KINDS & HOSTILE_CAPABILITY_KINDS
    assert FIELD_CAPABILITY_KINDS | HOSTILE_CAPABILITY_KINDS <= set(KIND_HANDLERS)
    remaining = set(KIND_HANDLERS) - FIELD_CAPABILITY_KINDS - HOSTILE_CAPABILITY_KINDS
    assert remaining == EXPECTED_UNSUPPORTED_CAPABILITY_KINDS
    assert not FIELD_CAPABILITY_TARGET_KINDS & HOSTILE_CAPABILITY_TARGET_KINDS


@pytest.mark.parametrize("kind", sorted(FIELD_CAPABILITY_KINDS))
def test_every_field_capability_kind_is_allowed(kind: str) -> None:
    decision = _decide(
        {"type": "class_capability", "actor_id": "player:u1", "capability_id": "probe"},
        capabilities={"probe": {
            "actions": [{"kind": kind}], "target_kind": "none",
            "requires_hostile_target": False,
        }},
    )
    assert decision.kind == FIELD


@pytest.mark.parametrize("kind", sorted(HOSTILE_CAPABILITY_KINDS))
def test_every_hostile_capability_kind_is_refused_as_hostile(kind: str) -> None:
    decision = _decide(
        {"type": "class_capability", "actor_id": "player:u1", "capability_id": "probe"},
        capabilities={"probe": {
            "actions": [{"kind": kind}], "target_kind": "none",
            "requires_hostile_target": False,
        }},
    )
    assert decision.kind == HOSTILE


@pytest.mark.parametrize("kind", sorted(EXPECTED_UNSUPPORTED_CAPABILITY_KINDS))
def test_combat_only_capability_kinds_are_unsupported(kind: str) -> None:
    decision = _decide(
        {"type": "class_capability", "actor_id": "player:u1", "capability_id": "probe"},
        capabilities={"probe": {
            "actions": [{"kind": kind}], "target_kind": "none",
            "requires_hostile_target": False,
        }},
    )
    assert decision.kind == UNSUPPORTED


def test_capability_declarations_from_the_shipped_catalog(
    capabilities: dict[str, Any],
) -> None:
    decisions = {
        capability_id: _decide(
            {
                "type": "class_capability",
                "actor_id": "player:u1",
                "capability_id": capability_id,
            },
            capabilities=capabilities,
        ).kind
        for capability_id in capabilities
    }
    counts = Counter(decisions.values())
    assert counts == {FIELD: 18, HOSTILE: 7, UNSUPPORTED: 27}
    for capability_id in (
        "lay_on_hands", "second_wind", "wholeness_of_body", "tireless",
        "wild_shape_assume", "wild_shape_revert", "bardic_inspiration",
        "divine_sense", "font_create_slot", "font_slot_to_points",
    ):
        assert decisions[capability_id] == FIELD, capability_id
    for capability_id in (
        "flurry_of_blows", "bonus_unarmed_strike", "turn_undead",
        "abjure_foes", "divine_spark", "intimidating_presence",
        "quivering_palm_end",
    ):
        assert decisions[capability_id] == HOSTILE, capability_id
    for capability_id in (
        "natures_sanctuary", "natures_sanctuary_move", "natures_veil",
        "patient_defense", "step_of_the_wind", "rage", "holy_nimbus",
        "preserve_life", "action_surge", "cunning_hide",
    ):
        assert decisions[capability_id] == UNSUPPORTED, capability_id


def test_capability_target_kind_hostile_and_position(
    capabilities: dict[str, Any],
) -> None:
    hostile_by_target = {
        "turn_undead": capabilities["turn_undead"],
        "undead_probe": {
            "actions": [{"kind": "heal"}], "target_kind": "undead",
            "requires_hostile_target": False,
        },
        "hostile_probe": {
            "actions": [{"kind": "heal"}], "target_kind": "hostile",
            "requires_hostile_target": False,
        },
    }
    for capability_id in hostile_by_target:
        decision = _decide(
            {
                "type": "class_capability",
                "actor_id": "player:u1",
                "capability_id": capability_id,
            },
            capabilities=hostile_by_target,
        )
        assert decision.kind == HOSTILE, capability_id
    position = _decide(
        {
            "type": "class_capability",
            "actor_id": "player:u1",
            "capability_id": "natures_sanctuary",
        },
        capabilities={
            "natures_sanctuary": {
                "actions": [{"kind": "heal"}], "target_kind": "position",
                "requires_hostile_target": False,
            },
        },
    )
    assert position.kind == UNSUPPORTED


def test_capability_requires_hostile_target_is_refused_before_kinds() -> None:
    decision = _decide(
        {"type": "class_capability", "actor_id": "player:u1", "capability_id": "probe"},
        capabilities={"probe": {
            "actions": [{"kind": "heal"}], "target_kind": "none",
            "requires_hostile_target": True,
        }},
    )
    assert decision.kind == HOSTILE
    assert decision.reason == "capability_requires_hostile_target"


def test_capability_with_mixed_hostile_kind_is_hostile() -> None:
    decision = _decide(
        {"type": "class_capability", "actor_id": "player:u1", "capability_id": "probe"},
        capabilities={"probe": {
            "actions": [{"kind": "heal"}, {"kind": "unarmed_strike"}],
            "target_kind": "none", "requires_hostile_target": False,
        }},
    )
    assert decision.kind == HOSTILE


def test_capability_target_domain_and_malformed_declarations() -> None:
    capabilities = {"probe": {
        "actions": [{"kind": "heal"}], "target_kind": "creature",
        "requires_hostile_target": False,
    }}
    for capability_id, target, expected in (
        ("probe", "player:u1", FIELD),
        ("probe", "companion:wolf1", FIELD),
        ("probe", "enemy:goblin", HOSTILE),
        ("probe", "goblin", HOSTILE),
        ("probe", "player:", UNSUPPORTED),
        ("missing", "player:u1", UNSUPPORTED),
    ):
        decision = _decide(
            {
                "type": "class_capability",
                "actor_id": "player:u1",
                "capability_id": capability_id,
                "target_id": target,
            },
            capabilities=capabilities,
        )
        assert decision.kind == expected, (capability_id, target)
    for bad in (
        {"actions": [], "target_kind": "none"},
        {"actions": "heal", "target_kind": "none"},
        {"actions": [{"kind": ""}], "target_kind": "none"},
        {"actions": [{"kind": "future_kind"}], "target_kind": "none"},
    ):
        decision = _decide(
            {
                "type": "class_capability",
                "actor_id": "player:u1",
                "capability_id": "probe",
            },
            capabilities={"probe": bad},
        )
        assert decision.kind == UNSUPPORTED


# ----------------------------------------------------------------- item use


def test_activate_item_is_field_with_a_friendly_target() -> None:
    for target in (None, "player:u1", "companion:wolf1"):
        intent: dict[str, Any] = {
            "type": "activate_item",
            "actor_id": "player:u1",
            "item_ref": "item:potion_of_healing",
        }
        if target is not None:
            intent["target_id"] = target
        assert _decide(intent).kind == FIELD
    assert _decide({**intent, "target_id": "enemy:goblin"}).kind == HOSTILE
    assert _decide({**intent, "item_ref": ""}).kind == UNSUPPORTED
