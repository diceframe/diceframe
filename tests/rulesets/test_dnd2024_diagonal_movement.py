"""N1-B: what a diagonal step costs (``dnd2024.combat.movement.diagonal``).

Three values, one arithmetic:

* ``flat`` — every step is one cell, the 2024 rule and the default;
* ``alternating`` — the turn's 1st/3rd/5th diagonal 5 ft, 2nd/4th 10 ft;
* ``steep`` — every diagonal 10 ft, whatever order it falls in.

The parity is the *turn's*, which is why it is stored in ``economy`` rather than
computed per intent: one turn's movement may arrive as two intents, and 1 + 1
diagonal must still cost 5 + 10.  Every test that reads a price therefore goes
through the real intent surface — ``engine.resolve_intent`` / ``apply_batch`` —
because "the gate quoted 15 but the event charged 10" is exactly the failure
this slice must not ship.

The grid harness is the one ``test_dnd2024_difficult_terrain.py`` built (monk,
walk 30, 20×20 board): the two features meet on the same path, and a second
harness would let them drift apart.
"""

from __future__ import annotations

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import spatial
from src.rulesets.dnd2024.combat import terrain as terrain_rules
from src.rulesets.dnd2024.combat.pending_movement import _move_event
from src.rulesets.dnd2024.options import degraded_options, option_value

from dnd2024_monk_common import SequenceRng, monk_draft

from test_dnd2024_combat import _set_turn
from test_dnd2024_difficult_terrain import (
    GOBLIN,
    PLAYER,
    RUNTIME,
    _charged,
    _combat,
    _combat_state,
    _grease,
    _walk,
    _walk_ok,
)
from test_dnd2024_rules_options import (
    _instance as _option_instance,
    _refused,
    _set as _set_through_intent,
    _stored,
)

DIAGONAL = "dnd2024.combat.movement.diagonal"
SPEED = 30


@pytest.fixture(scope="module")
def sheet() -> dict:
    return RUNTIME.finalize_character(None, monk_draft(RUNTIME))


def _set_diagonal(instance, value: str) -> None:
    """Write the option slot directly: the rule is a table setting, not an intent.

    The write path has its own suite (``test_dnd2024_rules_options.py``, and D14
    below).  Routing every price test through it would make a broken intent
    surface look like a broken rule.
    """

    state = ruleset_runtime.state(instance)
    options = state.setdefault(
        "options", {"schema_version": 1, "revision": 0, "values": {}},
    )
    options.setdefault("values", {})[DIAGONAL] = value


def _inject(engine, instance, events: list[dict]) -> None:
    """Land events through the real reducer without inventing an intent type."""

    from src.rulesets.events import stable_batch_id

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    intent = {
        "intent_id": f"inject-{version}", "type": "combat.message",
        "expected_version": version,
    }
    batch = {
        "batch_id": stable_batch_id(intent, version),
        "intent_id": intent["intent_id"], "intent_type": "combat.message",
        "expected_version": version, "result_version": version + 1,
        "events": list(events), "source_ref": "srd-5.2.1:p1",
    }
    assert engine.apply_batch(instance, batch)["applied"] is True


# --- the default must not move ---------------------------------------------


def test_flat_is_still_the_2024_baseline(sheet) -> None:
    """默认 flat：三格斜向仍是 15 尺，与改动前逐字节一致。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (6, 6))

    assert _charged(batch) == 15
    # 计数器照样记账：它是"这回合走了几格斜向"的事实，与价格无关。
    assert _combat_state(instance)["economy"]["diagonal_steps"] == 3


@pytest.mark.parametrize("steps,expected", [(1, 5), (2, 15), (3, 20), (4, 30)])
def test_alternating_prices_the_turns_diagonals(sheet, steps, expected) -> None:
    """5-10-5-10：一段移动里的斜格按本回合第几格计价。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    batch = _walk_ok(engine, instance, PLAYER, (3 + steps, 3 + steps))

    assert _charged(batch) == expected
    assert _combat_state(instance)["economy"]["movement"] == SPEED - expected


def test_alternating_carries_the_count_across_intents(sheet) -> None:
    """一次移动拆成两个 intent 仍是 5 + 10：奇偶记在回合上，不在移动上。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    first = _walk_ok(engine, instance, PLAYER, (4, 4))
    second = _walk_ok(engine, instance, PLAYER, (5, 5))

    assert (_charged(first), _charged(second)) == (5, 10)
    assert _combat_state(instance)["economy"]["diagonal_steps"] == 2


def test_a_new_turn_starts_the_count_over(sheet) -> None:
    """换回合：计数器随 economy 整份替换，第一格斜向又回到 5 尺。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)
    _walk_ok(engine, instance, PLAYER, (4, 4))

    _set_turn(engine, instance, PLAYER)
    assert not _combat_state(instance)["economy"].get("diagonal_steps")
    second = _walk_ok(engine, instance, PLAYER, (5, 5))

    assert _charged(second) == 5


