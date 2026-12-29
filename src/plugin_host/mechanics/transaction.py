"""One mechanics action executed over a staged game transaction (ABI v1 §10).

``run_mechanics_action`` ties the L3a executor to host state:

1. load and verify pack state (version + digest);
2. build a trimmed canonical snapshot for the hook and viewer;
3. return recorded results for a repeated ``action_id`` without running the
   guest again, or fail closed when the same id carries a different request;
4. run the guest, validate effects as one atomic batch and pack-state updates;
5. enforce per-action and per-round aggregate budgets;
6. commit effects + pack state + action record + budget counters inside one
   ``StagedGameTransaction`` so any failure leaves the live instance untouched.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

from src.engine.staged_transaction import StagedGameTransaction

from ..mechanics_manifest import MECHANICS_HOOKS
from .budget import (
    BudgetUsage,
    MechanicsBudgetLimits,
    check_action_usage,
    check_round_usage,
    elapsed_to_ms,
    precheck_usage,
    read_action_usage,
    read_instance_round_usage,
    read_round_usage,
    write_action_usage,
    write_round_usage,
)
from .diagnostics import MechanicsRuntimeError
from .effects import EffectMatrix, TargetResolver, validate_effect_batch
from .idempotency import (
    ActionRecord,
    action_request_digest,
    read_action_record,
    write_action_record,
)
from .limits import MechanicsCallLimits
from .payload import (
    validate_hook_response_fields,
    validate_request,
    validate_response,
)
from .rng import RngLedger, RngSupplier
from .runtime import execute_guest
from .snapshot import EntityResolver, build_canonical_state
from .state import (
    apply_state_updates,
    contribution_slot,
    load_pack_state,
    mechanics_root,
    pack_state_digest,
    write_pack_state,
)

EffectApplier = Callable[[Any, Mapping[str, Any]], None]

ACTION_ID_REQUIRED_HOOKS = frozenset({"resolve", "on_event"})
READONLY_HOOKS = frozenset({"derive", "available_actions"})
WRITE_HOOKS = frozenset({"resolve", "on_event"})


@dataclass(frozen=True, slots=True)
class MechanicsContribution:
    """Identity and manifest facts for one validated ``mechanics`` contribution."""

    plugin_id: str
    contribution_id: str
    version: str = "1.0.0"
    digest: str = ""
    capabilities: tuple[str, ...] = ("rng", "state")
    state_schema_version: int = 1
    limits: MechanicsCallLimits | None = None


@dataclass(frozen=True, slots=True)
class MechanicsActionContext:
    """Caller-supplied identity of the action being resolved."""

    subject_ref: str = ""
    action_id: str = ""
    viewer_is_gm: bool = False
    round_index: int = 0
    turn_index: int = 0
    locale: str = "en"
    target_refs: tuple[str, ...] = ()
    extra: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class MechanicsActionAdmission:
    """Ruleset-owned answer to "may this requester act, and as which actor?"."""

    actor_ref: str = ""
    error_code: str = ""
    error_detail: str = ""


@dataclass(frozen=True, slots=True)
class MechanicsActionOutcome:
    """Validated result of one mechanics call."""

    response: Mapping[str, Any]
    rng_receipts: tuple[dict[str, Any], ...]
    effects: tuple[dict[str, Any], ...]
    scopes: Mapping[str, Any]
    state_digest: str
    fuel_used: int
    replayed: bool


@dataclass(frozen=True, slots=True)
class MechanicsReadonlyOutcome:
    """Validated result of one read-only hook call (no state or record writes)."""

    response: Mapping[str, Any]
    fuel_used: int
    elapsed_ms: float


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def build_action_request(
    contribution: MechanicsContribution,
    *,
    hook: str,
    context: MechanicsActionContext,
    canonical: Mapping[str, Any],
    pack_scopes: Mapping[str, Any],
    input_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Assemble the closed ABI request envelope for one call."""

    context_payload: dict[str, Any] = {
        "locale": context.locale,
        "round": int(context.round_index),
        "turn_index": int(context.turn_index),
        **dict(context.extra),
        "action_id": context.action_id,
        "actor": {"ref": context.subject_ref},
    }
    request = {
        "api_version": 1,
        "hook": hook,
        "pack": {
            "id": contribution.plugin_id,
            "contribution": contribution.contribution_id,
            "version": contribution.version,
            "digest": contribution.digest,
        },
        "context": context_payload,
        "state": {
            "canonical": deepcopy(dict(canonical)),
            "pack": {scope: deepcopy(pack_scopes[scope]) for scope in sorted(pack_scopes)},
        },
        "input": deepcopy(dict(input_payload)),
    }
    validate_request(request)
    return request


def _attach_usage(exc: MechanicsRuntimeError, fuel_used: int, elapsed_ms: int) -> None:
    """Expose the consumed budget on a failed call for caller-side charging."""

    try:
        setattr(exc, "mechanics_fuel_used", int(fuel_used))
        setattr(exc, "mechanics_elapsed_ms", int(elapsed_ms))
    except Exception:  # pragma: no cover - defensive for exotic exceptions
        pass


