"""Effect envelope batch validation against a runtime enable matrix (ABI v1 §7).

The host validates the whole batch before any effect is applied: op membership
is checked against the bound runtime's enabled subset, every ``target`` must be
a valid ``ContentRef`` that the caller's resolver accepts (exists, owned, and
visible to the acting viewer), and each op's parameters are validated by the
runtime's validator.  Any failure rejects the entire batch so a call can never
apply a partial effect list.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from src.content_modules.refs import ContentRef, ContentRefError, parse_content_ref

from .diagnostics import MechanicsRuntimeError
from .limits import MAX_EFFECTS

BASE_EFFECT_FIELDS = frozenset({"op", "target"})
# Actor-target kinds that are not content catalog kinds but are valid effect
# targets for a bound runtime (a pack's own player/companion/summon actors).
ACTOR_TARGET_KINDS = frozenset({"player", "companion", "summon", "enemy"})
TargetResolver = Callable[[ContentRef], bool]
EffectValidator = Callable[[Mapping[str, Any]], Mapping[str, Any]]


@dataclass(frozen=True, slots=True)
class EffectMatrix:
    """Enabled effect ops for one bound runtime.

    ``validators[op]`` receives the raw effect mapping (including ``op`` and
    ``target``) and returns a mapping of validated parameters (without ``op``
    or ``target``), or raises ``ValueError`` to reject the effect.
    """

    runtime_id: str
    validators: Mapping[str, EffectValidator]

    @property
    def enabled_ops(self) -> tuple[str, ...]:
        return tuple(sorted(self.validators))

    def supports(self, op: str) -> bool:
        return op in self.validators


def _rejected(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_effect_rejected", detail)


def check_effect_fields(
    effect: Mapping[str, Any],
    *,
    required: frozenset[str],
    optional: frozenset[str] = frozenset(),
) -> None:
    """Shared closed-field helper for runtime op validators."""

    allowed = BASE_EFFECT_FIELDS | required | optional
    unknown = sorted(set(effect) - allowed)
    if unknown:
        raise ValueError(f"effect has unknown fields: {', '.join(unknown)}")
    missing = sorted(required - set(effect))
    if missing:
        raise ValueError(f"effect is missing fields: {', '.join(missing)}")


def _normalise_target(ref: ContentRef) -> dict[str, str]:
    return {"source": ref.source, "kind": ref.kind, "id": ref.id}


def validate_effect_batch(
    raw_effects: Any,
    *,
    matrix: EffectMatrix,
    target_resolver: TargetResolver,
    default_source: str,
    max_effects: int = MAX_EFFECTS,
) -> tuple[dict[str, Any], ...]:
    """Validate ``response.effects`` as one all-or-nothing batch."""

    if raw_effects is None:
        return ()
    if not isinstance(raw_effects, list):
        raise _rejected("effects must be an array")
    if len(raw_effects) > max_effects:
        raise _rejected(f"effect batch exceeds the {max_effects} effect limit")
    validated: list[dict[str, Any]] = []
    for index, effect in enumerate(raw_effects):
        if not isinstance(effect, Mapping):
            raise _rejected(f"effect #{index} must be an object")
        op = effect.get("op")
        if not isinstance(op, str) or not op:
            raise _rejected(f"effect #{index} has no valid op")
        if not matrix.supports(op):
            raise MechanicsRuntimeError(
                "mechanics_effect_unsupported",
                f"effect op {op!r} is not enabled for runtime {matrix.runtime_id!r}",
            )
        raw_target = effect.get("target")
        try:
            ref = parse_content_ref(
                raw_target, default_source=default_source, extra_kinds=ACTOR_TARGET_KINDS,
            )
        except ContentRefError as exc:
            raise _rejected(f"effect #{index} target is not a valid content reference") from exc
        try:
            allowed_target = bool(target_resolver(ref))
        except MechanicsRuntimeError:
            raise
        except Exception as exc:
            raise _rejected(f"effect #{index} target resolver failed") from exc
        if not allowed_target:
            raise _rejected(f"effect #{index} target is unknown, unowned or not visible")
        validator = matrix.validators[op]
        try:
            params = validator(effect)
        except MechanicsRuntimeError:
            raise
        except ValueError as exc:
            raise _rejected(f"effect #{index} ({op}) rejected: {exc}") from exc
        if not isinstance(params, Mapping):
            raise _rejected(f"effect #{index} ({op}) validator returned invalid params")
        normalised = {str(key): deepcopy(value) for key, value in params.items()}
        if BASE_EFFECT_FIELDS & set(normalised):
            raise _rejected(f"effect #{index} ({op}) validator returned reserved fields")
        validated.append(
            {
                **normalised,
                "op": op,
                "target": _normalise_target(ref),
            }
        )
    return tuple(validated)


__all__ = [
    "ACTOR_TARGET_KINDS",
    "BASE_EFFECT_FIELDS",
    "EffectMatrix",
    "EffectValidator",
    "TargetResolver",
    "check_effect_fields",
    "validate_effect_batch",
]
