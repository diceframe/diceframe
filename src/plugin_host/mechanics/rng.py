"""Host-side ``df.rng_i32`` callback and receipt ledger (ABI v1 §8).

The callback is the only host import a guest may link.  Every call is recorded
with ``(stream, sides, value, counter)`` so the same action can be replayed
without re-rolling; a replay whose requested parameters or call count differ
from the recorded receipts fails closed with ``mechanics_rng_mismatch``.

The default value supplier is a deterministic placeholder for L3a runtime
tests; real seeded game RNG and persisted receipts arrive in L3b.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from .diagnostics import MechanicsRuntimeError
from .limits import RNG_SIDES_MAX, RNG_SIDES_MIN, RNG_STREAM_MAX, RNG_STREAM_MIN

RngSupplier = Callable[[int, int, int], int]


def default_rng_value(stream: int, sides: int, counter: int) -> int:
    """Deterministic synthetic value in ``[1, sides]`` (L3a placeholder only)."""

    return ((stream * 31 + counter * 17) % sides) + 1


class RngLedger:
    """Records one call's RNG receipts or replays previously recorded receipts."""

    def __init__(
        self,
        *,
        recorded: Sequence[Mapping[str, Any]] = (),
        supplier: RngSupplier | None = None,
    ) -> None:
        self._recorded: list[dict[str, Any]] = [dict(item) for item in recorded]
        self._supplier: RngSupplier = supplier or default_rng_value
        self._receipts: list[dict[str, Any]] = []
        self._replaying = bool(self._recorded)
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

    def roll(self, stream: int, sides: int) -> int:
        """Serve one ``df.rng_i32(stream, sides)`` call or record the failure."""

        if self._error is not None:
            return 0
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
        if self._replaying:
            if counter >= len(self._recorded):
                return self._fail(
                    MechanicsRuntimeError(
                        "mechanics_rng_mismatch",
                        "replay requested more RNG calls than recorded",
                    )
                )
            receipt = self._recorded[counter]
            if (
                receipt.get("stream") != stream_value
                or receipt.get("sides") != sides_value
                or receipt.get("counter") != counter
            ):
                return self._fail(
                    MechanicsRuntimeError(
                        "mechanics_rng_mismatch",
                        "replay RNG arguments differ from the recorded receipt",
                    )
                )
            value = receipt.get("value")
            if not isinstance(value, int) or isinstance(value, bool) or not (
                1 <= value <= sides_value
            ):
                return self._fail(
                    MechanicsRuntimeError(
                        "mechanics_rng_mismatch",
                        "recorded RNG receipt value is invalid",
                    )
                )
            self._receipts.append(dict(receipt))
            return int(value)
        value = int(self._supplier(stream_value, sides_value, counter))
        if not 1 <= value <= sides_value:
            return self._fail(
                MechanicsRuntimeError(
                    "mechanics_guest_error",
                    "RNG supplier returned a value outside [1, sides]",
                )
            )
        self._receipts.append(
            {
                "stream": stream_value,
                "sides": sides_value,
                "value": value,
                "counter": counter,
            }
        )
        return value


__all__ = ["RngLedger", "RngSupplier", "default_rng_value"]
