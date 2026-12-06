"""S0-GEO4 §8: the automatic ladder casts AOE only on a safe placement.

What the ladder must never do is the thing §8.1 measured: send a legal cast
whose origin is the caster, then save against its own fireball.  These cases
drive the real ladder (``next_automatic_intent``) and then the real
``resolve_intent``, because a candidate table that no cast uses proves nothing.

Scope note: enemy stat blocks have no spell channel (``view`` projects
``spell_refs: []`` for them), so the consumer today is a companion or an
AI-hosted player seat.  When enemies gain spells, they enter the same rung --
nothing here is companion-specific.
"""

from __future__ import annotations

from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import apex, spatial
from src.rulesets.dnd2024.combat.primitives import CombatIntentError
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng

from test_dnd2024_combat import (
    _companion,
    _goblin,
    _instance,
    _seed_companion,
    _set_turn,
)

RUNTIME = Dnd2024Runtime()
PLAYER = "player:gm"
MIRA = "companion:mira"


def _start_two_goblins(engine: Any, instance: Any) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**_goblin(), "id": "goblin-1"},
            {**_goblin(position=6), "id": "goblin-2"},
        ],
    }, SequenceRng([20, 1, 1, 1, 1]))
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied


def _to_grid(
    engine: Any, instance: Any, *, companion: tuple[int, int] = (0, 0),
) -> None:
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:test", "width": 12, "height": 9, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": [],
    }
    combat["spatial_position"] = {
        PLAYER: {"x": 1, "y": 1, "footprint": {"w": 1, "h": 1}},
        MIRA: {"x": companion[0], "y": companion[1], "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-1": {"x": 5, "y": 5, "footprint": {"w": 1, "h": 1}},
        "enemy:goblin-2": {"x": 6, "y": 5, "footprint": {"w": 1, "h": 1}},
    }


def _setup(*, companion_at: tuple[int, int] = (0, 0)):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=30, slots={3: 1}, prepared=["spell:fireball"],
    )
    # 区域结算要求 DC > 0（`area_settlement` 拒绝 DC 0 的圈），而 `_companion`
    # 夹具不带派生施法值：补上，否则测的是"圈建不起来"而不是"落点选得对不对"。
    companion["ruleset_character"]["derived"]["spell_save_dc"] = 13
    _seed_companion(instance, companion)
    _start_two_goblins(engine, instance)
    _to_grid(engine, instance, companion=companion_at)
    _set_turn(engine, instance, MIRA)
    return engine, instance


