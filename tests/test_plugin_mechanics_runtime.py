"""Mechanics ABI v1 executor tests using synthetic WAT/WASM guests (L3a)."""

from __future__ import annotations

import hashlib
import sys
import time
import types
from enum import Enum
from pathlib import Path
from typing import Any

import pytest

from src.plugin_host.mechanics import (
    MECHANICS_RUNTIME_DIAGNOSTICS,
    MAX_INPUT_BYTES,
    MAX_INSTANCES,
    MAX_MEMORIES,
    MAX_MODULE_BYTES,
    MAX_TABLES,
    MAX_TABLE_ELEMENTS,
    MAX_WASM_STACK_BYTES,
    MEMORY_LIMIT_BYTES,
    MechanicsCallLimits,
    MechanicsRuntimeError,
    RngLedger,
    execute_guest,
    wasmtime_available,
)
from src.plugin_host.mechanics_manifest import FUEL_MIN, TIMEOUT_MIN

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "mechanics"
HAVE_WASMTIME = wasmtime_available()
requires_wasmtime = pytest.mark.skipif(
    not HAVE_WASMTIME, reason="optional wasmtime dependency is not installed",
)


def _wasm(name: str) -> bytes:
    return (FIXTURES / f"{name}.wasm").read_bytes()


def _wat(source: str) -> bytes:
    import wasmtime

    return bytes(wasmtime.wat2wasm(source))


def _request(**overrides: object) -> dict:
    request = {
        "api_version": 1,
        "hook": "resolve",
        "pack": {"id": "example.pack", "contribution": "core-mechanics", "version": "1.0.0"},
        "context": {"action_id": "act-0001", "actor": {"ref": "actor:hero-1"}, "round": 1},
        "state": {"canonical": {}, "pack": {}},
        "input": {"intent": {"type": "example.pack.use", "params": {}}},
    }
    request.update(overrides)
    return request


def _error(callable_, *args, **kwargs) -> MechanicsRuntimeError:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value


# ---- fixtures --------------------------------------------------------------


@requires_wasmtime
def test_committed_wasm_matches_committed_wat() -> None:
    import wasmtime

    wat_files = sorted(FIXTURES.glob("*.wat"))
    assert len(wat_files) == 29
    for wat_path in wat_files:
        expected = bytes(wasmtime.wat2wasm(wat_path.read_text(encoding="utf-8")))
        assert (FIXTURES / f"{wat_path.stem}.wasm").read_bytes() == expected, wat_path.name


# ---- happy path ------------------------------------------------------------


@requires_wasmtime
def test_echo_guest_returns_canonical_response_with_rng_receipt() -> None:
    result = execute_guest(_wasm("guest_echo"), _request(), capabilities=("rng",))
    assert result.response == {
        "derived": {"demo.roll": "0x0000000c"},
        "ok": True,
    }
    assert result.rng_receipts == (
        {"stream": 1, "sides": 20, "value": 12, "counter": 0},
    )
    assert result.fuel_used > 0
    assert result.elapsed_ms >= 0


@requires_wasmtime
def test_two_rng_calls_get_sequential_receipts() -> None:
    result = execute_guest(_wasm("guest_two_rng"), _request(), capabilities=("rng",))
    assert result.response == {
        "derived": {"demo.a": "0x0000000c", "demo.b": "0x00000002"},
        "ok": True,
    }
    assert [item["counter"] for item in result.rng_receipts] == [0, 1]
    assert [item["value"] for item in result.rng_receipts] == [12, 2]


@requires_wasmtime
def test_repeated_calls_are_deterministic() -> None:
    first = execute_guest(_wasm("guest_echo"), _request(), capabilities=("rng",))
    second = execute_guest(_wasm("guest_echo"), _request(), capabilities=("rng",))
    third = execute_guest(_wasm("guest_echo"), _request(), capabilities=("rng",))
    assert first.response == second.response == third.response
    assert first.rng_receipts == second.rng_receipts == third.rng_receipts