def test_orthogonal_steps_do_not_advance_the_count(sheet) -> None:
    """只有斜向推进奇偶：走 2 格正交之后，第一格斜向仍是 5 尺。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    straight = _walk_ok(engine, instance, PLAYER, (5, 3))
    diagonal = _walk_ok(engine, instance, PLAYER, (6, 4))

    assert (_charged(straight), _charged(diagonal)) == (10, 5)
    assert _combat_state(instance)["economy"]["diagonal_steps"] == 1


def test_steep_prices_every_diagonal_at_two_cells(sheet) -> None:
    """steep 与顺序无关：两格斜向 20，斜向落在第几步都一样。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "steep")
    _set_turn(engine, instance, PLAYER)
    two_diagonals = _walk_ok(engine, instance, PLAYER, (5, 5))

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "steep")
    _set_turn(engine, instance, PLAYER)
    _walk_ok(engine, instance, PLAYER, (5, 3))
    one_diagonal = _walk_ok(engine, instance, PLAYER, (6, 4))

    assert _charged(two_diagonals) == 20
    assert _charged(one_diagonal) == 10


# --- what is not a step ----------------------------------------------------


def test_a_forced_move_pays_the_ruler_and_keeps_the_count(sheet) -> None:
    """被推走不是"走"：按尺子记账，也不让下一格斜向变贵。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)
    _walk_ok(engine, instance, PLAYER, (4, 4))  # 第一格斜向：5 尺

    combat = _combat_state(instance)
    pushed = _move_event(
        combat, {"target_cell": {"x": 5, "y": 5}}, PLAYER, forced=True,
    )
    assert pushed["movement_cost"] == 5, "强制位移按几何距离，不收斜向加价"

    _inject(engine, instance, [pushed])

    economy = _combat_state(instance)["economy"]
    assert economy["diagonal_steps"] == 1, "被推走不推进奇偶"
    assert economy["movement"] == SPEED - 5 - 5


def test_a_stand_up_event_is_not_a_diagonal_step(sheet) -> None:
    """起身是一条 distance=0 的位移事件：不换格，也不推进奇偶。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    _inject(engine, instance, [{
        "type": "dnd2024.position.changed", "actor_id": PLAYER,
        "distance": 0, "movement_cost": 15, "forced": False, "reason": "stand_up",
    }])

    economy = _combat_state(instance)["economy"]
    assert not economy.get("diagonal_steps")
    assert economy["movement"] == SPEED - 15


# --- where the price meets the rest of the engine --------------------------


def test_mud_charges_the_steps_own_price(sheet) -> None:
    """斜向踩泥地是 10 + 10，不是 10 + 5：泥地翻倍的是这一步的价。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _grease(engine, instance)
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    first = _walk_ok(engine, instance, PLAYER, (4, 4))   # 第 1 格斜向：5 + 5 泥
    second = _walk_ok(engine, instance, PLAYER, (5, 5))  # 第 2 格斜向：10 + 10 泥

    assert (_charged(first), _charged(second)) == (10, 20)
    assert _combat_state(instance)["economy"]["movement"] == 0


def test_the_gate_refuses_the_move_the_price_says_is_too_dear(sheet) -> None:
    """五格斜向 = 35 尺 > 30：门禁与事件用同一个价，所以它会拒绝。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    resolved = _walk(engine, instance, PLAYER, (8, 8))

    assert resolved["ok"] is False, resolved
    assert "GRID_MOVE_EXCEEDS_SPEED" in resolved["error"]


def test_an_opportunity_window_quotes_the_diagonal_price(sheet) -> None:
    """拆成两半的移动：窗口报的价就是重放成交的价。"""

    engine, instance = _combat(
        sheet, player_cell=(1, 1), goblin_cell=(2, 1), bat_cell=(1, 15),
    )
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)

    resolved = _walk(engine, instance, PLAYER, (4, 4))  # 3 格斜向 = 20，离开触及
    decision = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.decision.pending"
    )
    assert decision["movement"]["movement_cost"] == 20
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True

    decline = engine.resolve_intent(instance, {
        "intent_id": "decline-oa", "type": "decision.resolve",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "decision_id": decision["decision_id"],
        "option": "decline",
    }, SequenceRng([1]))
    assert decline["ok"] is True, decline
    assert engine.apply_batch(instance, decline["event_batch"])["applied"] is True

    assert _charged(decline["event_batch"]) == 20
    economy = _combat_state(instance)["economy"]
    assert economy["movement"] == SPEED - 20
    assert economy["diagonal_steps"] == 3


