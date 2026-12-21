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
from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import Any

from src.engine import combat_narrative
from src.engine.module_state import get_module_state
from src.engine.modules import (
    adventure_runtime_state,
    combat_extension_state,
    combat_transcript,
    ruleset_runtime,
)
from src.llm.combat_beat_narration import narrate_combat_beats
from src.localization.messages import t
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
    dialogue = handoff.get("dialogue")
    combat_narrative.enqueue_pending_event(
        payload,
        intent_id=str(handoff.get("intent_id") or ""),
        actor_id=str(handoff.get("actor_id") or "system"),
        action_id=str(handoff.get("action_id") or ""),
        action_name=str(handoff.get("action_name") or ""),
        target_ids=[str(item) for item in target_ids] if isinstance(target_ids, list) else [],
        events=events if isinstance(events, list) else [],
        dialogue=dialogue if isinstance(dialogue, list) else [],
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


def _append_transcript_lines(instance: Any, rows: Any) -> None:
    if not isinstance(rows, list):
        return
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, dict) else None
    combat = combat if isinstance(combat, dict) else {}
    round_number = int(combat.get("round", 0) or 0)
    turn_index = int(combat.get("turn_index", 0) or 0)
    for row in rows:
        if not isinstance(row, dict):
            continue
        combat_transcript.append_line(
            instance,
            speaker_id=str(row.get("speaker_id") or ""),
            speaker_name=str(row.get("speaker_name") or ""),
            kind=str(row.get("kind") or ""),
            text=str(row.get("text") or ""),
            round_number=round_number,
            turn_index=turn_index,
        )


def project_applied_batch(runtime: Any, instance: Any, batch: dict[str, Any]) -> None:
    """Project one applied batch; only a closing combat batch yields outputs."""

    projection = _runtime_projection(runtime, instance, batch)
    if projection:
        try:
            if projection.get("transcript_reset"):
                combat_transcript.reset_for_combat(instance)
            _append_transcript_lines(instance, projection.get("transcript_lines"))
        except Exception:  # noqa: BLE001 - transcript failure never rolls back a battle
            logger.exception("combat transcript projection failed: game=%s", getattr(instance, "game_key", ""))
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
    if projection.get("transcript_clear"):
        try:
            combat_transcript.clear(instance)
        except Exception:  # noqa: BLE001 - clearing failure never undoes an ending
            logger.exception("combat transcript clear failed: game=%s", getattr(instance, "game_key", ""))


async def narrate_combat_batches(
    runtime: Any,
    instance: Any,
    batches: list[dict[str, Any]],
    *,
    resolve_llm_client: Callable[[], Any | None] | None,
    save_instance: Callable[[Any], Awaitable[None]],
    is_combat_active: Callable[[Any], bool],
) -> None:
    """Best-effort GM beat narration after a committed, applied batch."""

    if not batches or resolve_llm_client is None or not isinstance(runtime, CombatNarrativeRuntime):
        return
    try:
        llm_client = resolve_llm_client()
        if llm_client is None or not hasattr(llm_client, "call"):
            return
        language = str(getattr(instance, "language", "") or "")
        result = await narrate_combat_beats(llm_client, runtime, instance, batches, language=language)
    except Exception:  # noqa: BLE001 - narration never breaks a committed intent
        logger.exception("combat beat narration failed: game=%s", getattr(instance, "game_key", ""))
        return
    if not isinstance(result, dict):
        return
    text = str(result.get("text") or "").strip()[:combat_transcript.MAX_BEAT_NARRATION_CHARS]
    round_number = int(result.get("round") or 0)
    language = str(getattr(instance, "language", "") or "")
    try:
        async with instance.authoritative_write() as entered, instance._lock:
            if not entered or not is_combat_active(instance):
                return
            if not combat_transcript.beat_available(instance, round_number):
                return
            slot = get_module_state(instance, combat_transcript.MODULE_NAME)
            snapshot = deepcopy(slot)
            try:
                combat_transcript.record_beat_call(instance, round_number)
                if text:
                    combat_transcript.append_line(
                        instance,
                        speaker_id="gm",
                        speaker_name=t("llm.combat_beat_narration.speaker", language),
                        kind="gm_narration",
                        text=text,
                        round_number=round_number,
                    )
                await save_instance(instance)
            except Exception:
                slot.clear()
                slot.update(snapshot)
                logger.exception("combat beat narration save failed: game=%s", getattr(instance, "game_key", ""))
    except Exception:  # noqa: BLE001 - narration never breaks a committed intent
        logger.exception("combat beat narration commit failed: game=%s", getattr(instance, "game_key", ""))
