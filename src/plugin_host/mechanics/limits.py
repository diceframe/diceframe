"""Host ABI v1 constants and limit clamping for sandboxed mechanics.

Values mirror ``MECHANICS_ABI_V1_SPEC_2026-12-23.md`` and are the single code
source for payload sizes, memory caps and per-call budgets.  Manifest limit
bounds are reused from :mod:`src.plugin_host.mechanics_manifest` so the
structural validator (L1) and the executor cannot drift apart.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..mechanics_manifest import FUEL_MAX, FUEL_MIN, TIMEOUT_MAX, TIMEOUT_MIN

API_VERSION = 1

MAX_INPUT_BYTES = 256 * 1024
MAX_OUTPUT_BYTES = 1024 * 1024
MEMORY_LIMIT_BYTES = 16 * 1024 * 1024  # 256 WASM pages

DEFAULT_FUEL_PER_CALL = 10_000_000
DEFAULT_TIMEOUT_MS = 250

MAX_EFFECTS = 64
MAX_ACTIONS = 32
MAX_STATE_SCOPE_BYTES = 64 * 1024
MAX_STATE_TOTAL_BYTES = 256 * 1024
MAX_SAFE_INTEGER = (1 << 53) - 1
MAX_JSON_DEPTH = 64

RNG_STREAM_MIN = 1
RNG_STREAM_MAX = 16
RNG_SIDES_MIN = 2
RNG_SIDES_MAX = 1000


@dataclass(frozen=True, slots=True)
class MechanicsCallLimits:
    """Per-call budgets; manifests may only lower them."""

    fuel_per_call: int = DEFAULT_FUEL_PER_CALL
    timeout_ms: int = DEFAULT_TIMEOUT_MS


def clamp_call_limits(limits: MechanicsCallLimits | None = None) -> MechanicsCallLimits:
    """Clamp caller budgets into the ABI ranges (host always wins)."""

    source = limits or MechanicsCallLimits()
    fuel = int(source.fuel_per_call)
    timeout = int(source.timeout_ms)
    return MechanicsCallLimits(
        fuel_per_call=min(FUEL_MAX, max(FUEL_MIN, fuel)),
        timeout_ms=min(TIMEOUT_MAX, max(TIMEOUT_MIN, timeout)),
    )


__all__ = [
    "API_VERSION",
    "DEFAULT_FUEL_PER_CALL",
    "DEFAULT_TIMEOUT_MS",
    "MAX_ACTIONS",
    "MAX_EFFECTS",
    "MAX_INPUT_BYTES",
    "MAX_JSON_DEPTH",
    "MAX_OUTPUT_BYTES",
    "MAX_SAFE_INTEGER",
    "MAX_STATE_SCOPE_BYTES",
    "MAX_STATE_TOTAL_BYTES",
    "MEMORY_LIMIT_BYTES",
    "RNG_SIDES_MAX",
    "RNG_SIDES_MIN",
    "RNG_STREAM_MAX",
    "RNG_STREAM_MIN",
    "MechanicsCallLimits",
    "clamp_call_limits",
]
