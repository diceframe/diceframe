"""Aggregate mechanics budgets per ``action_id`` and per round (ABI v1 §10).

Per-call budgets (fuel / timeout) are enforced by the executor.  This module
adds the aggregate ceilings ADR-0019 asks for: a single action cannot fan out
into unbounded hook calls, and one round cannot accumulate unbounded total
fuel or wall time across contributions.  Defaults are provisional and are
tuned by the L3c scene benchmark.

D7: exceeding fuel or call ceilings maps to ``mechanics_fuel_exhausted``;
exceeding the wall-clock ceiling maps to ``mechanics_timeout`` (the 18-code
runtime vocabulary is closed).
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from .diagnostics import MechanicsRuntimeError

ACTION_MAX_HOOK_CALLS = 16
ACTION_MAX_FUEL = 50_000_000
ACTION_MAX_ELAPSED_MS = 1000
ROUND_MAX_HOOK_CALLS = 128
ROUND_MAX_FUEL = 400_000_000
ROUND_MAX_ELAPSED_MS = 8000


@dataclass(frozen=True, slots=True)
class MechanicsBudgetLimits:
    """Aggregate ceilings; callers may pass stricter values in tests or policy."""

    action_max_calls: int = ACTION_MAX_HOOK_CALLS
    action_max_fuel: int = ACTION_MAX_FUEL
    action_max_elapsed_ms: int = ACTION_MAX_ELAPSED_MS
    round_max_calls: int = ROUND_MAX_HOOK_CALLS
    round_max_fuel: int = ROUND_MAX_FUEL
    round_max_elapsed_ms: int = ROUND_MAX_ELAPSED_MS


@dataclass(frozen=True, slots=True)
class BudgetUsage:
    """Counters charged for one action or one round."""

    calls: int = 0
    fuel: int = 0
    elapsed_ms: int = 0

    def plus(self, *, fuel: int = 0, elapsed_ms: int = 0) -> "BudgetUsage":
        return BudgetUsage(
            calls=self.calls + 1,
            fuel=self.fuel + max(0, int(fuel)),
            elapsed_ms=self.elapsed_ms + max(0, int(elapsed_ms)),
        )


def elapsed_to_ms(elapsed: float) -> int:
    """Charge whole milliseconds (ceiling) so tiny calls still meter progress."""

    try:
        value = float(elapsed)
    except (TypeError, ValueError):
        return 0
    if value <= 0 or not math.isfinite(value):
        return 0
    return int(math.ceil(value))


def usage_to_mapping(usage: BudgetUsage) -> dict[str, int]:
    return {"calls": usage.calls, "fuel": usage.fuel, "elapsed_ms": usage.elapsed_ms}


def usage_from_mapping(raw: Any) -> BudgetUsage:
    if raw is None:
        return BudgetUsage()
    if not isinstance(raw, Mapping):
        raise MechanicsRuntimeError("mechanics_payload_invalid", "budget usage must be an object")
    values: dict[str, int] = {}
    for key in ("calls", "fuel", "elapsed_ms"):
        value = raw.get(key, 0)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise MechanicsRuntimeError(
                "mechanics_payload_invalid",
                f"budget usage field {key} is invalid",
            )
        values[key] = value
    return BudgetUsage(**values)


def _check_ceiling(
    usage: BudgetUsage,
    *,
    calls: int,
    fuel: int,
    elapsed_ms: int,
    scope: str,
) -> None:
    if usage.calls > calls or usage.fuel > fuel:
        raise MechanicsRuntimeError(
            "mechanics_fuel_exhausted",
            f"{scope} aggregate budget exceeded",
        )
    if usage.elapsed_ms > elapsed_ms:
        raise MechanicsRuntimeError(
            "mechanics_timeout",
            f"{scope} aggregate wall-clock budget exceeded",
        )


def check_action_usage(usage: BudgetUsage, limits: MechanicsBudgetLimits) -> None:
    _check_ceiling(
        usage,
        calls=limits.action_max_calls,
        fuel=limits.action_max_fuel,
        elapsed_ms=limits.action_max_elapsed_ms,
        scope="action",
    )


def check_round_usage(usage: BudgetUsage, limits: MechanicsBudgetLimits) -> None:
    _check_ceiling(
        usage,
        calls=limits.round_max_calls,
        fuel=limits.round_max_fuel,
        elapsed_ms=limits.round_max_elapsed_ms,
        scope="round",
    )


def _budget_bucket(slot: dict[str, Any], *, create: bool) -> dict[str, Any]:
    bucket = slot.get("budget")
    if bucket is None:
        if not create:
            return {}
        bucket = {}
        slot["budget"] = bucket
    if not isinstance(bucket, dict):
        raise MechanicsRuntimeError("mechanics_payload_invalid", "budget slot is not an object")
    return bucket


def _budget_view(slot: Mapping[str, Any]) -> Mapping[str, Any]:
    budget = slot.get("budget")
    if budget is None:
        return {}
    if not isinstance(budget, Mapping):
        raise MechanicsRuntimeError("mechanics_payload_invalid", "budget slot is not an object")
    return budget


def read_action_usage(slot: Mapping[str, Any], action_id: str) -> BudgetUsage:
    if not action_id:
        return BudgetUsage()
    actions = _budget_view(slot).get("actions")
    if actions is None:
        return BudgetUsage()
    if not isinstance(actions, Mapping):
        raise MechanicsRuntimeError(
            "mechanics_payload_invalid",
            "action budget slot is not an object",
        )
    return usage_from_mapping(actions.get(action_id))


def write_action_usage(slot: dict[str, Any], action_id: str, usage: BudgetUsage) -> None:
    if not action_id:
        return
    bucket = _budget_bucket(slot, create=True)
    actions = bucket.get("actions")
    if not isinstance(actions, dict):
        actions = {}
        bucket["actions"] = actions
    actions[action_id] = usage_to_mapping(usage)


def read_round_usage(slot: Mapping[str, Any], round_number: int) -> BudgetUsage:
    raw = _budget_view(slot).get("round")
    if raw is None:
        return BudgetUsage()
    if not isinstance(raw, Mapping):
        raise MechanicsRuntimeError(
            "mechanics_payload_invalid",
            "round budget slot is not an object",
        )
    stored_round = raw.get("round")
    if not isinstance(stored_round, int) or isinstance(stored_round, bool):
        raise MechanicsRuntimeError(
            "mechanics_payload_invalid",
            "round budget number is invalid",
        )
    if stored_round != int(round_number):
        return BudgetUsage()
    return usage_from_mapping(raw.get("usage"))


def write_round_usage(slot: dict[str, Any], round_number: int, usage: BudgetUsage) -> None:
    bucket = _budget_bucket(slot, create=True)
    existing = bucket.get("round")
    if existing is not None:
        if not isinstance(existing, Mapping):
            raise MechanicsRuntimeError(
                "mechanics_payload_invalid",
                "round budget slot is not an object",
            )
        stored_round = existing.get("round")
        if not isinstance(stored_round, int) or isinstance(stored_round, bool):
            raise MechanicsRuntimeError(
                "mechanics_payload_invalid",
                "round budget number is invalid",
            )
        usage_from_mapping(existing.get("usage"))
    bucket["round"] = {"round": int(round_number), "usage": usage_to_mapping(usage)}


__all__ = [
    "ACTION_MAX_ELAPSED_MS",
    "ACTION_MAX_FUEL",
    "ACTION_MAX_HOOK_CALLS",
    "ROUND_MAX_ELAPSED_MS",
    "ROUND_MAX_FUEL",
    "ROUND_MAX_HOOK_CALLS",
    "BudgetUsage",
    "MechanicsBudgetLimits",
    "check_action_usage",
    "check_round_usage",
    "elapsed_to_ms",
    "read_action_usage",
    "read_round_usage",
    "usage_from_mapping",
    "usage_to_mapping",
    "write_action_usage",
    "write_round_usage",
]
