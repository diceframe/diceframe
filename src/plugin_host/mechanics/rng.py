"""Host-side ``df.rng_i32`` callback and receipt ledger (ABI v1 §8).

The callback is the only host import a guest may link.  Every call is recorded
with ``(stream, sides, value, counter)`` so the same action can be replayed
without re-rolling; a replay whose requested parameters or call count differ
from the recorded receipts fails closed with ``mechanics_rng_mismatch``.

The default value supplier is a deterministic placeholder for L3a runtime
tests; real seeded game RNG and persisted receipts arrive in L3b.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeGuard

from .diagnostics import MechanicsRuntimeError
from .limits import (
    MAX_RNG_CALLS_PER_EXEC,
    RNG_SIDES_MAX,
    RNG_SIDES_MIN,
    RNG_STREAM_MAX,
    RNG_STREAM_MIN,
)

RngSupplier = Callable[[int, int, int], int]


def _is_strict_int(value: Any) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def default_rng_value(stream: int, sides: int, counter: int) -> int:
    """Deterministic synthetic value in ``[1, sides]`` (L3a placeholder only)."""

    return ((stream * 31 + counter * 17) % sides) + 1


def seeded_rng_supplier(seed_material: str, scope_key: str) -> RngSupplier:
    """Deterministic HMAC-SHA256 supplier for one game seed and action scope.

    Each ``(stream, sides, counter)`` draws from
    ``HMAC-SHA256(seed_material, "<scope>:<stream>:<sides>:<counter>:<attempt>")``
    and rejection-samples the first 64 bits into ``[1, sides]``.  The output
    depends only on the inputs (stdlib hash, no process salt), so the same
    state, seed and parameters yield the same values across processes.
    """

    key = str(seed_material).encode("utf-8")
    scope = str(scope_key)
    if not key:
        raise ValueError("seed_material must be a non-empty string")

    def supply(stream: int, sides: int, counter: int) -> int:
        if not RNG_SIDES_MIN <= int(sides) <= RNG_SIDES_MAX or int(sides) < 1:
            raise ValueError("sides out of range")
        sides_value = int(sides)
        limit = (1 << 64) - ((1 << 64) % sides_value)
        attempt = 0
        while True:
            message = f"{scope}:{int(stream)}:{sides_value}:{int(counter)}:{attempt}".encode("utf-8")
            digest = hmac.new(key, message, hashlib.sha256).digest()
            raw = int.from_bytes(digest[:8], "big")
            if raw < limit:
                return raw % sides_value + 1
            attempt += 1

    return supply


class RngLedger:
    """Records one call's RNG receipts or replays previously recorded receipts."""

    def __init__(
        self,
        *,
        recorded: Sequence[Mapping[str, Any]] | None = None,
        supplier: RngSupplier | None = None,
        max_calls: int = MAX_RNG_CALLS_PER_EXEC,
    ) -> None:
        if not _is_strict_int(max_calls) or max_calls < 0:
            raise ValueError("max_calls must be a non-negative integer")
        self._recorded: list[dict[str, Any]] = (
            [dict(item) for item in recorded] if recorded is not None else []
        )
        self._supplier: RngSupplier = supplier or default_rng_value
        self._max_calls = max_calls
        self._receipts: list[dict[str, Any]] = []
        self._replaying = recorded is not None
        self._error: MechanicsRuntimeError | None = None

    @property
    def receipts(self) -> tuple[dict[str, Any], ...]:
        return tuple(dict(item) for item in self._receipts)

    @property
    def error(self) -> MechanicsRuntimeError | None:
        return self._error

    def _fail(self, error: MechanicsRuntimeError) -> int:
        if self._error is None:
            self._error = error
        return 0

    def verify_complete(self) -> None:
        """Fail closed if a deferred error occurred or replay left receipts unused."""

        if self._error is not None:
            raise self._error
        if self._replaying and len(self._receipts) != len(self._recorded):
            error = MechanicsRuntimeError(
                "mechanics_rng_mismatch",
                "replay consumed fewer RNG receipts than recorded",
            )
            self._fail(error)
            raise error

    def roll(self, stream: int, sides: int) -> int:
        """Serve one ``df.rng_i32(stream, sides)`` call or record the failure."""

        if self._error is not None:
            return 0
        if not _is_strict_int(stream) or not _is_strict_int(sides):
            return self._fail(
                MechanicsRuntimeError(
                    "mechanics_guest_error",
                    "df.rng_i32 called with non-integer arguments",
                )
            )
        stream_value = int(stream)
        sides_value = int(sides)
        if not (RNG_STREAM_MIN <= stream_value <= RNG_STREAM_MAX) or not (
            RNG_SIDES_MIN <= sides_value <= RNG_SIDES_MAX
        ):
            return self._fail(
                MechanicsRuntimeError(
                    "mechanics_guest_error",
                    "df.rng_i32 called with out-of-range arguments",
                )
            )
        counter = len(self._receipts)
        if counter >= self._max_calls:
            return self._fail(
                MechanicsRuntimeError(
                    "mechanics_guest_error",
                    "df.rng_i32 exceeded the per-call limit",
                )
            )
        if self._replaying:
            if counter >= len(self._recorded):
                return self._fail(
                    MechanicsRuntimeError(
                        "mechanics_rng_mismatch",
                        "replay requested more RNG calls than recorded",
                    )
                )
            receipt = self._recorded[counter]
            rec_stream = receipt.get("stream")
            rec_sides = receipt.get("sides")
            rec_counter = receipt.get("counter")
            if (
                not _is_strict_int(rec_stream)
                or not _is_strict_int(rec_sides)
                or not _is_strict_int(rec_counter)
                or rec_stream != stream_value
                or rec_sides != sides_value
                or rec_counter != counter
            ):
                return self._fail(
                    MechanicsRuntimeError(
                        "mechanics_rng_mismatch",
                        "replay RNG arguments differ from the recorded receipt",
                    )
                )
            value = receipt.get("value")
            if not _is_strict_int(value) or not (1 <= value <= sides_value):
                return self._fail(
                    MechanicsRuntimeError(
                        "mechanics_rng_mismatch",
                        "recorded RNG receipt value is invalid",
                    )
                )
            self._receipts.append(dict(receipt))
            return int(value)
        raw_value = self._supplier(stream_value, sides_value, counter)
        if not _is_strict_int(raw_value) or not (1 <= raw_value <= sides_value):
            return self._fail(
                MechanicsRuntimeError(
                    "mechanics_guest_error",
                    "RNG supplier returned a value outside [1, sides]",
                )
            )
        value = int(raw_value)
        self._receipts.append(
            {
                "stream": stream_value,
                "sides": sides_value,
                "value": value,
                "counter": counter,
            }
        )
        return value


__all__ = ["RngLedger", "RngSupplier", "default_rng_value", "seeded_rng_supplier"]
