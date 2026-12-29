"""Item broken condition: cannot be equipped, repaired by handle; LLM sees the guide.

Broken is deliberately a single flag (not a durability ladder): a broken item
stays on the sheet but ``equip_owned_item`` refuses it; damaging a worn item
unequips it first so AC drops through the ordinary reconciliation.  The GM
receives item descriptions (repair / combination knowledge lives there) and
the broken flag in its state view, and settles combinations with the
already-existing inventory_consume / inventory_add primitives.
"""

from __future__ import annotations

from typing import Any

import pytest

import test_dnd2024_failed_d20_windows as windows
import test_dnd2024_field_actions as field
from src.commands.state_items import equip_owned_item, grant_classified_item
from src.commands.state_mutation_settlement import apply_planned_state_mutations
from src.engine.state_mutation_legality import format_state_mutations_block
from src.llm.item_view import prepare_item_views
from src.rulesets.dnd2024.runtime import Dnd2024Runtime


@pytest.fixture(scope="module")
def runtime() -> Dnd2024Runtime:
    return Dnd2024Runtime()


@pytest.fixture(scope="module")
def bundle(runtime: Dnd2024Runtime):
    return runtime.load_bundle("en")


def _fighter_with_shield(runtime: Dnd2024Runtime, bundle: Any) -> dict[str, Any]:
    sheet = windows._fighter(runtime, 2)
    grant_classified_item(sheet, "Shield", "equipment", item_ref="item:shield")
    assert equip_owned_item(sheet, "Shield", slot="off_hand", item_ref="item:shield")
    runtime._reconciler(bundle).reconcile(sheet, frozenset({"equipment", "inventory"}))
    return sheet


def _instance_of(sheet: dict[str, Any]) -> Any:
    return field._instance(sheet, uid="gm")


def _shield_inventory_row(instance: Any) -> dict[str, Any]:
    rows = [
        row for row in instance.get_character_sheet("gm").get("inventory") or []
        if isinstance(row, dict) and row.get("name") == "Shield"
    ]
    assert len(rows) == 1, rows
    return rows[0]


def test_damaging_worn_item_unequips_and_blocks_equip_until_repaired(runtime, bundle) -> None:
    sheet = _fighter_with_shield(runtime, bundle)
    baseline_ac = int(sheet["armor_class"])
    instance = _instance_of(sheet)
    shield_instance = next(
        str(row.get("instance_id") or "")
        for row in instance.get_character_sheet("gm")["equipment"]
        if row.get("name") == "Shield"
    )

    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_damage", "item_instance_id": shield_instance,
         "reason": "bent by an ogre"},
    ], runtime=runtime)

    assert receipts == [{
        "player": "gm",
        "character_name": "Hero",
        "kind": "inventory_damage",
        "item": "Shield",
        "reason": "bent by an ogre",
        "item_instance_id": shield_instance,
        "item_ref": "item:shield",
        "status": "applied",
        "broken": True,
    }]
    after = instance.get_character_sheet("gm")
    # Worn item was put back in the pack and no longer contributes AC.
    assert all(row.get("name") != "Shield" for row in after["equipment"])
    assert int(after["armor_class"]) == baseline_ac - 2
    assert after["ruleset_character"]["derived"]["armor_class"] == baseline_ac - 2
    state = after["ruleset_character"]["equipment"]["item_state"][shield_instance]
    assert state["broken"] is True
    assert state["broken_reason"] == "bent by an ogre"
    row = _shield_inventory_row(instance)
    assert row["instance_id"] == shield_instance
    assert row["broken"] is True
    assert row["broken_reason"] == "bent by an ogre"

    # Broken cannot be equipped: the row is refused and stays in the pack.
    assert equip_owned_item(after, "Shield", slot="off_hand", instance_id=shield_instance) is False
    assert _shield_inventory_row(instance)["instance_id"] == shield_instance
    assert all(row.get("name") != "Shield" for row in after["equipment"])

    # Repair clears the mark (canonical shape restored) and the item equips again.
    repaired = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_repair", "item_instance_id": shield_instance},
    ], runtime=runtime)
    assert repaired[0]["status"] == "applied"
    assert repaired[0]["item"] == "Shield"
    assert repaired[0]["item_instance_id"] == shield_instance
    assert repaired[0]["broken"] is False
    live = instance.get_character_sheet("gm")
    assert shield_instance not in (live["ruleset_character"]["equipment"].get("item_state") or {})
    repaired_row = _shield_inventory_row(instance)
    assert "broken" not in repaired_row
    assert equip_owned_item(live, "Shield", slot="off_hand", instance_id=shield_instance) is True
    runtime._reconciler(bundle).reconcile(live, frozenset({"equipment", "inventory"}))
    assert int(live["armor_class"]) == baseline_ac


