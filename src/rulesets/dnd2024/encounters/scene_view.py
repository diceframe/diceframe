"""The open road scene as a table card: what is there, and what it would cost.

``gameplay.scene`` is the one read exit for a halting journey's open scene
(S10 §4.4). Nothing here rolls, writes, or decides. The card is a projection of
``journey.halt.scene``, the halt's stopping point, and -- for the GM only -- the
price ``combat.start`` will apply to the same roster. :func:`stage_scene` is
shared with ``plan_wilderness_turn``: a card cannot stage a fight the proposal
path would stage differently, and neither of them prices a roster twice.

The player view is cut here, not in the browser. A non-GM gets the premise, the
public ``present`` lines and the stopping point; everything that would turn
"what is there" into a stat block, an XP number or a difficulty word stays with
the GM. A high-risk scene also gives the player a world-internal warning whose
cues come only from the public ``present`` -- never from the price itself.

The GM narrator's context (:func:`scene_narrative_context`) reads the same
open scene plus the road it stands on, including the quiet legs where no scene
opened at all.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Mapping, Sequence

from src.engine.world.contracts import clock_minutes

from .budget import EncounterBudgetError
from .events import is_night
from .gate import EncounterPricing
from .loading import monster_records
from .preview import is_high_risk_difficulty, preview_roster
from .staging import EncounterStagingError, stage_encounter

logger = logging.getLogger(__name__)


def open_scene(state: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """The scene the journey is standing in, if it is still open.

    Read from the journey snapshot rather than from the request: a closed scene
    is not a scene, and a caller that could claim otherwise could re-open a road
    the party already walked on from.
    """

    if not isinstance(state, Mapping):
        return None
    journey = state.get("journey")
    if not isinstance(journey, Mapping):
        return None
    halt = journey.get("halt")
    scene = halt.get("scene") if isinstance(halt, Mapping) else None
    if not isinstance(scene, Mapping):
        return None
    if str(scene.get("status") or "") != "open":
        return None
    return dict(scene)


def stage_scene(
    present: Sequence[Mapping[str, Any]],
    pricing: EncounterPricing,
    *,
    premise: str = "",
) -> dict[str, Any]:
    """Staged enemies for a scene, or ``{}`` when the roster cannot be staged.

    Content that names a creature nobody wrote must not take the scene down:
    the road still opened, it just offers no fight. The warning is the only
    trace, which is the contract ``plan_wilderness_turn`` always had.
    """

    try:
        staged = stage_encounter(present, pricing.catalog, premise=premise)
    except EncounterStagingError as exc:
        logger.warning("wilderness scene could not be staged: %s", exc)
        return {}
    return {
        "title": staged.title,
        "roster": [dict(line) for line in staged.roster],
        "enemies": [deepcopy(enemy) for enemy in staged.enemies],
    }


def scene_card(
    state: Mapping[str, Any] | None,
    *,
    instance: Any,
    bundle: Any,
    is_gm: bool,
) -> dict[str, Any] | None:
    """The open scene as a card, or ``None`` when no scene is open.

    Read-only: the price is asked of the same :func:`preview_roster` the
    proposal layer uses, and the staging comes from :func:`stage_scene`. A
    missing ``present`` is an un-fought scene (``difficulty`` is ``None``), not
    a free one. A roster nobody can price reports ``unpriced`` with an empty
    ``difficulty`` -- never a cheap verdict.

    A player view drops the price but still asks for it when there is someone
    present: an overwhelming verdict becomes a world-internal warning built
    from the public ``present`` lines. An ordinary scene carries no label.
    """

    if not isinstance(state, Mapping):
        return None
    scene = open_scene(state)
    if scene is None:
        return None
    journey = state.get("journey")
    halt = journey.get("halt") if isinstance(journey, Mapping) else None
    if not isinstance(halt, Mapping):
        return None
    catalog = monster_records(bundle)
    present = [
        {
            "creature_id": str(entry.get("creature_id") or ""),
            "count": int(entry.get("count") or 1),
            "name": _creature_name(catalog, str(entry.get("creature_id") or "")),
        }
        for entry in scene.get("present") or ()
        if isinstance(entry, Mapping)
    ]
    card: dict[str, Any] = {
        "occurrence_id": str(scene.get("occurrence_id") or scene.get("id") or ""),
        "source": str(scene.get("source") or ""),
        "id": str(scene.get("id") or ""),
        "premise": str(scene.get("premise") or ""),
        "status": "open",
        "present": present,
        "at_ref": str(halt.get("at_ref") or ""),
        "at": int(halt.get("at") or 0),
        "remaining_minutes": int(halt.get("remaining_minutes") or 0),
        "destination": str(halt.get("destination") or ""),
    }
    edge = halt.get("edge")
    if isinstance(edge, Mapping):
        card["edge"] = deepcopy(dict(edge))
    if not present:
        if is_gm:
            card["difficulty"] = None
        return card
    try:
        pricing = EncounterPricing.for_instance(instance, bundle)
        preview = preview_roster(pricing, present, source="wilderness")
    except EncounterBudgetError:
        # 没有角色、或规则包没有预算表：卡片照常显示"路上有什么"，只是标不出价。
        # ``combat.start`` 会以同一条理由拒绝开战，卡片的沉默不能读作许可。
        logger.warning("scene card could not price the roster")
        if is_gm:
            card["difficulty"] = None
        return card
    if not is_gm:
        if preview.high_risk:
            card["warning"] = {
                "cues": [
                    {"name": str(line["name"]), "count": int(str(line["count"]))}
                    for line in present
                ],
            }
        return card
    staged = stage_scene(present, pricing, premise=card["premise"])
    if staged:
        card.update(staged)
    card["difficulty"] = preview.as_dict()
    return card


def _creature_name(catalog: Mapping[str, Mapping[str, Any]], creature_id: str) -> str:
    record = catalog.get(creature_id)
    name = record.get("name") if isinstance(record, Mapping) else None
    return str(name or creature_id)


#: Handed to the GM narrator with every open scene. The GM already has the full
#: price; this states what may reach the players and what must stay hidden.
SCENE_NARRATION_CONSTRAINT = (
    "When the open scene is high risk, give players an in-world warning drawn "
    "only from observable details (bearing, armour, numbers, noise). Never tell "
    "players XP, CR, thresholds, difficulty labels or blocked reasons, and never "
    "reveal hidden information such as ambushes, disguises or unseen allies. "
    "Ordinary scenes need no difficulty label."
)


def _clock_reading(instance: Any) -> Any:
    """The raw clock projected onto the instance, if it can be reached.

    ``src.rulesets`` must not import the World Runtime; like ``combat.primitives
    .world_minutes`` this reads the clock the engine already projected onto the
    instance, and leaves the global read projection out of the ruleset.
    """

    holder = getattr(instance, "world_state", None)
    raw = holder.get("clock") if isinstance(holder, Mapping) else None
    if raw is None:
        payload = getattr(holder, "payload", None)
        raw = payload.get("clock") if isinstance(payload, Mapping) else None
    return raw


def _time_of_day(instance: Any) -> str:
    """``day``/``night`` from the world clock, or ``""`` when it cannot be read."""

    minutes = clock_minutes(_clock_reading(instance))
    if minutes is None:
        return ""
    return "night" if is_night(minutes) else "day"


def _journey_narrative(state: Mapping[str, Any], instance: Any) -> dict[str, Any]:
    raw = state.get("journey")
    journey = raw if isinstance(raw, Mapping) else {}
    halt = journey.get("halt")
    destination = str(journey.get("destination") or "")
    remaining = 0
    if isinstance(halt, Mapping):
        destination = str(halt.get("destination") or destination)
        raw_remaining = halt.get("remaining_minutes")
        if isinstance(raw_remaining, int) and not isinstance(raw_remaining, bool):
            remaining = max(0, raw_remaining)
    scene = open_scene(state)
    return {
        "destination": destination,
        "remaining_minutes": remaining,
        # 地形由场景记下（掷在哪张表上）；安静的路段没有场景，字段仍在、为空串。
        "terrain": str(scene.get("terrain") or "") if scene is not None else "",
        "time_of_day": _time_of_day(instance),
        # 规则包没有天气事实源：字段保留为空，不在这里发明天气系统。
        "weather": "",
    }


def _scene_narrative(
    card: Mapping[str, Any] | None, state: Mapping[str, Any],
) -> dict[str, Any] | None:
    if not isinstance(card, Mapping):
        return None
    scene = open_scene(state) or {}
    present = [
        {
            "name": str(entry.get("name") or entry.get("creature_id") or ""),
            "count": int(entry.get("count") or 1),
        }
        for entry in card.get("present") or ()
        if isinstance(entry, Mapping)
    ]
    raw_difficulty = card.get("difficulty")
    difficulty = (
        deepcopy(dict(raw_difficulty)) if isinstance(raw_difficulty, Mapping) else None
    )
    high_risk = difficulty is not None and is_high_risk_difficulty(
        str(difficulty.get("difficulty") or ""),
        blocked=bool(difficulty.get("blocked")),
    )
    return {
        "occurrence_id": str(card.get("occurrence_id") or ""),
        "source": str(card.get("source") or ""),
        "id": str(card.get("id") or ""),
        "premise": str(card.get("premise") or ""),
        "present": present,
        "terrain": str(scene.get("terrain") or ""),
        "night": scene.get("night") if isinstance(scene.get("night"), bool) else None,
        "difficulty": difficulty,
        "high_risk": high_risk,
        "constraint": SCENE_NARRATION_CONSTRAINT,
    }


def scene_narrative_context(
    card: Mapping[str, Any] | None,
    state: Mapping[str, Any] | None,
    instance: Any,
) -> dict[str, Any]:
    """The GM narrator's read of the open scene and the road beneath it.

    ``scene`` carries the same price the GM card shows plus the one warning
    constraint; it is ``None`` when no scene is open. ``journey`` is always
    present -- a gate that stayed quiet still leaves a road -- and carries
    terrain, time of day, weather (empty: the ruleset has no weather source)
    and the remaining road.
    """

    state_map = state if isinstance(state, Mapping) else {}
    return {
        "scene": _scene_narrative(card if isinstance(card, Mapping) else None, state_map),
        "journey": _journey_narrative(state_map, instance),
    }


__all__ = [
    "SCENE_NARRATION_CONSTRAINT",
    "open_scene",
    "scene_card",
    "scene_narrative_context",
    "stage_scene",
]
