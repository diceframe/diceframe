"""IT-14: timed ability setting from item activation (``activation.effect.mode = "set_ability"``).

One B-bucket row (Potion of Giant Strength, #150) expands into six variants
(hill 21, frost/stone 23, fire 25, cloud 27, storm 29) for one hour.  The
mechanism is the timed twin of the attuned belts' ``worn.mode = "set_ability"``:
both feed the same ``effective_abilities`` max rule, the potion just carries
the score on a condition meta instead of an equipped item.

The tests pin the load boundary, the event shape and key order, both engines'
activation paths, the coexistence/expiry rules against a worn belt, and the two
sheet-derived refresh hooks (exploration and combat).
"""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass

import pytest

from dnd2024_monk_common import SequenceRng, goblin, monk_instance
from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.engine.world_events import advance_world_time
from src.engine.world_state import clock_from_minutes, ensure_world_state
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.worn import (
    condition_set_ability,
    effective_abilities,
    normalise_set_ability,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from test_dnd2024_worn_defense import _view

HILL = "item:potion_of_giant_strength_hill"
CLOUD = "item:potion_of_giant_strength_cloud"
FROST = "item:potion_of_giant_strength_frost"
STONE = "item:potion_of_giant_strength_stone"
BELT_HILL = "item:belt_of_giant_strength_hill"
BELT_STORM = "item:belt_of_giant_strength_storm"
HEALING = "item:potion_of_healing"
GIANTS = {
    "hill": (21, "uncommon", "Hill", "丘陵巨人"),
    "frost": (23, "rare", "Frost", "霜巨人"),
    "stone": (23, "rare", "Stone", "石巨人"),
    "fire": (25, "rare", "Fire", "火巨人"),
    "cloud": (27, "very_rare", "Cloud", "云巨人"),
    "storm": (29, "legendary", "Storm", "风暴巨人"),
}


@dataclass
class _Rng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


class _ItemPatchedBundle:
    """Patch one item row while keeping the real catalogs."""

    def __init__(self, bundle, item_id: str, item: dict) -> None:
        self._bundle = bundle
        self._item_id = item_id
        self._item = item

    def get(self, kind: str, entity_id: str = ""):
        if kind == "item" and entity_id == self._item_id:
            return copy.deepcopy(self._item)
        return self._bundle.get(kind, entity_id)

    def list(self, kind: str):
        rows = self._bundle.list(kind)
        if kind != "item":
            return rows
        return [
            copy.deepcopy(self._item)
            if str(row.get("id") or "") == self._item_id else row
            for row in rows
        ]

    def __getattr__(self, name: str):
        return getattr(self._bundle, name)


def _reconcile(runtime: Dnd2024Runtime, sheet: dict) -> None:
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        sheet, frozenset({"equipment"}),
    )


def _sheet(
    runtime: Dnd2024Runtime, preset_id: str = "stalwart_guardian", *,
    equipment=(), inventory=None, attuned=(), str_override: int | None = None,
) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "IT14 Hero"},
    )
    if str_override is not None:
        sheet["ruleset_character"]["abilities"]["str"] = str_override
    sheet["equipment"] = [
        {"name": ref.removeprefix("item:"), "item_ref": ref} for ref in equipment
    ]
    sheet["inventory"] = [
        {
            "name": ref.removeprefix("item:"), "item_ref": ref,
            "type": "gear", "qty": qty,
        }
        for ref, qty in (inventory or {}).items()
    ]
    sheet["ruleset_character"]["attunement"] = {"refs": list(attuned)}
    _reconcile(runtime, sheet)
    return sheet


def _instance(runtime: Dnd2024Runtime, sheet: dict):
    _engine, instance = monk_instance(runtime, sheet)
    return instance


def _canonical(instance) -> dict:
    return instance.get_character_sheet("gm")["ruleset_character"]


def _conditions(instance) -> dict:
    return _canonical(instance).setdefault("conditions", {})


def _at(instance, minute: int) -> None:
    state = ensure_world_state(None)
    state["clock"] = clock_from_minutes(minute)
    instance.world_state = state


