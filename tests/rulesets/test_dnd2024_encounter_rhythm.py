"""S9：节奏闸门只读事实——血量、历史、回合，不读叙事的心情。

这里守的是"机器能不能被重放"：门拦下时不能消耗随机数，冷却未过时不能掷，
同一 seed 必须给同一个答案。危险度的单调性单独钉一遍，因为它是唯一一个
"写错了也照样能跑"的公式。
"""

from __future__ import annotations

import random

import pytest

from src.rulesets.dnd2024.encounters import (
    EncounterTrace,
    PartyPulse,
    danger_level,
    encounter_trace,
    party_pulse,
    roster_signature,
    trigger_decision,
)


class NoRandom:
    """An rng that fails the test if the gate rolls before it is allowed to."""

    def random(self) -> float:
        raise AssertionError("the gate must not roll before the guards pass")

    def randint(self, minimum: int, maximum: int) -> int:
        raise AssertionError("the gate must not roll before the guards pass")


class FixedRoll:
    def __init__(self, value: float) -> None:
        self.value = value
        self.rolls = 0

    def random(self) -> float:
        self.rolls += 1
        return self.value


def _sheet(hp: int, max_hp: int, level: int = 3, *, dead: bool = False) -> dict:
    # 真实角色卡的存活标记是 ``deceased``。这里原本写 ``conditions.dead``，
    # 于是"死亡成员不算队友"这条用例跟着实现一起错了——两边都读同一个
    # 不存在的字段，测试反而给了绿灯。
    sheet: dict = {"hp": hp, "max_hp": max_hp, "level": level}
    if dead:
        sheet["deceased"] = True
    return sheet


def test_party_pulse_reads_totals_not_the_mean_of_ratios() -> None:
    pulse = party_pulse([
        _sheet(1, 40), _sheet(30, 30), _sheet(30, 30), _sheet(30, 30),
    ])
    assert pulse.size == 4
    assert pulse.hp_ratio == pytest.approx(91 / 130)
    assert pulse.downed == 0
    assert pulse.levels == (3, 3, 3, 3)


def test_a_dead_member_is_not_a_party_member() -> None:
    pulse = party_pulse([_sheet(30, 30), _sheet(0, 30, dead=True)])
    assert pulse.size == 1
    assert pulse.hp_ratio == 1.0
    assert pulse.levels == (3,)


def test_a_wipe_is_not_a_party() -> None:
    """全灭之后 ``no_party`` 必须拦住闸门：朝一队死人掷遭遇是玩家能看见的错误。"""

    pulse = party_pulse([_sheet(0, 30, dead=True), _sheet(0, 30, dead=True)])
    assert pulse.size == 0
    assert pulse.levels == ()


def test_missing_max_hp_does_not_manufacture_danger() -> None:
    pulse = party_pulse([{"hp": 7, "level": 2}])
    assert pulse.hp_ratio == 1.0
    assert pulse.downed == 0


def test_downed_counts_the_zeroes() -> None:
    pulse = party_pulse([_sheet(0, 30), _sheet(30, 30)])
    assert pulse.downed == 1
    assert pulse.hp_ratio == pytest.approx(0.5)


def test_danger_rises_with_wounds_then_with_a_loss() -> None:
    healthy = PartyPulse(size=4, hp_ratio=1.0, downed=0, levels=(3,) * 4)
    wounded = PartyPulse(size=4, hp_ratio=0.5, downed=0, levels=(3,) * 4)
    downed = PartyPulse(size=4, hp_ratio=0.5, downed=1, levels=(3,) * 4)
    assert danger_level(healthy, EncounterTrace()) == 0.0
    assert danger_level(healthy, EncounterTrace()) < danger_level(wounded, EncounterTrace())
    assert danger_level(wounded, EncounterTrace()) < danger_level(downed, EncounterTrace())
    lost = EncounterTrace(last_outcome="party_defeated")
    assert danger_level(downed, EncounterTrace()) < danger_level(downed, lost)


@pytest.mark.parametrize("outcome", ["party_defeated", "party_incapacitated"])
def test_a_lost_fight_raises_the_danger(outcome: str) -> None:
    """``combat_history.outcome`` 存的是 ``combat.ended`` 的 reason 原文。"""

    healthy = PartyPulse(size=4, hp_ratio=1.0, downed=0, levels=(3,) * 4)
    assert danger_level(healthy, EncounterTrace(last_outcome=outcome)) > danger_level(
        healthy, EncounterTrace(),
    )


def test_an_unclear_outcome_is_not_a_loss() -> None:
    """``gm`` 是"GM 手动结束"，不是胜负：判成损失会让下一场凭空更危险。"""

    healthy = PartyPulse(size=4, hp_ratio=1.0, downed=0, levels=(3,) * 4)
    assert danger_level(healthy, EncounterTrace(last_outcome="gm")) == danger_level(
        healthy, EncounterTrace(),
    )