@requires_wasmtime
def test_replay_with_recorded_receipts_returns_the_same_result() -> None:
    first = execute_guest(_wasm("guest_echo"), _request(), capabilities=("rng",))
    replay = execute_guest(
        _wasm("guest_echo"),
        _request(),
        capabilities=("rng",),
        rng=RngLedger(recorded=first.rng_receipts),
    )
    assert replay.response == first.response
    assert replay.rng_receipts == first.rng_receipts


@requires_wasmtime
def test_replay_mismatch_fails_closed() -> None:
    recorded = ({"stream": 2, "sides": 20, "value": 3, "counter": 0},)
    error = _error(
        execute_guest,
        _wasm("guest_echo"),
        _request(),
        capabilities=("rng",),
        rng=RngLedger(recorded=recorded),
    )
    assert error.code == "mechanics_rng_mismatch"


@requires_wasmtime
def test_replay_with_fewer_receipts_than_calls_fails_closed() -> None:
    first = execute_guest(_wasm("guest_echo"), _request(), capabilities=("rng",))
    error = _error(
        execute_guest,
        _wasm("guest_two_rng"),
        _request(),
        capabilities=("rng",),
        rng=RngLedger(recorded=first.rng_receipts),
    )
    assert error.code == "mechanics_rng_mismatch"


@requires_wasmtime
def test_replay_with_more_receipts_than_calls_fails_closed() -> None:
    two = execute_guest(_wasm("guest_two_rng"), _request(), capabilities=("rng",))
    error = _error(
        execute_guest,
        _wasm("guest_echo"),
        _request(),
        capabilities=("rng",),
        rng=RngLedger(recorded=two.rng_receipts),
    )
    assert error.code == "mechanics_rng_mismatch"


@requires_wasmtime
def test_replay_with_empty_recorded_receipts_fails_closed_on_roll() -> None:
    error = _error(
        execute_guest,
        _wasm("guest_echo"),
        _request(),
        capabilities=("rng",),
        rng=RngLedger(recorded=()),
    )
    assert error.code == "mechanics_rng_mismatch"


@requires_wasmtime
def test_custom_rng_supplier_is_used() -> None:
    ledger = RngLedger(supplier=lambda stream, sides, counter: sides)
    result = execute_guest(
        _wasm("guest_echo"), _request(), capabilities=("rng",), rng=ledger
    )
    assert result.response["derived"]["demo.roll"] == "0x00000014"
    assert result.rng_receipts[0]["value"] == 20


# ---- request-side rejections ----------------------------------------------


def test_request_validation_runs_before_importing_wasmtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setitem(sys.modules, "wasmtime", None)
    assert _error(execute_guest, b"", _request(api_version=2)).code == (
        "mechanics_unsupported_api_version"
    )
    assert _error(execute_guest, b"", _request(hook="migrate")).code == "mechanics_unknown_hook"
    assert _error(execute_guest, b"", _request(extra=1)).code == "mechanics_payload_invalid"
    assert _error(
        execute_guest, b"\x00asm" + b"\x00" * MAX_MODULE_BYTES, _request()
    ).code == "mechanics_payload_too_large"
    assert _error(execute_guest, b"", _request()).code == "mechanics_host_unavailable"


@requires_wasmtime
def test_capabilities_gate_the_rng_import() -> None:
    assert _error(execute_guest, _wasm("guest_echo"), _request()).code == (
        "mechanics_import_forbidden"
    )
    assert _error(execute_guest, _wasm("guest_echo"), _request(), capabilities=()).code == (
        "mechanics_import_forbidden"
    )


@requires_wasmtime
def test_unknown_capability_rejected() -> None:
    error = _error(
        execute_guest,
        _wasm("guest_echo"),
        _request(),
        capabilities=("rng", "network"),
    )
    assert error.code == "mechanics_unknown_capability"


@requires_wasmtime
def test_request_payload_larger_than_the_input_cap_is_rejected() -> None:
    request = _request(input={"blob": "x" * (MAX_INPUT_BYTES + 1)})
    error = _error(execute_guest, _wasm("guest_echo"), request, capabilities=("rng",))
    assert error.code == "mechanics_payload_too_large"


@requires_wasmtime
def test_request_with_float_is_rejected() -> None:
    error = _error(
        execute_guest, _wasm("guest_echo"), _request(input={"value": 1.5}), capabilities=("rng",)
    )
    assert error.code == "mechanics_payload_float_forbidden"


