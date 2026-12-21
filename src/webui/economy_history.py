"""Read-only payment history projection over committed economy transactions.

The ledger stays authoritative in ``src.engine.economy``.  This module only
flattens payment/purchase/refund transactions into a viewer-scoped list for
the play UI: private records follow the source proposal's visibility, party
records are shared, and the GM sees every record.  Raw ledger entries
(before/after balances) never leave the server.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine.modules import economy_state
from src.engine.visibility_rules import proposal_visible_to

HISTORY_KINDS = frozenset({"payment", "purchase", "refund"})
_VISIBLE_STATUSES = frozenset({"committed", "reversed"})
_MAX_ITEMS = 8


def _as_int(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _character_deltas(transaction: Mapping[str, Any]) -> list[tuple[str, int]]:
    deltas: list[tuple[str, int]] = []
    entries = transaction.get("entries")
    if not isinstance(entries, list):
        return deltas
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        account = str(entry.get("account") or "")
        if not account.startswith("character:"):
            continue
        uid = account.removeprefix("character:")
        if not uid:
            continue
        deltas.append((uid, _as_int(entry.get("delta"))))
    return deltas


def _reward_names(proposal: Mapping[str, Any]) -> list[str]:
    rewards = proposal.get("rewards")
    if not isinstance(rewards, list):
        return []
    names: list[str] = []
    for reward in rewards:
        if not isinstance(reward, Mapping):
            continue
        name = str(reward.get("name") or "").strip()
        if name and name not in names:
            names.append(name)
        if len(names) >= _MAX_ITEMS:
            break
    return names


def _summary(
    transaction: Mapping[str, Any],
    proposal: Mapping[str, Any],
) -> dict[str, Any] | None:
    kind = str(transaction.get("kind") or proposal.get("kind") or "")
    if kind not in HISTORY_KINDS:
        return None
    status = str(transaction.get("status") or "committed")
    if status not in _VISIBLE_STATUSES:
        return None

    deltas = _character_deltas(transaction)
    payer_uid = str(proposal.get("payer_uid") or proposal.get("uid") or "")
    recipient_uid = str(proposal.get("recipient_uid") or "")

    if kind == "refund":
        if not payer_uid:
            payer_uid = next((uid for uid, delta in deltas if delta > 0), "")
        matching = [delta for uid, delta in deltas if delta > 0 and (not payer_uid or uid == payer_uid)]
        amount = sum(matching)
        recipient_uid = payer_uid
    else:
        if not payer_uid:
            payer_uid = next((uid for uid, delta in deltas if delta < 0), "")
        matching = [delta for uid, delta in deltas if delta < 0 and (not payer_uid or uid == payer_uid)]
        amount = -sum(matching) if matching else _as_int(proposal.get("amount"))
        if not recipient_uid:
            recipient_uid = payer_uid

    if amount < 0:
        amount = 0
    return {
        "id": str(transaction.get("id") or ""),
        "proposal_id": str(transaction.get("proposal_id") or ""),
        "kind": kind,
        "status": status,
        "settlement_stage": str(transaction.get("settlement_stage") or "final"),
        "amount": amount,
        "payer_uid": payer_uid,
        "recipient_uid": recipient_uid,
        "reason": str(transaction.get("reason") or proposal.get("reason") or ""),
        "items": _reward_names(proposal),
        "round": _as_int(transaction.get("round") or proposal.get("round")),
        "committed_at": str(transaction.get("committed_at") or ""),
        "reversed_at": str(transaction.get("reversed_at") or ""),
    }


def project_economy_transactions(
    instance: Any,
    *,
    viewer_uid: str = "",
    viewer_is_gm: bool = False,
) -> list[dict[str, Any]]:
    """Return visible payment/purchase/refund transactions, newest first."""

    ledger = economy_state.state(instance)
    proposals = {
        str(proposal.get("id") or ""): proposal
        for proposal in (ledger.get("proposals") or [])
        if isinstance(proposal, Mapping) and proposal.get("id")
    }
    transactions = ledger.get("transactions")
    if not isinstance(transactions, list):
        return []
    rows: list[dict[str, Any]] = []
    run_id = str(getattr(instance, "run_id", "") or "")
    for transaction in reversed(transactions):
        if not isinstance(transaction, Mapping):
            continue
        tx_run = str(transaction.get("run_id") or "")
        if run_id and tx_run and tx_run != run_id:
            continue
        proposal_id = str(transaction.get("proposal_id") or "")
        proposal = proposals.get(proposal_id) or {}
        summary = _summary(transaction, proposal)
        if summary is None:
            continue
        proposal_run = str(proposal.get("run_id") or "")
        if run_id and proposal_run and proposal_run != run_id:
            continue
        scope: dict[str, Any] = {
            "visibility": str(proposal.get("visibility") or "private"),
            "payer_uid": proposal.get("payer_uid") or proposal.get("uid") or summary["payer_uid"],
            "uid": proposal.get("uid") or summary["payer_uid"],
            "recipient_uid": proposal.get("recipient_uid") or summary["recipient_uid"],
        }
        contributors = proposal.get("contributors")
        if isinstance(contributors, list):
            scope["contributors"] = contributors
        if not proposal_visible_to(
            scope,
            viewer_uid=str(viewer_uid or ""),
            viewer_is_gm=bool(viewer_is_gm),
        ):
            continue
        rows.append(summary)
    return rows