def test_a_quiet_beat_does_not_roll_at_all() -> None:
    """门拦下时返回 -1 的掷骰值：这是"没掷"，不是"掷了 0"。"""

    decision = trigger_decision(
        4, PartyPulse(4, 1.0, 0, (3, 3, 3, 3)), EncounterTrace(),
        NoRandom(), combat_status="active",
    )
    assert decision.trigger is False
    assert decision.reason == "in_combat"
    assert decision.roll == -1.0


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"request_status": "pending"}, "pending"),
        ({"mode": "assist"}, "manual"),
    ],
)
def test_guards_run_before_the_dice(kwargs, reason) -> None:
    decision = trigger_decision(
        4, PartyPulse(4, 1.0, 0, (3, 3, 3, 3)), EncounterTrace(), NoRandom(), **kwargs,
    )
    assert decision.trigger is False
    assert decision.reason == reason


def test_no_party_is_not_an_encounter() -> None:
    decision = trigger_decision(
        3, PartyPulse(0, 1.0, 0, ()), EncounterTrace(), NoRandom(),
    )
    assert decision.reason == "no_party"


def test_cooldown_holds_until_two_rounds_have_passed() -> None:
    trace = EncounterTrace(last_round=4, signatures=((("wolf", 3),),))
    pulse = PartyPulse(4, 1.0, 0, (3, 3, 3, 3))
    too_soon = trigger_decision(5, pulse, trace, NoRandom())
    assert too_soon.reason == "cooldown"
    # 第 6 回合才回到判定；这里给一个必中的骰，证明门确实放行了。
    allowed = trigger_decision(6, pulse, trace, FixedRoll(0.0))
    assert allowed.reason == "danger"
    assert allowed.trigger is True


def test_old_saves_have_no_cooldown() -> None:
    """旧档的历史没有 round：那是"不知道什么时候"，不是"发生在第 0 回合"。"""

    trace = EncounterTrace(last_round=0, signatures=((("wolf", 3),),))
    decision = trigger_decision(
        1, PartyPulse(4, 1.0, 0, (3, 3, 3, 3)), trace, FixedRoll(0.99),
    )
    assert decision.reason == "quiet"
    assert decision.roll == 0.99


def test_the_same_seed_replays_the_same_answer() -> None:
    pulse = PartyPulse(4, 0.5, 0, (3, 3, 3, 3))
    trace = EncounterTrace(last_round=8, signatures=((("wolf", 3),),))
    first = trigger_decision(12, pulse, trace, random.Random(7))
    second = trigger_decision(12, pulse, trace, random.Random(7))
    assert first == second


def test_a_wounded_party_has_a_better_chance_than_a_healthy_one() -> None:
    healthy = trigger_decision(
        6, PartyPulse(4, 1.0, 0, (3, 3, 3, 3)), EncounterTrace(), random.Random(1),
    )
    wounded = trigger_decision(
        6, PartyPulse(4, 0.2, 2, (3, 3, 3, 3)), EncounterTrace(), random.Random(1),
    )
    assert wounded.chance > healthy.chance
    assert healthy.chance == pytest.approx(0.25)


def test_trace_reads_round_signature_and_outcome() -> None:
    state = {
        "combat_history": [
            {"encounter_instance_id": "a", "round": 3, "outcome": "victory",
             "signature": [["wolf", 3]]},
            {"encounter_instance_id": "b", "round": 9, "outcome": "retreat",
             "signature": [["goblin-warrior", 4], ["wolf", 2]]},
            {"encounter_instance_id": "c", "round": 12, "outcome": "victory"},
        ],
    }
    trace = encounter_trace(state)
    assert trace.last_round == 12
    assert trace.last_outcome == "victory"
    # 只有带签名的条目参与重复判断；顺序按时间正序。
    assert trace.signatures == (
        (("wolf", 3),),
        (("goblin-warrior", 4), ("wolf", 2)),
    )


def test_trace_is_bounded() -> None:
    state = {
        "combat_history": [
            {"round": index, "signature": [[f"c{index}", 1]]}
            for index in range(1, 10)
        ],
    }
    trace = encounter_trace(state, depth=2)
    assert trace.signatures == ((("c8", 1),), (("c9", 1),))


def test_roster_signature_strips_instance_suffixes_and_groups() -> None:
    enemies = {
        "wolf-1": {"id": "wolf-1"},
        "wolf-2": {"id": "wolf-2"},
        "goblin-warrior-1": {"id": "goblin-warrior-1"},
    }
    assert roster_signature(enemies) == (("goblin-warrior", 1), ("wolf", 2))


def test_roster_signature_prefers_profile_id_when_present() -> None:
    enemies = {"enemy-7": {"id": "enemy-7", "profile_id": "wolf"}}
    assert roster_signature(enemies) == (("wolf", 1),)