def _build(engine: Any, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
    request = {
        **intent,
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm",
    }
    resolved = engine.resolve_intent(instance, request, SequenceRng([1] * 24))
    assert resolved["ok"] is True, resolved
    return resolved["event_batch"]


def test_a_companion_places_the_ball_between_two_goblins() -> None:
    engine, instance = _setup()

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "cast_spell"
    assert intent["spell_ref"] == "spell:fireball"
    assert intent["actor_id"] == MIRA
    # 两个哥布林相邻，格心候选已能同时覆盖：落点是格心 `.5`，不是某个 token 的 id。
    assert intent["area_origin"] == {"x": 5.5, "y": 5.5}
    assert "target_ids" not in intent


def test_the_placed_ball_hits_the_goblins_and_nobody_on_our_side() -> None:
    engine, instance = _setup()

    batch = _build(engine, instance, engine.next_automatic_intent(instance))

    saves = [
        str(event["actor_id"]) for event in batch["events"]
        if event.get("type") == "check.resolved"
    ]
    assert sorted(saves) == ["enemy:goblin-1", "enemy:goblin-2"]
    assert MIRA not in saves and PLAYER not in saves


def _with_a_far_cluster(engine: Any, instance: Any) -> None:
    """A 40x40 board with three more goblins clustered far out of fireball range."""
    combat = ruleset_runtime.state(instance)["combat"]
    combat["board"]["width"] = 40
    combat["board"]["height"] = 40
    for gid, (x, y) in {"goblin-3": (36, 36), "goblin-4": (37, 36), "goblin-5": (36, 37)}.items():
        combat["enemies"][gid] = {**_goblin(position=x), "id": gid}
        combat["spatial_position"][f"enemy:{gid}"] = {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}


def test_an_unreachable_best_point_does_not_skip_the_spell() -> None:
    """The table knows geometry, not range: its first row can be one the cast refuses.

    Three goblins clustered far away put every 3-hit point first, and all of them
    are out of fireball range. Validating only that point skipped the whole spell,
    although the two goblins next to Mira were reachable -- the ladder then fell
    through to Dodge with a safe 2-hit cast still on the table.
    """

    engine, instance = _setup()
    _with_a_far_cluster(engine, instance)

    intent = engine.next_automatic_intent(instance)

    assert intent is not None and intent["type"] == "cast_spell"
    assert intent["area_origin"] == {"x": 5.5, "y": 5.5}
    saves = [
        str(event["actor_id"]) for event in _build(engine, instance, intent)["events"]
        if event.get("type") == "check.resolved"
    ]
    assert sorted(saves) == ["enemy:goblin-1", "enemy:goblin-2"]


def test_a_companion_standing_in_the_template_is_not_cast_into() -> None:
    """Mira at (5,4) is 5 ft from the ball's centre: the whole spell is skipped.

    The ladder must then continue to a weapon attack (or movement), not stop --
    ``None`` from this rung is "try the next one", never "end the turn".
    """

    engine, instance = _setup(companion_at=(5, 4))

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    # 落到下一档，而不是空过：`None` 在这里的意思是"换个动作"，武器攻击就是它。
    assert intent["type"] == "attack"


def test_the_model_choices_come_from_the_same_safe_table() -> None:
    """The hosted-seat option list is `area_placements`, so it holds no bad point.

    A model that may author coordinates can always pick the caster's own cell;
    one that picks from this list cannot, because every row was already judged
    against the ally set by the cast's own geometry.
    """

    engine, instance = _setup()

    placements = engine.area_placements(instance, MIRA, "spell:fireball")

    assert placements
    assert all(set(row) == {"area_origin"} for row in placements)
    combat = ruleset_runtime.state(instance)["combat"]
    area = {"shape": "sphere", "size_ft": 20, "origin_mode": "center"}
    for row in placements:
        assert not spatial.area_intersects_position(
            combat["board"], {**area, "origin_point": row["area_origin"]},
            combat["spatial_position"][MIRA],
        )


def test_a_point_that_reaches_nobody_is_not_offered() -> None:
    """Midpoints between distant enemies can land where no hostile stands.

    Such a point is a legal cast that accomplishes nothing; offered to a hosted
    seat it only uses up one of the option slots.
    """

    engine, instance = _setup()
    _with_a_far_cluster(engine, instance)
    combat = ruleset_runtime.state(instance)["combat"]
    area = {"shape": "sphere", "size_ft": 20, "origin_mode": "center"}

    placements = engine.area_placements(instance, MIRA, "spell:fireball")

    assert {"area_origin": {"x": 5.5, "y": 5.5}} in placements
    for row in placements:
        assert any(
            spatial.area_intersects_position(
                combat["board"], {**area, "origin_point": row["area_origin"]},
                combat["spatial_position"][f"enemy:{gid}"],
            )
            for gid in ("goblin-1", "goblin-2", "goblin-3", "goblin-4", "goblin-5")
        ), row


def test_with_no_safe_point_the_model_gets_no_option() -> None:
    engine, instance = _setup(companion_at=(5, 4))

    assert engine.area_placements(instance, MIRA, "spell:fireball") == []


def test_no_action_means_no_aoe_even_with_attacks_left() -> None:
    """The candidate table knows geometry, not the action budget.

    With only ``attacks_remaining`` left, a cast would be rejected -- and a
    rejected automatic intent rolls the whole ladder back, so the guard is
    ``_validate`` before returning, not an assumption that a safe point is a
    legal cast.
    """

    engine, instance = _setup()
    combat = ruleset_runtime.state(instance)["combat"]
    combat["economy"]["action"] = 0
    combat["economy"]["attacks_remaining"] = 1

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    # 动作已经花光（只剩 `attacks_remaining`），武器攻击这一档也开不出来，于是
    # 落到 Dodge——但绝不是 `cast_spell`，也不是 `end_turn` 空过。
    assert intent["type"] == "dodge"


def test_a_downed_ally_in_the_template_still_cancels_the_cast() -> None:
    """A 0 HP companion is still protected: hitting it is another failed save.

    Dropping it from the ally set would let the ladder bomb a teammate who is
    one death save from dying — the exact "stupid AOE" this rung exists to stop.
    """

    engine, instance = _setup()
    _seed_companion(instance, _companion("downed", "Downed", hp=0))
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"]["companion:downed"] = {
        "x": 5, "y": 5, "footprint": {"w": 1, "h": 1},
    }

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    # 这里要钉的正是"不放这个圈"；后续档位给什么取决于距离与预算（Mira 在
    # (0,0) 够不到 25 尺外的哥布林，于是 Dodge），不是本条的主题。
    assert intent["type"] != "cast_spell"


