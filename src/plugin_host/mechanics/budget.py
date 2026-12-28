"""Aggregate mechanics budgets per ``action_id`` and per round (ABI v1 §10).

Per-call budgets (fuel / timeout) are enforced by the executor.  This module
adds the aggregate ceilings ADR-0019 asks for: a single action cannot fan out
into unbounded hook calls, and one round cannot accumulate unbounded total
fuel or wall time across contributions.  Defaults were backfilled from the
scene benchmark (``scripts/bench_mechanics_scene.py`` over the synthetic
``mechanics-demo`` pack, 3 rounds x 4 players):

* per call: at most ~90k fuel; a typical call is ~5 ms, with a cold-start
  outlier of ~43 ms in the measured run;
* one 4-player combat round (8 budgeted calls: 4 x available_actions +
  4 x resolve, plus on_event side calls): 618,500 fuel and 24 ms in total;
* the single-turn scene (4 calls): 219,710 fuel and 16 ms in total.

``ACTION_MAX_FUEL`` stays at one default per-call allowance so a single call
using its full manifest budget is not rejected by the aggregate.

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
from .state import ROUND_BUDGET_KEY

ACTION_MAX_HOOK_CALLS = 8
ACTION_MAX_FUEL = 10_000_000
ACTION_MAX_ELAPSED_MS = 500
ROUND_MAX_HOOK_CALLS = 64
ROUND_MAX_FUEL = 40_000_000
ROUND_MAX_ELAPSED_MS = 4000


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


def precheck_usage(
    action_usage: BudgetUsage,
    round_usage: BudgetUsage,
    limits: MechanicsBudgetLimits,
) -> tuple[int, int]:
    """Reject before running WASM when the next call would exceed a ceiling.

    Returns ``(remaining_fuel, remaining_ms)`` for the next call so callers
    can tighten the per-call limits to what is still left in both the
    per-action and cross-contribution round budgets.
    """

    # The next call adds one call; exceeding now means it must not start.
    check_action_usage(action_usage.plus(), limits)
    check_round_usage(round_usage.plus(), limits)
    remaining_fuel = min(
        limits.action_max_fuel - action_usage.fuel,
        limits.round_max_fuel - round_usage.fuel,
    )
    remaining_ms = min(
        limits.action_max_elapsed_ms - action_usage.elapsed_ms,
        limits.round_max_elapsed_ms - round_usage.elapsed_ms,
    )
    if remaining_fuel <= 0:
        raise MechanicsRuntimeError("mechanics_fuel_exhausted", "aggregate budget exceeded")
    if remaining_ms <= 0:
        raise MechanicsRuntimeError("mechanics_timeout", "aggregate wall-clock budget exceeded")
    return remaining_fuel, remaining_ms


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


def read_round_usage(
    container: Mapping[str, Any] | None, round_number: int,
) -> BudgetUsage:
    """Read the cross-contribution round usage stored at the root slot."""

    if container is None:
        return BudgetUsage()
    raw = container.get(ROUND_BUDGET_KEY)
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


def write_round_usage(
    container: dict[str, Any], round_number: int, usage: BudgetUsage,
) -> None:
    """Persist the cross-contribution round usage at the root slot."""

    existing = container.get(ROUND_BUDGET_KEY)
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
    container[ROUND_BUDGET_KEY] = {
        "round": int(round_number),
        "usage": usage_to_mapping(usage),
    }


def read_instance_round_usage(instance: Any, round_number: int) -> BudgetUsage:
    """Read round usage from ``modules["mechanics"]`` (missing slot = empty)."""

    modules = getattr(instance, "modules", None)
    root = modules.get("mechanics") if isinstance(modules, dict) else None
    if not isinstance(root, Mapping):
        return BudgetUsage()
    return read_round_usage(root, round_number)


def charge_failed_usage(
    instance: Any, round_number: int, *, fuel: int, elapsed_ms: int,
) -> None:
    """Record the consumed budget of a failed call on the live instance.

    A failed call rolls back its staged transaction, so a pack that burns
    fuel and then returns an invalid effect would otherwise never consume
    the cross-contribution round budget.  Only the host-side round counters
    are charged; no game state, action record or pack state is written.
    """

    from .state import mechanics_root

    root = mechanics_root(instance, create=True)
    assert root is not None
    usage = read_round_usage(root, round_number).plus(fuel=fuel, elapsed_ms=elapsed_ms)
    write_round_usage(root, round_number, usage)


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
    "charge_failed_usage",
    "check_round_usage",
    "elapsed_to_ms",
    "precheck_usage",
    "read_action_usage",
    "read_instance_round_usage",
    "read_round_usage",
    "usage_from_mapping",
    "usage_to_mapping",
    "write_action_usage",
    "write_round_usage",
]
