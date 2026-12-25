"""Mechanics ABI v1 executor tests using synthetic WAT/WASM guests (L3a)."""

from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

from src.plugin_host.mechanics import (
    MECHANICS_RUNTIME_DIAGNOSTICS,
    MAX_INPUT_BYTES,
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
    assert len(wat_files) == 18
    for wat_path in wat_files:
        expected = bytes(wasmtime.wat2wasm(wat_path.read_text(encoding="utf-8")))
        assert (FIXTURES / f"{wat_path.stem}.wasm").read_bytes() == expected, wat_path.name


# ---- happy path ------------------------------------------------------------


@requires_wasmtime
def test_echo_guest_returns_canonical_response_with_rng_receipt() -> None:
    result = execute_guest(_wasm("guest_echo"), _request())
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
    result = execute_guest(_wasm("guest_two_rng"), _request())
    assert result.response == {
        "derived": {"demo.a": "0x0000000c", "demo.b": "0x00000002"},
        "ok": True,
    }
    assert [item["counter"] for item in result.rng_receipts] == [0, 1]
    assert [item["value"] for item in result.rng_receipts] == [12, 2]


@requires_wasmtime
def test_repeated_calls_are_deterministic() -> None:
    first = execute_guest(_wasm("guest_echo"), _request())
    second = execute_guest(_wasm("guest_echo"), _request())
    third = execute_guest(_wasm("guest_echo"), _request())
    assert first.response == second.response == third.response
    assert first.rng_receipts == second.rng_receipts == third.rng_receipts


@requires_wasmtime
def test_replay_with_recorded_receipts_returns_the_same_result() -> None:
    first = execute_guest(_wasm("guest_echo"), _request())
    replay = execute_guest(
        _wasm("guest_echo"),
        _request(),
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
        rng=RngLedger(recorded=recorded),
    )
    assert error.code == "mechanics_rng_mismatch"


@requires_wasmtime
def test_replay_with_fewer_receipts_than_calls_fails_closed() -> None:
    first = execute_guest(_wasm("guest_echo"), _request())
    error = _error(
        execute_guest,
        _wasm("guest_two_rng"),
        _request(),
        rng=RngLedger(recorded=first.rng_receipts),
    )
    assert error.code == "mechanics_rng_mismatch"


@requires_wasmtime
def test_custom_rng_supplier_is_used() -> None:
    ledger = RngLedger(supplier=lambda stream, sides, counter: sides)
    result = execute_guest(_wasm("guest_echo"), _request(), rng=ledger)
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
    assert _error(execute_guest, b"", _request()).code == "mechanics_host_unavailable"


@requires_wasmtime
def test_capabilities_gate_the_rng_import() -> None:
    error = _error(execute_guest, _wasm("guest_echo"), _request(), capabilities=())
    assert error.code == "mechanics_import_forbidden"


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
    error = _error(execute_guest, _wasm("guest_echo"), request)
    assert error.code == "mechanics_payload_too_large"


@requires_wasmtime
def test_request_with_float_is_rejected() -> None:
    error = _error(execute_guest, _wasm("guest_echo"), _request(input={"value": 1.5}))
    assert error.code == "mechanics_payload_float_forbidden"


# ---- guest / import / budget failures -------------------------------------


@requires_wasmtime
def test_forbidden_import_is_rejected_at_link_time() -> None:
    error = _error(execute_guest, _wasm("guest_wasi"), _request())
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
def test_rng_loop_hits_the_wall_clock_timeout() -> None:
    error = _error(
        execute_guest,
        _wasm("guest_rng_loop"),
        _request(),
        limits=MechanicsCallLimits(timeout_ms=TIMEOUT_MIN),
    )
    assert error.code == "mechanics_timeout"


@requires_wasmtime
def test_oversize_response_is_rejected() -> None:
    error = _error(execute_guest, _wasm("guest_bigout"), _request())
    assert error.code == "mechanics_payload_too_large"


@requires_wasmtime
def test_memory_grow_beyond_the_store_limit_is_denied() -> None:
    result = execute_guest(_wasm("guest_memgrow_report"), _request())
    # memory.grow(256) from a 1-page memory needs 257 pages (> 16 MiB): denied.
    assert result.response["derived"]["demo.grow"] == "0xffffffff"


@requires_wasmtime
@pytest.mark.parametrize(
    "name,code",
    [
        ("guest_badjson", "mechanics_payload_invalid"),
        ("guest_unknown_field", "mechanics_payload_invalid"),
        ("guest_noncanonical", "mechanics_payload_invalid"),
        ("guest_empty", "mechanics_payload_invalid"),
        ("guest_oob_alloc", "mechanics_payload_invalid"),
        ("guest_zero_alloc", "mechanics_payload_invalid"),
        ("guest_float", "mechanics_payload_float_forbidden"),
        ("guest_missing_export", "mechanics_guest_error"),
        ("guest_bad_rng", "mechanics_guest_error"),
    ],
)
def test_guest_response_failures_map_to_stable_codes(name: str, code: str) -> None:
    assert _error(execute_guest, _wasm(name), _request()).code == code


@requires_wasmtime
def test_guest_error_envelope_preserves_guest_code_and_message_key() -> None:
    error = _error(execute_guest, _wasm("guest_guest_error"), _request())
    assert error.code == "mechanics_guest_error"
    assert error.guest_code == "demo_failed"
    assert error.guest_message_key == "demo.failed"


@requires_wasmtime
def test_invalid_wasm_bytes_fail_closed() -> None:
    error = _error(execute_guest, b"\x00asm\x01\x00\x00\x00", _request())
    assert error.code == "mechanics_guest_error"


# ---- digest checks ---------------------------------------------------------


def test_digest_verification_accepts_matching_and_rejects_mismatch() -> None:
    wasm = _wasm("guest_echo")
    good = "sha256:" + hashlib.sha256(wasm).hexdigest()
    # Mismatch is checked before any wasmtime import.
    bad = "sha256:" + "0" * 64
    assert _error(execute_guest, wasm, _request(), expected_sha256=bad).code == (
        "mechanics_digest_mismatch"
    )
    assert _error(execute_guest, wasm, _request(), expected_sha256="md5:abc").code == (
        "mechanics_digest_mismatch"
    )
    assert _error(execute_guest, wasm, _request(), expected_sha256=good[:-2]).code == (
        "mechanics_digest_mismatch"
    )
    if HAVE_WASMTIME:
        result = execute_guest(wasm, _request(), expected_sha256=good)
        assert result.response["ok"] is True


# ---- every runtime diagnostic is wired to at least one code path ----------


def test_all_runtime_codes_are_registered() -> None:
    assert len(MECHANICS_RUNTIME_DIAGNOSTICS) == 18
    assert MECHANICS_RUNTIME_DIAGNOSTICS["mechanics_host_unavailable"]