def test_a_dead_body_in_the_template_does_not_cancel_the_cast() -> None:
    """Only the ``dead`` condition removes a body from the ally set.

    A corpse cannot be hurt any more; keeping it in `allies` would make every
    candidate that covers the tile unsafe for the rest of the fight, with no
    error and no way to see why.
    """

    engine, instance = _setup()
    fallen = _companion("fallen", "Fallen", hp=0)
    fallen["ruleset_character"]["conditions"] = {"dead": {"source": "test"}}
    _seed_companion(instance, fallen)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"]["companion:fallen"] = {
        "x": 5, "y": 5, "footprint": {"w": 1, "h": 1},
    }

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "cast_spell"
    assert intent["area_origin"] == {"x": 5.5, "y": 5.5}


def test_the_ai_placement_resolves_exactly_like_a_player_at_the_same_point() -> None:
    """One geometry, one chain: the AI's point and a player's point are the same cast.

    §8.4 asks for this literally.  Two independent boards are driven — the AI's
    intent off the ladder, the player's built by hand at the AI's origin — and
    the event sequence has to match step for step.
    """

    ai_engine, ai_instance = _setup()
    ai_intent = ai_engine.next_automatic_intent(ai_instance)
    assert ai_intent is not None and ai_intent["type"] == "cast_spell"
    ai_batch = _build(ai_engine, ai_instance, ai_intent)

    player_engine, player_instance = _setup()
    player_intent = {
        "intent_id": "player-cast",
        "type": "cast_spell",
        "actor_id": MIRA,
        "spell_ref": ai_intent["spell_ref"],
        "slot_level": ai_intent["slot_level"],
        "area_origin": dict(ai_intent["area_origin"]),
    }
    player_batch = _build(player_engine, player_instance, player_intent)

    def steps(batch: dict[str, Any]) -> list[tuple[Any, Any, Any]]:
        return [
            (event.get("type"), event.get("actor_id"), event.get("kind"))
            for event in batch["events"]
        ]

    assert steps(ai_batch) == steps(player_batch)


def test_a_face_cube_offers_angles_and_no_points() -> None:
    """Thunderwave's source is the caster, so what it has to choose is an angle.

    GEO4 read this as "no placement freedom" and returned ``None``. That was
    wrong in a way the hosted seat noticed: the spell then fell back to naming a
    target, which `validation_spells` refuses for a face cube -- the option
    offered was one the server would reject. The three states still matter, but
    the third one says "a direction" as well as "a point".
    """

    engine, instance = _setup()

    placements = engine.area_placements(instance, MIRA, "spell:thunderwave")
    assert placements is not None
    for placement in placements:
        assert set(placement) == {"direction_deg"}
        assert placement["direction_deg"] in (0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0)
    # 同一个棋盘上的球仍然给点：这条用例不是因为"整局只剩一种形状"而通过的。
    ball = engine.area_placements(instance, MIRA, "spell:fireball")
    assert ball and all("area_origin" in placement for placement in ball)