def test_damage_receipt_block_tells_the_narrator(runtime, bundle) -> None:
    sheet = _fighter_with_shield(runtime, bundle)
    instance = _instance_of(sheet)
    shield_instance = next(
        str(row.get("instance_id") or "")
        for row in instance.get_character_sheet("gm")["equipment"]
        if row.get("name") == "Shield"
    )
    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_damage", "item_instance_id": shield_instance},
    ], runtime=runtime)
    from src.engine import module_hooks

    module_hooks.record(instance, module_hooks.STATE_MUTATIONS, receipts)
    block = format_state_mutations_block(instance)
    assert f"broke Shield [{shield_instance}]" in block
    assert "cannot be equipped until repaired" in block


def test_inventory_add_broken_is_its_own_instance_and_cannot_equip(runtime) -> None:
    instance = _instance_of(windows._fighter(runtime, 2))
    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1},
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1,
         "broken": True, "reason": "snapped"},
        {"player": "gm", "kind": "inventory_add", "item": "Broken Blade Token", "quantity": 1,
         "broken": True},
    ], runtime=runtime)
    assert [r["status"] for r in receipts] == ["applied", "applied", "applied"]
    intact_id = receipts[0]["item_instance_id"]
    broken_id = receipts[1]["item_instance_id"]
    token_id = receipts[2]["item_instance_id"]
    assert broken_id != intact_id and token_id not in (intact_id, broken_id)
    assert receipts[1]["broken"] is True
    assert receipts[1]["item"] == "Longsword"
    assert receipts[1]["item_ref"] == "item:longsword"

    live = instance.get_character_sheet("gm")
    swords = [row for row in live["inventory"] if row.get("name") == "Longsword"]
    assert {row["instance_id"] for row in swords} == {intact_id, broken_id}
    broken_row = next(row for row in swords if row["instance_id"] == broken_id)
    assert broken_row["broken"] is True
    assert broken_row.get("broken_reason") == "snapped"
    token = next(row for row in live["inventory"] if row["instance_id"] == token_id)
    assert token["broken"] is True
    canonical_state = live["ruleset_character"]["equipment"]["item_state"]
    assert canonical_state[broken_id]["broken"] is True
    # A name-only (non-catalog) row has no canonical item identity; its live
    # row flag is the only carrier, which is enough for the equip gate.
    assert token_id not in canonical_state

    # The intact blade equips; the broken one (even with an explicit handle) does not.
    assert equip_owned_item(live, "Longsword", slot="main_hand", instance_id=intact_id) is True
    assert equip_owned_item(live, "Longsword", slot="main_hand", instance_id=broken_id) is False
    assert any(
        row.get("instance_id") == broken_id for row in live["inventory"]
    )
    assert all(
        row.get("instance_id") != broken_id for row in live["equipment"]
    )


def test_damage_and_repair_by_ambiguous_name_reject_with_candidates(runtime) -> None:
    instance = _instance_of(windows._fighter(runtime, 2))
    apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1},
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1},
    ], runtime=runtime)
    before = [
        (row.get("instance_id"), bool(row.get("broken")))
        for row in instance.get_character_sheet("gm")["inventory"]
        if row.get("name") == "Longsword"
    ]
    assert len(before) == 2

    receipts = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_damage", "item": "Longsword"},
        {"player": "gm", "kind": "inventory_repair", "item": "Longsword"},
    ], runtime=runtime)
    for receipt in receipts:
        assert receipt["status"] == "rejected"
        assert receipt["code"] == "ITEM_AMBIGUOUS"
        assert len(receipt["candidates"]) == 2
        assert {c["item_instance_id"] for c in receipt["candidates"]} == {
            item_id for item_id, _ in before
        }
    after = [
        (row.get("instance_id"), bool(row.get("broken")))
        for row in instance.get_character_sheet("gm")["inventory"]
        if row.get("name") == "Longsword"
    ]
    assert after == before


