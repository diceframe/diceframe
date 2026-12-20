"""Tests for Wave 4B server-validated dual-track state_mutations tool."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from src.engine import module_hooks
import src.engine.modules.world_reports  # noqa: F401 - register STATE_MUTATIONS hook
from src.engine.state_mutation_legality import (
    apply_planned_state_mutations,
    format_state_mutations_block,
)
from src.llm.tools import DICE_CHECKS_TOOL, build_dice_checks_tool


def _make_instance(players: dict) -> SimpleNamespace:
    return SimpleNamespace(players=players, modules={})


def test_build_dice_checks_tool_includes_and_trims_state_mutations() -> None:
    original = deepcopy(DICE_CHECKS_TOOL)
    assert "state_mutations" in DICE_CHECKS_TOOL["function"]["parameters"]["properties"]

    with_mut = build_dice_checks_tool(include_state_mutations=True)
    assert "state_mutations" in with_mut["function"]["parameters"]["properties"]

    without_mut = build_dice_checks_tool(include_state_mutations=False)
    assert "state_mutations" not in without_mut["function"]["parameters"]["properties"]

    econ_only = build_dice_checks_tool(economy_only=True)
    assert "state_mutations" not in econ_only["function"]["parameters"]["properties"]
    assert DICE_CHECKS_TOOL == original


def test_inventory_consume_validates_ownership_and_quantity() -> None:
    instance = _make_instance({
        "p1": {
            "character_name": "Aria",
            "character_sheet": {
                "hp": 12,
                "max_hp": 15,
                "inventory": [
                    {"name": "Healing Potion", "qty": 2},
                    {"name": "Torch", "qty": 1},
                ],
            },
        },
    })

    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_consume", "item": "Healing Potion", "quantity": 1, "reason": "drank potion"},
        {"player": "p1", "kind": "inventory_consume", "item": "Torch", "quantity": 1, "reason": "lit torch"},
        {"player": "p1", "kind": "inventory_consume", "item": "Healing Potion", "quantity": 3, "reason": "too many"},
        {"player": "p1", "kind": "inventory_consume", "item": "Phoenix Feather", "quantity": 1, "reason": "hallucinated"},
    ])

    assert len(receipts) == 4
    assert receipts[0]["status"] == "applied"
    assert receipts[0]["remaining"] == 1
    assert receipts[1]["status"] == "applied"
    assert receipts[1]["remaining"] == 0
    assert receipts[2]["status"] == "rejected"
    assert receipts[2]["code"] == "ITEM_INSUFFICIENT"
    assert receipts[2]["available"] == 1
    assert receipts[3]["status"] == "rejected"
    assert receipts[3]["code"] == "ITEM_NOT_OWNED"

    # Inventory now holds only 1x Healing Potion; Torch removed at 0
    inv = instance.players["p1"]["character_sheet"]["inventory"]
    assert inv == [{"name": "Healing Potion", "qty": 1}]


def test_inventory_add_merges_and_respects_purchase_guard() -> None:
    instance = _make_instance({
        "p1": {
            "character_name": "Kael",
            "character_sheet": {
                "inventory": [{"name": "Arrow", "qty": 5}],
            },
        },
    })

    receipts = apply_planned_state_mutations(
        instance,
        [
            {"player": "p1", "kind": "inventory_add", "item": "arrow", "quantity": 3},
            {"player": "p1", "kind": "inventory_add", "item": "Silver Key", "quantity": 1},
            {"player": "p1", "kind": "inventory_add", "item": "Steel Longsword", "quantity": 1},
        ],
        unpriced_intents=[{"payer_uid": "p1", "target": "Steel Longsword", "quantity": 1}],
    )

    assert receipts[0]["status"] == "applied"
    assert receipts[0]["remaining"] == 8
    assert receipts[1]["status"] == "applied"
    assert receipts[1]["remaining"] == 1
    assert receipts[2]["status"] == "rejected"
    assert receipts[2]["code"] == "PURCHASE_REQUIRES_CONFIRMATION"

    inv = instance.players["p1"]["character_sheet"]["inventory"]
    assert inv == [{"name": "Arrow", "qty": 8}, {"name": "Silver Key", "qty": 1}]


def test_resource_delta_clamps_bounds_and_protects_authoritative_sheets() -> None:
    instance = _make_instance({
        "free": {
            "character_name": "Elena",
            "character_sheet": {
                "hp": 8,
                "max_hp": 12,
                "san": 55,
                "max_san": 99,
                "resources": {"mana": {"current": 4, "min": 0, "max": 10}},
            },
        },
        "auth": {
            "character_name": "Thorin",
            "character_sheet": {
                "hp": 20,
                "max_hp": 24,
                "ruleset_character": {"schema_version": 1},
            },
        },
    })

    receipts = apply_planned_state_mutations(instance, [
        {"player": "free", "kind": "resource_delta", "resource": "hp", "delta": 10},
        {"player": "free", "kind": "resource_delta", "resource": "mana", "delta": -10},
        {"player": "free", "kind": "resource_delta", "resource": "san", "delta": -5},
        {"player": "free", "kind": "resource_delta", "resource": "nonexistent_stat", "delta": 5},
        {"player": "auth", "kind": "resource_delta", "resource": "hp", "delta": -5},
    ])

    assert receipts[0]["status"] == "applied"
    assert receipts[0]["after"] == 12  # clamped to max_hp
    assert receipts[1]["status"] == "applied"
    assert receipts[1]["after"] == 0  # clamped to min
    assert receipts[2]["status"] == "applied"
    assert receipts[2]["after"] == 50
    assert receipts[3]["status"] == "rejected"
    assert receipts[3]["code"] == "RESOURCE_UNKNOWN"
    assert receipts[4]["status"] == "rejected"
    assert receipts[4]["code"] == "AUTHORITATIVE_SHEET_PROTECTED"
    assert instance.players["auth"]["character_sheet"]["hp"] == 20


def test_format_state_mutations_block_renders_applied_and_rejected() -> None:
    instance = _make_instance({})
    module_hooks.record(instance, module_hooks.STATE_MUTATIONS, [
        {
            "player": "p1",
            "character_name": "Aria",
            "kind": "inventory_consume",
            "item": "Healing Potion",
            "quantity": 1,
            "status": "applied",
            "remaining": 1,
        },
        {
            "player": "p1",
            "character_name": "Aria",
            "kind": "inventory_consume",
            "item": "Phoenix Feather",
            "quantity": 1,
            "status": "rejected",
            "code": "ITEM_NOT_OWNED",
            "available": 0,
        },
    ])

    block = format_state_mutations_block(instance)
    assert "[SERVER-SETTLED STATE MUTATIONS (AUTHORITATIVE)]" in block
    assert "APPLIED: Aria consumed 1x Healing Potion (remaining: 1)." in block
    assert "REJECTED [ITEM_NOT_OWNED]: Aria cannot apply inventory_consume on Phoenix Feather (available: 0)" in block
    assert "Do NOT emit duplicate USE:/LOOT:/HP:" in block