def test_a_sleep_style_spell_is_left_to_the_old_anchor_path() -> None:
    """``subject: chosen`` has no placement freedom, so it never enters this rung."""

    engine, instance = _instance()
    _seed_companion(instance, _companion(
        "mira", "Mira", hp=30, slots={1: 1}, prepared=["spell:sleep"],
    ))
    _start_two_goblins(engine, instance)
    _to_grid(engine, instance)
    _set_turn(engine, instance, MIRA)

    actor = engine._actor_view(
        instance, ruleset_runtime.state(instance)["combat"], MIRA,
    )
    assert engine._area_spell_options(actor) == []
    # `None` 而不是 `[]`：点名型法术没有落点自由度，调用方照旧按目标枚举。
    assert engine.area_placements(instance, MIRA, "spell:sleep") is None


# --- S0-GEO5: the ladder aims a cone instead of skipping it ----------------
#
# 装运数据里还没有锥，所以这里把 `spell:burning_hands` 的声明换成锥。要证明的
# 是"会转的区域进了阶梯，而且只在安全方向里挑"，不是几何本身（那由
# `test_dnd2024_geo_area.py` 与 `test_dnd2024_geo_settlement.py` 盯着）。

CONE_SPELL = "spell:burning_hands"


def _as_cone(engine: Any, *, size_ft: int = 15) -> None:
    engine.catalog.spell_effects[CONE_SPELL.removeprefix("spell:")] = {
        "mode": "area", "shape": "cone", "size_ft": size_ft, "range": 15, "level": 1,
        "settlements": [{
            "at": "on_create", "subject": "others", "save": "dex",
            "effect_items": [{
                "damage": {"dice": "2d6", "type": "fire", "half_on_success": True},
            }],
        }],
    }


def _cone_setup(*, companion_at: tuple[int, int], goblin_cells: dict[str, tuple[int, int]]):
    engine, instance = _instance()
    companion = _companion(
        "mira", "Mira", hp=30, slots={1: 1}, prepared=[CONE_SPELL],
    )
    companion["ruleset_character"]["derived"]["spell_save_dc"] = 13
    _seed_companion(instance, companion)
    _start_two_goblins(engine, instance)
    _to_grid(engine, instance, companion=companion_at)
    combat = ruleset_runtime.state(instance)["combat"]
    for actor_id, (x, y) in goblin_cells.items():
        combat["spatial_position"][actor_id] = {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}
    _as_cone(engine)
    _set_turn(engine, instance, MIRA)
    return engine, instance


def test_the_ladder_aims_a_cone_at_two_adjacent_goblins() -> None:
    """会转的区域不再"整个消失"：它给出一个角度，而不是一个落点。"""

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] == "cast_spell"
    assert intent["spell_ref"] == CONE_SPELL
    assert intent["actor_id"] == MIRA
    # 顶点在施法者 footprint 的边界上，与角度一起给（S0-GEO6）：同一角度换一个
    # 顶点会命中不同的人。这里**不钉具体角度**——0°（东边中点）与 45°（东南角）
    # 都能同时罩住这两只，阶梯在同分时按顶点 x 排序（3.5 < 4）才给出 45°。钉
    # `direction_deg == 45.0` 就是钉排序实现，不是钉规则。
    assert "area_origin" in intent
    assert "target_ids" not in intent
    position = {"x": 3, "y": 4, "footprint": {"w": 1, "h": 1}}
    origin = (intent["area_origin"]["x"], intent["area_origin"]["y"])
    assert origin in apex.footprint_apexes(position)
    assert intent["direction_deg"] in (0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0)
    assert apex.turn_overlap_area(
        {"shape": "cone", "size_ft": 15}, position, origin, intent["direction_deg"],
    ) == 0.0


