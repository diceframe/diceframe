"""Tests for Wave 4B server-validated dual-track state_mutations tool."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace

from src.engine import module_hooks
import src.engine.modules.world_reports  # noqa: F401 - register STATE_MUTATIONS hook
from src.commands.state_mutation_settlement import apply_planned_state_mutations
from src.engine.state_mutation_legality import format_state_mutations_block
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


def test_state_mutations_guidance_grounds_recipes_in_content() -> None:
    schema = DICE_CHECKS_TOOL["function"]["parameters"]["properties"]["state_mutations"]
    description = schema["description"]
    assert "never invent a combination" not in description
    assert "treat that content as the recipe" in description
    assert "existing catalog item_ref" in description
    assert "module text" in description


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
    assert [(row["name"], row["qty"]) for row in inv] == [("Healing Potion", 1)]
    assert all(row.get("instance_id") for row in inv)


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
    assert [(row["name"], row["qty"]) for row in inv] == [("Arrow", 8), ("Silver Key", 1)]
    assert all(row.get("instance_id") for row in inv)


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


class _ItemRefRuntime:
    """Minimal ruleset hook: catalog resolution (no reconciliation protocol)."""

    def __init__(self, names: dict[str, str]) -> None:
        self.names = dict(names)
        self.calls: list[tuple[str, str]] = []

    def resolve_item_reference(self, item_ref: str, locale: str = "") -> str | None:
        self.calls.append((item_ref, locale))
        return self.names.get(item_ref)


class _ReconcilingRuntime(_ItemRefRuntime):
    """Ruleset hook that also opts into character reconciliation."""

    def __init__(self, names: dict[str, str] | None = None) -> None:
        super().__init__(names or {})
        self.reconciled: list[tuple[str, frozenset[str]]] = []

    def reconcile_character_state(self, instance, uid, changed_domains) -> None:
        self.reconciled.append((uid, changed_domains))
        return None


def _sheet_ids(sheet: dict) -> dict[str, str]:
    found: dict[str, str] = {}
    for bucket in ("inventory", "equipment"):
        for row in sheet.get(bucket) or []:
            if isinstance(row, dict) and row.get("name") not in found:
                found[row["name"]] = str(row.get("instance_id") or "")
    return found


def test_inventory_consume_by_instance_handle_covers_inventory_and_equipment() -> None:
    from src.commands.item_instances import ensure_item_instance_ids

    instance = _make_instance({
        "p1": {
            "character_name": "Aria",
            "character_sheet": {
                "inventory": [
                    {"name": "Healing Potion", "qty": 2},
                    {"name": "Longsword", "qty": 1, "item_ref": "item:longsword"},
                ],
                "equipment": [
                    {"name": "Shield", "qty": 1, "slot": "off_hand", "item_ref": "item:shield"},
                ],
            },
        },
    })
    sheet = instance.players["p1"]["character_sheet"]
    ensure_item_instance_ids(sheet)
    ids = _sheet_ids(sheet)

    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": ids["Shield"], "quantity": 2},
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": ids["Shield"], "quantity": 1},
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": ids["Healing Potion"], "quantity": 3},
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": "not-an-id", "quantity": 1},
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": "inst-99", "quantity": 1},
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": ids["Healing Potion"], "quantity": 2},
    ])

    assert receipts[0]["status"] == "rejected"
    assert receipts[0]["code"] == "ITEM_INSUFFICIENT"
    assert receipts[0]["available"] == 1
    assert receipts[1]["status"] == "applied"
    assert receipts[1]["item"] == "Shield"
    assert receipts[1]["item_instance_id"] == ids["Shield"]
    assert receipts[1]["slot"] == "off_hand"
    assert receipts[1]["item_ref"] == "item:shield"
    assert receipts[1]["remaining"] == 0
    assert receipts[2]["status"] == "rejected"
    assert receipts[2]["code"] == "ITEM_INSUFFICIENT"
    assert receipts[2]["available"] == 2
    assert receipts[3]["status"] == "rejected"
    assert receipts[3]["code"] == "ITEM_TARGET_INVALID"
    assert receipts[4]["status"] == "rejected"
    assert receipts[4]["code"] == "ITEM_NOT_OWNED"
    assert receipts[5]["status"] == "applied"
    assert receipts[5]["remaining"] == 0
    assert sheet["equipment"] == []
    assert [(row["name"], row["qty"]) for row in sheet["inventory"]] == [("Longsword", 1)]


def test_name_consume_refuses_ambiguous_rows_with_handle_candidates() -> None:
    from src.commands.item_instances import ensure_item_instance_ids

    instance = _make_instance({
        "p1": {
            "character_name": "Aria",
            "character_sheet": {
                "inventory": [
                    {"name": "Longsword", "qty": 1},
                    {"name": "Longsword", "qty": 1},
                    {"name": "Dagger", "qty": 1},
                ],
                "equipment": [
                    {"name": "Dagger", "qty": 1, "slot": "off_hand"},
                    {"name": "Shield", "qty": 1, "slot": "off_hand"},
                ],
            },
        },
    })
    sheet = instance.players["p1"]["character_sheet"]
    ensure_item_instance_ids(sheet)
    swords = [row["instance_id"] for row in sheet["inventory"] if row["name"] == "Longsword"]

    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_consume", "item": "Longsword", "quantity": 1},
        {"player": "p1", "kind": "inventory_consume", "item": "Dagger", "quantity": 1},
        {"player": "p1", "kind": "inventory_consume", "item_instance_id": swords[1], "quantity": 1},
        {"player": "p1", "kind": "inventory_consume", "item": "Shield", "quantity": 1},
    ])

    ambiguous = receipts[0]
    assert ambiguous["status"] == "rejected"
    assert ambiguous["code"] == "ITEM_AMBIGUOUS"
    assert [c["item_instance_id"] for c in ambiguous["candidates"]] == swords
    assert all("slot" not in c for c in ambiguous["candidates"])

    daggers = receipts[1]
    assert daggers["status"] == "rejected" and daggers["code"] == "ITEM_AMBIGUOUS"
    by_slot = {c.get("slot", "inventory"): c for c in daggers["candidates"]}
    assert set(by_slot) == {"inventory", "off_hand"}
    assert by_slot["off_hand"]["name"] == "Dagger"

    assert receipts[2]["status"] == "applied"
    assert receipts[2]["item_instance_id"] == swords[1]
    assert [row["instance_id"] for row in sheet["inventory"] if row["name"] == "Longsword"] == [swords[0]]

    assert receipts[3]["status"] == "applied"
    assert [row["name"] for row in sheet["equipment"]] == ["Dagger"]


def test_format_state_mutations_block_renders_handles_and_candidates() -> None:
    instance = _make_instance({})
    module_hooks.record(instance, module_hooks.STATE_MUTATIONS, [
        {
            "player": "p1", "character_name": "Aria",
            "kind": "inventory_consume", "item": "Shield", "quantity": 1,
            "status": "applied", "remaining": 0,
            "item_instance_id": "inst-3", "slot": "off_hand",
        },
        {
            "player": "p1", "character_name": "Aria",
            "kind": "inventory_consume", "item": "Longsword", "quantity": 1,
            "status": "rejected", "code": "ITEM_AMBIGUOUS",
            "candidates": [
                {"item_instance_id": "inst-1", "name": "Longsword", "qty": 1},
                {"item_instance_id": "inst-2", "name": "Longsword", "qty": 1, "slot": "main_hand"},
            ],
        },
    ])

    block = format_state_mutations_block(instance)
    assert "APPLIED: Aria consumed 1x Shield [inst-3, off_hand] (remaining: 0)." in block
    assert "REJECTED [ITEM_AMBIGUOUS]" in block
    assert "candidates: inst-1 Longsword(1), inst-2 Longsword@main_hand(1)" in block


def test_inventory_add_with_item_ref_uses_catalog_identity() -> None:
    instance = _make_instance({
        "p1": {
            "character_name": "Kael",
            "character_sheet": {
                "inventory": [],
                "ruleset_character": {"locale": "zh-CN"},
            },
        },
    })
    runtime = _ItemRefRuntime({"item:longsword": "长剑"})

    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 2},
        {"player": "p1", "kind": "inventory_add", "item_ref": "item:not_real", "quantity": 1},
        {"player": "p1", "kind": "inventory_add", "item_ref": "item:longsword", "item": "误命名的剑", "quantity": 1},
    ], runtime=runtime)

    assert receipts[0]["status"] == "applied"
    assert receipts[0]["item"] == "长剑"
    assert receipts[0]["item_ref"] == "item:longsword"
    assert receipts[0]["item_instance_id"] == "inst-1"
    assert receipts[0]["remaining"] == 2
    assert receipts[1]["status"] == "rejected"
    assert receipts[1]["code"] == "ITEM_REF_UNKNOWN"
    assert receipts[2]["status"] == "applied"
    assert receipts[2]["item"] == "长剑"
    assert receipts[2]["item_instance_id"] == "inst-2"
    assert runtime.calls == [("item:longsword", "zh-CN"), ("item:not_real", "zh-CN"), ("item:longsword", "zh-CN")]

    rows = instance.players["p1"]["character_sheet"]["inventory"]
    assert rows == [
        {"name": "长剑", "qty": 2, "item_ref": "item:longsword", "instance_id": "inst-1"},
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-2"},
    ]


def test_inventory_add_item_ref_requires_runtime_and_respects_purchase_guard() -> None:
    instance = _make_instance({
        "p1": {
            "character_name": "Kael",
            "character_sheet": {"inventory": []},
        },
    })
    runtime = _ItemRefRuntime({"item:longsword": "长剑"})
    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1},
        {"player": "p1", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1},
    ], unpriced_intents=[{"payer_uid": "p1", "target": "长剑", "quantity": 1}])
    assert receipts[0]["status"] == "rejected" and receipts[0]["code"] == "ITEM_REF_UNKNOWN"

    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_add", "item_ref": "item:longsword", "quantity": 1},
    ], unpriced_intents=[{"payer_uid": "p1", "target": "长剑", "quantity": 1}], runtime=runtime)
    assert receipts[0]["status"] == "rejected"
    assert receipts[0]["code"] == "PURCHASE_REQUIRES_CONFIRMATION"
    assert instance.players["p1"]["character_sheet"]["inventory"] == []


def test_item_mutations_reconcile_authoritative_characters_once() -> None:
    instance = _make_instance({
        "p1": {
            "character_name": "Aria",
            "character_sheet": {
                "inventory": [{"name": "Healing Potion", "qty": 1}],
                "equipment": [],
                "ruleset_character": {"schema_version": 1},
            },
        },
        "p2": {
            "character_name": "Kael",
            "character_sheet": {"inventory": [{"name": "Torch", "qty": 1}]},
        },
    })
    runtime = _ReconcilingRuntime()

    receipts = apply_planned_state_mutations(instance, [
        {"player": "p1", "kind": "inventory_consume", "item": "Healing Potion", "quantity": 1},
        {"player": "p1", "kind": "inventory_add", "item": "Torch", "quantity": 1},
        {"player": "p2", "kind": "inventory_consume", "item": "Torch", "quantity": 1},
    ], runtime=runtime)

    assert all(receipt["status"] == "applied" for receipt in receipts)
    assert runtime.reconciled == [("p1", frozenset({"equipment", "inventory"}))]
