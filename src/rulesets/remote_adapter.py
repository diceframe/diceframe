"""Minimal transport-backed RulesetRuntime adapter from the R00 experiment.

The transport is injected. This adapter does not choose process IPC, sockets,
containers, or a public SDK; those decisions remain later experiments.
"""

from __future__ import annotations

from collections import OrderedDict
import hashlib
import itertools
import secrets
import json
import logging
import threading
from copy import deepcopy
from dataclasses import replace as _dataclass_replace
from typing import Any, Callable

from src.engine.dice_identity import strip_entropy
from src.ruleset_contract_version import (
    BASELINE_RULESET_CONTRACT_VERSION,
    parse_contract_version,
    reject_unsupported_contract_version,
)
from src.rulesets.contracts import RulesetCapabilities
from src.rulesets import remote_event_receipts
from src.rulesets.runtime_probe import RuntimeProbeClient, RuntimeProbeError, RuntimeProbeLedger


MAX_EVENT_LEDGER_ROWS = remote_event_receipts.MAX_EVENT_LEDGER_ROWS
MAX_EVENT_BATCH_ID_LENGTH = remote_event_receipts.MAX_EVENT_BATCH_ID_LENGTH
MAX_SHEET_BRIDGE_ROWS = 64
MAX_CHARACTER_SHEET_BYTES = 262_144
logger = logging.getLogger(__name__)


def _without_entropy(payload: dict[str, Any]) -> dict[str, Any]:
    """收据身份剔除玩家熵，保留其余字段（实现见 ``dice_commit.strip_entropy``）。

    收据回答的是"问了什么"，不是"哪只手按的"。熵若参与身份，同一个
    ``intent_id`` 的网络重试会带来不同 digest，而 ledger 对这种情况是
    **抛错**（``RuntimeProbeLedger.lookup``）而不是幂等重放——一次正常重试
    就会变成一次失败的行动。
    """

    return strip_entropy(payload)


def _safe_bool_check(
    checker: Callable[[str, str, Any], bool],
    package_id: str,
    kind: str,
    instance: Any,
) -> bool:
    try:
        return bool(checker(package_id, kind, instance))
    except Exception:
        return False


def _safe_non_gm_result(result: dict[str, Any]) -> dict[str, Any]:
    """Minimal viewer envelope for runtimes without result projection.

    Raw apply results may carry GM-only state, so an undeclared runtime cannot
    be trusted to shape what a player sees.  Only the application outcome
    survives; richer public feedback requires ``intent_result_projection``.
    """

    return {
        key: result[key]
        for key in ("ok", "applied", "replayed")
        if isinstance(result.get(key), bool)
    }


def _game_scope(instance: Any) -> str:
    """收据请求身份里的服务器权威游戏/Run 隔离段（P1-03；复审 P1-01 收紧）。

    生产入口传入真实的 GameInstance 聚合（game_key / run_id 属性）；测试与
    DTO 路径允许顶层携带这两个键的字典。缺失身份时 fail closed
    （RuntimeProbeError）——绝不静默落到跨游戏共享的 unknown 桶。
    """
    if isinstance(instance, dict):
        game_key = instance.get("game_key")
        run_id = str(instance.get("run_id") or "")
    else:
        game_key = getattr(instance, "game_key", None)
        run_id = str(getattr(instance, "run_id", "") or "")
    parts = [str(part) for part in (game_key if isinstance(game_key, (list, tuple)) else [])]
    if run_id:
        parts.append(run_id)
    scope = "|".join(part for part in parts if part)
    if not scope:
        raise RuntimeProbeError(
            "external ruleset receipts require server-authoritative game identity "
            "(game_key and run_id on the instance)",
        )
    return scope