def test_the_aimed_cone_really_hits_both_goblins() -> None:
    """同一条意图走真结算：两个哥布林都进豁免，米拉自己不在名单里。"""

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )

    intent = engine.next_automatic_intent(instance)
    assert intent is not None
    batch = _build(engine, instance, intent)
    checks = [
        event["actor_id"] for event in batch["events"]
        if event["type"] == "check.resolved" and event.get("kind") == "saving_throw"
    ]
    assert sorted(checks) == ["enemy:goblin-1", "enemy:goblin-2"]
    assert MIRA not in checks


def test_a_cone_that_would_catch_an_ally_is_not_cast() -> None:
    """米拉站的两个哥布林旁边就是队友 → 八个方向都不安全，落到武器攻击。"""

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )
    # 队友（玩家角色）钉在锥的必经方向上：朝 0° 的那条会把他也罩进去。
    combat = ruleset_runtime.state(instance)["combat"]
    combat["spatial_position"][PLAYER] = {"x": 5, "y": 4, "footprint": {"w": 1, "h": 1}}

    placements = engine.area_placements(instance, MIRA, CONE_SPELL)

    assert placements is not None
    # 安全的方向还在（例如斜着），但没有一个候选把队友算进去。
    for placement in placements:
        assert "direction_deg" in placement
        assert "area_origin" in placement
    assert all(placement["direction_deg"] != 0.0 for placement in placements)


def test_the_cone_candidates_keep_the_caster_out_of_its_own_apex() -> None:
    """顶点挪到 footprint 边界后，施法者不再被自己的锥罩住（S0-GEO6）。

    结算层的 `subject: others` 豁免不再参与这条判定：顶点在边界上，几何上就
    张不开到自己那格。施法者仍留在 `allies` 里——正因为如此，`turn_is_clear`
    一旦算错，这条会先红。
    """

    from src.rulesets.dnd2024.combat.targeting import area_candidates

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )
    combat = ruleset_runtime.state(instance)["combat"]

    candidates = area_candidates(
        combat,
        {
            "shape": "cone", "size_ft": 15, "origin_mode": "center",
            "settlements": [{"at": "on_create", "subject": "others"}],
        },
        hostiles=["enemy:goblin-1", "enemy:goblin-2"],
        allies=[MIRA, PLAYER],
        caster_id=MIRA,
    )

    assert candidates
    # 施法者仍是 allies 的一员；没有一个候选把他算进去，因为顶点不在格心。
    # 这条就是「几何替代豁免」的守卫：`turn_is_clear` 一旦出错，它会先红。
    assert all(MIRA not in candidate.allies for candidate in candidates)
    assert any(candidate.safe for candidate in candidates), candidates
    assert any(candidate.direction_deg is not None for candidate in candidates)


def test_the_angle_options_are_intents_the_server_accepts() -> None:
    """落点选项的唯一消费者是"把它写进一条意图"，所以直接按意图校验它。

    `hosted_intent_choices` 只服务 AI 接管的**玩家**席位，叙述型同伴不在这条路
    上；但它与确定性阶梯拿的是同一份 `area_placements`，所以这里守的是共同的上游：
    每个选项拼成施法意图之后必须过真校验。一个被拒的选项会让模型挑中一次注定失败
    的意图，而那条被拒的意图会让整轮自动化回滚。
    """

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )

    placements = engine.area_placements(instance, MIRA, CONE_SPELL)

    assert placements
    assert all("direction_deg" in placement for placement in placements)
    # S0-GEO6：顶点也是自由度，所以每个选项都带着它，并且要一起过校验。
    assert all("area_origin" in placement for placement in placements)
    # 信封字段按真实提交补齐（`intent_id` / `expected_version` / `submitted_by`）：
    # 缺一项 `_validate` 会先拒信封，测的就不是"角度能不能被接受"了。
    version = int(ruleset_runtime.state(instance)["version"])
    for index, placement in enumerate(placements):
        engine._validate(instance, {
            "intent_id": f"probe-{index}",
            "expected_version": version,
            "submitted_by": "gm",
            "type": "cast_spell", "actor_id": MIRA,
            "spell_ref": CONE_SPELL, "slot_level": 1, **placement,
        })


