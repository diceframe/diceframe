"""The road already rolled: read the open scene, price it, hand it to the table.

S10 removed the question this module used to ask. The d100 is rolled in
``journey.roll_leg`` and the row that comes up *is* the scene that opens; there
is no second step where a model picks one of five candidates. Asking twice made
the answer depend on how often the table was asked, and it let twenty tavern
beats turn into twenty rolls -- the exact bug J1 removed, re-entering through
the back door.

What is left is a translation, and it is deliberately dumb:

* where the party is standing, and what the roll put there (``halt.scene``);
* what those creatures would cost if it came to blows (``preview_roster``);
* the staged enemy instances a ``combat.start`` could use, if the table decides
  to fight.

Nothing here decides hostility. ``present`` is a list of what is there, not an
enemy list: two deer and two wolves have the same shape, and the same shape must
not start a fight on its own. That decision belongs to the people at the table,
which is why the proposal is ``kind: "narrative"`` and not ``"combat"``.

The price is reported even when it is unaffordable. A GM who is about to ask for
a fight the budget refuses deserves to see the number first; the refusal itself
stays at ``combat.start``, where it cannot be argued with.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from typing import Any, Mapping

logger = logging.getLogger(__name__)

from ..combat.primitives import CombatIntentError
from ..combat.validation import validate_enemy_profiles
from ..encounters import (
    EncounterPricing,
    EncounterStagingError,
    preview_roster,
    stage_encounter,
)


async def plan_wilderness_turn(
    instance: Any,
    pricing: EncounterPricing,
    *,
    state: Mapping[str, Any] | None = None,
) -> dict[str, Any] | None:
    """The open road scene as a proposal, or ``None`` when the road is clear.

    ``None`` is the normal answer and needs no apology: most legs end where the
    party meant them to. ``state`` arrives from the caller because this module
    must not import the runtime, which imports it.

    ``async`` only to keep its caller's shape; there is no I/O left here now
    that no model is consulted.
    """

    scene = open_scene(state)
    if scene is None:
        return None
    present = [
        dict(entry) for entry in scene.get("present") or ()
        if isinstance(entry, Mapping)
    ]
    proposal: dict[str, Any] = {
        # 敌意由桌面定：这里只是"路上有什么"，不是"要打什么"。
        "kind": "narrative",
        "mode": "assist",
        # 1.0 不是模型的信心，是"这一格确实掷到了"这件事本身。
        "confidence": 1.0,
        "requires_gm_confirmation": True,
        "premise": str(scene.get("premise") or ""),
        "present": present,
        "scene_id": str(scene.get("id") or ""),
        # 场景在哪片地上。提案是它唯一的出口：遇战编排读不到 `halt.scene`，
        # 只能读这里，所以漏了这一行，地图永远退回剧院图。
        "terrain": str(scene.get("terrain") or ""),
        # 掷这个停点时是什么天色。与地形同一个出口、同一个理由：读的人
        # 只有提案这一条路。``None`` 是那个停点没记过（M6b 之前的存档），
        # 遇战编排据此画白昼，而不是拿"现在几点"补一个答案出来。
        "night": scene.get("night") if isinstance(scene.get("night"), bool) else None,
        "encounter_instance_id": "wilderness:" + str(
            scene.get("occurrence_id") or scene.get("id") or ""
        ),
    }
    if not present:
        return proposal
    try:
        staged = stage_encounter(present, pricing.catalog, premise=proposal["premise"])
    except EncounterStagingError as exc:
        # 内容写了一个目录里没有的名字：场景照常开场，只是这一段没有可开打的阵容。
        # 把整条叙事回合打成 500 只会让玩家看不见路上到底有什么。
        logger.warning("wilderness scene could not be staged: %s", exc)
        return proposal
    proposal["title"] = staged.title
    proposal["roster"] = [dict(line) for line in staged.roster]
    proposal["enemies"] = [deepcopy(enemy) for enemy in staged.enemies]
    proposal["difficulty"] = preview_roster(
        pricing, present, source="wilderness",
    ).as_dict()
    return proposal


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


def request_enemies(
    proposal: Mapping[str, Any] | None, preset_id: str,
) -> dict[str, Any]:
    """What the request carries besides its own status fields.

    Two answers, and they come from the same proposal, so they leave through
    one door: the staged roster (when there is one) and the ground it stands
    on.  Splitting them would let "there are enemies but no terrain" exist as
    a state, and the reader of that state falls back to a flat theater board
    without saying so.

    The roster half is unchanged: a preset request already names its encounter,
    so writing a roster beside the id would create a second answer to "what is
    in this fight", and a roster that fails the profile contract is dropped
    rather than stored.  Terrain is always written, empty string meaning "this
    proposal named none" -- the same answer an old save gives when it reads
    back without the key.

    Night is written only when the stop recorded one.  That is the opposite of
    terrain, and deliberately so: terrain's empty string is a table saying "no
    terrain here", while a stop with no night recorded is the ledger having
    nothing to say -- there is no clock to derive it from after the fact.
    """

    payload = _roster_payload(proposal, preset_id)
    payload["terrain"] = str((proposal or {}).get("terrain") or "")
    night = (proposal or {}).get("night")
    if isinstance(night, bool):
        payload["night"] = night
    return payload


def _roster_payload(
    proposal: Mapping[str, Any] | None, preset_id: str,
) -> dict[str, Any]:
    """The verified enemies and their identity, or an empty payload.

    Three ways to have nothing, and all three answer the same thing: a preset
    request, a proposal with no enemies, and a roster the contract rejects.
    """

    if str(preset_id or ""):
        return {}
    enemies = (proposal or {}).get("enemies")
    if not isinstance(enemies, list) or not enemies:
        return {}
    try:
        validate_enemy_profiles(enemies)
    except CombatIntentError:
        # 只吞契约拒绝。``except Exception`` 会把编程错误也变成"没有阵容"，
        # 于是留下一条既无 preset 又无 enemies 的 pending 请求——
        # 它永远无法 ``combat.start``，还会挡住后续每一次触发。
        logger.warning(
            "wilderness roster rejected by the profile contract; request left without one",
            extra={"encounter_instance_id": (proposal or {}).get("encounter_instance_id")},
        )
        return {}
    payload: dict[str, Any] = {"enemies": deepcopy(enemies)}
    # 身份随请求一起走：没有它，这场战斗结束后不进 ``combat_history``。
    encounter_id = str((proposal or {}).get("encounter_instance_id") or "")
    if encounter_id:
        payload["encounter_instance_id"] = encounter_id
    return payload


__all__ = ["open_scene", "plan_wilderness_turn", "request_enemies"]
