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
the GM.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Mapping, Sequence

from .budget import EncounterBudgetError
from .gate import EncounterPricing
from .loading import monster_records
from .preview import preview_roster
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
    if not is_gm:
        return card
    card["difficulty"] = None
    if not present:
        return card
    try:
        pricing = EncounterPricing.for_instance(instance, bundle)
        staged = stage_scene(present, pricing, premise=card["premise"])
        if staged:
            card.update(staged)
        card["difficulty"] = preview_roster(
            pricing, present, source="wilderness",
        ).as_dict()
    except EncounterBudgetError:
        # 没有角色、或规则包没有预算表：卡片照常显示"路上有什么"，只是标不出价。
        # ``combat.start`` 会以同一条理由拒绝开战，卡片的沉默不能读作许可。
        logger.warning("scene card could not price the roster")
    return card


def _creature_name(catalog: Mapping[str, Mapping[str, Any]], creature_id: str) -> str:
    record = catalog.get(creature_id)
    name = record.get("name") if isinstance(record, Mapping) else None
    return str(name or creature_id)


__all__ = ["open_scene", "scene_card", "stage_scene"]
