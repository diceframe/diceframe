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
import hmac
import re
import threading
import time
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from ..mechanics_manifest import MECHANICS_CAPABILITIES
from .budget import elapsed_to_ms
from .diagnostics import MechanicsRuntimeError
from .limits import (
    MAX_INPUT_BYTES,
    MAX_INSTANCES,
    MAX_MEMORIES,
    MAX_MODULE_BYTES,
    MAX_OUTPUT_BYTES,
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
from .rng import RngLedger

WASM_MAGIC = b"\x00asm"
SHA256_DIGEST_RE = re.compile(r"\Asha256:[0-9a-f]{64}\Z")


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

    if not isinstance(expected_sha256, str) or not SHA256_DIGEST_RE.fullmatch(expected_sha256):
        raise MechanicsRuntimeError("mechanics_digest_mismatch", "invalid expected digest")
    actual = "sha256:" + hashlib.sha256(bytes(wasm_bytes)).hexdigest()
    if not hmac.compare_digest(actual, expected_sha256):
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
    config.wasm_multi_memory = False
    config.wasm_threads = False
    config.wasm_memory64 = False
    config.wasm_relaxed_simd = False
    config.cranelift_nan_canonicalization = True
    config.max_wasm_stack = MAX_WASM_STACK_BYTES
    return wasmtime.Engine(config)


def _func_type_matches(
    func_type: Any,
    expected_params: tuple[Any, ...],
    expected_results: tuple[Any, ...],
) -> bool:
    return tuple(func_type.params) == expected_params and tuple(func_type.results) == expected_results


def _validate_imports(wasmtime: Any, module: Any, caps: frozenset[str]) -> None:
    i32 = wasmtime.ValType.i32()
    rng_params = (i32, i32)
    rng_results = (i32,)
    for imp in module.imports:
        if (
            "rng" in caps
            and imp.module == "df"
            and imp.name == "rng_i32"
            and isinstance(imp.type, wasmtime.FuncType)
            and _func_type_matches(imp.type, rng_params, rng_results)
        ):
            continue
        raise MechanicsRuntimeError(
            "mechanics_import_forbidden",
            "guest imports a symbol outside the host whitelist",
        )


def _classify_call_error(wasmtime: Any, exc: Exception) -> MechanicsRuntimeError:
    if isinstance(exc, wasmtime.Trap):
        trap_code = exc.trap_code
        if trap_code == wasmtime.TrapCode.OUT_OF_FUEL:
            return MechanicsRuntimeError(
                "mechanics_fuel_exhausted",
                "guest exhausted its fuel budget",
            )
        if trap_code == wasmtime.TrapCode.INTERRUPT:
            return MechanicsRuntimeError(
                "mechanics_timeout",
                "guest exceeded its wall-clock budget",
            )
    return MechanicsRuntimeError("mechanics_guest_error", "guest trapped")


def _require_export(exports: Any, name: str, kind: type) -> Any:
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


def _require_func_export(
    wasmtime: Any,
    store: Any,
    exports: Any,
    name: str,
    expected_params: tuple[Any, ...],
    expected_results: tuple[Any, ...],
) -> Any:
    func = _require_export(exports, name, wasmtime.Func)
    if not _func_type_matches(func.type(store), expected_params, expected_results):
        raise MechanicsRuntimeError(
            "mechanics_guest_error",
            f"guest export {name} has an incompatible signature",
        )
    return func


def _measure_call_usage(
    store: Any, fuel_budget: int, started: float,
) -> tuple[int, float]:
    fuel_used = 0
    try:
        fuel_used = max(0, fuel_budget - int(store.get_fuel()))
    except Exception:
        fuel_used = 0
    elapsed_ms = round((time.perf_counter() - started) * 1000.0, 4)
    return fuel_used, elapsed_ms


def _attach_call_usage(
    exc: MechanicsRuntimeError, store: Any, fuel_budget: int, started: float,
) -> None:
    fuel_used, elapsed_ms = _measure_call_usage(store, fuel_budget, started)
    if fuel_used == 0 and exc.code == "mechanics_fuel_exhausted":
        fuel_used = max(0, int(fuel_budget))
    try:
        setattr(exc, "mechanics_fuel_used", int(fuel_used))
        setattr(exc, "mechanics_elapsed_ms", int(elapsed_to_ms(elapsed_ms)))
    except Exception:  # pragma: no cover - defensive for exotic exceptions
        pass


def execute_guest(
    wasm_bytes: bytes,
    request: Mapping[str, Any],
    *,
    limits: MechanicsCallLimits | None = None,
    capabilities: Collection[str] = (),
    rng: RngLedger | None = None,
    expected_sha256: str | None = None,
) -> MechanicsCallResult:
    """Run one guest call following the ABI v1 dispatch flow.

    Raises :class:`MechanicsRuntimeError` on every protocol failure; a guest
    ``{"ok": false, ...}`` envelope becomes ``mechanics_guest_error`` carrying
    ``guest_code`` / ``guest_message_key`` for callers to surface.
    """

    if not isinstance(wasm_bytes, (bytes, bytearray, memoryview)):
        raise MechanicsRuntimeError("mechanics_guest_error", "guest module must be bytes")
    raw_wasm = bytes(wasm_bytes)
    if expected_sha256 is not None:
        verify_guest_digest(raw_wasm, expected_sha256)
    request = validate_request(request)
    payload = canonical_json(request, max_bytes=MAX_INPUT_BYTES)
    caps = _check_capabilities(capabilities)
    resolved = clamp_call_limits(limits)
    if len(raw_wasm) > MAX_MODULE_BYTES:
        raise MechanicsRuntimeError(
            "mechanics_payload_too_large",
            f"guest module {len(raw_wasm)} bytes exceeds the {MAX_MODULE_BYTES} byte limit",
        )
    wasmtime = _import_wasmtime()
    if not raw_wasm.startswith(WASM_MAGIC):
        raise MechanicsRuntimeError(
            "mechanics_guest_error",
            "guest module does not start with the WASM binary header",
        )
    started = time.perf_counter()

    try:
        engine = _make_engine(wasmtime)
        module = wasmtime.Module(engine, raw_wasm)
    except MechanicsRuntimeError:
        raise
    except Exception as exc:
        raise MechanicsRuntimeError("mechanics_guest_error", "guest module is invalid") from exc

    _validate_imports(wasmtime, module, caps)

    store = wasmtime.Store(engine)
    store.set_fuel(resolved.fuel_per_call)
    store.set_limits(
        memory_size=MEMORY_LIMIT_BYTES,
        table_elements=MAX_TABLE_ELEMENTS,
        instances=MAX_INSTANCES,
        tables=MAX_TABLES,
        memories=MAX_MEMORIES,
    )
    store.set_epoch_deadline(1)

    ledger = rng if rng is not None else RngLedger()
    linker = wasmtime.Linker(engine)
    i32 = wasmtime.ValType.i32()
    i64 = wasmtime.ValType.i64()
    if "rng" in caps:
        func_type = wasmtime.FuncType([i32, i32], [i32])

        def _rng_i32(stream: int, sides: int) -> int:
            value = ledger.roll(stream, sides)
            if ledger.error is not None:
                raise ledger.error
            return value

        linker.define(
            store,
            "df",
            "rng_i32",
            wasmtime.Func(store, func_type, _rng_i32),
        )

    timer = threading.Timer(resolved.timeout_ms / 1000.0, engine.increment_epoch)
    timer.daemon = True
    timer.start()
    try:
        try:
            try:
                instance = linker.instantiate(store, module)
            except MechanicsRuntimeError:
                raise
            except Exception as exc:
                if ledger.error is not None:
                    raise ledger.error from exc
                raise _classify_call_error(wasmtime, exc) from exc

            if ledger.error is not None:
                raise ledger.error

            exports = instance.exports(store)
            memory = _require_export(exports, "memory", wasmtime.Memory)
            alloc = _require_func_export(wasmtime, store, exports, "df_alloc", (i32,), (i32,))
            dispatch = _require_func_export(
                wasmtime, store, exports, "df_dispatch", (i32, i32), (i64,)
            )
            free = exports.get("df_free")
            if free is not None:
                if not isinstance(free, wasmtime.Func) or not _func_type_matches(
                    free.type(store), (i32, i32), ()
                ):
                    raise MechanicsRuntimeError(
                        "mechanics_guest_error",
                        "guest export df_free has an incompatible kind or signature",
                    )

            try:
                ptr = int(alloc(store, len(payload)))
                if ledger.error is not None:
                    raise ledger.error
                if ptr <= 0 or ptr + len(payload) > memory.data_len(store):
                    raise MechanicsRuntimeError(
                        "mechanics_payload_invalid",
                        "df_alloc returned 0 or an out-of-bounds buffer",
                    )
                memory.write(store, payload, ptr)
                packed = int(dispatch(store, ptr, len(payload)))
                if ledger.error is not None:
                    raise ledger.error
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
                if free is not None:
                    free(store, ptr, len(payload))
                    if ledger.error is not None:
                        raise ledger.error
            except MechanicsRuntimeError:
                raise
            except Exception as exc:
                if ledger.error is not None:
                    raise ledger.error from exc
                raise _classify_call_error(wasmtime, exc) from exc
        finally:
            timer.cancel()

        ledger.verify_complete()

        fuel_used, elapsed_ms = _measure_call_usage(store, resolved.fuel_per_call, started)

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
    except MechanicsRuntimeError as exc:
        _attach_call_usage(exc, store, resolved.fuel_per_call, started)
        raise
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
