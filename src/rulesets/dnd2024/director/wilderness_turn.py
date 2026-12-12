"""The road decides whether there is an encounter; the model decides which one.

S7 can turn a table row into a staged, priced encounter, but nothing asked it
*when*. This is that question, and it is answered from three facts and no
opinions:

* the party's own hit points and exhaustion (``rhythm.party_pulse``);
* the last few fights ``combat_history`` remembered (``rhythm.encounter_trace``);
* **the leg being walked** (``rhythm.journey_state``) -- how many travel days
  this journey crosses and how many already rolled, not the world clock, which
  also moves while the party sleeps.

The anchor is the leg, so the travel flow rolls once per travel day and leaves
the earliest hit behind for this module to dress. When a hit is there, this
module does not roll again: the answer is already authoritative, and re-asking
would turn twenty tavern beats into twenty rolls -- the exact bug J1 removed.
A leg with no segment left still answers ``not_yet`` without touching the dice.

The model is called only after the gate has already said yes -- a segment with
no encounter costs no tokens. And the gate says yes, not "start": the result is
a proposal for the GM to confirm, because the hard budget door at ``combat.start``
answers "can this fight happen", not "should it happen now".
"""

from __future__ import annotations

import logging
import random
from copy import deepcopy
from typing import Any, Mapping, cast

logger = logging.getLogger(__name__)

from ..combat.primitives import CombatIntentError
from ..combat.validation import validate_enemy_profiles
from ..encounters import (
    EncounterPricing,
    EncounterTable,
    JourneyState,
    TriggerDecision,
    party_pulse,
    encounter_trace,
    journey_state,
    trigger_decision,
)
from .wilderness_encounter import plan_wilderness_encounter


async def plan_wilderness_turn(
    instance: Any,
    campaign: Mapping[str, Any],
    llm_client: Any,
    pricing: EncounterPricing,
    table: EncounterTable,
    *,
    state: Mapping[str, Any] | None = None,
    access_mode: str = "sandbox",
    rng: Any = None,
    table_id: str = "",
) -> dict[str, Any] | None:
    """One slice of the wilderness rhythm: gate, roll, ask, stage.

    ``None`` is the normal answer and needs no apology: most slices of road have
    no encounter. It is returned before the model is called, so "quiet" is free.

    ``state`` arrives from the caller rather than being read here: this module
    must not import the runtime, which imports it (the audit calls that a
    cycle, even through a function body).
    """

    # 剧情绑定了正式遭遇时，野外表不是"兜底"，是"另一场战役"。
    if str(access_mode or "") == "story":
        return None
    # 冒险节点正在等玩家做选择时，野外表不能插队：这一轮的叙事还没落地，
    # 再叠一场遭遇会把玩家的行动解释权从故事手里抢走。
    tutorial = campaign.get("tutorial") if isinstance(campaign, Mapping) else None
    if isinstance(tutorial, Mapping) and str(tutorial.get("status") or "") == "active":
        return None
    source = rng if rng is not None else random.Random()
    state = state if isinstance(state, Mapping) else {}
    combat = cast("dict[str, Any]", state["combat"]) if isinstance(state.get("combat"), Mapping) else {}
    request = state.get("encounter_request")
    request = cast("dict[str, Any]", request) if isinstance(request, Mapping) else {}
    raw_automation = campaign.get("automation") if isinstance(campaign, Mapping) else {}
    automation = cast("dict[str, Any]", raw_automation) if isinstance(raw_automation, dict) else {}
    mode = str(automation.get("mode") or "")

    journey = journey_state(state)
    pulse = party_pulse(_sheets(instance))
    trace = encounter_trace(state)
    decision = _spendable_hit(journey, state, mode, combat, request)
    if decision is None:
        decision = trigger_decision(
            journey, pulse, trace, source,
            combat_status=str(combat.get("status") or "none"),
            request_status=str(request.get("status") or ""),
            mode=mode,
        )
    if not decision.trigger:
        return None

    environment = table.default_environment()
    tier = table.tier_for_levels(pulse.levels)
    if not environment or not tier:
        # 说不清"在哪片地区、哪一档"时不开一场：这比猜一个环境更安全。
        return None
    proposal = await plan_wilderness_encounter(
        instance, dict(campaign), llm_client, pricing, table,
        environment, tier,
        table_id=table_id, rng=source, avoid=trace.signatures,
    )
    if proposal is None:
        return None
    return _as_proposal(proposal, decision, environment, tier)


