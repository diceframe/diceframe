"""When a wilderness encounter happens: the party's pulse, not the plot's mood.

S7 answers *which* encounter; this answers *whether this beat has one at all*.
The two are deliberately separate decisions, and this one is not given to a
model:

* the cooldown reads ``combat_history`` -- facts about fights that already
  happened, not a sentence about how tense the forest feels;
* the danger reads the party's own hit points, the one table every character
  sheet has;
* the roll is taken from the caller's ``rng``, so the same seed and the same
  state replay to the same answer.

Three guards run before the dice and consume no randomness -- otherwise "the
gate said no" and "the dice said no" would be indistinguishable on replay.

Nothing here writes state. ``trigger_decision`` is a pure function of numbers
the caller assembled, which is what makes the table in the task spec testable.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping, Sequence

#: How many rounds must pass after an encounter before another may happen.
#: Two is the smallest "catch your breath": one round is no cooldown at all, and
#: three starts to feel like the road takes longer than the fight.
COOLDOWN_ROUNDS = 2
#: How many past encounters are remembered for the repeat check. Older repeats
#: are "that one time, long ago", not grind.
TRACE_DEPTH = 3
#: The floor and ceiling of the per-beat chance. A full-health party is not safe
#: (0.25), and a battered one is not doomed (0.75).
BASE_CHANCE = 0.25
DANGER_WEIGHT = 0.50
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


@dataclass(frozen=True)
class EncounterTrace:
    """The last few encounters, as far as the rhythm gate cares."""

    last_round: int = 0
    signatures: tuple[tuple[tuple[str, int], ...], ...] = ()
    last_outcome: str = ""


@dataclass(frozen=True)
class TriggerDecision:
    """Whether this beat gets an encounter, and why."""

    trigger: bool
    reason: str
    danger: float
    chance: float
    roll: float
    round: int


def party_pulse(sheets: Iterable[Mapping[str, Any]]) -> PartyPulse:
    """Summarise the party from character sheets; dead members are not party.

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
        return PartyPulse(size=0, hp_ratio=1.0, downed=0, levels=())

    total_hp = 0.0
    total_max = 0.0
    downed = 0
    levels: list[int] = []
    for sheet in alive:
        hp = _number(sheet.get("hp"))
        maximum = _number(sheet.get("max_hp"))
        if maximum <= 0:
            maximum = max(hp, 0)
        if hp <= 0:
            downed += 1
        total_hp += max(hp, 0)
        total_max += maximum
        levels.append(int(_number(sheet.get("level"))))
    ratio = 1.0 if total_max <= 0 else max(0.0, min(1.0, total_hp / total_max))
    return PartyPulse(
        size=len(alive), hp_ratio=ratio, downed=downed, levels=tuple(levels),
    )


def encounter_trace(
    state: Mapping[str, Any], *, depth: int = TRACE_DEPTH,
) -> EncounterTrace:
    """Read the last few bounded history entries.

    Old saves predate both fields: a missing ``round`` is "we do not know when",
    and a missing ``signature`` is "we do not know who". Neither is invented.
    ``last_round == 0`` therefore means "no usable history", not "round zero".
    """

    raw = state.get("combat_history")
    history = raw if isinstance(raw, list) else []
    rounds = [
        int(_number(item.get("round")))
        for item in history
        if isinstance(item, Mapping) and int(_number(item.get("round"))) > 0
    ]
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
        last_round=max(rounds, default=0),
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
    """How much this party does *not* want another fight right now."""

    if pulse.size <= 0:
        return 0.0
    wounded = 1.0 - pulse.hp_ratio
    downed = min(1.0, pulse.downed / max(1, pulse.size))
    lost = 1.0 if trace.last_outcome.casefold() in LOSS_OUTCOMES else 0.0
    return round(min(1.0, 0.60 * wounded + 0.25 * downed + 0.15 * lost), 4)


def trigger_decision(
    round_number: int,
    pulse: PartyPulse,
    trace: EncounterTrace,
    rng: Any,
    *,
    combat_status: str = "none",
    request_status: str = "",
    mode: str = "auto",
    cooldown: int = COOLDOWN_ROUNDS,
) -> TriggerDecision:
    """The whole gate, in one place, in the order the task spec states it."""

    current = int(_number(round_number))

    def stop(reason: str, danger: float = 0.0) -> TriggerDecision:
        # 未到掷骰就停下的分支不消耗随机数：重放时"门拦下"与"掷了没中"
        # 必须是两件可分的事。
        return TriggerDecision(
            trigger=False, reason=reason, danger=danger,
            chance=0.0, roll=-1.0, round=current,
        )

    if str(combat_status or "") == "active":
        return stop("in_combat")
    if str(request_status or "") == "pending":
        return stop("pending")
    if str(mode or "") != "auto":
        return stop("manual")
    if pulse.size <= 0:
        return stop("no_party")
    danger = danger_level(pulse, trace)
    if trace.last_round > 0 and current - trace.last_round < max(1, int(cooldown)):
        return stop("cooldown", danger)
    chance = round(min(1.0, BASE_CHANCE + DANGER_WEIGHT * danger), 4)
    roll = float(rng.random())
    return TriggerDecision(
        trigger=roll < chance, reason="danger" if roll < chance else "quiet",
        danger=danger, chance=chance, roll=round(roll, 4), round=current,
    )


def stamp_encounter_round(
    state: Mapping[str, Any], events: Any, round_number: int,
) -> None:
    """Write the narrative round onto the history row a combat just appended.

    The reducer can see combat rounds and nothing else, so it cannot say *when*
    in the story a fight ended. The caller that owns progression can, and the
    history row is already there by the time this runs. Only the row for the
    encounter that just ended is touched -- a stale ``combat`` from an earlier
    fight must not restamp somebody else's history.
    """

    ended = any(
        isinstance(event, Mapping) and event.get("type") == "dnd2024.combat.ended"
        for event in events or ()
    )
    if not ended:
        return
    combat = state.get("combat") if isinstance(state, Mapping) else None
    combat = combat if isinstance(combat, Mapping) else {}
    encounter_id = str(combat.get("encounter_instance_id") or "")
    history = state.get("combat_history") if isinstance(state, Mapping) else None
    if not encounter_id or not isinstance(history, list) or not history:
        return
    last = history[-1]
    if isinstance(last, dict) and last.get("encounter_instance_id") == encounter_id:
        last["round"] = max(0, int(_number(round_number)))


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
    "COOLDOWN_ROUNDS",
    "DANGER_WEIGHT",
    "LOSS_OUTCOMES",
    "TRACE_DEPTH",
    "EncounterTrace",
    "PartyPulse",
    "TriggerDecision",
    "danger_level",
    "encounter_trace",
    "party_pulse",
    "roster_signature",
    "stamp_encounter_round",
    "trigger_decision",
]
