"""S0-GEO5: how long a zone lasts, and what is allowed to shorten it.

``duration_rounds: 10`` means ten *rounds*, but ``dnd2024.turn.advanced`` fires
once per actor.  A countdown spent there burns a round whenever anyone acts, so
the ten-round Grease of an eight-creature fight disappeared inside two rounds --
and no test noticed, because the one test that covered zone expiry asserted
exactly that wrong arithmetic (one ``turn.advanced`` = one round).

What this pins:

* a zone's lifetime is stamped as two absolute deadlines (round and minute) at
  cast time, and the round deadline is what makes one round cost one round;
* expiry is announced as ``zone.removed{reason: "expired"}``, not a silent pop,
  so the event stream stays authoritative;
* the world clock is the other half: a zone ends on a long rest that never
  advances a turn;
* nothing about the caster's survival enters the arithmetic -- duration is
  absolute time.

The boundary (``round + rounds``) deliberately does not hand out a tenth
settlement to the late caster; the rulebook does not define that edge, and
erring short matches how a ``1 round`` duration ends early rather than late.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.engine.world_state import clock_from_minutes, clock_to_minutes
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection

from dnd2024_monk_common import (
    SequenceRng,
    goblin,
    monk_draft,
    monk_instance,
)

from test_dnd2024_channel_control import _inject
from test_dnd2024_combat import _companion, _seed_companion, _set_turn

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
MIRA = "companion:mira"
GREASE = "spell:grease"
FOG_CLOUD = "spell:fog_cloud"

#: 一次性把能给的骰子都备足：区域结算与重复豁免都会掷。
ROLLS = [1] * 60


def _wizard_sheet() -> dict:
    """一级法师，法术书里带 grease 与 fog_cloud（两个"区域 + 时长"样本）。"""

    selection = Dnd2024SpellSelection(RUNTIME.load_bundle("en"))
    requirements = selection.requirements("class:wizard", 1)
    count = int(requirements["prepared_spell_count"])
    minimum = int(requirements["spellbook_minimum"])
    book = [
        GREASE, FOG_CLOUD, "spell:shield", "spell:magic_missile",
        "spell:sleep", "spell:thunderwave", "spell:burning_hands",
    ][:max(minimum, count)]
    draft = monk_draft(RUNTIME)
    draft.update(
        class_ref="class:wizard",
        class_skill_refs=["skill:arcana", "skill:history"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:wizard_a",
        base_abilities={
            "str": 8, "dex": 13, "con": 14, "int": 15, "wis": 12, "cha": 10,
        },
        class_spell_choices={
            "cantrip_refs": ["spell:fire_bolt", "spell:ray_of_frost", "spell:light"],
            "prepared_spell_refs": book[:count],
            "spellbook_refs": book[:minimum],
        },
    )
    return RUNTIME.finalize_character(None, draft)


def _grease_companion() -> dict:
    companion = _companion("mira", "Mira", hp=40, slots={1: 3}, prepared=[GREASE])
    companion["ruleset_character"]["derived"]["spell_save_dc"] = 13
    return companion


def _fight(*, enemies: int = 1, companion: bool = False) -> tuple:
    """A fight with ``enemies`` goblins; the wizard (or Mira) acts first."""

    engine, instance = monk_instance(RUNTIME, _wizard_sheet(), uid="gm")
    if companion:
        # 先在队伍里，再开战：同伴要进先攻表才能拿到回合。
        _seed_companion(instance, _grease_companion())
    roster = [
        {**goblin(position=5), "id": f"goblin-{index}", "name": f"Goblin {index}"}
        for index in range(1, enemies + 1)
    ]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": roster,
    }, SequenceRng([20] + [1] * (enemies + 1)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _party_companion(instance) -> dict:
    return ruleset_runtime.state(instance)["party"]["companions"]["mira"]


def _combat(instance) -> dict:
    return ruleset_runtime.state(instance)["combat"]


def _round(instance) -> int:
    return int(_combat(instance).get("round", 0) or 0)


def _zones(instance) -> dict:
    return _combat(instance).get("zones") or {}


def _cast(
    engine, instance, spell_ref: str = GREASE, *, actor_id: str = PLAYER,
) -> list[dict]:
    state = ruleset_runtime.state(instance)
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"cast-{state['version']}", "type": "cast_spell",
        "expected_version": state["version"], "submitted_by": "gm",
        "actor_id": actor_id, "spell_ref": spell_ref, "slot_level": 1,
        "target_ids": ["enemy:goblin-1"],
    }, SequenceRng(list(ROLLS)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]["events"]


def _end_turn(engine, instance) -> dict:
    """End whoever's turn it is; returns the applied batch."""

    state = ruleset_runtime.state(instance)
    combat = state["combat"]
    actor = str(combat["initiative"][int(combat["turn_index"])])
    resolved = engine.resolve_intent(instance, {
        "intent_id": f"end:{actor}:{state['version']}", "type": "end_turn",
        "expected_version": state["version"], "submitted_by": "gm",
        "actor_id": actor,
    }, SequenceRng(list(ROLLS)))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return resolved["event_batch"]


