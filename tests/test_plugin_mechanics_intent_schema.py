"""Restricted action parameter schema and hook response closure tests (L3c)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics import MechanicsRuntimeError
from src.plugin_host.mechanics.intent_schema import (
    validate_intent_params,
    validate_intent_schema,
)
from src.plugin_host.mechanics.payload import validate_hook_response_fields

STRIKE_SCHEMA = {
    "type": "object",
    "properties": {
        "bonus": {"type": "integer", "minimum": 0, "maximum": 5},
        "tag": {"type": "string", "minLength": 1, "maxLength": 8},
        "mode": {"enum": ["melee", "ranged", "1"]},
        "flags": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 1,
            "maxItems": 3,
        },
    },
    "required": ["bonus"],
    "additionalProperties": False,
}


def test_valid_schema_passes_and_params_validate() -> None:
    validate_intent_schema(STRIKE_SCHEMA)
    validate_intent_params(
        STRIKE_SCHEMA,
        {"bonus": 3, "tag": "x", "mode": "melee", "flags": ["a", "b"]},
    )


@pytest.mark.parametrize(
    "schema",
    [
        "object",
        {"type": "number"},
        {"$ref": "#/defs/x"},
        {"type": "object", "patternProperties": {}},
        {"type": "object", "additionalProperties": {}},
        {"type": "string", "pattern": ".*"},
        {"type": "integer", "minimum": 5, "maximum": 1},
        {"type": "integer", "minimum": True},
        {"type": "array", "items": {"type": "string"}, "minItems": 3, "maxItems": 2},
        {"enum": []},
        {"enum": [1.5]},
        {"type": "object", "properties": []},
        {"type": "object", "required": "x"},
        {"properties": {"a": {"type": "string"}}, "type": "array"},
        {"type": "integer", "minItems": 1},
    ],
)
def test_invalid_schemas_are_rejected(schema) -> None:
    with pytest.raises(ValueError):
        validate_intent_schema(schema)


def test_deep_schema_is_rejected() -> None:
    schema: dict = {"type": "string"}
    for _ in range(12):
        schema = {"type": "object", "properties": {"next": schema}}
    with pytest.raises(ValueError):
        validate_intent_schema(schema)


@pytest.mark.parametrize(
    ("params", "fragment"),
    [
        ({}, "missing required field bonus"),
        ({"bonus": "3"}, "wrong type"),
        ({"bonus": True}, "wrong type"),
        ({"bonus": 9}, "above maximum"),
        ({"bonus": 1, "extra": 1}, "unknown fields"),
        ({"bonus": 1, "tag": ""}, "shorter than minLength"),
        ({"bonus": 1, "tag": "123456789"}, "longer than maxLength"),
        ({"bonus": 1, "mode": "polearm"}, "not one of the allowed values"),
        ({"bonus": 1, "mode": 1}, "not one of the allowed values"),
        ({"bonus": 1, "flags": []}, "too few items"),
        ({"bonus": 1, "flags": ["a", "b", "c", "d"]}, "too many items"),
        ({"bonus": 1, "flags": [1]}, "wrong type"),
        ([1], "wrong type"),
    ],
)
def test_params_mismatch_fails_closed(params, fragment: str) -> None:
    with pytest.raises(MechanicsRuntimeError) as caught:
        validate_intent_params(STRIKE_SCHEMA, params)
    assert caught.value.code == "mechanics_payload_invalid"
    assert fragment in caught.value.detail


def test_float_params_are_rejected_with_the_float_code() -> None:
    schema = {"type": "object", "properties": {"bonus": {"type": "integer"}}}
    with pytest.raises(MechanicsRuntimeError) as caught:
        validate_intent_params(schema, {"bonus": 1.5})
    assert caught.value.code == "mechanics_payload_float_forbidden"


def test_enum_distinguishes_bool_from_int() -> None:
    schema = {"enum": [1, 0]}
    validate_intent_params(schema, 1)
    with pytest.raises(MechanicsRuntimeError):
        validate_intent_params(schema, True)


# ----------------------------------------------------- hook response closure


def test_derive_hook_only_accepts_derived_and_view() -> None:
    validate_hook_response_fields("derive", {"ok": True, "derived": {"a": 1}})
    validate_hook_response_fields("derive", {"ok": True, "view": {"t": "x"}})
    for extra in ({"effects": []}, {"state": []}, {"actions": []}, {"derived": {}, "effects": []}):
        with pytest.raises(MechanicsRuntimeError) as caught:
            validate_hook_response_fields("derive", {"ok": True, **extra})
        assert caught.value.code == "mechanics_payload_invalid"


def test_available_actions_hook_only_accepts_actions_and_view() -> None:
    validate_hook_response_fields("available_actions", {"ok": True, "actions": []})
    with pytest.raises(MechanicsRuntimeError) as caught:
        validate_hook_response_fields(
            "available_actions", {"ok": True, "actions": [], "state": []},
        )
    assert caught.value.code == "mechanics_payload_invalid"


def test_write_hooks_accept_effects_state_view_only() -> None:
    for hook in ("resolve", "on_event"):
        validate_hook_response_fields(hook, {"ok": True, "effects": [], "state": [], "view": {}})
        with pytest.raises(MechanicsRuntimeError) as caught:
            validate_hook_response_fields(hook, {"ok": True, "derived": {"a": 1}})
        assert caught.value.code == "mechanics_payload_invalid"


def test_error_envelopes_bypass_field_closure() -> None:
    validate_hook_response_fields(
        "derive", {"ok": False, "error": {"code": "cannot_do"}},
    )


def test_unknown_hook_is_rejected() -> None:
    with pytest.raises(MechanicsRuntimeError) as caught:
        validate_hook_response_fields("nope", {"ok": True})
    assert caught.value.code == "mechanics_unknown_hook"


def test_integer_bounds_accept_negative_values() -> None:
    schema = {
        "type": "object",
        "properties": {"modifier": {"type": "integer", "minimum": -5, "maximum": 10}},
    }
    validate_intent_schema(schema)
    validate_intent_params(schema, {"modifier": -5})
    validate_intent_params(schema, {"modifier": -1})
    with pytest.raises(MechanicsRuntimeError) as caught:
        validate_intent_params(schema, {"modifier": -6})
    assert "below minimum" in caught.value.detail
    with pytest.raises(MechanicsRuntimeError) as caught:
        validate_intent_params(schema, {"modifier": 11})
    assert "above maximum" in caught.value.detail


@pytest.mark.parametrize(
    "schema",
    [
        {"type": "integer", "minimum": -(2**31) - 1},
        {"type": "integer", "maximum": 2**31},
        {"type": "integer", "minimum": 1.5},
        {"type": "string", "minimum": -1},
    ],
)
def test_integer_bounds_out_of_range_or_wrong_type_are_rejected(schema) -> None:
    with pytest.raises(ValueError):
        validate_intent_schema(schema)