def _exploration(runtime: Dnd2024Runtime) -> Dnd2024ExplorationEngine:
    return Dnd2024ExplorationEngine(runtime.load_bundle("en"), "en")


def _activate(
    exploration: Dnd2024ExplorationEngine, instance, item_ref: str, *,
    intent_id: str = "it14-activate", target: str = "player:gm",
) -> dict:
    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    return exploration.resolve_intent(instance, {
        "intent_id": intent_id,
        "type": "exploration.activate_item",
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "target_id": target,
        "item_ref": item_ref,
    }, _Rng([]))


def _applied(exploration: Dnd2024ExplorationEngine, instance, result: dict) -> None:
    assert result["ok"] is True, result
    assert exploration.apply_batch(instance, result["event_batch"])["applied"] is True


def _event(result: dict, kind: str) -> dict:
    events = [
        event for event in result["event_batch"]["events"]
        if event["type"] == kind
    ]
    assert len(events) == 1, result["event_batch"]["events"]
    return events[0]


def _kinds(result: dict) -> list[str]:
    return [
        event["type"] for event in result["event_batch"]["events"]
        if event["type"] != "intent.submitted"
    ]


def _start_combat(engine, instance) -> None:
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it14", "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "enemies": [goblin()],
    }, SequenceRng([20, 1]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True


def _current_actor(instance) -> str:
    state = ruleset_runtime.state(instance)["combat"]
    return str((state.get("economy") or {}).get("actor_id") or "")


def _to_turn(engine, instance, actor_id: str) -> None:
    for attempt in range(4):
        current = _current_actor(instance)
        if current == actor_id:
            return
        assert current, ruleset_runtime.state(instance)["combat"]
        submitted = "gm" if current.startswith("enemy:") else current.split(":", 1)[1]
        result = engine.resolve_intent(instance, {
            "intent_id": f"yield-{attempt}", "type": "end_turn",
            "expected_version": int(ruleset_runtime.state(instance)["version"]),
            "submitted_by": submitted, "actor_id": current,
        }, _Rng([]))
        assert result["ok"] is True, result
        assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    raise AssertionError(f"could not reach {actor_id}")


# --------------------------------------------------------------------------
# 1. Packaged data and load boundary
# --------------------------------------------------------------------------


def test_six_packaged_potions_declare_the_it14_shape(runtime) -> None:
    bundle = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    for tier, (score, rarity, en_giant, zh_giant) in GIANTS.items():
        item_id = f"potion_of_giant_strength_{tier}"
        item = bundle.get("item", item_id)
        assert item["automation_level"] == "deterministic"
        assert item["item_type"] == "potion"
        assert item["rarity"] == rarity
        assert "requires_attunement" not in item
        assert item["consumable"] is True
        assert item["source_ref"] == f"dmg-2024:treasure:potion-of-giant-strength:{tier}"
        assert item["srd_scope"] == "srd-5.2.1:p235:magic-item:150"
        assert item["name"] == f"Potion of Giant Strength ({en_giant})"
        assert zh.get("item", item_id)["name"] == f"巨人力量药水（{zh_giant}）"
        declaration = validate_activation_declaration(item)
        assert declaration is not None
        assert declaration["cost"] == "bonus_action"
        assert declaration["target"] == "self"
        assert declaration["effect"] == {
            "mode": "set_ability", "ability": "str", "score": score,
            "duration_minutes": 60,
        }
        assert list(declaration["effect"]) == [
            "mode", "ability", "score", "duration_minutes",
        ]


def test_set_ability_effect_accepts_all_six_abilities() -> None:
    for ability in ("str", "dex", "con", "int", "wis", "cha"):
        declaration = validate_activation_declaration({
            "kind": "item", "item_type": "potion",
            "activation": {
                "cost": "bonus_action", "target": "self",
                "effect": {
                    "mode": "set_ability", "ability": ability,
                    "score": 19, "duration_minutes": 1,
                },
            },
        })
        assert declaration is not None
        assert declaration["effect"]["ability"] == ability


def test_shared_set_ability_boundary_agrees_for_both_carriers() -> None:
    assert normalise_set_ability("str", 21, where="worn") == ("str", 21)
    for ability, score, needle in (
        ("luck", 21, "unknown ability"),
        (None, 21, "unknown ability"),
        ("str", 0, "between 1 and 30"),
        ("str", 31, "between 1 and 30"),
        ("str", True, "between 1 and 30"),
        ("str", "21", "between 1 and 30"),
    ):
        with pytest.raises(ValueError) as caught:
            normalise_set_ability(ability, score, where="worn")
        assert needle in str(caught.value)


@pytest.mark.parametrize(
    ("effect", "needle"),
    [
        (
            {"mode": "set_ability", "ability": "str", "score": 21},
            "must declare exactly the payload",
        ),
        (
            {"mode": "set_ability", "ability": "str", "duration_minutes": 60},
            "must declare exactly the payload",
        ),
        (
            {"mode": "set_ability", "score": 21, "duration_minutes": 60},
            "must declare exactly the payload",
        ),
        (
            {"mode": "set_ability", "ability": "luck", "score": 21, "duration_minutes": 60},
            "unknown ability",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": 0, "duration_minutes": 60},
            "between 1 and 30",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": 31, "duration_minutes": 60},
            "between 1 and 30",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": True, "duration_minutes": 60},
            "between 1 and 30",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": 21, "duration_minutes": 0},
            "duration_minutes",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": 21, "duration_minutes": True},
            "duration_minutes",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": 21, "duration_minutes": "60"},
            "duration_minutes",
        ),
        (
            {"mode": "set_ability", "ability": "str", "score": 21,
             "duration_minutes": 60, "healing": "1d4"},
            "unknown activation.effect field",
        ),
    ],
)
def test_malformed_set_ability_effects_are_refused(effect: dict, needle: str) -> None:
    item = {
        "kind": "item", "item_type": "potion",
        "activation": {"cost": "bonus_action", "target": "self", "effect": effect},
    }
    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert needle in str(caught.value)


def test_unknown_worn_ability_messages_stay_unchanged(runtime) -> None:
    bundle = runtime.load_bundle("en")
    item = copy.deepcopy(bundle.get("item", "belt_of_giant_strength_hill"))
    item["worn"] = [{"mode": "set_ability", "ability": "luck", "score": 21}]
    patched = _ItemPatchedBundle(bundle, "belt_of_giant_strength_hill", item)
    with pytest.raises(ItemActivationError) as caught:
        validate_item_declarations(patched)
    assert "unknown ability: 'luck'" in str(caught.value)


# --------------------------------------------------------------------------
# 2. Aggregation helper and coexistence with worn items
# --------------------------------------------------------------------------


def test_condition_set_ability_takes_the_highest_and_skips_bad_rows() -> None:
    conditions = {
        "set_ability_str_21": {"set_ability": {"str": 21}},
        "set_ability_str_27": {"set_ability": {"str": 27}},
        "broken": {"set_ability": {"luck": 30, "str": 99, "dex": True}},
        "unrelated": {"expires_at_minute": 90},
    }
    assert condition_set_ability(conditions) == {"str": 27}
    assert condition_set_ability(None) == {}
    assert condition_set_ability({"x": "not-a-mapping"}) == {}


def test_potion_and_belt_share_one_max_rule() -> None:
    base = {"str": 10}
    assert effective_abilities(
        effective_abilities(base, {"str": 21}), {"str": 27},
    )["str"] == 27
    assert effective_abilities(
        effective_abilities(base, {"str": 29}), {"str": 21},
    )["str"] == 29
    assert effective_abilities(
        effective_abilities({"str": 25}, {"str": 21}), {"str": 21},
    )["str"] == 25


# --------------------------------------------------------------------------
# 3. Exploration activation: event shape, derived refresh, expiry
# --------------------------------------------------------------------------


def test_drinking_giant_strength_in_exploration_stamps_the_timed_condition(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)

    result = _activate(exploration, instance, HILL)

    assert _kinds(result) == [
        "dnd2024.item.consumed", "condition.applied", "dnd2024.item.activated",
    ]
    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "set_ability", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "set_ability_str_21"
    assert applied["duration_minutes"] == 60
    assert applied["expires_at_minute"] == 90
    assert applied["set_ability"] == {"str": 21}
    assert applied["source_actor_id"] == "player:gm"
    assert applied["item_ref"] == HILL

    _applied(exploration, instance, result)
    stored = _conditions(instance)["set_ability_str_21"]
    assert stored["expires_at_minute"] == 90
    assert stored["set_ability"] == {"str": 21}
    assert stored["item_ref"] == HILL
    assert instance.get_character_sheet("gm")["inventory"] == []


def test_drinking_giant_strength_lifts_derived_numbers_without_rewriting_canonical(runtime) -> None:
    bare = _sheet(runtime)
    bare_character = bare["ruleset_character"]
    base_str = bare_character["abilities"]["str"]
    assert base_str < 21
    before_save = bare_character["derived"]["saving_throws"]["str"]
    before_athletics = bare_character["derived"]["skill_values"]["athletics"]

    sheet = _sheet(runtime, inventory={HILL: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))

    character = _canonical(instance)
    after_save = character["derived"]["saving_throws"]["str"]
    after_athletics = character["derived"]["skill_values"]["athletics"]
    delta = (21 // 2 - 5) - (base_str // 2 - 5)
    assert delta > 0
    assert character["abilities"]["str"] == base_str
    assert after_save == before_save + delta
    assert after_athletics == before_athletics + delta
    assert character["derived"]["long_jump_ft"] == 21


def test_giant_strength_expires_after_one_hour_and_restores_derived(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1, HEALING: 2})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    baseline = _canonical(instance)["derived"]["saving_throws"]["str"]
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))
    assert _canonical(instance)["derived"]["saving_throws"]["str"] != baseline

    advance_world_time(instance, 60)
    result = _activate(
        exploration, instance, HEALING, intent_id="trigger-expiry",
    )
    assert _kinds(result)[0] == "condition.removed"
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
    )
    assert removal["condition"] == "set_ability_str_21"
    assert removal["reason"] == "duration expired"
    _applied(exploration, instance, result)
    assert "set_ability_str_21" not in _conditions(instance)
    assert _canonical(instance)["derived"]["saving_throws"]["str"] == baseline