def _of(events: list[dict], event_type: str) -> list[dict]:
    return [event for event in events if event.get("type") == event_type]


def _advance_to_round(engine, instance, target: int) -> dict:
    """End turns until ``combat["round"]`` reaches ``target``; returns that batch."""

    batch: dict = {}
    limit = len(_combat(instance).get("initiative") or []) * (target + 1) + 8
    for _ in range(limit):
        if _round(instance) >= target:
            return batch
        batch = _end_turn(engine, instance)
    raise AssertionError(f"the round never reached {target}")


# --- the round clock ------------------------------------------------------

def test_a_ten_round_zone_survives_a_round_with_more_actors_than_rounds() -> None:
    """八人桌：一轮八个 ``turn.advanced``，十轮的区域不能在第 4 轮就没了。

    旧实现每个 ``turn.advanced`` 扣一次，十轮的区域在第十次推进（第 2 轮中
    段）就消失；这里是第 4 轮初，必须还在。
    """

    engine, instance = _fight(enemies=7)
    _cast(engine, instance)
    assert _round(instance) == 1

    for _ in range(8 * 3):  # 第 1 轮施放，走完 1→2→3 轮，进入第 4 轮
        _end_turn(engine, instance)

    assert _round(instance) == 4
    assert _zones(instance), "十轮的区域用掉三轮就该还在"


def test_a_ten_round_zone_ends_when_the_eleventh_round_begins() -> None:
    """第 R 轮施放、十轮的区域：第 R+10 轮的第一个 intent 之后消失。

    边界写死在这里，防止实现写成 ``round + rounds - 1`` 或用 ``>`` 比较。
    """

    engine, instance = _fight(enemies=7)
    _cast(engine, instance)

    _advance_to_round(engine, instance, 10)  # 第 R 轮到第 R+9 轮内有效
    assert _round(instance) == 10
    assert _zones(instance), "第十轮开始时区域还在"

    # 第 10 轮的最后一个人结束回合：round 变成 11，但这一批的到期检查是按第
    # 10 轮算的，所以区域不该在这一批里被删。
    _advance_to_round(engine, instance, 11)
    assert _round(instance) == 11
    assert _zones(instance), "到期检查在 intent 边界上跑，不在轮次翻转的瞬间"

    # 第 11 轮的第一个 intent：到点。
    _end_turn(engine, instance)
    assert _zones(instance) == {}


def test_the_expiry_is_announced_in_the_event_stream() -> None:
    """到期不是静默 ``pop``：``zone.removed`` 带 ``reason``，且状态跟着它走。"""

    engine, instance = _fight(enemies=7)
    created = _of(_cast(engine, instance), "dnd2024.zone.created")
    assert len(created) == 1
    zone_id = created[0]["zone_id"]

    _advance_to_round(engine, instance, 11)
    batch = _end_turn(engine, instance)

    removed = [
        event for event in batch["events"]
        if event["type"] == "dnd2024.zone.removed"
    ]
    assert [(event["zone_id"], event["reason"]) for event in removed] == [
        (zone_id, "expired"),
    ], "到期必须在事件流里看得见，否则重放与前端都读不到"
    assert _zones(instance) == {}

    # 同一批重放：幂等。区域已经不在状态里，重放绝不能因为「找不到」而抛错。
    replay = engine.apply_batch(instance, batch)
    assert replay["duplicate"] is True
    assert _zones(instance) == {}


def test_a_zone_whose_caster_died_still_ends_on_the_round_clock() -> None:
    """时长是绝对时间：施法者死了，不需要专注的区域照常走完。

    钉子钉的是「到期不读施法者状态」——把寿命绑到持有者回合上的实现会在
    这里把区域永远留着，因为那个回合再也不会来。用同伴施法：同伴 HP 归零
    后整轮被跳过（``_end_turn_events`` 对 companion 的 hp ≤ 0 直接 continue），
    而队伍还有别的角色，战斗不会因此结束。
    """

    engine, instance = _fight(enemies=3, companion=True)
    _set_turn(engine, instance, MIRA)
    _cast(engine, instance, actor_id=MIRA)
    # 先让她活着走完自己的回合，再倒下：失能角色只能做死亡豁免，不能 end_turn。
    _end_turn(engine, instance)
    _party_companion(instance)["ruleset_character"]["resources"]["hp"] = 0

    _advance_to_round(engine, instance, 11)  # 十轮 = 每个活着的槽各十次
    assert _round(instance) == 11
    assert _zones(instance), "第 R+10 轮刚翻转时还在"
    _end_turn(engine, instance)
    assert _zones(instance) == {}, "施法者不在了，区域照样按自己的时长到期"


