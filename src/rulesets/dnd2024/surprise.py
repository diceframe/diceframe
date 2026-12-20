"""The Surprise declaration on ``combat.start`` (2024: Initiative disadvantage).

Surprise is the GM's adjudication, not a rule lookup: a list of actors caught
unaware plus the reason it happened.  This leaf owns reading and normalising
the declaration so validation and resolution read the same thing, and so the
combat files never grow a new ``intent`` key switch (the coupling baseline is
shrink-only).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

#: The source code recorded on a surprised actor's Initiative roll.
SURPRISE_CODE = "surprised"


def surprise_record(intent: Any) -> Any:
    """The raw ``surprise`` value on the intent, or ``None`` when absent."""

    if not isinstance(intent, Mapping):
        return None
    return intent.get("surprise")


def surprise_actor_ids(intent: Any) -> frozenset[str]:
    """Actor ids caught unaware (deduplicated); empty when none declared."""

    raw = surprise_record(intent)
    if not isinstance(raw, Mapping):
        return frozenset()
    actor_ids = raw.get("actor_ids")
    if not isinstance(actor_ids, (list, tuple)):
        return frozenset()
    return frozenset(
        str(item) for item in actor_ids if isinstance(item, str) and item
    )


def surprise_event(intent: Any) -> dict[str, Any] | None:
    """The record written on ``combat.started``; ``None`` when none was declared."""

    raw = surprise_record(intent)
    if not isinstance(raw, Mapping):
        return None
    actor_ids = raw.get("actor_ids")
    return {
        "actor_ids": [
            str(item) for item in actor_ids
        ] if isinstance(actor_ids, (list, tuple)) else [],
        "reason": str(raw.get("reason") or ""),
    }


def surprise_sources(
    actor_id: str, surprised: frozenset[str],
) -> list[dict[str, Any]]:
    """Initiative sources one actor rolls with: Disadvantage when surprised."""

    if actor_id in surprised:
        return [{"code": SURPRISE_CODE, "mode": "disadvantage"}]
    return []
