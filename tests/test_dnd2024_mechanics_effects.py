"""dnd2024 mechanics effect matrix and op validators (L3b, ABI §7)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics import (
    MechanicsRuntimeError,
    validate_effect_batch,
)
from src.rulesets.dnd2024.mechanics_effects import (
    DND2024_EFFECT_MATRIX,
    DND2024_RUNTIME_ID,
    ENABLED_EFFECT_OPS,
)

DEFAULT_SOURCE = "module:example.pack"


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


def _resolver(ref) -> bool:
    return ref.kind == "npc" and ref.id in {"goblin", "ally"}


def _validate(effects, *, matrix=DND2024_EFFECT_MATRIX, resolver=_resolver):
    return validate_effect_batch(
        effects,
        matrix=matrix,
        target_resolver=resolver,
        default_source=DEFAULT_SOURCE,
    )


def test_dnd2024_matrix_enables_the_seven_neutral_ops() -> None:
    assert DND2024_RUNTIME_ID == "core:dnd2024"
    assert DND2024_EFFECT_MATRIX.runtime_id == "core:dnd2024"
    assert ENABLED_EFFECT_OPS == frozenset({
        "apply_condition", "remove_condition", "deal_damage", "heal",
        "add_resource", "consume_resource", "restore_resource",
    })
    assert DND2024_EFFECT_MATRIX.enabled_ops == tuple(sorted(ENABLED_EFFECT_OPS))
    for bound_op in ("force_save", "make_attack", "set_concentration", "grant_action", "grant_reaction"):
        assert not DND2024_EFFECT_MATRIX.supports(bound_op)


def test_dnd2024_validators_normalise_each_enabled_op() -> None:
    validated = _validate([
        {"op": "deal_damage", "target": "npc:goblin", "amount": 5, "damage_type": "fire"},
        {"op": "heal", "target": "npc:ally", "amount": 3},
        {"op": "apply_condition", "target": "npc:goblin", "condition": "prone", "duration_rounds": 2},
        {"op": "remove_condition", "target": "npc:goblin", "condition": "prone"},
        {"op": "add_resource", "target": "npc:ally", "resource": "focus", "amount": 1},
        {"op": "consume_resource", "target": "npc:ally", "resource": "focus", "amount": 1},
        {"op": "restore_resource", "target": "npc:ally", "resource": "focus", "amount": 1},
    ])
    assert [item["op"] for item in validated] == [
        "deal_damage", "heal", "apply_condition", "remove_condition",
        "add_resource", "consume_resource", "restore_resource",
    ]
    assert validated[0]["amount"] == 5
    assert validated[0]["damage_type"] == "fire"
    assert validated[2]["condition"] == "prone"
    assert validated[2]["duration_rounds"] == 2
    assert validated[3] == {
        "condition": "prone",
        "op": "remove_condition",
        "target": {"id": "goblin", "kind": "npc", "source": DEFAULT_SOURCE},
    }
    assert validated[4]["resource"] == "focus"
    assert validated[4]["amount"] == 1


def test_struct_target_keeps_explicit_source() -> None:
    target = {"source": "core:dnd2024", "kind": "npc", "id": "goblin"}
    validated = _validate([{"op": "heal", "target": target, "amount": 2}])
    assert validated[0]["target"] == {"id": "goblin", "kind": "npc", "source": "core:dnd2024"}


@pytest.mark.parametrize(
    "effect",
    [
        {"op": "deal_damage", "target": "npc:goblin"},
        {"op": "deal_damage", "target": "npc:goblin", "amount": 0},
        {"op": "deal_damage", "target": "npc:goblin", "amount": -1},
        {"op": "deal_damage", "target": "npc:goblin", "amount": 1_000_001},
        {"op": "deal_damage", "target": "npc:goblin", "amount": True},
        {"op": "deal_damage", "target": "npc:goblin", "amount": "3"},
        {"op": "deal_damage", "target": "npc:goblin", "amount": 3, "damage_type": "Fire!"},
        {"op": "deal_damage", "target": "npc:goblin", "amount": 3, "extra": 1},
        {"op": "heal", "target": "npc:goblin"},
        {"op": "heal", "target": "npc:goblin", "amount": 0},
        {"op": "apply_condition", "target": "npc:goblin"},
        {"op": "apply_condition", "target": "npc:goblin", "condition": "Prone"},
        {"op": "apply_condition", "target": "npc:goblin", "condition": "prone", "duration_rounds": 0},
        {"op": "apply_condition", "target": "npc:goblin", "condition": "prone", "duration_rounds": 1001},
        {"op": "remove_condition", "target": "npc:goblin"},
        {"op": "remove_condition", "target": "npc:goblin", "condition": ""},
        {"op": "add_resource", "target": "npc:goblin", "resource": "focus"},
        {"op": "add_resource", "target": "npc:goblin", "amount": 1},
        {"op": "restore_resource", "target": "npc:goblin", "resource": "focus", "amount": 0},
        {"op": "consume_resource", "target": "npc:goblin", "resource": "Focus", "amount": 1},
        {"op": "deal_damage", "amount": 3},
    ],
)
def test_invalid_effect_params_reject_the_batch(effect: dict) -> None:
    assert _error_code(_validate, [effect]) == "mechanics_effect_rejected"