def _spendable_hit(
    journey: JourneyState,
    state: Mapping[str, Any],
    mode: str,
    combat: Mapping[str, Any],
    request: Mapping[str, Any],
) -> TriggerDecision | None:
    """The segment the travel flow already rolled, if this beat may spend it.

    Three things must be true, and each has a visible failure if skipped:

    * the mode is ``auto`` -- a GM who turned automation off asked not to be
      handed encounters, and spending the hit would ignore that;
    * no fight is running -- the hit belongs to the road, not to the combat it
      may already have started;
    * no request is pending -- one pending request is one question to the GM,
      and a second copy of the same hit would be the same question twice.

    The hit is cleared where the proposal becomes a request
    (``apply_narrative_combat_signal``), not here: this module must stay
    read-only, and a hit cleared by a read would vanish on a crash.
    """

    if mode != "auto":
        return None
    if str(combat.get("status") or "none") == "active":
        return None
    if str(request.get("status") or "") == "pending":
        return None
    raw = state.get("journey")
    hit = raw.get("hit") if isinstance(raw, Mapping) else None
    if not isinstance(hit, Mapping):
        return None
    segment = hit.get("segment")
    if isinstance(segment, bool) or not isinstance(segment, int):
        return None
    return TriggerDecision(
        trigger=True,
        reason=str(hit.get("reason") or "danger"),
        danger=float(hit.get("danger") or 0.0),
        chance=float(hit.get("chance") or 0.0),
        roll=float(hit.get("roll") or 0.0),
        segments=journey.segments,
        rolled=segment,
        triggered=journey.triggered,
    )


def _as_proposal(
    proposal: dict[str, Any],
    decision: Any,
    environment: str,
    tier: str,
) -> dict[str, Any]:
    """Dress the staged encounter as a Director proposal the turn can consume.

    ``confidence`` is 1.0 and not the model's: whether this beat has an
    encounter was decided by the gate, and which encounter was decided by the
    table. The model's only answer was "this one fits the scene better", which
    cannot make a fight more or less certain. Settling a confidence here would
    invent a number about the model that the model never gave.
    """

    candidate = str((proposal.get("source") or {}).get("candidate") or "")
    index = candidate.rsplit("#", 1)[-1] if candidate else "0"
    proposal["kind"] = "combat"
    proposal["mode"] = "auto"
    proposal["confidence"] = 1.0
    proposal["requires_gm_confirmation"] = True
    # 身份按"这次行程的第几段"命名：同一段路上的两场不会撞号，重放也能对上。
    proposal["encounter_instance_id"] = (
        f"wilderness:{int(decision.rolled)}:{index}"
    )
    proposal["trigger"] = {
        "reason": decision.reason,
        "danger": decision.danger,
        "chance": decision.chance,
        "roll": decision.roll,
        "segment": decision.rolled,
        "segments": decision.segments,
        "triggered": decision.triggered,
        "environment": environment,
        "tier": tier,
    }
    return proposal


def request_enemies(
    proposal: Mapping[str, Any] | None, preset_id: str,
) -> dict[str, Any]:
    """The roster a GM-confirmed narrative request carries, or nothing.

    A preset request already names its encounter; writing a roster beside the
    id would create a second answer to "what is in this fight". A roster that
    fails the profile contract is dropped rather than stored: this is a gate,
    not a repair shop, and ``combat.start`` would refuse it anyway.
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
    # 身份随请求一起走：没有它，这场战斗结束后不进 ``combat_history``，
    # 节奏闸门就永远读不到"上一次"。
    encounter_id = str((proposal or {}).get("encounter_instance_id") or "")
    if encounter_id:
        payload["encounter_instance_id"] = encounter_id
    return payload


def _sheets(instance: Any) -> list[Mapping[str, Any]]:
    sheets: list[Mapping[str, Any]] = []
    players = getattr(instance, "players", None)
    for uid in (players or {}):
        try:
            sheet = instance.get_character_sheet(uid)
        except (KeyError, ValueError):
            continue
        if isinstance(sheet, Mapping):
            sheets.append(sheet)
    return sheets


__all__ = ["plan_wilderness_turn", "request_enemies"]
