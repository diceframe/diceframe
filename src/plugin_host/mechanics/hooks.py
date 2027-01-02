"""Hook service layer for enabled mechanics contributions (L3c).

The service turns the catalog of validated, enabled ``mechanics`` contributions
into the four ABI v1 hooks:

* ``derive`` / ``available_actions`` -- read-only projections.  Results are
  namespaced additive data (``<pack_ns>.<name>``); the guest can neither write
  pack state/effects nor create action records or budget slots.
* ``resolve`` -- one ``mechanics.action`` intent handled by exactly one
  contribution through the L3b staged, idempotent action runner.
* ``on_event`` -- one mapped engine event dispatched once to every contributing
  pack in deterministic order.  Mechanics-originated events never re-enter the
  hook (no cascades); each contribution commits in its own transaction, so one
  failure is rolled back and isolated while the rest continue.

Every failure is recorded as a :class:`MechanicsDiagnostic` and logged; hooks
never leak guest paths or tracebacks and never break the legacy settlement
path.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from src.engine.modules import game_config, ruleset_runtime

from .catalog import MechanicsCatalog, MechanicsCatalogEntry
from .diagnostics import MechanicsRuntimeError
from .effects import EffectMatrix, TargetResolver
from .idempotency import read_action_record
from .intent_schema import validate_intent_params, validate_intent_schema
from .rng import seeded_rng_supplier
from .snapshot import EntityResolver, parse_entity_ref
from .state import contribution_slot
from .transaction import (
    EffectApplier,
    MechanicsActionContext,
    run_mechanics_action,
    run_mechanics_readonly,
)

DIAGNOSTIC_LOGGER = logging.getLogger("trpg.plugins.mechanics")

PACK_ACTION_RE = re.compile(
    r"module:([a-z0-9]+(?:-[a-z0-9]+)*):([a-z][a-z0-9_-]{1,63})\.([a-z][a-z0-9_]{1,63})"
)
ACTION_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
ACTION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
AVAILABLE_SCOPES = frozenset({"actor", "game"})
ACTION_FIELDS = frozenset({"id", "intent_schema", "view"})
READONLY_FALLBACK_SEED_PREFIX = "run:"

DiagnosticLogger = logging.Logger


@dataclass(frozen=True, slots=True)
class MechanicsDiagnostic:
    """One structured hook failure or rejection (server-side log only)."""

    code: str
    hook: str
    plugin_id: str
    contribution_id: str
    detail: str = ""
    action_id: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "hook": self.hook,
            "plugin_id": self.plugin_id,
            "contribution_id": self.contribution_id,
            "action_id": self.action_id,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class MechanicsDeriveOverlay:
    derived: Mapping[str, Any]
    views: Mapping[str, Any]
    diagnostics: tuple[MechanicsDiagnostic, ...] = ()


@dataclass(frozen=True, slots=True)
class MechanicsAvailableActions:
    actions: tuple[dict[str, Any], ...]
    views: Mapping[str, Any]
    diagnostics: tuple[MechanicsDiagnostic, ...] = ()


@dataclass(frozen=True, slots=True)
class MechanicsResolveOutcome:
    plugin_id: str
    contribution_id: str
    pack_ns: str
    response: Mapping[str, Any]
    rng_receipts: tuple[dict[str, Any], ...]
    effects: tuple[dict[str, Any], ...]
    view: Mapping[str, Any] | None
    state_digest: str
    fuel_used: int
    replayed: bool


@dataclass(frozen=True, slots=True)
class MechanicsEventOutcome:
    outcomes: tuple[MechanicsResolveOutcome, ...] = ()
    diagnostics: tuple[MechanicsDiagnostic, ...] = ()


def pack_namespace(plugin_id: str, contribution_id: str) -> str:
    return f"module:{plugin_id}:{contribution_id}"


def parse_pack_action(action: Any) -> tuple[str, str, str] | None:
    """Split ``module:<plugin_id>:<contribution_id>.<name>`` or return ``None``."""

    if not isinstance(action, str):
        return None
    match = PACK_ACTION_RE.fullmatch(action)
    if match is None:
        return None
    return match.group(1), match.group(2), match.group(3)


def _invalid(detail: str) -> MechanicsRuntimeError:
    return MechanicsRuntimeError("mechanics_payload_invalid", detail)


def _readonly_seed_material(instance: Any) -> str:
    """Seed material for read-only hooks without mutating state."""

    try:
        state = ruleset_runtime.read_state(instance)
    except Exception:
        state = {}
    dice = state.get("dice") if isinstance(state, Mapping) else None
    raw = dice.get("seed") if isinstance(dice, Mapping) else None
    if isinstance(raw, str) and raw:
        return raw
    try:
        code = str(game_config.seed_code(instance) or "")
    except Exception:
        code = ""
    if code:
        return code
    return f"{READONLY_FALLBACK_SEED_PREFIX}{str(getattr(instance, 'run_id', '') or '')}"


class MechanicsHookService:
    """Neutral hook dispatcher over a mechanics catalog."""

    def __init__(
        self,
        catalog: MechanicsCatalog | Callable[[], MechanicsCatalog],
        *,
        scoped_catalog: Callable[[Any], MechanicsCatalog] | None = None,
        logger: DiagnosticLogger | None = None,
    ) -> None:
        self._catalog_source = catalog
        self._scoped_catalog_source = scoped_catalog
        self._logger = logger or DIAGNOSTIC_LOGGER

    def _catalog(self) -> MechanicsCatalog:
        source = self._catalog_source
        return source() if callable(source) else source

    def _catalog_for(self, instance: Any = None) -> MechanicsCatalog:
        if instance is not None and self._scoped_catalog_source is not None:
            return self._scoped_catalog_source(instance)
        return self._catalog()

    def _diagnose(
        self,
        diagnostics: list[MechanicsDiagnostic],
        entry: MechanicsCatalogEntry,
        *,
        hook: str,
        action_id: str,
        error: MechanicsRuntimeError,
    ) -> None:
        diagnostic = MechanicsDiagnostic(
            code=error.code,
            hook=hook,
            plugin_id=entry.plugin_id,
            contribution_id=entry.contribution_id,
            detail=error.detail,
            action_id=action_id,
        )
        diagnostics.append(diagnostic)
        self._logger.warning(
            "mechanics hook rejected: hook=%s plugin=%s contribution=%s code=%s",
            hook,
            entry.plugin_id,
            entry.contribution_id,
            error.code,
        )

    def _diagnose_unexpected(
        self,
        diagnostics: list[MechanicsDiagnostic],
        entry: MechanicsCatalogEntry,
        *,
        hook: str,
        action_id: str,
    ) -> None:
        diagnostic = MechanicsDiagnostic(
            code="mechanics_guest_error",
            hook=hook,
            plugin_id=entry.plugin_id,
            contribution_id=entry.contribution_id,
            detail="unexpected mechanics hook failure",
            action_id=action_id,
        )
        diagnostics.append(diagnostic)
        self._logger.warning(
            "mechanics hook failed unexpectedly: hook=%s plugin=%s contribution=%s",
            hook,
            entry.plugin_id,
            entry.contribution_id,
        )

    def derive_overlay(
        self,
        instance: Any,
        *,
        subject_ref: str,
        viewer_is_gm: bool = False,
        locale: str = "en",
        entity_ref: str = "",
        round_index: int = 0,
        turn_index: int = 0,
        entity_resolver: EntityResolver | None = None,
    ) -> MechanicsDeriveOverlay:
        catalog = self._catalog_for(instance)
        derived: dict[str, Any] = {}
        views: dict[str, Any] = {}
        diagnostics: list[MechanicsDiagnostic] = []
        seed_material = _readonly_seed_material(instance)
        for entry in catalog.entries_for_hook("derive"):
            pack_ns = entry.pack_ns
            context = MechanicsActionContext(
                subject_ref=subject_ref,
                action_id="",
                viewer_is_gm=viewer_is_gm,
                round_index=round_index,
                turn_index=turn_index,
                locale=locale,
            )
            supplier = seeded_rng_supplier(
                seed_material,
                f"{entry.plugin_id}:{entry.contribution_id}:derive:{subject_ref}:{int(round_index)}",
            )
            try:
                outcome = run_mechanics_readonly(
                    instance,
                    entry.to_contribution(),
                    entry.guest,
                    hook="derive",
                    context=context,
                    input_payload={"entity": entity_ref or subject_ref},
                    rng_supplier=supplier,
                    entity_resolver=entity_resolver,
                )
                namespaced = _namespaced_derived(pack_ns, outcome.response.get("derived"))
            except MechanicsRuntimeError as exc:
                self._diagnose(diagnostics, entry, hook="derive", action_id="", error=exc)
                continue
            except Exception:
                self._diagnose_unexpected(diagnostics, entry, hook="derive", action_id="")
                continue
            derived.update(namespaced)
            raw_view = outcome.response.get("view")
            if isinstance(raw_view, Mapping):
                views[pack_ns] = dict(raw_view)
        return MechanicsDeriveOverlay(derived=derived, views=views, diagnostics=tuple(diagnostics))

    def available_actions(
        self,
        instance: Any,
        *,
        subject_ref: str,
        viewer_is_gm: bool = False,
        locale: str = "en",
        scope: str = "actor",
        round_index: int = 0,
        turn_index: int = 0,
        entity_resolver: EntityResolver | None = None,
    ) -> MechanicsAvailableActions:
        if scope not in AVAILABLE_SCOPES:
            raise _invalid("available_actions scope must be actor or game")
        return self._available_actions_from(
            instance,
            self._catalog_for(instance).entries_for_hook("available_actions"),
            subject_ref=subject_ref,
            viewer_is_gm=viewer_is_gm,
            locale=locale,
            scope=scope,
            round_index=round_index,
            turn_index=turn_index,
            entity_resolver=entity_resolver,
        )

    def _available_actions_from(
        self,
        instance: Any,
        entries: Sequence[MechanicsCatalogEntry],
        *,
        subject_ref: str,
        viewer_is_gm: bool,
        locale: str,
        scope: str,
        round_index: int,
        turn_index: int,
        entity_resolver: EntityResolver | None = None,
    ) -> MechanicsAvailableActions:
        actions: list[dict[str, Any]] = []
        views: dict[str, Any] = {}
        diagnostics: list[MechanicsDiagnostic] = []
        seed_material = _readonly_seed_material(instance)
        for entry in entries:
            pack_ns = entry.pack_ns
            context = MechanicsActionContext(
                subject_ref=subject_ref,
                action_id="",
                viewer_is_gm=viewer_is_gm,
                round_index=round_index,
                turn_index=turn_index,
                locale=locale,
            )
            supplier = seeded_rng_supplier(
                seed_material,
                f"{entry.plugin_id}:{entry.contribution_id}:available_actions:"
                f"{subject_ref}:{int(round_index)}",
            )
            try:
                outcome = run_mechanics_readonly(
                    instance,
                    entry.to_contribution(),
                    entry.guest,
                    hook="available_actions",
                    context=context,
                    input_payload={"scope": scope},
                    rng_supplier=supplier,
                    entity_resolver=entity_resolver,
                )
                contribution_actions = _validated_actions(pack_ns, outcome.response.get("actions"))
            except MechanicsRuntimeError as exc:
                self._diagnose(
                    diagnostics, entry, hook="available_actions", action_id="", error=exc,
                )
                continue
            except Exception:
                self._diagnose_unexpected(
                    diagnostics, entry, hook="available_actions", action_id="",
                )
                continue
            actions.extend(contribution_actions)
            raw_view = outcome.response.get("view")
            if isinstance(raw_view, Mapping):
                views[pack_ns] = dict(raw_view)
        return MechanicsAvailableActions(
            actions=tuple(actions), views=views, diagnostics=tuple(diagnostics),
        )

    def resolve_action(
        self,
        instance: Any,
        *,
        intent: Mapping[str, Any],
        actor_ref: str,
        matrix: EffectMatrix,
        target_resolver: TargetResolver,
        effect_applier: EffectApplier | None = None,
        viewer_is_gm: bool = False,
        locale: str = "en",
        round_index: int = 0,
        turn_index: int = 0,
        target_refs: Sequence[str] = (),
        budget_limits: Any | None = None,
        entity_resolver: EntityResolver | None = None,
        staged_transaction: Any | None = None,
    ) -> MechanicsResolveOutcome:
        if not isinstance(intent, Mapping):
            raise _invalid("mechanics action intent must be an object")
        action = intent.get("action")
        parsed = parse_pack_action(action)
        if parsed is None:
            raise _invalid("mechanics action must be module:<plugin>:<contribution>.<name>")
        plugin_id, contribution_id, _action_name = parsed
        action_id = intent.get("action_id")
        if not isinstance(action_id, str) or ACTION_ID_RE.fullmatch(action_id) is None:
            raise _invalid("mechanics action requires a stable action_id")
        params = intent.get("params", {})
        if not isinstance(params, Mapping):
            raise _invalid("mechanics action params must be an object")
        entry = self._catalog_for(instance).find(plugin_id, contribution_id)
        if entry is None or "resolve" not in entry.hooks:
            raise _invalid("no enabled mechanics contribution serves this action")
        slot = contribution_slot(instance, plugin_id, contribution_id)
        replay = read_action_record(slot, action_id) if slot is not None else None
        if replay is None:
            # Only a first execution asks the contribution to offer the action:
            # a spent action (cooldown/exhausted uses) must still replay its
            # recorded result for the same action_id.
            offered = self._available_actions_from(
                instance,
                (entry,),
                subject_ref=actor_ref,
                viewer_is_gm=viewer_is_gm,
                locale=locale,
                scope="actor",
                round_index=round_index,
                turn_index=turn_index,
                entity_resolver=entity_resolver,
            )
            schema = next(
                (item.get("intent_schema") for item in offered.actions if item.get("id") == action),
                None,
            )
            if not isinstance(schema, Mapping):
                raise _invalid("mechanics action is not offered by its contribution")
            validate_intent_params(schema, params)
        context = MechanicsActionContext(
            subject_ref=actor_ref,
            action_id=action_id,
            viewer_is_gm=viewer_is_gm,
            round_index=round_index,
            turn_index=turn_index,
            locale=locale,
            target_refs=tuple(target_refs),
        )
        outcome = run_mechanics_action(
            instance,
            entry.to_contribution(),
            entry.guest,
            hook="resolve",
            context=context,
            input_payload={
                "intent": {
                    "type": "mechanics.action",
                    "action": action,
                    "params": dict(params),
                },
            },
            matrix=matrix,
            target_resolver=target_resolver,
            effect_applier=effect_applier,
            budget_limits=budget_limits,
            rng_scope_key=f"{plugin_id}:{contribution_id}:resolve:{action_id}",
            entity_resolver=entity_resolver,
            staged_transaction=staged_transaction,
        )
        raw_view = outcome.response.get("view")
        return MechanicsResolveOutcome(
            plugin_id=plugin_id,
            contribution_id=contribution_id,
            pack_ns=entry.pack_ns,
            response=outcome.response,
            rng_receipts=outcome.rng_receipts,
            effects=outcome.effects,
            view=dict(raw_view) if isinstance(raw_view, Mapping) else None,
            state_digest=outcome.state_digest,
            fuel_used=outcome.fuel_used,
            replayed=outcome.replayed,
        )

    def on_event_entries(self, instance: Any = None) -> tuple[MechanicsCatalogEntry, ...]:
        """Ordered ``on_event`` contributions (``(plugin_id, contribution_id)``) scoped to ``instance``."""

        return self._catalog_for(instance).entries_for_hook("on_event")

    def dispatch_event_entry(
        self,
        instance: Any,
        *,
        entry: MechanicsCatalogEntry,
        event_id: str,
        event_type: str,
        payload: Mapping[str, Any] | None,
        actor_ref: str,
        matrix: EffectMatrix,
        target_resolver: TargetResolver,
        effect_applier: EffectApplier | None = None,
        locale: str = "en",
        round_index: int = 0,
        turn_index: int = 0,
        budget_limits: Any | None = None,
        entity_resolver: EntityResolver | None = None,
        staged_transaction: Any | None = None,
        on_failed_usage: Callable[[int, int], None] | None = None,
    ) -> tuple[MechanicsResolveOutcome | None, MechanicsDiagnostic | None]:
        """Deliver one event to one contribution; the caller owns its transaction."""

        event_payload = _validated_event_request(event_id, payload, actor_ref)
        if event_payload is None:
            return None, None
        # Defense-in-depth (D04): never execute an entry outside this game's authorized catalog.
        if self._scoped_catalog_source is not None and (
            self._catalog_for(instance).find(entry.plugin_id, entry.contribution_id) is None
        ):
            return None, None
        action_id = f"on_event:{event_id}:{entry.plugin_id}:{entry.contribution_id}"
        context = MechanicsActionContext(
            subject_ref=actor_ref,
            action_id=action_id,
            # Game-level determinism: the event view must not depend on who
            # happened to trigger the settlement, and never exposes GM view.
            viewer_is_gm=False,
            round_index=round_index,
            turn_index=turn_index,
            locale=locale,
        )
        try:
            outcome = run_mechanics_action(
                instance,
                entry.to_contribution(),
                entry.guest,
                hook="on_event",
                context=context,
                input_payload={
                    "event": {"type": event_type, "payload": event_payload},
                },
                matrix=matrix,
                target_resolver=target_resolver,
                effect_applier=effect_applier,
                budget_limits=budget_limits,
                rng_scope_key=f"{entry.plugin_id}:{entry.contribution_id}:on_event:{action_id}",
                entity_resolver=entity_resolver,
                staged_transaction=staged_transaction,
            )
        except MechanicsRuntimeError as exc:
            if on_failed_usage is not None:
                fuel = getattr(exc, "mechanics_fuel_used", None)
                elapsed = getattr(exc, "mechanics_elapsed_ms", None)
                if isinstance(fuel, int) and not isinstance(fuel, bool) and isinstance(
                    elapsed, int
                ) and not isinstance(elapsed, bool):
                    try:
                        on_failed_usage(fuel, elapsed)
                    except Exception:
                        pass
            diagnostics: list[MechanicsDiagnostic] = []
            self._diagnose(
                diagnostics, entry, hook="on_event", action_id=action_id, error=exc,
            )
            return None, diagnostics[0]
        except Exception:
            diagnostics = []
            self._diagnose_unexpected(
                diagnostics, entry, hook="on_event", action_id=action_id,
            )
            return None, diagnostics[0]
        raw_view = outcome.response.get("view")
        return MechanicsResolveOutcome(
            plugin_id=entry.plugin_id,
            contribution_id=entry.contribution_id,
            pack_ns=entry.pack_ns,
            response=outcome.response,
            rng_receipts=outcome.rng_receipts,
            effects=outcome.effects,
            view=dict(raw_view) if isinstance(raw_view, Mapping) else None,
            state_digest=outcome.state_digest,
            fuel_used=outcome.fuel_used,
            replayed=outcome.replayed,
        ), None

    def dispatch_event(
        self,
        instance: Any,
        *,
        event_id: str,
        event_type: str,
        payload: Mapping[str, Any] | None,
        actor_ref: str,
        matrix: EffectMatrix,
        target_resolver: TargetResolver,
        effect_applier: EffectApplier | None = None,
        locale: str = "en",
        round_index: int = 0,
        turn_index: int = 0,
        budget_limits: Any | None = None,
        entity_resolver: EntityResolver | None = None,
    ) -> MechanicsEventOutcome:
        if _validated_event_request(event_id, payload, actor_ref) is None:
            return MechanicsEventOutcome()
        outcomes: list[MechanicsResolveOutcome] = []
        diagnostics: list[MechanicsDiagnostic] = []
        for entry in self.on_event_entries(instance):
            outcome, diagnostic = self.dispatch_event_entry(
                instance,
                entry=entry,
                event_id=event_id,
                event_type=event_type,
                payload=payload,
                actor_ref=actor_ref,
                matrix=matrix,
                target_resolver=target_resolver,
                effect_applier=effect_applier,
                locale=locale,
                round_index=round_index,
                turn_index=turn_index,
                budget_limits=budget_limits,
                entity_resolver=entity_resolver,
            )
            if diagnostic is not None:
                diagnostics.append(diagnostic)
            if outcome is not None:
                outcomes.append(outcome)
        return MechanicsEventOutcome(outcomes=tuple(outcomes), diagnostics=tuple(diagnostics))


def _validated_event_request(
    event_id: Any, payload: Any, actor_ref: Any,
) -> dict[str, Any] | None:
    """Validate common event identity or return ``None`` for non-cascading events."""

    if not isinstance(event_id, str) or not event_id or len(event_id) > 128:
        raise _invalid("event_id must be a short non-empty string")
    try:
        parse_entity_ref(actor_ref)
    except MechanicsRuntimeError as exc:
        raise _invalid("event actor_ref is invalid") from exc
    if payload is not None and not isinstance(payload, Mapping):
        raise _invalid("event payload must be an object")
    event_payload = dict(payload or {})
    if event_payload.get("source") == "mechanics":
        return None
    return event_payload


def _namespaced_derived(pack_ns: str, raw: Any) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise _invalid("derive response derived must be an object")
    result: dict[str, Any] = {}
    for name, value in raw.items():
        if not isinstance(name, str) or ACTION_NAME_RE.fullmatch(name) is None:
            raise _invalid("derive response contains an invalid derived key")
        result[f"{pack_ns}.{name}"] = value
    return result


def _validated_actions(pack_ns: str, raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise _invalid("available_actions response actions must be an array")
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, Mapping):
            raise _invalid("available_actions entries must be objects")
        unknown = sorted(set(item) - ACTION_FIELDS)
        if unknown:
            raise _invalid("available_actions entry has unknown fields")
        name = item.get("id")
        if not isinstance(name, str) or ACTION_NAME_RE.fullmatch(name) is None:
            raise _invalid("available_actions entry id is invalid")
        if name in seen:
            raise _invalid("available_actions entry id is duplicated")
        seen.add(name)
        schema = item.get("intent_schema")
        if not isinstance(schema, Mapping):
            raise _invalid("available_actions entry intent_schema must be an object")
        try:
            validate_intent_schema(schema)
        except ValueError as exc:
            raise _invalid("available_actions entry intent_schema is invalid") from exc
        entry: dict[str, Any] = {
            "id": f"{pack_ns}.{name}",
            "intent_schema": dict(schema),
            "source": pack_ns,
        }
        view = item.get("view")
        if view is not None:
            if not isinstance(view, Mapping):
                raise _invalid("available_actions entry view must be an object")
            entry["view"] = dict(view)
        result.append(entry)
    return result


__all__ = [
    "AVAILABLE_SCOPES",
    "ACTION_ID_RE",
    "DIAGNOSTIC_LOGGER",
    "MechanicsAvailableActions",
    "MechanicsDeriveOverlay",
    "MechanicsDiagnostic",
    "MechanicsEventOutcome",
    "MechanicsHookService",
    "MechanicsResolveOutcome",
    "PACK_ACTION_RE",
    "pack_namespace",
    "parse_pack_action",
]
