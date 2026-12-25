"""Stable runtime diagnostic codes for the mechanics sandbox (ABI v1 §9).

These 18 codes are the *runtime* family (ADR-0019 §3.7).  They live in a
neutral owner independent of any ruleset's diagnostic table; the L1 module
validation blockers (``module_validation`` namespace) are a separate family
that shares code names with the same meaning and is never merged here.

The table is append-only; new codes are contract changes and require an ADR /
ABI update.  Tests guard that every ``MechanicsRuntimeError`` raised by the
executor names a registered code.
"""

from __future__ import annotations

MECHANICS_RUNTIME_DIAGNOSTICS: dict[str, str] = {
    "mechanics_unsupported_api_version": (
        "The request or contribution targets an API version this host does not execute."
    ),
    "mechanics_unknown_hook": (
        "The hook name is outside the closed v1 hook set or listed twice."
    ),
    "mechanics_unknown_capability": (
        "A declared capability is outside the closed {rng, state} set."
    ),
    "mechanics_entry_missing": (
        "The mechanics entry is missing, escapes the package or is not a .wasm file."
    ),
    "mechanics_digest_mismatch": (
        "The guest bytes do not match the manifest sha256 digest."
    ),
    "mechanics_host_unavailable": (
        "The optional wasmtime runtime is not installed on this host."
    ),
    "mechanics_import_forbidden": (
        "The guest imports a symbol outside the df.rng_i32 whitelist."
    ),
    "mechanics_payload_invalid": (
        "The request or response is not canonical JSON with a valid envelope."
    ),
    "mechanics_payload_too_large": (
        "The input, output or linear memory exceeds the ABI size limits."
    ),
    "mechanics_payload_float_forbidden": (
        "The payload contains a floating-point number or non-integer numeric literal."
    ),
    "mechanics_fuel_exhausted": "The guest exhausted its per-call fuel budget.",
    "mechanics_timeout": "The guest exceeded its per-call wall-clock budget.",
    "mechanics_guest_error": (
        "The guest trapped, failed to instantiate or returned an error envelope."
    ),
    "mechanics_rng_mismatch": (
        "Replay requested RNG parameters or a call count that differs from the receipt."
    ),
    "mechanics_effect_unsupported": (
        "An effect op is outside the owning runtime's enabled subset."
    ),
    "mechanics_effect_rejected": (
        "An effect failed op parameters, target ownership or invariant validation."
    ),
    "mechanics_state_too_large": (
        "Pack state exceeds the per-scope or per-pack-per-game byte budget."
    ),
    "mechanics_state_version_mismatch": (
        "Stored pack state schema version does not match the contribution manifest."
    ),
}

MECHANICS_RUNTIME_DIAGNOSTIC_CODES = tuple(MECHANICS_RUNTIME_DIAGNOSTICS)


class MechanicsRuntimeError(RuntimeError):
    """A mechanics runtime rejection carrying a stable diagnostic code."""

    def __init__(
        self,
        code: str,
        detail: str = "",
        *,
        guest_code: str = "",
        guest_message_key: str = "",
    ) -> None:
        self.code = str(code)
        self.detail = str(detail)
        self.guest_code = str(guest_code)
        self.guest_message_key = str(guest_message_key)
        text = self.code if not self.detail else f"{self.code}: {self.detail}"
        super().__init__(text)


__all__ = [
    "MECHANICS_RUNTIME_DIAGNOSTICS",
    "MECHANICS_RUNTIME_DIAGNOSTIC_CODES",
    "MechanicsRuntimeError",
]
