"""The projection is a promise: what it lists, the client may submit.

Every defect this file pins came from the two halves drifting apart.  A resolve
branch was deleted while ``available_intents`` kept advertising the old intent,
so the panel's Wild Shape button produced an uncaught ``unsupported intent``.
A capability declared a payload kind that nothing enforced, so ``slot_level: 0``
and ``uses: -3`` reached the resolver and only died in the reducer.

The invariant is therefore not "the four features work" -- it is "the set of
actions the server offers and the set of intents the server accepts are the
same set".  Each test below closes one direction of that loop.
"""

from __future__ import annotations

from src.engine.modules import ruleset_runtime

from test_dnd2024_land_active import (
    _land_druid,
    _grant_wild_shape_uses,
    _resolve,
    _state,
)

#: 迁移后不再存在的意图类型。它们曾出现在投影里，是这次回归的入口。
RETIRED_INTENTS = frozenset({
    "form.assume", "form.revert", "nature_sanctuary",
    "wild_resurgence", "nature_magician",
})


def _offered_capabilities(engine, instance) -> list[dict]:
    state = ruleset_runtime.state(instance)
    state["combat"]["economy"].update({"action": 1, "bonus_action": 1})
    return [
        action for action in engine.available_intents(instance, "gm")
        if action.get("type") == "class_capability"
    ]


def _intent_for(action: dict, origin: int) -> dict:
    """Fill in the payload the way a client reading the projection would."""

    body: dict = {
        "type": "class_capability",
        "capability_id": str(action["capability_id"]),
    }
    payload = action.get("payload") or {}
    kind = str(payload.get("kind") or "")
    options = list(payload.get("options") or [])
    if kind == "form":
        body["form_ref"] = str(options[0]["ref"])
    elif kind == "slot_level":
        body["slot_level"] = int(options[0])
    elif kind == "uses":
        body["uses"] = int(options[0])
    if str(action.get("target_kind") or "") == "position":
        body["origin"] = int(origin)
    if action.get("requires_target"):
        body["target_id"] = str((action.get("targets") or [{}])[0].get("actor_id") or "")
    return body


def test_every_offered_capability_can_be_submitted_as_offered() -> None:
    """回填投影里给出的候选值，提交必须通过校验。

    这条用例不需要知道任何德鲁伊规则：它只要求"服务端摆出来的按钮，按下去
    不会被自己的校验拒绝"。
    """

    engine, instance = _land_druid(14)
    _grant_wild_shape_uses(instance)
    offered = _offered_capabilities(engine, instance)
    assert offered, "level 14 circle-of-the-land druid must offer something"

    origin = int(_state(instance)["combat"].get("positions", {}).get("player:gm", 0) or 0)
    for ordinal, action in enumerate(offered):
        body = _intent_for(action, origin)
        result = engine.validate_intent(instance, {
            "intent_id": f"closure-{ordinal}",
            "expected_version": _state(instance)["version"],
            "submitted_by": "gm",
            "actor_id": "player:gm",
            **body,
        })
        assert result["ok"] is True, (action["capability_id"], result, body)


def test_the_projection_no_longer_advertises_retired_intents() -> None:
    engine, instance = _land_druid(14)
    _grant_wild_shape_uses(instance)
    state = ruleset_runtime.state(instance)
    state["combat"]["economy"].update({"action": 1, "bonus_action": 1})
    types = {str(action.get("type")) for action in engine.available_intents(instance, "gm")}
    assert types & RETIRED_INTENTS == set(), types


def test_a_retired_intent_is_refused_instead_of_raising() -> None:
    """校验层必须先拒：resolve 里那条 ``else`` 标着 "validation guards this"。"""

    engine, instance = _land_druid(14)
    _grant_wild_shape_uses(instance)
    result = _resolve(engine, instance, {
        "intent_id": "legacy-shape", "type": "form.assume", "form_ref": "wolf",
    })
    assert result["ok"] is False
    assert "not supported" in result["error"]


def _first_known_form(engine, instance) -> str:
    assume = next(
        action for action in _offered_capabilities(engine, instance)
        if action["capability_id"] == "wild_shape_assume"
    )
    return str(assume["payload"]["options"][0]["ref"])


def test_wild_shape_revert_is_offered_only_while_shaped() -> None:
    engine, instance = _land_druid(14)
    _grant_wild_shape_uses(instance)

    def has_revert() -> bool:
        return any(
            action["capability_id"] == "wild_shape_revert"
            for action in _offered_capabilities(engine, instance)
        )

    assert has_revert() is False
    shaped = _resolve(engine, instance, {
        "intent_id": "shape-offer", "type": "class_capability",
        "capability_id": "wild_shape_assume",
        "form_ref": _first_known_form(engine, instance),
    })
    assert shaped["ok"] is True, shaped.get("error")
    engine.apply_batch(instance, shaped["event_batch"])
    assert has_revert() is True


def test_natures_sanctuary_move_is_offered_only_with_a_zone_of_your_own() -> None:
    engine, instance = _land_druid(14)
    _grant_wild_shape_uses(instance)

    def has_move() -> bool:
        return any(
            action["capability_id"] == "natures_sanctuary_move"
            for action in _offered_capabilities(engine, instance)
        )

    assert has_move() is False
    created = _resolve(engine, instance, {
        "intent_id": "san-offer", "type": "class_capability",
        "capability_id": "natures_sanctuary", "origin": 0,
    })
    assert created["ok"] is True, created.get("error")
    engine.apply_batch(instance, created["event_batch"])
    assert has_move() is True


def test_the_form_payload_lists_what_the_actor_may_actually_take() -> None:
    """候选值来自服务端的形态目录，不是客户端自造。"""

    engine, instance = _land_druid(14)
    _grant_wild_shape_uses(instance)
    assume = next(
        action for action in _offered_capabilities(engine, instance)
        if action["capability_id"] == "wild_shape_assume"
    )
    payload = assume["payload"]
    assert payload["kind"] == "form"
    options = list(payload["options"])
    assert options, payload
    for row in options:
        assert str(row["ref"])
        assert "cr" in row and "name" in row
