"""Controller principals and principal-bound knowledge contexts (A06).

Language-neutral public contract shared by independent controller domains
(such as a seat-proxy controller and an encounter controller).  The generic
layer only knows opaque ``actor_ref`` strings and caller-declared ``domain``
labels; it never inspects actor-id prefixes and knows nothing about a
ruleset's actors, budgets or windows.

Core rules (02.1, 05.4):
- A ``ControllerPrincipal`` belongs to exactly one control ``domain``; two
  principals with different permissions are distinct principals, never one
  merged identity that can act on both domains.
- A ``ControlledActorContext`` binds ``principal_id``, ``domain``,
  ``actor_ref`` and a knowledge-limited ``facts`` payload together with the
  deterministic fences (``run_id``, ``combat_revision``, ``controller_epoch``,
  ``config_fingerprint`` and optional ``seat_control_revision``).  Contexts
  are derived data and are never stored in canonical state.
- Submission accepts only ``choice_id`` from the caller and resolves the
  server-rebuilt, server-validated candidate for that id through the
  authoritative ``resolve_intent`` callback; callers never supply mechanics
  fields, damage, targets or ``submitted_by`` overrides.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Protocol, Sequence, runtime_checkable

from src.engine.decision_control import DecisionContractError

CONTEXT_SCHEMA_VERSION = 1

_FENCE_FIELDS: tuple[tuple[str, str], ...] = (
    ("run_id", "run_changed"),
    ("config_fingerprint", "config_changed"),
    ("combat_revision", "stale_revision"),
    ("controller_epoch", "stale_epoch"),
)


def _require(condition: bool, code: str, message: str = "") -> None:
    if not condition:
        raise DecisionContractError(code, message)


@dataclass(frozen=True)
class ControllerPrincipal:
    """One controller identity scoped to one control domain."""

    principal_id: str
    domain: str
    subject_id: str
    permissions: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        for value in (self.principal_id, self.domain, self.subject_id):
            _require(
                isinstance(value, str) and bool(value.strip()), "invalid_principal",
            )
        _require(
            isinstance(self.permissions, tuple) and all(
                isinstance(item, str) and bool(item.strip())
                for item in self.permissions
            ),
            "invalid_principal", "permissions",
        )


def make_principal(
    *, principal_id: str, domain: str, subject_id: str,
    permissions: Sequence[str] = (),
) -> ControllerPrincipal:
    return ControllerPrincipal(
        principal_id=principal_id, domain=domain, subject_id=subject_id,
        permissions=tuple(permissions),
    )


def _int_field(value: Any, label: str, *, minimum: int = 0) -> int:
    _require(
        isinstance(value, int) and not isinstance(value, bool) and value >= minimum,
        f"invalid_{label}",
    )
    return int(value)


def build_context(
    *,
    principal: ControllerPrincipal,
    actor_ref: str,
    knowledge_scope: str,
    run_id: str,
    combat_revision: int,
    controller_epoch: int,
    config_fingerprint: str,
    seat_control_revision: int | None = None,
    facts: Mapping[str, Any],
) -> dict[str, Any]:
    """Assemble a validated ``ControlledActorContext`` (plain JSON data)."""

    _require(isinstance(principal, ControllerPrincipal), "invalid_principal")
    _require(isinstance(actor_ref, str) and bool(actor_ref.strip()), "invalid_actor_ref")
    _require(
        isinstance(knowledge_scope, str) and bool(knowledge_scope.strip()),
        "invalid_knowledge_scope",
    )
    _require(isinstance(run_id, str) and bool(run_id.strip()), "invalid_run_id")
    _require(
        isinstance(config_fingerprint, str) and bool(config_fingerprint),
        "invalid_config_fingerprint",
    )
    _require(isinstance(facts, Mapping), "invalid_context_facts")
    assert isinstance(facts, Mapping)
    seat_rev: int | None = None
    if seat_control_revision is not None:
        seat_rev = _int_field(seat_control_revision, "seat_control_revision")
    return {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "principal_id": principal.principal_id,
        "domain": principal.domain,
        "actor_ref": actor_ref,
        "knowledge_scope": knowledge_scope,
        "run_id": run_id,
        "combat_revision": _int_field(combat_revision, "combat_revision"),
        "controller_epoch": _int_field(controller_epoch, "controller_epoch", minimum=1),
        "config_fingerprint": config_fingerprint,
        "seat_control_revision": seat_rev,
        "facts": deepcopy(dict(facts)),
    }


def validate_context_binding(
    context: Mapping[str, Any], principal: ControllerPrincipal, actor_ref: str,
) -> None:
    """Ensure the context was issued for exactly this principal/domain/actor."""

    _require(isinstance(context, Mapping), "invalid_controlled_context")
    _require(
        context.get("schema_version") == CONTEXT_SCHEMA_VERSION
        and isinstance(context.get("schema_version"), int)
        and not isinstance(context.get("schema_version"), bool),
        "invalid_controlled_context",
    )
    _require(
        context.get("principal_id") == principal.principal_id,
        "principal_context_mismatch",
    )
    _require(context.get("domain") == principal.domain, "actor_domain_violation")
    _require(context.get("actor_ref") == actor_ref, "actor_context_mismatch")


def fence_mismatches(
    context: Mapping[str, Any], current: Mapping[str, Any],
) -> tuple[str, ...]:
    """Ordered deterministic fence codes on which two contexts disagree."""

    mismatches = [
        code for key, code in _FENCE_FIELDS
        if context.get(key) != current.get(key)
    ]
    if (context.get("seat_control_revision") is not None
            or current.get("seat_control_revision") is not None) and (
        context.get("seat_control_revision") != current.get("seat_control_revision")
    ):
        mismatches.append("seat_control_changed")
    return tuple(mismatches)


@runtime_checkable
class DecisionControllerSubject(Protocol):
    """Common public surface shared by independent domain adapters."""

    principal: ControllerPrincipal

    def controls_actor(self, instance: Any, actor_ref: str) -> bool: ...

    def context_view(
        self, instance: Any, actor_ref: str, *,
        controller_epoch: int = 1, config_fingerprint: str = "",
    ) -> dict[str, Any]: ...

    def choices(
        self, instance: Any, actor_ref: str,
    ) -> list[dict[str, Any]]: ...

    def submit_choice(
        self, instance: Any, actor_ref: str, *,
        context: Mapping[str, Any], choice_id: str,
        controller_epoch: int = 1, config_fingerprint: str = "", rng: Any,
    ) -> dict[str, Any]: ...


def submit_validated_choice(
    *,
    instance: Any,
    adapter: Any,
    actor_ref: str,
    context: Mapping[str, Any],
    choice_id: str,
    controller_epoch: int,
    config_fingerprint: str,
    candidates: Sequence[tuple[str, Mapping[str, Any]]],
    resolve_intent: Callable[[dict[str, Any]], dict[str, Any]],
) -> dict[str, Any]:
    """Resolve a server-validated candidate by ``choice_id`` only.

    Checks context ownership and live fences first, then resolves the copied
    server candidate (never caller-supplied intent fields) via the
    authoritative ``resolve_intent`` callback.  Returns the resolution result
    to the caller, which owns persistence / ``apply_batch`` transactionally.
    """

    validate_context_binding(context, adapter.principal, actor_ref)
    _require(
        isinstance(choice_id, str) and bool(choice_id), "invalid_choice_id",
    )
    current = adapter.context_view(
        instance, actor_ref, controller_epoch=controller_epoch,
        config_fingerprint=config_fingerprint,
    )
    mismatches = fence_mismatches(context, current)
    _require(not mismatches, mismatches[0] if mismatches else "stale_plan")
    selected: Mapping[str, Any] | None = None
    for candidate_id, intent in candidates:
        if candidate_id == choice_id:
            selected = intent
            break
    _require(selected is not None, "invalid_choice_id", choice_id)
    assert selected is not None
    expected_digests = context.get("choice_digests")
    if expected_digests is not None:
        _require(isinstance(expected_digests, Mapping), "stale_choice_set")
        current_digests = [
            (candidate_id, choice_intent_digest(row))
            for candidate_id, row in candidates
        ]
        expected_set_digest = context.get("choice_set_digest")
        if expected_set_digest is not None:
            _require(
                expected_set_digest == _set_digest(current_digests),
                "stale_choice_set",
            )
        digest_map = dict(current_digests)
        _require(
            expected_digests.get(choice_id) == digest_map.get(choice_id),
            "intent_digest_mismatch",
        )
    return resolve_intent(deepcopy(dict(selected)))


def choice_intent_digest(intent: Mapping[str, Any]) -> str:
    """Deterministic digest of one server candidate (excluding transport id)."""

    body = {key: value for key, value in dict(intent).items() if key != "intent_id"}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _set_digest(pairs: Sequence[tuple[str, str]]) -> str:
    text = "\n".join(f"{cid}:{digest}" for cid, digest in pairs)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def candidate_choice_digests(
    candidates: Sequence[tuple[str, Mapping[str, Any]]],
) -> tuple[dict[str, str], str]:
    """Return per-choice digests and the ordered candidate-set digest."""

    pairs = [(cid, choice_intent_digest(row)) for cid, row in candidates]
    return {cid: digest for cid, digest in pairs}, _set_digest(pairs)
