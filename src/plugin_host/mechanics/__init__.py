"""Sandboxed mechanics host ABI v1 (L3a runtime kernel).

Public facade: importing this package never imports the optional
``wasmtime`` dependency.  Execution helpers live in :mod:`.runtime`.
"""

from __future__ import annotations

from .diagnostics import (
    MECHANICS_RUNTIME_DIAGNOSTICS,
    MECHANICS_RUNTIME_DIAGNOSTIC_CODES,
    MechanicsRuntimeError,
)
from .limits import (
    API_VERSION,
    DEFAULT_FUEL_PER_CALL,
    DEFAULT_TIMEOUT_MS,
    MAX_ACTIONS,
    MAX_EFFECTS,
    MAX_INPUT_BYTES,
    MAX_INSTANCES,
    MAX_MEMORIES,
    MAX_MODULE_BYTES,
    MAX_OUTPUT_BYTES,
    MAX_RNG_CALLS_PER_EXEC,
    MAX_SAFE_INTEGER,
    MAX_STATE_WRITES,
    MAX_TABLES,
    MAX_TABLE_ELEMENTS,
    MAX_WASM_STACK_BYTES,
    MEMORY_LIMIT_BYTES,
    MechanicsCallLimits,
    clamp_call_limits,
)
from .payload import (
    canonical_json,
    decode_canonical_json,
    validate_request,
    validate_response,
)
from .rng import RngLedger, default_rng_value
from .runtime import MechanicsCallResult, execute_guest, verify_guest_digest, wasmtime_available

__all__ = [
    "API_VERSION",
    "DEFAULT_FUEL_PER_CALL",
    "DEFAULT_TIMEOUT_MS",
    "MECHANICS_RUNTIME_DIAGNOSTICS",
    "MECHANICS_RUNTIME_DIAGNOSTIC_CODES",
    "MAX_ACTIONS",
    "MAX_EFFECTS",
    "MAX_INPUT_BYTES",
    "MAX_INSTANCES",
    "MAX_MEMORIES",
    "MAX_MODULE_BYTES",
    "MAX_OUTPUT_BYTES",
    "MAX_RNG_CALLS_PER_EXEC",
    "MAX_SAFE_INTEGER",
    "MAX_STATE_WRITES",
    "MAX_TABLES",
    "MAX_TABLE_ELEMENTS",
    "MAX_WASM_STACK_BYTES",
    "MEMORY_LIMIT_BYTES",
    "MechanicsCallLimits",
    "MechanicsCallResult",
    "MechanicsRuntimeError",
    "RngLedger",
    "canonical_json",
    "clamp_call_limits",
    "decode_canonical_json",
    "default_rng_value",
    "execute_guest",
    "validate_request",
    "validate_response",
    "verify_guest_digest",
    "wasmtime_available",
]
