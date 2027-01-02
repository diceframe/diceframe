"""Sandboxed mechanics integration for ruleset gameplay responses (L3c).

Ruleset-neutral glue extracted from :mod:`src.webui.services.ruleset_gameplay`
so that service stays under the file-size hotspot ratchet:

* live admission and active-combat inspection shared by native and mechanics
  gameplay paths;
* the additive ``mechanics_derived`` / ``mechanics_actions`` projection;
* the ``mechanics.action`` intent submission built on the staged transaction
  runner (which the caller passes as a callback, keeping this module free of
  ``src.webui.services`` imports).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Mapping
from copy import deepcopy
from typing import Any

from src.adventures import binding_matches
from src.engine import module_hooks, progression
from src.engine.action_gate import (
    GateRequest, ROUND_PROCESSING, SOURCE_INTENT, STRUCTURED_INTENT_POLICY, evaluate,
)
from src.engine.modules import ruleset_runtime, session_stats
from src.localization.messages import t
from src.rulesets.contracts import AdventureBindingMigrationRuntime

logger = logging.getLogger("trpg")

TransactionRunner = Callable[..., Awaitable[Any]]
ResponseProjector = Callable[..., Awaitable[dict[str, Any]]]


def _error(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error_code": code, "code": code, "error": message}


def intent_write_error(
    instance: Any, requester_id: str, requester_is_gm: bool = False,
) -> dict[str, Any] | None:
    """Check live admission under the state lock, before any transaction writes."""

    code = evaluate(
        instance,
        GateRequest(actor_uid=requester_id, source=SOURCE_INTENT, requester_is_gm=requester_is_gm),
        STRUCTURED_INTENT_POLICY,
    )
    if not code:
        return None
    return _error(
        code,
        t("webui.services.ruleset_gameplay.round_processing_retry_later")
        if code == ROUND_PROCESSING else t("webui.services.ruleset_gameplay.player_not_in_game"),
    )


def active_combat(instance: Any) -> dict[str, Any] | None:
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, dict) else None
    if isinstance(combat, dict) and combat.get("status") == "active":
        return combat
    return None


def _binding_combat_indices(dependencies: Any, instance: Any) -> tuple[int, int]:
    factory = getattr(dependencies, "mechanics_binding", None)
    runtime_id = ruleset_runtime.bound_runtime_id(instance)
    if not callable(factory) or not runtime_id:
        return 0, 0
    binding = factory(runtime_id)
    if binding is None:
        return 0, 0
    return binding.combat_indices(instance)


def _binding_entity_resolver(
    dependencies: Any, instance: Any, actor_ref: str, viewer_is_gm: bool,
) -> Any:
    factory = getattr(dependencies, "mechanics_binding", None)
    runtime_id = ruleset_runtime.bound_runtime_id(instance)
    if not callable(factory) or not runtime_id:
        return None
    binding = factory(runtime_id)
    resolver_factory = getattr(binding, "entity_resolver", None)
    if not callable(resolver_factory):
        return None
    try:
        return resolver_factory(instance, actor_ref=actor_ref, viewer_is_gm=viewer_is_gm)
    except Exception:
        return None


async def ensure_compatible_adventure_binding(
    dependencies: Any,
    runtime: Any,
    instance: Any,
) -> dict[str, Any] | None:
    binding = dict(getattr(instance, "adventure_binding", {}) or {})
    if not binding:
        return None
    try:
        args = (
            str(binding.get("adventure_id") or ""),
            runtime,
            str(getattr(instance, "world_id", "") or ""),
            str(getattr(instance, "language", "") or ""),
            str(binding.get("source_kind") or ""),
            str(binding.get("source_id") or ""),
        )
        try:
            expected = dependencies.resolve_adventure_binding(
                *args, rule_id=str(getattr(instance, "rule_id", "") or ""),
            )
        except TypeError:
            try:
                expected = dependencies.resolve_adventure_binding(*args)
            except TypeError:
                # Older standalone harnesses expose the original four-argument
                # resolver.  Production composition always uses the rule-aware
                # signature above; this branch cannot select a rule in a real
                # WebAPI process.
                expected = dependencies.resolve_adventure_binding(*args[:4])
    except ValueError as exc:
        return _error("INCOMPATIBLE_ADVENTURE", str(exc))
    # FIX-02 §4.2：形状感知比较——旧存档的 5 字段绑定与重新解析出的来源感知
    # 绑定视为同一包；只有包身份真的变了才进入迁移/失败路径。
    if binding_matches(binding, expected):
        return None
    if not isinstance(runtime, AdventureBindingMigrationRuntime):
        return _error(
            "INCOMPATIBLE_ADVENTURE",
            "bound adventure package is missing or has changed",
        )
    migrated = runtime.migrate_adventure_binding(instance, expected)
    if migrated is None:
        return _error(
            "INCOMPATIBLE_ADVENTURE",
            "bound adventure package is missing or has changed",
        )
    if migrated:
        await dependencies.save_instance(instance)
    return None


def mechanics_response_overlay(
    dependencies: Any,
    instance: Any,
    requester_id: str,
    requester_is_gm: bool,
) -> dict[str, Any]:
    """Additive mechanics projection (``mechanics_derived`` / ``mechanics_actions``).

    Only active when a hook service is injected and the requester owns a
    player entity.  Any failure is swallowed so the legacy gameplay response
    is never broken by a sandbox contribution.
    """

    service = dependencies.mechanics
    if service is None or not requester_id:
        return {}
    players = getattr(instance, "players", None)
    if not isinstance(players, Mapping) or requester_id not in players:
        return {}
    factory = getattr(dependencies, "mechanics_binding", None)
    if callable(factory):
        runtime_id = ruleset_runtime.bound_runtime_id(instance)
        if not runtime_id or factory(runtime_id) is None:
            return {}
    round_index, turn_index = _binding_combat_indices(dependencies, instance)
    subject_ref = f"player:{requester_id}"
    locale = str(getattr(instance, "language", "") or "en")
    entity_resolver = _binding_entity_resolver(
        dependencies, instance, subject_ref, requester_is_gm,
    )
    overlay: dict[str, Any] = {}
    try:
        derived = service.derive_overlay(
            instance,
            subject_ref=subject_ref,
            viewer_is_gm=requester_is_gm,
            locale=locale,
            round_index=round_index,
            turn_index=turn_index,
            entity_resolver=entity_resolver,
        )
        overlay["mechanics_derived"] = dict(derived.derived)
    except Exception:
        logger.debug("mechanics derive overlay skipped", exc_info=True)
    try:
        actions = service.available_actions(
            instance,
            subject_ref=subject_ref,
            viewer_is_gm=requester_is_gm,
            locale=locale,
            scope="actor",
            round_index=round_index,
            turn_index=turn_index,
            entity_resolver=entity_resolver,
        )
        overlay["mechanics_actions"] = [dict(item) for item in actions.actions]
    except Exception:
        logger.debug("mechanics actions overlay skipped", exc_info=True)
    return overlay


async def submit_mechanics_action(
    dependencies: Any,
    instance: Any,
    rule: Any,
    runtime: Any,
    requester_id: str,
    requester_is_gm: bool,
    body: Mapping[str, Any],
    *,
    execute_transaction: TransactionRunner,
    response_for_live: ResponseProjector,
) -> dict[str, Any]:
    """Route one ``mechanics.action`` intent through the staged runner (L3c)."""

    if dependencies.mechanics is None or dependencies.mechanics_binding is None:
        return _error(
            "mechanics_unavailable",
            t("webui.services.ruleset_gameplay.mechanics_unavailable"),
        )
    runtime_id = str(getattr(runtime, "runtime_id", "") or "")
    binding = dependencies.mechanics_binding(runtime_id)
    if binding is None:
        return _error(
            "mechanics_unavailable",
            t("webui.services.ruleset_gameplay.mechanics_unavailable"),
        )
    effective_requester = str(instance.gm_uid or "") if requester_is_gm else requester_id
    raw_intent = deepcopy(dict(body))
    raw_intent.pop("preview", None)
    raw_intent["submitted_by"] = effective_requester

    async def preflight() -> dict[str, Any] | None:
        current = dependencies.get_instance(instance.game_key)
        if current is None or current is not instance:
            return _error("GAME_CHANGED", t("webui.services.ruleset_gameplay.game_replaced_refresh"))
        admission = intent_write_error(current, requester_id, requester_is_gm)
        if admission:
            return admission
        actor_admission = binding.admit_action(
            current, requester_id=effective_requester, requester_is_gm=requester_is_gm,
        )
        if actor_admission.error_code:
            return _error(
                actor_admission.error_code,
                actor_admission.error_detail or actor_admission.error_code,
            )
        if (
            ruleset_runtime.bound_runtime_id(current) != runtime.runtime_id
            or not ruleset_runtime.binding_contract_compatible(
                ruleset_runtime.read_binding(current), runtime,
            )
        ):
            return _error(
                "RULESET_BINDING_MISMATCH",
                t("webui.services.ruleset_gameplay.save_not_bound_to_runtime"),
            )
        progression.require_writable(current)
        session_stats.require_writable(current)
        ruleset_runtime.require_writable(current)
        if not current.run_writable():
            return _error(
                "run_not_writable",
                t("webui.services.ruleset_gameplay.run_not_writable"),
            )
        module_hooks.run(module_hooks.SEAT_PREFLIGHT, current)
        return await ensure_compatible_adventure_binding(dependencies, runtime, current)

    outcome = await execute_transaction(
        instance,
        runtime,
        raw_intent,
        effective_requester=effective_requester,
        requester_is_gm=requester_is_gm,
        preflight=preflight,
        save_instance=dependencies.save_instance,
        mechanics=dependencies.mechanics,
        binding=binding,
        is_combat_active=lambda target: active_combat(target) is not None,
    )
    if not outcome.ok:
        return outcome.error or _error(
            "INTENT_REJECTED",
            t("webui.services.ruleset_gameplay.mechanics_action_rejected"),
        )
    return await response_for_live(
        dependencies, rule, runtime, instance, effective_requester,
        requester_is_gm=requester_is_gm, result=outcome.result,
    )


__all__ = [
    "active_combat",
    "ensure_compatible_adventure_binding",
    "intent_write_error",
    "mechanics_response_overlay",
    "submit_mechanics_action",
]
