"""`ends_on: ["damage_dealt"]` 的调用点：回合边界上的持续伤害。

`attack_roll` 与 `spell_cast` 在产出伤害的**同一个批次**里就已经触发，所以
"我打了伤害"对武器攻击和施法来说，在伤害落地之前就是既成事实——那两条路径
不需要第二次触发。剩下的唯一一种"没有攻击、也没有施法"的伤害是持续伤害：
它由几个回合前施放的效应在**别人回合的边界**上付出来，付款人是当初写下这条
tick 的人，不是这一刻的行动者。

三件事分别钉住：

1. 付款人身上带 `ends_on` 含 `damage_dealt` 的状态，在那一笔伤害之后结束，
   专注随之断裂（`dnd2024.concentration.ended`）；
2. 触发键在**付款人**身上，不在受伤者身上——受伤者带同样的状态不受影响；
3. 码要真的对得上：只声明 `attack_roll` / `spell_cast` 的状态不受这笔伤害
   影响（藏匿用的 `invisible` 就是这个形状）。

第四件事钉边界语义：一句"deals damage"，零伤害不算。
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.primitives import canonical

from test_dnd2024_sp5_persistent_effects import (
    _combat,
    _conditions,
    _end_turn,
    _inject,
    _of_type,
)

INVISIBLE_ENDS = ["attack_roll", "damage_dealt", "spell_cast"]


def _invisible(
    instance, target_id: str, *, ends_on: list[str], owner: str = "",
) -> dict:
    """The state `invisibility` would have stamped, without a second caster.

    ``owner`` is the concentrated caster; leaving it empty produces the other
    shape the trigger knows about: a state with nobody concentrating on it,
    which is removed on its own instead of ending a spell.
    """

    event: dict = {
        "type": "condition.applied", "target_id": target_id,
        "condition": "invisible", "duration": "concentration",
        "source_actor_id": owner or target_id,
    }
    if owner:
        event["concentration_owner"] = owner
    event["ends_on"] = list(ends_on)
    return event


def _tick_on_goblin(engine, instance, *, dealer: str = "player:gm") -> None:
    """A persistent acid tick, exactly the shape `acid_arrow` stamps."""

    _inject(engine, instance, [{
        "type": "condition.applied", "target_id": "enemy:goblin-1",
        "condition": "acid_arrow_acid", "source_actor_id": dealer,
        "source_spell_ref": "spell:acid_arrow",
        "duration": "target_turn_end",
        "ticks": [{
            "at": "holder_turn_end", "damage": "2d4", "damage_type": "acid",
            "upcast_damage": "1d4", "slot_level": 2, "spell_level": 2,
            "source_actor_id": dealer,
        }],
    }])


def _hold_concentration(instance, uid: str, spell_ref: str) -> None:
    canonical(instance.get_character_sheet(uid))["spellcasting"]["class"][
        "concentration"
    ] = {"spell_ref": spell_ref}


def test_the_settled_tick_ends_the_dealers_damage_dealt_condition() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")
    _hold_concentration(instance, "gm", "spell:invisibility")
    # 只声明被测的那一个码：装运数据里 invisibility 三个码一起写，那样的话
    # `attack_roll` 也能把这条用例变绿，测不出 `damage_dealt` 到底有没有落点。
    # 只声明另外两个码的形状（藏匿用的 `invisible`）交给第三条用例。
    _inject(engine, instance, [
        _invisible(instance, "player:gm", ends_on=["damage_dealt"], owner="player:gm"),
    ])
    _tick_on_goblin(engine, instance)

    own_turn = _end_turn(engine, instance, "player:gm")
    assert not _of_type(own_turn, "dnd2024.concentration.ended"), (
        "自己的回合结束不产出伤害，也就没有 damage_dealt"
    )
    assert "invisible" in _conditions(engine, instance, "player:gm")

    events = _end_turn(engine, instance, "enemy:goblin-1")

    # 伤害是这一笔结算里唯一的事实，触发排在它后面。
    types = [event["type"] for event in events]
    assert types.index("resource.changed") < types.index("dnd2024.concentration.ended")
    ended = _of_type(events, "dnd2024.concentration.ended")
    assert len(ended) == 1
    assert list(ended[0]) == ["type", "actor_id", "reason"]
    assert ended[0]["actor_id"] == "player:gm"
    assert ended[0]["reason"] == "spell_ended_early"
    # 专注断裂会连带清掉它施加的状态：付款人不再隐形，也不再"正在专注"。
    assert "invisible" not in _conditions(engine, instance, "player:gm")
    assert canonical(instance.get_character_sheet("gm"))["spellcasting"]["class"][
        "concentration"
    ] is None


def test_the_trigger_belongs_to_the_dealer_not_to_the_damaged_creature() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")
    # 受伤者自己也带着同一条状态：这笔伤害不是他打的，不该结束它。
    _inject(engine, instance, [_invisible(instance, "enemy:goblin-1", ends_on=["damage_dealt"])])
    _tick_on_goblin(engine, instance)

    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, "enemy:goblin-1")

    assert _of_type(events, "resource.changed", damage_type="acid")
    assert not _of_type(events, "dnd2024.concentration.ended")
    assert not _of_type(events, "condition.removed", condition="invisible")
    assert "invisible" in _conditions(engine, instance)


def test_a_state_that_does_not_declare_the_code_is_left_alone() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")
    # 藏匿用的 invisible 只声明"攻击 / 施法即暴露"。
    _inject(engine, instance, [_invisible(instance, "player:gm", ends_on=["attack_roll", "spell_cast"])])
    _tick_on_goblin(engine, instance)

    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, "enemy:goblin-1")

    assert _of_type(events, "resource.changed", damage_type="acid")
    assert not _of_type(events, "dnd2024.concentration.ended")
    assert "invisible" in _conditions(engine, instance, "player:gm")


def test_a_tick_that_deals_no_damage_is_not_a_damage_dealt() -> None:
    _, engine, instance = _combat(focus="spell:acid_arrow")
    _hold_concentration(instance, "gm", "spell:invisibility")
    _inject(engine, instance, [_invisible(instance, "player:gm", ends_on=INVISIBLE_ENDS, owner="player:gm")])
    _tick_on_goblin(engine, instance)
    # 免疫把这一笔压到 0：没有伤害，就没有"打了伤害"这件事。
    ruleset_runtime.state(instance)["combat"]["enemies"]["goblin-1"][
        "immune_damage_types"
    ] = ["acid"]

    _end_turn(engine, instance, "player:gm")
    events = _end_turn(engine, instance, "enemy:goblin-1")

    assert not _of_type(events, "resource.changed", damage_type="acid")
    assert not _of_type(events, "dnd2024.concentration.ended")
    assert "invisible" in _conditions(engine, instance, "player:gm")
