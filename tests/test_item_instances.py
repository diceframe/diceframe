"""Generic item instance identity (S0-ID1, layer A).

Covers the generic layer: deterministic id minting, numbering legacy rows,
stack splitting, container round-trips, target syntax, and persistence across
character cards / generation.  Ruleset-scoped state lives in
``tests/rulesets/test_dnd2024_item_instances.py``.
"""

from __future__ import annotations

import asyncio
import json
import logging
from types import SimpleNamespace

import pytest

from src.commands.item_instances import (
    ITEM_INSTANCE_SEQUENCE,
    ItemIdentityError,
    ensure_item_instance_ids,
    find_instance_row,
    format_item_target,
    is_item_instance_id,
    mint_item_instance_id,
    parse_item_target,
    split_instance_stack,
)
from src.commands.state_items import (
    append_inventory_item,
    append_unique_equipment,
    equip_owned_item,
    grant_classified_item,
    remove_destroyed_item,
    return_equipment_to_inventory,
    take_from_inventory,
    unequip_item,
)
from src.compat.characters import normalize_character_sheet


# ---------- 1. minting ----------


def test_mint_starts_at_one_and_persists_counter() -> None:
    sheet: dict = {}
    assert mint_item_instance_id(sheet) == "inst-1"
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 1
    assert mint_item_instance_id(sheet) == "inst-2"
    assert mint_item_instance_id(sheet) == "inst-3"
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 3


def test_mint_is_deterministic_for_same_sequence() -> None:
    first: dict = {"item_instance_sequence": 41}
    second: dict = {"item_instance_sequence": 41}
    assert mint_item_instance_id(first) == mint_item_instance_id(second) == "inst-42"


@pytest.mark.parametrize("bad", [True, False, -1, "3", 1.5, []])
def test_mint_rejects_corrupt_counter(bad: object) -> None:
    with pytest.raises(ItemIdentityError):
        mint_item_instance_id({ITEM_INSTANCE_SEQUENCE: bad})


def test_mint_rejects_non_dict_container() -> None:
    with pytest.raises(ItemIdentityError):
        mint_item_instance_id([])  # type: ignore[arg-type]


# ---------- 2. grants: rows are instances, never merged ----------


def test_two_grants_produce_two_rows_with_distinct_ids() -> None:
    sheet: dict = {}
    append_inventory_item(sheet, "治疗药水", qty=1, item_ref="item:potion_of_healing")
    append_inventory_item(sheet, "治疗药水", qty=1, item_ref="item:potion_of_healing")
    rows = sheet["inventory"]
    assert len(rows) == 2
    assert {row["instance_id"] for row in rows} == {"inst-1", "inst-2"}
    assert all(row["qty"] == 1 for row in rows)
    assert all(row["item_ref"] == "item:potion_of_healing" for row in rows)


def test_single_grant_with_qty_is_one_stack_instance() -> None:
    sheet: dict = {}
    append_inventory_item(sheet, "箭矢", qty=20)
    assert sheet["inventory"] == [{
        "name": "箭矢", "qty": 20, "effect": "", "quality": "common",
        "instance_id": "inst-1",
    }]


def test_legacy_rows_get_ids_in_inventory_then_equipment_order() -> None:
    sheet: dict = {
        "inventory": [{"name": "药水", "qty": 2}, {"name": "绳子", "qty": 1}],
        "equipment": [{"name": "长剑"}, {"name": "盾牌"}],
    }
    assert ensure_item_instance_ids(sheet) is True
    assert [row["instance_id"] for row in sheet["inventory"]] == ["inst-1", "inst-2"]
    assert [row["instance_id"] for row in sheet["equipment"]] == ["inst-3", "inst-4"]
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 4
    # Idempotent: a second pass changes nothing.
    assert ensure_item_instance_ids(sheet) is False
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 4


def test_existing_ids_survive_reordering_and_second_pass() -> None:
    sheet: dict = {
        "inventory": [
            {"name": "A", "qty": 1, "instance_id": "inst-5"},
            {"name": "B", "qty": 1, "instance_id": "inst-2"},
        ],
        "item_instance_sequence": 5,
    }
    assert ensure_item_instance_ids(sheet) is False
    sheet["inventory"].reverse()
    assert ensure_item_instance_ids(sheet) is False
    assert {row["name"]: row["instance_id"] for row in sheet["inventory"]} == {
        "A": "inst-5", "B": "inst-2",
    }