# ---- guest / import / budget failures -------------------------------------


@requires_wasmtime
def test_forbidden_import_is_rejected_at_link_time() -> None:
    error = _error(execute_guest, _wasm("guest_wasi"), _request(), capabilities=("rng",))
    assert error.code == "mechanics_import_forbidden"


@requires_wasmtime
def test_infinite_loop_exhausts_fuel() -> None:
    error = _error(
        execute_guest,
        _wasm("guest_loop"),
        _request(),
        limits=MechanicsCallLimits(fuel_per_call=FUEL_MIN),
    )
    assert error.code == "mechanics_fuel_exhausted"


@requires_wasmtime
def test_rng_loop_hits_the_per_call_rng_limit() -> None:
    error = _error(
        execute_guest,
        _wasm("guest_rng_loop"),
        _request(),
        capabilities=("rng",),
    )
    assert error.code == "mechanics_guest_error"


@requires_wasmtime
def test_dispatch_hits_the_wall_clock_timeout() -> None:
    wasm = _wat(
        """
        (module
          (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64)
            (drop (call $rng (i32.const 1) (i32.const 20)))
            (loop $l
              (br $l))
            (i64.const 0))
        )
        """
    )

    def _slow_supplier(stream: int, sides: int, counter: int) -> int:
        time.sleep((TIMEOUT_MIN + 40) / 1000.0)
        return 1

    error = _error(
        execute_guest,
        wasm,
        _request(),
        capabilities=("rng",),
        limits=MechanicsCallLimits(timeout_ms=TIMEOUT_MIN),
        rng=RngLedger(supplier=_slow_supplier),
    )
    assert error.code == "mechanics_timeout"


