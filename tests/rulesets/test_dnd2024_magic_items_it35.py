"""IT-35：主动能力第三刀 —— 多选目标豁免（``activation.target == "creatures"``）+ Mace of Terror #116 / Pipes of Haunting #140。

* ``target: "creatures"`` 的 ``save`` 效果使用既有 ``range_ft`` 射程，
  目标由意图的 ``target_ids``（或单个 ``target_id``）给出；列表经
  ``primitives.save_action_target_ids`` 读取，空列表/空串/重复/两者同给皆拒。
* 每个目标复用单体 ``creature`` 的校验门槛与 ``_item_save_events_for_target``
  结算（check -> condition，失败落 ``frightened`` 1 分钟、回合末重复豁免），
  结算顺序按意图给出的顺序。
* 几何字段（``area_origin``/``direction_deg``/``wall_side``）在多选目标上拒绝。
* Mace of Terror（#116，Weapon/Mace Rare 需同调，3 充能 1d3/黎明）与
  Pipes of Haunting（#140，Wondrous Uncommon，3 充能 1d3/黎明）落盘 deterministic；
  Mace 的恐惧行为副作用与 Pipes 的成功豁免 24 小时免疫不建模。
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
    ACTIVATION_SAVE_MODES,
    SAVE_EFFECT_KEYS,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

from dnd2024_monk_common import SequenceRng, goblin, monk_instance
from test_dnd2024_magic_items_i0b import I0B_IDS
from test_dnd2024_magic_items_it26 import _exploration_party
from test_dnd2024_magic_items_it27a import _equip, _reconciled

PIPES_ID = "pipes_of_haunting"
PIPES = f"item:{PIPES_ID}"
MACE_ID = "mace_of_terror"
MACE = f"item:{MACE_ID}"
PLAYER = "player:gm"
ALLY = "player:ally"
GOBLIN = "enemy:goblin-1"
GOBLIN2 = "enemy:goblin-2"

_ITEM_DIR = Path(__file__).resolve().parents[2] / "templates" / "rulesets" / "dnd2024_srd"

MACE_EXPECTED: dict[str, Any] = {
    "schema_version": 1,
    "kind": "item",
    "id": MACE_ID,
    "source_ref": "dmg-2024:treasure:mace-of-terror",
    "srd_scope": "srd-5.2.1:p229:magic-item:116",
    "automation_level": "deterministic",
    "item_type": "weapon",
    "damage": "1d6",
    "rarity": "rare",
    "requires_attunement": True,
    "charges": {"max": 3},
    "recharge": {"on": "dawn", "amount": "1d3"},
    "activation": {
        "cost": "action",
        "target": "creatures",
        "charge_cost": 1,
        "effect": {
            "mode": "save",
            "ability": "wis",
            "dc": 15,
            "range_ft": 30,
            "condition": "frightened",
            "duration_minutes": 1,
            "repeat_save": "holder_turn_end",
        },
    },
}

PIPES_EXPECTED: dict[str, Any] = {
    "schema_version": 1,
    "kind": "item",
    "id": PIPES_ID,
    "source_ref": "dmg-2024:treasure:pipes-of-haunting",
    "srd_scope": "srd-5.2.1:p234:magic-item:140",
    "automation_level": "deterministic",
    "item_type": "wondrous",
    "rarity": "uncommon",
    "charges": {"max": 3},
    "recharge": {"on": "dawn", "amount": "1d3"},
    "activation": {
        "cost": "action",
        "target": "creatures",
        "charge_cost": 1,
        "effect": {
            "mode": "save",
            "ability": "wis",
            "dc": 15,
            "range_ft": 30,
            "condition": "frightened",
            "duration_minutes": 1,
            "repeat_save": "holder_turn_end",
        },
    },
}

APPLIED_CONDITION_KEYS = [
    "type", "target_id", "condition", "source_actor_id", "feature_id",
    "duration", "save_repeat", "expires_at_minute", "turns_remaining",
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
    runtime: Dnd2024Runtime, bundle: Any, ref: str, *,
    kind: str = "wondrous", attuned: tuple[str, ...] = (),
    positions: dict[str, int] | None = None,
) -> tuple[Any, Any]:
    sheet = _reconciled(
        runtime, bundle, "stalwart_guardian",
        equipment=(_equip(ref, kind),), attuned=attuned,
    )
    ally_sheet = _reconciled(runtime, bundle, "curious_arcanist")
    engine, instance = monk_instance(runtime, sheet)
    instance.players["ally"] = {"character_name": "Mira", "character_sheet": ally_sheet}
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it35", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [
            {**goblin(position=10, hp=200), "id": "goblin-1"},
            {**goblin(position=40, hp=200), "id": "goblin-2"},
        ],
    }, SequenceRng([20, 5, 1, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    combat = ruleset_runtime.state(instance)["combat"]
    combat["positions"].update(positions or _theater_positions())
    return engine, instance


def _theater_positions() -> dict[str, int]:
    return {PLAYER: 0, ALLY: 10, GOBLIN: 20, GOBLIN2: 25}


def _canon(instance: Any) -> dict[str, Any]:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _instance_rows(instance: Any) -> dict[str, str]:
    return {
        str(row["instance_id"]): str(row.get("item_ref") or "")
        for row in instance.get_character_sheet("gm")["equipment"]
        if row.get("instance_id")
    }


def _charges(instance: Any, item_ref: str) -> int:
    rows = _instance_rows(instance)
    state = _canon(instance)["equipment"]["item_state"]
    for inst_id, item_state in state.items():
        if rows.get(inst_id) != item_ref:
            continue
        return int(item_state["charges"]["current"])
    raise AssertionError(f"no charge state for {item_ref}")


def _set_charges(instance: Any, item_ref: str, current: int) -> None:
    rows = _instance_rows(instance)
    state = _canon(instance)["equipment"]["item_state"]
    for inst_id, item_state in state.items():
        if rows.get(inst_id) == item_ref:
            item_state["charges"]["current"] = current
            return
    raise AssertionError(f"no charge state for {item_ref}")


def _activate(
    engine: Any, instance: Any, item_ref: str, *,
    target_id: str | None = None, target_ids: list[str] | None = None,
    rng_values: list[int] | None = None, extra: dict[str, Any] | None = None,
    intent_id: str = "it35-act",
) -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": _version(instance), "submitted_by": "gm",
        "actor_id": PLAYER, "item_ref": item_ref,
    }
    if target_id is not None:
        intent["target_id"] = target_id
    if target_ids is not None:
        intent["target_ids"] = target_ids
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


def _applied(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in events if e["type"] == "condition.applied"]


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


def _creatures_effect(**overrides: Any) -> dict[str, Any]:
    effect: dict[str, Any] = {
        "mode": "save", "ability": "wis", "dc": 15, "range_ft": 30,
        "condition": "frightened", "duration_minutes": 1,
        "repeat_save": "holder_turn_end",
    }
    effect.update(overrides)
    return effect


def _creatures_item(effect: dict[str, Any], target: str = "creatures") -> dict[str, Any]:
    return {
        "id": "synthetic_creatures_item", "kind": "item", "item_type": "wondrous",
        "rarity": "uncommon", "automation_level": "deterministic",
        "activation": {
            "cost": "action", "target": target, "charge_cost": 1, "effect": effect,
        },
    }


def _creatures_declaration(**overrides: Any) -> dict[str, Any]:
    norm = validate_activation_declaration(
        _creatures_item(_creatures_effect(**overrides)),
        condition_ids=["frightened"],
    )
    assert norm is not None
    return norm


def _pure(
    engine: Any, instance: Any, declaration: dict[str, Any], *,
    intent: dict[str, Any] | None = None, rng: Any | None = None,
    item_ref: str = PIPES,
) -> list[dict[str, Any]]:
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    return item_save_effect_events(
        engine, instance, combat, declaration, item_ref=item_ref, target_id=PLAYER,
        source_actor_id=PLAYER, target=actor,
        rng=rng if rng is not None else SequenceRng([]), intent=intent or {},
    )


# --------------------------------------------------------------------------
# A. Declaration vocabulary and fail-closed validation
# --------------------------------------------------------------------------


def test_vocabularies_and_key_sets() -> None:
    assert ACTIVATION_TARGETS == {"self", "ally", "creature", "area", "creatures"}
    assert SAVE_EFFECT_KEYS == {
        "ability", "dc", "condition", "duration_minutes", "repeat_save",
        "damage", "damage_type", "damage_on_success", "range_ft",
        "shape", "size_ft", "include_self",
    }
    assert ACTIVATION_SAVE_MODES == {"save"}
    assert "save" not in SUPPORTED_ACTIVATION_MODES


def test_creatures_save_declaration_normalises() -> None:
    norm = validate_activation_declaration(
        _creatures_item(_creatures_effect()), condition_ids=["frightened"],
    )
    assert norm is not None
    assert norm["cost"] == "action" and norm["target"] == "creatures"
    assert norm["charge_cost"] == 1
    assert norm["effect"] == {
        "mode": "save", "ability": "wis", "dc": 15,
        "condition": "frightened", "duration_minutes": 1,
        "repeat_save": "holder_turn_end", "range_ft": 30,
    }
    assert list(norm["effect"]) == [
        "mode", "ability", "dc", "condition", "duration_minutes",
        "repeat_save", "range_ft",
    ]


@pytest.mark.parametrize("range_ft", [1, 30, 600])
def test_creatures_range_boundaries_validate(range_ft: int) -> None:
    norm = validate_activation_declaration(
        _creatures_item(_creatures_effect(range_ft=range_ft)),
        condition_ids=["frightened"],
    )
    assert norm is not None
    assert norm["effect"]["range_ft"] == range_ft


@pytest.mark.parametrize("overrides,match", [
    pytest.param({"range_ft": None}, "range_ft must be an integer between 1 and 600", id="missing-range"),
    pytest.param({"range_ft": 0}, "range_ft must be an integer between 1 and 600", id="zero-range"),
    pytest.param({"range_ft": 601}, "range_ft must be an integer between 1 and 600", id="too-far-range"),
    pytest.param({"range_ft": True}, "range_ft must be an integer between 1 and 600", id="bool-range"),
    pytest.param({"range_ft": "30"}, "range_ft must be an integer between 1 and 600", id="str-range"),
    pytest.param({"shape": "cone"}, "shape, size_ft and include_self require target area", id="shape"),
    pytest.param({"size_ft": 30}, "shape, size_ft and include_self require target area", id="size"),
    pytest.param({"include_self": False}, "shape, size_ft and include_self require target area", id="include-self"),
    pytest.param({"duration_minutes": 2}, "duration_minutes must be 1 or 60", id="duration"),
    pytest.param(
        {"damage": "2d6", "damage_type": "nonsense"},
        "damage_type must be a damage type",
        id="damage-type",
    ),
])
def test_creatures_invalid_declarations_raise(overrides: dict[str, Any], match: str) -> None:
    effect = _creatures_effect(**overrides)
    if overrides.get("range_ft", "keep") is None:
        effect.pop("range_ft", None)
    with pytest.raises(ItemActivationError, match=match):
        validate_activation_declaration(
            _creatures_item(effect), condition_ids=["frightened"],
        )


def test_creatures_repeat_save_requires_condition() -> None:
    effect = _creatures_effect()
    for key in ("condition", "duration_minutes", "repeat_save"):
        effect.pop(key)
    effect["damage"] = "2d6"
    effect["damage_type"] = "psychic"
    effect["repeat_save"] = "holder_turn_end"
    with pytest.raises(ItemActivationError, match="repeat_save requires condition"):
        validate_activation_declaration(
            _creatures_item(effect), condition_ids=["frightened"],
        )


def test_creatures_target_only_allowed_on_save_mode() -> None:
    item = _creatures_item(_creatures_effect(), target="creatures")
    item["activation"]["effect"] = {"mode": "healing", "healing": "2d4+2"}
    with pytest.raises(ItemActivationError, match="only allowed on a save effect"):
        validate_activation_declaration(item)


def test_creatures_target_rejects_unknown_target_names() -> None:
    item = _creatures_item(_creatures_effect(), target="enemy")
    with pytest.raises(ItemActivationError, match="must be self, ally, creature, area or creatures"):
        validate_activation_declaration(item)


def test_creature_target_still_requires_range_and_forbids_creatures_only_things() -> None:
    base = _creatures_effect()
    norm = validate_activation_declaration(
        _creatures_item(base, target="creature"), condition_ids=["frightened"],
    )
    assert norm is not None and norm["target"] == "creature"
    assert norm["effect"]["range_ft"] == 30
    missing = _creatures_effect()
    missing.pop("range_ft")
    with pytest.raises(ItemActivationError, match="range_ft must be an integer between 1 and 600"):
        validate_activation_declaration(
            _creatures_item(missing, target="creature"), condition_ids=["frightened"],
        )
    with pytest.raises(ItemActivationError, match="require target area"):
        validate_activation_declaration(
            _creatures_item({**base, "shape": "cone"}, target="creature"),
            condition_ids=["frightened"],
        )


def test_self_and_area_still_reject_range_ft_with_both_creature_targets() -> None:
    with pytest.raises(ItemActivationError, match="only allowed when target is creature or creatures"):
        validate_activation_declaration(
            _creatures_item(_creatures_effect(), target="self"), condition_ids=["frightened"],
        )
    area = _creatures_effect(shape="cone", size_ft=30, include_self=False)
    with pytest.raises(ItemActivationError, match="only allowed when target is creature or creatures"):
        validate_activation_declaration(
            _creatures_item(area, target="area"), condition_ids=["frightened"],
        )


# --------------------------------------------------------------------------
# B. Item data, locales, counts
# --------------------------------------------------------------------------


def test_mace_and_pipes_item_data() -> None:
    mace = _raw_item(MACE_ID)
    pipes = _raw_item(PIPES_ID)
    assert mace == MACE_EXPECTED
    assert pipes == PIPES_EXPECTED
    for raw in (mace, pipes):
        assert "guided_choice" not in raw
        assert "weight_lb" not in raw
    assert mace["requires_attunement"] is True
    assert "requires_attunement" not in pipes
    assert mace["activation"]["charge_cost"] == 1
    assert pipes["activation"]["charge_cost"] == 1


def test_items_load_and_validate_in_both_locales(runtime, bundle) -> None:
    validate_item_declarations(bundle)
    validate_item_declarations(runtime.load_bundle("zh-CN"))
    for item_id, expected in ((MACE_ID, MACE_EXPECTED), (PIPES_ID, PIPES_EXPECTED)):
        loaded = bundle.get("item", item_id)
        assert loaded is not None
        assert all(loaded[k] == v for k, v in expected.items())
        decl = validate_activation_declaration(loaded, condition_ids=["frightened"])
        assert decl is not None and decl["target"] == "creatures"
        assert decl["effect"]["condition"] == "frightened"
        assert decl["effect"]["repeat_save"] == "holder_turn_end"


def test_new_item_locales_are_bilingual_without_manual_words() -> None:
    cjk = re.compile(r"[\u4e00-\u9fff]")
    expected_names = {MACE_ID: ("Mace of Terror", "恐怖钉头锤"), PIPES_ID: ("Pipes of Haunting", "萦绕风笛")}
    for item_id, (en_name, zh_name) in expected_names.items():
        en = _locale_fields("en", item_id)
        zh = _locale_fields("zh-CN", item_id)
        assert set(en) == {"name", "description"}
        assert set(zh) == {"name", "description"}
        assert en["name"] == en_name and zh["name"] == zh_name
        assert not cjk.search(en["name"] + en["description"])
        assert cjk.search(zh["name"]) and cjk.search(zh["description"])
        assert en["description"] != zh["description"]
        for desc in (en["description"], zh["description"]):
            assert "30" in desc and "15" in desc and "1d3" in desc and "1" in desc
        for forbidden in ("by hand", "manual", "guided", "手工"):
            assert forbidden not in en["description"].lower()
            assert forbidden not in zh["description"]


def test_counts_and_srd_coverage_after_it35(runtime, bundle) -> None:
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
    assert MACE_ID not in I0B_IDS and PIPES_ID not in I0B_IDS
    covered = {
        int(str(i["srd_scope"]).rsplit(":", 1)[1])
        for i in items if ":magic-item:" in str(i.get("srd_scope") or "")
    }
    assert len(covered) == 199
    assert {71, 102, 116, 140, 189} <= covered
    for item_id in (MACE_ID, PIPES_ID):
        item = bundle.get("item", item_id)
        assert item["automation_level"] == "deterministic"
        assert "guided_choice" not in item


# --------------------------------------------------------------------------
# C. Pure settlement: chosen creatures in intent order
# --------------------------------------------------------------------------


def test_pure_creatures_follow_intent_order(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    first = _pure(engine, instance, decl, intent={"target_ids": [GOBLIN2, GOBLIN]},
                  rng=SequenceRng([1, 1]))
    assert [e["type"] for e in first] == [
        "check.resolved", "condition.applied",
        "check.resolved", "condition.applied",
    ]
    assert [c["actor_id"] for c in _checks(first)] == [GOBLIN2, GOBLIN]
    assert [e["target_id"] for e in _applied(first)] == [GOBLIN2, GOBLIN]
    assert [c["success"] for c in _checks(first)] == [False, False]

    second = _pure(engine, instance, decl, intent={"target_ids": [GOBLIN, GOBLIN2]},
                   rng=SequenceRng([20, 20]))
    assert [c["actor_id"] for c in _checks(second)] == [GOBLIN, GOBLIN2]
    assert [c["success"] for c in _checks(second)] == [True, True]
    assert not _applied(second)


def test_pure_creature_check_and_repeat_save_condition_shape(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    now_minute = world_minutes(instance)
    events = _pure(engine, instance, decl, intent={"target_ids": [GOBLIN]},
                   rng=SequenceRng([1]))
    assert [e["type"] for e in events] == ["check.resolved", "condition.applied"]
    check = events[0]
    assert check["actor_id"] == GOBLIN and check["source_actor_id"] == PLAYER
    assert check["ability"] == "wis" and check["target"] == 15
    assert check["success"] is False
    assert check.get("against_spell") in (None, False)
    applied = events[1]
    assert list(applied) == APPLIED_CONDITION_KEYS
    assert applied["target_id"] == GOBLIN
    assert applied["condition"] == "frightened"
    assert applied["duration"] == "one_minute"
    assert applied["expires_at_minute"] == now_minute + 1
    assert applied["turns_remaining"] == 10
    assert applied["source_actor_id"] == PLAYER
    assert applied["feature_id"] == PIPES
    assert applied["save_repeat"] == {"ability": "wis", "dc": 15, "at": "holder_turn_end"}


def test_pure_success_only_rolls_check_and_applies_nothing(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    events = _pure(engine, instance, decl, intent={"target_ids": [GOBLIN]},
                   rng=SequenceRng([20]))
    assert [e["type"] for e in events] == ["check.resolved"]
    assert events[0]["success"] is True
    assert not any(e["type"] == "resource.changed" for e in events)


def test_pure_empty_targets_return_empty_without_rolling(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    for intent in ({}, {"target_ids": []}):
        counting = _CountingRng([])
        events = _pure(engine, instance, decl, intent=intent, rng=counting)
        assert events == []
        assert counting.calls == 0


def test_pure_duplicate_targets_settle_only_once(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    counting = _CountingRng([1])
    events = _pure(engine, instance, decl, intent={"target_ids": [GOBLIN, GOBLIN]}, rng=counting)
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN]
    assert [e["target_id"] for e in _applied(events)] == [GOBLIN]
    assert counting.calls == 1


def test_pure_single_target_id_is_read_as_one_creature(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    events = _pure(engine, instance, decl, intent={"target_id": GOBLIN}, rng=SequenceRng([1]))
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN]
    assert [e["target_id"] for e in _applied(events)] == [GOBLIN]


def test_pure_condition_immunity_blocks_one_target_and_continues(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    decl = _creatures_declaration()
    original = engine._condition_immunity_blocker

    def fake_blocker(_inst, _combat, target, code):
        if code == "frightened" and target.get("actor_id") == GOBLIN:
            return {"scope": "feature", "feature_id": "feature:synthetic_immunity"}
        return original(_inst, _combat, target, code)

    engine._condition_immunity_blocker = fake_blocker
    try:
        events = _pure(
            engine, instance, decl,
            intent={"target_ids": [GOBLIN, GOBLIN2]}, rng=SequenceRng([1, 1]),
        )
    finally:
        engine._condition_immunity_blocker = original
    checks = {c["actor_id"]: c for c in _checks(events)}
    assert checks[GOBLIN]["blocked_condition"] == "frightened"
    assert checks[GOBLIN]["blocked_by_feature"] == {
        "feature_id": "feature:synthetic_immunity",
    }
    assert checks[GOBLIN2]["success"] is False
    applied = _applied(events)
    assert [e["target_id"] for e in applied] == [GOBLIN2]


# --------------------------------------------------------------------------
# D. Combat end-to-end (theater)
# --------------------------------------------------------------------------


def test_theater_pipes_end_to_end_spends_charge_and_frightens_failed_targets(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    now_minute = world_minutes(instance)
    assert _charges(instance, PIPES) == 3

    resolved = _activate(
        engine, instance, PIPES, target_ids=[GOBLIN, ALLY], rng_values=[1, 20, 1],
    )
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _types(events) == [
        "dnd2024.action.spent", "dnd2024.item.charge_spent",
        "check.resolved", "condition.applied", "check.resolved",
        "dnd2024.item.activated",
    ]
    spent = next(e for e in events if e["type"] == "dnd2024.item.charge_spent")
    assert spent["item_ref"] == PIPES and spent["amount"] == 1
    activated = next(e for e in events if e["type"] == "dnd2024.item.activated")
    assert activated["target_id"] == PLAYER and activated["actor_id"] == PLAYER
    assert activated["item_ref"] == PIPES and activated["cost"] == "action"

    checks = _checks(events)
    assert [c["actor_id"] for c in checks] == [GOBLIN, ALLY]
    assert [c["success"] for c in checks] == [False, True]
    for check in checks:
        assert check["ability"] == "wis" and check["target"] == 15
        assert check["source_actor_id"] == PLAYER
        assert check.get("against_spell") in (None, False)
    applied = _applied(events)
    assert [e["target_id"] for e in applied] == [GOBLIN]
    assert list(applied[0]) == APPLIED_CONDITION_KEYS
    assert applied[0]["condition"] == "frightened"
    assert applied[0]["duration"] == "one_minute"
    assert applied[0]["feature_id"] == PIPES
    assert applied[0]["source_actor_id"] == PLAYER
    assert applied[0]["turns_remaining"] == 10
    assert applied[0]["expires_at_minute"] == now_minute + 1
    assert applied[0]["save_repeat"] == {"ability": "wis", "dc": 15, "at": "holder_turn_end"}

    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    assert _charges(instance, PIPES) == 2
    assert "frightened" in _combat_conditions(engine, instance, GOBLIN)
    assert "frightened" not in _combat_conditions(engine, instance, ALLY)
    assert "frightened" not in _combat_conditions(engine, instance, GOBLIN2)
    assert "frightened" not in _combat_conditions(engine, instance, PLAYER)


def test_theater_mace_requires_attunement_then_works(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, MACE, kind="weapon", attuned=())
    _advance_to(engine, instance, PLAYER)
    refused = _activate(engine, instance, MACE, target_ids=[GOBLIN], rng_values=[1])
    assert refused["ok"] is False
    assert "item requires attunement" in str(refused.get("error"))
    assert _charges(instance, MACE) == 3
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1

    engine2, instance2 = _theater_fight(runtime, bundle, MACE, kind="weapon", attuned=(MACE,))
    _advance_to(engine2, instance2, PLAYER)
    resolved = _activate(engine2, instance2, MACE, target_ids=[GOBLIN, GOBLIN2], rng_values=[1, 20])
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert _types(events) == [
        "dnd2024.action.spent", "dnd2024.item.charge_spent",
        "check.resolved", "condition.applied", "check.resolved",
        "dnd2024.item.activated",
    ]
    assert [c["actor_id"] for c in _checks(events)] == [GOBLIN, GOBLIN2]
    assert [c["success"] for c in _checks(events)] == [False, True]
    applied = _applied(events)
    assert len(applied) == 1 and applied[0]["feature_id"] == MACE
    assert applied[0]["condition"] == "frightened"
    assert engine2.apply_batch(instance2, resolved["event_batch"])["applied"] is True
    assert _charges(instance2, MACE) == 2
    assert "frightened" in _combat_conditions(engine2, instance2, GOBLIN)
    assert "frightened" not in _combat_conditions(engine2, instance2, GOBLIN2)


@pytest.mark.parametrize("extra,match", [
    pytest.param({}, "requires at least one target", id="no-target"),
    pytest.param({"target_ids": []}, "requires at least one target", id="empty-targets"),
    pytest.param({"target_ids": [""]}, "non-empty actor ids", id="blank-id"),
    pytest.param({"target_ids": [GOBLIN, GOBLIN]}, "can be chosen only once", id="duplicate"),
    pytest.param(
        {"target_id": GOBLIN, "target_ids": [GOBLIN]},
        "save action takes target_ids or target_id, not both",
        id="both-keys",
    ),
])
def test_theater_rejects_bad_target_lists(
    runtime, bundle, extra: dict[str, Any], match: str,
) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    resolved = _activate(engine, instance, PIPES, rng_values=[1, 1], extra=extra)
    assert resolved["ok"] is False
    assert match in str(resolved.get("error"))
    economy = ruleset_runtime.state(instance)["combat"]["economy"]
    assert economy["action"] == 1
    assert _charges(instance, PIPES) == 3


def test_theater_rejects_out_of_range_and_dead_targets(runtime, bundle) -> None:
    positions = {PLAYER: 0, ALLY: 10, GOBLIN: 20, GOBLIN2: 40}
    engine, instance = _theater_fight(runtime, bundle, PIPES, positions=positions)
    _advance_to(engine, instance, PLAYER)
    far = _activate(engine, instance, PIPES, target_ids=[GOBLIN, GOBLIN2], rng_values=[1, 1])
    assert far["ok"] is False
    assert "out of range" in str(far.get("error"))
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1
    assert _charges(instance, PIPES) == 3

    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["dead"] = {}
    dead = _activate(engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1])
    assert dead["ok"] is False
    assert "dead" in str(dead.get("error"))
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1
    assert _charges(instance, PIPES) == 3


def test_theater_rejects_invisible_creature_target(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    combat = ruleset_runtime.state(instance)["combat"]
    combat["enemies"]["goblin-1"].setdefault("conditions", {})["invisible"] = {"source": "test"}
    hidden = _activate(engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1])
    assert hidden["ok"] is False
    assert "cannot see" in str(hidden.get("error"))
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1
    assert _charges(instance, PIPES) == 3


@pytest.mark.parametrize("extra,match", [
    pytest.param({"area_origin": {"x": 1, "y": 1}}, "takes no area placement", id="area-origin"),
    pytest.param({"direction_deg": 0.0}, "takes no area placement", id="direction"),
    pytest.param({"wall_side": "left"}, "takes no wall side", id="wall-side"),
])
def test_theater_rejects_area_fields_on_creatures(
    runtime, bundle, extra: dict[str, Any], match: str,
) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    resolved = _activate(
        engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1], extra=extra,
    )
    assert resolved["ok"] is False
    assert match in str(resolved.get("error"))
    assert ruleset_runtime.state(instance)["combat"]["economy"]["action"] == 1
    assert _charges(instance, PIPES) == 3


def test_theater_creatures_accept_single_target_id(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    resolved = _activate(engine, instance, PIPES, target_id=GOBLIN, rng_values=[1])
    assert resolved["ok"] is True, resolved
    assert [c["actor_id"] for c in _checks(resolved["event_batch"]["events"])] == [GOBLIN]


def test_theater_creatures_can_choose_the_user_itself(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    resolved = _activate(engine, instance, PIPES, target_ids=[PLAYER], rng_values=[1])
    assert resolved["ok"] is True, resolved
    events = resolved["event_batch"]["events"]
    assert [c["actor_id"] for c in _checks(events)] == [PLAYER]
    assert [e["target_id"] for e in _applied(events)] == [PLAYER]


def test_theater_repeat_save_removes_frightened_on_success(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    first = _activate(engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1])
    assert first["ok"] is True, first
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True

    end_player = engine.resolve_intent(instance, {
        "intent_id": "end-p", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": PLAYER,
    }, SequenceRng([20]))
    assert end_player["ok"], end_player
    assert engine.apply_batch(instance, end_player["event_batch"])["applied"] is True
    assert ruleset_runtime.state(instance)["combat"]["economy"]["actor_id"] == GOBLIN

    goblin_end = engine.resolve_intent(instance, {
        "intent_id": "end-g", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": GOBLIN,
    }, SequenceRng([20]))
    assert goblin_end["ok"], goblin_end
    events = goblin_end["event_batch"]["events"]
    assert engine.apply_batch(instance, goblin_end["event_batch"])["applied"] is True
    repeat_checks = [e for e in events if e.get("repeat_save")]
    assert len(repeat_checks) == 1 and repeat_checks[0]["success"] is True
    removed = [e for e in events if e["type"] == "condition.removed" and e["condition"] == "frightened"]
    assert len(removed) == 1 and removed[0]["reason"] == "save_repeat"
    assert "frightened" not in _combat_conditions(engine, instance, GOBLIN)


def test_theater_repeat_save_failure_keeps_frightened(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    first = _activate(engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1])
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True
    end_player = engine.resolve_intent(instance, {
        "intent_id": "end-p2", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": PLAYER,
    }, SequenceRng([20]))
    assert engine.apply_batch(instance, end_player["event_batch"])["applied"] is True
    goblin_end = engine.resolve_intent(instance, {
        "intent_id": "end-g2", "type": "end_turn", "expected_version": _version(instance),
        "submitted_by": "gm", "actor_id": GOBLIN,
    }, SequenceRng([1]))
    events = goblin_end["event_batch"]["events"]
    assert engine.apply_batch(instance, goblin_end["event_batch"])["applied"] is True
    repeat_checks = [e for e in events if e.get("repeat_save")]
    assert len(repeat_checks) == 1 and repeat_checks[0]["success"] is False
    assert "frightened" in _combat_conditions(engine, instance, GOBLIN)


def test_theater_accounting_blocks_second_use_and_zero_charges(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine, instance, PLAYER)
    first = _activate(engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1])
    assert first["ok"] is True
    assert engine.apply_batch(instance, first["event_batch"])["applied"] is True

    second = _activate(
        engine, instance, PIPES, target_ids=[GOBLIN], rng_values=[1], intent_id="it35-act2",
    )
    assert second["ok"] is False
    assert "action" in str(second.get("error")) and "spent" in str(second.get("error"))
    assert _charges(instance, PIPES) == 2

    engine2, instance2 = _theater_fight(runtime, bundle, PIPES)
    _advance_to(engine2, instance2, PLAYER)
    _set_charges(instance2, PIPES, 0)
    zero = _activate(engine2, instance2, PIPES, target_ids=[GOBLIN], rng_values=[1])
    assert zero["ok"] is False
    assert "charge" in str(zero.get("error")).lower()
    assert _charges(instance2, PIPES) == 0
    assert ruleset_runtime.state(instance2)["combat"]["economy"]["action"] == 1


@pytest.mark.parametrize("ref,kind,attuned", [
    pytest.param(PIPES, "wondrous", (), id="pipes"),
    pytest.param(MACE, "weapon", (MACE,), id="mace"),
])
def test_theater_dock_row_exposes_creatures_target_and_enemy_candidates(
    runtime, bundle, ref: str, kind: str, attuned: tuple[str, ...],
) -> None:
    engine, instance = _theater_fight(runtime, bundle, ref, kind=kind, attuned=attuned)
    _advance_to(engine, instance, PLAYER)
    rows = [
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    ]
    dock = next(
        row for row in rows if any(item["item_ref"] == ref for item in row.get("items", []))
    )
    items = [item for item in dock["items"] if item["item_ref"] == ref]
    assert len(items) == 1
    assert items[0]["target"] == "creatures"
    assert items[0]["cost"] == "action"
    assert items[0]["range_ft"] == 30
    targets = {t["actor_id"] for t in dock.get("targets", [])}
    assert {PLAYER, ALLY, GOBLIN, GOBLIN2} <= targets


# --------------------------------------------------------------------------
# E. Exploration refusal
# --------------------------------------------------------------------------


@pytest.mark.parametrize("ref", [PIPES, MACE])
def test_exploration_hides_and_refuses_new_items(runtime, bundle, ref: str) -> None:
    engine = Dnd2024ExplorationEngine(bundle, "en")
    inst = _exploration_party(runtime, equip=(), carrying={ref: 1}, attuned=False)
    canon = inst.get_character_sheet("gm")["ruleset_character"]
    offered = {
        row["item_ref"] for row in available_activation_items(engine, inst, PLAYER, canon)
    }
    assert ref not in offered
    before_inventory = copy.deepcopy(inst.get_character_sheet("gm").get("inventory"))
    resolved = engine.resolve_intent(inst, {
        "intent_id": "exp-it35", "type": "exploration.activate_item",
        "expected_version": int(ruleset_runtime.read_state(inst).get("version", 0) or 0),
        "submitted_by": "gm", "actor_id": PLAYER, "item_ref": ref,
    }, SequenceRng([]))
    assert resolved["ok"] is False
    assert "exploration-safe activation effect" in str(resolved.get("error"))
    assert inst.get_character_sheet("gm").get("inventory") == before_inventory


# --------------------------------------------------------------------------
# F. Direct validation helper checks (wall/cover/visibility gates)
# --------------------------------------------------------------------------


def test_validate_item_save_target_creatures_wall_and_cover(monkeypatch) -> None:
    from src.rulesets.dnd2024.combat import item_save_effects as ise

    decl = validate_activation_declaration(_creatures_item(_creatures_effect()))
    assert decl is not None

    class _StubEngine:
        def _actor_view(self, *_a, **_k):
            return {"actor_id": GOBLIN, "kind": "enemy", "side": "hostile", "conditions": {}}

        def _require_range(self, *_a, **_k):
            raise AssertionError("range checked before wall returned")

    actor = {"actor_id": PLAYER}
    monkeypatch.setattr(ise, "wall_cover_row", lambda *_a, **_k: {"type": "wall"})
    with pytest.raises(CombatIntentError, match="a wall blocks the line"):
        validate_item_save_target(
            _StubEngine(), None, {}, actor, decl, target_id=PLAYER,
            explicit_target=False, intent={"target_ids": [GOBLIN]},
        )

    monkeypatch.setattr(ise, "wall_cover_row", lambda *_a, **_k: None)
    monkeypatch.setattr(ise, "swallow_total_cover_row", lambda *_a, **_k: {"id": "swallow"})
    with pytest.raises(CombatIntentError, match="Total Cover blocks"):
        validate_item_save_target(
            _StubEngine(), None, {}, actor, decl, target_id=PLAYER,
            explicit_target=False, intent={"target_ids": [GOBLIN]},
        )


def test_validate_item_save_target_creatures_rejects_unknown_actor(runtime, bundle) -> None:
    engine, instance = _theater_fight(runtime, bundle, PIPES)
    combat = ruleset_runtime.state(instance)["combat"]
    actor = engine._actor_view(instance, combat, PLAYER)
    decl = _creatures_declaration()
    with pytest.raises(CombatIntentError):
        validate_item_save_target(
            engine, instance, combat, actor, decl, target_id=PLAYER,
            explicit_target=False, intent={"target_ids": ["enemy:nobody"]},
        )