@pytest.mark.parametrize("bad", ["eq-1", "inst-01", "INST-1", "inst-0", "inst-", "inst-x"])
def test_ensure_rejects_malformed_instance_ids(bad: str) -> None:
    sheet: dict = {"inventory": [{"name": "A", "qty": 1, "instance_id": bad}]}
    with pytest.raises(ItemIdentityError):
        ensure_item_instance_ids(sheet)


def test_ensure_rejects_duplicate_instance_ids() -> None:
    sheet: dict = {"inventory": [
        {"name": "A", "qty": 1, "instance_id": "inst-1"},
        {"name": "B", "qty": 1, "instance_id": "inst-1"},
    ]}
    with pytest.raises(ItemIdentityError):
        ensure_item_instance_ids(sheet)


def test_counter_behind_existing_ids_is_repaired_with_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    sheet: dict = {
        "inventory": [{"name": "A", "qty": 1, "instance_id": "inst-4"}],
        "item_instance_sequence": 2,
    }
    with caplog.at_level(logging.WARNING, logger="trpg"):
        assert ensure_item_instance_ids(sheet) is True
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 5
    assert "behind" in caplog.text
    assert mint_item_instance_id(sheet) == "inst-6"


# ---------- 3. taking from stacks ----------


def test_take_one_from_stack_splits_new_id_and_keeps_stack_id() -> None:
    sheet: dict = {"inventory": [
        {"name": "治疗药水", "qty": 3, "instance_id": "inst-1",
         "item_ref": "item:potion"},
    ], ITEM_INSTANCE_SEQUENCE: 1}
    entry = take_from_inventory(sheet, "治疗药水", "item:potion")
    assert entry is not None
    assert entry["qty"] == 1
    assert entry["instance_id"] == "inst-2"
    assert sheet["inventory"] == [
        {"name": "治疗药水", "qty": 2, "instance_id": "inst-1",
         "item_ref": "item:potion"},
    ]
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 2


def test_take_last_copy_moves_row_and_keeps_its_id() -> None:
    sheet: dict = {"inventory": [
        {"name": "治疗药水", "qty": 1, "instance_id": "inst-1"},
    ], ITEM_INSTANCE_SEQUENCE: 1}
    entry = take_from_inventory(sheet, "治疗药水")
    assert entry is not None
    assert entry["instance_id"] == "inst-1"
    assert sheet["inventory"] == []
    # The retired id is never handed out again.
    assert mint_item_instance_id(sheet) == "inst-2"


def test_equip_from_stack_splits_and_unequip_keeps_id_without_merging() -> None:
    sheet: dict = {"inventory": [
        {"name": "长剑", "qty": 2, "instance_id": "inst-1", "item_ref": "item:longsword"},
    ], ITEM_INSTANCE_SEQUENCE: 1}
    assert equip_owned_item(sheet, "长剑", item_ref="item:longsword") is True
    equipped = sheet["equipment"]
    assert len(equipped) == 1
    equipped_id = equipped[0]["instance_id"]
    assert equipped_id == "inst-2"
    assert sheet["inventory"] == [
        {"name": "长剑", "qty": 1, "instance_id": "inst-1", "item_ref": "item:longsword"},
    ]

    assert unequip_item(sheet, "长剑") is True
    assert sheet["equipment"] == []
    assert len(sheet["inventory"]) == 2
    assert {row["instance_id"] for row in sheet["inventory"]} == {"inst-1", "inst-2"}
    assert all(row["qty"] == 1 for row in sheet["inventory"])


def test_inventory_equipment_roundtrip_preserves_instance_id() -> None:
    sheet: dict = {"inventory": [], "equipment": [], ITEM_INSTANCE_SEQUENCE: 0}
    append_inventory_item(sheet, "长剑", item_ref="item:longsword")
    instance_id = sheet["inventory"][0]["instance_id"]
    assert equip_owned_item(sheet, "长剑", item_ref="item:longsword") is True
    assert sheet["equipment"][0]["instance_id"] == instance_id
    assert unequip_item(sheet, "长剑") is True
    assert sheet["inventory"][0]["instance_id"] == instance_id


def test_equip_targets_one_copy_by_instance_id() -> None:
    sheet: dict = {"inventory": [
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-1"},
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-2"},
    ], ITEM_INSTANCE_SEQUENCE: 2}
    # Ambiguous bare ref: fail closed instead of grabbing the first row.
    assert equip_owned_item(sheet, "长剑", item_ref="item:longsword") is False
    assert len(sheet["inventory"]) == 2
    assert equip_owned_item(
        sheet, "长剑", item_ref="item:longsword", instance_id="inst-2",
    ) is True
    assert sheet["equipment"][0]["instance_id"] == "inst-2"
    assert sheet["inventory"][0]["instance_id"] == "inst-1"