@requires_wasmtime
def test_start_function_hits_wall_clock_timeout_and_fuel_limit() -> None:
    start_timeout_wasm = _wat(
        """
        (module
          (import "df" "rng_i32" (func $rng (param i32 i32) (result i32)))
          (memory (export "memory") 1 1)
          (func $init
            (drop (call $rng (i32.const 1) (i32.const 20)))
            (loop $l
              (br $l)))
          (start $init)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )

    def _slow_supplier(stream: int, sides: int, counter: int) -> int:
        time.sleep((TIMEOUT_MIN + 40) / 1000.0)
        return 1

    timeout_err = _error(
        execute_guest,
        start_timeout_wasm,
        _request(),
        capabilities=("rng",),
        limits=MechanicsCallLimits(timeout_ms=TIMEOUT_MIN),
        rng=RngLedger(supplier=_slow_supplier),
    )
    assert timeout_err.code == "mechanics_timeout"

    start_fuel_wasm = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (func $init
            (loop $l
              (br $l)))
          (start $init)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    fuel_err = _error(
        execute_guest,
        start_fuel_wasm,
        _request(),
        limits=MechanicsCallLimits(fuel_per_call=FUEL_MIN),
    )
    assert fuel_err.code == "mechanics_fuel_exhausted"


@requires_wasmtime
def test_oversize_response_is_rejected() -> None:
    error = _error(execute_guest, _wasm("guest_bigout"), _request())
    assert error.code == "mechanics_payload_too_large"


@requires_wasmtime
def test_memory_grow_beyond_the_store_limit_is_denied() -> None:
    result = execute_guest(_wasm("guest_memgrow_report"), _request())
    # memory.grow(256) from a 1-page memory needs 257 pages (> 16 MiB): denied.
    assert result.response["derived"]["demo.grow"] == "0xffffffff"
    # guest_memgrow returns the -1 result of memory.grow directly from df_alloc.
    assert _error(execute_guest, _wasm("guest_memgrow"), _request()).code == (
        "mechanics_payload_invalid"
    )


@requires_wasmtime
@pytest.mark.parametrize(
    "name,code,caps",
    [
        ("guest_badjson", "mechanics_payload_invalid", ()),
        ("guest_unknown_field", "mechanics_payload_invalid", ()),
        ("guest_noncanonical", "mechanics_payload_invalid", ()),
        ("guest_empty", "mechanics_payload_invalid", ()),
        ("guest_oob_alloc", "mechanics_payload_invalid", ()),
        ("guest_zero_alloc", "mechanics_payload_invalid", ()),
        ("guest_float", "mechanics_payload_float_forbidden", ()),
        ("guest_missing_export", "mechanics_guest_error", ()),
        ("guest_bad_rng", "mechanics_guest_error", ("rng",)),
    ],
)
def test_guest_response_failures_map_to_stable_codes(
    name: str, code: str, caps: tuple[str, ...]
) -> None:
    assert _error(execute_guest, _wasm(name), _request(), capabilities=caps).code == code


@requires_wasmtime
def test_guest_error_envelope_preserves_guest_code_and_message_key() -> None:
    error = _error(execute_guest, _wasm("guest_guest_error"), _request())
    assert error.code == "mechanics_guest_error"
    assert error.guest_code == "demo_failed"
    assert error.guest_message_key == "demo.failed"


@requires_wasmtime
def test_invalid_wasm_bytes_and_wat_text_fail_closed() -> None:
    assert _error(execute_guest, b"\x00asm\x01\x00\x00\x00", _request()).code == (
        "mechanics_guest_error"
    )
    assert _error(execute_guest, b"(module)", _request()).code == "mechanics_guest_error"


# ---- adversarial WAT hardening tests ---------------------------------------


@requires_wasmtime
def test_multi_memory_and_table_limits_fail_closed() -> None:
    multi_mem = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (memory 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, multi_mem, _request()).code == "mechanics_guest_error"

    huge_table = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (table 20000 funcref)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, huge_table, _request()).code == "mechanics_guest_error"

    too_many_tables = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (table 1 funcref)
          (table 1 funcref)
          (table 1 funcref)
          (table 1 funcref)
          (table 1 funcref)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, too_many_tables, _request()).code == "mechanics_guest_error"


@requires_wasmtime
@pytest.mark.parametrize("func_name", ["interrupt", "fuel_exhausted"])
def test_function_name_spoofing_cannot_fake_timeout_or_fuel_codes(func_name: str) -> None:
    wasm = _wat(
        f"""
        (module
          (memory (export "memory") 1 1)
          (func ${func_name} (export "{func_name}")
            (unreachable))
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64)
            (call ${func_name})
            (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, wasm, _request()).code == "mechanics_guest_error"


@requires_wasmtime
def test_incompatible_import_and_export_signatures_fail_closed() -> None:
    bad_import_sig = _wat(
        """
        (module
          (import "df" "rng_i32" (func $rng (param i32) (result i32)))
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    assert _error(
        execute_guest, bad_import_sig, _request(), capabilities=("rng",)
    ).code == "mechanics_import_forbidden"

    bad_alloc = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i64) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, bad_alloc, _request()).code == "mechanics_guest_error"

    bad_dispatch = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i32) (i32.const 0))
        )
        """
    )
    assert _error(execute_guest, bad_dispatch, _request()).code == "mechanics_guest_error"

    non_func_free = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (global (export "df_free") i32 (i32.const 0))
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, non_func_free, _request()).code == "mechanics_guest_error"

    bad_free_sig = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64) (i64.const 0))
          (func (export "df_free") (param i32) (result i32) (i32.const 0))
        )
        """
    )
    assert _error(execute_guest, bad_free_sig, _request()).code == "mechanics_guest_error"


@requires_wasmtime
def test_deep_recursion_hits_stack_limit() -> None:
    recursive_wasm = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (func $rec (param $n i32) (result i32)
            (i32.add (i32.const 1) (call $rec (i32.add (local.get $n) (i32.const 1)))))
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64)
            (drop (call $rec (i32.const 0)))
            (i64.const 0))
        )
        """
    )
    assert _error(execute_guest, recursive_wasm, _request()).code == "mechanics_guest_error"


# ---- digest checks ---------------------------------------------------------


