"""When a wilderness encounter happens: the party's pulse on the road.

S7 answers *which* encounter; this answers *whether this leg of road has one
at all*. The two are deliberately separate decisions, and this one is not
given to a model:

* the anchor is **the leg the party is walking**, counted by the travel flow:
  one roll per travel day, and a leg shorter than a day still gets its roll.
  A tavern conversation walks nothing, and neither does a night's rest -- both
  move the world clock, and neither is a road;
* the danger reads the party's own hit points and exhaustion, the two tables
  every character sheet has;
* the repeat check reads ``combat_history`` -- facts about fights that already
  happened, not a sentence about how tense the forest feels;
* the roll is taken from the caller's ``rng``, so the same seed and the same
  state replay to the same answer.

Two rolls in one day is correct, not a bug: a morning errand and an afternoon
return are two legs, and both cross road. What must not roll is a *scene* --
twenty tavern beats, or a three-day rest, move no leg at all.

The destination is the one exception, and it is narrow: a leg ending at a story
or safe place is spared **only if this journey already produced an encounter**.
"Don't ambush the party at the door" protects the arrival; it must not become a
free pass for a road that has been quiet the whole way.

Nothing here writes state -- the caller advances the leg -- which is what makes
the gate testable and what keeps the read-only narrative turn unable to roll by
accident.

Three guards run before the dice and consume no randomness -- otherwise "the
gate said no" and "the dice said no" would be indistinguishable on replay.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

#: Destinations that may suppress the last roll of a journey. The value is a
#: marker on the road's end, not a property of the party: "the module wants you
#: to arrive", which is different from "the party is safe".
PROTECTED_DESTINATIONS = frozenset({"story", "safe"})
#: How many past encounters are remembered for the repeat check. Older repeats
#: are "that one time, long ago", not grind.
TRACE_DEPTH = 3
#: How much of the table the old 0.25 / 0.75 curve was tuned on turned a roll
#: into a scene.  That table had 24 rows over 100 rolls; ``clay_road``
#: (89-92) was four rolls of rain with no decision and no clue, yet a gate
#: trigger on it still counted as "this leg had something".  S10 removed it
#: (§6 acceptance 25): every row left gives a decision or a clue.  Keeping
#: the old curve would therefore turn 4% more legs into real scenes, so the
#: whole curve is scaled by the old table's scene share -- the old *scene*
#: rate is kept, not the old cell rate that counted texture as substance.
OLD_SCENE_SHARE = 0.96
#: The floor and ceiling of the per-slice chance after that scaling: a
#: full-health party at 0.24, a battered one at 0.72.  Every trigger is now
#: a scene, so these are scene rates directly.
BASE_CHANCE = round(0.25 * OLD_SCENE_SHARE, 4)
DANGER_WEIGHT = round(0.50 * OLD_SCENE_SHARE, 4)
#: Exhaustion levels that count as "fully fatigued" for the danger formula.
#: Level 3 is already half speed and disadvantage on everything; level 6 is
#: death, which is too late to be a warning.
EXHAUSTION_SCALE = 3
#: Outcome words that mean the party did not win the last fight.
#:
#: ``combat_history.outcome`` 存的是 ``combat.ended`` 的 ``reason`` 原文
#: （``reducer_turn._reduce_combat_ended``），而那条路径只会写
#: ``victory`` / ``party_defeated`` / ``party_incapacitated``（以及 GM 手动结束的
#: ``gm``）。早先这里是 ``defeat/retreat/fled/routed``——四个都不可能出现在数据里，
#: 于是 ``0.15 * lost`` 恒为 0，"上仗失利更危险"整条规格静默失效。
#: ``gm`` 与 ``ended`` 不判胜负：宁可少算一次，不可误算一次。
LOSS_OUTCOMES = frozenset({"party_defeated", "party_incapacitated"})

_INSTANCE_SUFFIX = re.compile(r"-\d+$")


@dataclass(frozen=True)
class PartyPulse:
    """What the party can take right now, in numbers every sheet has."""

    size: int
    hp_ratio: float
    downed: int
    levels: tuple[int, ...]
    exhaustion: int = 0


@dataclass(frozen=True)
class EncounterTrace:
    """The last few encounters, as far as the rhythm gate cares."""

    signatures: tuple[tuple[tuple[str, int], ...], ...] = ()
    last_outcome: str = ""


@dataclass(frozen=True)
class JourneyState:
    """The leg the party is on, as the travel flow keeps it.

    ``segments`` is how many travel days this journey crosses -- at least one
    while the party is on the road, including a two-hour errand. ``rolled`` is
    how many of those already had their roll, and ``triggered`` is how many
    produced an encounter. They are separate because a roll can come up quiet:
    ``triggered <= rolled <= segments``.

    ``destination`` is ``"story"`` / ``"safe"`` when the module marked the
    journey's end. It describes *where the road ends*, not the party's safety,
    which is why it can only suppress the last segment.
    """

    segments: int = 0
    rolled: int = 0
    triggered: int = 0
    destination: str = ""


@dataclass(frozen=True)
class TriggerDecision:
    """Whether this segment of the journey gets an encounter, and why."""

    trigger: bool
    reason: str
    danger: float
    chance: float
    roll: float
    segments: int
    rolled: int
    triggered: int


def party_pulse(sheets: Iterable[Mapping[str, Any]]) -> PartyPulse:
    """Summarise the party from character sheets; dead members are not party.

    Every number is read from ``ruleset_character`` first and from the flat
    projection only as a fallback. The flat ``hp`` / ``max_hp`` / ``level`` are
    written once when the character is built (``character/builder.py``) and
    never again: combat writes ``ruleset_character.resources.hp``
    (``combat/reducer_health.py``), and the one sync in ``runtime.build_llm_view``
    edits a projected copy, not the instance. Reading the flat field therefore
    answers "what was this party's health on the day it was created", which is
    the one answer the gate must not use -- a party at a quarter health looked
    full and ``danger`` stayed at 0.

    ``hp_ratio`` is totals over totals, not the mean of per-character ratios: a
    party of one wounded veteran and three untouched novices is not "75%
    healthy" if the veteran is the one who fights. Missing ``max_hp`` is read as
    a full-health character -- absent data must not manufacture danger.
    """

    alive: list[Mapping[str, Any]] = []
    for sheet in sheets:
        # 角色卡的存活标记是 ``deceased``（``engine/character_utils`` 唯一写它），
        # 不是 ``conditions.dead``——真实卡里根本没有顶层 ``conditions``。
        # 读错字段的后果不是"少剔除一个"：全灭队伍的 ``size`` 仍大于 0，
        # ``no_party`` 守卫失效，闸门会朝一队死人掷遭遇。
        if sheet.get("deceased"):
            continue
        alive.append(sheet)
    if not alive:
        return PartyPulse(size=0, hp_ratio=1.0, downed=0, levels=(), exhaustion=0)

    total_hp = 0.0
    total_max = 0.0
    downed = 0
    levels: list[int] = []
    exhaustion = 0
    for sheet in alive:
        canonical = _mapping(sheet.get("ruleset_character"))
        resources = _mapping(canonical.get("resources"))
        build = _mapping(canonical.get("build"))
        conditions = _mapping(canonical.get("conditions")) or _mapping(
            sheet.get("conditions"),
        )
        hp = _number(resources.get("hp", sheet.get("hp")))
        maximum = _number(resources.get("max_hp", sheet.get("max_hp")))
        if maximum <= 0:
            maximum = max(hp, 0)
        if hp <= 0:
            downed += 1
        total_hp += max(hp, 0)
        total_max += maximum
        levels.append(int(_number(build.get("level", sheet.get("level")))))
        # 队伍速度按最慢的人算，疲劳正是拖慢队伍的那个东西：取最大值，
        # 不取平均——一个 3 级疲劳的队友不该被三个满状态的人摊薄掉。
        exhaustion = max(exhaustion, int(_number(conditions.get("exhaustion", 0))))
    ratio = 1.0 if total_max <= 0 else max(0.0, min(1.0, total_hp / total_max))
    return PartyPulse(
        size=len(alive), hp_ratio=ratio, downed=downed, levels=tuple(levels),
        exhaustion=exhaustion,
    )


def journey_state(state: Mapping[str, Any]) -> JourneyState:
    """Read the leg from ``state["journey"]``, defaulting to "not on the road".

    Missing data is ``segments == 0`` -- no journey -- rather than an error: a
    save from before travel existed has no leg, and that is exactly what the
    gate has to be told. The counters are clamped instead of trusted, so a
    half-written row cannot make the gate roll twice for one segment.
    """

    raw = state.get("journey")
    journey = raw if isinstance(raw, Mapping) else {}
    segments = max(0, int(_number(journey.get("segments"))))
    rolled = min(max(0, int(_number(journey.get("rolled")))), segments)
    triggered = min(max(0, int(_number(journey.get("triggered")))), rolled)
    destination = str(journey.get("destination") or "").strip().casefold()
    return JourneyState(
        segments=segments,
        rolled=rolled,
        triggered=triggered,
        destination=destination,
    )


def encounter_trace(
    state: Mapping[str, Any], *, depth: int = TRACE_DEPTH,
) -> EncounterTrace:
    """Read the last few bounded history entries.

    Only the signatures (repeat check) and the last outcome (danger) are read:
    *when* a fight happened is no longer a gate input, because a cooldown
    measured in elapsed time would let a long rest stand in for a long road.
    """

    raw = state.get("combat_history")
    history = raw if isinstance(raw, list) else []
    signatures: list[tuple[tuple[str, int], ...]] = []
    for item in reversed(history):
        if not isinstance(item, Mapping):
            continue
        signature = _signature_from(item.get("signature"))
        if signature:
            signatures.append(signature)
        if len(signatures) >= max(1, int(depth)):
            break
    last_outcome = ""
    for item in reversed(history):
        if isinstance(item, Mapping) and item.get("outcome"):
            last_outcome = str(item.get("outcome") or "")
            break
    return EncounterTrace(
        signatures=tuple(reversed(signatures)),
        last_outcome=last_outcome,
    )


def roster_signature(enemies: Any) -> tuple[tuple[str, int], ...]:
    """A roster's identity: which creature, how many, order ignored.

    ``combat.start`` writes instance ids (``wolf-1``), so the suffix is removed.
    Counts are grouped rather than listed: two wolves and three wolves are the
    same pack grown, not two different encounters.
    """

    counts: dict[str, int] = {}
    values = enemies.values() if isinstance(enemies, Mapping) else enemies
    for enemy in values or ():
        if isinstance(enemy, Mapping):
            name = str(enemy.get("profile_id") or enemy.get("id") or "")
        else:
            name = str(enemy or "")
        name = _INSTANCE_SUFFIX.sub("", name).strip()
        if name:
            counts[name] = counts.get(name, 0) + 1
    return tuple(sorted(counts.items()))


def danger_level(pulse: PartyPulse, trace: EncounterTrace) -> float:
    """How much this party does *not* want another fight right now.

    Four terms, weights summing to 1.0 so the result stays a probability:
    wounds dominate (0.50), then bodies on the floor (0.20), then a lost fight
    (0.15) and exhaustion (0.15). The last two are read from different places
    and both are easy to get silently wrong -- see ``LOSS_OUTCOMES`` and
    ``party_pulse``.
    """

    if pulse.size <= 0:
        return 0.0
    wounded = 1.0 - pulse.hp_ratio
    downed = min(1.0, pulse.downed / max(1, pulse.size))
    lost = 1.0 if trace.last_outcome.casefold() in LOSS_OUTCOMES else 0.0
    fatigue = min(1.0, pulse.exhaustion / EXHAUSTION_SCALE)
    return round(
        min(1.0, 0.50 * wounded + 0.20 * downed + 0.15 * lost + 0.15 * fatigue), 4,
    )


def trigger_decision(
    journey: JourneyState,
    pulse: PartyPulse,
    trace: EncounterTrace,
    rng: Any,
    *,
    combat_status: str = "none",
    request_status: str = "",
    mode: str = "auto",
) -> TriggerDecision:
    """The whole gate, in one place, in the order the task spec states it.

    ``journey`` is the leg from :func:`journey_state`. No segments is not
    "minute zero": a party that has not left the tavern has no road to have an
    encounter on, and treating the clock as the anchor would make a three-day
    rest more dangerous than a three-day ride.

    The destination guard is the only place ``triggered`` matters, and it is
    deliberately asymmetric: it can suppress a roll, never cause one.
    """

    segments = max(0, int(journey.segments))
    rolled = min(max(0, int(journey.rolled)), segments)
    triggered = min(max(0, int(journey.triggered)), rolled)

    def stop(reason: str, danger: float = 0.0) -> TriggerDecision:
        # 未到掷骰就停下的分支不消耗随机数：重放时"门拦下"与"掷了没中"
        # 必须是两件可分的事。
        return TriggerDecision(
            trigger=False, reason=reason, danger=danger,
            chance=0.0, roll=-1.0,
            segments=segments, rolled=rolled, triggered=triggered,
        )

    if segments <= 0:
        return stop("no_journey")
    if rolled >= segments:
        return stop("not_yet")
    # 终点保护只护最后一段，且只在这场行程已经出过遭遇时生效：
    # 一路无事走到剧情门口，那恰恰是最后一个该掷的地方。
    if (
        rolled == segments - 1
        and triggered > 0
        and journey.destination in PROTECTED_DESTINATIONS
    ):
        return stop("destination_protected")
    if str(combat_status or "") == "active":
        return stop("in_combat")
    if str(request_status or "") == "pending":
        return stop("pending")
    if str(mode or "") != "auto":
        return stop("manual")
    if pulse.size <= 0:
        return stop("no_party")
    danger = danger_level(pulse, trace)
    chance = round(min(1.0, BASE_CHANCE + DANGER_WEIGHT * danger), 4)
    roll = float(rng.random())
    return TriggerDecision(
        trigger=roll < chance, reason="danger" if roll < chance else "quiet",
        danger=danger, chance=chance, roll=round(roll, 4),
        segments=segments, rolled=rolled, triggered=triggered,
    )


def _mapping(raw: Any) -> Mapping[str, Any]:
    return raw if isinstance(raw, Mapping) else {}


def _signature_from(raw: Any) -> tuple[tuple[str, int], ...]:
    if not isinstance(raw, (list, tuple)):
        return ()
    pairs: list[tuple[str, int]] = []
    for item in raw:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            name = str(item[0] or "").strip()
            count = int(_number(item[1]))
            if name and count > 0:
                pairs.append((name, count))
    return tuple(sorted(pairs))


def _number(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value or "").strip())
    except (TypeError, ValueError):
        return 0.0


__all__ = [
    "BASE_CHANCE",
    "DANGER_WEIGHT",
    "EXHAUSTION_SCALE",
    "LOSS_OUTCOMES",
    "PROTECTED_DESTINATIONS",
    "TRACE_DEPTH",
    "EncounterTrace",
    "JourneyState",
    "PartyPulse",
    "TriggerDecision",
    "danger_level",
    "encounter_trace",
    "journey_state",
    "party_pulse",
    "roster_signature",
    "trigger_decision",
]
