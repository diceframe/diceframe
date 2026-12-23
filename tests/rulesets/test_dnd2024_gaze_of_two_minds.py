"""S0-F42：共视感官 Gaze of Two Minds。

按 SRD 5.2.1 字面实现三件事：**建立/维持连接**（施法者身上的
`gaze_of_two_minds` condition，meta 记 `linked_actor_id`）、**借感官**
（连接存在时施法的观察者 = 链接生物，不合并施法者自身感官）与**借位置
施法**（`cast_spell.origin_actor_id` 把射程、墙、区域锚点、转向顶点、传送
起点、攻击距离、推挤方向等位置事实换成链接生物的位置）。条件事实、法术
归属、动作经济、法术位与专注仍归施法者。

同一位面判定按用户裁决无视；武器攻击 / 物品激活 / 职业能力不借源点。
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024 import Dnd2024Runtime
from src.rulesets.dnd2024.combat.effect_items import ORDER_GAZE_OF_TWO_MINDS
from src.rulesets.dnd2024.features.resolver import Dnd2024ClassFeatureResolver
from src.rulesets.dnd2024.spells.selection import Dnd2024SpellSelection
from dnd2024_monk_common import (
    SequenceRng,
    advancement_choices,
    goblin,
    monk_draft,
    monk_instance,
)
import test_dnd2024_hunters_mark as hunters_mark
import test_dnd2024_invocation_core as invocation_core

RUNTIME = Dnd2024Runtime()
LOCALE = "en"
PLAYER = "player:gm"
ALLY = "player:ally"
ALLY2 = "player:ally2"
ENEMY = "enemy:goblin-1"
WARLOCK = "class:warlock"
POOL = "eldritch_invocations"
CHOICE_ID = "invocations"
GAZE = "feature:gaze_of_two_minds"
GAZE_CONDITION = "gaze_of_two_minds"
DURATION = "caster_next_turn_end"
KNOWN_CANTRIPS = ("spell:eldritch_blast", "spell:chill_touch", "spell:poison_spray")
#: 5 级魔契师要 6 个准备法术，夹具必须够用（含一个无效果的填充）。
PREPARED = (
    "spell:hex", "spell:charm_person", "spell:hellish_rebuke",
    "spell:bane", "spell:expeditious_retreat", "spell:detect_magic",
)
ABILITIES = {"str": 8, "dex": 14, "con": 13, "int": 10, "wis": 12, "cha": 15}
LEVEL_TWO_PICKS = [
    {"ref": "feature:agonizing_blast", "object_ref": "spell:eldritch_blast"},
    "feature:eldritch_mind",
    "feature:fiendish_vigor",
]
GAZE_PICKS = ["feature:gaze_of_two_minds", "feature:one_with_shadows"]
PUSH_PICKS = [
    {"ref": "feature:repelling_blast", "object_ref": "spell:eldritch_blast"},
    "feature:gaze_of_two_minds",
]
WILLING = "a willing creature is required"
TOUCH = "Gaze of Two Minds requires touching the creature (within 5 feet)"
#: 建立/维持事件的完整键序：ORDER + meta 的 `linked_actor_id` 尾巴。
APPLIED_KEYS = (
    "type", "target_id", "condition", "duration", "turns_remaining",
    "source_actor_id", "feature_id", "linked_actor_id",
)
_SHEETS: dict[str, dict[str, Any]] = {}
_CASTS = {"count": 0}


# ---------------------------------------------------------------------------
# 夹具：真实建卡/升级路径、真实战斗与回合推进
# ---------------------------------------------------------------------------


def _spell_choices(runtime: Dnd2024Runtime, level: int) -> dict[str, Any]:
    requirements = Dnd2024SpellSelection(runtime.load_bundle(LOCALE)).requirements(
        WARLOCK, level,
    )
    return {
        "cantrip_refs": list(KNOWN_CANTRIPS[: int(requirements["cantrip_count"])]),
        "prepared_spell_refs": list(
            PREPARED[: int(requirements["prepared_spell_count"])]
        ),
        "spellbook_refs": [],
    }


def _warlock_up_to(
    target_level: int, picks: list[Any] | None = None,
) -> tuple[Dnd2024Runtime, dict[str, Any]]:
    runtime = Dnd2024Runtime()
    draft = monk_draft(runtime)
    draft.update(
        class_ref=WARLOCK,
        class_skill_refs=["skill:arcana", "skill:deception"],
        class_tool_refs=[],
        equipment_package_ref="equipment_package:warlock_a",
        base_abilities=dict(ABILITIES),
        name="Warlock",
        class_spell_choices=_spell_choices(runtime, 1),
    )
    sheet = runtime.finalize_character(None, draft)
    while int(sheet["ruleset_character"]["build"]["level"]) < target_level:
        level = int(sheet["ruleset_character"]["build"]["level"]) + 1
        preview = runtime.preview_advancement(None, sheet, {})
        choices = advancement_choices(preview)
        choices["class_spell_choices"] = _spell_choices(runtime, level)
        slot_picks: list[Any] | None = None
        if level == 2:
            slot_picks = list(LEVEL_TWO_PICKS)
        elif level == 5:
            slot_picks = list(picks or [])
        if slot_picks is not None:
            choices["feature_choices"] = [{
                "owner": WARLOCK, "feature_id": POOL, "choice_id": CHOICE_ID,
                "selected_refs": slot_picks,
            }]
        preview = runtime.preview_advancement(None, sheet, choices)
        assert preview["ok"] is True, (level, preview["errors"])
        sheet = runtime.apply_advancement(None, sheet, choices)
    return runtime, sheet


def _build_warlock5(picks: list[Any]) -> dict[str, Any]:
    return _warlock_up_to(5, picks)[1]


def _warlock5(picks: list[Any]) -> dict[str, Any]:
    key = repr(list(picks))
    if key not in _SHEETS:
        _SHEETS[key] = _build_warlock5(picks)
    return deepcopy(_SHEETS[key])


def _gaze_warlock(*extra_spells: str) -> dict[str, Any]:
    sheet = _warlock5(GAZE_PICKS)
    bucket = sheet["ruleset_character"]["spellcasting"]["class"]
    for spell_ref in extra_spells:
        if spell_ref not in bucket["prepared_spell_refs"]:
            bucket["prepared_spell_refs"].append(spell_ref)
    return sheet


def _ranger18() -> dict[str, Any]:
    """游侠 18 有 Feral Senses：30 尺盲视，作为链接生物的感官来源。"""

    return hunters_mark.ranger(18)


def _state(instance: Any) -> dict[str, Any]:
    return ruleset_runtime.state(instance)


def _combat(instance: Any) -> dict[str, Any]:
    return _state(instance)["combat"]


def _canon(instance: Any, uid: str = "gm") -> dict[str, Any]:
    return instance.get_character_sheet(uid)["ruleset_character"]


def _fight(
    sheet: dict[str, Any] | None = None,
    *,
    ally: dict[str, Any] | None = None,
    extra: dict[str, dict[str, Any]] | None = None,
    positions: dict[str, int] | None = None,
    enemy_pos: int = 30,
    enemy_hp: int = 300,
) -> tuple[Any, Any]:
    players: dict[str, dict[str, Any]] = {
        "gm": sheet if sheet is not None else _gaze_warlock(),
        "ally": ally if ally is not None else _ranger18(),
    }
    if extra:
        players.update(extra)
    first = next(iter(players))
    engine, instance = monk_instance(
        RUNTIME, deepcopy(players[first]), uid=first,
    )
    for uid, character_sheet in players.items():
        if uid != first:
            instance.players[uid] = {
                "character_name": uid.title(),
                "character_sheet": deepcopy(character_sheet),
            }
    order = sorted(instance.players)
    placed = positions or {}
    rolls = [(20 if uid == first else 5) for uid in order] + [1]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start", "type": "combat.start", "expected_version": 0,
        "submitted_by": first,
        "enemies": [goblin(position=enemy_pos, hp=enemy_hp)],
        "player_positions": {uid: int(placed.get(uid, 0)) for uid in order},
    }, SequenceRng(rolls))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    return engine, instance


def _resolve(engine: Any, instance: Any, intent: dict[str, Any], rolls=()):
    return engine.resolve_intent(instance, intent, SequenceRng(list(rolls)))


def _apply(engine: Any, instance: Any, intent: dict[str, Any], rolls=()) -> list[dict]:
    intent = {
        "expected_version": int(_state(instance).get("version", 0)),
        **intent,
    }
    resolved = _resolve(engine, instance, intent, rolls)
    assert resolved["ok"] is True, resolved
    applied = engine.apply_batch(instance, resolved["event_batch"])
    assert applied["applied"] is True, applied
    return resolved["event_batch"]["events"]


def _refuse(engine: Any, instance: Any, intent: dict[str, Any], rolls=()) -> str:
    intent = {
        "expected_version": int(_state(instance).get("version", 0)),
        **intent,
    }
    resolved = _resolve(engine, instance, intent, rolls)
    assert resolved["ok"] is False, resolved
    assert not resolved.get("event_batch"), resolved
    return str(resolved.get("error") or "")


def _capability_intent(
    instance: Any, capability_id: str, target_id: str = "", **extra: Any,
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": f"cap-{capability_id}-{_state(instance)['version']}-{target_id}",
        "type": "class_capability",
        "submitted_by": "gm", "actor_id": PLAYER,
        "capability_id": capability_id,
    }
    if target_id:
        intent["target_id"] = target_id
    intent.update(extra)
    return intent


def _gaze(engine: Any, instance: Any, target_id: str = ALLY) -> list[dict]:
    return _apply(
        engine, instance,
        _capability_intent(instance, "gaze_of_two_minds", target_id),
    )


def _maintain(engine: Any, instance: Any) -> list[dict]:
    return _apply(
        engine, instance,
        _capability_intent(instance, "gaze_of_two_minds_maintain"),
    )


def _cast_intent(instance: Any, **extra: Any) -> dict[str, Any]:
    _CASTS["count"] += 1
    intent: dict[str, Any] = {
        "intent_id": f"gaze-cast-{_CASTS['count']}",
        "type": "cast_spell",
        "submitted_by": "gm", "actor_id": PLAYER,
        "spell_ref": "spell:eldritch_blast", "slot_level": 0,
        "target_ids": [ENEMY],
    }
    intent.update(extra)
    return intent


def _cast(engine: Any, instance: Any, *, rolls=(), **extra: Any) -> list[dict]:
    return _apply(engine, instance, _cast_intent(instance, **extra), rolls)


def _refuse_cast(engine: Any, instance: Any, *, rolls=(), **extra: Any) -> str:
    return _refuse(engine, instance, _cast_intent(instance, **extra), rolls)


def _current(instance: Any) -> str:
    combat = _combat(instance)
    return str(combat["initiative"][int(combat["turn_index"])])


def _end_turn(engine: Any, instance: Any) -> list[dict]:
    actor_id = _current(instance)
    uid = "gm" if actor_id.startswith("enemy:") else actor_id.split(":", 1)[1]
    return _apply(engine, instance, {
        "intent_id": f"end-{actor_id}-{_state(instance)['version']}",
        "type": "end_turn", "submitted_by": uid, "actor_id": actor_id,
    })


def _advance_to(engine: Any, instance: Any, actor_id: str = PLAYER) -> None:
    for _ in range(16):
        if _current(instance) == actor_id:
            return
        _end_turn(engine, instance)
    raise AssertionError(f"the requested actor never got a turn: {actor_id}")


def _next_own_turn(engine: Any, instance: Any, actor_id: str = PLAYER) -> None:
    """Close the current turn and come back round: bonus action is restored."""

    _end_turn(engine, instance)
    _advance_to(engine, instance, actor_id)


def _of_type(events: list[dict], event_type: str) -> list[dict]:
    return [event for event in events if event.get("type") == event_type]


def _applied_link(events: list[dict]) -> dict[str, Any]:
    applied = [
        event for event in _of_type(events, "condition.applied")
        if event.get("condition") == GAZE_CONDITION
    ]
    assert len(applied) == 1, applied
    return applied[0]


def _link_on(instance: Any, uid: str = "gm") -> dict[str, Any] | None:
    return (_canon(instance, uid).get("conditions") or {}).get(GAZE_CONDITION)


def _to_grid(
    instance: Any, positions: dict[str, tuple[int, int]], *,
    walls: tuple[dict[str, Any], ...] = (), width: int = 30, height: int = 12,
) -> None:
    combat = _combat(instance)
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:gaze", "width": width, "height": height, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": list(walls),
    }
    combat["spatial_position"] = {
        actor_id: {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}
        for actor_id, (x, y) in positions.items()
    }


def _place(instance: Any, actor_id: str, x: int, y: int) -> None:
    _combat(instance)["spatial_position"][actor_id] = {
        "x": x, "y": y, "footprint": {"w": 1, "h": 1},
    }


def _wall(
    wall_id: str = "w", *, x0: float = 3.0, y0: float = 0.0,
    x1: float = 3.0, y1: float = 9.0,
) -> dict[str, Any]:
    return {
        "id": wall_id, "x0": x0, "y0": y0, "x1": x1, "y1": y1,
        "blocks_movement": False, "blocks_sight": True, "blocks_light": False,
    }


def _add_enemy_condition(instance: Any, condition: str, **meta: Any) -> None:
    enemies = _combat(instance)["enemies"]
    enemies["goblin-1"].setdefault("conditions", {})[condition] = {
        "source": "test", **meta,
    }


# ---------------------------------------------------------------------------
# D1-D2：数据与池投影
# ---------------------------------------------------------------------------


def test_d1_declaration_is_complete_and_selectable() -> None:
    resolver = Dnd2024ClassFeatureResolver(RUNTIME.load_bundle(LOCALE))
    declared = resolver.catalog.features_by_key[(WARLOCK, "gaze_of_two_minds")]
    assert declared.minimum_level == 5
    assert declared.option_of == "eldritch_invocations"
    assert declared.source_ref == "srd-5.2.1:p73:gaze-of-two-minds"
    params = declared.parameters
    assert params["invocation_effect_status"] == "complete"
    assert "invocation_unautomated_reason" not in params
    assert params["gaze_link_range_ft"] == 5
    assert params["gaze_cast_range_ft"] == 60
    assert params["gaze_duration_turns"] == 2

    capabilities = {row.id: row for row in declared.capabilities}
    establish = capabilities["gaze_of_two_minds"]
    assert establish.target_kind == "creature"
    assert establish.cost.slot == "bonus_action"
    assert establish.requires_condition is None
    assert [action.kind for action in establish.actions] == ["gaze_of_two_minds"]
    sustain = capabilities["gaze_of_two_minds_maintain"]
    assert sustain.target_kind == "none"
    assert sustain.cost.slot == "bonus_action"
    assert sustain.requires_condition == "gaze_of_two_minds"
    assert [action.kind for action in sustain.actions] == [
        "gaze_of_two_minds_maintain",
    ]

    pool = resolver.catalog.features_by_key[(WARLOCK, "eldritch_invocations")]
    assert len(pool.choice.enabled_options) == 25
    assert "feature:gaze_of_two_minds" in pool.choice.enabled_options

    assert resolver.catalog.label("gaze_of_two_minds") == "Gaze of Two Minds"
    assert resolver.catalog.label("gaze_of_two_minds_maintain") == (
        "Gaze of Two Minds (Maintain)"
    )
    chinese = Dnd2024ClassFeatureResolver(RUNTIME.load_bundle("zh-CN")).catalog
    assert chinese.label("gaze_of_two_minds") == "共视感官"
    assert chinese.label("gaze_of_two_minds_maintain") == "共视感官（维持）"


def test_d2_pool_offers_gaze_at_level_five() -> None:
    runtime, sheet = _warlock_up_to(4)
    preview = runtime.preview_advancement(None, sheet, {})
    choices = advancement_choices(preview)
    choices["class_spell_choices"] = _spell_choices(runtime, 5)
    choices["feature_choices"] = [{
        "owner": WARLOCK, "feature_id": POOL, "choice_id": CHOICE_ID,
        "selected_refs": list(GAZE_PICKS),
    }]
    preview = runtime.preview_advancement(None, sheet, choices)
    option = invocation_core._option(
        invocation_core._pool_requirement(preview), GAZE,
    )
    assert option["available"] is True, option.get("unavailable_reasons")
    assert "effect_not_implemented" not in (option.get("unavailable_reasons") or [])
    assert preview["ok"] is True, preview["errors"]
    built = _warlock5(GAZE_PICKS)
    records = built["ruleset_character"]["features"]["feature_choices"]
    pool_record = next(
        row for row in records
        if row.get("feature_id") == "eldritch_invocations"
    )
    assert "feature:gaze_of_two_minds" in pool_record["selected_refs"]


# ---------------------------------------------------------------------------
# T1：建立
# ---------------------------------------------------------------------------


def test_t1_establish_links_the_caster_and_spends_a_bonus_action() -> None:
    assert ORDER_GAZE_OF_TWO_MINDS == (
        "type", "target_id", "condition", "duration", "turns_remaining",
        "source_actor_id", "feature_id",
    )
    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=30)
    events = _gaze(engine, instance, ALLY)

    spent = _of_type(events, "dnd2024.action.spent")
    assert [(row["actor_id"], row["resource"], row["amount"]) for row in spent] == [
        (PLAYER, "bonus_action", 1),
    ]
    applied = _applied_link(events)
    assert list(applied.items()) == [
        ("type", "condition.applied"),
        ("target_id", PLAYER),
        ("condition", GAZE_CONDITION),
        ("duration", DURATION),
        ("turns_remaining", 2),
        ("source_actor_id", PLAYER),
        ("feature_id", GAZE_CONDITION),
        ("linked_actor_id", ALLY),
    ]
    assert list(applied) == list(APPLIED_KEYS)

    assert _link_on(instance) == {
        "duration": DURATION, "turns_remaining": 2,
        "source_actor_id": PLAYER, "feature_id": GAZE_CONDITION,
        "linked_actor_id": ALLY,
    }
    ally_view = engine._actor_view(instance, _combat(instance), ALLY)
    assert GAZE_CONDITION not in (ally_view.get("conditions") or {})
    assert GAZE_CONDITION not in (_canon(instance, "ally").get("conditions") or {})
    assert _combat(instance)["economy"]["bonus_action"] == 0


def test_t1_reestablish_switches_the_linked_creature() -> None:
    engine, instance = _fight(extra={"ally2": _ranger18()})
    _gaze(engine, instance, ALLY)
    assert _link_on(instance)["linked_actor_id"] == ALLY
    _next_own_turn(engine, instance)
    events = _gaze(engine, instance, ALLY2)
    assert _applied_link(events)["linked_actor_id"] == ALLY2
    assert _link_on(instance)["linked_actor_id"] == ALLY2
    assert _link_on(instance)["turns_remaining"] == 2


# ---------------------------------------------------------------------------
# T2：建立拒绝
# ---------------------------------------------------------------------------


def test_t2_establish_refuses_unwilling_or_out_of_reach_targets() -> None:
    cases = [
        ("enemy", None, ENEMY, WILLING),
        ("self", None, PLAYER, WILLING),
        ("dead_hp", lambda inst: _canon(inst, "ally")["resources"].__setitem__("hp", 0), ALLY, WILLING),
        ("dead_condition", lambda inst: _canon(inst, "ally").setdefault("conditions", {}).__setitem__("dead", {"source": "test"}), ALLY, WILLING),
        ("far", None, ALLY, TOUCH),
    ]
    for label, mutate, target_id, message in cases:
        positions = {"gm": 0, "ally": 10} if label == "far" else {"gm": 0, "ally": 0}
        engine, instance = _fight(positions=positions)
        if mutate is not None:
            mutate(instance)
        error = _refuse(
            engine, instance,
            _capability_intent(instance, "gaze_of_two_minds", target_id),
        )
        assert error == message, label
        assert _link_on(instance) is None, label
        assert _combat(instance)["economy"]["bonus_action"] == 1, label

    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    error = _refuse(
        engine, instance,
        _capability_intent(instance, "gaze_of_two_minds", "player:nobody"),
    )
    assert "does not exist" in error
    assert _combat(instance)["economy"]["bonus_action"] == 1


def test_t2_establish_refuses_when_bonus_action_is_spent() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    _gaze(engine, instance, ALLY)
    error = _refuse(
        engine, instance,
        _capability_intent(instance, "gaze_of_two_minds", ALLY),
    )
    assert error == "the bonus action has already been spent"
    assert _link_on(instance)["linked_actor_id"] == ALLY


def test_t2_establish_requires_the_claimed_invocation() -> None:
    _, level_four = invocation_core._sheet(4)
    engine, instance = _fight(sheet=level_four, positions={"gm": 0, "ally": 0})
    error = _refuse(
        engine, instance,
        _capability_intent(instance, "gaze_of_two_minds", ALLY),
    )
    assert error == "class capability is not available to this actor"
    assert _link_on(instance) is None
    assert _combat(instance)["economy"]["bonus_action"] == 1


# ---------------------------------------------------------------------------
# T3：维持、到期与战斗结束
# ---------------------------------------------------------------------------


def test_t3_maintain_resets_turns_and_expiry_follows_casters_turn() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    _gaze(engine, instance, ALLY)
    assert _link_on(instance)["turns_remaining"] == 2

    _end_turn(engine, instance)
    assert _link_on(instance)["turns_remaining"] == 1
    _advance_to(engine, instance, PLAYER)
    events = _maintain(engine, instance)
    spent = _of_type(events, "dnd2024.action.spent")
    assert [(row["resource"], row["amount"]) for row in spent] == [("bonus_action", 1)]
    applied = _applied_link(events)
    assert list(applied.items()) == [
        ("type", "condition.applied"),
        ("target_id", PLAYER),
        ("condition", GAZE_CONDITION),
        ("duration", DURATION),
        ("turns_remaining", 2),
        ("source_actor_id", PLAYER),
        ("feature_id", GAZE_CONDITION),
        ("linked_actor_id", ALLY),
    ]
    assert _link_on(instance)["turns_remaining"] == 2
    assert _link_on(instance)["linked_actor_id"] == ALLY

    _end_turn(engine, instance)
    assert _link_on(instance)["turns_remaining"] == 1
    _advance_to(engine, instance, PLAYER)
    _end_turn(engine, instance)
    assert _link_on(instance) is None


def test_t3_maintain_row_is_only_offered_while_linked() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    rows = {
        row["capability_id"]: row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "class_capability"
    }
    assert set(rows) == {"gaze_of_two_minds"}
    assert rows["gaze_of_two_minds"]["target_kind"] == "creature"
    assert rows["gaze_of_two_minds"]["range_ft"] == 5
    assert rows["gaze_of_two_minds"]["range_kind"] == "feet"
    error = _refuse(
        engine, instance,
        _capability_intent(instance, "gaze_of_two_minds_maintain"),
    )
    assert error == (
        "Gaze of Two Minds (Maintain) requires the Gaze of Two Minds condition"
    )
    assert _combat(instance)["economy"]["bonus_action"] == 1

    _gaze(engine, instance, ALLY)
    _next_own_turn(engine, instance)
    rows = {
        row["capability_id"]: row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "class_capability"
    }
    assert set(rows) == {"gaze_of_two_minds", "gaze_of_two_minds_maintain"}
    assert rows["gaze_of_two_minds_maintain"]["target_kind"] == "none"
    assert rows["gaze_of_two_minds_maintain"]["range_ft"] == 0
    assert rows["gaze_of_two_minds_maintain"]["range_kind"] == "self"


def test_t3_combat_end_clears_the_link() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    _gaze(engine, instance, ALLY)
    assert _link_on(instance) is not None
    _next_own_turn(engine, instance)
    # 维持本身不依赖链接对象存活：死掉的链接仍写入原值（真正用不了由施法门禁拒）。
    _canon(instance, "ally")["resources"]["hp"] = 0
    _maintain(engine, instance)
    assert _link_on(instance)["linked_actor_id"] == ALLY
    _apply(engine, instance, {
        "intent_id": "end-combat", "type": "combat.end", "submitted_by": "gm",
    })
    assert _link_on(instance) is None


# ---------------------------------------------------------------------------
# T4：借感官（观察者替换）
# ---------------------------------------------------------------------------


def test_t4_link_perceives_through_the_linked_creatures_blindsight() -> None:
    # 基准：无连接时观察者是施法者自己（0 尺），看不见 30 尺外隐身目标。
    engine, instance = _fight(positions={"gm": 0, "ally": 5}, enemy_pos=30)
    _add_enemy_condition(instance, "invisible")
    events = _cast(engine, instance, rolls=[15, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert check["advantage_mode"] == "disadvantage"
    assert {"code": "invisible", "mode": "disadvantage"} in check["advantage_sources"]

    # 连接后观察者换成盟友（游侠 18 的 30 尺盲视，距目标 25 尺）：
    # `invisible` 的劣势被 negation 抵消；目标仍是同一个、施法者仍是施法者。
    engine, instance = _fight(positions={"gm": 0, "ally": 5}, enemy_pos=30)
    _add_enemy_condition(instance, "invisible")
    _gaze(engine, instance, ALLY)
    events = _cast(engine, instance, rolls=[15, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert check["actor_id"] == PLAYER
    assert check["target_id"] == ENEMY
    assert check["advantage_mode"] == ""
    assert not any(
        source["code"] == "invisible" for source in check["advantage_sources"]
    )
    assert "origin_actor_id" not in _of_type(events, "dnd2024.spell.cast")[0]


# ---------------------------------------------------------------------------
# T5：`origin_actor_id` 门禁
# ---------------------------------------------------------------------------


def test_t5_origin_requires_an_active_link_to_the_linked_creature() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    assert _refuse_cast(engine, instance, origin_actor_id=ALLY) == (
        "no Gaze of Two Minds link is active"
    )
    assert _refuse_cast(engine, instance, origin_actor_id=ENEMY) == (
        "no Gaze of Two Minds link is active"
    )
    for bad in ("", "   ", 3, ["player:ally"]):
        assert _refuse_cast(engine, instance, origin_actor_id=bad) == (
            "origin_actor_id must be a non-empty actor id"
        )
    assert _refuse_cast(
        engine, instance, origin_actor_id=ALLY, retarget_mark=True,
    ) == "origin_actor_id cannot be combined with retarget_mark"
    assert _combat(instance)["economy"]["action"] == 1

    _gaze(engine, instance, ALLY)
    assert _refuse_cast(engine, instance, origin_actor_id=ENEMY) == (
        "origin_actor_id must be the creature linked by Gaze of Two Minds"
    )
    assert _refuse_cast(engine, instance, origin_actor_id=ALLY, retarget_mark=True) == (
        "origin_actor_id cannot be combined with retarget_mark"
    )
    assert _combat(instance)["economy"]["action"] == 1
    _cast(engine, instance, origin_actor_id=ALLY, rolls=[15, 5] * 40)
    assert _combat(instance)["economy"]["action"] == 0


def test_t5_origin_is_only_a_direct_cast_spell_field() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    _gaze(engine, instance, ALLY)
    error = _refuse(engine, instance, {
        "intent_id": "move-origin", "type": "move", "submitted_by": "gm",
        "actor_id": PLAYER, "distance": 5, "origin_actor_id": ALLY,
    })
    assert error == "origin_actor_id is only valid for cast_spell intents"
    error = _refuse(
        engine, instance,
        _capability_intent(
            instance, "gaze_of_two_minds_maintain", origin_actor_id=ALLY,
        ),
    )
    assert error == "origin_actor_id is only valid for cast_spell intents"


def test_t5_origin_refuses_dead_or_distant_linked_creature() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=90)
    _gaze(engine, instance, ALLY)
    _canon(instance, "ally")["resources"]["hp"] = 0
    assert _refuse_cast(engine, instance, origin_actor_id=ALLY) == (
        "the linked creature is not active"
    )

    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=90)
    _gaze(engine, instance, ALLY)
    combat = _combat(instance)
    combat["positions"][ALLY] = 65
    assert _refuse_cast(engine, instance, origin_actor_id=ALLY) == (
        "the linked creature is more than 60 feet away"
    )
    combat["positions"][ALLY] = 60
    events = _cast(engine, instance, origin_actor_id=ALLY, rolls=[15, 5] * 40)
    assert _of_type(events, "dnd2024.spell.cast")[0]["origin_actor_id"] == ALLY


# ---------------------------------------------------------------------------
# T6：借位置：射程与墙
# ---------------------------------------------------------------------------


def test_t6_origin_casts_from_the_linked_space() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=150)
    _gaze(engine, instance, ALLY)
    _combat(instance)["positions"][ALLY] = 60
    # 施法者到目标 150 尺 > 120 尺射程；链接生物距目标 90 尺。
    assert _refuse_cast(engine, instance) == (
        "target is out of range (150 > 120 feet)"
    )
    events = _cast(engine, instance, origin_actor_id=ALLY, rolls=[15, 5] * 40)
    cast_event = _of_type(events, "dnd2024.spell.cast")[0]
    assert list(cast_event.items()) == [
        ("type", "dnd2024.spell.cast"),
        ("actor_id", PLAYER),
        ("spell_ref", "spell:eldritch_blast"),
        ("slot_level", 0),
        ("target_ids", [ENEMY]),
        ("origin_actor_id", ALLY),
    ]

    # 同一场里不使用源点时事件形状不带该键。
    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=30)
    _gaze(engine, instance, ALLY)
    plain = _cast(engine, instance, rolls=[15, 5] * 40)
    assert "origin_actor_id" not in _of_type(plain, "dnd2024.spell.cast")[0]


def test_t6_walls_follow_the_casting_space() -> None:
    # A：墙只挡施法者那条线（(0,4)->(6,4) 穿过 x=3），不挡盟友 (4,4)->(6,4)。
    engine, instance = _fight()
    _to_grid(instance, {
        PLAYER: (0, 4), ALLY: (0, 3), ENEMY: (6, 4),
    }, walls=(_wall(),), width=12, height=9)
    _gaze(engine, instance, ALLY)
    _place(instance, ALLY, 4, 4)
    assert _refuse_cast(engine, instance) == "a wall blocks the line to that target"
    events = _cast(engine, instance, origin_actor_id=ALLY, rolls=[15, 5] * 40)
    assert _of_type(events, "check.resolved")[0]["target_id"] == ENEMY

    # B：反过来，墙只挡盟友 (0,4)->(6,4)，施法者 (4,4)->(6,4) 畅通。
    engine, instance = _fight()
    _to_grid(instance, {
        PLAYER: (4, 4), ALLY: (4, 3), ENEMY: (6, 4),
    }, walls=(_wall(),), width=12, height=9)
    _gaze(engine, instance, ALLY)
    _place(instance, ALLY, 0, 4)
    assert _refuse_cast(engine, instance, origin_actor_id=ALLY) == (
        "a wall blocks the line to that target"
    )
    events = _cast(engine, instance, rolls=[15, 5] * 40)
    assert _of_type(events, "check.resolved")[0]["target_id"] == ENEMY


# ---------------------------------------------------------------------------
# T7：借位置：攻击修正、暴击距离与贴身远程
# ---------------------------------------------------------------------------


def test_t7_prone_and_close_combat_use_the_linked_space() -> None:
    # 目标倒地：施法者距 30 尺（>5）→ 对倒地目标劣势；盟友贴身 5 尺 → 优势，
    # 同时盟友身边有敌人 → 远程贴身劣势（两者抵消，但来源都在）。
    engine, instance = _fight(positions={"gm": 0, "ally": 5}, enemy_pos=30)
    _gaze(engine, instance, ALLY)
    _place_theater(instance, ALLY, 25)
    _add_enemy_condition(instance, "prone")
    events = _cast(engine, instance, origin_actor_id=ALLY, rolls=[15, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    codes = {row["code"]: row["mode"] for row in check["advantage_sources"]}
    assert codes["prone"] == "advantage"
    assert codes["ranged_in_close_combat"] == "disadvantage"
    assert check["advantage_mode"] == ""

    engine, instance = _fight(positions={"gm": 0, "ally": 5}, enemy_pos=30)
    _gaze(engine, instance, ALLY)
    _add_enemy_condition(instance, "prone")
    events = _cast(engine, instance, rolls=[15, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert check["advantage_mode"] == "disadvantage"
    assert {"code": "prone", "mode": "disadvantage"} in check["advantage_sources"]

    # 只有贴身远程：敌人在施法者 5 尺内；盟友远离到 50 尺后不再贴身。
    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=5)
    _gaze(engine, instance, ALLY)
    _place_theater(instance, ALLY, 50)
    events = _cast(engine, instance, origin_actor_id=ALLY, rolls=[15, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert not any(
        row["code"] == "ranged_in_close_combat"
        for row in check["advantage_sources"]
    )

    engine, instance = _fight(positions={"gm": 0, "ally": 0}, enemy_pos=5)
    events = _cast(engine, instance, rolls=[15, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert check["advantage_mode"] == "disadvantage"
    assert {"code": "ranged_in_close_combat", "mode": "disadvantage"} in check[
        "advantage_sources"
    ]


def test_t7_crit_within_five_uses_the_linked_space() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 5}, enemy_pos=30)
    _gaze(engine, instance, ALLY)
    _place_theater(instance, ALLY, 25)
    _add_enemy_condition(instance, "paralyzed")
    events = _cast(engine, instance, origin_actor_id=ALLY, rolls=[10, 10, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert check["critical"] is True
    assert check["natural"] == 10

    engine, instance = _fight(positions={"gm": 0, "ally": 5}, enemy_pos=30)
    _gaze(engine, instance, ALLY)
    _add_enemy_condition(instance, "paralyzed")
    events = _cast(engine, instance, rolls=[10, 10, 5] * 40)
    check = _of_type(events, "check.resolved")[0]
    assert check["critical"] is False


def _place_theater(instance: Any, actor_id: str, position: int) -> None:
    _combat(instance)["positions"][actor_id] = position


# ---------------------------------------------------------------------------
# T8：借位置：区域与源点、自身目标法术
# ---------------------------------------------------------------------------


def test_t8_area_spells_anchor_on_the_linked_space() -> None:
    sheet = _gaze_warlock("spell:thunderwave", "spell:lightning_bolt")
    # 贴面立方（Thunderwave）：源点是「你贴面那条边」。施法者 (0,10) 与目标
    # 之间没有任何关系；盟友被放到 (10,10) 后才把立方铺到目标身上。
    engine, instance = _fight(sheet=sheet)
    _to_grid(instance, {
        PLAYER: (0, 10), ALLY: (0, 9), ENEMY: (12, 10),
    }, width=20, height=20)
    _gaze(engine, instance, ALLY)
    _place(instance, ALLY, 10, 10)
    plain = _cast(
        engine, instance, spell_ref="spell:thunderwave", slot_level=3,
        target_ids=[], direction_deg=0.0, rolls=[5] * 80,
    )
    assert "origin_actor_id" not in _of_type(plain, "dnd2024.spell.cast")[0]
    assert not any(
        event["type"] == "resource.changed"
        and event.get("target_id") == ENEMY
        for event in plain
    )

    engine, instance = _fight(sheet=_gaze_warlock("spell:thunderwave"))
    _to_grid(instance, {
        PLAYER: (0, 10), ALLY: (0, 9), ENEMY: (12, 10),
    }, width=20, height=20)
    _gaze(engine, instance, ALLY)
    _place(instance, ALLY, 10, 10)
    events = _cast(
        engine, instance, spell_ref="spell:thunderwave", slot_level=3,
        target_ids=[], direction_deg=0.0, origin_actor_id=ALLY, rolls=[5] * 80,
    )
    cast_event = _of_type(events, "dnd2024.spell.cast")[0]
    assert cast_event["actor_id"] == PLAYER
    assert cast_event["origin_actor_id"] == ALLY
    assert any(
        event["type"] == "resource.changed"
        and event.get("target_id") == ENEMY
        and int(event.get("amount") or 0) > 0
        for event in events
    )
    # 条件/专注/资源仍归施法者：法术位花的是施法者的契约位。
    assert _of_type(events, "dnd2024.spell.slot_spent")


def test_t8_turned_apex_and_self_target_follow_the_casting_space() -> None:
    sheet = _gaze_warlock(
        "spell:lightning_bolt", "spell:expeditious_retreat",
    )
    # 线（Lightning Bolt）：显式 `area_origin` 必须是施法空间的 footprint 顶点。
    # (11.0,10.0) 是盟友 (10,10) 的角——对施法者 (0,10) 不是顶点。
    engine, instance = _fight(sheet=sheet)
    _to_grid(instance, {
        PLAYER: (0, 10), ALLY: (0, 9), ENEMY: (14, 10),
    }, width=20, height=20)
    _gaze(engine, instance, ALLY)
    _place(instance, ALLY, 10, 10)
    error = _refuse_cast(
        engine, instance, spell_ref="spell:lightning_bolt", slot_level=3,
        target_ids=[], direction_deg=0.0, area_origin={"x": 11.0, "y": 10.0},
        rolls=[5] * 120,
    )
    assert "AREA_ORIGIN_NOT_AN_APEX" in error
    events = _cast(
        engine, instance, spell_ref="spell:lightning_bolt", slot_level=3,
        target_ids=[], direction_deg=0.0, area_origin={"x": 11.0, "y": 10.0},
        origin_actor_id=ALLY, rolls=[5] * 120,
    )
    assert _of_type(events, "dnd2024.spell.cast")[0]["origin_actor_id"] == ALLY

    # 自身目标法术：`target_scope: self` 的目标仍必须是施法者本人。
    engine, instance = _fight(sheet=sheet)
    _to_grid(instance, {
        PLAYER: (0, 10), ALLY: (0, 9), ENEMY: (14, 10),
    }, width=20, height=20)
    _gaze(engine, instance, ALLY)
    _next_own_turn(engine, instance)
    error = _refuse_cast(
        engine, instance, spell_ref="spell:expeditious_retreat", slot_level=3,
        target_ids=[ALLY], origin_actor_id=ALLY, rolls=[5] * 20,
    )
    assert error == "this spell can only target the caster"
    events = _cast(
        engine, instance, spell_ref="spell:expeditious_retreat", slot_level=3,
        target_ids=[PLAYER], origin_actor_id=ALLY, rolls=[5] * 20,
    )
    assert _of_type(events, "dnd2024.spell.cast")[0]["origin_actor_id"] == ALLY
    active = _canon(instance)["conditions"]["expeditious_retreat_active"]
    assert active["source_actor_id"] == PLAYER
    assert active["concentration_owner"] == PLAYER


# ---------------------------------------------------------------------------
# T9：借位置：推挤与传送
# ---------------------------------------------------------------------------


def test_t9_push_direction_and_away_from_follow_the_linked_space() -> None:
    engine, instance = _fight(sheet=_warlock5(PUSH_PICKS))
    _gaze(engine, instance, ALLY)
    # 施法者 0、盟友 25、目标 15：目标在盟友的负方向、在施法者的正方向。
    _place_theater(instance, ALLY, 25)
    _place_theater(instance, ENEMY, 15)
    events = _cast(
        engine, instance, origin_actor_id=ALLY, spell_push_ft=10,
        rolls=[15, 5] * 40,
    )
    pushed = [
        event for event in _of_type(events, "dnd2024.position.changed")
        if event.get("actor_id") == ENEMY
    ]
    assert len(pushed) == 1
    assert pushed[0]["feet"] == 10
    assert pushed[0]["away_from"] == ALLY
    assert pushed[0]["distance"] == -10
    assert pushed[0]["source_rider"] == "repelling_blast"
    # 伤害来源仍是施法者。
    damage = [
        event for event in _of_type(events, "resource.changed")
        if event.get("target_id") == ENEMY
    ][0]
    assert damage["source_actor_id"] == PLAYER


def test_t9_grid_teleport_starts_from_the_linked_space() -> None:
    sheet = _gaze_warlock("spell:misty_step")
    engine, instance = _fight(sheet=sheet)
    _to_grid(instance, {
        PLAYER: (1, 1), ALLY: (2, 2), ENEMY: (10, 10),
    }, width=12, height=12)
    _gaze(engine, instance, ALLY)
    _next_own_turn(engine, instance)
    # 落点 (8,3) 距施法者 35 尺（超 30），距盟友 30 尺（整）。
    error = _refuse_cast(
        engine, instance, spell_ref="spell:misty_step", slot_level=3,
        target_ids=[PLAYER], target_cell={"x": 8, "y": 3}, rolls=[],
    )
    assert "GRID_TELEPORT_OUT_OF_RANGE" in error
    assert "35 feet" in error
    events = _cast(
        engine, instance, spell_ref="spell:misty_step", slot_level=3,
        target_ids=[PLAYER], target_cell={"x": 8, "y": 3},
        origin_actor_id=ALLY, rolls=[],
    )
    moved = _of_type(events, "dnd2024.position.changed")
    assert len(moved) == 1
    assert moved[0]["actor_id"] == PLAYER
    assert moved[0]["target_cell"] == {"x": 8, "y": 3}
    assert _combat(instance)["spatial_position"][PLAYER]["x"] == 8
    assert _combat(instance)["spatial_position"][PLAYER]["y"] == 3


# ---------------------------------------------------------------------------
# T10：投影
# ---------------------------------------------------------------------------


def test_t10_cast_spell_row_projects_origins_and_origin_range_scopes() -> None:
    engine, instance = _fight()
    no_link = next(
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "cast_spell"
    )
    assert "origins" not in no_link
    assert not any(
        "origin_range_scopes" in spell for spell in no_link["spells"]
    )

    _gaze(engine, instance, ALLY)
    _to_grid(instance, {
        PLAYER: (0, 0), ALLY: (10, 5), ENEMY: (25, 5),
    }, width=30, height=10)
    row = next(
        item for item in engine.available_intents(instance, "gm")
        if item.get("type") == "cast_spell"
    )
    assert row["origins"] == [{
        "actor_id": ALLY, "name": "Ally", "range_ft": 60,
        "available": True, "blocked_reason": "",
        "senses": [{"code": "blindsight", "range_ft": 30, "source": "feral_senses"}],
    }]
    blast = next(
        spell for spell in row["spells"]
        if spell["spell_ref"] == "spell:eldritch_blast"
    )
    # 施法者自己的 scope 看不到 125 尺外的敌人；链接生物 75 尺内看得到。
    assert ENEMY not in blast["range_scope"]["targets"]
    assert ENEMY in blast["origin_range_scopes"][ALLY]["targets"]
    assert blast["origin_range_scopes"][ALLY]["kind"] == "targets"

    # 链接生物超出 60 尺：行仍在，但标记不可用并给出原因。
    _place(instance, ALLY, 13, 5)
    far = next(
        item for item in engine.available_intents(instance, "gm")
        if item.get("type") == "cast_spell"
    )
    origin = far["origins"][0]
    assert origin["available"] is False
    assert origin["blocked_reason"] == (
        "the linked creature is more than 60 feet away"
    )


# ---------------------------------------------------------------------------
# T11：连接状态落在权威角色卡上，投影从同一处读
# ---------------------------------------------------------------------------


def test_t11_link_is_authoritative_state_not_a_transient_view() -> None:
    engine, instance = _fight(positions={"gm": 0, "ally": 0})
    _gaze(engine, instance, ALLY)
    assert _link_on(instance)["linked_actor_id"] == ALLY

    # 视图与行动投影都从角色卡上的 condition 读回链接。
    view = engine.gameplay_view(instance, viewer_id="gm")
    assert "combat" in view
    combat = _combat(instance)
    actor = engine._actor_view(instance, combat, PLAYER)
    assert actor["conditions"]["gaze_of_two_minds"]["linked_actor_id"] == ALLY
    cast_row = next(
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "cast_spell"
    )
    assert cast_row["origins"][0]["actor_id"] == ALLY

    # 回合推进把 turns_remaining 写回同一处；到期由同一条件移除。
    _end_turn(engine, instance)
    assert _link_on(instance)["turns_remaining"] == 1
    _advance_to(engine, instance, PLAYER)
    _end_turn(engine, instance)
    assert _link_on(instance) is None
    _advance_to(engine, instance, PLAYER)
    next_row = next(
        row for row in engine.available_intents(instance, "gm")
        if row.get("type") == "cast_spell"
    )
    assert "origins" not in next_row
