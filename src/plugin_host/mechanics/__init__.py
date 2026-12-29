"""Sandboxed mechanics host ABI v1 (runtime kernel + state/transaction layer).

Public facade: importing this package never imports the optional
``wasmtime`` dependency.  Execution helpers live in :mod:`.runtime`; state,
effects, budgets, idempotency and the staged action runner live in
:mod:`.state`, :mod:`.effects`, :mod:`.budget`, :mod:`.idempotency` and
:mod:`.transaction`.
"""

from __future__ import annotations

from .budget import (
    BudgetUsage,
    MechanicsBudgetLimits,
    check_action_usage,
    check_round_usage,
    elapsed_to_ms,
)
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
from .effects import EffectMatrix, check_effect_fields, validate_effect_batch
from .idempotency import ActionRecord, action_request_digest
from .payload import (
    canonical_json,
    decode_canonical_json,
    validate_request,
    validate_response,
)
from .rng import RngLedger, default_rng_value
from .runtime import MechanicsCallResult, execute_guest, verify_guest_digest, wasmtime_available
from .snapshot import build_canonical_state
from .state import (
    PackState,
    apply_state_updates,
    load_pack_state,
    pack_state_digest,
    parse_state_scope,
    write_pack_state,
)
from .transaction import (
    MechanicsActionContext,
    MechanicsActionOutcome,
    MechanicsContribution,
    run_mechanics_action,
)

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
    "ActionRecord",
    "BudgetUsage",
    "EffectMatrix",
    "MechanicsActionContext",
    "MechanicsActionOutcome",
    "MechanicsBudgetLimits",
    "MechanicsCallLimits",
    "MechanicsCallResult",
    "MechanicsContribution",
    "MechanicsRuntimeError",
    "PackState",
    "RngLedger",
    "action_request_digest",
    "apply_state_updates",
    "build_canonical_state",
    "canonical_json",
    "check_action_usage",
    "check_effect_fields",
    "check_round_usage",
    "clamp_call_limits",
    "decode_canonical_json",
    "default_rng_value",
    "elapsed_to_ms",
    "execute_guest",
    "load_pack_state",
    "pack_state_digest",
    "parse_state_scope",
    "run_mechanics_action",
    "validate_effect_batch",
    "validate_request",
    "validate_response",
    "verify_guest_digest",
    "wasmtime_available",
    "write_pack_state",
]