def run_mechanics_action(
    instance: Any,
    contribution: MechanicsContribution,
    wasm_bytes: bytes,
    *,
    hook: str,
    context: MechanicsActionContext,
    input_payload: Mapping[str, Any] | None = None,
    matrix: EffectMatrix,
    target_resolver: TargetResolver,
    effect_applier: EffectApplier | None = None,
    budget_limits: MechanicsBudgetLimits | None = None,
    rng_supplier: RngSupplier | None = None,
    rng_scope_key: str = "",
    entity_resolver: EntityResolver | None = None,
    staged_transaction: StagedGameTransaction | None = None,
) -> MechanicsActionOutcome:
    """Execute one write hook call for ``contribution`` against ``instance``."""

    if hook not in MECHANICS_HOOKS:
        raise MechanicsRuntimeError("mechanics_unknown_hook", f"unsupported hook: {hook!r}")
    if hook in ACTION_ID_REQUIRED_HOOKS and not context.action_id:
        raise _invalid(f"action_id is required for hook {hook!r}")
    if not context.subject_ref:
        raise _invalid("subject_ref is required")
    payload = dict(input_payload or {})
    plugin_id = contribution.plugin_id
    contribution_id = contribution.contribution_id
    limits = budget_limits or MechanicsBudgetLimits()
    has_state = "state" in contribution.capabilities

    state = load_pack_state(
        instance,
        plugin_id,
        contribution_id,
        state_schema_version=contribution.state_schema_version,
    )
    canonical = build_canonical_state(
        instance,
        hook=hook,
        subject_ref=context.subject_ref,
        target_refs=context.target_refs if hook == "resolve" else (),
        viewer_is_gm=context.viewer_is_gm,
        round_index=context.round_index,
        turn_index=context.turn_index,
        entity_resolver=entity_resolver,
    )
    request = build_action_request(
        contribution,
        hook=hook,
        context=context,
        canonical=canonical,
        pack_scopes=state.scopes if has_state else {},
        input_payload=payload,
    )
    request_digest = (
        action_request_digest(
            hook=hook,
            plugin_id=plugin_id,
            contribution_id=contribution_id,
            actor_ref=context.subject_ref,
            action_id=context.action_id,
            round_number=context.round_index,
            turn_index=context.turn_index,
            input_payload=payload,
        )
        if context.action_id
        else ""
    )

    slot = contribution_slot(instance, plugin_id, contribution_id)
    if context.action_id and slot is not None:
        record = read_action_record(slot, context.action_id)
        if record is not None:
            if record.request_digest != request_digest:
                raise _invalid("action_id was already used with a different request")
            return MechanicsActionOutcome(
                response=record.response,
                rng_receipts=record.rng_receipts,
                effects=record.effects,
                scopes=state.scopes,
                state_digest=record.state_digest,
                fuel_used=0,
                replayed=True,
            )

    slot_view: Mapping[str, Any] = slot if slot is not None else {}
    existing_action = read_action_usage(slot_view, context.action_id)
    existing_round = read_instance_round_usage(instance, context.round_index)
    remaining_fuel, remaining_ms = precheck_usage(existing_action, existing_round, limits)
    manifest_limits = contribution.limits or MechanicsCallLimits()
    call_limits = MechanicsCallLimits(
        fuel_per_call=min(manifest_limits.fuel_per_call, remaining_fuel),
        timeout_ms=min(manifest_limits.timeout_ms, remaining_ms),
    )

    # Create the staged copy before the guest runs so a fresh run seed is only
    # ever derived on the staged copy, never on the live instance.  Callers
    # that already own a staged transaction (intent/dispatch coordinators) pass
    # it in: the runner then plans on that same copy and leaves publishing to
    # the caller, avoiding a second full-instance deepcopy per action.
    shared_transaction = staged_transaction is not None
    transaction = staged_transaction if staged_transaction is not None else StagedGameTransaction(instance)
    staged = transaction.staged
    if rng_supplier is None and rng_scope_key:
        from src.engine.dice_commit import run_seed

        from .rng import seeded_rng_supplier

        rng_supplier = seeded_rng_supplier(run_seed(staged).hex(), rng_scope_key)
    result = execute_guest(
        wasm_bytes,
        request,
        limits=call_limits,
        capabilities=contribution.capabilities,
        rng=RngLedger(supplier=rng_supplier),
        expected_sha256=contribution.digest or None,
    )
    elapsed_ms = elapsed_to_ms(result.elapsed_ms)
    fuel_used = max(0, int(result.fuel_used))
    action_usage = existing_action.plus(fuel=fuel_used, elapsed_ms=elapsed_ms)
    round_usage = existing_round.plus(fuel=fuel_used, elapsed_ms=elapsed_ms)
    try:
        response = validate_response(result.response)
        validate_hook_response_fields(hook, response)
        if not has_state and "state" in response:
            raise _invalid(
                "response contains state but the contribution does not declare the state capability"
            )
        effects = validate_effect_batch(
            response.get("effects"),
            matrix=matrix,
            target_resolver=target_resolver,
            default_source=f"module:{plugin_id}",
        )
        if effects and effect_applier is None:
            raise MechanicsRuntimeError(
                "mechanics_effect_rejected",
                "response contains effects but no effect applier was provided",
            )
        new_scopes: Mapping[str, Any]
        if has_state:
            new_scopes = apply_state_updates(state.scopes, response.get("state"))
            new_digest = pack_state_digest(new_scopes)
        else:
            new_scopes = state.scopes
            new_digest = state.digest
        check_action_usage(action_usage, limits)
        check_round_usage(round_usage, limits)

        try:
            for effect in effects:
                assert effect_applier is not None
                effect_applier(staged, effect)
            if has_state:
                write_pack_state(
                    staged,
                    plugin_id,
                    contribution_id,
                    state_schema_version=contribution.state_schema_version,
                    scopes=new_scopes,
                )
            staged_slot = contribution_slot(staged, plugin_id, contribution_id, create=True)
            assert staged_slot is not None
            write_action_usage(staged_slot, context.action_id, action_usage)
            staged_root = mechanics_root(staged, create=True)
            assert staged_root is not None
            write_round_usage(staged_root, context.round_index, round_usage)
            if context.action_id:
                write_action_record(
                    staged_slot,
                    context.action_id,
                    ActionRecord(
                        request_digest=request_digest,
                        response=dict(response),
                        rng_receipts=result.rng_receipts,
                        effects=effects,
                        state_digest=new_digest,
                    ),
                )
            if not shared_transaction:
                try:
                    transaction.publish(instance)
                except ValueError as exc:
                    raise _invalid("staged transaction fence rejected the commit") from exc
        except MechanicsRuntimeError:
            raise
        except Exception as exc:
            raise MechanicsRuntimeError(
                "mechanics_effect_rejected",
                "effect application failed; staged transaction rolled back",
            ) from exc
    except MechanicsRuntimeError as exc:
        _attach_usage(exc, fuel_used, elapsed_ms)
        raise
    except Exception as exc:  # pragma: no cover - safety net
        wrapped = MechanicsRuntimeError(
            "mechanics_effect_rejected",
            "effect application failed; staged transaction rolled back",
        )
        _attach_usage(wrapped, fuel_used, elapsed_ms)
        raise wrapped from exc

    return MechanicsActionOutcome(
        response=response,
        rng_receipts=result.rng_receipts,
        effects=effects,
        scopes=new_scopes,
        state_digest=new_digest,
        fuel_used=fuel_used,
        replayed=False,
    )