# --- the world clock ------------------------------------------------------

def test_a_cast_stamps_both_clocks_and_keeps_no_countdown() -> None:
    engine, instance = _fight()
    before_round = _round(instance)
    before_minute = clock_to_minutes(instance.world_state["clock"])

    created = _of(_cast(engine, instance), "dnd2024.zone.created")
    assert len(created) == 1
    zone = created[0]

    # grease：十轮 = 一分钟（duration._ROUNDS_PER_MINUTE）。
    assert zone["expires_at_round"] == before_round + 10
    assert zone["expires_at_minute"] == before_minute + 1
    assert "rounds_left" not in zone, "倒计时字段已废弃，留着会让人以为还有人在递减"


def test_an_hour_long_zone_uses_the_spell_ceiling_not_the_round_notice() -> None:
    """fog cloud 只写了 ``duration_rounds: 10``，原文是 "up to 1 hour"。

    ``spells.duration`` 取上限，所以两个时钟都该按一小时写。
    """

    engine, instance = _fight()
    before_round = _round(instance)
    before_minute = clock_to_minutes(instance.world_state["clock"])

    created = _of(_cast(engine, instance, FOG_CLOUD), "dnd2024.zone.created")
    assert len(created) == 1
    zone = created[0]

    assert zone["expires_at_round"] == before_round + 600
    assert zone["expires_at_minute"] == before_minute + 60


def test_an_hour_only_duration_still_yields_rounds() -> None:
    """只写了小时的时长（mark 类）也有轮数：0 轮不等于十轮。

    ``duration.resolved.rounds`` 对 "1 hour" 是 0（小时记在 ``hours`` 上），
    直接拿它算会让一小时的区域只在回合上活十轮。
    """

    from src.rulesets.dnd2024.spells.duration import Duration, zone_deadlines

    rounds, minutes = zone_deadlines(
        Duration(0, 60, 1), round_now=3, minute_now=480,
    )
    assert (rounds, minutes) == (603, 540)


def test_breaking_concentration_first_does_not_make_the_expiry_crash() -> None:
    """两条到期路径会撞同一个区域：专注断裂先删、到期检查后找不到它。

    ``_zone_expiry_events`` 对已经不在的区域必须沉默，不能抛出。
    """

    engine, instance = _fight()
    _cast(engine, instance, FOG_CLOUD)  # 专注型区域
    assert _zones(instance)

    _inject(engine, instance, [{
        "type": "dnd2024.concentration.ended", "actor_id": PLAYER,
        "reason": "test",
    }])
    assert _zones(instance) == {}, "专注结束就该清掉区域"

    _advance_to_round(engine, instance, 3)  # 旧代码会在这里找不到区域
    assert _zones(instance) == {}


def test_a_zone_from_an_old_save_is_closed_rather_than_left_immortal() -> None:
    """升级前就在场的区域只记过倒计时（``rounds_left``），没有绝对时限。

    那个倒计时锚不到任何一轮（不知道它是第几轮放的），所以按 fail closed
    结束它：一个永不消失的油腻术比少活几轮更糟。到期照样走事件流。
    """

    engine, instance = _fight()
    _cast(engine, instance)
    combat = _combat(instance)
    zone = next(iter(_zones(instance).values()))
    zone.pop("expires_at_round")
    zone.pop("expires_at_minute")
    zone["rounds_left"] = 3

    assert [event["reason"] for event in engine._zone_expiry_events(instance, combat)] == [
        "expired",
    ]


@pytest.mark.parametrize("spell_ref", [GREASE, FOG_CLOUD])
def test_a_zone_can_end_on_the_world_clock_without_a_single_turn(
    spell_ref: str,
) -> None:
    """一场不推进回合的长休：分钟时钟必须能结束区域。"""

    engine, instance = _fight()
    _cast(engine, instance, spell_ref)
    combat = _combat(instance)
    assert combat["zones"], "刚放下的区域必须还在"

    minutes = clock_to_minutes(instance.world_state["clock"]) + 10_000
    instance.world_state["clock"] = clock_from_minutes(minutes)
    events = engine._zone_expiry_events(instance, combat)
    removed = [event for event in events if event["type"] == "dnd2024.zone.removed"]
    assert [event["reason"] for event in removed] == ["expired"]
    # 专注区域（云雾术）随区域到期一起断专注；油腻术不是专注，不发该事件。
    ended = [event for event in events if event["type"] == "dnd2024.concentration.ended"]
    assert [event["reason"] for event in ended] == (
        ["zone_expired"] if spell_ref == FOG_CLOUD else []
    )