def test_digest_verification_accepts_matching_and_rejects_mismatch() -> None:
    wasm = _wasm("guest_echo")
    good = "sha256:" + hashlib.sha256(wasm).hexdigest()
    # Mismatch is checked before any wasmtime import.
    bad = "sha256:" + "0" * 64
    assert _error(execute_guest, wasm, _request(), expected_sha256="").code == (
        "mechanics_digest_mismatch"
    )
    assert _error(execute_guest, wasm, _request(), expected_sha256=bad).code == (
        "mechanics_digest_mismatch"
    )
    assert _error(execute_guest, wasm, _request(), expected_sha256="md5:abc").code == (
        "mechanics_digest_mismatch"
    )
    assert _error(execute_guest, wasm, _request(), expected_sha256=good[:-2]).code == (
        "mechanics_digest_mismatch"
    )
    assert _error(execute_guest, wasm, _request(), expected_sha256=good.upper()).code == (
        "mechanics_digest_mismatch"
    )
    if HAVE_WASMTIME:
        result = execute_guest(
            wasm, _request(), capabilities=("rng",), expected_sha256=good
        )
        assert result.response["ok"] is True


# ---- host-side executor contract (runs with mocked wasmtime) ---------------


def test_executor_config_limits_imports_and_trap_classification_without_wasmtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded: dict[str, Any] = {}

    class _TrapCode(Enum):
        OUT_OF_FUEL = 1
        INTERRUPT = 2
        UNREACHABLE_CODE_REACHED = 3

    class _Trap(Exception):
        def __init__(self, message: str, trap_code: _TrapCode | None = None) -> None:
            super().__init__(message)
            self.trap_code = trap_code

    class _ValType:
        def __init__(self, kind: str) -> None:
            self.kind = kind

        @classmethod
        def i32(cls) -> _ValType:
            return cls("i32")

        @classmethod
        def i64(cls) -> _ValType:
            return cls("i64")

        def __eq__(self, other: object) -> bool:
            return isinstance(other, _ValType) and self.kind == other.kind

    class _FuncType:
        def __init__(self, params: list[_ValType], results: list[_ValType]) -> None:
            self.params = params
            self.results = results

    class _ImportType:
        def __init__(self, module: str, name: str, typ: Any) -> None:
            self.module = module
            self.name = name
            self.type = typ

    class _Config:
        pass

    class _Engine:
        def __init__(self, config: _Config) -> None:
            recorded["config"] = config

        def increment_epoch(self) -> None:
            recorded["epoch_incremented"] = True

    class _Memory:
        def __init__(self) -> None:
            self.buf = bytearray(65536)

        def data_len(self, store: Any) -> int:
            return len(self.buf)

        def write(self, store: Any, data: bytes, offset: int) -> None:
            self.buf[offset : offset + len(data)] = data

        def read(self, store: Any, start: int, stop: int) -> bytes:
            return bytes(self.buf[start:stop])

    class _Func:
        def __init__(self, store: Any, func_type: _FuncType, impl: Any) -> None:
            self._func_type = func_type
            self._impl = impl

        def type(self, store: Any) -> _FuncType:
            return self._func_type

        def __call__(self, store: Any, *args: Any) -> Any:
            return self._impl(store, *args)

    class _Module:
        imports: list[_ImportType] = []

        def __init__(self, engine: _Engine, data: bytes) -> None:
            recorded["module_bytes"] = data
            self.imports = list(recorded.get("next_imports", []))

    class _Store:
        def __init__(self, engine: _Engine) -> None:
            self.fuel = 0

        def set_fuel(self, fuel: int) -> None:
            self.fuel = fuel

        def get_fuel(self) -> int:
            return max(0, self.fuel - 10)

        def set_limits(self, **kwargs: Any) -> None:
            recorded["store_limits"] = kwargs

        def set_epoch_deadline(self, ticks: int) -> None:
            recorded["epoch_deadline"] = ticks

    class _Instance:
        def __init__(self, exports: dict[str, Any]) -> None:
            self._exports = exports

        def exports(self, store: _Store) -> dict[str, Any]:
            return self._exports

    class _Linker:
        def __init__(self, engine: _Engine) -> None:
            self.defs: dict[tuple[str, str], Any] = {}

        def define(self, store: _Store, module: str, name: str, item: Any) -> None:
            self.defs[(module, name)] = item

        def instantiate(self, store: _Store, module: _Module) -> _Instance:
            hook = recorded.get("instantiate_hook")
            if hook is not None:
                hook(store, self.defs)
            return _Instance(recorded["exports_factory"](store, self.defs))

    fake = types.ModuleType("wasmtime")
    fake.Config = _Config  # type: ignore[attr-defined]
    fake.Engine = _Engine  # type: ignore[attr-defined]
    fake.Module = _Module  # type: ignore[attr-defined]
    fake.Store = _Store  # type: ignore[attr-defined]
    fake.Linker = _Linker  # type: ignore[attr-defined]
    fake.Memory = _Memory  # type: ignore[attr-defined]
    fake.Func = _Func  # type: ignore[attr-defined]
    fake.FuncType = _FuncType  # type: ignore[attr-defined]
    fake.ValType = _ValType  # type: ignore[attr-defined]
    fake.Trap = _Trap  # type: ignore[attr-defined]
    fake.TrapCode = _TrapCode  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "wasmtime", fake)

    # WAT text is rejected before Module compilation.
    assert _error(execute_guest, b"(module)", _request()).code == "mechanics_guest_error"
    assert "module_bytes" not in recorded

    def _ok_exports(store: _Store, defs: dict[tuple[str, str], Any]) -> dict[str, Any]:
        mem = _Memory()
        body = b'{"ok":true}'
        mem.write(store, body, 1024)
        i32, i64 = _ValType.i32(), _ValType.i64()
        return {
            "memory": mem,
            "df_alloc": _Func(store, _FuncType([i32], [i32]), lambda s, n: 4096),
            "df_dispatch": _Func(
                store,
                _FuncType([i32, i32], [i64]),
                lambda s, p, n: (1024 << 32) | len(body),
            ),
            "df_free": _Func(store, _FuncType([i32, i32], []), lambda s, p, n: None),
        }

    recorded["next_imports"] = []
    recorded["exports_factory"] = _ok_exports
    result = execute_guest(b"\x00asm\x01\x00\x00\x00", _request())
    assert result.response == {"ok": True}
    cfg = recorded["config"]
    assert cfg.consume_fuel is True
    assert cfg.epoch_interruption is True
    assert cfg.wasm_multi_memory is False
    assert cfg.wasm_threads is False
    assert cfg.wasm_memory64 is False
    assert cfg.wasm_relaxed_simd is False
    assert cfg.cranelift_nan_canonicalization is True
    assert cfg.max_wasm_stack == MAX_WASM_STACK_BYTES
    assert recorded["store_limits"] == {
        "memory_size": MEMORY_LIMIT_BYTES,
        "table_elements": MAX_TABLE_ELEMENTS,
        "instances": MAX_INSTANCES,
        "tables": MAX_TABLES,
        "memories": MAX_MEMORIES,
    }

    # Replay with unused recorded receipt fails closed via verify_complete().
    unused_ledger = RngLedger(
        recorded=({"stream": 1, "sides": 20, "value": 12, "counter": 0},)
    )
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request(), rng=unused_ledger
    ).code == "mechanics_rng_mismatch"

    # Static import whitelist rejects df.rng_i32 without capability or wrong signature.
    i32 = _ValType.i32()
    recorded["next_imports"] = [_ImportType("df", "rng_i32", _FuncType([i32, i32], [i32]))]
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request()
    ).code == "mechanics_import_forbidden"
    recorded["next_imports"] = [_ImportType("df", "rng_i32", _FuncType([i32], [i32]))]
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request(), capabilities=("rng",)
    ).code == "mechanics_import_forbidden"

    # Trap classification uses TrapCode, not exception text.
    recorded["next_imports"] = []

    def _spoof_trap(store: _Store, defs: dict[tuple[str, str], Any]) -> None:
        raise _Trap("interrupt out of fuel", _TrapCode.UNREACHABLE_CODE_REACHED)

    recorded["instantiate_hook"] = _spoof_trap
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request()
    ).code == "mechanics_guest_error"

    def _fuel_trap(store: _Store, defs: dict[tuple[str, str], Any]) -> None:
        raise _Trap("trapped", _TrapCode.OUT_OF_FUEL)

    recorded["instantiate_hook"] = _fuel_trap
    fuel_err = _error(execute_guest, b"\x00asm\x01\x00\x00\x00", _request())
    assert fuel_err.code == "mechanics_fuel_exhausted"
    assert getattr(fuel_err, "mechanics_fuel_used", 0) > 0
    assert getattr(fuel_err, "mechanics_elapsed_ms", 0) >= 1

    def _timeout_trap(store: _Store, defs: dict[tuple[str, str], Any]) -> None:
        raise _Trap("trapped", _TrapCode.INTERRUPT)

    recorded["instantiate_hook"] = _timeout_trap
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request()
    ).code == "mechanics_timeout"

    # Non-Func and wrong-signature df_free are rejected.
    recorded["instantiate_hook"] = None

    def _bad_free_exports(store: _Store, defs: dict[tuple[str, str], Any]) -> dict[str, Any]:
        exports = _ok_exports(store, defs)
        exports["df_free"] = object()
        return exports

    recorded["exports_factory"] = _bad_free_exports
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request()
    ).code == "mechanics_guest_error"

    def _bad_free_sig_exports(store: _Store, defs: dict[tuple[str, str], Any]) -> dict[str, Any]:
        exports = _ok_exports(store, defs)
        exports["df_free"] = _Func(store, _FuncType([_ValType.i32()], []), lambda s, p: None)
        return exports

    recorded["exports_factory"] = _bad_free_sig_exports
    assert _error(
        execute_guest, b"\x00asm\x01\x00\x00\x00", _request()
    ).code == "mechanics_guest_error"

    # ledger.error takes precedence even when df_dispatch returns 0 or host callback wraps error.
    def _rng_abort_exports(store: _Store, defs: dict[tuple[str, str], Any]) -> dict[str, Any]:
        exports = _ok_exports(store, defs)
        rng_func = defs[("df", "rng_i32")]

        def _dispatch(s: _Store, p: int, n: int) -> int:
            try:
                rng_func._impl(1, 20)
            except MechanicsRuntimeError as exc:
                raise RuntimeError("wrapped host exception") from exc
            return 0

        exports["df_dispatch"] = _Func(
            store, _FuncType([_ValType.i32(), _ValType.i32()], [_ValType.i64()]), _dispatch
        )
        return exports

    recorded["next_imports"] = [_ImportType("df", "rng_i32", _FuncType([i32, i32], [i32]))]
    recorded["exports_factory"] = _rng_abort_exports
    assert _error(
        execute_guest,
        b"\x00asm\x01\x00\x00\x00",
        _request(),
        capabilities=("rng",),
        rng=RngLedger(recorded=()),
    ).code == "mechanics_rng_mismatch"


