"""Transactional execution for server-owned ruleset intents."""

from __future__ import annotations

from src.engine import module_hooks

from collections.abc import Awaitable, Callable
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from src.engine import progression
from src.engine.dice_commit import (
    SERVER_PROVENANCE,
    is_batch_recorded,
    stamp_dice_provenance,
)
from src.engine.staged_transaction import fork_domain_state
from src.rulesets.contracts import (
    AutomaticIntentRuntime,
    HostedIntentChoiceRuntime,
    NarrativeDirectorAutomationRuntime,
    PublicTimelineProjectionRuntime,
)
from src.rulesets.apply_result import classify_apply_result


def append_public_timeline_entry(
    runtime: Any,
    instance: Any,
    batch: dict[str, Any],
    projection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Project one applied EventBatch into the shared public story feed.

    Owned by the ruleset layer because the projection itself is the runtime's
    (``public_timeline_projection``); the generic services only decide *when* it
    runs.  Every authoritative path that applies a batch -- a submitted intent
    and a control-change resume -- projects through this one function, so an
    AI-hosted turn is as visible in the public story as a human one.
    ``projection`` optionally carries ruleset-owned narration text that
    overrides the generic action/narration labels for this one entry.
    """

    progression.require_writable(instance)
    intent_type = str(batch.get("intent_type") or "")
    base_projection = runtime.public_timeline_projection(
        batch, str(getattr(instance, "language", "") or ""),
    )
    override = projection if isinstance(projection, dict) else {}
    action_text = str(override.get("action_text") or base_projection.get("action_text") or "")
    gm_response = str(override.get("gm_response") or base_projection.get("gm_response") or "")
    submitted_by = next(
        (
            str(event.get("submitted_by") or "")
            for event in batch.get("events", [])
            if isinstance(event, dict) and event.get("type") == "intent.submitted"
        ),
        "",
    )
    next_round = progression.advance_for_public_timeline(instance, instance.log)
    entry = {
        "round": next_round,
        "actions": [{
            "user_id": submitted_by,
            "text": action_text,
            "source": "ruleset_authority",
            "intent_type": intent_type,
            "operation_id": str(batch.get("intent_id") or ""),
        }],
        "gm_response": gm_response,
        "state_changes": [
            str(event.get("type") or "")
            for event in batch.get("events", [])
            if isinstance(event, dict) and str(event.get("type") or "") != "intent.submitted"
        ],
        "check_results": [],
        "swipes": [],
        "current_swipe": 0,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    instance.append_log_entry(entry)
    return entry


def advance_automatic_intents(
    runtime: AutomaticIntentRuntime,
    instance: Any,
    rng: Any,
    *,
    limit: int = 256,
    on_applied: Callable[[dict[str, Any], dict[str, Any]], None] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Resolve and apply server-owned automatic intents until the runtime stops.

    This is the single implementation of the deterministic automation ladder
    (enemies, companions and AI-hosted player seats): ask
    ``next_automatic_intent`` for one bounded operation, resolve it, apply its
    EventBatch, repeat -- and never let the model decide a rules action.

    The function declares nothing itself and mutates state only through the
    runtime's own ``resolve_intent`` / ``apply_event_batch``, so validation,
    dice and events stay on exactly the same authoritative chain a player
    submission uses.  It fails closed with :class:`ValueError` on a rejected
    intent, a missing/mis-applied batch, or a ladder that does not terminate;
    the **caller** owns the transaction snapshot and must roll back with
    ``instance.restore_ruleset_transaction(before)``, so this helper can be
    reused from any entry point without inventing a second transaction model.
    """

    if on_applied is not None:
        progression.require_writable(instance)
    batches: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    for _ in range(limit):
        intent = runtime.next_automatic_intent(instance)
        if intent is None:
            return batches, results
        batch, applied = _apply_automatic_intent(runtime, instance, intent, rng)
        batches.append(deepcopy(batch))
        results.append(deepcopy(applied))
        if on_applied is not None:
            on_applied(batch, applied)
    raise ValueError("automatic turn exceeded the safety limit")


def _apply_automatic_intent(runtime: Any, instance: Any, intent: dict, rng: Any) -> tuple[dict, dict]:
    resolved = runtime.resolve_intent(instance, intent, rng)
    if not isinstance(resolved, dict) or not resolved.get("ok"):
        raise ValueError(str((resolved or {}).get("error") if isinstance(resolved, dict) else "automatic intent was rejected"))
    batch = resolved.get("event_batch")
    if not isinstance(batch, dict):
        raise ValueError("automatic intent returned no event batch")
    # 自动阶梯是服务端席位：敌人、同伴、AI 托管的玩家席位。这里的骰与任何人的手势
    # 无关，所以标 server——包括 AI 托管的那半个"玩家"。
    # 已落账的批次不重写：远程 runtime 命中收据时会回一份没有来源的原始批次，
    # 改写它会让内容摘要与账本不符。
    if not is_batch_recorded(instance, batch):
        stamp_dice_provenance(batch, SERVER_PROVENANCE, instance=instance)
    applied = runtime.apply_event_batch(instance, batch)
    if classify_apply_result(applied) != "applied":
        raise ValueError("automatic intent did not advance state")
    return batch, applied


async def advance_automatic_intents_with_choice(
    runtime: AutomaticIntentRuntime, instance: Any, rng: Any, *,
    choose: Callable[[Any, dict], Awaitable[dict]], limit: int = 256,
    on_applied: Callable[[dict, dict], None] | None = None,
) -> tuple[list[dict], list[dict]]:
    """The same authority ladder against an isolated stage, with an injected chooser."""
    if on_applied is not None:
        progression.require_writable(instance)
    batches, results = [], []
    for _ in range(limit):
        fallback = runtime.next_automatic_intent(instance)
        if fallback is None:
            return batches, results
        intent = await choose(instance, fallback)
        batch, applied = _apply_automatic_intent(runtime, instance, intent, rng)
        batches.append(deepcopy(batch))
        results.append(deepcopy(applied))
        if on_applied is not None:
            on_applied(batch, applied)
    raise ValueError("automatic turn exceeded the safety limit")


def is_public_story_milestone(runtime: Any, batch: dict[str, Any]) -> bool:
    """Does this applied batch belong in the shared public story feed?"""

    return (
        isinstance(runtime, PublicTimelineProjectionRuntime)
        and runtime.is_public_story_milestone(batch)
    )


def apply_director_automation(
    runtime: Any, instance: Any, proposal: dict[str, Any], rng: Any,
    *, limit: int = 256, defer_hosted_players: bool = False,
) -> list[dict[str, Any]]:
    """Apply one Director intent and bounded follow-up automatic intents atomically."""

    if not isinstance(runtime, NarrativeDirectorAutomationRuntime):
        return []
    initial = runtime.director_automatic_intent(instance, proposal)
    if initial is None:
        return []
    initial_intents = initial if isinstance(initial, list) else [initial]
    if not initial_intents:
        return []
    # Reject an unsupported notes slot before any batch runs so staging never
    # attempts to write through an unsupported module schema.
    module_hooks.preflight(instance, module_hooks.NARRATIVE_VIEW)
    staged = fork_domain_state(instance)
    batches: list[dict[str, Any]] = []
    pending_intents = list(initial_intents)
    pending: dict[str, Any] | None = pending_intents.pop(0)
    for _ in range(limit):
        if pending is None:
            if batches:
                instance.replace_persisted_state_from(staged)
            return batches
        resolved = runtime.resolve_intent(staged, pending, rng)
        if not isinstance(resolved, dict) or not resolved.get("ok"):
            raise ValueError(str((resolved or {}).get("error") if isinstance(resolved, dict) else "Director intent was rejected"))
        batch = resolved.get("event_batch")
        if not isinstance(batch, dict):
            raise ValueError("Director intent returned no event batch")
        # Director 的提案也是服务端席位，与玩家手势无关。
        if not is_batch_recorded(staged, batch):
            stamp_dice_provenance(batch, SERVER_PROVENANCE, instance=staged)
        applied = runtime.apply_event_batch(staged, batch)
        if classify_apply_result(applied) != "applied":
            raise ValueError("Director intent did not advance state")
        batches.append(deepcopy(batch))
        if pending_intents:
            pending = pending_intents.pop(0)
        else:
            pending = (
                runtime.next_automatic_intent(staged)
                if isinstance(runtime, AutomaticIntentRuntime)
                else None
            )
            if defer_hosted_players and pending and isinstance(runtime, HostedIntentChoiceRuntime):
                actor = str(pending.get("actor_id") or "")
                if actor.startswith("player:") and runtime.hosted_intent_choices(staged, actor.removeprefix("player:")):
                    if batches:
                        instance.replace_persisted_state_from(staged)
                    return batches
    raise ValueError("Director automation exceeded the safety limit")


def summarize_automation_batches(
    batches: list[dict[str, Any]],
    *,
    chinese: bool = True,
    language: str = "",
) -> str:
    """Produce a short public-log note without importing a concrete ruleset."""
    from src.localization.messages import t

    target_lang = language or ("zh-CN" if chinese else "en")
    event_types = {
        str(event.get("type") or "")
        for batch in batches
        for event in batch.get("events", [])
        if isinstance(event, dict)
    }
    if "dnd2024.combat.started" in event_types:
        return t("rulesets.automation.combat_started", target_lang)
    if "dnd2024.tutorial.choice_applied" in event_types:
        return t("rulesets.automation.tutorial_choice_applied", target_lang)
    if "dnd2024.party_decision.resolved" in event_types:
        return t("rulesets.automation.party_decision_resolved", target_lang)
    return t("rulesets.automation.event_resolved", target_lang)
