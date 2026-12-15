"""stable 的 1d4 小时苏醒：骰子在哪掷、到期怎么结算。

2024 / SRD 5.2.1：Stable 的生物 1d4 小时后恢复 1 点生命值。

这组用例钉住三件事，顺序即缺陷发生顺序：

1. **骰子在"变成 stable"那一刻掷**，不是等到时间推进补算——玩家当场看到骰面，
   重放也不会重掷；
2. **骰面与绝对分钟一起进状态**，结算器只读分钟、日志只读骰面；
3. **到期才结算**，且结算走 heal 事件，顺带清掉 unconscious/stable/death_saves。

第三条要等结算器落地（J12 §4.11），这里先钉前两条与 reducer 的写入形状。
"""

from __future__ import annotations

from copy import deepcopy

from src.engine.modules import ruleset_runtime
from src.engine.world_events import advance_game_time, advance_world_time
from src.engine.world_state import clock_to_minutes, world_clock
from src.rulesets.dnd2024.combat.primitives import world_minutes
from src.rulesets.dnd2024.combat.reducer_common import ReduceContext
from src.rulesets.dnd2024.combat.reducer_health import _reduce_death_save_resolved
from src.rulesets.dnd2024.combat.stable_wake import stable_wake
from src.rulesets.dnd2024.resting.character_time import settle_character_time
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.services import ruleset_travel
from tests.rulesets import test_dnd2024_travel_halt as halt
from tests.rulesets.dnd2024_monk_common import goblin, monk_draft, monk_instance
from tests.rulesets.test_dnd2024_combat import SequenceRng, _instance, _start


class _Face:
    """只回答 1d4：其它面值出现就是接线错到了别的骰子。"""

    def __init__(self, face: int) -> None:
        self.face = face

    def randint(self, minimum: int, maximum: int) -> int:
        assert (minimum, maximum) == (1, 4), (minimum, maximum)
        return self.face


def _snapshot() -> dict:
    return {
        "ruleset_state": {"combat": {"enemies": {}}},
        "characters": {"u1": {"resources": {"hp": 0}, "conditions": {}}},
    }


def _context() -> ReduceContext:
    return ReduceContext(
        bundle=None, conditions_of=None,
        expire_conditions=None, remove_concentration_conditions=None,
    )


def test_the_die_is_a_d4_and_the_hour_is_sixty_minutes() -> None:
    assert stable_wake(0, _Face(1)) == {"wake_roll": 1, "wakes_at": 60}
    assert stable_wake(600, _Face(4)) == {"wake_roll": 4, "wakes_at": 840}


def test_a_third_successful_death_save_rolls_the_hour() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "death_saves": {"successes": 2, "failures": 0},
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "wake-save", "type": "death_save", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm",
    }, SequenceRng([10, 3]))

    event = next(
        item for item in resolved["event_batch"]["events"]
        if item.get("type") == "dnd2024.death_save.resolved"
    )
    assert event["stable"] is True
    # 第二个骰子就是 1d4：掷在结算这一刻，不是等到推进。
    assert event["wake_roll"] == 3
    assert event["wakes_at"] == 180


def test_the_hour_lands_in_the_condition_not_only_the_event() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "death_saves": {"successes": 2, "failures": 0},
    }
    resolved = engine.resolve_intent(instance, {
        "intent_id": "wake-save-2", "type": "death_save", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm",
    }, SequenceRng([10, 2]))
    engine.apply_batch(instance, resolved["event_batch"])

    stable = instance.get_character_sheet("gm")["ruleset_character"][
        "conditions"
    ]["stable"]
    assert stable == {"duration": "until_healed", "wakes_at": 120, "wake_roll": 2}


def test_a_stable_condition_without_a_hour_keeps_its_old_shape() -> None:
    """旧存档与新事件并存：没有 ``wakes_at`` 就不假装有。"""

    snapshot = _snapshot()
    _reduce_death_save_resolved(snapshot, {
        "type": "dnd2024.death_save.resolved", "actor_id": "player:u1",
        "roll": 10, "successes": 3, "failures": 0,
        "stable": True, "dead": False, "hp": 0,
    }, _context())

    assert snapshot["characters"]["u1"]["conditions"]["stable"] == {
        "duration": "until_healed",
    }


def test_replaying_the_same_event_does_not_reroll_the_hour() -> None:
    """骰值随事件入账，所以重放写下的是同一个数——不是新的 1d4。"""

    event = {
        "type": "dnd2024.death_save.resolved", "actor_id": "player:u1",
        "roll": 10, "successes": 3, "failures": 0,
        "stable": True, "dead": False, "hp": 0,
        "wake_roll": 4, "wakes_at": 240,
    }
    first, second = _snapshot(), _snapshot()
    _reduce_death_save_resolved(first, deepcopy(event), _context())
    _reduce_death_save_resolved(second, deepcopy(event), _context())

    assert first["characters"]["u1"]["conditions"] == \
        second["characters"]["u1"]["conditions"]


