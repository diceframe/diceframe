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

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat import spatial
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


def test_a_face_cube_reports_no_placement_freedom() -> None:
    """Thunderwave's source is the caster, so it has no point to choose (§8.2).

    ``None`` — not ``[]`` — is what says "this spell does not use placements".
    ``[]`` means "it does, but nothing is safe right now", and a consumer that
    reads the three states to decide between "采点" and "点名" would then treat
    the cube as a spell with unusable placements instead of one that never had
    any.

    今天这条法术本来就上不了托管清单：贴面立方带 `target_ids` 会被校验拒
    （`validation_spells`），而它真正缺的是"朝哪边"（与锥/线同一个缺口）。这
    条用例钉的是三态语义与判据唯一，不是"修好了一个回归"。
    """

    engine, instance = _setup()

    assert engine.area_placements(instance, MIRA, "spell:thunderwave") is None
    # 同一个棋盘上的球仍然有落点：这条用例不是因为"整局没有落点"而通过的。
    assert engine.area_placements(instance, MIRA, "spell:fireball")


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
