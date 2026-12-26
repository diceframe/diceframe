"""GM item handles (GAP-116 narrative side).

Real D&D 2024 characters: a stable ``instance_id`` handle removes an item
across inventory + worn equipment and the bound runtime reconciles canonical
AC/equipment; ``inventory_add`` with ``item_ref`` resolves the catalog
identity through the runtime protocol; and an adjudicated Mending declaration
may bind the caster's own item instance (never someone else's).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

import test_dnd2024_failed_d20_windows as windows
import test_dnd2024_field_actions as field
import test_dnd2024_spell_adjudications as s1
from src.commands.state_items import equip_owned_item, grant_classified_item
from src.commands.state_mutation_settlement import apply_planned_state_mutations
from src.rulesets.dnd2024.field.adjudications import REQUESTED_EVENT
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from test_dnd2024_species_trait_consumers import _sheet


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _rock_gnome() -> dict[str, Any]:
    return _sheet(
        "gnome",
        {"gnomish_lineage": "rock_gnome", "lineage_spellcasting_ability": "int"},
    )


def _fighter_with_shield(runtime: Dnd2024Runtime, bundle: Any) -> dict[str, Any]:
    sheet = windows._fighter(runtime, 2)
    grant_classified_item(sheet, "Shield", "equipment", item_ref="item:shield")
    assert equip_owned_item(sheet, "Shield", slot="off_hand", item_ref="item:shield")
    runtime._reconciler(bundle).reconcile(sheet, frozenset({"equipment", "inventory"}))
    return sheet


def _instance_id(sheet: dict[str, Any], bucket: str, name: str) -> str:
    for row in sheet.get(bucket) or []:
        if isinstance(row, dict) and row.get("name") == name:
            return str(row.get("instance_id") or "")
    raise AssertionError(f"{name!r} not found in {bucket}")


# ---------------------------------------------------------------------------
# narrative removal / grant through state mutations
# ---------------------------------------------------------------------------


def test_removing_worn_shield_by_handle_reconciles_armor_class(runtime, bundle) -> None:
    sheet = _fighter_with_shield(runtime, bundle)
    shield_instance = _instance_id(sheet, "equipment", "Shield")
    baseline_ac = int(sheet["armor_class"])

    instance = field._instance(sheet, uid="gm")
    live = instance.get_character_sheet("gm")
    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_consume",
         "item_instance_id": shield_instance, "quantity": 1, "reason": "shield shattered"},
    ], runtime=runtime)

    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt["status"] == "applied"
    assert receipt["item"] == "Shield"
    assert receipt["item_instance_id"] == shield_instance
    assert receipt["item_ref"] == "item:shield"
    assert receipt["slot"] == "off_hand"
    assert receipt["remaining"] == 0

    after = instance.get_character_sheet("gm")
    assert after["armor_class"] == baseline_ac - 2
    canonical = after["ruleset_character"]
    assert canonical["derived"]["armor_class"] == baseline_ac - 2
    equipped = canonical["equipment"].get("items") or []
    assert shield_instance not in {str(entry.get("instance_id") or "") for entry in equipped}
    assert "item:shield" not in (canonical["equipment"].get("item_refs") or [])
    assert all(row.get("name") != "Shield" for row in after["equipment"])
    assert shield_instance not in (canonical["equipment"].get("item_state") or {})
    assert shield_instance not in {
        str(row.get("instance_id") or "") for row in live["equipment"]
    }


def test_removing_backpack_item_does_not_touch_armor_class(runtime, bundle) -> None:
    sheet = _fighter_with_shield(runtime, bundle)
    grant_classified_item(sheet, "Longsword", "equipment", item_ref="item:longsword")
    baseline_ac = int(sheet["armor_class"])
    instance = field._instance(sheet, uid="gm")
    live = instance.get_character_sheet("gm")
    sword_instance = _instance_id(live, "inventory", "Longsword")

    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_consume",
         "item_instance_id": sword_instance, "quantity": 1, "reason": "blade snapped"},
    ], runtime=runtime)

    assert receipts[0]["status"] == "applied"
    assert receipts[0]["item"] == "Longsword"
    after = instance.get_character_sheet("gm")
    assert after["armor_class"] == baseline_ac
    assert all(row.get("name") != "Longsword" for row in after["inventory"])


def test_inventory_add_by_item_ref_grants_canonical_identity(runtime) -> None:
    instance = field._instance(_fighter_with_shield(runtime, runtime.load_bundle("en")), uid="gm")
    before = len(instance.get_character_sheet("gm")["inventory"])

    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1,
         "reason": "recovered blade"},
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:not_a_real_item", "quantity": 1},
    ], runtime=runtime)

    assert receipts[0]["status"] == "applied"
    assert receipts[0]["item"] == "Longsword"
    assert receipts[0]["item_ref"] == "item:longsword"
    assert receipts[0]["item_instance_id"].startswith("inst-")
    assert receipts[0]["remaining"] == 1
    assert receipts[1]["status"] == "rejected"
    assert receipts[1]["code"] == "ITEM_REF_UNKNOWN"
    rows = instance.get_character_sheet("gm")["inventory"]
    assert len(rows) == before + 1
    added = rows[-1]
    assert added["name"] == "Longsword"
    assert added["item_ref"] == "item:longsword"
    assert added["instance_id"] == receipts[0]["item_instance_id"]


# ---------------------------------------------------------------------------
# item-bound Mending declarations
# ---------------------------------------------------------------------------


def test_mending_declaration_binds_owned_backpack_item(bundle) -> None:
    sheet = _rock_gnome()
    grant_classified_item(sheet, "Longsword", "equipment", item_ref="item:longsword")
    engine, instance = field._setup(bundle, sheet)
    live = instance.get_character_sheet("gm")
    sword_instance = _instance_id(live, "inventory", "Longsword")

    resolved = s1._cast(
        engine, instance, "spell:mending",
        declarations=[{"kind": "object", "label": "my snapped sword",
                       "item_instance_id": sword_instance}],
    )
    assert resolved["ok"] is True, resolved
    assert resolved["time_cost_seconds"] == 60
    events = field._apply(engine, instance, resolved)
    cast = field._of_type(events, "dnd2024.spell.cast")[0]
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    assert requested["adjudication_id"] == cast["adjudication_id"]
    declaration = requested["declarations"][0]
    assert declaration["kind"] == "object"
    assert declaration["label"] == "my snapped sword"
    assert declaration["item_instance_id"] == sword_instance
    # Server-resolved identity accompanies the binding; the client label is not identity.
    assert declaration["item_ref"] == "item:longsword"
    assert declaration["item_name"] == "Longsword"

    answered = s1._answer(engine, instance, requested["adjudication_id"], text="The blade knits together.")
    assert answered["ok"] is True, answered
    field._apply(engine, instance, answered)
    record = s1._record(instance, requested["adjudication_id"])
    assert record["status"] == "resolved"
    assert record["declarations"][0]["item_instance_id"] == sword_instance
    # A GM reply only records text; the item row itself is untouched.
    assert _instance_id(instance.get_character_sheet("gm"), "inventory", "Longsword") == sword_instance


def test_mending_declaration_binds_equipped_item(bundle) -> None:
    sheet = _rock_gnome()
    grant_classified_item(sheet, "Shield", "equipment", item_ref="item:shield")
    assert equip_owned_item(sheet, "Shield", slot="off_hand", item_ref="item:shield")
    engine, instance = field._setup(bundle, sheet)
    shield_instance = _instance_id(instance.get_character_sheet("gm"), "equipment", "Shield")

    resolved, events = s1._cast_ok(
        engine, instance, "spell:mending",
        declarations=[{"kind": "object", "label": "cracked shield",
                       "item_instance_id": shield_instance}],
    )
    requested = field._of_type(events, REQUESTED_EVENT)[0]
    declaration = requested["declarations"][0]
    assert declaration["item_instance_id"] == shield_instance
    assert declaration["item_ref"] == "item:shield"
    assert declaration["item_name"] == "Shield"


def test_mending_label_only_declaration_still_works(bundle) -> None:
    engine, instance = field._setup(bundle, _rock_gnome())
    __, events = s1._cast_ok(
        engine, instance, "spell:mending",
        declarations=[{"kind": "object", "label": "a cracked cup"}],
    )
    declaration = field._of_type(events, REQUESTED_EVENT)[0]["declarations"][0]
    assert declaration == {
        "kind": "object", "label": "a cracked cup", "scene": "current", "gm_confirmed": False,
    }


def test_mending_declaration_refuses_unowned_or_malformed_item_bindings(bundle) -> None:
    engine, instance = field._setup(bundle, _rock_gnome())
    version_before = field._version(instance)

    unowned = s1._cast(
        engine, instance, "spell:mending",
        declarations=[{"kind": "object", "label": "someone else's sword",
                       "item_instance_id": "inst-99"}],
    )
    assert unowned["ok"] is False
    assert unowned["code"] == "adjudication_item_not_owned"

    wrong_kind = s1._cast(
        engine, instance, "spell:mending",
        declarations=[{"kind": "place", "label": "the old mill",
                       "item_instance_id": "inst-1"}],
    )
    assert wrong_kind["ok"] is False
    assert wrong_kind["code"] == "declaration_ref_invalid"

    malformed = s1._cast(
        engine, instance, "spell:mending",
        declarations=[{"kind": "object", "label": "a sword",
                       "item_instance_id": "sword-1"}],
    )
    assert malformed["ok"] is False
    assert malformed["code"] == "declaration_ref_invalid"

    assert field._version(instance) == version_before
    assert not (field._state(instance).get("adjudications") or {})


def test_mending_declaration_cannot_bind_another_characters_item(bundle) -> None:
    ally = _rock_gnome()
    grant_classified_item(ally, "Longsword", "equipment", item_ref="item:longsword")
    ensure_sheet = deepcopy(ally)["inventory"] if isinstance(ally.get("inventory"), list) else []
    assert ensure_sheet, "ally should own the granted blade"
    ally_item = str(ensure_sheet[0]["instance_id"])

    engine, instance = field._setup(bundle, _rock_gnome(), others={"ally": ally})
    assert instance.get_character_sheet("gm")["inventory"] == []

    refused = s1._cast(
        engine, instance, "spell:mending",
        declarations=[{"kind": "object", "label": "ally's blade",
                       "item_instance_id": ally_item}],
    )
    assert refused["ok"] is False
    assert refused["code"] == "adjudication_item_not_owned"