def test_medicine_stability_also_rolls_the_hour() -> None:
    engine, instance = _instance()
    _start(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]

    events = engine._stabilize_events(
        instance, combat,
        {"actor_id": "player:gm", "target_id": "player:gm"},
        SequenceRng([15, 2]),
    )

    stable = next(item for item in events if item.get("condition") == "stable")
    assert stable["wake_roll"] == 2
    assert stable["wakes_at"] == 120


def test_spare_the_dying_claims_its_wake_hour_on_the_event_and_sheet() -> None:
    """`Spare the Dying` 走 `mode == "stabilize"`，必须与死亡豁免共用同一颗骰。

    这条用例从真实施法入口进：两个玩家开局，施法者先手、队友 0 HP，施放
    `spell:spare_the_dying`。事件与 canonical 都要带 1d4 的 `wake_roll` 与
    `wakes_at`——只补事件不落状态，或只落状态不掷骰，到点都不会有人醒。
    """

    runtime = Dnd2024Runtime()
    draft = monk_draft(runtime, "en")
    draft["feat_choice_answers"]["feat:magic_initiate_cleric"] = {
        "spellcasting_ability": ["wis"],
        "cantrips": ["sacred_flame", "spare_the_dying"],
        "level_1_spell": ["bless"],
    }
    sheet = runtime.finalize_character(None, draft)
    engine, instance = monk_instance(runtime, sheet)
    ally_sheet = deepcopy(sheet)
    ally_sheet["ruleset_character"]["resources"]["hp"] = 0
    ally_sheet["ruleset_character"]["conditions"] = {}
    instance.players["ally"] = {"character_name": "Bryn", "character_sheet": ally_sheet}

    started = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm", "enemies": [goblin(position=5)],
    }, SequenceRng([1, 20, 1]))
    assert started["ok"], started
    assert engine.apply_batch(instance, started["event_batch"])["applied"]
    assert ruleset_runtime.state(instance)["combat"]["initiative"][0] == "player:gm"

    now = world_minutes(instance)
    version = ruleset_runtime.state(instance)["version"]
    cast = engine.resolve_intent(instance, {
        "intent_id": f"cast-spare:{version}", "type": "cast_spell",
        "expected_version": version, "submitted_by": "gm",
        "actor_id": "player:gm", "spell_ref": "spell:spare_the_dying",
        "target_id": "player:ally", "slot_level": 0,
    }, SequenceRng([3]))
    assert cast["ok"], cast
    events = cast["event_batch"]["events"]
    applied = next(
        event for event in events
        if event.get("type") == "condition.applied" and event.get("condition") == "stable"
    )
    assert applied["wake_roll"] == 3
    assert applied["wakes_at"] == now + 180

    assert engine.apply_batch(instance, cast["event_batch"])["applied"]
    stable = instance.get_character_sheet("ally")["ruleset_character"]["conditions"]["stable"]
    assert stable["wake_roll"] == 3
    assert stable["wakes_at"] == now + 180

    woken = settle_character_time(instance, now + 180)
    assert woken == [{
        "uid": "ally", "wakes_at": now + 180, "wake_roll": 3, "hp": 1,
    }]
    after = instance.get_character_sheet("ally")["ruleset_character"]
    assert after["resources"]["hp"] == 1
    assert "stable" not in after["conditions"]


def _sleeping(instance, *, wakes_at: int, uid: str = "gm") -> dict:
    canonical = instance.get_character_sheet(uid)["ruleset_character"]
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "stable": {
            "duration": "until_healed", "wakes_at": wakes_at, "wake_roll": 2,
        },
        "death_saves": {"successes": 3, "failures": 0},
    }
    return canonical


def test_the_clock_walking_past_the_hour_wakes_him() -> None:
    engine, instance = _instance()
    _sleeping(instance, wakes_at=120)

    woken = settle_character_time(instance, 120)

    assert [row["uid"] for row in woken] == ["gm"]
    after = instance.get_character_sheet("gm")["ruleset_character"]
    assert after["resources"]["hp"] == 1
    # `dead/unconscious/stable/death_saves` 一起清掉：醒来不是"hp 变 1 但还在昏迷"。
    assert after["conditions"] == {}


def test_one_minute_short_does_not_wake_him() -> None:
    engine, instance = _instance()
    _sleeping(instance, wakes_at=120)

    assert settle_character_time(instance, 119) == []
    assert instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] == 0


def test_settling_the_same_moment_twice_heals_once() -> None:
    engine, instance = _instance()
    _sleeping(instance, wakes_at=120)
    assert len(settle_character_time(instance, 120)) == 1
    # 第二次找不到 stable 了：醒来这件事已经把它清掉，幂等不靠 operation_log 兜底。
    assert settle_character_time(instance, 120) == []


def test_a_stable_without_an_hour_never_wakes_on_its_own() -> None:
    """旧存档的 stable 没有起点，不追溯掷骰，也就不自己醒。"""

    engine, instance = _instance()
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["resources"]["hp"] = 0
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "stable": {"duration": "until_healed"},
    }

    assert settle_character_time(instance, 10 * 1440) == []
    assert instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] == 0


