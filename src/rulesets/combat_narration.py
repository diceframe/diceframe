"""Project an applied authoritative batch into combat narration outputs.

The ruleset owns the facts (``CombatNarrativeRuntime``); this ruleset-layer
projection only decides where they are written: the closing milestone entry,
the bounded handoff queued for the next GM turn, and a non-authoritative
node-completion suggestion for the Adventure panel.  Combat rounds in progress
project nothing, so turn-by-turn mechanics stay out of the public story log
and out of the narrator context.
"""

from __future__ import annotations

import logging
from typing import Any

from src.engine import combat_narrative
from src.engine.modules import adventure_runtime_state, combat_extension_state
from src.rulesets import automation
from src.rulesets.contracts import CombatNarrativeRuntime

logger = logging.getLogger("trpg")


def _runtime_projection(
    runtime: Any, instance: Any, batch: dict[str, Any],
) -> dict[str, Any] | None:
    if not isinstance(runtime, CombatNarrativeRuntime):
        return None
    locale = str(getattr(instance, "language", "") or "")
    try:
        projection = runtime.combat_narrative_projection(instance, batch, locale)
    except Exception:  # noqa: BLE001 - a projection failure never rolls back a battle
        logger.exception(
            "combat narrative projection failed: game=%s batch=%s",
            getattr(instance, "game_key", ""),
            batch.get("batch_id") if isinstance(batch, dict) else "",
        )
        return None
    return projection if isinstance(projection, dict) else None


def _enqueue_handoff(instance: Any, handoff: dict[str, Any]) -> None:
    payload = combat_extension_state.current(instance)
    if not isinstance(payload, dict):
        return
    target_ids = handoff.get("target_ids")
    events = handoff.get("events")
    combat_narrative.enqueue_pending_event(
        payload,
        intent_id=str(handoff.get("intent_id") or ""),
        actor_id=str(handoff.get("actor_id") or "system"),
        action_id=str(handoff.get("action_id") or ""),
        action_name=str(handoff.get("action_name") or ""),
        target_ids=[str(item) for item in target_ids] if isinstance(target_ids, list) else [],
        events=events if isinstance(events, list) else [],
    )


def _record_completion_candidate(
    instance: Any, completion: dict[str, Any], entry: dict[str, Any],
) -> None:
    node_id = str(completion.get("node_id") or "")
    reason = str(completion.get("reason") or "").strip()[:500]
    round_number = entry.get("round")
    if (
        not node_id
        or not reason
        or not isinstance(round_number, int)
        or isinstance(round_number, bool)
    ):
        return
    candidate = {
        "format_version": 1,
        "node_id": node_id,
        "reason": reason,
        "evidence_rounds": [round_number],
    }
    if adventure_runtime_state.record_completion_suggestion(instance, candidate):
        logger.info(
            "Combat narration proposed a node completion: game=%s node=%s round=%s",
            getattr(instance, "game_key", ""), node_id, round_number,
        )


def project_applied_batch(runtime: Any, instance: Any, batch: dict[str, Any]) -> None:
    """Project one applied batch; only a closing combat batch yields outputs."""

    projection = _runtime_projection(runtime, instance, batch)
    timeline_entry = projection.get("timeline_entry") if projection else None
    timeline_entry = timeline_entry if isinstance(timeline_entry, dict) else None
    entry: Any = None
    if automation.is_public_story_milestone(runtime, batch):
        entry = automation.append_public_timeline_entry(
            runtime, instance, batch, projection=timeline_entry,
        )
    if not projection:
        return
    handoff = projection.get("handoff")
    if isinstance(handoff, dict):
        try:
            _enqueue_handoff(instance, handoff)
        except Exception:  # noqa: BLE001 - handoff failure must not undo the ending
            logger.exception("combat narration handoff failed: game=%s", getattr(instance, "game_key", ""))
    completion = projection.get("completion")
    if isinstance(completion, dict) and isinstance(entry, dict):
        try:
            _record_completion_candidate(instance, completion, entry)
        except Exception:  # noqa: BLE001 - an advisory hint never breaks the commit
            logger.exception("combat narration completion hint failed: game=%s", getattr(instance, "game_key", ""))
