"""Effect envelope batch validation tests (L3b, ABI §7)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics import (
    EffectMatrix,
    MechanicsRuntimeError,
    check_effect_fields,
    validate_effect_batch,
)

DEFAULT_SOURCE = "module:example.pack"


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


def _resolver(ref) -> bool:
    return ref.kind == "npc" and ref.id in {"goblin", "ally"}


def _validate_amount(effect):
    check_effect_fields(effect, required=frozenset({"amount"}))
    amount = effect["amount"]
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 1:
        raise ValueError("amount must be a positive integer")
    return {"amount": amount}


TEST_MATRIX = EffectMatrix(
    runtime_id="core:test",
    validators={"deal_damage": _validate_amount, "heal": _validate_amount},
)


def _validate(effects, *, matrix=TEST_MATRIX, resolver=_resolver):
    return validate_effect_batch(
        effects,
        matrix=matrix,
        target_resolver=resolver,
        default_source=DEFAULT_SOURCE,
    )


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
    target = {"source": "core:test", "kind": "npc", "id": "goblin"}
    validated = _validate([{"op": "heal", "target": target, "amount": 2}])
    assert validated[0]["target"] == {"id": "goblin", "kind": "npc", "source": "core:test"}
    assert validated[0]["op"] == "heal"
    assert validated[0]["amount"] == 2


@pytest.mark.parametrize("op", ["make_attack", "force_save", "grant_action", "unknown_op", "boom"])
def test_unsupported_or_unknown_ops_are_rejected_with_unsupported(op: str) -> None:
    assert _error_code(
        _validate, [{"op": op, "target": "npc:goblin"}],
    ) == "mechanics_effect_unsupported"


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
