"""T07 PR-3: reward quantity, currency, recipient and unit_value settlement."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from src.adventures.outcomes import (
    OutcomeError,
    outcomes_to_intents,
    validate_outcome,
)
from src.commands.state_items import append_inventory_item
from src.engine.game_instance import GameInstance
from src.engine.modules import adventure_runtime_state, economy_state
from src.webui.services import adventure_runtime, characters
from src.webui.services.adventure_rewards import queue_adventure_reward_intents


def _sheet(gold: int = 10) -> dict[str, Any]:
    return {
        "character_name": "Hero",
        "inventory": [],
        "gold": gold,
        "currency": {"amount": gold},
        "ruleset_character": {"equipment": {"coins_gp": gold}},
    }


def _game_with_seats() -> GameInstance:
    instance = GameInstance(
        game_key=("test", "reward-settlement", "bot"), gm_uid="gm",
    )
    instance.put_player("p1", {"character_name": "P1", "character_sheet": _sheet(10)})
    instance.put_player("p2", {"character_name": "P2", "character_sheet": _sheet(5)})
    return instance


def _payment_deps(
    instance: GameInstance, save_instance: Any = None,
) -> characters.CharacterDependencies:
    async def default_save(_inst: GameInstance) -> None:
        return None

    return characters.CharacterDependencies(
        games=characters.CharacterGameDependencies(
            get_instance=lambda _key: instance,
            parse_game_key=lambda key: tuple(str(key).split("|")),
            save_instance=save_instance or default_save,
        ),
        rules=characters.CharacterRuleDependencies(
            rules_dir=None,
            load_rule_by_id=lambda *_args: None,
            load_rule_for_game=lambda _inst: None,
            ruleset_registry=None,  # type: ignore[arg-type]
        ),
        assets=characters.CharacterAssetDependencies(
            lorebook=None,
            load_world_template=lambda *_args: None,
            avatar_file=lambda _ref: None,
            generated_image_file=lambda _ref: None,
        ),
        save_character_card=lambda card: card,
    )


# ---- outcome declarations ---------------------------------------------------


def test_currency_reward_and_quantity_intent_shapes() -> None:
    validated = validate_outcome({"type": "currency_reward", "amount": 40, "recipient_uid": "p2"})
    assert validated == {"type": "currency_reward", "amount": 40, "recipient_uid": "p2"}

    plain_item = validate_outcome({"type": "item_reward", "ref": "item:rope"})
    assert "quantity" not in plain_item

    def converter(ref: Any, source: str, recipient: str) -> dict[str, Any]:
        return {
            "kind": "item_grant", "ref": ref, "name": "Rope",
            "category": "misc", "recipient_uid": recipient,
        }

    intents = outcomes_to_intents(
        [
            {"type": "item_reward", "ref": "item:rope", "quantity": 3},
            {"type": "currency_reward", "amount": 50},
        ],
        reward_converter=converter,
        default_source="module:test",
        recipient_uid="p1",
    )
    assert intents["reward_intents"] == [
        {
            "kind": "item_grant", "ref": "item:rope", "name": "Rope",
            "category": "misc", "recipient_uid": "p1", "quantity": 3,
        },
        {"kind": "currency_grant", "amount": 50, "recipient_uid": "p1"},
    ]
    # currency_reward does not need an item converter at all.
    only_currency = outcomes_to_intents(
        [{"type": "currency_reward", "amount": 12, "recipient_uid": "p2"}],
        reward_converter=None, default_source="", recipient_uid="p1",
    )
    assert only_currency["reward_intents"] == [
        {"kind": "currency_grant", "amount": 12, "recipient_uid": "p2"},
    ]


@pytest.mark.parametrize("amount", [0, -5, True, False, 1.5, "10", None, 10_000_001])
def test_currency_reward_rejects_non_positive_or_non_int_amount(amount: Any) -> None:
    with pytest.raises(OutcomeError):
        validate_outcome({"type": "currency_reward", "amount": amount})


@pytest.mark.parametrize("extra_key", ["unit", "currency", "gp", "quantity"])
def test_currency_reward_rejects_unknown_fields(extra_key: str) -> None:
    with pytest.raises(OutcomeError, match="unknown field"):
        validate_outcome({"type": "currency_reward", "amount": 5, extra_key: 1})


@pytest.mark.parametrize("quantity", [0, -1, True, 1.5, "2", None, 1000])
def test_item_reward_quantity_bounds(quantity: Any) -> None:
    with pytest.raises(OutcomeError, match="quantity"):
        validate_outcome({"type": "item_reward", "ref": "item:rope", "quantity": quantity})


# ---- queue grouping & idempotency --------------------------------------------


def test_queue_groups_by_recipient_and_merges_currency_and_items() -> None:
    instance = _game_with_seats()
    intents = [
        {"kind": "item_grant", "name": "Torch", "category": "consumable", "quantity": 3,
         "unit_value": 0.5, "recipient_uid": "p1", "source_node_id": "n1"},
        {"kind": "currency_grant", "amount": 20, "recipient_uid": "p1", "source_node_id": "n1"},
        {"kind": "currency_grant", "amount": 30, "recipient_uid": "p1", "source_node_id": "n1"},
        {"kind": "item_grant", "name": "Rope", "category": "misc",
         "recipient_uid": "p2", "source_node_id": "n1"},
        {"kind": "currency_grant", "amount": 15, "recipient_uid": "p2", "source_node_id": "n1"},
    ]
    queued = queue_adventure_reward_intents(instance, intents)
    assert len(queued) == 2
    proposals = sorted(
        economy_state.state(instance)["proposals"], key=lambda p: p["recipient_uid"],
    )
    p1, p2 = proposals
    assert p1["recipient_uid"] == "p1" and p1["amount"] == 50
    assert p1["status"] == "pending" and p1["approval_policy"] == "gm"
    assert p1["rewards"] == [
        {"name": "Torch", "category": "consumable", "qty": 3, "unit_value": 0.5},
    ]
    assert "n1" in p1["source_ref"]
    assert p2["recipient_uid"] == "p2" and p2["amount"] == 15
    # Default quantity (unspecified) and missing value do not alter legacy reward shape.
    assert p2["rewards"] == [{"name": "Rope", "category": "misc"}]

    # Replay with identical node provenance is idempotent.
    again = queue_adventure_reward_intents(instance, intents)
    assert [row["proposal_id"] for row in again] == [row["proposal_id"] for row in queued]
    assert len(economy_state.state(instance)["proposals"]) == 2

    # Same rewards from a different source node get fresh proposals.
    other_node = [{**i, "source_node_id": "n2"} for i in intents]
    third = queue_adventure_reward_intents(instance, other_node)
    assert all(row["proposal_id"] not in {q["proposal_id"] for q in queued} for row in third)
    assert len(economy_state.state(instance)["proposals"]) == 4


@pytest.mark.parametrize(
    "intent",
    [
        {"kind": "item_grant", "name": "Torch", "quantity": 0, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "quantity": True, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "quantity": 1000, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "unit_value": -1, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "unit_value": True, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "unit_value": float("nan"), "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "unit_value": float("inf"), "recipient_uid": "p1"},
        {"kind": "currency_grant", "amount": 0, "recipient_uid": "p1"},
        {"kind": "currency_grant", "amount": -3, "recipient_uid": "p1"},
        {"kind": "currency_grant", "amount": True, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Torch", "recipient_uid": ""},
        {"kind": "item_grant", "name": "Torch", "recipient_uid": "not_a_seat"},
    ],
)
def test_queue_rejects_invalid_intents_before_creating_proposals(intent: dict[str, Any]) -> None:
    instance = _game_with_seats()
    with pytest.raises(ValueError):
        queue_adventure_reward_intents(instance, [intent])
    assert economy_state.state(instance)["proposals"] == []


def test_queue_rejects_cumulative_amount_above_proposal_cap_atomically() -> None:
    instance = _game_with_seats()
    with pytest.raises(ValueError):
        queue_adventure_reward_intents(instance, [
            {"kind": "currency_grant", "amount": 6_000_000, "recipient_uid": "p1"},
            {"kind": "currency_grant", "amount": 6_000_000, "recipient_uid": "p1"},
        ])
    assert economy_state.state(instance)["proposals"] == []


# ---- node completion transaction ---------------------------------------------


def _install_adventure(tmp_path: Path, gate_outcomes: list[dict], vault_outcomes: list[dict]) -> Any:
    from src.adventures import AdventureResolver
    from src.webui.services.adventure_materialization import materialize_world_seed

    root = tmp_path / "adventures" / "reward_quest"
    root.mkdir(parents=True)
    (root / "manifest.json").write_text(json.dumps({
        "schema_version": 1, "adventure_id": "user:reward_quest", "version": "1.0.0",
        "format": "diceframe:adventure-graph-v2", "world_policy": "portable",
        "recommended_world_id": "greymoor",
        "required_runtime": {"id": "core:dnd2024", "minimum_version": 1},
        "default_locale": "zh-CN", "supported_locales": ["zh-CN"],
    }), encoding="utf-8")
    (root / "adventure.json").write_text(json.dumps({
        "schema_version": 1, "kind": "adventure", "id": "reward_quest",
        "source_ref": "diceframe-test:reward-quest", "recommended_world_id": "greymoor",
        "automation_level": "guided", "format": "diceframe:adventure-graph-v2",
        "chapters": [{"id": "ch1", "name": "Ch1"}],
        "nodes": [
            {"id": "gate", "type": "scene", "chapter_id": "ch1",
             "transitions": [{"to": "vault", "conditions": [
                 {"type": "world.fact_equals", "key": "gate.open", "value": True},
             ]}],
             "on_complete": gate_outcomes},
            {"id": "vault", "type": "scene", "chapter_id": "ch1",
             "transitions": [], "on_complete": vault_outcomes},
        ],
        "objectives": [], "milestones": [], "start_node_ids": ["gate"],
    }, ensure_ascii=False), encoding="utf-8")
    (root / "locales" / "zh-CN").mkdir(parents=True)
    (root / "locales" / "zh-CN" / "adventure.json").write_text(json.dumps({
        "locale_schema_version": 1, "locale": "zh-CN",
        "target": {"kind": "adventure", "id": "reward_quest"},
        "fields": {"tutorial": {"name": "Reward Quest", "summary": "Test."}},
    }, ensure_ascii=False), encoding="utf-8")
    resolver = AdventureResolver.single_directory(tmp_path / "adventures", source_kind="user")
    return resolver, materialize_world_seed


def _converter(ref: Any, _source: str, recipient: str) -> dict[str, Any]:
    ref_id = str(ref.get("id")) if isinstance(ref, dict) else str(ref).split(":")[-1]
    return {
        "kind": "item_grant", "ref": ref, "name": ref_id.replace("_", " ").title(),
        "category": "consumable", "recipient_uid": recipient,
    }


def _bound_instance(resolver: Any) -> GameInstance:
    instance = GameInstance(
        game_key=("test", "adv2-reward", "bot"),
        world_id="greymoor", rule_id="dnd2024_srd", language="zh-CN", gm_uid="gm",
    )
    binding = resolver.resolve_with_source("user:reward_quest", "zh-CN").binding("greymoor")
    assert instance.bind_adventure(binding) is True
    instance.put_player("p1", {"character_name": "P1", "character_sheet": _sheet(10)})
    instance.put_player("p2", {"character_name": "P2", "character_sheet": _sheet(5)})
    return instance


def test_complete_node_rejects_non_seat_recipient_and_rolls_back_everything(tmp_path: Path) -> None:
    gate_outcomes = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "gate.open", "value": True}},
        {"type": "item_reward", "ref": "item:brass_key", "recipient_uid": "ghost"},
    ]
    resolver, materialize = _install_adventure(tmp_path, gate_outcomes, [])
    deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda inst: resolver.resolve_binding(inst.adventure_binding, "zh-CN"),
        materialize_world_seed=materialize,
        reward_converter=lambda _inst: _converter,
        queue_reward_intents=queue_adventure_reward_intents,
    )
    instance = _bound_instance(resolver)
    adventure_runtime.initialize_adventure_run(deps, instance)
    before_world = json.loads(json.dumps(instance.world_state))

    with pytest.raises(ValueError, match="not part of the current game"):
        adventure_runtime.complete_adventure_node(deps, instance, "gate", recipient_uid="p1")

    assert instance.world_state == before_world
    progress = adventure_runtime_state.progress(instance)
    assert progress["completed_nodes"] == []
    assert progress["active_nodes"] == ["gate"]
    assert economy_state.state(instance)["proposals"] == []


def test_complete_node_default_recipient_multi_recipient_and_cross_node_identity(tmp_path: Path) -> None:
    gate_outcomes = [
        {"type": "world_op", "op": {"op": "set_fact", "key": "gate.open", "value": True}},
        {"type": "item_reward", "ref": "item:torch", "quantity": 4},
        {"type": "currency_reward", "amount": 25},
        {"type": "currency_reward", "amount": 10, "recipient_uid": "p2"},
        {"type": "item_reward", "ref": "item:rope", "recipient_uid": "p2"},
    ]
    vault_outcomes = [dict(o) for o in gate_outcomes[1:]]
    resolver, materialize = _install_adventure(tmp_path, gate_outcomes, vault_outcomes)
    deps = adventure_runtime.AdventureRuntimeDependencies(
        resolve_binding=lambda inst: resolver.resolve_binding(inst.adventure_binding, "zh-CN"),
        materialize_world_seed=materialize,
        reward_converter=lambda _inst: _converter,
        queue_reward_intents=queue_adventure_reward_intents,
    )
    instance = _bound_instance(resolver)
    adventure_runtime.initialize_adventure_run(deps, instance)

    result = adventure_runtime.complete_adventure_node(deps, instance, "gate", recipient_uid="p1")
    assert result["ok"] is True and len(result["queued_rewards"]) == 2
    proposals = sorted(economy_state.state(instance)["proposals"], key=lambda p: p["recipient_uid"])
    assert [p["recipient_uid"] for p in proposals] == ["p1", "p2"]
    assert proposals[0]["amount"] == 25 and proposals[0]["rewards"][0]["qty"] == 4
    assert proposals[1]["amount"] == 10 and "qty" not in proposals[1]["rewards"][0]

    # Re-queuing the returned reward intents (which carry source_node_id) dedupes.
    replay = queue_adventure_reward_intents(instance, result["reward_intents"])
    assert sorted(r["proposal_id"] for r in replay) == sorted(q["proposal_id"] for q in result["queued_rewards"])
    assert len(economy_state.state(instance)["proposals"]) == 2

    # Completing the next node with the same reward content does not get swallowed.
    vault_result = adventure_runtime.complete_adventure_node(deps, instance, "vault", recipient_uid="p1")
    assert len(vault_result["queued_rewards"]) == 2
    assert len(economy_state.state(instance)["proposals"]) == 4
    old_ids = {p["id"] for p in proposals}
    assert not old_ids & {p["id"] for p in economy_state.state(instance)["proposals"][2:]}


# ---- settlement authority & inventory ----------------------------------------


@pytest.mark.asyncio
async def test_resolve_payment_settles_qty_unit_value_and_currency_with_idempotency() -> None:
    instance = _game_with_seats()
    queued = queue_adventure_reward_intents(instance, [
        {"kind": "item_grant", "name": "Potion of Healing", "category": "consumable",
         "quantity": 2, "unit_value": 50, "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Plain Pebble", "category": "misc", "recipient_uid": "p1"},
        {"kind": "item_grant", "name": "Archive Key", "category": "key_item",
         "quantity": 3, "unit_value": 12, "recipient_uid": "p1"},
        {"kind": "currency_grant", "amount": 40, "recipient_uid": "p1"},
    ])
    assert len(queued) == 1
    proposal_id = queued[0]["proposal_id"]

    settled = await characters.resolve_payment(
        _payment_deps(instance), "test|reward-settlement|bot", proposal_id, True, session_uid="gm",
    )
    assert settled["ok"] is True, settled
    sheet = instance.get_character_sheet("p1")
    assert sheet["gold"] == 50 and sheet["currency"]["amount"] == 50
    assert sheet["ruleset_character"]["equipment"]["coins_gp"] == 50
    potion_rows = [r for r in sheet["inventory"] if r["name"] == "Potion of Healing"]
    assert len(potion_rows) == 1 and potion_rows[0]["qty"] == 2 and potion_rows[0]["unit_value"] == 50
    pebble_rows = [r for r in sheet["inventory"] if r["name"] == "Plain Pebble"]
    assert pebble_rows[0]["qty"] == 1 and "unit_value" not in pebble_rows[0]
    key_row = next(item for item in sheet["key_items"] if item["name"] == "Archive Key")
    assert key_row["qty"] == 3 and key_row["unit_value"] == 12

    # Confirming twice never double-credits.
    again = await characters.resolve_payment(
        _payment_deps(instance), "test|reward-settlement|bot", proposal_id, True, session_uid="gm",
    )
    assert again["ok"] is False and again["code"] == "ALREADY_RESOLVED"
    assert instance.get_character_sheet("p1")["gold"] == 50


@pytest.mark.asyncio
async def test_resolve_payment_rejection_and_save_failure_preserve_balances_and_items() -> None:
    instance = _game_with_seats()
    queued = queue_adventure_reward_intents(instance, [
        {"kind": "item_grant", "name": "Gem", "category": "treasure", "unit_value": 75, "recipient_uid": "p1"},
        {"kind": "currency_grant", "amount": 30, "recipient_uid": "p1"},
    ])
    proposal_id = queued[0]["proposal_id"]

    # Non-GM actor cannot settle a gm-policy reward proposal.
    forbidden = await characters.resolve_payment(
        _payment_deps(instance), "test|reward-settlement|bot", proposal_id, True, session_uid="p1",
    )
    assert forbidden["ok"] is False and forbidden["code"] == "FORBIDDEN"
    assert instance.get_character_sheet("p1")["gold"] == 10

    # GM declines: nothing changes.
    declined = await characters.resolve_payment(
        _payment_deps(instance), "test|reward-settlement|bot", proposal_id, False, session_uid="gm",
    )
    assert declined["ok"] is True
    assert instance.get_character_sheet("p1")["gold"] == 10
    assert instance.get_character_sheet("p1")["inventory"] == []

    # Save failure during settlement restores sheet (gold, canonical, items) and proposal.
    # Use a distinct batch identity so it is a fresh pending proposal (not the declined one).
    queued2 = queue_adventure_reward_intents(instance, [
        {"kind": "item_grant", "name": "Ruby", "category": "treasure", "unit_value": 80,
         "recipient_uid": "p1", "source_node_id": "node_ruby"},
        {"kind": "currency_grant", "amount": 35, "recipient_uid": "p1", "source_node_id": "node_ruby"},
    ])
    assert queued2[0]["proposal_id"] != proposal_id

    async def failing_save(_inst: GameInstance) -> None:
        raise RuntimeError("disk full")

    with pytest.raises(RuntimeError, match="disk full"):
        await characters.resolve_payment(
            _payment_deps(instance, save_instance=failing_save),
            "test|reward-settlement|bot", queued2[0]["proposal_id"], True, session_uid="gm",
        )
    sheet = instance.get_character_sheet("p1")
    assert sheet["gold"] == 10 and sheet["currency"]["amount"] == 10
    assert sheet["ruleset_character"]["equipment"]["coins_gp"] == 10
    assert sheet["inventory"] == []
    stored = next(p for p in economy_state.state(instance)["proposals"] if p["id"] == queued2[0]["proposal_id"])
    assert stored["status"] == "pending"


def test_append_inventory_item_unit_value_contract() -> None:
    sheet: dict[str, Any] = {"inventory": []}
    append_inventory_item(sheet, "Gem", qty=3, unit_value=12.5)
    append_inventory_item(sheet, "Sand", qty=1)
    assert sheet["inventory"][0]["unit_value"] == 12.5 and sheet["inventory"][0]["qty"] == 3
    assert "unit_value" not in sheet["inventory"][1]
    for bad in (-1, True, float("nan"), float("inf"), "5"):
        with pytest.raises(ValueError):
            append_inventory_item(sheet, "Bad", unit_value=bad)
    assert len(sheet["inventory"]) == 2
    assert math.isfinite(sheet["inventory"][0]["unit_value"])