def test_the_wake_lands_once_in_the_operation_log() -> None:
    """结算不进 ledger，所以幂等凭证是 sheet 上的 operation log。"""

    engine, instance = _instance()
    _sleeping(instance, wakes_at=120)
    before = int(instance.get_character_sheet("gm").get("ruleset_revision", 0) or 0)

    assert len(settle_character_time(instance, 120)) == 1
    sheet = instance.get_character_sheet("gm")

    assert int(sheet["ruleset_revision"]) == before + 1
    log = sheet["ruleset_operation_log"]
    assert [row["operation_id"] for row in log] == ["stable_wake:gm:120"]
    assert log[0]["kind"] == "stable_wake" and log[0]["wake_roll"] == 2


def test_two_characters_due_at_the_same_moment_wake_in_uid_order() -> None:
    """同一片内两人同刻到期：顺序是 ``(wakes_at, uid)``，不是字典插入序。"""

    engine, instance = _instance()
    _sleeping(instance, wakes_at=120)
    instance.players["ally"] = {
        "character_name": "Bob",
        "character_sheet": deepcopy(instance.get_character_sheet("gm")),
    }

    woken = settle_character_time(instance, 120)

    # 插入序是 gm → ally；结算序必须是 ally → gm。
    assert [row["uid"] for row in woken] == ["ally", "gm"]
    for uid in ("gm", "ally"):
        after = instance.get_character_sheet(uid)["ruleset_character"]
        assert after["resources"]["hp"] == 1 and after["conditions"] == {}


def test_a_healed_condition_never_wakes_again() -> None:
    """治疗先清掉 stable，``wakes_at`` 随之消失，到点不再 +1。"""

    engine, instance = _instance()
    canonical = _sleeping(instance, wakes_at=120)
    canonical["conditions"].pop("stable")
    canonical["conditions"].pop("unconscious")
    canonical["resources"]["hp"] = 5

    assert settle_character_time(instance, 600) == []
    assert instance.get_character_sheet("gm")["ruleset_character"]["resources"]["hp"] == 5


def test_the_hour_starts_at_the_world_clock_not_at_zero() -> None:
    """`Spare the Dying` 与 Medicine 共用同一条掷骰：骰面折算的是绝对分钟。

    这条钉住折算口径——若把基准写成 0（而不是当时的时钟），一个第 10 小时的
    施放会算出 240 而不是 840，结算器就会让他在过去醒来。
    """

    engine, instance = _instance()
    advance_world_time(instance, 600)

    assert world_minutes(instance) == 600
    assert stable_wake(world_minutes(instance), _Face(2)) == {
        "wake_roll": 2, "wakes_at": 720,
    }


def test_the_door_splits_by_day_and_settles_each_step() -> None:
    """回合推进超一天会拆片：醒来跟着片走，不跟着整次推进走。

    ``round_checks`` 原来一次推进不分片，收敛到 ``advance_game_time`` 后这里
    会拆成 1440 + 1440 + 120。醒来落在第二片（时钟 2880 ≥ 1500），第一片不醒。
    """

    engine, instance = _instance()
    _sleeping(instance, wakes_at=1500)
    steps: list[tuple[int, list[str]]] = []
    outcomes: list[dict] = []

    def follow(target) -> None:
        target_minutes = clock_to_minutes(world_clock(getattr(target, "world_state", None)))
        steps.append((target_minutes, [row["uid"] for row in settle_character_time(
            target, target_minutes,
        )]))

    advanced = advance_game_time(
        instance, 3000, advance_adventure_world=follow, outcomes=outcomes,
    )

    assert advanced == 3000
    # 每片一次跟随：片内先结算，再让域侧反应；receipts 仍是平铺的一张表。
    assert [moment for moment, _ in steps] == [1440, 2880, 3000]
    assert [uids for _, uids in steps] == [[], ["gm"], []]
    assert len(outcomes) == 3


def test_a_carried_ally_wakes_while_the_party_is_still_walking() -> None:
    """旅会推进时钟，醒来必须跟着同一条推进发生。

    规则上倒下的队友可以被带着走（旅行不要求 HP ≥ 1），所以"六天的路上他
    早就醒了"是必须成立的事实，而不是只写在文档里。这里用一整段 300 分钟
    的旅程，把 ``wakes_at`` 放在 120，走完就该是 HP 1。
    """

    instance = halt._instance("u1")
    canonical = instance.get_character_sheet("u1")["ruleset_character"]
    # 这条用例的存档是旅行侧最小卡，不带 resources 块；醒来只需要 hp 与条件。
    canonical.setdefault("resources", {})["hp"] = 0
    canonical["conditions"] = {
        "unconscious": {"source": "zero_hp"},
        "stable": {
            "duration": "until_healed", "wakes_at": 120, "wake_roll": 2,
        },
    }

    result = ruleset_travel.commit_travel(
        instance, halt.RUNTIME, halt._intent("mill"), halt._Scripted([1.0]),
        {"network": halt._line(), "markers": {}},
        advance_adventure_world=lambda target: settle_character_time(
            target, clock_to_minutes(world_clock(getattr(target, "world_state", None))),
        ),
    )

    assert result["ok"], result
    assert instance.get_character_sheet("u1")["ruleset_character"][
        "resources"
    ]["hp"] == 1