"""S9/J1：节奏闸门只读事实——血量、疲劳、历史、这一程的路，不读叙事的心情。

这里守的是"机器能不能被重放"：门拦下时不能消耗随机数，段用完了不能掷，
同一 seed 必须给同一个答案。危险度的单调性单独钉一遍，因为它是唯一一个
"写错了也照样能跑"的公式。

锚点是"这一程走了几个旅行日"，不是世界时钟：休息也推进时钟，但它不在路上。
"""

from __future__ import annotations

import random

import pytest

from src.rulesets.dnd2024.encounters import (
    EncounterTrace,
    JourneyState,
    PartyPulse,
    danger_level,
    encounter_trace,
    journey_state,
    party_pulse,
    roster_signature,
    trigger_decision,
)
from src.rulesets.dnd2024.encounters.rhythm import BASE_CHANCE, DANGER_WEIGHT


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


def _sheet(
    hp: int, max_hp: int, level: int = 3, *, dead: bool = False, exhaustion: int = 0,
) -> dict:
    """A sheet shaped like the real one: the numbers live in ``ruleset_character``.

    真实角色卡顶层的 ``hp`` / ``max_hp`` / ``level`` 是**开卡快照**，之后再也不写
    （战斗改 ``ruleset_character.resources.hp``）。这里按真实形状造卡，否则用例
    会和实现一起读那个冻结字段，给出一致但错误的绿灯——``deceased`` 那次就是这样。
    """
    canonical: dict = {
        "resources": {"hp": hp, "max_hp": max_hp},
        "build": {"level": level},
    }
    if exhaustion:
        canonical["conditions"] = {"exhaustion": exhaustion}
    sheet: dict = {"ruleset_character": canonical}
    if dead:
        sheet["deceased"] = True
    return sheet


def _pulse() -> PartyPulse:
    return PartyPulse(4, 1.0, 0, (3, 3, 3, 3))


def _journey(
    segments: int = 1, rolled: int = 0, triggered: int = 0, destination: str = "",
) -> JourneyState:
    return JourneyState(
        segments=segments, rolled=rolled, triggered=triggered, destination=destination,
    )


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
    """旧档只有扁平字段：读不到上限时按满血算，不能凭空造危险。"""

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


def test_the_canonical_sheet_wins_over_the_frozen_flat_fields() -> None:
    """顶层 ``hp`` 是开卡快照；战斗只改 canonical。闸门必须读 canonical。

    这条用例来自一次实测：canonical 打到 1/4 血，``party_pulse`` 仍报
    ``hp_ratio == 1.0``，于是 ``danger`` 恒为 0、"伤得越重越危险"整条规格静默失效。
    """

    sheet = _sheet(3, 40)
    sheet["hp"] = 40
    sheet["max_hp"] = 40
    sheet["level"] = 1
    pulse = party_pulse([sheet])
    assert pulse.hp_ratio == pytest.approx(3 / 40)
    assert pulse.levels == (3,)


def test_exhaustion_raises_the_danger() -> None:
    rested = PartyPulse(4, 1.0, 0, (3, 3, 3, 3))
    tired = PartyPulse(4, 1.0, 0, (3, 3, 3, 3), exhaustion=3)
    assert danger_level(rested, EncounterTrace()) == 0.0
    assert danger_level(tired, EncounterTrace()) == pytest.approx(0.15)


def test_the_worst_member_sets_the_party_exhaustion() -> None:
    """队伍速度按最慢的人算：三个满状态摊不薄一个 3 级疲劳的队友。"""

    pulse = party_pulse([
        _sheet(30, 30), _sheet(30, 30), _sheet(30, 30, exhaustion=3),
    ])
    assert pulse.exhaustion == 3


def test_a_broken_party_is_maximally_dangerous() -> None:
    """四项权重之和必须是 1.0，否则 danger 不再是一个概率。"""

    pulse = PartyPulse(4, 0.0, 4, (3, 3, 3, 3), exhaustion=3)
    trace = EncounterTrace(last_outcome="party_defeated")
    assert danger_level(pulse, trace) == 1.0


def test_no_journey_is_not_midnight() -> None:
    """不在路上 → 不掷，而不是"当作第 0 分钟"每拍都掷一次。"""

    decision = trigger_decision(_journey(segments=0), _pulse(), EncounterTrace(), NoRandom())
    assert decision.trigger is False
    assert decision.reason == "no_journey"


def test_a_short_leg_still_gets_its_roll() -> None:
    """上午一趟、下午一趟：两段短途各掷一次，不攒够 8 小时才掷。"""

    decision = trigger_decision(
        _journey(segments=1), _pulse(), EncounterTrace(), FixedRoll(0.99),
    )
    assert decision.reason == "quiet"
    assert decision.roll == 0.99


def test_a_leg_rolls_once_per_travel_day() -> None:
    """跨三个旅行日的一段路：每天各掷一次，掷完才 ``not_yet``。"""

    pulse = _pulse()
    for rolled in range(3):
        decision = trigger_decision(
            _journey(segments=3, rolled=rolled), pulse, EncounterTrace(),
            FixedRoll(0.99),
        )
        assert decision.reason == "quiet", rolled
    done = trigger_decision(
        _journey(segments=3, rolled=3), pulse, EncounterTrace(), NoRandom(),
    )
    assert done.reason == "not_yet"