def test_llm_view_exposes_broken_flag_and_item_description_without_touching_live_rows(
    runtime, bundle,
) -> None:
    sheet = _fighter_with_shield(runtime, bundle)
    instance = _instance_of(sheet)
    live = instance.get_character_sheet("gm")
    live_equipment_before = [dict(row) for row in live["equipment"]]
    shield_instance = next(
        str(row.get("instance_id") or "")
        for row in live["equipment"]
        if row.get("name") == "Shield"
    )
    apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_damage", "item_instance_id": shield_instance},
    ], runtime=runtime)

    view = runtime.build_llm_view(instance)
    view_sheet = view["players"]["gm"]["character_sheet"]
    description = bundle.get("item", "shield").get("description")
    assert description
    view_shield = next(
        row for row in view_sheet["inventory"]
        if isinstance(row, dict) and row.get("instance_id") == shield_instance
    )
    assert view_shield["broken"] is True
    assert view_shield["description"] == description
    # Live rows are untouched by the view enrichment (no description leaked).
    live_after = instance.get_character_sheet("gm")
    assert all("description" not in row for row in live_after["inventory"])
    assert all("description" not in row for row in live_after["equipment"])
    # Damaging the worn shield took only it off the equipment list.
    assert all(row.get("name") != "Shield" for row in live_after["equipment"])
    assert len(live_after["equipment"]) == len(live_equipment_before) - 1

    prepare_item_views(instance, view, "")
    pdata = view["players"]["gm"]
    handle = next(
        entry for entry in pdata["item_handles"]
        if entry.get("instance_id") == shield_instance
    )
    assert handle["broken"] is True
    assert "description" not in handle
    detail = next(
        row for row in pdata["item_details"]
        if row.get("instance_id") == shield_instance
    )
    assert detail["broken"] is True
    assert detail["description"] == description
    # Ruleset-authoritative characters expose identity only through item_handles.
    assert "inventory" not in view_sheet and "equipment" not in view_sheet


def test_reconciling_catalog_conditions_keeps_narrative_item_damage() -> None:
    from src.rulesets.dnd2024.character.item_condition import sync_live_row_conditions

    narrative = {"instance_id": "inst-1", "name": "Cracked family seal", "broken": True}
    catalog = {"instance_id": "inst-2", "item_ref": "item:shield"}
    sheet = {
        "ruleset_character": {"equipment": {"item_state": {"inst-2": {"broken": True}}}},
        "inventory": [narrative, catalog],
    }
    assert sync_live_row_conditions(sheet)
    assert narrative["broken"] is True
    assert catalog["broken"] is True


def test_gm_can_consume_broken_item_and_grant_result_in_one_batch(runtime) -> None:
    """No recipe engine: once the condition is met the GM settles with primitives."""

    instance = _instance_of(windows._fighter(runtime, 2))
    added = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:dagger", "quantity": 1,
         "broken": True},
    ], runtime=runtime)
    assert added[0]["status"] == "applied"
    broken_dagger = added[0]["item_instance_id"]

    settled = apply_planned_state_mutations(instance, [
        {"player": "gm", "kind": "inventory_consume", "item_instance_id": broken_dagger,
         "quantity": 1, "reason": "reforged"},
        {"player": "gm", "kind": "inventory_add", "item_ref": "item:dagger", "quantity": 1,
         "reason": "reforged"},
    ], runtime=runtime)
    assert [receipt["status"] for receipt in settled] == ["applied", "applied"]
    assert settled[0]["item_instance_id"] == broken_dagger
    assert settled[1]["item"] == "Dagger"
    assert settled[1]["item_instance_id"] != broken_dagger
    live = instance.get_character_sheet("gm")
    assert any(
        row.get("name") == "Dagger"
        and row.get("instance_id") == settled[1]["item_instance_id"]
        and row.get("broken") is not True
        for row in live["inventory"]
    )
    assert all(
        row.get("instance_id") != broken_dagger for row in live["inventory"]
    )
