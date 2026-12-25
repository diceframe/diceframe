"""Server-side deterministic WASM executor for mechanics contributions (ABI v1).

Only this module imports :mod:`wasmtime`, and only inside functions: offline
structure validation, installation and the rest of the host must keep working
without the optional dependency.  Missing ``wasmtime`` fails closed with
``mechanics_host_unavailable`` when execution is requested.

Each call gets a fresh Engine / Module / Store / Instance: no state leaks
between calls, and per-call epoch interruption cannot disturb a concurrent
call.  The guest never touches host state directly; it returns one canonical
JSON envelope that the host validates before any caller sees it.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from ..mechanics_manifest import MECHANICS_CAPABILITIES
from .diagnostics import MechanicsRuntimeError
from .limits import (
    MEMORY_LIMIT_BYTES,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    MechanicsCallLimits,
    clamp_call_limits,
)
from .payload import (
    canonical_json,
    decode_canonical_json,
    validate_request,
    validate_response,
)
from .rng import RngLedger


@dataclass(frozen=True, slots=True)
class MechanicsCallResult:
    """One validated guest response plus host-side accounting."""

    response: Mapping[str, Any]
    rng_receipts: tuple[dict[str, Any], ...] = ()
    fuel_used: int = 0
    elapsed_ms: float = 0.0


def wasmtime_available() -> bool:
    """Whether the optional executor dependency can be imported."""

    try:
        import wasmtime  # noqa: F401
    except Exception:
        return False
    return True


def _import_wasmtime() -> Any:
    try:
        import wasmtime
    except Exception as exc:  # pragma: no cover - exercised via monkeypatch
        raise MechanicsRuntimeError(
            "mechanics_host_unavailable",
            "the optional wasmtime runtime is not installed",
        ) from exc
    return wasmtime


def verify_guest_digest(wasm_bytes: bytes, expected_sha256: str) -> None:
    """Fail closed when guest bytes do not match the manifest digest."""

    expected = str(expected_sha256)
    if not expected.startswith("sha256:") or len(expected) != len("sha256:") + 64:
        raise MechanicsRuntimeError("mechanics_digest_mismatch", "invalid expected digest")
    actual = "sha256:" + hashlib.sha256(bytes(wasm_bytes)).hexdigest()
    if actual != expected:
        raise MechanicsRuntimeError(
            "mechanics_digest_mismatch",
            "guest digest does not match the manifest sha256",
        )


def _check_capabilities(capabilities: Collection[str]) -> frozenset[str]:
    items = frozenset(str(item) for item in capabilities)
    unknown = sorted(items - MECHANICS_CAPABILITIES)
    if unknown:
        raise MechanicsRuntimeError(
            "mechanics_unknown_capability",
            "capability is outside the closed v1 set",
        )
    return items


def _make_engine(wasmtime: Any) -> Any:
    config = wasmtime.Config()
    config.consume_fuel = True
    config.epoch_interruption = True
    return wasmtime.Engine(config)


def _classify_call_error(exc: Exception) -> MechanicsRuntimeError:
    message = str(exc).lower()
    if "fuel" in message and ("consum" in message or "exhaust" in message):
        return MechanicsRuntimeError(
            "mechanics_fuel_exhausted",
            "guest exhausted its fuel budget",
        )
    if "interrupt" in message:
        return MechanicsRuntimeError(
            "mechanics_timeout",
            "guest exceeded its wall-clock budget",
        )
    return MechanicsRuntimeError("mechanics_guest_error", "guest trapped")


def _classify_instantiate_error(exc: Exception) -> MechanicsRuntimeError:
    message = str(exc).lower()
    if "unknown import" in message or "has not been defined" in message:
        return MechanicsRuntimeError(
            "mechanics_import_forbidden",
            "guest imports a symbol outside the host whitelist",
        )
    if "fuel" in message or "interrupt" in message:
        return _classify_call_error(exc)
    return MechanicsRuntimeError("mechanics_guest_error", "guest failed to instantiate")


def _require_export(wasmtime: Any, exports: Any, name: str, kind: type) -> Any:
    value = exports.get(name)
    if value is None:
        raise MechanicsRuntimeError(
            "mechanics_guest_error",
            f"guest does not export {name}",
        )
    if not isinstance(value, kind):
        raise MechanicsRuntimeError(
            "mechanics_guest_error",
            f"guest export {name} has the wrong kind",
        )
    return value


def execute_guest(
    wasm_bytes: bytes,
    request: Mapping[str, Any],
    *,
    limits: MechanicsCallLimits | None = None,
    capabilities: Collection[str] = ("rng",),
    rng: RngLedger | None = None,
    expected_sha256: str = "",
) -> MechanicsCallResult:
    """Run one guest call following the ABI v1 dispatch flow.

    Raises :class:`MechanicsRuntimeError` on every protocol failure; a guest
    ``{"ok": false, ...}`` envelope becomes ``mechanics_guest_error`` carrying
    ``guest_code`` / ``guest_message_key`` for callers to surface.
    """

    if expected_sha256:
        verify_guest_digest(wasm_bytes, expected_sha256)
    request = validate_request(request)
    payload = canonical_json(request, max_bytes=MAX_INPUT_BYTES)
    caps = _check_capabilities(capabilities)
    resolved = clamp_call_limits(limits)
    wasmtime = _import_wasmtime()
    started = time.perf_counter()

    try:
        engine = _make_engine(wasmtime)
        module = wasmtime.Module(engine, bytes(wasm_bytes))
    except MechanicsRuntimeError:
        raise
    except Exception as exc:
        raise MechanicsRuntimeError("mechanics_guest_error", "guest module is invalid") from exc

    store = wasmtime.Store(engine)
    store.set_fuel(resolved.fuel_per_call)
    store.set_limits(memory_size=MEMORY_LIMIT_BYTES)
    store.set_epoch_deadline(1)

    ledger = rng if rng is not None else RngLedger()
    linker = wasmtime.Linker(engine)
    if "rng" in caps:
        func_type = wasmtime.FuncType(
            [wasmtime.ValType.i32(), wasmtime.ValType.i32()],
            [wasmtime.ValType.i32()],
        )
        linker.define(
            store,
            "df",
            "rng_i32",
            wasmtime.Func(store, func_type, ledger.roll),
        )
    try:
        instance = linker.instantiate(store, module)
    except MechanicsRuntimeError:
        raise
    except Exception as exc:
        raise _classify_instantiate_error(exc) from exc

    if ledger.error is not None:
        raise ledger.error

    exports = instance.exports(store)
    memory = _require_export(wasmtime, exports, "memory", wasmtime.Memory)
    alloc = _require_export(wasmtime, exports, "df_alloc", wasmtime.Func)
    dispatch = _require_export(wasmtime, exports, "df_dispatch", wasmtime.Func)
    free = exports.get("df_free")

    timer = threading.Timer(resolved.timeout_ms / 1000.0, engine.increment_epoch)
    timer.daemon = True
    timer.start()
    try:
        try:
            ptr = int(alloc(store, len(payload)))
            if ptr <= 0 or ptr + len(payload) > memory.data_len(store):
                raise MechanicsRuntimeError(
                    "mechanics_payload_invalid",
                    "df_alloc returned 0 or an out-of-bounds buffer",
                )
            memory.write(store, payload, ptr)
            packed = int(dispatch(store, ptr, len(payload)))
            if packed == 0:
                raise MechanicsRuntimeError(
                    "mechanics_payload_invalid",
                    "guest returned an empty response",
                )
            resp_ptr = (packed >> 32) & 0xFFFFFFFF
            resp_len = packed & 0xFFFFFFFF
            if resp_len > MAX_OUTPUT_BYTES:
                raise MechanicsRuntimeError(
                    "mechanics_payload_too_large",
                    f"response {resp_len} bytes exceeds the output limit",
                )
            if resp_len == 0 or resp_ptr + resp_len > memory.data_len(store):
                raise MechanicsRuntimeError(
                    "mechanics_payload_invalid",
                    "response buffer is out of bounds",
                )
            raw = bytes(memory.read(store, resp_ptr, resp_ptr + resp_len))
            if isinstance(free, wasmtime.Func):
                free(store, ptr, len(payload))
        except MechanicsRuntimeError:
            raise
        except Exception as exc:
            if ledger.error is not None:
                raise ledger.error from exc
            raise _classify_call_error(exc) from exc
        if ledger.error is not None:
            raise ledger.error
    finally:
        timer.cancel()

    fuel_used = 0
    try:
        fuel_used = max(0, resolved.fuel_per_call - int(store.get_fuel()))
    except Exception:
        fuel_used = 0
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 4)

    response = decode_canonical_json(raw, max_bytes=MAX_OUTPUT_BYTES)
    response = validate_response(response)
    if response.get("ok") is False:
        error = response.get("error")
        mapping = error if isinstance(error, Mapping) else {}
        guest_code = str(mapping.get("code") or "")
        guest_message_key = str(mapping.get("message_key") or "")
        raise MechanicsRuntimeError(
            "mechanics_guest_error",
            f"guest returned error {guest_code}",
            guest_code=guest_code,
            guest_message_key=guest_message_key,
        )
    return MechanicsCallResult(
        response=response,
        rng_receipts=ledger.receipts,
        fuel_used=fuel_used,
        elapsed_ms=elapsed_ms,
    )


__all__ = [
    "MechanicsCallResult",
    "execute_guest",
    "verify_guest_digest",
    "wasmtime_available",
]