class RemoteRulesetRuntimeAdapter:
    def __init__(
        self,
        runtime_id: str,
        runtime_version: int,
        capabilities: RulesetCapabilities,
        transport: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        timeout_seconds: float = 5.0,
        ledger_path: Any = None,
        request_id_factory: Callable[[], str] | None = None,
        adventure_resolver: Any = None,
        contract_version: int = BASELINE_RULESET_CONTRACT_VERSION,
    ) -> None:
        if not runtime_id or isinstance(runtime_version, bool) or runtime_version < 1:
            raise ValueError("remote runtime identity is invalid")
        try:
            contract_version = reject_unsupported_contract_version(contract_version)
        except ValueError as exc:
            raise ValueError("remote runtime contract version is invalid") from exc
        self.runtime_id = runtime_id
        self.runtime_version = runtime_version
        self.contract_version = contract_version
        self.capabilities = capabilities
        self._request_id_factory = request_id_factory or (lambda: secrets.token_urlsafe(18))
        self._adventure_resolver = adventure_resolver
        self._extension_negotiation: Any = None
        self._context_lock = threading.RLock()
        self._extension_contexts: OrderedDict[str, Any] = OrderedDict()
        self._revoked_extension_scopes: OrderedDict[str, str] = OrderedDict()
        self._extension_auth_checker: Callable[[str, str, Any], bool] | None = None
        self._probe = RuntimeProbeClient(
            transport,
            timeout_seconds=timeout_seconds,
            ledger=RuntimeProbeLedger(ledger_path) if ledger_path is not None else None,
        )

    def set_adventure_resolver(self, resolver: Any) -> None:
        """Adopt the application's single AdventureResolver (composition injection).

        The registry pushes this after construction, and again for runtimes that
        are registered later (plugins enabled at runtime), so a projection never
        depends on startup order.
        """

        self._adventure_resolver = resolver

    def close(self) -> None:
        """Release an injected transport when its owning runtime is revoked."""

        with self._context_lock:
            self._extension_contexts.clear()
            self._revoked_extension_scopes.clear()
        closer = getattr(self._probe.transport, "close", None)
        if callable(closer):
            closer()

    def set_extension_authorization_checker(
        self, checker: Callable[[str, str, Any], bool] | None,
    ) -> None:
        """Register a live host-side authorization check ``(package_id, kind, instance) -> bool``."""

        with self._context_lock:
            self._extension_auth_checker = checker

    def _mark_scope_revoked(self, scope: str, reason: str) -> None:
        from src.rulesets.external_types import MAX_SCOPED_CONTEXTS

        self._revoked_extension_scopes[scope] = reason
        self._revoked_extension_scopes.move_to_end(scope)
        while len(self._revoked_extension_scopes) > MAX_SCOPED_CONTEXTS:
            self._revoked_extension_scopes.popitem(last=False)

    def _selection_still_allows(self, instance: Any, source_package_id: str) -> bool:
        """Fail closed when the live instance's selection/lock revokes or locks the package."""

        modules = getattr(instance, "modules", None)
        if not isinstance(modules, dict):
            return True
        if "module_selection" not in modules and "content_pack_lock" not in modules:
            return True
        from src.engine.modules import content_pack_lock as lock_mod
        from src.engine.modules import module_selection as sel_mod

        sel = sel_mod.inspect_selection(instance)
        if sel.get("locked"):
            return False
        if sel.get("mode") == sel_mod.MODE_EXPLICIT and source_package_id not in set(sel.get("selected_ids") or ()):
            return False
        if lock_mod.evaluate(instance).get("locked"):
            return False
        return True

    def invalidate_extension_contexts_for_package(self, package_id: str) -> int:
        """Evict and release every active handle sourced from ``package_id``, marking scopes revoked."""

        pid = str(package_id or "").strip()
        if not pid:
            return 0
        to_release: list[Any] = []
        with self._context_lock:
            for scope, ctx in list(self._extension_contexts.items()):
                if ctx.source_package_id == pid:
                    self._extension_contexts.pop(scope, None)
                    self._mark_scope_revoked(scope, f"package_revoked:{pid}")
                    to_release.append(ctx)
        for ctx in to_release:
            self._send_release_dict(ctx)
        return len(to_release)

    def retain_extension_contexts_for_packages(self, active_package_ids: frozenset[str] | set[str]) -> int:
        """Evict and release every active handle whose source package is no longer active."""

        to_release: list[Any] = []
        with self._context_lock:
            for scope, ctx in list(self._extension_contexts.items()):
                if ctx.source_package_id not in active_package_ids:
                    self._extension_contexts.pop(scope, None)
                    self._mark_scope_revoked(scope, f"package_revoked:{ctx.source_package_id}")
                    to_release.append(ctx)
        for ctx in to_release:
            self._send_release_dict(ctx)
        return len(to_release)

    @property
    def process_generation(self) -> int:
        """Current subprocess generation exposed by the transport (0 if not tracked)."""

        return int(getattr(self._probe.transport, "generation", 0) or 0)

    def _transport_alive(self) -> bool:
        alive = getattr(self._probe.transport, "is_alive", None)
        return True if alive is None else bool(alive)

    def _safe_game_scope(self, instance: Any) -> str:
        if instance is None:
            return ""
        try:
            return _game_scope(instance)
        except RuntimeProbeError:
            return ""

    def _send_release_dict(self, ctx: Any) -> None:
        if ctx is None or not self._transport_alive() or ctx.generation != self.process_generation:
            return
        self.release_extension_context(ctx.game_scope, _ctx=ctx)

    def _active_extension_context(self, instance: Any) -> dict[str, Any] | None:
        """Return the active scoped handle DTO for ``instance``, or fail closed if revoked/restarted."""

        if instance is None or not self.capabilities.extension_types:
            return None
        scope = self._safe_game_scope(instance)
        if not scope:
            return None
        evicted: Any = None
        revoked_reason = ""
        with self._context_lock:
            ctx = self._extension_contexts.get(scope)
            if ctx is None:
                revoked_reason = self._revoked_extension_scopes.get(scope, "")
                if revoked_reason:
                    raise RuntimeProbeError(f"extension context revoked ({revoked_reason})")
                return None
            if not self._transport_alive() or ctx.generation != self.process_generation:
                self._extension_contexts.pop(scope, None)
                self._mark_scope_revoked(scope, "runtime_restart")
                raise RuntimeProbeError("extension context invalidated by runtime restart")
            if not self._selection_still_allows(instance, ctx.source_package_id):
                evicted = self._extension_contexts.pop(scope, None)
                self._mark_scope_revoked(scope, "selection_revoked")
                revoked_reason = "selection_revoked"
            else:
                checker = self._extension_auth_checker
                if checker is not None:
                    try:
                        allowed = bool(checker(ctx.source_package_id, ctx.kind, instance))
                    except Exception:
                        allowed = False
                    if not allowed:
                        evicted = self._extension_contexts.pop(scope, None)
                        self._mark_scope_revoked(scope, "authorization_revoked")
                        revoked_reason = "authorization_revoked"
            if revoked_reason:
                pass
            else:
                self._extension_contexts.move_to_end(scope)
                return {
                    "handle": ctx.handle,
                    "game_scope": ctx.game_scope,
                    "content_digest": ctx.content_digest,
                }
        if evicted is not None:
            self._send_release_dict(evicted)
        raise RuntimeProbeError(f"extension context revoked ({revoked_reason})")

    def prepare_extension_context(
        self,
        instance: Any,
        kind: str,
        records: Any,
        *,
        authorization: Any,
        request_id: str | None = None,
    ) -> Any:
        """Validate authorized records and atomically bind accepted entries to a game-scoped handle."""

        from collections.abc import Mapping as _Mapping
        from src.rulesets.external_types import (
            MAX_DEFINITION_RECORDS,
            MAX_SCOPED_CONTEXTS,
            PREPARE_EXTENSION_CONTEXT_OP,
            ScopedExtensionContext,
            build_definition_validation_payload,
            normalize_prepare_context_response,
        )

        game_scope = _game_scope(instance)
        if isinstance(records, (str, bytes, _Mapping)):
            raise RuntimeProbeError("external definition records must be a sequence of objects")
        # B3: materialize one-shot iterables once with a hard upper bound.
        materialized = list(itertools.islice(records, MAX_DEFINITION_RECORDS + 1))

        # Validate through D02 authorization + negotiation + DTO gate first.
        validation = self.validate_external_definitions(
            kind, materialized, authorization=authorization,
        )
        accepted_ids = frozenset(validation["accepted_ids"])
        spec = self._extension_negotiation.spec_for(kind)
        if spec is None:
            raise RuntimeProbeError(f"external runtime does not support extension kind: {kind}")
        # Build strictly from accepted records only; rejected entries never enter the handle.
        full_payload, _ = build_definition_validation_payload(
            kind=kind,
            spec=spec,
            source_id=authorization.source_package_id,
            target_runtime_id=self.runtime_id,
            records=materialized,
        )
        accepted_records = [r for r in full_payload["records"] if r["id"] in accepted_ids]
        digest_src = json.dumps(
            {
                "game_scope": game_scope,
                "kind": kind,
                "source_id": authorization.source_package_id,
                "records": accepted_records,
            },
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        content_digest = "sha256:" + hashlib.sha256(digest_src).hexdigest()

        with self._context_lock:
            existing = self._extension_contexts.get(game_scope)
            if (
                existing is not None
                and self._transport_alive()
                and existing.generation == self.process_generation
                and existing.content_digest == content_digest
                and self._selection_still_allows(instance, existing.source_package_id)
                and (
                    self._extension_auth_checker is None
                    or _safe_bool_check(self._extension_auth_checker, existing.source_package_id, existing.kind, instance)
                )
            ):
                self._extension_contexts.move_to_end(game_scope)
                self._revoked_extension_scopes.pop(game_scope, None)
                return existing

        # B4: prepare new handle BEFORE evicting the still-valid existing handle.
        raw = self._call(
            PREPARE_EXTENSION_CONTEXT_OP,
            {
                "game_scope": game_scope,
                "kind": kind,
                "source_id": authorization.source_package_id,
                "content_digest": content_digest,
                "records": accepted_records,
            },
            request_id=request_id,
            receipt=False,
        )
        try:
            handle = normalize_prepare_context_response(
                raw,
                expected_runtime_id=self.runtime_id,
                expected_runtime_version=self.runtime_version,
                expected_game_scope=game_scope,
                expected_content_digest=content_digest,
            )
        except ValueError as exc:
            raise RuntimeProbeError(str(exc)) from exc

        ctx = ScopedExtensionContext(
            game_scope=game_scope,
            handle=handle,
            content_digest=content_digest,
            generation=self.process_generation,
            kind=kind,
            source_package_id=authorization.source_package_id,
            accepted_ids=accepted_ids,
        )
        to_release: list[Any] = []
        with self._context_lock:
            prev = self._extension_contexts.get(game_scope)
            self._extension_contexts[game_scope] = ctx
            self._extension_contexts.move_to_end(game_scope)
            self._revoked_extension_scopes.pop(game_scope, None)
            if prev is not None and prev.handle != ctx.handle:
                to_release.append(prev)
            while len(self._extension_contexts) > MAX_SCOPED_CONTEXTS:
                _old_scope, evicted = self._extension_contexts.popitem(last=False)
                to_release.append(evicted)
        for old_ctx in to_release:
            self._send_release_dict(old_ctx)
        return ctx

    def release_extension_context(self, instance_or_scope: Any, *, _ctx: Any = None) -> bool:
        """Release and forget the scoped extension handle for one game (idempotent)."""

        from src.rulesets.external_types import RELEASE_EXTENSION_CONTEXT_OP

        if _ctx is not None:
            ctx = _ctx
            scope = ctx.game_scope
        else:
            if isinstance(instance_or_scope, str):
                scope = instance_or_scope.strip()
            else:
                scope = self._safe_game_scope(instance_or_scope)
            if not scope:
                return False
            with self._context_lock:
                self._revoked_extension_scopes.pop(scope, None)
                ctx = self._extension_contexts.pop(scope, None)
            if ctx is None:
                return False
        if self._transport_alive() and ctx.generation == self.process_generation:
            try:
                self._call(
                    RELEASE_EXTENSION_CONTEXT_OP,
                    {"game_scope": scope, "handle": ctx.handle},
                    receipt=False,
                )
            except Exception:
                logger.debug("failed to release extension context for %s", scope, exc_info=True)
        return True

    def __enter__(self) -> "RemoteRulesetRuntimeAdapter":
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()

    def _call(
        self,
        operation: str,
        payload: dict[str, Any],
        *,
        live_state: Any = None,
        request_id: str | None = None,
        receipt_payload: dict[str, Any] | None = None,
        receipt: bool = False,
    ) -> Any:
        """Send one runtime RPC.

        Only deterministic, replay-safe intent operations opt into durable
        receipts.  Read/query calls use one-off request ids, so receipting them
        would flood the bounded 256-entry cache and evict the receipts that
        actually protect mutations.
        """
        request = {
            "protocol_version": 1,
            "runtime_id": self.runtime_id,
            "runtime_version": self.runtime_version,
            "request_id": request_id or self._request_id_factory(),
            "operation": operation,
            "payload": payload,
        }
        receipt_request = None
        if receipt_payload is not None:
            receipt_request = {**request, "payload": receipt_payload}
        response = self._probe.call_sync(
            request, live_state=live_state, receipt_request=receipt_request,
            receipt=receipt,
        )
        if response.get("ok") is False:
            raise RuntimeProbeError(str(response.get("error") or "remote runtime rejected request"))
        if "result" not in response:
            raise RuntimeProbeError("remote runtime response has no result")
        return response["result"]

    @staticmethod
    def _dto(value: Any, field: str) -> Any:
        result: Any
        if isinstance(value, dict):
            result = deepcopy(value)
        elif isinstance(value, (list, tuple, str, int, float, bool)) or value is None:
            result = deepcopy(value)
        elif callable(getattr(value, "getstate", None)):
            result = {"state": value.getstate()}
        elif callable(getattr(value, "to_dict", None)):
            result = value.to_dict()
        else:
            raise RuntimeProbeError(f"{field} is not JSON DTO compatible")
        try:
            result = json.loads(json.dumps(result, ensure_ascii=False))
        except (TypeError, ValueError) as exc:
            raise RuntimeProbeError(f"{field} is not JSON serializable") from exc
        return result

    @staticmethod
    def _rule_dto(rule: Any) -> Any:
        """Send the rule's template, never the host's rule object.

        ``RuleSystem`` is a host-side behaviour object with no wire form; its
        ``template`` is the canonical JSON the child is allowed to read.  Call
        sites pass the object, so the unwrapping belongs here rather than in
        every service that calls a remote runtime.
        """

        template = getattr(rule, "template", None)
        return RemoteRulesetRuntimeAdapter._dto(
            rule if template is None else template, "rule",
        )

    def _instance_dto(self, instance: Any) -> dict[str, Any]:
        """Serialize the instance, plus the adventure graph when it is needed.

        The persisted instance shape is the wire contract for every runtime, so
        the projection has to ride along with it rather than in a sibling field:
        the child rebuilds an instance from this object and nothing else.
        """

        dto = self._dto(instance, "instance")
        if isinstance(dto, dict):
            modules = dto.get("modules")
            slot = modules.get("ruleset_runtime") if isinstance(modules, dict) else None
            if isinstance(slot, dict) and "event_ledger" in slot:
                slot["event_ledger"] = remote_event_receipts.child_ledger(slot["event_ledger"])
        if not isinstance(dto, dict) or not self.capabilities.adventure_projection:
            return dto
        if self._adventure_resolver is None:
            return dto
        from src.rulesets.adventure_projection import project_bound_adventure

        projection = project_bound_adventure(
            instance, self._adventure_resolver,
            locale=str(getattr(instance, "language", "") or ""),
        )
        if projection:
            dto["adventure"] = projection
        return dto

    def game_binding(self, rule: Any, locale: str) -> dict[str, Any]:
        """Name the runtime that owns this rule's versioned save state.

        ``VersionedStateRuntime`` requires the binding before any ruleset state
        is written, so a remote runtime that declares ``versioned_state`` must
        answer it exactly like a built-in one.  The host keeps transaction,
        save and upgrade ownership; the runtime only states its own identity
        and schema version (ADR-0014 §4).
        """

        result = self._call("game_binding", {"rule": self._rule_dto(rule), "locale": locale})
        if not isinstance(result, dict):
            raise RuntimeProbeError("remote game_binding result must be an object")
        reported_runtime_id = result.get("runtime_id")
        if reported_runtime_id is not None and reported_runtime_id != self.runtime_id:
            raise RuntimeProbeError(
                "remote game_binding runtime_id does not match the declared runtime"
            )
        reported_runtime_version = result.get("runtime_version")
        if reported_runtime_version is not None and (
            isinstance(reported_runtime_version, bool)
            or not isinstance(reported_runtime_version, int)
            or reported_runtime_version != self.runtime_version
        ):
            raise RuntimeProbeError(
                "remote game_binding runtime_version does not match the declared runtime"
            )
        reported = result.get("contract_version")
        if reported is None:
            return {**result, "contract_version": self.contract_version}
        try:
            reported_version = parse_contract_version(reported)
        except ValueError as exc:
            raise RuntimeProbeError("remote game_binding contract_version is invalid") from exc
        if reported_version != self.contract_version:
            raise RuntimeProbeError(
                "remote game_binding contract_version does not match the declared contract"
            )
        return result

    def describe_experience(self, rule: Any, locale: str) -> dict[str, Any]:
        return self._call("describe_experience", {"rule": self._rule_dto(rule), "locale": locale})

    def supported_extension_kinds(self) -> frozenset[str]:
        """Return negotiated custom content kinds (empty when undeclared or unverified)."""

        if not self.capabilities.extension_types or self._extension_negotiation is None:
            return frozenset()
        if not getattr(self._extension_negotiation, "supported", False):
            return frozenset()
        return frozenset(spec.kind for spec in self._extension_negotiation.kinds)

    def negotiate_extension_types(self) -> Any:
        """Optionally negotiate supported custom content kinds with the provider.

        Legacy providers that do not declare ``capabilities.extension_types``
        never receive this RPC and safely resolve to ``supported=False``.
        """
        from src.rulesets.external_types import (
            ExternalTypeNegotiation,
            NEGOTIATE_EXTENSION_TYPES_OP,
            normalize_negotiation_response,
        )

        if not self.capabilities.extension_types:
            if self._extension_negotiation is not None:
                return self._extension_negotiation
            result = ExternalTypeNegotiation(
                supported=False,
                runtime_id=self.runtime_id,
                runtime_version=self.runtime_version,
                contract_version=self.contract_version,
                kinds=(),
                reason="not_declared",
            )
            self._extension_negotiation = result
            return result
        if self._extension_negotiation is not None and not getattr(self._extension_negotiation, "supported", False):
            return self._extension_negotiation
        try:
            raw = self._call(
                NEGOTIATE_EXTENSION_TYPES_OP,
                {
                    "host_contract_version": self.contract_version,
                    "expected_runtime_id": self.runtime_id,
                    "expected_runtime_version": self.runtime_version,
                },
            )
            normalized = normalize_negotiation_response(
                raw,
                expected_runtime_id=self.runtime_id,
                expected_runtime_version=self.runtime_version,
                expected_contract_version=self.contract_version,
            )
        except Exception:
            logger.warning(
                "external runtime %s extension_types negotiation failed; disabling capability",
                self.runtime_id,
                exc_info=True,
            )
            normalized = ExternalTypeNegotiation(
                supported=False,
                runtime_id=self.runtime_id,
                runtime_version=self.runtime_version,
                contract_version=self.contract_version,
                kinds=(),
                reason="unsupported_operation",
            )
        if not normalized.supported:
            # Latch failure directly on the adapter so retries cannot re-enable or re-probe.
            self.capabilities = _dataclass_replace(self.capabilities, extension_types=False)
        self._extension_negotiation = normalized
        return normalized

    def validate_external_definitions(
        self,
        kind: str,
        records: Any,
        *,
        authorization: Any,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        """Validate authorized custom-kind definitions via the negotiated remote RPC.

        Execution authorization is checked BEFORE negotiation and payload building
        so an unauthorized/unselected/mismatched call sends zero RPCs.
        """
        from src.rulesets.external_types import (
            VALIDATE_DEFINITIONS_OP,
            build_definition_validation_payload,
            normalize_definition_validation_response,
            verify_definition_authorization,
        )

        auth_error = verify_definition_authorization(
            authorization, runtime_id=self.runtime_id, kind=kind,
        )
        if auth_error is not None:
            raise RuntimeProbeError(auth_error)
        if not self.capabilities.extension_types or self._extension_negotiation is None:
            raise RuntimeProbeError("external runtime has not negotiated extension types")
        spec = self._extension_negotiation.spec_for(kind)
        if spec is None:
            raise RuntimeProbeError(f"external runtime does not support extension kind: {kind}")
        try:
            payload, submitted_ids = build_definition_validation_payload(
                kind=kind,
                spec=spec,
                source_id=authorization.source_package_id,
                target_runtime_id=self.runtime_id,
                records=records,
            )
        except ValueError as exc:
            raise RuntimeProbeError(str(exc)) from exc
        raw = self._call(VALIDATE_DEFINITIONS_OP, payload, request_id=request_id)
        try:
            return normalize_definition_validation_response(
                raw,
                expected_runtime_id=self.runtime_id,
                expected_runtime_version=self.runtime_version,
                submitted_ids=submitted_ids,
            )
        except ValueError as exc:
            raise RuntimeProbeError(str(exc)) from exc

    def _reject_client_overrides(self, payload: Any) -> None:
        from src.rulesets.external_types import reject_client_extension_overrides

        try:
            reject_client_extension_overrides(payload)
        except ValueError as exc:
            raise RuntimeProbeError(str(exc)) from exc

    def _with_extension_context(self, payload: dict[str, Any], instance: Any) -> dict[str, Any]:
        ctx_dto = self._active_extension_context(instance)
        if ctx_dto is None:
            return payload
        return {**payload, "extension_context": ctx_dto}

    def builder_choices(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        self._reject_client_overrides(draft)
        payload = self._with_extension_context({"rule": self._rule_dto(rule), "draft": draft}, instance)
        return self._call("builder_choices", payload)

    def validate_character(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> list[str]:
        self._reject_client_overrides(draft)
        payload = self._with_extension_context({"rule": self._rule_dto(rule), "draft": draft}, instance)
        result = self._call("validate_character", payload)
        if not isinstance(result, list):
            raise RuntimeProbeError("remote validate_character result must be a list")
        return [str(item) for item in result]

    def derive_character(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        self._reject_client_overrides(draft)
        payload = self._with_extension_context({"rule": self._rule_dto(rule), "draft": draft}, instance)
        return self._call("derive_character", payload)

    def finalize_character(self, rule: Any, draft: dict[str, Any], *, instance: Any = None) -> dict[str, Any]:
        self._reject_client_overrides(draft)
        payload = self._with_extension_context({"rule": self._rule_dto(rule), "draft": draft}, instance)
        return self._call("finalize_character", payload)

    def normalize_character_submission(
        self, rule: Any, character: dict[str, Any], locale: str = "", *, instance: Any = None,
    ) -> dict[str, Any]:
        del instance  # in-process content context is never serialized to external runtimes
        self._reject_client_overrides(character)
        return self._call(
            "normalize_character_submission",
            {"rule": self._rule_dto(rule), "character": character, "locale": locale},
        )

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        result = self._call("available_intents", {"instance": self._instance_dto(instance), "actor_id": actor_id})
        if not isinstance(result, list):
            raise RuntimeProbeError("remote available_intents result must be a list")
        return result

    def next_automatic_intent(self, instance: Any) -> dict[str, Any] | None:
        """Return one server-owned automatic intent, or ``None`` when done.

        ``AutomaticIntentRuntime`` drives enemies, companions and AI-hosted
        seats without asking the model for a rules action.  A remote runtime
        opts in with ``capabilities.automatic_intents`` before this optional
        RPC is sent. Without that declaration there is no automatic ladder,
        even though this adapter structurally satisfies the protocol. Once
        declared, RPC errors must propagate so the host can reject/roll back
        the submission; only a successful null response ends the ladder.
        The host resolves returned intents through the normal
        ``resolve_intent`` / ``apply_event_batch`` chain.
        """

        if not self.capabilities.automatic_intents:
            return None
        result = self._call(
            "next_automatic_intent", {"instance": self._instance_dto(instance)},
        )
        if result is None:
            return None
        if not isinstance(result, dict):
            raise RuntimeProbeError(
                "remote next_automatic_intent result must be an object or null"
            )
        return result

    def expire_world_clock(self, instance: Any) -> dict[str, Any]:
        """Sweep due field effects computed by the remote runtime.

        The built-in runtime owns ``expire_world_clock`` locally; a remote
        runtime computes due event batches in its own process, and the host
        applies them one by one through ``apply_event_batch`` so ledger,
        version and replay protections stay on the host side.  This optional
        RPC is only sent when the runtime declares ``capabilities.world_clock_expiry``;
        without it the runtime has no field expiry semantics to sweep.
        """

        if not self.capabilities.world_clock_expiry:
            return {"ok": True, "applied": False, "event_batches": []}
        result = self._call(
            "expire_world_clock", {"instance": self._instance_dto(instance)},
        )
        if not isinstance(result, dict):
            raise RuntimeProbeError("remote expire_world_clock result must be an object")
        if result.get("ok") is False:
            raise RuntimeProbeError(
                str(result.get("error") or "remote runtime rejected world-clock expiry")
            )
        raw_batches = result.get("event_batches")
        if raw_batches is None:
            raw_batches = []
        if not isinstance(raw_batches, list):
            raise RuntimeProbeError(
                "remote expire_world_clock event_batches must be a list"
            )
        event_batches: list[dict[str, Any]] = []
        applied_result: dict[str, Any] | None = None
        for batch in raw_batches:
            if not isinstance(batch, dict):
                raise RuntimeProbeError(
                    "remote expire_world_clock batch must be an object"
                )
            applied = self.apply_event_batch(instance, batch)
            if not isinstance(applied, dict) or applied.get("applied") is not True:
                raise RuntimeProbeError("remote world-clock expiry batch was not applied")
            event_batches.append(batch)
            applied_result = applied
        if not event_batches:
            return {"ok": True, "applied": False, "event_batches": []}
        return {
            "ok": True, "applied": True,
            "event_batches": event_batches, "applied_result": applied_result,
        }

    def prepare_intent_submission(
        self, intent: dict[str, Any], requester_id: str, requester_is_gm: bool,
        instance: Any,
    ) -> dict[str, Any]:
        self._reject_client_overrides(intent)
        result = self._call(
            "prepare_intent_submission",
            {"intent": intent, "requester_id": requester_id, "requester_is_gm": requester_is_gm},
            request_id=(f"prepare:{_game_scope(instance)}:{intent['intent_id']}"
                        if isinstance(intent.get("intent_id"), str) and intent["intent_id"] else None),
            receipt_payload={
                "intent": _without_entropy(intent),
                "requester_id": requester_id,
                "requester_is_gm": requester_is_gm,
            },
            receipt=True,
        )
        if not isinstance(result, dict):
            raise RuntimeProbeError("remote prepare_intent_submission result must be an object")
        return result

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
        self._reject_client_overrides(intent)
        return self._call("validate_intent", {"instance": self._instance_dto(instance), "intent": intent})

    def validate_sequential_plan(
        self, instance: Any, plan: dict[str, Any],
        requester_id: str, requester_is_gm: bool,
    ) -> dict[str, Any]:
        self._reject_client_overrides(plan)
        result = self._call(
            "validate_sequential_plan",
            {"instance": self._instance_dto(instance), "plan": plan,
             "requester_id": requester_id, "requester_is_gm": requester_is_gm},
            request_id=(f"seq-validate:{_game_scope(instance)}:{plan['intent_id']}"
                        if isinstance(plan.get("intent_id"), str) and plan["intent_id"] else None),
            receipt_payload={
                "plan": _without_entropy(plan),
                "requester_id": requester_id,
                "requester_is_gm": requester_is_gm,
            },
            receipt=True,
        )
        if not isinstance(result, dict):
            raise RuntimeProbeError("remote sequential plan validation must be an object")
        return result

    def resolve_sequential_step(
        self, instance: Any, step: dict[str, Any], rng: Any, plan_id: str = "",
    ) -> dict[str, Any]:
        self._reject_client_overrides(step)
        # 复审 P1-01：步骤 ID（step-1/step-2）只在单个计划内唯一——收据身份
        # 必须携带父计划的 intent_id，否则同局连续两个计划会互串步骤结果。
        return self._call(
            "resolve_sequential_step",
            {"instance": self._instance_dto(instance), "step": step,
             "rng": self._dto(rng, "rng"), "plan_id": plan_id},
            request_id=(f"seq-resolve:{_game_scope(instance)}:{plan_id}:{step['step_id']}"
                        if isinstance(step.get("step_id"), str) and step["step_id"] else None),
            receipt_payload={"plan_id": plan_id, "step": deepcopy(step)},
            receipt=True,
        )

    def resolve_intent(self, instance: Any, intent: dict[str, Any], rng: Any) -> dict[str, Any]:
        self._reject_client_overrides(intent)
        payload = self._with_extension_context(
            {"instance": self._instance_dto(instance), "intent": intent, "rng": self._dto(rng, "rng")},
            instance,
        )
        return self._call(
            "resolve_intent",
            payload,
            request_id=(f"intent:{_game_scope(instance)}:{intent['intent_id']}"
                        if isinstance(intent.get("intent_id"), str) and intent["intent_id"] else None),
            receipt_payload={"intent": _without_entropy(intent)},
            receipt=True,
        )

    def preview_intent(self, instance: Any, intent: dict[str, Any], rng: Any) -> dict[str, Any]:
        """Resolve a dry run: same operation, no receipt.

        预览是"如果我这么做会怎样"，宿主不该因此记住任何东西——包括磁盘上的收据
        账本。而且预览用的是客户端自己生成的 `intent_id`：若像 `resolve_intent`
        那样拿它当收据身份，一次真实施放只要复用同一个 id 就会命中收据、**重放
        预览在副本上用定种骰算出来的批次**（那些数字不是这局的骰）。所以这里既
        不带 request_id 也不带 receipt——一个一次性 id，一次不查账也不记账的调用。
        """

        self._reject_client_overrides(intent)
        return self._call(
            "resolve_intent",
            {"instance": self._instance_dto(instance), "intent": intent, "rng": self._dto(rng, "rng")},
            receipt=False,
        )

    def project_intent_result(
        self, instance: Any, result: dict[str, Any], viewer_id: str, viewer_is_gm: bool,
    ) -> dict[str, Any]:
        """Project an intent/automation payload for one viewer.

        ``apply_event_batch`` results and automation batches can contain
        GM-only world truth, so a non-GM viewer must never receive them raw.
        Runtimes that declare ``capabilities.intent_result_projection`` shape
        their own public projection over an explicit RPC (read-only, never
        receipted). If the RPC is unavailable, non-GMs receive the minimal
        envelope and GM viewers keep the full payload.
        """

        if not isinstance(result, dict):
            raise RuntimeProbeError("remote intent result must be an object")
        if self.capabilities.intent_result_projection:
            try:
                projected = self._call(
                    "project_intent_result",
                    {
                        "instance": self._instance_dto(instance),
                        "result": deepcopy(result),
                        "viewer_id": viewer_id,
                        "viewer_is_gm": viewer_is_gm,
                    },
                    receipt=False,
                )
                if isinstance(projected, dict):
                    return deepcopy(projected)
            except RuntimeProbeError:
                pass
            logger.warning("Intent result projection unavailable for runtime %s", self.runtime_id)
        if viewer_is_gm:
            return deepcopy(result)
        return _safe_non_gm_result(result)

    def resolve_narrative_checks(
        self,
        instance: Any,
        requests: list[dict[str, Any]],
        rng: Any = None,
    ) -> list[dict[str, Any]]:
        """Ask the runtime to roll free-text checks the core cannot roll."""

        result = self._call(
            "resolve_narrative_checks",
            {
                "instance": self._instance_dto(instance),
                "requests": [deepcopy(item) for item in requests],
                "rng": self._dto(rng, "rng"),
            },
        )
        if not isinstance(result, list):
            raise RuntimeProbeError("remote resolve_narrative_checks result must be a list")
        return result

    def apply_event_batch(self, instance: Any, batch: dict[str, Any]) -> dict[str, Any]:
        from src.engine.modules import ruleset_runtime

        remote_event_receipts.batch_identity(batch)
        scope = _game_scope(instance)
        ruleset_runtime.require_writable(instance)
        if ruleset_runtime.bound_runtime_id(instance) != self.runtime_id:
            raise RuntimeProbeError("remote event batch runtime binding mismatch")
        # Read without materializing/repairing any live module on rejection.
        slot = instance.modules.get("ruleset_runtime", {})
        current = deepcopy(slot.get("event_ledger", []))
        replayed = remote_event_receipts.replay(
            current, batch, self.runtime_id, self.runtime_version, scope,
        )
        if replayed is not None:
            return replayed
        instance_dto = self._instance_dto(instance)
        result = self._call(
            "apply_event_batch",
            {"instance": instance_dto, "batch": batch},
            live_state=instance_dto,
            request_id=f"batch:{scope}:{batch['batch_id']}",
            # A transport success is not an application receipt. After rollback
            # it may be reused only against the very same aggregate pre-image.
            receipt_payload={"batch": deepcopy(batch), "base": remote_event_receipts.digest(instance_dto)},
            receipt=True,
        )
        if not isinstance(result, dict):
            raise RuntimeProbeError("remote apply_event_batch result must be an object")
        # R02 state bridge: an external runtime may return its opaque state and
        # append-only ledger as JSON DTOs.  The host writes them through the
        # existing ruleset_runtime module owner; it never accepts a live object
        # or an arbitrary instance patch from the transport.
        bridge_keys = {"state", "event_ledger", "character_sheets"}
        if bridge_keys.intersection(result):
            state, ledger = self._validate_state_bridge(instance, batch, result)
            sheets = self._validate_sheet_bridge(instance, result)
            public_result = {key: deepcopy(value) for key, value in result.items()
                             if key not in bridge_keys}
            # A rejected/no-op child must not smuggle a post-image into a new
            # ledger version. Historical replays were already handled above.
            if (
                result.get("ok") is False
                or result.get("applied") is False
                or result.get("replayed") is True
                or result.get("duplicate") is True
            ):
                raise RuntimeProbeError("remote bridge did not apply a new batch")
            ledger = remote_event_receipts.record(
                current, ledger, batch, public_result,
                self.runtime_id, self.runtime_version, scope,
            )
            # Validation above is deliberately complete before any owner slot
            # is touched.  A malformed child response therefore cannot leave
            # state, ledger and sheets half-updated.
            if state is not None:
                ruleset_runtime.replace_state(instance, state)
            if ledger is not None:
                ruleset_runtime.replace_event_ledger(instance, ledger)
            for uid, sheet in sheets.items():
                instance.set_character_sheet(uid, sheet)
            return public_result
        # Without bridge keys, enforce fail-closed result semantics so a
        # rejection, unbacked replay claim, or no-op cannot be mistaken for a
        # state-advancing success.
        if result.get("replayed") is True or result.get("duplicate") is True:
            raise RuntimeProbeError("remote batch claimed replay without host receipt")
        if result.get("ok") is False:
            return {**deepcopy(result), "ok": False, "applied": False}
        if result.get("applied") is not True:
            return {**deepcopy(result), "applied": False}
        if self.capabilities.versioned_state:
            raise RuntimeProbeError(
                "remote versioned runtime applied batch without state or sheet bridge",
            )
        return deepcopy(result)

    def _validate_sheet_bridge(
        self, instance: Any, result: dict[str, Any],
    ) -> dict[str, dict[str, Any]]:
        """Validate an authoritative runtime's character-sheet handoff.

        A runtime that keeps ``hp``/``mp``/inventory inside the sheet it was
        given must be able to hand the mutated sheet back: the process owns the
        rules, the host owns persistence.  The bridge is deliberately narrow—
        only seats that already exist on the roster, only their
        ``character_sheet`` slot, whole-sheet replacement, bounded size—so a
        broken or hostile runtime cannot invent, delete or re-parent a player.
        """

        raw = result.get("character_sheets")
        if raw is None:
            return {}
        if not isinstance(raw, dict) or len(raw) > MAX_SHEET_BRIDGE_ROWS:
            raise RuntimeProbeError("remote character sheet bridge is invalid")
        players = getattr(instance, "players", None)
        if not isinstance(players, dict):
            raise RuntimeProbeError("remote character sheet bridge needs a roster")
        sheets: dict[str, dict[str, Any]] = {}
        for uid, sheet in raw.items():
            if (not isinstance(uid, str) or not uid or uid not in players
                    or not isinstance(players[uid], dict)):
                raise RuntimeProbeError("remote character sheet bridge names an unknown seat")
            if not isinstance(sheet, dict):
                raise RuntimeProbeError("remote character sheet must be an object")
            payload = self._dto(sheet, "remote character sheet")
            if not isinstance(payload, dict):
                raise RuntimeProbeError("remote character sheet must be an object")
            try:
                encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            except (TypeError, ValueError) as exc:
                raise RuntimeProbeError("remote character sheet is not JSON serializable") from exc
            if len(encoded) > MAX_CHARACTER_SHEET_BYTES:
                raise RuntimeProbeError("remote character sheet is too large")
            sheets[uid] = payload
        return sheets

    def _validate_state_bridge(
        self, instance: Any, batch: dict[str, Any], result: dict[str, Any],
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]] | None]:
        """Validate an opaque state/ledger handoff before mutating host state.

        The child owns the opaque contents, but it may only append to the
        host's already persisted ledger.  This keeps restart recovery and
        replay deterministic without allowing a runtime process to erase or
        reorder another owner's history.

        A runtime that owns no versioned state answers with neither key; that
        is not an error, it simply has nothing to hand back.
        """

        state = result.get("state")
        ledger = result.get("event_ledger")
        if state is None and ledger is None:
            return None, None
        if not isinstance(state, dict) or not isinstance(ledger, list):
            raise RuntimeProbeError("remote event batch state bridge is invalid")
        state = self._dto(state, "remote state")
        ledger = self._dto(ledger, "remote event ledger")
        if not isinstance(state, dict) or not isinstance(ledger, list):
            raise RuntimeProbeError("remote event batch state bridge is invalid")
        if len(ledger) > MAX_EVENT_LEDGER_ROWS:
            raise RuntimeProbeError("remote event ledger is too large")
        ids: list[str] = []
        for row in ledger:
            if not isinstance(row, dict):
                raise RuntimeProbeError("remote event ledger row must be an object")
            if remote_event_receipts.RECEIPT_KEY in row:
                raise RuntimeProbeError("remote event ledger contains reserved host receipt metadata")
            batch_id = str(row.get("batch_id") or "").strip()
            if not batch_id or len(batch_id) > MAX_EVENT_BATCH_ID_LENGTH:
                raise RuntimeProbeError("remote event ledger row has an invalid batch id")
            if batch_id in ids:
                raise RuntimeProbeError("remote event ledger contains duplicate batch ids")
            ids.append(batch_id)

        current = remote_event_receipts.child_ledger(
            instance.modules.get("ruleset_runtime", {}).get("event_ledger", []),
        )
        if not isinstance(current, list) or len(current) > MAX_EVENT_LEDGER_ROWS:
            raise RuntimeProbeError("host event ledger is invalid")
        current_ids: list[str] = []
        for row in current:
            if not isinstance(row, dict):
                raise RuntimeProbeError("host event ledger row is invalid")
            row_id = str(row.get("batch_id") or "").strip()
            if not row_id or row_id in current_ids:
                raise RuntimeProbeError("host event ledger has invalid batch ids")
            current_ids.append(row_id)
        if ids[: len(current_ids)] != current_ids:
            raise RuntimeProbeError("remote event ledger must preserve host history")
        # 复审 P1-02：历史前缀必须与宿主持久账本**逐字段一致**——ID 不变而
        # 内容被改写同样属于篡改，拒绝写入任何状态。（状态对宿主是不透明
        # DTO，"无事件却推进状态"无法在桥上判定，由运行时侧的版本化状态
        # 契约与存档投影负责。）
        if ledger[: len(current)] != deepcopy(current):
            raise RuntimeProbeError("remote event ledger rewrote persisted history")
        if len(ids) > len(current_ids):
            expected_batch_id = str(batch.get("batch_id") or "").strip()
            if expected_batch_id and ids[-1] != expected_batch_id:
                raise RuntimeProbeError("remote event ledger appended the wrong batch")
        return deepcopy(state), deepcopy(ledger)

    def memory_deltas_from_event_batch(
        self, batch: dict[str, Any], instance: Any,
    ) -> list[dict[str, Any]]:
        result = self._call(
            "memory_deltas_from_event_batch",
            {"batch": batch, "instance": self._instance_dto(instance)},
        )
        if not isinstance(result, list):
            raise RuntimeProbeError("remote memory deltas result must be a list")
        return result

    def gameplay_view(
        self, instance: Any, viewer_id: str = "", viewer_is_gm: bool = False,
    ) -> dict[str, Any]:
        return self._call(
            "gameplay_view",
            {"instance": self._instance_dto(instance), "viewer_id": viewer_id, "viewer_is_gm": viewer_is_gm},
        )

    def build_llm_view(self, instance: Any) -> dict[str, Any]:
        return self._call("build_llm_view", {"instance": self._instance_dto(instance)})

    def project_legacy_character(self, character: dict[str, Any]) -> dict[str, Any]:
        return self._call("project_legacy_character", {"character": character})

    def migrate_state(self, payload: dict[str, Any], from_version: int) -> dict[str, Any]:
        return self._call("migrate_state", {"payload": payload, "from_version": from_version})