def test_a_protected_destination_spares_the_last_leg_after_an_encounter() -> None:
    decision = trigger_decision(
        _journey(segments=2, rolled=1, triggered=1, destination="story"),
        _pulse(), EncounterTrace(), NoRandom(),
    )
    assert decision.trigger is False
    assert decision.reason == "destination_protected"


def test_a_protected_destination_does_not_spare_a_quiet_road() -> None:
    """一路无事走到剧情门口：那恰恰是最后一个该掷的地方。"""

    decision = trigger_decision(
        _journey(segments=2, rolled=1, triggered=0, destination="story"),
        _pulse(), EncounterTrace(), FixedRoll(0.0),
    )
    assert decision.trigger is True
    assert decision.reason == "danger"


def test_a_protected_destination_only_spares_the_last_leg() -> None:
    """终点保护护的是"到门口"，不是"整条路"：前一段照掷。"""

    decision = trigger_decision(
        _journey(segments=3, rolled=0, triggered=1, destination="safe"),
        _pulse(), EncounterTrace(), FixedRoll(0.0),
    )
    assert decision.trigger is True


def test_a_quiet_beat_does_not_roll_at_all() -> None:
    """门拦下时返回 -1 的掷骰值：这是"没掷"，不是"掷了 0"。"""

    decision = trigger_decision(
        _journey(), _pulse(), EncounterTrace(), NoRandom(), combat_status="active",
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
        _journey(), _pulse(), EncounterTrace(), NoRandom(), **kwargs,
    )
    assert decision.trigger is False
    assert decision.reason == reason


def test_no_party_is_not_an_encounter() -> None:
    decision = trigger_decision(
        _journey(), PartyPulse(0, 1.0, 0, ()), EncounterTrace(), NoRandom(),
    )
    assert decision.reason == "no_party"


def test_the_same_seed_replays_the_same_answer() -> None:
    pulse = PartyPulse(4, 0.5, 0, (3, 3, 3, 3))
    first = trigger_decision(_journey(segments=2), pulse, EncounterTrace(), random.Random(7))
    second = trigger_decision(_journey(segments=2), pulse, EncounterTrace(), random.Random(7))
    assert first == second


def test_a_wounded_party_has_a_better_chance_than_a_healthy_one() -> None:
    healthy = trigger_decision(_journey(), _pulse(), EncounterTrace(), random.Random(1))
    wounded = trigger_decision(
        _journey(), PartyPulse(4, 0.2, 2, (3, 3, 3, 3)), EncounterTrace(), random.Random(1),
    )
    assert wounded.chance > healthy.chance
    assert healthy.chance == pytest.approx(BASE_CHANCE)


def test_the_gate_chance_keeps_the_old_scene_rate_not_the_old_cell_rate() -> None:
    """S10 §6 验收 32：新概率的标定目标是旧「有真场景」的频率。

    旧 24 行表铺 100 格，``clay_road``（89–92）那 4 格只有雨、没有决定也没有
    线索，命中它时闸门仍记作「这段有戏」。S10 删掉它后 100 格全是真场景；
    若沿用旧的 0.25 / 0.75，真场景率会从 0.24 / 0.72 悄悄涨到 0.25 / 0.75。
    标定把整条曲线乘以旧表的场景密度 96/100，所以每段期望的真场景数不变。
    """

    old_base, old_weight = 0.25, 0.50
    old_scene_share = 96 / 100  # 24 rows over 100 rolls; clay_road 89-92 was texture
    assert BASE_CHANCE == pytest.approx(old_base * old_scene_share)
    assert DANGER_WEIGHT == pytest.approx(old_weight * old_scene_share)
    for danger in (0.0, 0.25, 0.5, 1.0):
        old_scene_rate = min(1.0, old_base + old_weight * danger) * old_scene_share
        new_scene_rate = min(1.0, BASE_CHANCE + DANGER_WEIGHT * danger)
        assert new_scene_rate == pytest.approx(old_scene_rate)
    # 不是旧曲线：直接沿用 0.25 就是把质地格也算成有戏的旧口径。
    assert BASE_CHANCE < old_base
    assert BASE_CHANCE + DANGER_WEIGHT == pytest.approx(0.72)


def test_journey_state_clamps_a_half_written_row() -> None:
    """半写的行不能让闸门多掷：``triggered <= rolled <= segments`` 由读取处保证。"""

    journey = journey_state({"journey": {"segments": 2, "rolled": 5, "triggered": 4}})
    assert journey.segments == 2
    assert journey.rolled == 2
    assert journey.triggered == 2


def test_journey_state_defaults_to_not_on_the_road() -> None:
    assert journey_state({}) == JourneyState()
    assert journey_state({"journey": None}) == JourneyState()


def test_trace_reads_signature_and_outcome() -> None:
    state = {
        "combat_history": [
            {"encounter_instance_id": "a", "outcome": "victory",
             "signature": [["wolf", 3]]},
            {"encounter_instance_id": "b", "outcome": "retreat",
             "signature": [["goblin-warrior", 4], ["wolf", 2]]},
            {"encounter_instance_id": "c", "outcome": "victory"},
        ],
    }
    trace = encounter_trace(state)
    assert trace.last_outcome == "victory"
    # 只有带签名的条目参与重复判断；顺序按时间正序。
    assert trace.signatures == (
        (("wolf", 3),),
        (("goblin-warrior", 4), ("wolf", 2)),
    )


def test_trace_is_bounded() -> None:
    state = {
        "combat_history": [
            {"signature": [[f"c{index}", 1]]} for index in range(1, 10)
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
