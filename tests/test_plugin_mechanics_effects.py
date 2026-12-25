"""Effect envelope batch validation tests and dnd2024 matrix (L3b, ABI §7)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsRuntimeError,
    check_effect_fields,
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


def test_none_effects_is_an_empty_batch() -> None:
    assert _validate(None) == ()


def test_valid_effect_is_normalised_with_structured_target() -> None:
    validated = _validate([{"op": "deal_damage", "target": "npc:goblin", "amount": 3}])
    assert validated == (
        {
            "amount": 3,
            "op": "deal_damage",
            "target": {"id": "goblin", "kind": "npc", "source": DEFAULT_SOURCE},
        },
    )


def test_structured_target_keeps_explicit_source() -> None:
    target = {"source": "core:dnd2024", "kind": "npc", "id": "goblin"}
    validated = _validate([{"op": "heal", "target": target, "amount": 2}])
    assert validated[0]["target"] == {"id": "goblin", "kind": "npc", "source": "core:dnd2024"}
    assert validated[0]["op"] == "heal"
    assert validated[0]["amount"] == 2


def test_multiple_effects_preserve_order_and_fields() -> None:
    validated = _validate([
        {"op": "apply_condition", "target": "npc:goblin", "condition": "prone", "duration_rounds": 2},
        {"op": "consume_resource", "target": "npc:ally", "resource": "focus", "amount": 1},
    ])
    assert [item["op"] for item in validated] == ["apply_condition", "consume_resource"]
    assert validated[0]["condition"] == "prone"
    assert validated[0]["duration_rounds"] == 2
    assert validated[1]["resource"] == "focus"


@pytest.mark.parametrize("op", ["make_attack", "force_save", "grant_action", "unknown_op", "boom"])
def test_unsupported_or_unknown_ops_are_rejected_with_unsupported(op: str) -> None:
    assert _error_code(
        _validate, [{"op": op, "target": "npc:goblin"}],
    ) == "mechanics_effect_unsupported"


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


@pytest.mark.parametrize(
    "target",
    ["goblin", "npc:", "player:hero-1", "", None, 1, {"kind": "npc"}, {"kind": "npc", "id": "goblin", "digest": 1}],
)
def test_invalid_targets_are_rejected(target: object) -> None:
    assert _error_code(
        _validate, [{"op": "deal_damage", "target": target, "amount": 3}],
    ) == "mechanics_effect_rejected"


def test_resolver_rejection_means_unknown_or_not_visible() -> None:
    assert _error_code(
        _validate, [{"op": "deal_damage", "target": "npc:stranger", "amount": 3}],
    ) == "mechanics_effect_rejected"
    with pytest.raises(MechanicsRuntimeError) as caught:
        _validate(
            [{"op": "deal_damage", "target": "npc:goblin", "amount": 3}],
            resolver=lambda ref: (_ for _ in ()).throw(RuntimeError("boom")),
        )
    assert caught.value.code == "mechanics_effect_rejected"


def test_whole_batch_rejected_when_one_effect_is_invalid() -> None:
    effects = [
        {"op": "deal_damage", "target": "npc:goblin", "amount": 3},
        {"op": "heal", "target": "npc:ally", "amount": 0},
    ]
    assert _error_code(_validate, effects) == "mechanics_effect_rejected"


def test_batch_shape_and_size_limits() -> None:
    assert _error_code(_validate, "x") == "mechanics_effect_rejected"
    assert _error_code(_validate, ["x"]) == "mechanics_effect_rejected"
    assert _error_code(_validate, [{"target": "npc:goblin"}]) == "mechanics_effect_rejected"
    too_many = [
        {"op": "deal_damage", "target": "npc:goblin", "amount": 1} for _ in range(65)
    ]
    assert _error_code(_validate, too_many) == "mechanics_effect_rejected"
    exactly_64 = [
        {"op": "deal_damage", "target": "npc:goblin", "amount": 1} for _ in range(64)
    ]
    assert len(_validate(exactly_64)) == 64


def test_validator_contract_is_enforced() -> None:
    def returns_reserved(effect):
        return {"op": "x"}

    def returns_non_mapping(effect):
        return None

    bad_matrix = EffectMatrix(
        runtime_id="core:test",
        validators={"deal_damage": returns_reserved},
    )
    assert _error_code(
        _validate,
        [{"op": "deal_damage", "target": "npc:goblin", "amount": 1}],
        matrix=bad_matrix,
    ) == "mechanics_effect_rejected"
    bad_matrix2 = EffectMatrix(
        runtime_id="core:test",
        validators={"deal_damage": returns_non_mapping},
    )
    assert _error_code(
        _validate,
        [{"op": "deal_damage", "target": "npc:goblin", "amount": 1}],
        matrix=bad_matrix2,
    ) == "mechanics_effect_rejected"


def test_custom_matrix_can_enable_a_subset() -> None:
    def validate_heal(effect):
        check_effect_fields(effect, required=frozenset({"amount"}))
        return {"amount": effect["amount"]}

    custom = EffectMatrix(runtime_id="core:test", validators={"heal": validate_heal})
    assert _validate([{"op": "heal", "target": "npc:ally", "amount": 2}], matrix=custom)
    assert _error_code(
        _validate, [{"op": "deal_damage", "target": "npc:goblin", "amount": 2}], matrix=custom,
    ) == "mechanics_effect_unsupported"


def test_check_effect_fields_closed_set() -> None:
    effect = {"op": "x", "target": "npc:goblin", "a": 1}
    check_effect_fields(effect, required=frozenset({"a"}))
    check_effect_fields(effect, required=frozenset(), optional=frozenset({"a"}))
    with pytest.raises(ValueError, match="missing"):
        check_effect_fields({"op": "x", "target": "npc:goblin"}, required=frozenset({"b"}))
    with pytest.raises(ValueError, match="unknown"):
        check_effect_fields(effect, required=frozenset(), optional=frozenset({"b"}))
