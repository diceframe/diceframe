"""Keep the ruleset contract ledger in sync with the source tree.

The ledger records which interfaces are contract candidates.  Its generated
inventory must match the code: a new Protocol, capability field, remote
operation or concrete dnd2024 import otherwise makes the document lie.
"""

from __future__ import annotations

from scripts.ruleset_contract_ledger import (
    BEGIN_MARKER,
    DOC_PATH,
    END_MARKER,
    PROTOCOL_GROUPS,
    ROOT,
    render_document,
    scan_protocols,
)


def test_ledger_inventory_matches_source() -> None:
    document = (ROOT / DOC_PATH).read_text(encoding="utf-8").replace("\r\n", "\n")
    assert BEGIN_MARKER in document and END_MARKER in document
    assert render_document(ROOT, document) == document, (
        "docs/rulesets/CONTRACT_LEDGER.md is stale; run "
        "`python scripts/ruleset_contract_ledger.py --write`"
    )


def test_every_protocol_has_a_reviewed_ledger_group() -> None:
    protocols = {protocol.name for protocol in scan_protocols(ROOT)}
    assert protocols - set(PROTOCOL_GROUPS) == set(), "unclassified protocol in contracts.py"
    assert set(PROTOCOL_GROUPS) - protocols == set(), "stale classification entry"