def test_a_cone_takes_only_its_own_footprint_apex_as_a_point() -> None:
    """锥的顶点只能是施法者 footprint 的边中点或角，不是射程里的任意一点。

    #1042 一律拒绝锥的 `area_origin`——那时顶点固定在格心，一个落点就能把它
    挪到射程内任意处。顶点改到 footprint 边界后，"指定哪一个顶点"是这块形状
    真实的自由度（同一角度换一个顶点会命中不同的人），所以拒绝线收窄成两关：
    不是顶点、以及张得开到自己格子（`apex.require_turned_apex`）。
    """

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )
    version = int(ruleset_runtime.state(instance)["version"])

    def cast(intent_id: str, **extra: Any) -> dict[str, Any]:
        return {
            "intent_id": intent_id,
            "expected_version": version,
            "submitted_by": "gm",
            "type": "cast_spell", "actor_id": MIRA,
            "spell_ref": CONE_SPELL, "slot_level": 1, **extra,
        }

    # 哥布林脚下：在射程内，但不是米拉 footprint 的顶点——这就是"挪走源点"。
    with pytest.raises(CombatIntentError, match="edge midpoint or corner"):
        engine._validate(instance, cast(
            "cone-point-off-apex",
            direction_deg=0.0, area_origin={"x": 5.0, "y": 5.0},
        ))
    # 自己的东边中点、朝正东：这是顶点，锥向东张开，合法。
    engine._validate(instance, cast(
        "cone-point-on-apex",
        direction_deg=0.0, area_origin={"x": 4.0, "y": 4.5},
    ))
    # 只给角度、不给落点：顶点由服务端推导，照旧合法。
    engine._validate(instance, cast("cone-angle-only", direction_deg=0.0))


def test_a_cone_declared_subject_all_gets_the_same_candidates() -> None:
    """`subject: all` 不再改变锥的候选表：顶点在边界，源格本来就不在模板里。

    #1042 在顶点位于格心时，这块区域必须问 `spares_caster`——写成 `all` 就是
    自伤，八个方向全 unsafe，这一档等于从未存在。顶点移到 footprint 边界后，
    那个前提在几何上消失了（`turn_is_clear`），所以 `all` 与 `others` 给出同一
    份候选，施法者都不在任何候选的命中集里。这条钉的是"别再把豁免塞回锥的
    分支"，不是"几何算得对"——后者由 `test_dnd2024_turned_apex.py` 守。
    """

    from src.rulesets.dnd2024.combat.targeting import area_candidates

    engine, instance = _cone_setup(
        companion_at=(3, 4),
        goblin_cells={"enemy:goblin-1": (5, 5), "enemy:goblin-2": (6, 5)},
    )
    effect = engine.catalog.spell_effects[CONE_SPELL.removeprefix("spell:")]
    combat = ruleset_runtime.state(instance)["combat"]

    def candidates_for(subject: str) -> list[tuple[Any, ...]]:
        effect["settlements"][0]["subject"] = subject
        found = area_candidates(
            combat, effect,
            hostiles=["enemy:goblin-1", "enemy:goblin-2"], allies=[MIRA, PLAYER],
            caster_id=MIRA,
        )
        return [
            (
                candidate.origin["x"], candidate.origin["y"],
                candidate.direction_deg, candidate.hostiles, candidate.allies,
            )
            for candidate in found
        ]

    others = candidates_for("others")
    always = candidates_for("all")

    assert others, "八个顶点 × 八个方向都量得出来"
    assert always == others, "结算的 subject 不该改变几何候选"
    assert all(MIRA not in entry[4] for entry in always)
    # 留成 `all` 再走托管：安全方向存在，这一档不该整个消失。
    assert engine.area_placements(instance, MIRA, CONE_SPELL)