# ---- every runtime diagnostic is wired to at least one code path ----------


def test_all_runtime_codes_are_registered() -> None:
    assert len(MECHANICS_RUNTIME_DIAGNOSTICS) == 18
    assert MECHANICS_RUNTIME_DIAGNOSTICS["mechanics_host_unavailable"]


@requires_wasmtime
def test_failed_guest_calls_attach_consumed_fuel_and_elapsed_ms() -> None:
    oof = _error(
        execute_guest,
        _wasm("guest_loop"),
        _request(),
        limits=MechanicsCallLimits(fuel_per_call=FUEL_MIN),
    )
    assert oof.code == "mechanics_fuel_exhausted"
    assert getattr(oof, "mechanics_fuel_used", 0) > 0
    assert getattr(oof, "mechanics_elapsed_ms", 0) >= 1

    guest_err = _error(execute_guest, _wasm("guest_guest_error"), _request())
    assert guest_err.code == "mechanics_guest_error"
    assert getattr(guest_err, "mechanics_fuel_used", 0) > 0
    assert getattr(guest_err, "mechanics_elapsed_ms", 0) >= 1

    trap_wasm = _wat(
        """
        (module
          (memory (export "memory") 1 1)
          (func (export "df_alloc") (param i32) (result i32) (i32.const 4096))
          (func (export "df_dispatch") (param i32 i32) (result i64)
            (unreachable))
        )
        """
    )
    trapped = _error(execute_guest, trap_wasm, _request())
    assert trapped.code == "mechanics_guest_error"
    assert getattr(trapped, "mechanics_fuel_used", 0) > 0
    assert getattr(trapped, "mechanics_elapsed_ms", 0) >= 1