def test_append_unique_equipment_and_grant_give_ids() -> None:
    sheet: dict = {}
    append_unique_equipment(sheet, "长剑")
    append_unique_equipment(sheet, "长剑")
    assert len(sheet["equipment"]) == 1
    assert sheet["equipment"][0]["instance_id"] == "inst-1"
    grant_classified_item(sheet, "治疗药水", category="", qty=2, item_ref="item:potion_of_healing")
    assert sheet["inventory"][0]["instance_id"] == "inst-2"
    assert sheet["inventory"][0]["qty"] == 2


def test_destroy_by_instance_leaves_sibling_copy_alone() -> None:
    sheet: dict = {"inventory": [
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-1"},
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-2"},
    ], ITEM_INSTANCE_SEQUENCE: 2}
    assert remove_destroyed_item(
        sheet, "item:longsword", instance_id="inst-1",
    ) is True
    assert [row["instance_id"] for row in sheet["inventory"]] == ["inst-2"]
    # Replaying the same batch is a no-op.
    assert remove_destroyed_item(
        sheet, "item:longsword", instance_id="inst-1",
    ) is False


def test_destroy_with_bare_ref_refuses_multiple_copies() -> None:
    sheet: dict = {"inventory": [
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-1"},
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-2"},
    ], ITEM_INSTANCE_SEQUENCE: 2}
    with pytest.raises(ItemIdentityError):
        remove_destroyed_item(sheet, "item:longsword")
    assert len(sheet["inventory"]) == 2
    # Unique match still works for legacy events.
    single: dict = {"inventory": [
        {"name": "长剑", "qty": 1, "item_ref": "item:longsword", "instance_id": "inst-1"},
    ], ITEM_INSTANCE_SEQUENCE: 1}
    assert remove_destroyed_item(single, "item:longsword") is True
    assert single["inventory"] == []


def test_return_equipment_rejects_duplicate_instance_id() -> None:
    sheet: dict = {
        "inventory": [{"name": "长剑", "qty": 1, "instance_id": "inst-1"}],
        "equipment": [],
        ITEM_INSTANCE_SEQUENCE: 1,
    }
    with pytest.raises(ItemIdentityError):
        return_equipment_to_inventory(sheet, {"name": "长剑", "instance_id": "inst-1"})


# ---------- 4. splitting helper ----------


def test_split_instance_stack_mints_pieces_and_keeps_origin() -> None:
    sheet: dict = {"item_instance_sequence": 10}
    rows: list[dict] = [{"name": "法杖", "qty": 3, "instance_id": "inst-1"}]
    created = split_instance_stack(rows, "inst-1", container=sheet, copies=2)
    assert [row["instance_id"] for row in created] == ["inst-11", "inst-12"]
    assert all(row["qty"] == 1 for row in created)
    assert rows[0] == {"name": "法杖", "qty": 1, "instance_id": "inst-1"}
    assert len(rows) == 3
    assert find_instance_row(rows, "inst-11") is not None


def test_split_instance_stack_rejects_underfull_stack() -> None:
    sheet: dict = {"item_instance_sequence": 0}
    rows: list[dict] = [{"name": "法杖", "qty": 1, "instance_id": "inst-1"}]
    with pytest.raises(ItemIdentityError):
        split_instance_stack(rows, "inst-1", container=sheet, copies=1)


# ---------- 5. target syntax ----------


def test_parse_and_format_item_target() -> None:
    assert parse_item_target("item:longsword") == ("item:longsword", None)
    assert parse_item_target("item:longsword@inst-7") == ("item:longsword", "inst-7")
    assert format_item_target("item:longsword", None) == "item:longsword"
    assert format_item_target("item:longsword", "inst-7") == "item:longsword@inst-7"


@pytest.mark.parametrize(
    "bad",
    [
        "", "longsword", "item:", "item:x@", "item:x@inst-0", "item:x@inst-01",
        "item:x@inst-1@inst-2", "item:x@eq-1", "item:@inst-1", "item:a b",
        None, 42,
    ],
)
def test_parse_item_target_rejects_malformed(bad: object) -> None:
    with pytest.raises(ItemIdentityError):
        parse_item_target(bad)


def test_format_rejects_already_addressed_ref() -> None:
    with pytest.raises(ItemIdentityError):
        format_item_target("item:longsword@inst-1", "inst-2")


