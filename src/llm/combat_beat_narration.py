"""Budgeted GM narration for key combat beats.

The ruleset projects localized, public settled facts; this generic layer asks the
table's default model for one or two sentences of narration.  It never records
the call budget or writes state: the caller commits the result after the ruling
transaction has already succeeded.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Mapping
from typing import Any

from src.engine.modules import combat_transcript, ruleset_runtime
from src.llm.parser import sanitize_narration
from src.localization.messages import t
from src.rulesets.contracts import CombatNarrativeRuntime

logger = logging.getLogger("trpg")

MAX_CONTEXT_JSON_CHARS = 1200
MAX_RECENT_DIALOGUE_ENTRIES = 6
MAX_RECENT_DIALOGUE_CHARS = 600


def _round_number(combat: Mapping[str, Any], batches: list[Any]) -> int:
    try:
        value = int(combat.get("round", 0) or 0)
    except (TypeError, ValueError):
        value = 0
    if value > 0:
        return value
    found = 0
    for batch in batches:
        if not isinstance(batch, Mapping):
            continue
        for event in batch.get("events") or []:
            if not isinstance(event, Mapping) or event.get("round") is None:
                continue
            try:
                found = max(found, int(event.get("round") or 0))
            except (TypeError, ValueError):
                continue
    return found


async def narrate_combat_beats(
    llm_client: Any,
    runtime: Any,
    instance: Any,
    batches: list[dict[str, Any]],
    *,
    language: str = "",
) -> dict[str, Any] | None:
    """Write one beat narration from the first beat projection, or return None."""

    if not isinstance(runtime, CombatNarrativeRuntime):
        return None
    if llm_client is None or not hasattr(llm_client, "call") or not batches:
        return None
    state = ruleset_runtime.read_state(instance)
    combat = state.get("combat") if isinstance(state, Mapping) else None
    if not isinstance(combat, Mapping) or str(combat.get("status") or "") != "active":
        return None
    locale = str(language or getattr(instance, "language", "") or "")
    beat: Mapping[str, Any] | None = None
    for batch in batches:
        if not isinstance(batch, Mapping):
            continue
        try:
            projection = runtime.combat_narrative_projection(instance, dict(batch), locale)
        except Exception:  # noqa: BLE001 - a failed projection never blocks a ruling
            logger.exception(
                "combat beat projection failed: game=%s",
                getattr(instance, "game_key", ""),
            )
            continue
        if isinstance(projection, Mapping) and isinstance(projection.get("beat"), Mapping):
            beat = projection["beat"]
            break
    if beat is None:
        return None
    facts = [str(item).strip() for item in beat.get("facts") or [] if str(item).strip()]
    if not facts:
        return None
    round_number = _round_number(combat, batches)
    if not combat_transcript.beat_available(instance, round_number):
        return None
    recent = combat_transcript.recent(
        instance,
        max_entries=MAX_RECENT_DIALOGUE_ENTRIES,
        max_chars=MAX_RECENT_DIALOGUE_CHARS,
    )
    payload: dict[str, Any] = {
        "locale": locale,
        "round": round_number,
        "settled_facts": facts,
        "recent_dialogue": recent,
    }
    while payload["recent_dialogue"] and len(json.dumps(payload, ensure_ascii=False)) > MAX_CONTEXT_JSON_CHARS:
        payload["recent_dialogue"].pop(0)
    context = json.dumps(payload, ensure_ascii=False)
    if len(context) > MAX_CONTEXT_JSON_CHARS:
        context = context[:MAX_CONTEXT_JSON_CHARS]
    system = t("llm.combat_beat_narration.system", locale)
    text = ""
    try:
        response = await asyncio.wait_for(
            llm_client.call(system, context, max_tokens=160, temperature=0.7),
            timeout=20,
        )
        raw = str(getattr(response, "content", None) or getattr(response, "narration", None) or "")
        text = " ".join(sanitize_narration(raw).split())
        text = text[:combat_transcript.MAX_BEAT_NARRATION_CHARS].strip()
    except Exception:  # noqa: BLE001 - narration failure is silent and still counts as an attempt
        logger.exception(
            "combat beat narration call failed: game=%s", getattr(instance, "game_key", ""),
        )
        text = ""
    return {"text": text, "round": round_number, "key": str(beat.get("key") or "")}