def test_two_tiers_coexist_and_expire_independently(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1, CLOUD: 1, HEALING: 2})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))

    advance_world_time(instance, 10)
    _applied(exploration, instance, _activate(
        exploration, instance, CLOUD, intent_id="drink-cloud",
    ))
    assert set(_conditions(instance)) >= {"set_ability_str_21", "set_ability_str_27"}
    assert _canonical(instance)["derived"]["long_jump_ft"] == 27

    # 先喝的山丘药水先到期：云巨人药水仍在，力量仍是 27。
    advance_world_time(instance, 50)
    _applied(exploration, instance, _activate(
        exploration, instance, HEALING, intent_id="after-hill",
    ))
    assert "set_ability_str_21" not in _conditions(instance)
    assert "set_ability_str_27" in _conditions(instance)
    assert _canonical(instance)["derived"]["long_jump_ft"] == 27

    advance_world_time(instance, 10)
    _applied(exploration, instance, _activate(
        exploration, instance, HEALING, intent_id="after-cloud",
    ))
    assert "set_ability_str_27" not in _conditions(instance)
    assert _canonical(instance)["derived"]["long_jump_ft"] == 17


def test_a_stronger_character_keeps_their_score_and_derived(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1}, str_override=25)
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    before_save = _canonical(instance)["derived"]["saving_throws"]["str"]
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))

    character = _canonical(instance)
    assert character["abilities"]["str"] == 25
    assert character["derived"]["saving_throws"]["str"] == before_save
    assert character["derived"]["long_jump_ft"] == 25


