"""S0-GEO4 §8: the placements a server-owned AI may choose.

Four things are pinned here, all of them about *not* giving the AI a canvas:

* the candidate set is small and explainable -- enemy footprint centres, plus
  midpoints between two enemies -- not a search over the board;
* membership comes from ``spatial.area_intersects_position``, the same function
  the cast uses, so a candidate's label and the settlement can never disagree;
* a placement that touches an ally is never chosen, including the self-centred
  fireball that §8.1 measured;
* theater and self-origin shapes produce nothing, because they have no point to
  choose.
"""

from __future__ import annotations

from typing import Any

from src.rulesets.dnd2024.combat import apex, spatial, targeting

FIREBALL = {"shape": "sphere", "size_ft": 20, "origin_mode": "center"}


def _combat(**positions: dict[str, Any]) -> dict[str, Any]:
    return {
        "position_mode": "grid",
        "board": {"cell_size": 5, "width": 12, "height": 12},
        "spatial_position": positions,
    }


def _at(x: int, y: int, width: int = 1, height: int = 1) -> dict[str, Any]:
    return {"x": x, "y": y, "footprint": {"w": width, "h": height}}


def test_candidates_are_centres_of_hostile_footprints() -> None:
    combat = _combat(**{"enemy:a": _at(3, 3), "player:hero": _at(11, 11)})

    candidates = targeting.area_candidates(
        combat, FIREBALL, hostiles=["enemy:a"], allies=["player:hero"],
        caster_id="player:hero",
    )

    assert [candidate.origin for candidate in candidates] == [{"x": 3.5, "y": 3.5}]
    assert candidates[0].hostiles == ("enemy:a",)
    assert candidates[0].allies == ()
    assert candidates[0].safe is True


def test_a_midpoint_reaches_two_enemies_neither_centre_covers() -> None:
    """30 ft apart with a 20 ft radius: only the midpoint hits both.

    Centring on either one leaves the other 30 ft away, which is outside the
    sphere; the midpoint is 15 ft from each.  This is the case the second
    candidate family exists for.
    """

    combat = _combat(**{
        "enemy:a": _at(3, 3), "enemy:b": _at(9, 3), "player:hero": _at(1, 1),
    })

    candidates = targeting.area_candidates(
        combat, FIREBALL, hostiles=["enemy:a", "enemy:b"], allies=["player:hero"],
        caster_id="player:hero",
    )
    chosen = targeting.choose_area_candidate(candidates)

    assert chosen is not None
    assert chosen.origin == {"x": 6.5, "y": 3.5}
    assert set(chosen.hostiles) == {"enemy:a", "enemy:b"}


def test_a_placement_that_touches_an_ally_is_never_chosen() -> None:
    """The ally does not have to be the target: being inside is enough.

    ``min_hostiles=1`` isolates the safety rule -- the candidate does hit one
    enemy, so the only reason to reject it is the ally standing next to it.
    """

    combat = _combat(**{
        "enemy:a": _at(3, 3), "player:hero": _at(4, 3), "player:sidekick": _at(11, 11),
    })

    candidates = targeting.area_candidates(
        combat, FIREBALL, hostiles=["enemy:a"],
        allies=["player:hero", "player:sidekick"], caster_id="player:sidekick",
    )

    assert candidates[0].hostiles == ("enemy:a",)
    assert candidates[0].allies == ("player:hero",)
    assert candidates[0].safe is False
    assert targeting.choose_area_candidate(candidates, min_hostiles=1) is None


def test_a_single_enemy_is_not_worth_a_slot() -> None:
    combat = _combat(**{"enemy:a": _at(3, 3), "player:hero": _at(1, 1)})

    candidates = targeting.area_candidates(
        combat, FIREBALL, hostiles=["enemy:a"], allies=["player:hero"],
        caster_id="player:hero",
    )

    assert targeting.choose_area_candidate(candidates) is None


def test_theater_and_self_origins_produce_no_candidates() -> None:
    combat = _combat(**{"enemy:a": _at(3, 3), "player:hero": _at(1, 1)})

    def candidates(area: dict[str, Any], mode: str = "grid"):
        return targeting.area_candidates(
            {**combat, "position_mode": mode}, area,
            hostiles=["enemy:a"], allies=["player:hero"], caster_id="player:hero",
        )

    assert candidates(FIREBALL, "theater") == []
    # `origin_mode: self` 的球：源点在施法者身上又不需要朝向，既没有点也没有角。
    assert candidates({**FIREBALL, "origin_mode": "self"}) == []


