"""IT-13: timed self conditions from item activation (``activation.effect.condition``).

Four B-bucket rows whose only gap was ``timed_self_effect`` are landed:

* Cloak of Invisibility (attuned, 3 charges, 1h Invisible while worn);
* Potion of Invisibility (1h Invisible, ends on attack / damage / spell cast);
* Potion of Invulnerability (1 minute Resistance to all damage);
* Ring of Invisibility (attuned, Invisible until removed).

The tests pin the load boundary, the event shapes and key orders, both engines'
activation paths, the three ways the condition ends (world clock, worn-item
removal, the shared ``ends_on`` triggers), and the all-damage resistance.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

import pytest

from dnd2024_monk_common import (
    SequenceRng, goblin, grant_hide_footing, monk_instance,
)
from src.engine.modules import ruleset_runtime
from src.engine.world_events import advance_world_time
from src.engine.world_state import clock_from_minutes, ensure_world_state
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.character.attunement import clear_attunement_on_death
from src.rulesets.dnd2024.exploration.engine import Dnd2024ExplorationEngine
from src.rulesets.dnd2024.items.activation import (
    ItemActivationError,
    validate_activation_declaration,
    validate_item_declarations,
)
from src.rulesets.dnd2024.items.charges import charges_of
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

CLOAK = "item:cloak_of_invisibility"
POTION_INVISIBLE = "item:potion_of_invisibility"
POTION_INVULNERABLE = "item:potion_of_invulnerability"
POTION_FIRE_RESIST = "item:potion_of_fire_resistance"
RING = "item:ring_of_invisibility"
HEALING = "item:potion_of_healing"
GREATSWORD = "item:greatsword"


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
    """Patch one item row while keeping the real catalogs (conditions included)."""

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
    runtime: Dnd2024Runtime, preset_id: str, *,
    equipment=(), inventory=None, attuned=(),
) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == preset_id
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "IT13 Hero"},
    )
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
    intent_id: str = "it13-activate", target: str = "player:gm",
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


def _start_combat(engine, instance, *, damage_type: str = "slashing") -> None:
    enemy = goblin()
    enemy["attacks"] = [{
        "id": "brand", "name": "Burning Brand", "attack_bonus": 4,
        "damage": "1d6+2", "damage_type": damage_type, "range": 5,
    }]
    resolved = engine.resolve_intent(instance, {
        "intent_id": "start-it13", "type": "combat.start",
        "expected_version": int(ruleset_runtime.state(instance).get("version", 0) or 0),
        "submitted_by": "gm", "enemies": [enemy],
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
        version = int(ruleset_runtime.state(instance)["version"])
        result = engine.resolve_intent(instance, {
            "intent_id": f"yield-{version}-{attempt}", "type": "end_turn",
            "expected_version": version,
            "submitted_by": submitted, "actor_id": current,
        }, _Rng([]))
        assert result["ok"] is True, result
        assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    raise AssertionError(f"could not reach {actor_id}")


def _enemy_hit(engine, instance) -> dict:
    _to_turn(engine, instance, "enemy:goblin-1")
    result = engine.resolve_intent(instance, {
        "intent_id": "brand-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "enemy:goblin-1",
        "target_id": "player:gm", "attack_id": "brand",
    }, _Rng([15, 4]))
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    damage = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "resource.changed"
        and event.get("resource") == "hp"
        and not event.get("healing")
    ]
    assert len(damage) == 1, result["event_batch"]["events"]
    return damage[0]


def _worn_instance(canonical: dict, ref: str) -> str:
    for entry in (canonical.get("equipment") or {}).get("items") or []:
        if entry.get("item_ref") == ref:
            return str(entry["instance_id"])
    raise AssertionError(f"{ref} is not equipped")


def _inventory_instance(sheet: dict, ref: str) -> str:
    for row in sheet.get("inventory") or []:
        if row.get("item_ref") == ref and row.get("instance_id"):
            return str(row["instance_id"])
    raise AssertionError(f"{ref} has no carried instance")


def _combat_activate(
    engine, instance, item_ref: str, *, intent_id: str = "it13-combat-activate",
    target: str = "player:gm",
) -> dict:
    result = engine.resolve_intent(instance, {
        "intent_id": intent_id, "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": target, "item_ref": item_ref,
    }, _Rng([]))
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    return result


def _end_own_turn(engine, instance, actor_id: str, intent_id: str) -> dict:
    _to_turn(engine, instance, actor_id)
    submitted = "gm" if actor_id.startswith("enemy:") else actor_id.split(":", 1)[1]
    result = engine.resolve_intent(instance, {
        "intent_id": intent_id, "type": "end_turn",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": submitted, "actor_id": actor_id,
    }, _Rng([]))
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    return result


def _dock_rows(engine_or_exploration, instance, actor_id: str = "gm") -> list[dict]:
    action = next(
        action for action in engine_or_exploration.available_intents(instance, actor_id)
        if action["type"] in {"activate_item", "exploration.activate_item"}
    )
    return action["items"]


def _hide(engine, instance, rolls: list[int], intent_id: str = "it13-hide") -> dict:
    grant_hide_footing(engine, instance)
    result = engine.resolve_intent(instance, {
        "intent_id": intent_id, "type": "hide", "submitted_by": "gm",
        "actor_id": "player:gm",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
    }, SequenceRng(list(rolls)))
    assert result["ok"] is True, result
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    return result


# --------------------------------------------------------------------------
# 1. Packaged data and load boundary
# --------------------------------------------------------------------------


def test_four_packaged_items_declare_the_it13_shapes(runtime) -> None:
    bundle = runtime.load_bundle("en")
    expected = {
        "cloak_of_invisibility": {
            "item_type": "wondrous", "rarity": "legendary", "attuned": True,
            "charges": {"max": 3}, "recharge": {"on": "dawn", "amount": "1d3"},
            "effect": {
                "mode": "condition", "condition": "invisible",
                "duration_minutes": 60, "while_worn": True,
            },
            "charge_cost": 1,
        },
        "potion_of_invisibility": {
            "item_type": "potion", "rarity": "rare", "attuned": False,
            "consumable": True,
            "effect": {
                "mode": "condition", "condition": "invisible",
                "duration_minutes": 60,
                "ends_on": ["attack_roll", "damage_dealt", "spell_cast"],
            },
            "charge_cost": None,
        },
        "potion_of_invulnerability": {
            "item_type": "potion", "rarity": "rare", "attuned": False,
            "consumable": True,
            "effect": {
                "mode": "resistance", "resistance": "all", "duration_minutes": 1,
            },
            "charge_cost": None,
        },
        "ring_of_invisibility": {
            "item_type": "ring", "rarity": "legendary", "attuned": True,
            "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
            "charge_cost": None,
            "deactivate": {"cost": "bonus_action"},
        },
    }
    scopes = {
        "cloak_of_invisibility": "srd-5.2.1:p215:magic-item:43",
        "potion_of_invisibility": "srd-5.2.1:p236:magic-item:154",
        "potion_of_invulnerability": "srd-5.2.1:p236:magic-item:155",
        "ring_of_invisibility": "srd-5.2.1:p238:magic-item:170",
    }
    zh = runtime.load_bundle("zh-CN")
    names = {
        "cloak_of_invisibility": ("Cloak of Invisibility", "隐形斗篷"),
        "potion_of_invisibility": ("Potion of Invisibility", "隐形药水"),
        "potion_of_invulnerability": ("Potion of Invulnerability", "无敌药水"),
        "ring_of_invisibility": ("Ring of Invisibility", "隐形戒指"),
    }
    for item_id, facts in expected.items():
        item = bundle.get("item", item_id)
        assert item["automation_level"] == "deterministic"
        assert item["item_type"] == facts["item_type"]
        assert item["rarity"] == facts["rarity"]
        assert bool(item.get("requires_attunement")) is facts["attuned"]
        assert item["srd_scope"] == scopes[item_id]
        if "charges" in facts:
            assert item["charges"] == facts["charges"]
            assert item["recharge"] == facts["recharge"]
        if facts.get("consumable"):
            assert item["consumable"] is True
        declaration = validate_activation_declaration(item)
        assert declaration is not None
        assert declaration["effect"] == facts["effect"]
        assert declaration["charge_cost"] == facts["charge_cost"]
        assert declaration.get("deactivate") == facts.get("deactivate")
        assert bundle.get("item", item_id)["name"] == names[item_id][0]
        assert zh.get("item", item_id)["name"] == names[item_id][1]


def test_condition_effect_normalises_its_optional_keys() -> None:
    item = {
        "kind": "item", "item_type": "wondrous",
        "activation": {
            "cost": "action", "target": "self", "charge_cost": 1,
            "effect": {
                "mode": "condition", "condition": "invisible",
                "duration_minutes": 60,
                "ends_on": ["attack_roll", "attack_roll", "spell_cast"],
                "while_worn": True,
            },
        },
    }
    declaration = validate_activation_declaration(item)
    assert declaration is not None
    effect = declaration["effect"]
    assert effect == {
        "mode": "condition", "condition": "invisible", "duration_minutes": 60,
        "ends_on": ["attack_roll", "spell_cast"], "while_worn": True,
    }
    assert list(effect) == [
        "mode", "condition", "duration_minutes", "ends_on", "while_worn",
    ]


@pytest.mark.parametrize(
    ("effect", "needle"),
    [
        (
            {"mode": "condition", "condition": "invisible"},
            "duration_minutes or while_worn",
        ),
        ({"mode": "condition", "duration_minutes": 60}, "condition id"),
        (
            {"mode": "condition", "condition": "", "duration_minutes": 60},
            "condition id",
        ),
        (
            {"mode": "condition", "condition": "not_a_state", "duration_minutes": 60},
            "unknown condition",
        ),
        (
            {"mode": "condition", "condition": "invisible", "duration_minutes": 0},
            "duration_minutes",
        ),
        (
            {"mode": "condition", "condition": "invisible", "duration_minutes": True},
            "duration_minutes",
        ),
        (
            {"mode": "condition", "condition": "invisible", "duration_minutes": "60"},
            "duration_minutes",
        ),
        (
            {"mode": "condition", "condition": "invisible", "while_worn": False},
            "while_worn must be true",
        ),
        (
            {"mode": "condition", "condition": "invisible", "while_worn": "yes"},
            "while_worn must be true",
        ),
        (
            {"mode": "condition", "condition": "invisible",
             "duration_minutes": 60, "ends_on": []},
            "ends_on",
        ),
        (
            {"mode": "condition", "condition": "invisible",
             "duration_minutes": 60, "ends_on": "attack_roll"},
            "ends_on",
        ),
        (
            {"mode": "condition", "condition": "invisible",
             "duration_minutes": 60, "ends_on": ["turn_start"]},
            "ends_on",
        ),
        (
            {"mode": "condition", "condition": "invisible",
             "duration_minutes": 60, "healing": "1d4"},
            "unknown activation.effect field",
        ),
    ],
)
def test_malformed_condition_effects_are_refused(effect: dict, needle: str) -> None:
    item = {
        "kind": "item", "item_type": "wondrous",
        "activation": {"cost": "action", "target": "self", "effect": effect},
    }
    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item, condition_ids=("invisible",))
    assert needle in str(caught.value)


def test_while_worn_is_refused_on_a_consumable() -> None:
    item = {
        "kind": "item", "item_type": "potion", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "self",
            "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
        },
    }
    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item, condition_ids=("invisible",))
    assert "only allowed on a worn item" in str(caught.value)


def test_deactivate_declaration_is_accepted_and_normalised() -> None:
    item = {
        "kind": "item", "item_type": "ring",
        "activation": {
            "cost": "action", "target": "self",
            "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
            "deactivate": {"cost": "bonus_action"},
        },
    }
    declaration = validate_activation_declaration(item, condition_ids=("invisible",))
    assert declaration is not None
    assert declaration["deactivate"] == {"cost": "bonus_action"}


@pytest.mark.parametrize(
    ("activation", "needle"),
    [
        (
            {
                "cost": "action", "target": "self",
                "effect": {"mode": "resistance", "resistance": "all", "duration_minutes": 1},
                "deactivate": {"cost": "bonus_action"},
            },
            "requires a condition or weapon_state effect",
        ),
        (
            {
                "cost": "action", "target": "ally",
                "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
                "deactivate": {"cost": "bonus_action"},
            },
            "requires target self",
        ),
        (
            {
                "cost": "action", "target": "self",
                "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
                "deactivate": {"cost": "reaction"},
            },
            "deactivate.cost",
        ),
        (
            {
                "cost": "action", "target": "self",
                "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
                "deactivate": {"cost": "bonus_action", "condition": "invisible"},
            },
            "unknown activation.deactivate field",
        ),
        (
            {
                "cost": "action", "target": "self",
                "effect": {"mode": "condition", "condition": "invisible", "while_worn": True},
                "deactivate": "bonus_action",
            },
            "activation.deactivate must be an object",
        ),
    ],
)
def test_malformed_deactivate_declarations_are_refused(activation: dict, needle: str) -> None:
    item = {"kind": "item", "item_type": "ring", "activation": activation}
    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item, condition_ids=("invisible",))
    assert needle in str(caught.value)


def test_resistance_all_is_accepted_but_typos_are_still_refused() -> None:
    item = {
        "kind": "item", "item_type": "potion", "consumable": True,
        "activation": {
            "cost": "bonus_action", "target": "self",
            "effect": {"mode": "resistance", "resistance": "all", "duration_minutes": 1},
        },
    }
    declaration = validate_activation_declaration(item)
    assert declaration is not None
    assert declaration["effect"] == {
        "mode": "resistance", "resistance": "all", "duration_minutes": 1,
    }
    item["activation"]["effect"]["resistance"] = "holy"
    with pytest.raises(ItemActivationError) as caught:
        validate_activation_declaration(item)
    assert "damage type" in str(caught.value)


def test_unknown_condition_fails_at_the_bundle_boundary(runtime) -> None:
    bundle = runtime.load_bundle("en")
    item = copy.deepcopy(bundle.get("item", "ring_of_invisibility"))
    item["activation"]["effect"]["condition"] = "not_a_state"
    patched = _ItemPatchedBundle(bundle, "ring_of_invisibility", item)
    with pytest.raises(ItemActivationError) as caught:
        validate_item_declarations(patched)
    assert "unknown condition" in str(caught.value)


# --------------------------------------------------------------------------
# 2. Potion of Invisibility: timed condition + ends_on triggers
# --------------------------------------------------------------------------


def test_drinking_invisibility_in_exploration_stamps_the_timed_condition(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", inventory={POTION_INVISIBLE: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)

    result = _activate(exploration, instance, POTION_INVISIBLE)

    assert _kinds(result) == [
        "dnd2024.item.consumed", "condition.applied", "dnd2024.item.activated",
    ]
    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "ends_on", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "invisible"
    assert applied["expires_at_minute"] == 90
    assert applied["ends_on"] == ["attack_roll", "damage_dealt", "spell_cast"]
    assert applied["source_actor_id"] == "player:gm"
    assert applied["item_ref"] == POTION_INVISIBLE

    _applied(exploration, instance, result)
    stored = _conditions(instance)["invisible"]
    assert stored["expires_at_minute"] == 90
    assert stored["ends_on"] == ["attack_roll", "damage_dealt", "spell_cast"]


def test_combat_activation_produces_the_same_condition_event(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", inventory={POTION_INVISIBLE: 1})
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")

    result = engine.resolve_intent(instance, {
        "intent_id": "drink-in-combat", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:gm", "item_ref": POTION_INVISIBLE,
    }, _Rng([]))

    assert result["ok"] is True, result
    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "ends_on", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "invisible"
    assert applied["expires_at_minute"] == 90
    assert applied["ends_on"] == ["attack_roll", "damage_dealt", "spell_cast"]


def test_invisible_from_the_potion_ends_when_you_attack(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(GREATSWORD,), inventory={POTION_INVISIBLE: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, POTION_INVISIBLE))
    assert "invisible" in _conditions(instance)

    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    result = engine.resolve_intent(instance, {
        "intent_id": "atk-1", "type": "attack",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "weapon_ref": GREATSWORD,
    }, _Rng([15, 3, 4]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    # 隐形状态在掷攻击骰的那一掷已经生效，随后被同一条移除事件结束。
    check = next(event for event in events if event["type"] == "check.resolved")
    assert {"code": "invisible", "mode": "advantage"} in check["advantage_sources"]
    removal = next(
        event for event in events
        if event["type"] == "condition.removed"
        and event.get("condition") == "invisible"
        and event.get("target_id") == "player:gm"
    )
    assert removal["condition"] == "invisible"
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert "invisible" not in _canonical(instance).get("conditions", {})


def test_invisible_from_the_potion_ends_when_you_cast_a_spell(runtime) -> None:
    sheet = _sheet(runtime, "curious_arcanist", inventory={POTION_INVISIBLE: 1})
    sheet["ruleset_character"]["spellcasting"] = {"class": {
        "ability": "int", "slots_current": {}, "concentration": None,
        "prepared_spell_refs": [], "cantrip_refs": ["spell:fire_bolt"],
    }}
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, POTION_INVISIBLE))

    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    result = engine.resolve_intent(instance, {
        "intent_id": "cast-1", "type": "cast_spell",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "spell_ref": "spell:fire_bolt",
        "target_ids": ["enemy:goblin-1"], "slot_level": 0,
    }, _Rng([15, 5]))
    assert result["ok"] is True, result
    events = result["event_batch"]["events"]
    removal = next(
        event for event in events
        if event["type"] == "condition.removed"
        and event.get("condition") == "invisible"
        and event.get("target_id") == "player:gm"
    )
    assert removal["condition"] == "invisible"
    assert engine.apply_batch(instance, result["event_batch"])["applied"] is True
    assert "invisible" not in _canonical(instance).get("conditions", {})


# --------------------------------------------------------------------------
# 3. Potion of Invulnerability: Resistance to all damage for 1 minute
# --------------------------------------------------------------------------


def test_invulnerability_stamps_all_damage_resistance_for_one_minute(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", inventory={POTION_INVULNERABLE: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)

    result = _activate(exploration, instance, POTION_INVULNERABLE)

    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "duration",
        "turns_remaining", "duration_minutes", "expires_at_minute",
        "resist_all_except", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "resistance_all"
    assert applied["duration"] == "one_minute"
    assert applied["turns_remaining"] == 10
    assert applied["expires_at_minute"] == 31
    assert applied["resist_all_except"] == []
    _applied(exploration, instance, result)
    assert _conditions(instance)["resistance_all"]["resist_all_except"] == []


@pytest.mark.parametrize(
    ("damage_type", "sipped"),
    [("fire", True), ("slashing", True), ("psychic", True), ("fire", False)],
)
def test_invulnerability_halves_every_damage_type(
    runtime, damage_type: str, sipped: bool,
) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", inventory={POTION_INVULNERABLE: 1})
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    if sipped:
        exploration = _exploration(runtime)
        _applied(
            exploration, instance,
            _activate(exploration, instance, POTION_INVULNERABLE),
        )
    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance, damage_type=damage_type)
    damage = _enemy_hit(engine, instance)

    # 1d6+2 掷 4 → 6；全伤害抗性只减半一次。
    assert damage["damage_type"] == damage_type
    assert damage["amount"] == (3 if sipped else 6)
    if sipped:
        assert damage["resisted"] is True
        assert damage["resistance"] == "resistance_all"
    else:
        assert "resistance" not in damage


def test_invulnerability_expires_after_one_minute(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        inventory={POTION_INVULNERABLE: 1, HEALING: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(
        exploration, instance, _activate(exploration, instance, POTION_INVULNERABLE),
    )
    assert "resistance_all" in _conditions(instance)

    advance_world_time(instance, 1)
    result = _activate(
        exploration, instance, HEALING, intent_id="trigger-expiry",
    )
    assert _kinds(result)[0] == "condition.removed"
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
    )
    assert removal["condition"] == "resistance_all"
    assert removal["reason"] == "duration expired"
    _applied(exploration, instance, result)
    assert "resistance_all" not in _conditions(instance)

    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance, damage_type="fire")
    assert _enemy_hit(engine, instance)["amount"] == 6


# --------------------------------------------------------------------------
# 4. Cloak of Invisibility: attuned, charged, worn; ends on removal or hour
# --------------------------------------------------------------------------


def test_cloak_of_invisibility_spends_a_charge_and_requires_wearing(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(CLOAK,), attuned=(CLOAK,), inventory={HEALING: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)

    result = _activate(exploration, instance, CLOAK)

    assert _kinds(result) == [
        "dnd2024.item.charge_spent", "condition.applied", "dnd2024.item.activated",
    ]
    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "duration_minutes",
        "expires_at_minute", "while_worn", "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "invisible"
    assert applied["expires_at_minute"] == 90
    assert applied["while_worn"] is True
    assert applied["item_ref"] == CLOAK
    _applied(exploration, instance, result)
    canonical = _canonical(instance)
    assert charges_of(canonical, _worn_instance(canonical, CLOAK)) == 2
    assert _conditions(instance)["invisible"]["while_worn"] is True


def test_cloak_requires_attunement(runtime) -> None:
    sheet = _sheet(runtime, "stalwart_guardian", equipment=(CLOAK,))
    instance = _instance(runtime, sheet)
    exploration = _exploration(runtime)

    result = _activate(exploration, instance, CLOAK)

    assert result["ok"] is False
    assert "requires attunement" in result["error"]


def test_cloak_must_be_worn_to_activate_and_is_not_offered_in_the_dock(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        inventory={CLOAK: 1, POTION_INVISIBLE: 1},
    )
    instance = _instance(runtime, sheet)
    canonical = _canonical(instance)
    canonical["attunement"] = {
        "refs": [f"{CLOAK}@{_inventory_instance(sheet, CLOAK)}"],
    }
    exploration = _exploration(runtime)
    offered = next(
        action for action in exploration.available_intents(instance, "gm")
        if action["type"] == "exploration.activate_item"
    )
    assert [row["item_ref"] for row in offered["items"]] == [POTION_INVISIBLE]

    result = _activate(exploration, instance, CLOAK)
    assert result["ok"] is False
    assert "must be worn" in result["error"]

    sheet["equipment"] = [{"name": "cloak_of_invisibility", "item_ref": CLOAK}]
    sheet["inventory"] = []
    canonical["attunement"] = {"refs": [CLOAK]}
    _reconcile(runtime, sheet)
    offered = next(
        action for action in exploration.available_intents(instance, "gm")
        if action["type"] == "exploration.activate_item"
    )
    assert [row["item_ref"] for row in offered["items"]] == [CLOAK]


def test_removing_the_cloak_ends_the_condition(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(CLOAK,), attuned=(CLOAK,), inventory={HEALING: 2},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, CLOAK))
    assert "invisible" in _conditions(instance)

    # 仍穿着时，任意一条脱战意图都不会结束它。
    while_worn = _activate(exploration, instance, HEALING, intent_id="still-worn")
    _applied(exploration, instance, while_worn)
    assert "invisible" in _conditions(instance)

    live = instance.get_character_sheet("gm")
    live["equipment"] = []
    live["inventory"].append({
        "name": "cloak_of_invisibility", "item_ref": CLOAK, "type": "gear", "qty": 1,
    })
    _reconcile(runtime, live)
    result = _activate(
        exploration, instance, HEALING, intent_id="after-removal",
    )
    assert _kinds(result)[:2] == ["condition.removed", "dnd2024.item.consumed"]
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
    )
    assert removal["condition"] == "invisible"
    assert removal["reason"] == "item no longer worn"
    _applied(exploration, instance, result)
    assert "invisible" not in _conditions(instance)


def test_cloak_expires_after_an_hour_even_while_worn(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(CLOAK,), attuned=(CLOAK,), inventory={HEALING: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, CLOAK))

    advance_world_time(instance, 60)
    result = _activate(exploration, instance, HEALING, intent_id="an-hour-later")
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
    )
    assert removal["condition"] == "invisible"
    assert removal["reason"] == "duration expired"
    _applied(exploration, instance, result)
    assert "invisible" not in _conditions(instance)


def test_combat_can_activate_the_worn_cloak(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(CLOAK,), attuned=(CLOAK,),
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")

    result = engine.resolve_intent(instance, {
        "intent_id": "cloak-combat", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:gm", "item_ref": CLOAK,
    }, _Rng([]))

    assert result["ok"] is True, result
    applied = _event(result, "condition.applied")
    assert applied["condition"] == "invisible"
    assert applied["while_worn"] is True
    assert applied["expires_at_minute"] == 90
    spent = _event(result, "dnd2024.item.charge_spent")
    assert spent["amount"] == 1


# --------------------------------------------------------------------------
# 5. Ring of Invisibility: worn until removed, with no clock at all
# --------------------------------------------------------------------------


def test_ring_of_invisibility_lasts_until_removed(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(RING,), attuned=(RING,), inventory={HEALING: 2},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)

    result = _activate(exploration, instance, RING)

    applied = _event(result, "condition.applied")
    assert list(applied) == [
        "type", "target_id", "condition", "while_worn",
        "source_actor_id", "item_ref",
    ]
    assert applied["condition"] == "invisible"
    assert applied["while_worn"] is True
    assert "expires_at_minute" not in applied
    assert "duration_minutes" not in applied
    _applied(exploration, instance, result)
    stored = _conditions(instance)["invisible"]
    assert "expires_at_minute" not in stored

    # 没有分钟时长：世界时钟走多久都不会到期。
    advance_world_time(instance, 600)
    _applied(
        exploration, instance,
        _activate(exploration, instance, HEALING, intent_id="still-worn"),
    )
    assert "invisible" in _conditions(instance)

    live = instance.get_character_sheet("gm")
    live["equipment"] = []
    live["inventory"].append({
        "name": "ring_of_invisibility", "item_ref": RING, "type": "gear", "qty": 1,
    })
    _reconcile(runtime, live)
    removal_result = _activate(
        exploration, instance, HEALING, intent_id="after-removal",
    )
    removal = next(
        event for event in removal_result["event_batch"]["events"]
        if event["type"] == "condition.removed"
    )
    assert removal["condition"] == "invisible"
    assert removal["reason"] == "item no longer worn"
    _applied(exploration, instance, removal_result)
    assert "invisible" not in _conditions(instance)

def test_combat_refuses_an_unworn_cloak_and_hides_it_from_the_dock(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        inventory={CLOAK: 1, POTION_INVISIBLE: 1},
    )
    instance = _instance(runtime, sheet)
    canonical = _canonical(instance)
    canonical["attunement"] = {
        "refs": [f"{CLOAK}@{_inventory_instance(sheet, CLOAK)}"],
    }
    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")

    dock = next(
        action for action in engine.available_intents(instance, "gm")
        if action["type"] == "activate_item"
    )
    assert [row["item_ref"] for row in dock["items"]] == [POTION_INVISIBLE]

    result = engine.resolve_intent(instance, {
        "intent_id": "cloak-unworn", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "player:gm", "item_ref": CLOAK,
    }, _Rng([]))
    assert result["ok"] is False
    assert "must be worn" in result["error"]


# --------------------------------------------------------------------------
# 6. Combat round accounting for <= 1 minute item effects
# --------------------------------------------------------------------------

def test_invulnerability_expires_after_ten_holder_turns_in_combat(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", inventory={POTION_INVULNERABLE: 1},
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")

    result = _combat_activate(
        engine, instance, POTION_INVULNERABLE, intent_id="drink-invuln",
    )
    applied = _event(result, "condition.applied")
    assert applied["duration"] == "one_minute"
    assert applied["turns_remaining"] == 10
    assert applied["expires_at_minute"] == 31
    assert _conditions(instance)["resistance_all"]["turns_remaining"] == 10

    # World clock stays at minute 30; nine holder turn-ends leave one turn.
    for index in range(9):
        _end_own_turn(engine, instance, "player:gm", f"invuln-end-{index}")
        assert "resistance_all" in _conditions(instance)
        assert (
            _conditions(instance)["resistance_all"]["turns_remaining"]
            == 9 - index
        )

    _end_own_turn(engine, instance, "player:gm", "invuln-end-9")
    assert "resistance_all" not in _conditions(instance)


def test_hour_long_resistance_potion_is_not_turn_scoped_in_combat(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", inventory={POTION_FIRE_RESIST: 1},
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    result = _combat_activate(
        engine, instance, POTION_FIRE_RESIST, intent_id="drink-fire-resist",
    )
    applied = _event(result, "condition.applied")
    assert "turns_remaining" not in applied
    assert "duration" not in applied
    assert applied["expires_at_minute"] == 90
    for index in range(10):
        _end_own_turn(engine, instance, "player:gm", f"fire-end-{index}")
    assert "resistance_fire" in _conditions(instance)


# --------------------------------------------------------------------------
# 7. Lost attunement ends while_worn conditions (exploration + combat)
# --------------------------------------------------------------------------

def test_losing_attunement_ends_ring_invisibility_in_exploration(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(RING,), attuned=(RING,), inventory={HEALING: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(exploration, instance, _activate(exploration, instance, RING))
    assert "invisible" in _conditions(instance)

    canonical = _canonical(instance)
    _worn_instance(canonical, RING)  # still equipped; only the binding is lost
    cleared = clear_attunement_on_death(canonical)
    assert cleared

    result = _activate(
        exploration, instance, HEALING, intent_id="after-attunement-loss",
    )
    removal = next(
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
    )
    assert removal["condition"] == "invisible"
    assert removal["reason"] == "item attunement lost"
    _applied(exploration, instance, result)
    assert "invisible" not in _conditions(instance)


def test_losing_attunement_ends_cloak_invisibility_in_combat(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(CLOAK,), attuned=(CLOAK,),
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    _combat_activate(engine, instance, CLOAK, intent_id="cloak-combat")
    assert _conditions(instance)["invisible"]["while_worn"] is True

    canonical = _canonical(instance)
    _worn_instance(canonical, CLOAK)
    assert clear_attunement_on_death(canonical)

    result = _end_own_turn(engine, instance, "player:gm", "after-attune-loss")
    removals = [
        event for event in result["event_batch"]["events"]
        if event["type"] == "condition.removed"
        and event.get("condition") == "invisible"
    ]
    assert removals and removals[0]["reason"] == "item attunement lost"
    assert "invisible" not in _conditions(instance)


# --------------------------------------------------------------------------
# 8. Ring of Invisibility: declaration-driven Bonus Action end action
# --------------------------------------------------------------------------

def test_ring_deactivate_round_trip_in_exploration(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(RING,), attuned=(RING,),
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    before = _dock_rows(exploration, instance)
    assert before == [{
        "item_ref": RING, "instance_id": before[0]["instance_id"],
        "item_target": before[0]["item_target"],
        "name": before[0]["name"], "cost": "action", "target": "self",
    }]

    _applied(exploration, instance, _activate(exploration, instance, RING))
    assert "invisible" in _conditions(instance)
    active = _dock_rows(exploration, instance)
    assert active[0]["cost"] == "bonus_action"
    assert active[0]["action"] == "deactivate"

    result = _activate(exploration, instance, RING, intent_id="ring-visible")
    assert _kinds(result) == ["condition.removed", "dnd2024.item.activated"]
    removed = _event(result, "condition.removed")
    assert removed["condition"] == "invisible"
    assert removed["reason"] == "item deactivated"
    activated = _event(result, "dnd2024.item.activated")
    assert activated["cost"] == "bonus_action"
    _applied(exploration, instance, result)
    assert "invisible" not in _conditions(instance)
    after = _dock_rows(exploration, instance)
    assert after[0]["cost"] == "action"
    assert "action" not in after[0]

    # Reactivating after ending restores the Invisible condition.
    _applied(
        exploration, instance,
        _activate(exploration, instance, RING, intent_id="ring-again"),
    )
    assert "invisible" in _conditions(instance)


def test_ring_deactivate_round_trip_in_combat(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian", equipment=(RING,), attuned=(RING,),
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    before = _dock_rows(engine, instance, "gm")
    ring_row = next(row for row in before if row["item_ref"] == RING)
    assert ring_row["cost"] == "action"
    assert "action" not in ring_row

    _combat_activate(engine, instance, RING, intent_id="ring-on")
    assert "invisible" in _conditions(instance)
    active = next(
        row for row in _dock_rows(engine, instance, "gm") if row["item_ref"] == RING
    )
    assert active["cost"] == "bonus_action"
    assert active["action"] == "deactivate"

    result = _combat_activate(engine, instance, RING, intent_id="ring-off")
    events = result["event_batch"]["events"]
    spent = next(event for event in events if event["type"] == "dnd2024.action.spent")
    assert spent["resource"] == "bonus_action"
    removed = next(
        event for event in events
        if event["type"] == "condition.removed"
        and event.get("condition") == "invisible"
    )
    assert removed["reason"] == "item deactivated"
    activated = next(
        event for event in events if event["type"] == "dnd2024.item.activated"
    )
    assert activated["cost"] == "bonus_action"
    assert "invisible" not in _conditions(instance)
    _end_own_turn(engine, instance, "player:gm", "turn-after-ring-off")
    _to_turn(engine, instance, "player:gm")
    after = next(
        row for row in _dock_rows(engine, instance, "gm") if row["item_ref"] == RING
    )
    assert after["cost"] == "action"
    assert "action" not in after


def test_ring_deactivate_does_not_end_invisibility_from_another_source(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(RING,), attuned=(RING,), inventory={POTION_INVISIBLE: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(
        exploration, instance,
        _activate(exploration, instance, POTION_INVISIBLE, intent_id="potion"),
    )
    assert _conditions(instance)["invisible"]["item_ref"] == POTION_INVISIBLE

    engine, instance = monk_instance(runtime, instance.get_character_sheet("gm"))
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    ring_row = next(
        row for row in _dock_rows(engine, instance, "gm") if row["item_ref"] == RING
    )
    # Potion invisibility is not the ring's condition: the ring offers its normal
    # Magic action, not the Bonus Action end action.
    assert ring_row["cost"] == "action"
    assert "action" not in ring_row


# --------------------------------------------------------------------------
# 9. Multi-source condition metadata precedence (potion / cloak / ring / hide)
# --------------------------------------------------------------------------

def test_ring_then_potion_keeps_ring_while_worn_meta(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(RING,), attuned=(RING,), inventory={POTION_INVISIBLE: 1},
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    _combat_activate(engine, instance, RING, intent_id="ring-on")
    _combat_activate(engine, instance, POTION_INVISIBLE, intent_id="potion-on")

    meta = _conditions(instance)["invisible"]
    assert meta.get("while_worn") is True
    assert meta.get("item_ref") == RING
    assert "expires_at_minute" not in meta
    assert "ends_on" not in meta


def test_cloak_then_potion_keeps_cloak_while_worn_meta(runtime) -> None:
    sheet = _sheet(
        runtime, "stalwart_guardian",
        equipment=(CLOAK,), attuned=(CLOAK,),
        inventory={POTION_INVISIBLE: 1},
    )
    instance = _instance(runtime, sheet)
    _at(instance, 30)
    exploration = _exploration(runtime)
    _applied(
        exploration, instance,
        _activate(exploration, instance, CLOAK, intent_id="cloak-on"),
    )
    _applied(
        exploration, instance,
        _activate(exploration, instance, POTION_INVISIBLE, intent_id="potion-on"),
    )
    meta = _conditions(instance)["invisible"]
    assert meta.get("while_worn") is True
    assert meta.get("item_ref") == CLOAK
    assert "ends_on" not in meta
    assert "duration_minutes" in meta


def test_potion_then_hide_keeps_the_potion_clock(runtime) -> None:
    sheet = _sheet(
        runtime, "lucky_scout", inventory={POTION_INVISIBLE: 1},
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    _combat_activate(engine, instance, POTION_INVISIBLE, intent_id="potion-on")
    _hide(engine, instance, [18], intent_id="hide-after-potion")

    meta = _conditions(instance)["invisible"]
    assert meta.get("expires_at_minute") == 90
    assert meta.get("ends_on") == ["attack_roll", "damage_dealt", "spell_cast"]
    assert meta.get("duration") != "combat"


def test_hide_then_potion_upgrades_to_the_potion_source(runtime) -> None:
    sheet = _sheet(
        runtime, "lucky_scout", inventory={POTION_INVISIBLE: 1},
    )
    engine, instance = monk_instance(runtime, sheet)
    _at(instance, 30)
    _start_combat(engine, instance)
    _to_turn(engine, instance, "player:gm")
    _hide(engine, instance, [18], intent_id="hide-first")
    assert _conditions(instance)["invisible"].get("duration") == "combat"

    _end_own_turn(engine, instance, "player:gm", "turn-after-hide")
    _to_turn(engine, instance, "player:gm")
    _combat_activate(engine, instance, POTION_INVISIBLE, intent_id="potion-upgrade")

    meta = _conditions(instance)["invisible"]
    assert meta.get("expires_at_minute") == 90
    assert meta.get("ends_on") == ["attack_roll", "damage_dealt", "spell_cast"]