def test_is_item_instance_id() -> None:
    assert is_item_instance_id("inst-1")
    assert is_item_instance_id("inst-120")
    assert not is_item_instance_id("inst-0")
    assert not is_item_instance_id("inst-01")
    assert not is_item_instance_id("eq-1")
    assert not is_item_instance_id(1)


# ---------- 6. normalize / card / generation persistence ----------


def test_normalize_character_sheet_assigns_ids_once() -> None:
    sheet: dict = {
        "equipment": [{"name": "长剑", "slot": "main_hand"}],
        "inventory": [{"name": "药水", "qty": 2}],
    }
    normalize_character_sheet(sheet)
    # Numbering order is inventory first, then equipment.
    assert sheet["inventory"][0]["instance_id"] == "inst-1"
    assert sheet["equipment"][0]["instance_id"] == "inst-2"
    assert sheet[ITEM_INSTANCE_SEQUENCE] == 2
    ids_before = (
        [row["instance_id"] for row in sheet["inventory"]],
        [row["instance_id"] for row in sheet["equipment"]],
        sheet[ITEM_INSTANCE_SEQUENCE],
    )
    normalize_character_sheet(sheet)
    assert ensure_item_instance_ids(sheet) is False
    assert (
        [row["instance_id"] for row in sheet["inventory"]],
        [row["instance_id"] for row in sheet["equipment"]],
        sheet[ITEM_INSTANCE_SEQUENCE],
    ) == ids_before


def test_library_card_preserves_instance_ids_and_counter() -> None:
    from src.webui.services.character_cards import to_library_card

    sheet: dict = {
        "character_name": "测试",
        "inventory": [{"name": "药水", "qty": 2, "instance_id": "inst-3"}],
        "equipment": [{"name": "长剑", "instance_id": "inst-1"}],
        ITEM_INSTANCE_SEQUENCE: 3,
    }
    card = to_library_card({"character_sheet": sheet})
    assert card["inventory"][0]["instance_id"] == "inst-3"
    assert card["equipment"][0]["instance_id"] == "inst-1"
    assert card[ITEM_INSTANCE_SEQUENCE] == 3


def test_card_export_import_roundtrip_keeps_instance_fields(tmp_path) -> None:
    from src.webui.services.character_cards import (
        CharacterCardDependencies,
        export_character_cards,
        import_character_card,
        save_character_card,
    )

    cards_path = tmp_path / "cards.json"
    dependencies = CharacterCardDependencies(cards_path=cards_path)
    card = {
        "id": "card-inst", "schema_version": 2, "character_name": "测试",
        "attributes": {}, "skills": [],
        "inventory": [{"name": "药水", "qty": 2, "instance_id": "inst-3"}],
        "equipment": [{"name": "长剑", "instance_id": "inst-1"}],
        ITEM_INSTANCE_SEQUENCE: 3,
    }
    saved = save_character_card(dependencies, card)
    assert saved["ok"] is True
    exported = export_character_cards(dependencies, ["card-inst"])
    assert exported["ok"] is True
    import base64

    imported = asyncio.run(import_character_card(
        dependencies,
        file_data=base64.b64encode(exported["payload"]).decode("ascii"),
        file_name="card-inst.json",
    ))
    assert imported["ok"] is True
    restored = imported["card"]
    assert restored["inventory"][0]["instance_id"] == "inst-3"
    assert restored["equipment"][0]["instance_id"] == "inst-1"
    assert restored[ITEM_INSTANCE_SEQUENCE] == 3


def test_generated_character_rows_have_instance_ids() -> None:
    from src.generation.creator import generate_character

    class _LLM:
        async def call(self, **kwargs):
            return SimpleNamespace(content=json.dumps({
                "character_name": "测试角色", "race": "人类", "class": "战士",
                "level": 1,
                "attributes": {"str": 12, "dex": 10, "con": 10, "int": 10,
                               "wis": 10, "cha": 10},
                "hp": 40, "max_hp": 40, "skills": [],
                "equipment": [{"name": "长剑", "type": "weapon", "damage": 8,
                               "slot": "main_hand", "quality": "common"}],
                "inventory": [{"name": "火把", "qty": 5, "effect": ""}],
                "background": "",
            }, ensure_ascii=False), total_tokens=0)

    result = asyncio.run(generate_character(_LLM(), "生成角色", language="zh-CN"))
    assert result is not None
    # Numbering order is inventory first, then equipment.
    assert result["inventory"][0]["instance_id"] == "inst-1"
    assert result["equipment"][0]["instance_id"] == "inst-2"
    assert result[ITEM_INSTANCE_SEQUENCE] == 2
