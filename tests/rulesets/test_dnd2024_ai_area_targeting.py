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


def test_a_companion_standing_in_the_template_is_not_cast_into() -> None:
    """Mira at (5,4) is 5 ft from the ball's centre: the whole spell is skipped.

    The ladder must then continue to a weapon attack (or movement), not stop --
    ``None`` from this rung is "try the next one", never "end the turn".
    """

    engine, instance = _setup(companion_at=(5, 4))

    intent = engine.next_automatic_intent(instance)

    assert intent is not None
    assert intent["type"] != "cast_spell"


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
    assert intent["type"] != "cast_spell"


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
