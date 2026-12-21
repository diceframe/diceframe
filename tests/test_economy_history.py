"""Payment-history projection visibility and settlement coverage."""

from __future__ import annotations

from src.engine import economy
from src.engine.game_instance import GameInstance, GameState
from src.engine.modules import economy_state
from src.rulesets.registry import RulesetRuntimeRegistry
from src.webui.economy_history import project_economy_transactions
from src.webui.services.game_queries import GameQueryDependencies, game_detail, lobby_detail


def _instance() -> GameInstance:
    inst = GameInstance(game_key=("web", "history", "bot"), gm_uid="gm")
    inst.state = GameState.ACTIVE_ACTION
    inst.round_number = 3
    for uid in ("a", "b", "c"):
        inst.put_player(uid, {
            "user_id": uid,
            "character_name": f"name-{uid}",
            "character_sheet": {
                "hp": 10,
                "gold": 100,
                "currency": {"amount": 100, "label": "金币"},
            },
        })
    return inst


def _pay(
    inst: GameInstance,
    *,
    payer: str,
    amount: int,
    reason: str,
    visibility: str = "private",
    kind: str = "payment",
    rewards: list[dict] | None = None,
    recipient: str = "",
) -> dict:
    proposal = economy.queue_proposal(
        inst,
        kind=kind,
        payer_uid=payer,
        recipient_uid=recipient or payer,
        amount=amount,
        rewards=list(rewards or []),
        reason=reason,
        source="gm_manual",
        source_ref=f"test:{reason}:{payer}:{amount}",
        visibility=visibility,
    )
    result = economy.resolve_proposal(inst, proposal["id"], actor_uid=payer, accepted=True)
    assert result["ok"] is True, result
    return proposal


def _detail(inst: GameInstance, viewer: str) -> dict:
    deps = GameQueryDependencies(
        list_instances=lambda: [inst], get_instance=lambda _: inst,
        parse_game_key=lambda _: inst.game_key, load_world_template=None,
        load_rule_for_game=lambda _: None, ruleset_registry=RulesetRuntimeRegistry(),
    )
    result = game_detail(
        deps, "web|history|bot", viewer_uid=viewer,
        viewer_is_gm=viewer == "gm",
    )
    assert result is not None
    return result


def test_projection_is_viewer_scoped_and_newest_first() -> None:
    inst = _instance()
    _pay(inst, payer="a", amount=5, reason="private-a")
    _pay(
        inst, payer="b", amount=7, reason="party-b", visibility="party",
        kind="purchase", rewards=[{"kind": "item", "name": "长剑", "item_id": "longsword"}],
    )
    _pay(inst, payer="b", amount=3, reason="private-b")

    def rows(viewer: str, gm: bool = False) -> list[dict]:
        return project_economy_transactions(
            inst, viewer_uid=viewer, viewer_is_gm=gm,
        )

    assert [row["reason"] for row in rows("gm", True)] == [
        "private-b", "party-b", "private-a",
    ]
    assert [row["reason"] for row in rows("a")] == ["party-b", "private-a"]
    assert [row["reason"] for row in rows("b")] == ["private-b", "party-b"]
    assert [row["reason"] for row in rows("c")] == ["party-b"]
    assert [row["reason"] for row in rows("outsider")] == ["party-b"]
    assert [row["reason"] for row in rows("")] == ["party-b"]

    purchase = rows("b")[1]
    assert purchase["kind"] == "purchase"
    assert purchase["amount"] == 7
    assert purchase["status"] == "committed"
    assert purchase["payer_uid"] == "b"
    assert purchase["items"] == ["长剑"]
    assert "entries" not in purchase
    assert "before" not in purchase
    assert "after" not in purchase


def test_pending_unsupported_and_other_run_records_stay_out() -> None:
    inst = _instance()
    _pay(inst, payer="a", amount=4, reason="settled")
    economy.queue_proposal(
        inst, kind="payment", payer_uid="a", amount=9, reason="still-pending",
        source_ref="test:pending",
    )
    ledger = economy_state.state(inst)
    ledger["transactions"].append({
        "id": "tx-old-run", "run_id": "run_old", "proposal_id": "eco_old",
        "kind": "payment", "status": "committed", "reason": "old-run",
        "entries": [{"account": "character:a", "delta": -2, "before": 9, "after": 7}],
        "round": 1, "committed_at": "2026-01-01T00:00:00Z",
    })
    ledger["transactions"].append({
        "id": "tx-reward", "run_id": inst.run_id, "proposal_id": "eco_reward",
        "kind": "reward", "status": "committed", "reason": "reward",
        "entries": [{"account": "character:a", "delta": 10, "before": 0, "after": 10}],
        "round": 1, "committed_at": "2026-01-01T00:00:00Z",
    })
    ledger["proposals"].append({
        "id": "eco_reward", "run_id": inst.run_id, "kind": "reward",
        "payer_uid": "", "recipient_uid": "a", "visibility": "party", "status": "committed",
    })
    assert [row["reason"] for row in project_economy_transactions(
        inst, viewer_uid="a", viewer_is_gm=False,
    )] == ["settled"]


def test_refund_and_rollback_projection() -> None:
    inst = _instance()
    _pay(inst, payer="a", amount=6, reason="refunded-deposit", visibility="private")
    ledger = economy_state.state(inst)
    proposal = ledger["proposals"][-1]
    ledger["transactions"].append({
        "id": "tx_refund", "run_id": inst.run_id, "proposal_id": proposal["id"],
        "kind": "refund", "status": "committed", "settlement_stage": "refund",
        "reason": proposal["reason"],
        "entries": [
            {"account": "character:a", "delta": 6, "before": 94, "after": 100},
            {"account": "system:world", "delta": -6, "before": None, "after": None},
        ],
        "round": 3, "committed_at": "2026-12-22T00:00:00Z",
    })
    rows = project_economy_transactions(inst, viewer_uid="a", viewer_is_gm=False)
    assert [(row["kind"], row["amount"], row["status"]) for row in rows] == [
        ("refund", 6, "committed"),
        ("payment", 6, "committed"),
    ]
    assert project_economy_transactions(inst, viewer_uid="b", viewer_is_gm=False) == []

    economy.reverse_round_economy(inst, 3)
    gm_rows = project_economy_transactions(inst, viewer_uid="gm", viewer_is_gm=True)
    assert len(gm_rows) == 2
    assert all(row["status"] == "reversed" for row in gm_rows)
    assert all(row["reversed_at"] for row in gm_rows)


def test_game_detail_exposes_history_to_members_and_lobby_never_does() -> None:
    inst = _instance()
    _pay(inst, payer="b", amount=8, reason="secret-buy")
    gm_detail = _detail(inst, "gm")
    assert [row["reason"] for row in gm_detail["economy_transactions"]] == ["secret-buy"]
    assert _detail(inst, "b")["economy_transactions"][0]["amount"] == 8
    assert _detail(inst, "a")["economy_transactions"] == []
    assert "economy_transactions" not in lobby_detail(gm_detail)
