"""I0-C: the first three deterministic magic items with item-owned DC / attack.

These are the B-bucket rows whose only gap was ``item_spell_fixed_bonus``:
Circlet of Blasting (+5 to hit), Eyes of Charming (DC 13, three upcast tiers)
and Wand of Binding (DC 17, two spells, destroy on last charge).  They are the
first packaged data to use ``activation.cast_fixed``, so the tests pin both the
declarations and that a caster's activation resolves with the item's numbers
(overriding the character's own spellcasting values) and names their source as
``item``.
"""

from __future__ import annotations

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from tests.rulesets.test_dnd2024_item_embedded_spell import (
    SequenceRng,
    _applied,
    _canonical,
    _carry,
    _charge,
    _character,
    _event,
    _goblin,
    _in_combat,
    _instance_key,
    _party,
)
from tests.rulesets.test_dnd2024_magic_items_i0b import (
    _attunement_events,
    _hold,
    _sheet,
    _short_rest,
)


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _attune(instance, item_ref: str) -> None:
    key = _instance_key(instance, "gm", item_ref)
    _canonical(instance, "gm")["attunement"] = {
        "refs": [f"{item_ref}@{key}"],
    }


def _spellcaster_party() -> tuple[Dnd2024Runtime, GameInstance]:
    runtime = Dnd2024Runtime()
    hero = _character(runtime, "curious_arcanist", "Mira")
    instance = GameInstance(
        game_key=("test", "dnd2024-item-i0c-spellcaster", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Mira", "character_sheet": hero}
    assert instance.bind_ruleset_runtime(hero["rule_binding"])
    Dnd2024CharacterStateReconciler(runtime.load_bundle("en")).reconcile(
        hero, frozenset({"equipment"}),
    )
    return runtime, instance


def _activate(
    combat, instance, *, spell: str, item_ref: str,
    slot_level: int | None = None, rng: SequenceRng | None = None,
) -> dict:
    intent: dict = {
        "intent_id": f"i0c-{spell}-{slot_level}", "type": "activate_item",
        "expected_version": int(ruleset_runtime.state(instance)["version"]),
        "submitted_by": "gm", "actor_id": "player:gm",
        "target_id": "enemy:goblin-1", "item_ref": item_ref, "spell": spell,
    }
    if slot_level is not None:
        intent["slot_level"] = slot_level
    return combat.resolve_intent(instance, intent, rng or SequenceRng([1] * 12))


def _saving_throw(result: dict) -> dict:
    return next(
        event for event in result["event_batch"]["events"]
        if event.get("type") == "check.resolved"
        and event.get("kind") == "saving_throw"
    )


def _dock_row(combat, instance, item_ref: str) -> dict | None:
    for action in combat.available_intents(instance, "gm"):
        if action["type"] != "activate_item":
            continue
        for row in action["items"]:
            if row["item_ref"] == item_ref:
                return row
    return None


# --------------------------------------------------------------------------
# 1. Declarations + localization
# --------------------------------------------------------------------------

def test_three_items_declare_the_printed_cast_fixed_and_charges(runtime) -> None:
    bundle = runtime.load_bundle("en")
    expected = {
        "circlet_of_blasting": {
            "source_ref": "dmg-2024:treasure:circlet-of-blasting",
            "srd_scope": "srd-5.2.1:p215:magic-item:39",
            "item_type": "wondrous",
            "rarity": "uncommon",
            "requires_attunement": False,
            "charges": {"max": 1},
            "recharge": {"on": "dawn", "amount": 1},
            "activation": {
                "cost": "action",
                "spells": [{"spell": "scorching_ray", "charge_cost": 1}],
                "cast_fixed": {"attack_bonus": 5},
            },
        },
        "eyes_of_charming": {
            "source_ref": "dmg-2024:treasure:eyes-of-charming",
            "srd_scope": "srd-5.2.1:p221:magic-item:75",
            "item_type": "wondrous",
            "rarity": "uncommon",
            "requires_attunement": True,
            "charges": {"max": 3},
            "recharge": {"on": "dawn", "amount": 3},
            "activation": {
                "cost": "action",
                "spells": [
                    {"spell": "charm_person", "charge_cost": 1, "slot_level": 1},
                    {"spell": "charm_person", "charge_cost": 2, "slot_level": 2},
                    {"spell": "charm_person", "charge_cost": 3, "slot_level": 3},
                ],
                "cast_fixed": {"save_dc": 13},
            },
        },
        "wand_of_binding": {
            "source_ref": "dmg-2024:treasure:wand-of-binding",
            "srd_scope": "srd-5.2.1:p250:magic-item:240",
            "item_type": "wand",
            "rarity": "rare",
            "requires_attunement": True,
            "attunement_requirement": {"any_of": [{"kind": "spellcaster"}]},
            "charges": {"max": 7},
            "recharge": {"on": "dawn", "amount": "1d6+1"},
            "destroy_on_empty": {"die": "1d20", "threshold": 1},
            "activation": {
                "cost": "action",
                "spells": [
                    {"spell": "hold_monster", "charge_cost": 5},
                    {"spell": "hold_person", "charge_cost": 2},
                ],
                "cast_fixed": {"save_dc": 17},
            },
        },
    }
    for item_id, fields in expected.items():
        item = bundle.get("item", item_id)
        assert item["automation_level"] == "deterministic", item_id
        for key, value in fields.items():
            assert item[key] == value, (item_id, key)


def test_names_are_localized_in_both_packaged_locales(runtime) -> None:
    en = runtime.load_bundle("en")
    zh = runtime.load_bundle("zh-CN")
    expected = {
        "circlet_of_blasting": ("Circlet of Blasting", "爆破头环"),
        "eyes_of_charming": ("Eyes of Charming", "魅惑之眼"),
        "wand_of_binding": ("Wand of Binding", "束缚魔杖"),
    }
    for item_id, (en_name, zh_name) in expected.items():
        assert en.get("item", item_id)["name"] == en_name, item_id
        assert zh.get("item", item_id)["name"] == zh_name, item_id


def test_wand_of_binding_requires_spellcaster_attunement(runtime) -> None:
    fighter = _sheet(runtime, "stalwart_guardian")
    _hold(fighter, "item:wand_of_binding")
    rejected = _short_rest(runtime, fighter, {"attune": "item:wand_of_binding"})
    events = _attunement_events(rejected)
    assert [event["type"] for event in events] == ["attunement_rejected"]
    assert "a spellcaster" in events[0]["reason"]

    wizard = _sheet(runtime, "curious_arcanist")
    _hold(wizard, "item:wand_of_binding")
    accepted = _short_rest(runtime, wizard, {"attune": "item:wand_of_binding"})
    assert [event["type"] for event in _attunement_events(accepted)] == ["attune_item"]


# --------------------------------------------------------------------------
# 2. Dock exposes the item-owned numbers
# --------------------------------------------------------------------------

def test_the_dock_exposes_cast_fixed_for_the_three_real_items() -> None:
    runtime, instance = _party()
    _carry(runtime, instance, "gm", {
        "item:circlet_of_blasting": 1,
        "item:eyes_of_charming": 1,
        "item:wand_of_binding": 1,
    })
    eyes_key = _instance_key(instance, "gm", "item:eyes_of_charming")
    wand_key = _instance_key(instance, "gm", "item:wand_of_binding")
    _canonical(instance, "gm")["attunement"] = {"refs": [
        f"item:eyes_of_charming@{eyes_key}",
        f"item:wand_of_binding@{wand_key}",
    ]}
    combat = _in_combat(runtime, instance)

    circlet = _dock_row(combat, instance, "item:circlet_of_blasting")
    assert circlet is not None
    assert circlet["spells"] == [{
        "spell": "scorching_ray", "name": "Scorching Ray",
        "charge_cost": 1, "cast_fixed": {"attack_bonus": 5},
    }]

    eyes = _dock_row(combat, instance, "item:eyes_of_charming")
    assert eyes is not None
    assert [
        (row["spell"], row.get("slot_level"), row["charge_cost"], row["cast_fixed"])
        for row in eyes["spells"]
    ] == [
        ("charm_person", 1, 1, {"save_dc": 13}),
        ("charm_person", 2, 2, {"save_dc": 13}),
        ("charm_person", 3, 3, {"save_dc": 13}),
    ]

    wand = _dock_row(combat, instance, "item:wand_of_binding")
    assert wand is not None
    assert {
        row["spell"]: (row["charge_cost"], row["cast_fixed"])
        for row in wand["spells"]
    } == {
        "hold_monster": (5, {"save_dc": 17}),
        "hold_person": (2, {"save_dc": 17}),
    }


# --------------------------------------------------------------------------
# 3. Settlement uses the item's numbers (hero is a non-spellcaster fighter)
# --------------------------------------------------------------------------

def test_wand_of_binding_casts_hold_monster_with_the_item_dc_17() -> None:
    runtime, instance = _spellcaster_party()
    ref = "item:wand_of_binding"
    _carry(runtime, instance, "gm", {ref: 1})
    _attune(instance, ref)
    combat = _in_combat(runtime, instance)

    result = _activate(
        combat, instance, spell="hold_monster", item_ref=ref,
        rng=SequenceRng([1] * 12),
    )
    _applied(combat, instance, result)

    save = _saving_throw(result)
    assert save["target"] == 17
    assert save["dc_source"] == "item"
    assert _event(result, "dnd2024.item.charge_spent")["amount"] == 5
    assert _charge(instance, "gm", ref) == 2


def test_eyes_of_charming_spend_the_chosen_tier_and_use_the_item_dc_13() -> None:
    runtime, instance = _party()
    ref = "item:eyes_of_charming"
    _carry(runtime, instance, "gm", {ref: 1})
    _attune(instance, ref)
    combat = _in_combat(
        runtime, instance, enemies=[_goblin(creature_type="humanoid")],
    )

    result = _activate(
        combat, instance, spell="charm_person", item_ref=ref, slot_level=2,
        rng=SequenceRng([1] * 12),
    )
    _applied(combat, instance, result)

    cast = _event(result, "dnd2024.spell.cast")
    assert cast["spell_ref"] == "spell:charm_person"
    assert cast["slot_level"] == 2
    save = _saving_throw(result)
    assert save["target"] == 13
    assert save["dc_source"] == "item"
    assert _event(result, "dnd2024.item.charge_spent")["amount"] == 2
    assert _charge(instance, "gm", ref) == 1


def test_eyes_of_charming_refuse_a_tier_without_a_slot_level() -> None:
    runtime, instance = _party()
    ref = "item:eyes_of_charming"
    _carry(runtime, instance, "gm", {ref: 1})
    _attune(instance, ref)
    combat = _in_combat(runtime, instance)

    result = _activate(
        combat, instance, spell="charm_person", item_ref=ref,
        rng=SequenceRng([1] * 12),
    )

    assert result["ok"] is False
    assert "several levels" in str(result["error"])
    assert _charge(instance, "gm", ref) == 3