def test_the_automatic_move_stops_before_an_unaffordable_diagonal(sheet) -> None:
    """AI 不能走进预算外：15 尺只买两格斜向，第三格要 20。"""

    engine, instance = _combat(sheet, player_cell=(3, 3), goblin_cell=(10, 10))
    combat = _combat_state(instance)

    priced = spatial.automatic_move_target(
        combat, GOBLIN, PLAYER, 15, diagonal_mode="alternating",
    )
    flat = spatial.automatic_move_target(combat, GOBLIN, PLAYER, 15)

    assert priced == {"x": 8, "y": 8}
    assert flat == {"x": 7, "y": 7}, "flat 下同样的预算买到第三格"


def test_the_automatic_ladder_pays_a_surcharged_step_to_close_a_short_gap(sheet) -> None:
    """钱袋是 movement，几何缺口是 goal：5 尺缺口也值得付 10 尺的斜向一步。

    缺口被当成钱袋时，``steep`` 下这一步付不起，阶梯落到 ``dodge`` 并停在那里
    —— 下一回合缺口还是 5，于是再也不接近。近战 10 尺外正是最常见的开局距离。
    """

    engine, instance = _combat(sheet, player_cell=(3, 3), goblin_cell=(5, 5))
    _set_diagonal(instance, "steep")
    _set_turn(engine, instance, GOBLIN)

    intent = engine.next_automatic_intent(instance)
    assert intent is not None
    assert intent["type"] == "move", intent
    assert intent["target_cell"] == {"x": 4, "y": 4}

    charged = _charged(_walk_ok(engine, instance, GOBLIN, (4, 4)))
    assert charged == 10

    economy = _combat_state(instance)["economy"]
    assert economy["movement"] == SPEED - 10
    assert economy["diagonal_steps"] == 1


def test_the_same_gap_costs_the_flat_price_under_the_default(sheet) -> None:
    """默认档不动：同一局、同一步，还是 5 尺。"""

    engine, instance = _combat(sheet, player_cell=(3, 3), goblin_cell=(5, 5))
    _set_turn(engine, instance, GOBLIN)

    intent = engine.next_automatic_intent(instance)
    assert intent is not None
    assert intent["type"] == "move", intent
    assert intent["target_cell"] == {"x": 4, "y": 4}

    assert _charged(_walk_ok(engine, instance, GOBLIN, (4, 4))) == 5


def test_the_move_action_tells_the_client_what_a_step_costs(sheet) -> None:
    """投影带上台规与已走斜格数：客户端据此画可达格，不自己数奇偶。

    这两行没有消费者以外的东西：删掉它，后端用例照样全绿，前端会静默按 5 尺
    画 ``steep`` 的格子——点得进去，服务器拒绝。视角用 GM（``gm``），因为
    ``available_intents`` 的第二个参数是**看的人**，当前行动者从状态里取。
    """

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    _set_turn(engine, instance, PLAYER)
    _walk_ok(engine, instance, PLAYER, (4, 4))

    move = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "move"
    )
    assert move["actor_id"] == PLAYER
    assert move["diagonal_mode"] == "alternating"
    assert move["diagonal_steps"] == 1
    assert move["movement_remaining"] == SPEED - 5

    flat_engine, flat_instance = _combat(sheet, player_cell=(3, 3))
    flat_move = next(
        action for action in flat_engine.available_intents(flat_instance, "gm")
        if action["type"] == "move"
    )
    assert flat_move["diagonal_mode"] == "flat"
    assert flat_move["diagonal_steps"] == 0


def test_an_off_board_target_is_never_priced(sheet, monkeypatch) -> None:
    """越界目标不做功：斜向价也要先过落板判定，不采样路径。"""

    engine, instance = _combat(sheet, player_cell=(3, 3))
    _set_diagonal(instance, "alternating")
    combat = _combat_state(instance)

    def _explode(*_args, **_kwargs):
        raise AssertionError("off-board targets must not sample a path")

    monkeypatch.setattr(terrain_rules, "grid_path_cells", _explode)

    assert terrain_rules.extra_ft(
        combat, PLAYER, {"x": 100_000_000, "y": 0}, instance,
    ) == 0


# --- the envelope ----------------------------------------------------------


def test_the_write_path_accepts_three_values_and_refuses_others() -> None:
    """fail closed：``double`` 不是这张表的值，写不进去。"""

    runtime, instance = _option_instance()
    refused = _refused(runtime, instance, option_key=DIAGONAL, value="double")
    assert "RULES_OPTION_UNSUPPORTED_VALUE" in refused

    _set_through_intent(runtime, instance, option_key=DIAGONAL, value="steep")
    assert _stored(instance) == {DIAGONAL: "steep"}
    assert option_value(instance, DIAGONAL) == "steep"


def test_an_unknown_value_degrades_to_flat_instead_of_raising() -> None:
    """读 fail soft：旧档或更高版本写的值降级为默认，并且看得见。"""

    _, instance = _option_instance()
    _set_diagonal(instance, "double")

    assert option_value(instance, DIAGONAL) == "flat"
    assert degraded_options(instance) == [DIAGONAL]
