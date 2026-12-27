"""M0 memory trial — Plane B: AiChatTrpg ledger.

InMemoryMemoryStore + MemoryCommitGate (validator, idempotency, reinforcement)
+ MemoryLifecycleService (supersede keeps the old item with status SUPERSEDED
and superseded_by; invalidate strikes forgotten facts). Core modules are
stdlib-only — the orm-backed runtime stores are NOT imported.

Retrieval (documented proxy, spec L2): the ledger's query surface is
FILTER-based (visibility/kinds/subject/include_inactive) — no text relevance.
Bench ranks by (salience, confidence, reinforcement_count, turn) = "native"
proxy; a "relevance" variant ranks the same sweep by token overlap with the
query text (diagnostic: what a text-ranked ledger retrieval could do).
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path("/Users/ryan/Documents/Hermes Agent/Games/AiChatTrpg/backend")
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services.trpg_context.models import Visibility                      # noqa: E402
from services.trpg_memory.memory_commit_gate import MemoryCommitGate     # noqa: E402
from services.trpg_memory.memory_lifecycle import MemoryLifecycleService  # noqa: E402
from services.trpg_memory.memory_models import (                         # noqa: E402
    EvidenceRole, MemoryKind, MemoryOperation, MemoryProposal,
    PinPolicy, SourceEvidence, TruthStatus,
)
from services.trpg_memory.memory_store import InMemoryMemoryStore        # noqa: E402

CAMPAIGN = "m0-trial"
PARTY_VIS = {Visibility.PUBLIC, Visibility.PARTY_KNOWN}
GM_VIS = {Visibility.PUBLIC, Visibility.PARTY_KNOWN,
          Visibility.GM_ONLY, Visibility.NPC_PRIVATE}


def _turn_num(turn: str | None) -> int:
    try:
        return int(str(turn).split("-")[1])
    except (IndexError, ValueError):
        return 0


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9']+", text.casefold()))


class PlaneB:
    def __init__(self):
        self.store = InMemoryMemoryStore()
        self.gate = MemoryCommitGate(self.store)
        self.lifecycle = MemoryLifecycleService(self.store)
        self.key_to_id: dict[tuple[str, str], str] = {}
        self.key_to_fact: dict[tuple[str, str], dict] = {}
        self.fact_to_id: dict[str, str] = {}
        self.stats = {"committed": 0, "reinforced": 0, "rejected": 0, "duplicates": 0}
        self.rejected_issues: list[str] = []

    # ---- proposals ----------------------------------------------------
    def _proposal(self, f: dict, ch: int, beats: list[str], operation) -> MemoryProposal:
        turn = f"ch-{ch:03d}"
        sc_id = f"sc-{turn}-{f['id']}"
        # GM-role beats carry the transcript-overlap evidence; the STATE_CHANGE
        # quote (confirmed via confirmed_state_change_ids) satisfies the
        # validator's FACT rule ("confirmed state change, state evidence, or GM_SECRET").
        quotes = tuple(SourceEvidence(text=b, role=EvidenceRole.GM, source_turn_id=turn)
                       for b in beats) + (
            SourceEvidence(text=beats[0], role=EvidenceRole.STATE_CHANGE,
                           source_turn_id=turn, source_state_change_id=sc_id),)
        return MemoryProposal(
            operation=operation,
            kind=MemoryKind(f["kind"]),
            text=f["value"],
            visibility=Visibility(f["visibility"]),
            owner_id=f.get("owner"),
            subject_ids=(f["subject"],),
            source_turn_ids=(turn,),
            source_event_ids=(sc_id,),
            source_quotes=quotes,
            confidence=0.8,
            salience=0.5,
            truth_status=TruthStatus(f["truth"]),
            pin_policy=PinPolicy(f["pin"]),
        )

    # ---- ingest ---------------------------------------------------------
    def ingest_chapter(self, ch: int, facts: list[dict], chapters: dict[int, dict]) -> None:
        beats = chapters[ch]["beats"]
        transcript = "\n".join(beats)
        turn = f"ch-{ch:03d}"
        add_props: list[tuple[MemoryProposal, dict, tuple]] = []
        sup_calls: list[tuple[str, MemoryProposal, dict, tuple]] = []
        reinf_props: list[MemoryProposal] = []
        forget_ids: list[tuple[str, str]] = []
        sc_ids: list[str] = []

        for f in facts:
            key = (f["entity"], f["relation"])
            if f["introduced_ch"] == ch:
                sc_ids.append(f"sc-{turn}-{f['id']}")
                old = self.key_to_fact.get(key)
                # supersede ONLY when the old fact's chain points at this one —
                # independent same-key facts (e.g. three table rulings) are
                # separate items by text-identity, not versions.
                chained = old is not None and old.get("superseded_by") == f["id"]
                if chained and key in self.key_to_id:
                    sup_calls.append((self.key_to_id[key],
                                      self._proposal(f, ch, beats, MemoryOperation.SUPERSEDE),
                                      f, key))
                else:
                    add_props.append((self._proposal(f, ch, beats, MemoryOperation.ADD), f, key))
            elif ch in (f.get("reinforced_ch") or []):
                # reinforcement targets the fact itself (text-identity) — the
                # ledger's items are per-fact, not per-key.
                reinf_props.append(self._proposal(f, ch, beats, MemoryOperation.ADD))
                sc_ids.append(f"sc-{turn}-{f['id']}")
            elif f.get("forgotten_ch") == ch:
                mid = self.key_to_id.get(key)
                if mid:
                    forget_ids.append((mid, turn))

        if add_props:
            res = self.gate.commit(campaign_id=CAMPAIGN,
                                   proposals=[p for p, _, _ in add_props],
                                   transcript_text=transcript,
                                   confirmed_state_change_ids=tuple(sc_ids))
            self.stats["committed"] += len(res.committed)
            self.stats["rejected"] += len(res.rejected)
            self.stats["duplicates"] += len(res.duplicate_noops)
            for issue in res.rejected:
                self.rejected_issues.append(getattr(issue, "message", None)
                                            or getattr(issue, "detail", None) or str(issue))
            by_text = {item.text: item for item in res.committed}
            for _, f, key in add_props:
                item = by_text.get(f["value"])
                if item is not None:
                    self.key_to_id[key] = item.memory_id
                    self.fact_to_id[f["id"]] = item.memory_id
                self.key_to_fact[key] = f

        if reinf_props:
            res2 = self.gate.commit(campaign_id=CAMPAIGN, proposals=reinf_props,
                                    transcript_text=transcript,
                                    confirmed_state_change_ids=tuple(sc_ids))
            self.stats["reinforced"] += len(res2.reinforced)
            self.stats["duplicates"] += len(res2.duplicate_noops)

        for old_id, prop, f, key in sup_calls:
            new_item, _old = self.lifecycle.supersede(
                old_memory_id=old_id, campaign_id=CAMPAIGN, new_proposal=prop,
                correction_turn_id=turn, reason="superseded by a later fact version")
            self.key_to_id[key] = new_item.memory_id
            self.fact_to_id[f["id"]] = new_item.memory_id
            self.key_to_fact[key] = f

        for mid, fturn in forget_ids:
            self.lifecycle.invalidate(memory_id=mid, turn_id=fturn,
                                      reason="struck from the record")

    # ---- retrieval ------------------------------------------------------
    def query(self, text: str, view: str, ask_ch: int,
              include_inactive: bool = False, limit: int = 8,
              rank: str = "native") -> list[dict]:
        allowed = PARTY_VIS if view == "party" else GM_VIS
        items = list(self.store.query(campaign_id=CAMPAIGN, visibility=allowed,
                                      include_inactive=include_inactive))
        items = [it for it in items
                 if _turn_num(it.created_at_turn) <= ask_ch]
        if rank == "relevance":
            q_tokens = _tokens(text)
            items.sort(key=lambda it: (len(q_tokens & (_tokens(it.text)
                                                       | _tokens(" ".join(it.subject_ids)))),
                                       it.reinforcement_count, it.salience),
                       reverse=True)
        else:
            items.sort(key=lambda it: (it.salience, it.confidence,
                                       it.reinforcement_count,
                                       _turn_num(it.created_at_turn)),
                       reverse=True)
        return [{"text": it.text, "value": it.text,
                 "status": it.status.value if hasattr(it.status, "value") else str(it.status),
                 "memory_id": it.memory_id} for it in items[:limit]]

    # ---- probes -----------------------------------------------------------
    def reinforcement_counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for fid, mid in self.fact_to_id.items():
            item = self.store.get(mid)
            if item is not None:
                out[fid] = item.reinforcement_count
        return out

    def trace_status(self, fact_id: str) -> str | None:
        mid = self.fact_to_id.get(fact_id)
        if mid is None:
            return None
        item = self.store.get(mid)
        if item is None:
            return None
        st = item.status.value if hasattr(item.status, "value") else str(item.status)
        return f"{st}" + (f"/superseded_by={item.superseded_by}" if item.superseded_by else "")