def test_a_cone_offers_an_apex_and_an_angle() -> None:
    """锥挑的是「顶点 × 方向」：顶点在 footprint 的边中点或角上。

    8 个顶点 × 8 个罗盘方向 = 64 个配对，只有「张不开到自己格子里」的 32 个
    进表。顶点不再共享格心，所以同一角度的候选可以命中不同的人。
    """

    combat = _combat(**{"enemy:a": _at(3, 3), "player:hero": _at(1, 1)})
    cone = targeting.area_candidates(
        combat, {**FIREBALL, "shape": "cone", "size_ft": 15},
        hostiles=["enemy:a"], allies=["player:hero"], caster_id="player:hero",
    )

    assert len(cone) == 32
    assert {candidate.direction_deg for candidate in cone} == {
        0.0, 45.0, 90.0, 135.0, 180.0, 225.0, 270.0, 315.0,
    }
    # 顶点是施法者 footprint 的边中点或角，格心 (1.5, 1.5) 不再是候选。
    legal = set(apex.footprint_apexes(_at(1, 1)))
    apexes = {(candidate.origin["x"], candidate.origin["y"]) for candidate in cone}
    assert apexes <= legal
    assert (1.5, 1.5) not in apexes
    # 朝哥布林的方向至少有一个顶点够到它，背对的那个谁都不够到。
    assert any(c.hostiles == ("enemy:a",) for c in cone if c.direction_deg == 45.0)
    assert all(c.hostiles == () for c in cone if c.direction_deg == 225.0)


def test_a_mixed_size_midpoint_lands_on_a_grid_corner_not_a_third() -> None:
    """A 2x2 centre at 4 and a 1x1 centre at 9.5 average to 6.75.

    6.75 is neither a footprint centre nor a grid corner, so the midpoint
    snaps to (7, 4) -- a corner.  Both enemies stay inside the 20 ft sphere from
    there, which is what makes the snapped point worth using at all.
    """

    combat = _combat(**{
        "enemy:ogre": _at(3, 3, 2, 2), "enemy:goblin": _at(9, 3),
        "player:hero": _at(1, 1),
    })

    candidates = targeting.area_candidates(
        combat, FIREBALL, hostiles=["enemy:ogre", "enemy:goblin"],
        allies=["player:hero"], caster_id="player:hero",
    )
    chosen = targeting.choose_area_candidate(candidates)

    assert chosen is not None
    assert chosen.origin == {"x": 7.0, "y": 4.0}
    assert set(chosen.hostiles) == {"enemy:ogre", "enemy:goblin"}


def test_a_dead_body_is_on_neither_side_but_a_downed_ally_still_counts() -> None:
    """``dead`` is the condition that removes a body, not ``hp == 0``.

    A companion at 0 HP is in death saves: a template that reaches it is another
    failed save, so counting it as an ally is the *safe* reading, not a bug.
    Only a body carrying the ``dead`` condition can no longer be hurt.
    """

    hostiles, allies = targeting.area_sides([
        {"actor_id": "enemy:a", "side": "enemy", "hp": 7},
        {"actor_id": "enemy:corpse", "side": "enemy", "hp": 0, "is_dead": True},
        {"actor_id": "companion:downed", "side": "party", "hp": 0},
        {"actor_id": "player:hero", "side": "party", "hp": 12},
    ], "party", "player:hero")

    assert hostiles == ["enemy:a"]
    # 倒地但没死：还在死亡豁免里，圈够到他就是一次失败——仍然算友方。
    assert allies == ["companion:downed", "player:hero"]
    # 尸体已经打不着了：它既不是敌人也不是"要保护的友军"。
    assert "enemy:corpse" not in hostiles + allies


def test_the_same_board_always_yields_the_same_order() -> None:
    """The automation ladder must be reproducible (§8.2 sort key)."""

    combat = _combat(**{
        "enemy:a": _at(3, 3), "enemy:b": _at(3, 5), "enemy:c": _at(9, 3),
        "player:hero": _at(1, 1),
    })

    def origins():
        return [
            candidate.origin for candidate in targeting.area_candidates(
                combat, FIREBALL, hostiles=["enemy:a", "enemy:b", "enemy:c"],
                allies=["player:hero"], caster_id="player:hero",
            )
        ]

    assert origins() == origins()
