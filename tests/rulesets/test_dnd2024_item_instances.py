"""S0-ID1 layer B: per-instance identity for D&D 2024 item state.

Covers the ruleset contracts that depend on addressing one concrete item:

* two same-reference items are separately attuned, charged and activated;
* legacy ref-keyed ``item_state`` / ``attunement`` / ``pact_weapon`` migrate to
  instance keys idempotently, and an ambiguous legacy record fails closed
  without a partial write;
* canonical-only records (companions / F34e) mint instances that can be
  resolved, queried and cleared through the same entry points.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.character.attunement import (
    attuned_instances,
    attuned_refs,
)
from src.rulesets.dnd2024.character.item_targets import (
    ItemInstanceMigrationError,
    owned_item_instances,
    remove_destroyed_from_canonical,
    resolve_owned_item_target,
)
from src.rulesets.dnd2024.character.reconciliation import (
    Dnd2024CharacterStateReconciler,
)
from src.rulesets.dnd2024.combat import Dnd2024CombatEngine
from src.rulesets.dnd2024.items.charges import charges_of
from src.rulesets.dnd2024.play import EncounterAccess
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@dataclass
class SequenceRng:
    values: list[int]

    def randint(self, minimum: int, maximum: int) -> int:
        value = self.values.pop(0) if self.values else minimum
        assert minimum <= value <= maximum
        return value


WAND = "item:wand_of_healing"
AMULET = "item:duplicated_amulet"
SWORD = "item:longsword"


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


def _wand_definition() -> dict:
    return {
        "schema_version": 1, "kind": "item", "id": "wand_of_healing",
        "source_ref": "test:item:wand_of_healing",
        "automation_level": "deterministic",
        "item_type": "wand", "rarity": "uncommon", "consumable": False,
        "charges": {"max": 3},
        "activation": {
            "cost": "bonus_action", "target": "self", "charge_cost": 1,
            "effect": {"mode": "healing", "healing": "1d6+1"},
        },
    }


def _amulet_definition() -> dict:
    return {
        "schema_version": 1, "kind": "item", "id": "duplicated_amulet",
        "name": "Duplicated Amulet",
        "source_ref": "test:item:duplicated_amulet",
        "automation_level": "deterministic",
        "item_type": "armor", "rarity": "uncommon", "category": "medium",
        "ac_base": 13, "use_dex": True, "dex_cap": 2,
        "ac_bonus": 1, "requires_attunement": True,
    }


def _install(runtime: Dnd2024Runtime, definition: dict) -> str:
    runtime.load_bundle("en").entities["item"][definition["id"]] = definition
    return f"item:{definition['id']}"


def _sheet(runtime: Dnd2024Runtime) -> dict:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(
        item for item in choices["quick_presets"] if item["id"] == "stalwart_guardian"
    )
    sheet = runtime.finalize_character(
        None, {**preset["draft"], "locale": "en", "name": "Arden"},
    )
    feats = sheet["ruleset_character"]["features"].setdefault("feat_refs", [])
    if "feat:savage_attacker" in feats:
        feats.remove("feat:savage_attacker")
    return sheet


def _reconciler(runtime: Dnd2024Runtime) -> Dnd2024CharacterStateReconciler:
    return runtime._reconciler(runtime.load_bundle("en"))


def _equip_rows(sheet: dict, refs: list[str]) -> None:
    sheet["equipment"] = [
        {"name": ref, "item_ref": ref, "type": "armor", "slot": "body", "qty": 1}
        for ref in refs
    ]
    sheet["inventory"] = []


def _item_entry(canonical: dict, ref: str) -> dict:
    return next(
        entry
        for entry in canonical["equipment"]["items"]
        if entry.get("item_ref") == ref
    )


# --------------------------------------------------------------------------
# two instances, two independent states
# --------------------------------------------------------------------------

def test_two_same_ref_instances_are_attuned_and_unbound_independently(
    runtime: Dnd2024Runtime,
) -> None:
    _install(runtime, _amulet_definition())
    sheet = _sheet(runtime)
    _equip_rows(sheet, [AMULET, AMULET])
    _reconciler(runtime).reconcile(sheet, frozenset({"equipment"}))
    canonical = sheet["ruleset_character"]
    entries = [
        entry
        for entry in canonical["equipment"]["items"]
        if entry["item_ref"] == AMULET
    ]
    assert len(entries) == 2
    first = f"{AMULET}@{entries[0]['instance_id']}"
    second = f"{AMULET}@{entries[1]['instance_id']}"

    first_rest = runtime.complete_rest(
        None, sheet, "short", {}, attunement={"attune": second},
    )
    assert [event["type"] for event in first_rest["events"]] == ["attune_item"]
    assert first_rest["events"][0]["item_ref"] == AMULET
    assert first_rest["events"][0]["instance_id"] == entries[1]["instance_id"]
    updated = first_rest["character"]["ruleset_character"]
    assert updated["attunement"] == {"refs": [second]}
    assert attuned_instances(updated) == frozenset({entries[1]["instance_id"]})
    sheet = first_rest["character"]

    second_rest = runtime.complete_rest(
        None, sheet, "short", {}, attunement={"attune": first},
    )
    assert [event["type"] for event in second_rest["events"]] == ["attune_item"]
    updated = second_rest["character"]["ruleset_character"]
    assert updated["attunement"] == {"refs": sorted([first, second])}
    sheet = second_rest["character"]

    ambiguous = runtime.complete_rest(
        None, sheet, "short", {}, attunement={"unattune": AMULET},
    )
    assert [event["type"] for event in ambiguous["events"]] == ["attunement_rejected"]
    assert "attuned instances" in ambiguous["events"][0]["reason"]
    sheet = ambiguous["character"]

    released = runtime.complete_rest(
        None, sheet, "short", {}, attunement={"unattune": second},
    )
    assert [event["type"] for event in released["events"]] == ["unattune_item"]
    assert released["events"][0]["instance_id"] == entries[1]["instance_id"]
    updated = released["character"]["ruleset_character"]
    assert updated["attunement"] == {"refs": [first]}
    assert attuned_instances(updated) == frozenset({entries[0]["instance_id"]})
    # 兼容视图仍按定义去重；派生 attuned_refs 不暴露实例。
    assert attuned_refs(updated) == frozenset({AMULET})


def test_two_same_ref_charged_items_spend_their_own_charges(
    runtime: Dnd2024Runtime,
) -> None:
    _install(runtime, _wand_definition())
    sheet = _sheet(runtime)
    sheet["equipment"] = []
    sheet["inventory"] = [
        {"name": WAND, "item_ref": WAND, "type": "gear", "qty": 1},
        {"name": WAND, "item_ref": WAND, "type": "gear", "qty": 1},
    ]
    _reconciler(runtime).reconcile(sheet, frozenset({"equipment"}))
    canonical = sheet["ruleset_character"]
    entries = [
        entry
        for entry in canonical["equipment"]["items"]
        if entry["item_ref"] == WAND
    ]
    # 充能物品在背包里不投影为装备；实例来自 owned 列表。
    owned = [row for row in owned_item_instances(sheet, canonical) if row["item_ref"] == WAND]
    assert len(owned) == 2
    assert entries == []
    first, second = owned[0]["instance_id"], owned[1]["instance_id"]
    assert charges_of(canonical, first) == 3
    assert charges_of(canonical, second) == 3

    instance = GameInstance(
        game_key=("test", "dnd2024-item-instances", "bot"),
        rule_id="dnd2024_srd", gm_uid="gm", language="en",
    )
    instance.players["gm"] = {"character_name": "Arden", "character_sheet": sheet}
    assert instance.bind_ruleset_runtime(sheet["rule_binding"])
    engine = Dnd2024CombatEngine(runtime.load_bundle("en"), EncounterAccess.sandbox())
    start = engine.resolve_intent(instance, {
        "intent_id": "start-1", "type": "combat.start", "expected_version": 0,
        "submitted_by": "gm",
        "enemies": [{
            "id": "goblin-1", "name": "Goblin", "hp": 18, "armor_class": 12,
            "speed": 30, "position": 5, "initiative_modifier": 2,
            "abilities": {
                "str": 8, "dex": 14, "con": 10, "int": 10, "wis": 8, "cha": 8,
            },
            "saving_throws": {"dex": 2, "wis": -1, "con": 0},
            "attacks": [{
                "id": "scimitar", "name": "Scimitar", "attack_bonus": 4,
                "damage": "1d6+2", "damage_type": "slashing", "range": 5,
            }],
        }],
    }, SequenceRng([20, 1]))
    assert engine.apply_batch(instance, start["event_batch"])["applied"] is True
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    canonical["resources"]["hp"] = 5

    bare = engine.resolve_intent(instance, {
        "intent_id": "wand-bare", "type": "activate_item", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm", "item_ref": WAND,
    }, SequenceRng([]))
    assert bare["ok"] is False
    assert "instances" in str(bare["error"])

    resolved = engine.resolve_intent(instance, {
        "intent_id": "wand-second", "type": "activate_item", "expected_version": 1,
        "submitted_by": "gm", "actor_id": "player:gm",
        "item_ref": f"{WAND}@{second}",
    }, SequenceRng([2]))
    assert resolved["ok"] is True, resolved
    assert engine.apply_batch(instance, resolved["event_batch"])["applied"] is True
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert charges_of(canonical, second) == 2
    assert charges_of(canonical, first) == 3
    spent = next(
        event for event in resolved["event_batch"]["events"]
        if event["type"] == "dnd2024.item.charge_spent"
    )
    assert spent["item_ref"] == WAND
    assert spent["instance_id"] == second

    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1
    other = engine.resolve_intent(instance, {
        "intent_id": "wand-first", "type": "activate_item", "expected_version": 2,
        "submitted_by": "gm", "actor_id": "player:gm",
        "item_ref": f"{WAND}@{first}",
    }, SequenceRng([2]))
    assert other["ok"] is True, other
    assert engine.apply_batch(instance, other["event_batch"])["applied"] is True
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert charges_of(canonical, first) == 2
    assert charges_of(canonical, second) == 2

    # 只有被点名的那一件被扣：第一件连用两次不会动第二件。
    ruleset_runtime.state(instance)["combat"]["economy"]["bonus_action"] = 1
    again = engine.resolve_intent(instance, {
        "intent_id": "wand-first-2", "type": "activate_item", "expected_version": 3,
        "submitted_by": "gm", "actor_id": "player:gm",
        "item_ref": f"{WAND}@{first}",
    }, SequenceRng([2]))
    assert again["ok"] is True, again
    assert engine.apply_batch(instance, again["event_batch"])["applied"] is True
    canonical = instance.get_character_sheet("gm")["ruleset_character"]
    assert charges_of(canonical, first) == 1
    assert charges_of(canonical, second) == 2


# --------------------------------------------------------------------------
# legacy state migration
# --------------------------------------------------------------------------

def test_legacy_ref_keyed_state_migrates_once_to_instance_keys(
    runtime: Dnd2024Runtime,
) -> None:
    _install(runtime, _wand_definition())
    _install(runtime, _amulet_definition())
    sheet = _sheet(runtime)
    _equip_rows(sheet, [AMULET, SWORD])
    sheet["inventory"] = [{
        "name": WAND, "item_ref": WAND, "type": "gear", "qty": 1,
    }]
    canonical = sheet["ruleset_character"]
    canonical["equipment"]["item_state"] = {WAND: {"charges": {"current": 2}}}
    canonical["attunement"] = {"refs": [AMULET]}
    canonical["pact_weapon"] = {"item_ref": SWORD}
    sheet["attunement"] = {"refs": [AMULET]}

    changed = _reconciler(runtime).reconcile(sheet, frozenset({"equipment"}))
    assert changed is not None
    items = canonical["equipment"]["items"]
    wand_instance = _item_entry(canonical, WAND)["instance_id"] if any(
        entry.get("item_ref") == WAND for entry in items
    ) else next(
        row["instance_id"]
        for row in owned_item_instances(sheet, canonical)
        if row["item_ref"] == WAND
    )
    assert canonical["equipment"]["item_state"] == {
        wand_instance: {"charges": {"current": 2}},
    }
    amulet_instance = _item_entry(canonical, AMULET)["instance_id"]
    assert canonical["attunement"] == {"refs": [f"{AMULET}@{amulet_instance}"]}
    sword_instance = _item_entry(canonical, SWORD)["instance_id"]
    assert canonical["pact_weapon"] == {
        "instance_id": sword_instance, "item_ref": SWORD,
    }
    # 迁移后的状态参与幂等判断，第二次协调不再写任何东西。
    assert _reconciler(runtime).reconcile(sheet, frozenset({"equipment"})) is None
    # 旧键重投影携带的充能值保持不变。
    assert canonical["equipment"]["item_state"][wand_instance]["charges"] == {
        "current": 2,
    }


def test_ambiguous_legacy_state_fails_closed_without_partial_write(
    runtime: Dnd2024Runtime,
) -> None:
    _install(runtime, _wand_definition())
    _install(runtime, _amulet_definition())
    sheet = _sheet(runtime)
    _equip_rows(sheet, [AMULET, AMULET])
    canonical = sheet["ruleset_character"]
    canonical["equipment"]["item_state"] = {WAND: {"charges": {"current": 2}}}
    canonical["attunement"] = {"refs": [AMULET]}
    sheet["equipment"].append({
        "name": WAND, "item_ref": WAND, "type": "gear", "slot": "hand", "qty": 1,
    })

    before = deepcopy(sheet)
    with pytest.raises(ItemInstanceMigrationError, match="cannot migrate"):
        _reconciler(runtime).reconcile(sheet, frozenset({"equipment"}))

    # 整个迁移计划在写入前被拒：canonical 与 live sheet（补号/标注）逐字段不动。
    assert canonical["equipment"]["item_state"] == {WAND: {"charges": {"current": 2}}}
    assert canonical["attunement"] == {"refs": [AMULET]}
    assert sheet == before


def test_ambiguous_legacy_item_state_fails_closed(runtime: Dnd2024Runtime) -> None:
    _install(runtime, _wand_definition())
    sheet = _sheet(runtime)
    sheet["equipment"] = []
    sheet["inventory"] = [
        {"name": WAND, "item_ref": WAND, "type": "gear", "qty": 1},
        {"name": WAND, "item_ref": WAND, "type": "gear", "qty": 1},
    ]
    canonical = sheet["ruleset_character"]
    canonical["equipment"]["item_state"] = {WAND: {"charges": {"current": 1}}}

    before = deepcopy(sheet)
    with pytest.raises(ItemInstanceMigrationError, match="item_state"):
        _reconciler(runtime).reconcile(sheet, frozenset({"equipment"}))
    assert canonical["equipment"]["item_state"] == {WAND: {"charges": {"current": 1}}}
    assert sheet == before


def test_live_reconcile_missing_rule_inputs_leaves_sheet_untouched(
    runtime: Dnd2024Runtime,
) -> None:
    _install(runtime, _amulet_definition())
    sheet = _sheet(runtime)
    _equip_rows(sheet, [AMULET])
    canonical = sheet["ruleset_character"]
    canonical["proficiencies"] = {
        key: value for key, value in canonical["proficiencies"].items()
        if key != "armor_category_refs"
    }
    before = deepcopy(sheet)

    assert _reconciler(runtime).reconcile(sheet, frozenset({"equipment"})) is None
    assert sheet == before


def test_canonical_only_missing_rule_inputs_leaves_canonical_untouched(
    runtime: Dnd2024Runtime,
) -> None:
    canonical = deepcopy(_sheet(runtime)["ruleset_character"])
    canonical["equipment"] = {"item_refs": [WAND, SWORD]}
    canonical["proficiencies"] = {
        key: value for key, value in canonical["proficiencies"].items()
        if key != "armor_category_refs"
    }
    before = deepcopy(canonical)

    assert _reconciler(runtime).reconcile_canonical(canonical) is None
    assert canonical == before


def test_canonical_only_ambiguous_legacy_state_writes_nothing(
    runtime: Dnd2024Runtime,
) -> None:
    canonical = deepcopy(_sheet(runtime)["ruleset_character"])
    canonical["equipment"] = {
        "item_refs": [WAND, WAND],
        "item_state": {WAND: {"charges": {"current": 1}}},
    }
    before = deepcopy(canonical)

    with pytest.raises(ItemInstanceMigrationError, match="cannot migrate"):
        _reconciler(runtime).reconcile_canonical(canonical)
    assert canonical == before


def test_canonical_only_changed_item_refs_reports_a_change(
    runtime: Dnd2024Runtime,
) -> None:
    canonical = deepcopy(_sheet(runtime)["ruleset_character"])
    canonical["equipment"] = {"item_refs": [SWORD]}
    reconciler = _reconciler(runtime)
    assert reconciler.reconcile_canonical(canonical) is not None

    canonical["equipment"]["item_refs"] = ["item:greatsword"]
    result = reconciler.reconcile_canonical(canonical)
    assert result is not None
    assert [entry["item_ref"] for entry in canonical["equipment"]["items"]] == [
        "item:greatsword",
    ]
    assert reconciler.reconcile_canonical(canonical) is None


def test_live_reconcile_derives_feature_prerequisites_from_the_new_items(
    runtime: Dnd2024Runtime,
) -> None:
    """Feature gates read equipment.items, so it must be fresh before derivation."""

    from dnd2024_monk_common import monk_sheet

    sheet = monk_sheet(runtime, level=10)
    species_speed = sheet["ruleset_character"]["derived"]["speed"] - 20
    assert sheet["ruleset_character"]["derived"]["speed"] == species_speed + 20
    sheet["equipment"] = [
        {
            "name": "Leather Armor", "item_ref": "item:leather_armor",
            "type": "armor", "slot": "body", "qty": 1,
        }
    ]
    sheet["inventory"] = []
    reconciler = _reconciler(runtime)

    first = reconciler.reconcile(sheet)
    assert first is not None
    assert sheet["ruleset_character"]["derived"]["speed"] == species_speed
    assert reconciler.reconcile(sheet) is None


# --------------------------------------------------------------------------
# canonical-only records (companions / F34e)
# --------------------------------------------------------------------------

def test_canonical_only_ref_changes_reproject_items_and_keep_surviving_ids(
    runtime: Dnd2024Runtime,
) -> None:
    """item_refs is the sole fact for a canonical-only record, even after the first pass."""

    _install(runtime, _wand_definition())
    canonical = deepcopy(_sheet(runtime)["ruleset_character"])
    canonical["equipment"] = {"item_refs": [WAND, SWORD]}
    reconciler = _reconciler(runtime)
    assert reconciler.reconcile_canonical(canonical) is not None
    first = {
        entry["item_ref"]: entry["instance_id"]
        for entry in canonical["equipment"]["items"]
    }
    assert reconciler.reconcile_canonical(canonical) is None

    canonical["equipment"]["item_refs"] = [SWORD]
    assert reconciler.reconcile_canonical(canonical) is not None
    items = canonical["equipment"]["items"]
    assert [entry["item_ref"] for entry in items] == [SWORD]
    assert items[0]["instance_id"] == first[SWORD]
    assert first[WAND] not in {entry["instance_id"] for entry in items}
    assert reconciler.reconcile_canonical(canonical) is None


def test_canonical_only_instances_resolve_query_and_clear(
    runtime: Dnd2024Runtime,
) -> None:
    _install(runtime, _wand_definition())
    source = _sheet(runtime)
    canonical = deepcopy(source["ruleset_character"])
    canonical["equipment"] = {
        "item_refs": [WAND, SWORD],
        "item_grants": [
            {"item_ref": WAND, "quantity": 1},
            {"item_ref": SWORD, "quantity": 1},
        ],
    }
    canonical.pop("attunement", None)

    first = _reconciler(runtime).reconcile_canonical(canonical)
    assert first is not None
    items = canonical["equipment"]["items"]
    assert [entry["item_ref"] for entry in items] == [WAND, SWORD]
    assert len({entry["instance_id"] for entry in items}) == 2
    owned = owned_item_instances(canonical, canonical)
    assert {
        (row["instance_id"], row["item_ref"], row["container"]) for row in owned
    } == {
        (entry["instance_id"], entry["item_ref"], "canonical") for entry in items
    }
    wand_instance = _item_entry(canonical, WAND)["instance_id"]
    assert charges_of(canonical, wand_instance) == 3
    assert resolve_owned_item_target(
        canonical, canonical, f"{WAND}@{wand_instance}",
    ) == (wand_instance, WAND)
    assert _reconciler(runtime).reconcile_canonical(canonical) is None

    remove_destroyed_from_canonical(canonical, WAND, wand_instance)
    assert [entry["item_ref"] for entry in canonical["equipment"]["items"]] == [SWORD]
    assert canonical["equipment"]["item_refs"] == [SWORD]
    assert wand_instance not in (canonical["equipment"].get("item_state") or {})
    sword_instance = _item_entry(canonical, SWORD)["instance_id"]
    assert charges_of(canonical, sword_instance) is None
    assert resolve_owned_item_target(
        canonical, canonical, f"{SWORD}@{sword_instance}",
    ) == (sword_instance, SWORD)
