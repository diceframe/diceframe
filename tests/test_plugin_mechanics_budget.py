"""Aggregate budget accounting tests (L3b, ABI §10, D7)."""

from __future__ import annotations

import pytest

from src.plugin_host.mechanics import (
    BudgetUsage,
    MechanicsRuntimeError,
)
from src.plugin_host.mechanics.budget import (
    ACTION_MAX_ELAPSED_MS,
    ACTION_MAX_FUEL,
    ACTION_MAX_HOOK_CALLS,
    ROUND_MAX_ELAPSED_MS,
    ROUND_MAX_FUEL,
    ROUND_MAX_HOOK_CALLS,
    MechanicsBudgetLimits,
    check_action_usage,
    check_round_usage,
    elapsed_to_ms,
    read_action_usage,
    read_round_usage,
    usage_from_mapping,
    usage_to_mapping,
    write_action_usage,
    write_round_usage,
)


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


def test_default_limits_are_ordered_and_positive() -> None:
    limits = MechanicsBudgetLimits()
    assert limits.action_max_calls == ACTION_MAX_HOOK_CALLS > 0
    assert limits.action_max_fuel == ACTION_MAX_FUEL > 0
    assert limits.action_max_elapsed_ms == ACTION_MAX_ELAPSED_MS > 0
    assert limits.round_max_calls == ROUND_MAX_HOOK_CALLS > limits.action_max_calls
    assert limits.round_max_fuel == ROUND_MAX_FUEL > limits.action_max_fuel
    assert limits.round_max_elapsed_ms == ROUND_MAX_ELAPSED_MS > limits.action_max_elapsed_ms


@pytest.mark.parametrize(
    "value,expected",
    [(0.0, 0), (-1.0, 0), (0.1, 1), (1.0, 1), (1.2, 2), (float("nan"), 0), (float("inf"), 0), ("2.1", 3), ("bad", 0)],
)
def test_elapsed_to_ms_rounds_up_safely(value: object, expected: int) -> None:
    assert elapsed_to_ms(value) == expected


def test_budget_usage_roundtrip_and_plus() -> None:
    usage = BudgetUsage(calls=2, fuel=100, elapsed_ms=5)
    assert usage.plus(fuel=50, elapsed_ms=3) == BudgetUsage(3, 150, 8)
    assert usage.plus(fuel=-5, elapsed_ms=-1) == BudgetUsage(3, 100, 5)
    assert usage_to_mapping(usage) == {"calls": 2, "fuel": 100, "elapsed_ms": 5}
    assert usage_from_mapping(usage_to_mapping(usage)) == usage
    assert usage_from_mapping(None) == BudgetUsage()


@pytest.mark.parametrize(
    "raw",
    [
        [],
        {"calls": -1},
        {"calls": True},
        {"fuel": "10"},
        {"elapsed_ms": 1.5},
        {"calls": None},
    ],
)
def test_usage_from_mapping_rejects_corrupt_values(raw: object) -> None:
    assert _error_code(usage_from_mapping, raw) == "mechanics_payload_invalid"


def test_action_ceiling_boundaries() -> None:
    limits = MechanicsBudgetLimits(
        action_max_calls=2, action_max_fuel=100, action_max_elapsed_ms=10,
    )
    check_action_usage(BudgetUsage(2, 100, 10), limits)
    assert _error_code(check_action_usage, BudgetUsage(3, 0, 0), limits) == "mechanics_fuel_exhausted"
    assert _error_code(check_action_usage, BudgetUsage(0, 101, 0), limits) == "mechanics_fuel_exhausted"
    assert _error_code(check_action_usage, BudgetUsage(0, 0, 11), limits) == "mechanics_timeout"


def test_round_ceiling_boundaries() -> None:
    limits = MechanicsBudgetLimits(
        round_max_calls=2, round_max_fuel=100, round_max_elapsed_ms=10,
    )
    check_round_usage(BudgetUsage(2, 100, 10), limits)
    assert _error_code(check_round_usage, BudgetUsage(3, 0, 0), limits) == "mechanics_fuel_exhausted"
    assert _error_code(check_round_usage, BudgetUsage(0, 101, 0), limits) == "mechanics_fuel_exhausted"
    assert _error_code(check_round_usage, BudgetUsage(0, 0, 11), limits) == "mechanics_timeout"


def test_action_usage_is_stored_per_action_id() -> None:
    slot: dict = {}
    assert read_action_usage(slot, "act-1") == BudgetUsage()
    write_action_usage(slot, "act-1", BudgetUsage(1, 50, 2))
    write_action_usage(slot, "act-2", BudgetUsage(2, 60, 3))
    assert read_action_usage(slot, "act-1") == BudgetUsage(1, 50, 2)
    assert read_action_usage(slot, "act-2") == BudgetUsage(2, 60, 3)
    assert read_action_usage(slot, "missing") == BudgetUsage()
    assert read_action_usage(slot, "") == BudgetUsage()
    write_action_usage(slot, "", BudgetUsage(9, 9, 9))
    assert slot["budget"]["actions"].get("") is None


def test_round_usage_resets_when_round_changes() -> None:
    slot: dict = {}
    assert read_round_usage(slot, 1) == BudgetUsage()
    write_round_usage(slot, 1, BudgetUsage(3, 90, 4))
    assert read_round_usage(slot, 1) == BudgetUsage(3, 90, 4)
    assert read_round_usage(slot, 2) == BudgetUsage()
    write_round_usage(slot, 2, BudgetUsage(1, 10, 1))
    assert read_round_usage(slot, 2) == BudgetUsage(1, 10, 1)
    assert slot["budget"]["round"] == {"round": 2, "usage": {"calls": 1, "fuel": 10, "elapsed_ms": 1}}


def test_corrupt_budget_slot_fails_closed() -> None:
    assert _error_code(read_action_usage, {"budget": []}, "act-1") == "mechanics_payload_invalid"
    assert _error_code(read_action_usage, {"budget": {"actions": []}}, "act-1") == (
        "mechanics_payload_invalid"
    )
    assert _error_code(read_round_usage, {"budget": {"round": {"round": 1, "usage": []}}}, 1) == (
        "mechanics_payload_invalid"
    )
    assert _error_code(read_round_usage, {"budget": {"round": []}}, 1) == (
        "mechanics_payload_invalid"
    )
    assert _error_code(read_round_usage, {"budget": {"round": {"round": True, "usage": {}}}}, 1) == (
        "mechanics_payload_invalid"
    )
    assert _error_code(write_round_usage, {"budget": {"round": []}}, 1, BudgetUsage()) == (
        "mechanics_payload_invalid"
    )
    assert _error_code(
        write_round_usage, {"budget": {"round": {"round": True, "usage": {}}}}, 1, BudgetUsage(),
    ) == "mechanics_payload_invalid"
    slot: dict = {"budget": []}
    assert _error_code(write_action_usage, slot, "act-1", BudgetUsage()) == (
        "mechanics_payload_invalid"
    )