def run_mechanics_readonly(
    instance: Any,
    contribution: MechanicsContribution,
    wasm_bytes: bytes,
    *,
    hook: str,
    context: MechanicsActionContext,
    input_payload: Mapping[str, Any] | None = None,
    rng_supplier: RngSupplier | None = None,
    entity_resolver: EntityResolver | None = None,
) -> MechanicsReadonlyOutcome:
    """Execute one read-only hook call (``derive`` / ``available_actions``).

    The guest sees the trimmed snapshot and its own pack state but cannot
    write: effects/state fields are rejected by the hook output closure, no
    staged transaction, no action record, no budget slot and no save mutation.
    """

    if hook not in READONLY_HOOKS:
        raise MechanicsRuntimeError(
            "mechanics_unknown_hook",
            f"hook {hook!r} is not a read-only hook",
        )
    if not context.subject_ref:
        raise _invalid("subject_ref is required")
    payload = dict(input_payload or {})
    has_state = "state" in contribution.capabilities
    state = load_pack_state(
        instance,
        contribution.plugin_id,
        contribution.contribution_id,
        state_schema_version=contribution.state_schema_version,
    )
    canonical = build_canonical_state(
        instance,
        hook=hook,
        subject_ref=context.subject_ref,
        target_refs=(),
        viewer_is_gm=context.viewer_is_gm,
        round_index=context.round_index,
        turn_index=context.turn_index,
        entity_resolver=entity_resolver,
    )
    request = build_action_request(
        contribution,
        hook=hook,
        context=context,
        canonical=canonical,
        pack_scopes=state.scopes if has_state else {},
        input_payload=payload,
    )
    result = execute_guest(
        wasm_bytes,
        request,
        limits=contribution.limits,
        capabilities=contribution.capabilities,
        rng=RngLedger(supplier=rng_supplier),
        expected_sha256=contribution.digest or None,
    )
    response = validate_response(result.response)
    validate_hook_response_fields(hook, response)
    return MechanicsReadonlyOutcome(
        response=response,
        fuel_used=max(0, int(result.fuel_used)),
        elapsed_ms=float(result.elapsed_ms),
    )


__all__ = [
    "ACTION_ID_REQUIRED_HOOKS",
    "EffectApplier",
    "EntityResolver",
    "MechanicsActionAdmission",
    "MechanicsActionContext",
    "MechanicsActionOutcome",
    "MechanicsContribution",
    "MechanicsReadonlyOutcome",
    "READONLY_HOOKS",
    "WRITE_HOOKS",
    "build_action_request",
    "run_mechanics_action",
    "run_mechanics_readonly",
]