def test_belt_and_potion_take_the_higher_score_and_revert_to_the_belt(runtime) -> None:
    sheet = _sheet(
        runtime, equipment=(BELT_HILL,), attuned=(BELT_HILL,),
        inventory={CLOUD: 1, HEALING: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    assert _canonical(instance)["derived"]["long_jump_ft"] == 21

    _applied(exploration, instance, _activate(exploration, instance, CLOUD))
    assert _canonical(instance)["derived"]["long_jump_ft"] == 27

    advance_world_time(instance, 60)
    result = _activate(exploration, instance, HEALING, intent_id="trigger-belt-revert")
    _applied(exploration, instance, result)
    assert "set_ability_str_27" not in _conditions(instance)
    assert _canonical(instance)["derived"]["long_jump_ft"] == 21


def test_storm_belt_outranks_a_hill_potion(runtime) -> None:
    sheet = _sheet(
        runtime, equipment=(BELT_STORM,), attuned=(BELT_STORM,),
        inventory={HILL: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    before = _canonical(instance)["derived"]["long_jump_ft"]
    assert before == 29
    _applied(exploration, instance, _activate(exploration, instance, HILL))
    assert _canonical(instance)["derived"]["long_jump_ft"] == 29


# --------------------------------------------------------------------------
# 4. Combat activation and combat view
# --------------------------------------------------------------------------


def test_combat_activation_produces_the_same_event_and_lifts_the_view(runtime) -> None:
    sheet = _sheet(runtime, inventory={CLOUD: 1})
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")

    result = engine.resolve_intent(instance, {
        "intent_id": "drink-in-combat", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:gm", "item_ref": CLOUD,
    }, _Rng([]))

    assert result["ok"] is True, result
    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "set_ability", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "set_ability_str_27"
    assert applied["set_ability"] == {"str": 27}
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True

    view = _view(engine, instance)
    assert view["abilities"]["str"] == 27
    # 角色卡派生也在批次里刷新（不靠下次换装）。
    sheet_state = _canonical(instance)
    assert sheet_state["abilities"]["str"] == 17
    assert sheet_state["derived"]["long_jump_ft"] == 27


def test_potion_appears_in_both_action_docks(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1})
    instance = _instance(runtime, sheet)
    exploration = _exploration(runtime)
    actions = exploration.available_intents(instance, "player:gm")
    dock = next(
        action for action in actions
        if action["type"] == "exploration.activate_item"
    )
    assert [row["item_ref"] for row in dock["items"]] == [HILL]

    engine, instance = monk_instance(runtime, sheet)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    combat_dock = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    assert [row["item_ref"] for row in combat_dock["items"]] == [HILL]


def test_combat_batch_refreshes_sheet_derived_when_potion_expires(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))
    assert _canonical(instance)["derived"]["long_jump_ft"] == 21

    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    _at(instance, 90)
    result = engine.resolve_intent(instance, {
        "intent_id": "sweep-expired", "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
    }, _Rng([]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    removal = next(
        event for event in events
        if event["type"] == "condition.removed"
        and event.get("condition") == "set_ability_str_21"
    )
    assert removal["reason"] == "duration expired"
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert _canonical(instance)["derived"]["long_jump_ft"] == 17


# --------------------------------------------------------------------------
# 5. Same-tier refresh ordering, save/load round-trip, wild shape, locale rows
# --------------------------------------------------------------------------

def test_same_tier_potion_refreshes_the_shared_condition_and_expiry(runtime) -> None:
    sheet = _sheet(runtime, inventory={FROST: 1, STONE: 1, HEALING: 2})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, FROST))
    first = _conditions(instance)["set_ability_str_23"]
    assert first["expires_at_minute"] == 90
    assert first["item_ref"] == FROST

    # 同分值不同药水共用同一条件码：第二次饮用刷新到期时间与来源。
    advance_world_time(instance, 10)
    _applied(
        exploration, instance,
        _activate(exploration, instance, STONE, intent_id="drink-stone"),
    )
    refreshed = _conditions(instance)["set_ability_str_23"]
    assert refreshed["expires_at_minute"] == 100
    assert refreshed["item_ref"] == STONE
    assert refreshed["set_ability"] == {"str": 23}

    # 原第一次的到期分钟（90）已过，但刷新后仍有效。
    advance_world_time(instance, 50)
    _applied(
        exploration, instance,
        _activate(exploration, instance, HEALING, intent_id="at-old-expiry"),
    )
    assert "set_ability_str_23" in _conditions(instance)
    assert _canonical(instance)["derived"]["long_jump_ft"] == 23

    advance_world_time(instance, 10)
    result = _activate(
        exploration, instance, HEALING, intent_id="at-refreshed-expiry",
    )
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
        and event.get("condition") == "set_ability_str_23"
    )
    assert removal["reason"] == "duration expired"
    _applied(exploration, instance, result)
    assert "set_ability_str_23" not in _conditions(instance)
    assert _canonical(instance)["derived"]["long_jump_ft"] == 17


def test_timed_set_ability_survives_save_and_load_round_trip(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1, HEALING: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))
    assert _canonical(instance)["derived"]["long_jump_ft"] == 21

    loaded = GameInstance.from_dict(json.loads(json.dumps(instance.to_dict())))
    condition = _canonical(loaded)["conditions"]["set_ability_str_21"]
    assert condition["set_ability"] == {"str": 21}
    assert condition["expires_at_minute"] == 90
    assert condition["item_ref"] == HILL
    assert _canonical(loaded)["derived"]["long_jump_ft"] == 21

    _at(loaded, 90)
    exploration_loaded = _exploration(runtime)
    result = _activate(
        exploration_loaded, loaded, HEALING, intent_id="after-load-expiry",
    )
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
        and event.get("condition") == "set_ability_str_21"
    )
    assert removal["reason"] == "duration expired"
    _applied(exploration_loaded, loaded, result)
    assert "set_ability_str_21" not in _conditions(loaded)
    assert _canonical(loaded)["derived"]["long_jump_ft"] == 17


