"""IT-34：主动能力第二刀 —— 区域豁免（``activation.target == "area"``）与 Horn of Blasting #102。

* ``target: "area"`` 的 ``save`` 声明新增 ``shape``（``cone`` / ``emanation``）、
  ``size_ft``（5..600）与必填的 ``include_self``；三者只允许出现在 area 目标上。
  ``damage_on_success`` 闭集扩为 ``{"none", "full", "half"}``，半伤走既有
  ``_damage_instance_event(half=True)``（独立掷骰后向下取整，再抗性/免疫）。
* 战斗校验与结算复用既有法术几何（``area_placement`` / ``obscurement`` /
  ``line_of_effect`` / ``apex`` / ``spatial``）：区域成员按稳定顺序逐个吃同一套
  单体豁免流程（check -> damage -> condition），施法者是否入内由 ``include_self``
  显式决定。
* Horn of Blasting（#102，Wondrous Item, Rare）落盘 ``deterministic``：30 尺锥形、
  DC 15 体质豁免、5d8 雷鸣、失败耳聋 1 分钟、成功半伤；20% 爆炸与玻璃物件不建模。
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

import pytest

from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.item_save_effects import (
    item_save_effect_events,
    validate_item_save_target,
)
from src.rulesets.dnd2024.combat.primitives import CombatIntentError, world_minutes
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.exploration.item_actions import (
    SUPPORTED_ACTIVATION_MODES,
    available_activation_items,
)
from src.rulesets.dnd2024.items.activation import (
    ACTIVATION_TARGETS,
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.activation_save import (
    ACTIVATION_SAVE_AREA_SHAPES,
    ACTIVATION_SAVE_AREA_SIZE_MAX,
    ACTIVATION_SAVE_AREA_SIZE_MIN,
    ACTIVATION_SAVE_DAMAGE_ON_SUCCESS,
    SAVE_EFFECT_KEYS,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_instance
from test_dnd2024_magic_items_i0b import I0B_IDS
from test_dnd2024_magic_items_it26 import _exploration_party
from test_dnd2024_magic_items_it27a import _equip, _reconciled

HORN_ID = "horn_of_blasting"
HORN = f"item:{HORN_ID}"
PLAYER = "player:gm"
ALLY = "player:ally"
GOBLIN = "enemy:goblin-1"
GOBLIN2 = "enemy:goblin-2"

_ITEM_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"

HORN_EXPECTED: dict[str, Any] = {
    "schema_version": 1,
    "kind": "item",
    "id": HORN_ID,
    "source_ref": "dmg-2024:treasure:horn-of-blasting",
    "srd_scope": "srd-5.2.1:p226:magic-item:102",
    "automation_level": "deterministic",
    "item_type": "wondrous",
    "rarity": "rare",
    "activation": {
        "cost": "action",
        "target": "area",
        "effect": {
            "mode": "save",
            "ability": "con",
            "dc": 15,
            "shape": "cone",
            "size_ft": 30,
            "include_self": False,
            "damage": "5d8",
            "damage_type": "thunder",
            "damage_on_success": "half",
            "condition": "deafened",
            "duration_minutes": 1,
        },
    },
}

APPLIED_CONDITION_KEYS = [
    "type", "target_id", "condition", "source_actor_id", "feature_id",
    "duration", "expires_at_minute", "turns_remaining",
]


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime):
    return runtime.load_bundle("en")


def _raw_item(item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "content" / "items" / f"{item_id}.json").read_text(encoding="utf-8")
    )


def _locale_fields(locale: str, item_id: str) -> dict[str, Any]:
    return json.loads(
        (_ITEM_DIR / "locales" / locale / "items" / f"{item_id}.json")
        .read_text(encoding="utf-8")
    )["fields"]


def _version(instance: Any) -> int:
    return int(ruleset_runtime.state(instance).get("version", 0) or 0)


def _advance_to(engine: Any, instance: Any, actor_id: str) -> None:
    for index in range(20):
        combat = ruleset_runtime.state(instance)["combat"]
        current = str(combat.get("economy", {}).get("actor_id") or "")
        if current == actor_id:
            return
        owner = current.split(":", 1)[0]
        submitted_by = "gm" if owner != "player" else current.split(":", 1)[1]
        resolved = engine.resolve_intent(instance, {
            "intent_id": f"end-{index}-{_version(instance)}", "type": "end_turn",
            "expected_version": _version(instance), "submitted_by": submitted_by,
            "actor_id": current,
        }, SequenceRng([5, 5, 5]))
        assert resolved["ok"], resolved
        assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    raise AssertionError(f"never reached turn of {actor_id}")


def _theater_fight(
    runtime: Dnd2024Runtime, bundle: Any, *, positions: dict[str, int],
) -> tuple[Any, Any]:
    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian",
        equipment=(_equip(HORN, "wondrous"),), attuned=(),
    )
    ally_sheet = _reconciled(runtime, bundle, "curious_arcanist")
    engine, instance = monk_instance(runtime, sheet)
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally_sheet}
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it34", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**goblin(position=10, hp=200), "id": "goblin-1"},
            {**goblin(position=40, hp=200), "id": "goblin-2"},
        ],
    }, SequenceRng([20, 5, 1, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"].update(positions)
    return engine, instance


def _theater_positions() -> dict[str, int]:
    return {PLAYER: 0, ALLY: 20, GOBLIN: 10, GOBLIN2: 40}


def _make_grid(
    instance: Any, positions: dict[str, tuple[int, int]], *,
    walls: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    combat["position_mode"] = "grid"
    combat["board"] = {
        "id": "scene:it34", "width": 30, "height": 24, "cell_size": 5,
        "distance_metric": "dnd2024", "walls": list(walls or []),
    }
    combat["spatial_position"] = {
        actor_id: {"x": x, "y": y, "footprint": {"w": 1, "h": 1}}
        for actor_id, (x, y) in positions.items()
    }
    return combat


def _wall() -> dict[str, Any]:
    return {
        "id": "w-divide", "x0": 11.0, "y0": 0.0, "x1": 11.0, "y1": 24.0,
        "blocks_movement": True, "blocks_sight": True,
        "door": False, "door_state": "closed",
    }


def _activate_horn(
    engine: Any, instance: Any, *,
    target_id: str | None = None, rng_values: list[int] | None = None,
    extra: dict[str, Any] | None = None, intent_id: str = "it34-act",
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "item_ref": HORN,
    }
    if target_id is not None:
        intent["target_id"] = target_id
    if extra:
        intent.update(extra)
    return engine.resolve_intent(instance, intent, SequenceRng(rng_values or []))


def _types(events: list[dict[str, Any]]) -> list[str]:
    return [e["type"] for e in events if e["type"] != "intent.submitted"]


def _checks(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        e for e in events
        if e["type"] == "check.resolved" and e.get("kind") == "saving_throw"
    ]


def _hp_events(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        e for e in events
        if e["type"] == "resource.changed" and e.get("resource") == "hp"
    ]


def _combat_conditions(engine: Any, instance: Any, actor_id: str) -> dict[str, Any]:
    combat = ruleset_runtime.state(instance)["combat"]
    view = engine._actor_view(instance, combat, actor_id)
    return view.get("conditions") or {}


class _CountingRng:
    """SequenceRng that counts how many times the engine asked for a die."""

    def __init__(self, values: list[int]) -> None:
        self._inner = SequenceRng(values)
        self.calls = 0

    def randint(self, minimum: int, maximum: int) -> int:
        self.calls += 1
        return self._inner.randint(minimum, maximum)


# --------------------------------------------------------------------------
# A. Declaration vocabulary and fail-closed validation
# --------------------------------------------------------------------------


def _area_effect(**overrides: Any) -> dict[str, Any]:
    effect: dict[str, Any] = {
        "mode": "save", "ability": "con", "dc": 15,
        "shape": "cone", "size_ft": 30, "include_self": False,
        "damage": "5d8", "damage_type": "thunder", "damage_on_success": "half",
        "condition": "deafened", "duration_minutes": 1,
    }
    effect.update(overrides)
    return effect


def _without(effect: dict[str, Any], *keys: str) -> dict[str, Any]:
    out = dict(effect)
    for key in keys:
        out.pop(key, None)
    return out


def _area_item(effect: dict[str, Any], target: str = "area") -> dict[str, Any]:
    return {
        "id": "synthetic_area_item", "kind": "item", "item_type": "wondrous",
        "rarity": "rare", "automation_level": "deterministic",
        "activation": {"cost": "action", "target": target, "effect": effect},
    }


def _area_declaration(**overrides: Any) -> dict[str, Any]:
    norm = validate_activation_declaration(
        _area_item(_area_effect(**overrides)), condition_ids=["deafened"],
    )
    assert norm is not None
    return norm


def test_vocabularies_and_key_sets() -> None:
    assert ACTIVATION_TARGETS == {"self", "ally", "creature", "area", "creatures"}
    assert SAVE_EFFECT_KEYS == {
        "ability", "dc", "condition", "duration_minutes", "repeat_save",
        "damage", "damage_type", "damage_on_success", "range_ft",
        "shape", "size_ft", "include_self",
    }
    assert ACTIVATION_SAVE_AREA_SHAPES == {"cone", "emanation"}
    assert (ACTIVATION_SAVE_AREA_SIZE_MIN, ACTIVATION_SAVE_AREA_SIZE_MAX) == (5, 600)
    assert ACTIVATION_SAVE_DAMAGE_ON_SUCCESS == {"none", "full", "half"}
    assert "save" not in SUPPORTED_ACTIVATION_MODES


def test_area_save_declaration_normalises() -> None:
    norm = validate_activation_declaration(
        _area_item(_area_effect()), condition_ids=["deafened"],
    )
    assert norm is not None
    assert norm["cost"] == "action" and norm["target"] == "area"
    assert norm["effect"] == {
        "mode": "save", "ability": "con", "dc": 15,
        "condition": "deafened", "duration_minutes": 1,
        "damage": "5d8", "damage_type": "thunder", "damage_on_success": "half",
        "shape": "cone", "size_ft": 30, "include_self": False,
    }
    assert list(norm["effect"]) == [
        "mode", "ability", "dc", "condition", "duration_minutes",
        "damage", "damage_type", "damage_on_success",
        "shape", "size_ft", "include_self",
    ]


@pytest.mark.parametrize("shape,size_ft,include_self", [
    ("emanation", 5, True),
    ("emanation", 600, True),
    ("cone", 5, False),
    ("cone", 600, False),
])
def test_area_shape_and_size_boundaries_validate(
    shape: str, size_ft: int, include_self: bool,
) -> None:
    norm = _area_declaration(shape=shape, size_ft=size_ft, include_self=include_self)
    assert norm["effect"]["shape"] == shape
    assert norm["effect"]["size_ft"] == size_ft
    assert norm["effect"]["include_self"] is include_self


@pytest.mark.parametrize("on_success", ["none", "full", "half"])
def test_area_damage_on_success_closed_set(on_success: str) -> None:
    norm = _area_declaration(damage_on_success=on_success)
    assert norm["effect"]["damage_on_success"] == on_success


@pytest.mark.parametrize("effect,match", [
    pytest.param(_area_effect(shape="line"), "shape must be cone or emanation", id="shape-line"),
    pytest.param(_area_effect(shape="sphere"), "shape must be cone or emanation", id="shape-sphere"),
    pytest.param(_area_effect(shape=None), "shape must be cone or emanation", id="shape-none"),
    pytest.param(_area_effect(shape=7), "shape must be cone or emanation", id="shape-int"),
    pytest.param(_without(_area_effect(), "shape"), "shape must be cone or emanation", id="shape-missing"),
    pytest.param(_area_effect(size_ft=4), "size_ft must be an integer between 5 and 600", id="size-low"),
    pytest.param(_area_effect(size_ft=601), "size_ft must be an integer between 5 and 600", id="size-high"),
    pytest.param(_area_effect(size_ft=True), "size_ft must be an integer between 5 and 600", id="size-bool"),
    pytest.param(_area_effect(size_ft="30"), "size_ft must be an integer between 5 and 600", id="size-str"),
    pytest.param(_area_effect(size_ft=None), "size_ft must be an integer between 5 and 600", id="size-none"),
    pytest.param(_without(_area_effect(), "size_ft"), "size_ft must be an integer between 5 and 600", id="size-missing"),
    pytest.param(_area_effect(include_self="yes"), "include_self must be a boolean", id="self-str"),
    pytest.param(_area_effect(include_self=1), "include_self must be a boolean", id="self-int"),
    pytest.param(_area_effect(include_self=0), "include_self must be a boolean", id="self-zero"),
    pytest.param(_area_effect(include_self=None), "include_self must be a boolean", id="self-none"),
    pytest.param(_without(_area_effect(), "include_self"), "include_self must be a boolean", id="self-missing"),
    pytest.param(_area_effect(range_ft=30), "range_ft is only allowed when target is creature or creatures", id="range-on-area"),
    pytest.param(_area_effect(damage_on_success="quarter"), "must be none, full or half", id="on-success-unknown"),
    pytest.param(_without(_area_effect(), "duration_minutes"), "duration_minutes must be 1 or 60", id="duration-missing"),
    pytest.param(_area_effect(duration_minutes=99), "duration_minutes must be 1 or 60", id="duration-bad"),
    pytest.param(_area_effect(damage_type="slashing_fake"), "damage_type must be a damage type", id="damage-type"),
])
def test_invalid_area_declarations_raise(effect: dict[str, Any], match: str) -> None:
    with pytest.raises(ItemActivationError, match=match):
        validate_activation_declaration(
            _area_item(effect), condition_ids=["deafened", "paralyzed"],
        )


@pytest.mark.parametrize("key,value", [
    ("shape", "cone"), ("size_ft", 30), ("include_self", False),
])
def test_area_keys_require_area_target(key: str, value: Any) -> None:
    base: dict[str, Any] = {
        "mode": "save", "ability": "con", "dc": 15,
        "condition": "paralyzed", "duration_minutes": 1, "range_ft": 30,
    }
    with pytest.raises(ItemActivationError, match="require target area"):
        validate_activation_declaration(
            _area_item({**base, key: value}, target="creature"),
            condition_ids=["paralyzed"],
        )
    self_effect = {**base, key: value}
    self_effect.pop("range_ft")
    with pytest.raises(ItemActivationError, match="require target area"):
        validate_activation_declaration(
            _area_item(self_effect, target="self"), condition_ids=["paralyzed"],
        )


def test_area_target_only_allowed_on_save_mode() -> None:
    healing = {
        "id": "synthetic_area_heal", "kind": "item", "item_type": "wondrous",
        "rarity": "common", "automation_level": "deterministic",
        "activation": {
            "cost": "action", "target": "area",
            "effect": {"mode": "healing", "healing": "2d4+2"},
        },
    }
    with pytest.raises(ItemActivationError, match="activation.target area is only allowed on a save effect"):
        validate_activation_declaration(healing)


def test_save_area_rejects_unsupported_target() -> None:
    with pytest.raises(ItemActivationError, match="requires target self, creature, area or creatures"):
        validate_activation_declaration(
            _area_item(_area_effect(), target="ally"), condition_ids=["deafened"],
        )


# --------------------------------------------------------------------------
# B. Data, locales, counts
# --------------------------------------------------------------------------


def test_horn_item_data(bundle) -> None:
    raw = _raw_item(HORN_ID)
    assert raw == HORN_EXPECTED
    assert "guided_choice" not in raw
    assert "requires_attunement" not in raw
    assert "weight_lb" not in raw
    assert "charges" not in raw
    loaded = bundle.get("item", HORN_ID)
    assert all(loaded[k] == v for k, v in raw.items())
    assert loaded["id"] == HORN_ID


def test_horn_locales_are_bilingual_without_manual_words() -> None:
    en = _locale_fields("en", HORN_ID)
    zh = _locale_fields("zh-CN", HORN_ID)
    cjk = re.compile(r"[\u4e00-\u9fff]")
    assert set(en) == {"name", "description"}
    assert set(zh) == {"name", "description"}
    assert en["name"] == "Horn of Blasting"
    assert zh["name"] == "爆裂号角"
    assert not cjk.search(en["name"] + en["description"])
    assert cjk.search(zh["name"]) and cjk.search(zh["description"])
    assert en["description"] != zh["description"]
    for desc in (en["description"], zh["description"]):
        assert "30" in desc and "15" in desc and "5d8" in desc and "600" in desc
    for forbidden in ("by hand", "manual", "guided", "手工"):
        assert forbidden not in en["description"].lower()
        assert forbidden not in zh["description"]


def test_counts_and_srd_coverage_after_it34(runtime, bundle) -> None:
    validate_item_declarations(bundle)
    validate_item_declarations(runtime.load_bundle("zh-CN"))
    items = list(bundle.list("item"))
    magic = [i for i in items if i.get("rarity") != "none"]
    scoped = [
        i for i in items
        if str(i.get("source_ref") or "").startswith(("dmg-2024:", "phb-2024:"))
    ]
    assert len(items) == 375
    assert len(magic) == 260
    assert len(scoped) == 260
    tiers: dict[str, int] = {}
    for item in items:
        tier = str(item["automation_level"])
        tiers[tier] = tiers.get(tier, 0) + 1
    assert tiers == {"deterministic": 177, "guided": 94, "reference": 104}
    assert len(I0B_IDS) == 87
    assert HORN_ID not in I0B_IDS
    covered = {
        int(str(i["srd_scope"]).rsplit(":", 1)[1])
        for i in items if ":magic-item:" in str(i.get("srd_scope") or "")
    }
    assert len(covered) == 199
    assert {71, 102, 189} <= covered
    horn = bundle.get("item", HORN_ID)
    assert horn["automation_level"] == "deterministic"
    assert "guided_choice" not in horn


# --------------------------------------------------------------------------
# C. Pure settlement: area saves in deterministic order
# --------------------------------------------------------------------------


def _pure_area(
    engine: Any, instance: Any, declaration: dict[str, Any], *,
    rng: Any | None = None, intent: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    return item_save_effect_events(
        engine, instance, combat, declaration, item_ref=HORN, target_id=PLAYER,
        source_actor_id=PLAYER, target=actor,
        rng=rng if rng is not None else SequenceRng([]), intent=intent or {},
    )


def test_pure_emanation_include_self_true_hits_three_in_stable_order(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    decl = _area_declaration(shape="emanation", size_ft=30, include_self=True)
    rng = SequenceRng([
        1, 1, 1, 1, 1, 1,
        20, 3, 3, 3, 3, 3,
        1, 2, 2, 2, 2, 2,
    ])
    events = _pure_area(engine, instance, decl, rng=rng)
    assert [e["type"] for e in events] == [
        "check.resolved", "resource.changed", "condition.applied",
        "check.resolved", "resource.changed",
        "check.resolved", "resource.changed", "condition.applied",
    ]
    checks = _checks(events)
    assert [c["actor_id"] for c in checks] == [GOBLIN, ALLY, PLAYER]
    for check in checks:
        assert check["ability"] == "con" and check["target"] == 15
        assert check["source_actor_id"] == PLAYER
        assert check.get("against_spell") in (None, False)
    assert [c["success"] for c in checks] == [False, True, False]

    hp_events = _hp_events(events)
    assert [e["target_id"] for e in hp_events] == [GOBLIN, ALLY, PLAYER]
    by_target = {e["target_id"]: e for e in hp_events}
    assert by_target[GOBLIN]["amount"] == 5
    assert by_target[GOBLIN]["rolls"] == [1, 1, 1, 1, 1]
    assert by_target[GOBLIN]["damage_type"] == "thunder"
    assert by_target[GOBLIN]["critical"] is False
    assert by_target[GOBLIN]["source_actor_id"] == PLAYER
    # Half on a successful save rolls its own dice (3s, not the 1s) and floors 15 // 2.
    assert by_target[ALLY]["amount"] == 7
    assert by_target[ALLY]["rolls"] == [3, 3, 3, 3, 3]
    assert by_target[ALLY]["source_actor_id"] == PLAYER
    assert by_target[PLAYER]["amount"] == 10
    assert by_target[PLAYER]["rolls"] == [2, 2, 2, 2, 2]

    applied = [e for e in events if e["type"] == "condition.applied"]
    assert [e["target_id"] for e in applied] == [GOBLIN, PLAYER]
    for event in applied:
        assert list(event) == APPLIED_CONDITION_KEYS
        assert event["condition"] == "deafened"
        assert event["duration"] == "one_minute"
        assert event["turns_remaining"] == 10
        assert event["source_actor_id"] == PLAYER
        assert event["feature_id"] == HORN
        assert "save_repeat" not in event


def test_pure_emanation_include_self_false_excludes_caster(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    decl = _area_declaration(shape="emanation", size_ft=30, include_self=False)
    events = _pure_area(
        engine, instance, decl,
        rng=SequenceRng([1, 1, 1, 1, 1, 1, 20, 1, 1, 1, 1, 1]),
    )
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN, ALLY]
    assert not any(
        e.get("target_id") == PLAYER or e.get("actor_id") == PLAYER
        for e in events
        if e["type"] in {"check.resolved", "resource.changed", "condition.applied"}
    )
    hp_by_target = {e["target_id"]: e for e in _hp_events(events)}
    assert hp_by_target[GOBLIN]["amount"] == 5
    assert hp_by_target[ALLY]["amount"] == 2
    assert [e["target_id"] for e in events if e["type"] == "condition.applied"] == [GOBLIN]


def test_pure_area_with_no_targets_returns_empty_without_rolling(runtime, bundle) -> None:
    positions = {PLAYER: 0, ALLY: 40, GOBLIN: 50, GOBLIN2: 60}
    engine, instance = _theater_fight(runtime, bundle, positions=positions)
    decl = _area_declaration(shape="emanation", size_ft=30, include_self=False)
    rng = _CountingRng([])
    assert _pure_area(engine, instance, decl, rng=rng) == []
    assert rng.calls == 0


def test_pure_area_condition_immunity_marks_check_without_applying(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    decl = _area_declaration(shape="emanation", size_ft=30, include_self=False)
    original = engine._condition_immunity_blocker

    def fake_blocker(_inst, _combat, target, code):
        if code == "deafened" and target.get("actor_id") == GOBLIN:
            return {"scope": "feature", "feature_id": "feature:synthetic_immunity"}
        return original(_inst, _combat, target, code)

    engine._condition_immunity_blocker = fake_blocker
    try:
        events = _pure_area(
            engine, instance, decl,
            rng=SequenceRng([1, 1, 1, 1, 1, 1, 20, 1, 1, 1, 1, 1]),
        )
    finally:
        engine._condition_immunity_blocker = original
    checks = {c["actor_id"]: c for c in _checks(events)}
    assert checks[GOBLIN]["success"] is False
    assert checks[GOBLIN]["blocked_condition"] == "deafened"
    assert checks[GOBLIN]["blocked_by_feature"] == {"feature_id": "feature:synthetic_immunity"}
    assert not [e for e in events if e["type"] == "condition.applied"]
    hp_by_target = {e["target_id"]: e for e in _hp_events(events)}
    assert hp_by_target[GOBLIN]["amount"] == 5


def test_pure_area_thunder_resistance_halves_damage_only(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    decl = _area_declaration(shape="emanation", size_ft=30, include_self=False)
    original = engine._resist_damage

    def fake_resist(target, amount, damage_type):
        if target.get("actor_id") == GOBLIN and damage_type == "thunder":
            return amount // 2, "resistance_test"
        return original(target, amount, damage_type)

    engine._resist_damage = fake_resist
    try:
        events = _pure_area(
            engine, instance, decl,
            rng=SequenceRng([1, 4, 4, 4, 4, 4, 20, 1, 1, 1, 1, 1]),
        )
    finally:
        engine._resist_damage = original
    hp_by_target = {e["target_id"]: e for e in _hp_events(events)}
    assert hp_by_target[GOBLIN]["amount"] == 10
    assert hp_by_target[GOBLIN]["rolls"] == [4, 4, 4, 4, 4]
    assert hp_by_target[GOBLIN]["resisted"] is True
    assert hp_by_target[GOBLIN]["resistance"] == "resistance_test"
    assert hp_by_target[ALLY]["amount"] == 2
    assert "resisted" not in hp_by_target[ALLY]
    assert [c["success"] for c in _checks(events)] == [False, True]


def test_pure_area_damage_on_success_none_skips_damage_on_success(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    decl = _area_declaration(
        shape="emanation", size_ft=30, include_self=False, damage_on_success="none",
    )
    events = _pure_area(
        engine, instance, decl,
        rng=SequenceRng([1, 2, 2, 2, 2, 2, 20]),
    )
    assert [e["type"] for e in events] == [
        "check.resolved", "resource.changed", "condition.applied", "check.resolved",
    ]
    assert [c["success"] for c in _checks(events)] == [False, True]
    assert [e["amount"] for e in _hp_events(events)] == [10]
    assert [e["target_id"] for e in events if e["type"] == "condition.applied"] == [GOBLIN]


def test_pure_area_condition_only_save_has_no_damage(runtime, bundle) -> None:
    effect: dict[str, Any] = {
        "mode": "save", "ability": "con", "dc": 15,
        "shape": "emanation", "size_ft": 30, "include_self": False,
        "condition": "deafened", "duration_minutes": 1,
    }
    decl = validate_activation_declaration(
        _area_item(effect), condition_ids=["deafened"],
    )
    assert decl is not None
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    events = _pure_area(engine, instance, decl, rng=SequenceRng([1, 20]))
    assert [e["type"] for e in events] == [
        "check.resolved", "condition.applied", "check.resolved",
    ]
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN, ALLY]
    assert [c["success"] for c in _checks(events)] == [False, True]
    assert not _hp_events(events)
    applied = [e for e in events if e["type"] == "condition.applied"]
    assert [e["target_id"] for e in applied] == [GOBLIN]


# --------------------------------------------------------------------------
# D. Combat end-to-end (theater)
# --------------------------------------------------------------------------


def test_theater_horn_end_to_end_saves_damages_and_conditions(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    combat = ruleset_runtime.state(instance)["combat"]
    now_minute = world_minutes(instance)
    before = {
        actor_id: int(engine._actor_view(instance, combat, actor_id)["hp"])
        for actor_id in (PLAYER, ALLY, GOBLIN, GOBLIN2)
    }

    resolved = _activate_horn(
        engine, instance,
        rng_values=[1, 6, 6, 6, 6, 6, 20, 3, 3, 3, 3, 3],
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _types(events) == [
        "dnd2024.action.spent",
        "check.resolved", "resource.changed", "condition.applied",
        "check.resolved", "resource.changed",
        "dnd2024.item.activated",
    ]
    activated = next(e for e in events if e["type"] == "dnd2024.item.activated")
    assert activated["target_id"] == PLAYER
    assert activated["actor_id"] == PLAYER
    assert activated["item_ref"] == HORN
    assert activated["cost"] == "action"

    checks = _checks(events)
    assert [c["actor_id"] for c in checks] == [GOBLIN, ALLY]
    assert [c["success"] for c in checks] == [False, True]
    for check in checks:
        assert check["ability"] == "con" and check["target"] == 15
        assert check["source_actor_id"] == PLAYER
        assert check.get("against_spell") in (None, False)
    assert checks[0]["rolls"] == [1]
    assert checks[1]["rolls"] == [20]

    hp_events = _hp_events(events)
    assert [e["target_id"] for e in hp_events] == [GOBLIN, ALLY]
    by_target = {e["target_id"]: e for e in hp_events}
    assert by_target[GOBLIN]["amount"] == 30
    assert by_target[GOBLIN]["rolls"] == [6, 6, 6, 6, 6]
    assert by_target[GOBLIN]["damage_type"] == "thunder"
    assert by_target[GOBLIN]["critical"] is False
    assert by_target[GOBLIN]["source_actor_id"] == PLAYER
    assert by_target[ALLY]["amount"] == 7
    assert by_target[ALLY]["rolls"] == [3, 3, 3, 3, 3]
    assert by_target[ALLY]["source_actor_id"] == PLAYER

    applied = [e for e in events if e["type"] == "condition.applied"]
    assert [e["target_id"] for e in applied] == [GOBLIN]
    assert list(applied[0]) == APPLIED_CONDITION_KEYS
    assert applied[0]["condition"] == "deafened"
    assert applied[0]["duration"] == "one_minute"
    assert applied[0]["turns_remaining"] == 10
    assert applied[0]["expires_at_minute"] == now_minute + 1
    assert applied[0]["source_actor_id"] == PLAYER
    assert applied[0]["feature_id"] == HORN
    assert "save_repeat" not in applied[0]

    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    after_combat = ruleset_runtime.state(instance)["combat"]
    after = {
        actor_id: int(engine._actor_view(instance, after_combat, actor_id)["hp"])
        for actor_id in (PLAYER, ALLY, GOBLIN, GOBLIN2)
    }
    assert after[GOBLIN] == before[GOBLIN] - 30
    assert after[ALLY] == before[ALLY] - 7
    assert after[PLAYER] == before[PLAYER]
    assert after[GOBLIN2] == before[GOBLIN2]

    goblin_conditions = _combat_conditions(engine, instance, GOBLIN)
    assert "deafened" in goblin_conditions
    meta = goblin_conditions["deafened"]
    assert meta["turns_remaining"] == 10
    assert meta["expires_at_minute"] == now_minute + 1
    assert meta["source_actor_id"] == PLAYER
    assert meta["feature_id"] == HORN
    assert "deafened" not in _combat_conditions(engine, instance, ALLY)
    assert "deafened" not in _combat_conditions(engine, instance, PLAYER)
    assert "deafened" not in _combat_conditions(engine, instance, GOBLIN2)


def test_theater_horn_dock_row_is_area_item_with_party_targets_only(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    rows = [
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    ]
    dock = next(
        row for row in rows
        if any(item["item_ref"] == HORN for item in row.get("items", []))
    )
    assert dock["actor_id"] == PLAYER
    horn_rows = [item for item in dock["items"] if item["item_ref"] == HORN]
    assert len(horn_rows) == 1
    assert horn_rows[0]["target"] == "area"
    assert horn_rows[0]["area_aim"] == "angle"
    assert horn_rows[0]["cost"] == "action"
    targets = {t["actor_id"] for t in dock.get("targets", [])}
    assert targets == {PLAYER, ALLY}
    assert all(not actor_id.startswith("enemy:") for actor_id in targets)


@pytest.mark.parametrize("extra,match", [
    pytest.param({"target_id": GOBLIN}, "takes no other target", id="explicit-other-target"),
    pytest.param({"target_ids": [GOBLIN]}, "takes no target_ids", id="target-ids"),
    pytest.param({"wall_side": "left"}, "has no side to choose", id="wall-side"),
    pytest.param(
        {"direction_deg": 0.0, "area_origin": {"x": 1, "y": 1}},
        "area_origin is a board coordinate",
        id="origin-on-theater",
    ),
])
def test_theater_horn_refuses_mutating_intents(
    runtime, bundle, extra: dict[str, Any], match: str,
) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    resolved = _activate_horn(engine, instance, rng_values=[1] * 12, extra=extra)
    assert resolved["ok"] is False
    assert match in str(resolved.get("error"))
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1


def test_theater_explicit_self_target_is_allowed(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    resolved = _activate_horn(
        engine, instance, target_id=PLAYER,
        rng_values=[1, 1, 1, 1, 1, 1, 20, 1, 1, 1, 1, 1],
    )
    assert resolved["ok"] is True, resolved
    assert [c["actor_id"] for c in _checks(resolved["event_batch"]["events"])] == [GOBLIN, ALLY]


# --------------------------------------------------------------------------
# E. Grid geometry
# --------------------------------------------------------------------------


def test_grid_cone_direction_hits_east_only(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    combat = _make_grid(instance, {
        PLAYER: (6, 10), ALLY: (0, 0), GOBLIN: (12, 10), GOBLIN2: (2, 10),
    })
    before = {
        actor_id: int(engine._actor_view(instance, combat, actor_id)["hp"])
        for actor_id in (GOBLIN, GOBLIN2, PLAYER)
    }
    resolved = _activate_horn(
        engine, instance, rng_values=[1, 1, 1, 1, 1, 1],
        extra={"direction_deg": 0.0},
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN]
    assert [e["target_id"] for e in _hp_events(events)] == [GOBLIN]
    assert [e["target_id"] for e in events if e["type"] == "condition.applied"] == [GOBLIN]
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    after_combat = ruleset_runtime.state(instance)["combat"]
    after = {
        actor_id: int(engine._actor_view(instance, after_combat, actor_id)["hp"])
        for actor_id in (GOBLIN, GOBLIN2, PLAYER)
    }
    assert after[GOBLIN] == before[GOBLIN] - 5
    assert after[GOBLIN2] == before[GOBLIN2]
    assert after[PLAYER] == before[PLAYER]


def test_grid_cone_requires_direction_on_board(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    _make_grid(instance, {
        PLAYER: (6, 10), ALLY: (0, 0), GOBLIN: (9, 10), GOBLIN2: (14, 10),
    })
    resolved = _activate_horn(engine, instance, rng_values=[])
    assert resolved["ok"] is False
    assert "needs direction_deg on a board" in str(resolved.get("error"))
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1


def test_grid_cone_explicit_origin_must_be_an_apex(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    _make_grid(instance, {
        PLAYER: (6, 10), ALLY: (0, 0), GOBLIN: (9, 10), GOBLIN2: (14, 10),
    })
    resolved = _activate_horn(
        engine, instance, rng_values=[],
        extra={"direction_deg": 0.0, "area_origin": {"x": 6.5, "y": 10.5}},
    )
    assert resolved["ok"] is False
    assert "edge midpoint or corner" in str(resolved.get("error"))
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1


def test_grid_emanation_rejects_explicit_origin(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    combat = _make_grid(instance, {
        PLAYER: (6, 10), ALLY: (0, 0), GOBLIN: (9, 10), GOBLIN2: (14, 10),
    })
    decl = _area_declaration(shape="emanation", size_ft=20, include_self=True)
    actor = engine._actor_view(instance, combat, PLAYER)
    with pytest.raises(CombatIntentError, match="cannot be placed elsewhere"):
        validate_item_save_target(
            engine, instance, combat, actor, decl, target_id=PLAYER,
            explicit_target=False, intent={"area_origin": {"x": 6.5, "y": 10.5}},
        )
    validate_item_save_target(
        engine, instance, combat, actor, decl, target_id=PLAYER,
        explicit_target=False, intent={},
    )


def test_grid_emanation_include_self_membership(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    _advance_to(engine, instance, PLAYER)
    _make_grid(instance, {
        PLAYER: (6, 10), ALLY: (0, 0), GOBLIN: (9, 10), GOBLIN2: (14, 10),
    })
    with_self = _area_declaration(shape="emanation", size_ft=20, include_self=True)
    events = _pure_area(
        engine, instance, with_self,
        rng=SequenceRng([1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]),
    )
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN, PLAYER]
    assert [c["success"] for c in _checks(events)] == [False, False]
    assert [e["target_id"] for e in events if e["type"] == "condition.applied"] == [GOBLIN, PLAYER]

    without_self = _area_declaration(shape="emanation", size_ft=20, include_self=False)
    events2 = _pure_area(
        engine, instance, without_self, rng=SequenceRng([1, 1, 1, 1, 1, 1]),
    )
    assert [c["actor_id"] for c in _checks(events2)] == [GOBLIN]
    assert not any(
        e.get("target_id") == PLAYER or e.get("actor_id") == PLAYER
        for e in events2
        if e["type"] in {"check.resolved", "resource.changed", "condition.applied"}
    )


def test_grid_cone_wall_blocks_line_of_effect(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, positions=_theater_positions())
    combat = _make_grid(instance, {
        PLAYER: (6, 10), ALLY: (0, 0), GOBLIN: (9, 10), GOBLIN2: (12, 10),
    }, walls=[_wall()])
    decl = _area_declaration(shape="cone", size_ft=30, include_self=False)
    blocked = _pure_area(
        engine, instance, decl, intent={"direction_deg": 0.0},
        rng=SequenceRng([1, 1, 1, 1, 1, 1]),
    )
    assert [c["actor_id"] for c in _checks(blocked)] == [GOBLIN]

    combat["board"]["walls"] = []
    open_events = _pure_area(
        engine, instance, decl, intent={"direction_deg": 0.0},
        rng=SequenceRng([1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1]),
    )
    assert [c["actor_id"] for c in _checks(open_events)] == [GOBLIN, GOBLIN2]


# --------------------------------------------------------------------------
# F. Exploration refusal and creature-save regression
# --------------------------------------------------------------------------


def test_exploration_hides_and_refuses_horn_activation(runtime, bundle) -> None:
    engine = Dnd2024ExplorationEngine(bundle, "en")
    inst = _exploration_party(runtime, equip=(), carrying={HORN: 1}, attuned=False)
    canon = inst.get_character_sheet("gm")["ruleset_character"]
    offered = {
        row["item_ref"] for row in available_activation_items(engine, inst, PLAYER, canon)
    }
    assert HORN not in offered
    before_inventory = copy.deepcopy(inst.get_character_sheet("gm").get("inventory"))
    resolved = engine.resolve_intent(inst, {
        "intent_id": "exp-horn", "type": "exploration.activate_item",
        "expected_version": int(ruleset_runtime.read_state(inst).get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": PLAYER, "item_ref": HORN,
    }, SequenceRng([]))
    assert resolved["ok"] is False
    assert "exploration-safe activation effect" in str(resolved.get("error"))
    assert inst.get_character_sheet("gm").get("inventory") == before_inventory


def test_creature_save_keeps_working_and_forbids_area_keys() -> None:
    base: dict[str, Any] = {
        "mode": "save", "ability": "con", "dc": 15,
        "condition": "paralyzed", "duration_minutes": 1, "range_ft": 30,
    }
    norm = validate_activation_declaration(
        _area_item(base, target="creature"), condition_ids=["paralyzed"],
    )
    assert norm is not None and norm["target"] == "creature"
    assert "shape" not in norm["effect"]
    assert "size_ft" not in norm["effect"]
    assert "include_self" not in norm["effect"]
    with pytest.raises(ItemActivationError, match="require target area"):
        validate_activation_declaration(
            _area_item({**base, "shape": "cone"}, target="creature"),
            condition_ids=["paralyzed"],
        )
