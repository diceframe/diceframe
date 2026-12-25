"""Mechanics ABI v1 payload codec, envelope, diagnostics and limit tests (L3a)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

from src.plugin_host.mechanics import (
    API_VERSION,
    DEFAULT_FUEL_PER_CALL,
    DEFAULT_TIMEOUT_MS,
    MECHANICS_RUNTIME_DIAGNOSTICS,
    MECHANICS_RUNTIME_DIAGNOSTIC_CODES,
    MAX_INPUT_BYTES,
    MAX_OUTPUT_BYTES,
    MAX_SAFE_INTEGER,
    MEMORY_LIMIT_BYTES,
    MechanicsCallLimits,
    MechanicsRuntimeError,
    RngLedger,
    canonical_json,
    clamp_call_limits,
    decode_canonical_json,
    default_rng_value,
    execute_guest,
    validate_request,
    validate_response,
    wasmtime_available,
)
from src.plugin_host.mechanics import limits as mechanics_limits
from src.plugin_host.mechanics_manifest import FUEL_MAX, FUEL_MIN, TIMEOUT_MAX, TIMEOUT_MIN

ROOT = Path(__file__).resolve().parents[1]
MECHANICS_DIR = ROOT / "src" / "plugin_host" / "mechanics"


def _request(**overrides: object) -> dict:
    request = {
        "api_version": 1,
        "hook": "resolve",
        "pack": {"id": "example.pack", "contribution": "core-mechanics"},
        "context": {"action_id": "act-1", "actor": {"ref": "actor:hero-1"}},
        "state": {"canonical": {}, "pack": {}},
        "input": {"intent": {"type": "example.pack.use", "params": {}}},
    }
    request.update(overrides)
    return request


def _error_code(callable_, *args, **kwargs) -> str:
    with pytest.raises(MechanicsRuntimeError) as caught:
        callable_(*args, **kwargs)
    return caught.value.code


# ---- canonical JSON --------------------------------------------------------


def test_canonical_json_sorts_keys_and_is_compact() -> None:
    data = canonical_json({"b": 1, "a": [True, None, "x"], "c": {"z": 2, "y": 3}})
    assert data == b'{"a":[true,null,"x"],"b":1,"c":{"y":3,"z":2}}'
    assert not data.endswith(b"\n")


def test_canonical_json_keeps_unicode_literal() -> None:
    assert canonical_json({"name": "火球术"}) == '{"name":"火球术"}'.encode("utf-8")


def test_canonical_json_accepts_integer_bounds() -> None:
    encoded = canonical_json({"max": MAX_SAFE_INTEGER, "min": -MAX_SAFE_INTEGER})
    assert decode_canonical_json(encoded) == {"max": MAX_SAFE_INTEGER, "min": -MAX_SAFE_INTEGER}


@pytest.mark.parametrize("value", [1.5, {"a": 1.0}, [0.0], float("nan"), float("inf")])
def test_canonical_json_rejects_floats(value: object) -> None:
    assert _error_code(canonical_json, value) == "mechanics_payload_float_forbidden"


@pytest.mark.parametrize("value", [MAX_SAFE_INTEGER + 1, -(MAX_SAFE_INTEGER + 1)])
def test_canonical_json_rejects_out_of_range_integers(value: int) -> None:
    assert _error_code(canonical_json, {"n": value}) == "mechanics_payload_invalid"


def test_canonical_json_rejects_non_string_keys_and_types() -> None:
    assert _error_code(canonical_json, {1: "a"}) == "mechanics_payload_invalid"
    assert _error_code(canonical_json, {1, 2}) == "mechanics_payload_invalid"
    assert _error_code(canonical_json, object()) == "mechanics_payload_invalid"


def test_canonical_json_rejects_lone_surrogate() -> None:
    assert _error_code(canonical_json, "\ud800") == "mechanics_payload_invalid"


def test_canonical_json_size_limit_boundary() -> None:
    data = canonical_json({"a": "x" * 10})
    assert canonical_json({"a": "x" * 10}, max_bytes=len(data)) == data
    assert _error_code(canonical_json, {"a": "x" * 10}, max_bytes=len(data) - 1) == (
        "mechanics_payload_too_large"
    )


def test_canonical_json_depth_limit() -> None:
    nested: object = {}
    for _ in range(mechanics_limits.MAX_JSON_DEPTH + 2):
        nested = {"a": nested}
    assert _error_code(canonical_json, nested) == "mechanics_payload_invalid"


# ---- decode ---------------------------------------------------------------


def test_decode_canonical_json_roundtrip() -> None:
    value = {"ok": True, "effects": [{"op": "deal_damage", "amount": 3}], "derived": {}}
    assert decode_canonical_json(canonical_json(value)) == value


@pytest.mark.parametrize(
    "raw",
    [
        b'{"b":1,"a":2}',
        b'{ "ok": true }',
        b'{"ok":true}\n',
        b'{"a":"\\u0061"}',
        b'{"a":1.0}',
        b'{"a":1e3}',
        b'{"a":NaN}',
        b'{"a":Infinity}',
        b'{"a":1,"a":2}',
        b'{"a":',
        b'',
        b"\xff\xfe",
        b'{"a":9007199254740993}',
    ],
)
def test_decode_canonical_json_rejects_non_canonical_or_invalid(raw: bytes) -> None:
    with pytest.raises(MechanicsRuntimeError) as caught:
        decode_canonical_json(raw)
    assert caught.value.code in {
        "mechanics_payload_invalid",
        "mechanics_payload_float_forbidden",
    }


def test_decode_distinguishes_float_from_invalid() -> None:
    assert _error_code(decode_canonical_json, b'{"a":1.0}') == "mechanics_payload_float_forbidden"
    assert _error_code(decode_canonical_json, b'{"a":NaN}') == "mechanics_payload_invalid"
    assert _error_code(decode_canonical_json, b'{"b":1,"a":2}') == "mechanics_payload_invalid"


def test_decode_canonical_json_enforces_size_limit() -> None:
    raw = canonical_json({"a": "x" * 20})
    assert decode_canonical_json(raw, max_bytes=len(raw)) == {"a": "x" * 20}
    assert _error_code(decode_canonical_json, raw, max_bytes=len(raw) - 1) == (
        "mechanics_payload_too_large"
    )


def test_decode_rejects_non_bytes() -> None:
    assert _error_code(decode_canonical_json, '{"ok":true}') == "mechanics_payload_invalid"


# ---- envelopes -------------------------------------------------------------


def test_validate_request_accepts_the_closed_envelope() -> None:
    request = _request()
    assert validate_request(request) is request


@pytest.mark.parametrize(
    "overrides,code",
    [
        ({"api_version": API_VERSION + 1}, "mechanics_unsupported_api_version"),
        ({"api_version": True}, "mechanics_payload_invalid"),
        ({"api_version": "1"}, "mechanics_payload_invalid"),
        ({"hook": "migrate"}, "mechanics_unknown_hook"),
        ({"hook": 1}, "mechanics_unknown_hook"),
        ({"extra": 1}, "mechanics_payload_invalid"),
        ({"pack": []}, "mechanics_payload_invalid"),
        ({"context": "x"}, "mechanics_payload_invalid"),
        ({"state": None}, "mechanics_payload_invalid"),
        ({"input": 1}, "mechanics_payload_invalid"),
    ],
)
def test_validate_request_rejections(overrides: dict, code: str) -> None:
    assert _error_code(validate_request, _request(**overrides)) == code


@pytest.mark.parametrize("field", ["api_version", "hook", "pack", "context", "state", "input"])
def test_validate_request_requires_every_top_level_key(field: str) -> None:
    request = _request()
    request.pop(field)
    assert _error_code(validate_request, request) == "mechanics_payload_invalid"


def test_validate_request_rejects_non_object() -> None:
    assert _error_code(validate_request, []) == "mechanics_payload_invalid"


def test_validate_response_accepts_ok_variants() -> None:
    for response in (
        {"ok": True},
        {"ok": True, "derived": {"x": 1}},
        {"ok": True, "effects": [{"op": "heal"}], "state": [{"scope": "game"}], "view": {"t": "x"}},
        {"ok": True, "actions": [{"id": "a1"}]},
        {"ok": False, "error": {"code": "demo_failure", "message_key": "demo.fail"}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": "pack:key-1_a"}},
        {"ok": False, "error": {"code": "demo_failure"}},
    ):
        assert validate_response(response) is response


@pytest.mark.parametrize(
    "response",
    [
        [],
        {},
        {"ok": 1},
        {"ok": True, "unknown": 1},
        {"ok": True, "effects": {}},
        {"ok": True, "effects": [1]},
        {"ok": True, "effects": [{"op": "heal"}] * (mechanics_limits.MAX_EFFECTS + 1)},
        {"ok": True, "state": "x"},
        {"ok": True, "state": ["bad"]},
        {"ok": True, "state": [{"scope": "game"}] * (mechanics_limits.MAX_STATE_WRITES + 1)},
        {"ok": True, "actions": {}},
        {"ok": True, "actions": [[]]},
        {"ok": True, "actions": [{"id": "a"}] * (mechanics_limits.MAX_ACTIONS + 1)},
        {"ok": True, "derived": []},
        {"ok": True, "view": "x"},
        {"ok": False},
        {"ok": False, "error": {"code": "demo_failure"}, "extra": 1},
        {"ok": False, "error": "x"},
        {"ok": False, "error": {"code": "Demo"}},
        {"ok": False, "error": {"code": "ab"}},
        {"ok": False, "error": {"code": "demo_failure\n"}},
        {"ok": False, "error": {"code": "demo_failure", "extra": 1}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": 1}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": ""}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": "demo.fail\n"}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": "bad key"}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": "<script>"}},
        {"ok": False, "error": {"code": "demo_failure", "message_key": "a" * 129}},
    ],
)
def test_validate_response_rejections(response: object) -> None:
    assert _error_code(validate_response, response) == "mechanics_payload_invalid"


# ---- limits ----------------------------------------------------------------


def test_call_limit_defaults_and_constants() -> None:
    assert (API_VERSION, MAX_INPUT_BYTES, MAX_OUTPUT_BYTES, MEMORY_LIMIT_BYTES) == (
        1, 256 * 1024, 1024 * 1024, 16 * 1024 * 1024,
    )
    assert mechanics_limits.MAX_MODULE_BYTES == 4 * 1024 * 1024
    assert mechanics_limits.MAX_WASM_STACK_BYTES == 512 * 1024
    assert mechanics_limits.MAX_MEMORIES == 1
    assert mechanics_limits.MAX_TABLES == 4
    assert mechanics_limits.MAX_TABLE_ELEMENTS == 10_000
    assert mechanics_limits.MAX_INSTANCES == 1
    assert mechanics_limits.MAX_RNG_CALLS_PER_EXEC == 1024
    assert mechanics_limits.MAX_STATE_WRITES == 32
    assert DEFAULT_FUEL_PER_CALL == FUEL_MAX == 10_000_000
    assert DEFAULT_TIMEOUT_MS == TIMEOUT_MAX == 250
    assert MechanicsCallLimits() == MechanicsCallLimits(DEFAULT_FUEL_PER_CALL, DEFAULT_TIMEOUT_MS)


def test_clamp_call_limits_only_lowers_or_seats_in_range() -> None:
    assert clamp_call_limits(None) == MechanicsCallLimits(FUEL_MAX, TIMEOUT_MAX)
    assert clamp_call_limits(MechanicsCallLimits(1, 1)) == MechanicsCallLimits(FUEL_MIN, TIMEOUT_MIN)
    assert clamp_call_limits(MechanicsCallLimits(10 ** 12, 10 ** 6)) == MechanicsCallLimits(
        FUEL_MAX, TIMEOUT_MAX,
    )
    middle = MechanicsCallLimits(50_000, 50)
    assert clamp_call_limits(middle) == middle


# ---- diagnostics registry and AST guard -----------------------------------


def test_runtime_diagnostics_registry_has_the_eighteen_codes() -> None:
    expected = {
        "mechanics_unsupported_api_version",
        "mechanics_unknown_hook",
        "mechanics_unknown_capability",
        "mechanics_entry_missing",
        "mechanics_digest_mismatch",
        "mechanics_host_unavailable",
        "mechanics_import_forbidden",
        "mechanics_payload_invalid",
        "mechanics_payload_too_large",
        "mechanics_payload_float_forbidden",
        "mechanics_fuel_exhausted",
        "mechanics_timeout",
        "mechanics_guest_error",
        "mechanics_rng_mismatch",
        "mechanics_effect_unsupported",
        "mechanics_effect_rejected",
        "mechanics_state_too_large",
        "mechanics_state_version_mismatch",
    }
    assert set(MECHANICS_RUNTIME_DIAGNOSTICS) == expected
    assert len(MECHANICS_RUNTIME_DIAGNOSTIC_CODES) == 18
    assert MECHANICS_RUNTIME_DIAGNOSTIC_CODES == tuple(MECHANICS_RUNTIME_DIAGNOSTICS)
    for code, summary in MECHANICS_RUNTIME_DIAGNOSTICS.items():
        assert code == code.lower() and code.startswith("mechanics_")
        assert isinstance(summary, str) and summary.strip()


def test_error_keeps_code_detail_and_guest_fields() -> None:
    error = MechanicsRuntimeError(
        "mechanics_guest_error",
        "guest failed",
        guest_code="demo_failed",
        guest_message_key="demo.failed",
    )
    assert error.code == "mechanics_guest_error"
    assert error.guest_code == "demo_failed"
    assert error.guest_message_key == "demo.failed"
    assert str(error) == "mechanics_guest_error: guest failed"
    bare = MechanicsRuntimeError("mechanics_host_unavailable")
    assert str(bare) == "mechanics_host_unavailable"


def test_mechanics_raises_declare_registered_codes() -> None:
    source_by_file = {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(MECHANICS_DIR.glob("*.py"))
    }

    class _CallGuard(ast.NodeVisitor):
        def __init__(self) -> None:
            self.checked = 0
            self.violations: list[str] = []

        def visit_Call(self, node: ast.Call) -> None:
            func = node.func
            if isinstance(func, ast.Name) and func.id == "MechanicsRuntimeError":
                self.checked += 1
                code_node = node.args[0] if node.args else None
                if code_node is None:
                    for keyword in node.keywords:
                        if keyword.arg == "code":
                            code_node = keyword.value
                if isinstance(code_node, ast.Constant) and isinstance(code_node.value, str):
                    if code_node.value not in MECHANICS_RUNTIME_DIAGNOSTICS:
                        self.violations.append(
                            f"unregistered code {code_node.value!r} at line {node.lineno}"
                        )
                else:
                    self.violations.append(
                        f"code must be a registered literal at line {node.lineno}"
                    )
            self.generic_visit(node)

    total = 0
    for name, source in source_by_file.items():
        guard = _CallGuard()
        guard.visit(ast.parse(source))
        total += guard.checked
        assert not guard.violations, f"{name}: {guard.violations}"
    assert total >= 15


# ---- RNG ledger (pure logic) ----------------------------------------------


def test_rng_ledger_records_receipts_with_default_supplier() -> None:
    ledger = RngLedger()
    first = ledger.roll(1, 20)
    second = ledger.roll(2, 6)
    assert first == default_rng_value(1, 20, 0) == 12
    assert second == default_rng_value(2, 6, 1) == 2
    assert ledger.receipts == (
        {"stream": 1, "sides": 20, "value": 12, "counter": 0},
        {"stream": 2, "sides": 6, "value": 2, "counter": 1},
    )
    assert ledger.error is None


@pytest.mark.parametrize(
    "stream,sides",
    [(0, 20), (17, 20), (1, 1), (1, 1001), (-1, 6)],
)
def test_rng_ledger_rejects_out_of_range_arguments(stream: int, sides: int) -> None:
    ledger = RngLedger()
    assert ledger.roll(stream, sides) == 0
    assert ledger.error is not None
    assert ledger.error.code == "mechanics_guest_error"
    # The first failure wins; later calls do not overwrite the recorded error.
    ledger.roll(1, 20)
    assert ledger.error.code == "mechanics_guest_error"
    assert ledger.receipts == ()


def test_rng_ledger_rejects_out_of_range_supplier_value() -> None:
    ledger = RngLedger(supplier=lambda stream, sides, counter: sides + 1)
    assert ledger.roll(1, 20) == 0
    assert ledger.error is not None and ledger.error.code == "mechanics_guest_error"
    assert ledger.receipts == ()


def test_rng_ledger_replays_recorded_receipts() -> None:
    recorded = (
        {"stream": 1, "sides": 20, "value": 12, "counter": 0},
        {"stream": 2, "sides": 6, "value": 2, "counter": 1},
    )
    ledger = RngLedger(recorded=recorded)
    assert ledger.roll(1, 20) == 12
    assert ledger.roll(2, 6) == 2
    assert ledger.receipts == recorded
    assert ledger.error is None


def test_rng_ledger_replay_mismatch_fails_closed() -> None:
    recorded = ({"stream": 1, "sides": 20, "value": 12, "counter": 0},)
    ledger = RngLedger(recorded=recorded)
    assert ledger.roll(1, 6) == 0
    assert ledger.error is not None and ledger.error.code == "mechanics_rng_mismatch"

    more = RngLedger(recorded=recorded)
    assert more.roll(1, 20) == 12
    assert more.roll(2, 6) == 0
    assert more.error is not None and more.error.code == "mechanics_rng_mismatch"


@pytest.mark.parametrize("bad_value", [0, 21, "12", True])
def test_rng_ledger_replay_rejects_corrupt_recorded_value(bad_value: object) -> None:
    ledger = RngLedger(recorded=({"stream": 1, "sides": 20, "value": bad_value, "counter": 0},))
    assert ledger.roll(1, 20) == 0
    assert ledger.error is not None and ledger.error.code == "mechanics_rng_mismatch"


def test_rng_ledger_replay_empty_recorded_rejects_any_roll() -> None:
    ledger = RngLedger(recorded=())
    assert ledger.roll(1, 20) == 0
    assert ledger.error is not None and ledger.error.code == "mechanics_rng_mismatch"

    unused = RngLedger(recorded=())
    unused.verify_complete()


def test_rng_ledger_verify_complete_rejects_unconsumed_receipts() -> None:
    recorded = (
        {"stream": 1, "sides": 20, "value": 12, "counter": 0},
        {"stream": 2, "sides": 6, "value": 2, "counter": 1},
    )
    ledger = RngLedger(recorded=recorded)
    assert ledger.roll(1, 20) == 12
    assert _error_code(ledger.verify_complete) == "mechanics_rng_mismatch"
    assert ledger.error is not None and ledger.error.code == "mechanics_rng_mismatch"


def test_rng_ledger_enforces_max_calls() -> None:
    ledger = RngLedger(max_calls=2)
    assert ledger.roll(1, 20) > 0
    assert ledger.roll(1, 20) > 0
    assert ledger.roll(1, 20) == 0
    assert ledger.error is not None and ledger.error.code == "mechanics_guest_error"
    assert len(ledger.receipts) == 2
    assert _error_code(ledger.verify_complete) == "mechanics_guest_error"


@pytest.mark.parametrize(
    "receipt",
    [
        {"stream": True, "sides": 20, "value": 12, "counter": 0},
        {"stream": 1, "sides": True, "value": 1, "counter": 0},
        {"stream": 1, "sides": 20, "value": 12, "counter": False},
        {"stream": 1, "sides": 20, "value": True, "counter": 0},
    ],
)
def test_rng_ledger_replay_rejects_bool_fields_in_receipt(receipt: dict[str, object]) -> None:
    ledger = RngLedger(recorded=(receipt,))
    assert ledger.roll(1, 20) == 0
    assert ledger.error is not None and ledger.error.code == "mechanics_rng_mismatch"


def test_rng_ledger_rejects_bool_arguments() -> None:
    ledger = RngLedger()
    assert ledger.roll(True, 20) == 0  # type: ignore[arg-type]
    assert ledger.error is not None and ledger.error.code == "mechanics_guest_error"


# ---- optional dependency gate ---------------------------------------------


def test_missing_wasmtime_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "wasmtime", None)
    assert wasmtime_available() is False
    assert _error_code(execute_guest, b"", _request()) == "mechanics_host_unavailable"


def test_wasmtime_available_reflects_importability() -> None:
    available = wasmtime_available()
    if "wasmtime" in sys.modules and sys.modules["wasmtime"] is None:
        assert available is False
    else:
        assert isinstance(available, bool)