def test_wild_shape_replaces_potion_strength_and_restores_it_on_revert(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, HILL))
    assert _canonical(instance)["derived"]["long_jump_ft"] == 21

    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance)
    canonical = _canonical(instance)
    wolf_str = int(engine._statblock_by_ref("wolf")["abilities"]["str"])
    assert wolf_str != 21

    canonical["forms"] = {
        "active": {
            "effect_id": "wild_shape", "form_ref": "wolf",
            "equipment_modes": {"*": "drop"},
        },
    }
    shaped = _view(engine, instance)
    assert shaped["abilities"]["str"] == wolf_str
    # 形态覆盖不删除 canonical 上的限时条件；变回原形后药水力量仍在。
    assert "set_ability_str_21" in _conditions(instance)

    canonical.pop("forms")
    reverted = _view(engine, instance)
    assert reverted["abilities"]["str"] == 21


def test_localized_legacy_equipment_survives_exploration_reconcile(runtime) -> None:
    sheet = _sheet(runtime, inventory={HILL: 1})
    sheet["equipment"].append({
        "name": "链甲", "type": "armor", "slot": "body", "qty": 1,
    })
    instance = _instance(runtime, sheet)
    canonical = _canonical(instance)
    assert "item:chain_mail" not in (
        (canonical.get("equipment") or {}).get("item_refs") or []
    )
    _at(instance, 30)

    version = int(ruleset_runtime.state(instance).get("version", 0) or 0)
    result = runtime.resolve_intent(instance, {
        "intent_id": "it14-runtime-reconcile",
        "type": "exploration.activate_item",
        "expected_version": version,
        "submitted_by": "gm",
        "actor_id": "player:gm",
        "target_id": "player:gm",
        "item_ref": HILL,
    }, _Rng([]))
    assert result["ok"] is True, result
    applied = runtime.apply_event_batch(instance, result["event_batch"])
    assert applied["applied"] is True, applied

    live = instance.get_character_sheet("gm")
    row = next(item for item in live["equipment"] if item["name"] == "链甲")
    assert row.get("item_ref") == "item:chain_mail"
    refreshed = _canonical(instance)
    assert "item:chain_mail" in (
        (refreshed.get("equipment") or {}).get("item_refs") or []
    )
    assert refreshed["derived"]["long_jump_ft"] == 21
