"""Canonical original narrative samples for the df-import author contract (R2-3).

Two copyright-free samples live under ``tools/df_import/examples``:

* ``tavern_short/plan.json`` – pure original, authored-only Plan with no PDF,
  no source pages and no physical evidence; exercises a normal build/install.
* ``lost_lighthouse/`` – the single canonical 20–30 minute narrative sample used
  by R2–R5: one authored commission/scene/dialogue layer, a two-page extracted
  maintenance record (cross-page evidence), a short adapted harbor notice,
  resource-level source refs, condition-gated keeper dialogue, a ``see_also``
  link to the lamp-oil source and four deterministic endings.  It also ships
  synthetic ``source/`` materials and the deterministic ``turn_script.json``.

Pure data + deterministic builders only: no ruleset/engine imports so contract
tests, compiler/doctor tests, playthrough tests and later phases (R3/R4/R5)
reuse the exact same artifacts.
"""

from __future__ import annotations

import hashlib
import json
import struct
import zlib
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Synthetic source materials (lighthouse record: pages 1-2 + notice page 3)
# ---------------------------------------------------------------------------

SOURCE_SHA256 = hashlib.sha256(b"gullhaven-lighthouse-record-v1").hexdigest()

PAGE_TEXTS: dict[int, list[str]] = {
    1: [
        "Lighthouse Maintenance Record, Page 1\n"
        "Entry 12: Two sealed casks of lamp oil received at the lighthouse store "
        "on the 14th of Frostmoon, signed by Keeper Marrow.",
    ],
    2: [
        "Lighthouse Maintenance Record, Page 2\n"
        "Entry 13: The two casks were carried to the lamp room the next morning "
        "and the wick was trimmed ready for the storm season.",
        "Lamp Oil Source\n"
        "Landed from the barge Gull at the harbor quay; the carter's tally matches "
        "the store receipt of the 14th of Frostmoon.",
    ],
    3: [
        "Harbor Notice to Mariners\n"
        "Keepers are reminded that the north light must burn through the storm season; "
        "any vessel landing lamp oil after dark shall report to the harbor clerk.",
    ],
}


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _page_pieces(page: int) -> list[dict[str, Any]]:
    """Deterministic page paragraphs and their exact workspace block offsets."""

    paragraphs = PAGE_TEXTS[page]
    page_text = "\n\n".join(paragraphs)
    pieces: list[dict[str, Any]] = []
    cursor = 0
    for index, paragraph in enumerate(paragraphs, start=1):
        start = page_text.index(paragraph, cursor)
        end = start + len(paragraph)
        pieces.append({
            "page": page,
            "block_id": f"p{page:03d}_b{index:03d}",
            "char_start": start,
            "char_end": end,
            "text": paragraph,
            "sha256": _sha256_text(paragraph),
        })
        cursor = end
    return pieces


def source_pages() -> dict[str, str]:
    """Return ``pages/page_NNN.txt`` relative path -> exact text content."""

    return {
        f"pages/page_{page:03d}.txt": "\n\n".join(PAGE_TEXTS[page])
        for page in sorted(PAGE_TEXTS)
    }


def source_index() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "files": [{
            "path": "lighthouse_record.pdf",
            "sha256": SOURCE_SHA256,
            "pages_total": len(PAGE_TEXTS),
        }],
        "text_pages": len(PAGE_TEXTS),
        "pages": [
            {
                "pdf_page": page,
                "text_path": f"pages/page_{page:03d}.txt",
                "candidate_headings": [],
            }
            for page in sorted(PAGE_TEXTS)
        ],
    }


def _evidence(page: int, paragraph_index: int) -> dict[str, Any]:
    piece = _page_pieces(page)[paragraph_index - 1]
    return {
        "source_sha256": SOURCE_SHA256,
        "page": piece["page"],
        "block_id": piece["block_id"],
        "char_start": piece["char_start"],
        "char_end": piece["char_end"],
        "quote_sha256": piece["sha256"],
    }


def write_lighthouse_source(root: Path) -> None:
    """Write ``source_index.json`` and ``pages/page_NNN.txt`` under ``root``."""

    root.mkdir(parents=True, exist_ok=True)
    (root / "source_index.json").write_text(
        json.dumps(source_index(), ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n",
    )
    for relative, text in source_pages().items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")


# ---------------------------------------------------------------------------
# Synthetic packaged scene images
# ---------------------------------------------------------------------------


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _png_bytes(color: tuple[int, int, int], size: tuple[int, int]) -> bytes:
    """Byte-deterministic solid-colour RGB PNG (no encoder version variance)."""

    width, height = size
    row = b"\x00" + bytes(color) * width
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(row * height, 9))
        + _png_chunk(b"IEND", b"")
    )


LIGHTHOUSE_MEDIA: dict[str, tuple[tuple[int, int, int], tuple[int, int]]] = {
    "tavern.png": ((92, 64, 51), (400, 300)),
    "dock.png": ((54, 79, 104), (400, 300)),
    "lighthouse.png": ((120, 128, 138), (400, 300)),
}


def write_lighthouse_media(root: Path) -> dict[str, str]:
    """Write the three packaged scene images under ``root/media``."""

    media = root / "media"
    media.mkdir(parents=True, exist_ok=True)
    written: dict[str, str] = {}
    for name, (color, size) in LIGHTHOUSE_MEDIA.items():
        target = media / name
        target.write_bytes(_png_bytes(color, size))
        written[name] = str(target)
    return written


# ---------------------------------------------------------------------------
# Lost Lighthouse canonical Plan
# ---------------------------------------------------------------------------


def _authored() -> dict[str, Any]:
    return {"kind": "authored", "revision": 1}


def _extracted() -> dict[str, Any]:
    return {"kind": "extracted"}


def _adapted() -> dict[str, Any]:
    return {"kind": "adapted", "revision": 1, "relation": "adaptation"}


def _block(
    block_id: str, name: str, section: str, order: int, text: str,
    provenance: dict[str, Any], *,
    evidence: list[dict[str, Any]] | None = None,
    see_also_refs: list[str] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "block_id": block_id,
        "name": name,
        "section_ref": f"source_section:{section}",
        "order": order,
        "text": text,
        "provenance": provenance,
    }
    if evidence is not None:
        row["evidence"] = evidence
    if see_also_refs is not None:
        row["see_also_refs"] = see_also_refs
    return row


def lighthouse_plan() -> dict[str, Any]:
    """Return the canonical ``lost_lighthouse`` Plan v2 (zero blockers)."""

    page_pieces = {page: _page_pieces(page) for page in PAGE_TEXTS}
    log_text = "\n\n".join([
        page_pieces[1][0]["text"],
        page_pieces[2][0]["text"],
    ])
    source_text = page_pieces[2][1]["text"]
    notice_adapted_text = (
        "By order of the Harbor Council: keepers must keep the north light burning "
        "through the storm season, and any lamp oil landed after dark must be "
        "reported to the harbor clerk."
    )

    source_library = {
        "sections": [
            {"section_id": "harbor_brief", "title": "Harbor Brief", "order": 1},
            {
                "section_id": "lighthouse_record",
                "title": "Lighthouse Maintenance Record",
                "order": 2,
            },
            {"section_id": "harbor_notices", "title": "Harbor Notices", "order": 3},
        ],
        "blocks": [
            _block(
                "commission_terms", "Commission Terms", "harbor_brief", 1,
                "Commission of the Harbor Council of Gullhaven: restore the northern "
                "lighthouse before the storm season. The council pays ten gold in "
                "advance and the balance upon settlement. The keeper at Gullhaven "
                "Light is to be given every assistance.",
                _authored(),
            ),
            _block(
                "clerk_greeting", "Clerk Avery's Greeting", "harbor_brief", 2,
                "Avery taps the sealed writ: 'The council's terms are plain enough. "
                "Ten gold now, the rest when the light is burning again.'",
                _authored(),
            ),
            _block(
                "dock_arrival", "Arrival at the Quay", "harbor_brief", 3,
                "The quay is wrapped in fog. Fresh cart ruts climb from the landing "
                "toward the lighthouse road.",
                _authored(),
            ),
            _block(
                "dock_secret", "Dockhand's Secret", "harbor_brief", 4,
                "Brin saw the barge Gull unload two casks of lamp oil after dusk; "
                "the carters took them up the lighthouse road.",
                _authored(),
            ),
            _block(
                "dockhand_hint", "Dockhand's Hint", "harbor_brief", 5,
                "Brin scratches his jaw: 'The barge Gull came in late. Something "
                "heavy went up the hill in a cart.'",
                _authored(),
            ),
            _block(
                "smuggler_proposition", "The Smuggler's Offer", "harbor_brief", 6,
                "A purse lands on the bollard. 'Keep the lamp dark till the Gull "
                "clears the shoals,' the smuggler says, 'and this is yours.'",
                _authored(),
            ),
            _block(
                "smuggler_secret", "Smuggler's Secret", "harbor_brief", 7,
                "The smuggler's barge Gull carried away the lamp oil Keeper Marrow "
                "sold to the smugglers; the forged landing chit hides the night sale.",
                _authored(),
            ),
            _block(
                "smuggler_note", "Forged Landing Chit", "harbor_brief", 8,
                "A forged landing chit for the barge Gull, dated the night the oil "
                "went missing.",
                _authored(),
            ),
            _block(
                "island_arrival", "Arrival at the Lighthouse", "harbor_brief", 9,
                "Surf breaks against the rocks below the tower. The lamp room door "
                "is barred, and no light shows in the lantern above.",
                _authored(),
            ),
            _block(
                "keeper_truth", "Keeper Marrow's Truth", "harbor_brief", 10,
                "Truth: Keeper Marrow sold the delivered lamp oil to the smugglers. "
                "He claims the barge never came and hopes the storm will bury the "
                "missing oil.",
                _authored(),
            ),
            _block(
                "keeper_knowledge", "What the Keeper Knows", "harbor_brief", 11,
                "Knowledge: Marrow knows the oil was delivered to the store, that "
                "he signed the receipt, and that the casks were carried down to the "
                "smugglers' boat.",
                _authored(),
            ),
            _block(
                "keeper_lie", "Keeper's Denial", "harbor_brief", 12,
                "'No oil barge ever came,' Marrow says. 'I have been waiting on the "
                "council for a week.'",
                _authored(),
            ),
            _block(
                "keeper_confession", "Keeper's Confession", "harbor_brief", 13,
                "After the record is laid before him, Marrow's shoulders drop: 'The "
                "oil was delivered. I sold it to the Gull's crew; the receipt is "
                "genuine.'",
                _authored(),
            ),
            _block(
                "keeper_exposure_rule", "Keeper Exposure Rule", "harbor_brief", 14,
                "Exposure rule: Marrow is exposed only after the party presses him "
                "with the delivery record and the confrontation resolves to the "
                "expose branch. Reading the record never exposes or publishes "
                "anything by itself.",
                _authored(),
            ),
            _block(
                "lighthouse_log_delivery", "Lighthouse Maintenance Record",
                "lighthouse_record", 1, log_text, _extracted(),
                evidence=[_evidence(1, 1), _evidence(2, 1)],
                see_also_refs=["source_block:lamp_oil_source"],
            ),
            _block(
                "lamp_oil_source", "Lamp Oil Source", "lighthouse_record", 2,
                source_text, _extracted(), evidence=[_evidence(2, 2)],
            ),
            _block(
                "harbor_notice_adapted", "Harbor Storm-Season Notice",
                "harbor_notices", 1, notice_adapted_text, _adapted(),
                evidence=[_evidence(3, 1)],
            ),
        ],
    }

    tavern_scene_refs = [
        {"ref": "source_block:commission_terms", "role": "reference",
         "usage_hint": "Avery can restate the commission terms and the prepayment."},
    ]
    dock_scene_refs = [
        {"ref": "source_block:lighthouse_log_delivery", "role": "reference",
         "usage_hint": "The harbor ledger cross-checks the lighthouse delivery entries."},
    ]
    lighthouse_scene_refs = [
        {"ref": "source_block:lighthouse_log_delivery", "role": "gm_guidance"},
        {"ref": "source_block:lamp_oil_source", "role": "reference",
         "usage_hint": "Read where the lamp oil came from after checking the record."},
    ]

    nodes = [
        {
            "id": "tavern_commission",
            "type": "scene",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "name": "The Salt Lantern Tavern",
            "description": (
                "Rain hammers the harbor tavern. Clerk Avery spreads a commission "
                "writ on the table: light the northern tower before the storm, with "
                "ten gold paid now and the balance on settlement. Across the room "
                "dockhands mutter about a barge that slipped in after dusk."
            ),
            "scene_ref": "scene:tavern",
            "npc_refs": ["npc:clerk_avery"],
            "transitions": [{
                "to": "dock_quay",
                "conditions": [{
                    "type": "world.fact_equals",
                    "key": "commission.accepted",
                    "value": True,
                }],
            }],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "commission.accepted", "value": True}},
                {"type": "currency_reward", "amount": 10},
                {"type": "reveal", "kind": "handout",
                 "ref": "handout:commission_note", "audience": "party"},
            ],
            "source_refs": [
                {"ref": "source_block:commission_terms", "role": "narration"},
                {"ref": "source_section:lighthouse_record", "role": "reference",
                 "usage_hint": "Check the lighthouse record when the keeper denies the delivery."},
            ],
        },
        {
            "id": "dock_quay",
            "type": "scene",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "name": "The Night Quay",
            "description": (
                "Fog drifts over the quay. Dockhand Brin points to fresh cart ruts "
                "leading uphill toward the lighthouse and says the barge Gull "
                "unloaded after dark. A hooded figure waits near the bollards with a "
                "sealed letter."
            ),
            "scene_ref": "scene:dock",
            "npc_refs": ["npc:dockhand_brin"],
            "transitions": [
                {
                    "to": "keeper_confrontation",
                    "conditions": [{
                        "type": "world.fact_equals",
                        "key": "dock.investigated",
                        "value": True,
                    }],
                },
                {
                    "to": "smuggler_offer",
                    "conditions": [{
                        "type": "world.fact_equals",
                        "key": "dock.investigated",
                        "value": True,
                    }],
                },
            ],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "dock.investigated", "value": True}},
            ],
            "source_refs": [
                {"ref": "source_block:dock_arrival", "role": "narration"},
                {"ref": "source_block:dock_secret", "role": "gm_guidance"},
                {"ref": "source_block:lighthouse_log_delivery", "role": "reference",
                 "usage_hint": "Compare the delivery entries with the barge Gull."},
            ],
        },
        {
            "id": "smuggler_offer",
            "type": "decision",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "choice_mode": "exclusive",
            "name": "The Smuggler's Offer",
            "description": (
                "The hooded smuggler Vey slides a purse across the bollard. Leave "
                "the lamp dark until the Gull clears the shoals, and the purse is "
                "yours; refuse, and she melts back into the fog."
            ),
            "scene_ref": "scene:dock",
            "npc_refs": ["npc:smuggler_vey"],
            "transitions": [
                {
                    "to": "ending_smuggler_deal",
                    "choice_id": "accept_offer",
                    "choice_label": "Take the smuggler's purse",
                    "conditions": [{
                        "type": "world.fact_equals",
                        "key": "smuggler.contacted",
                        "value": True,
                    }],
                },
                {
                    "to": "keeper_confrontation",
                    "choice_id": "refuse_offer",
                    "choice_label": "Refuse and walk away",
                },
            ],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "smuggler.contacted", "value": True}},
            ],
            "source_refs": [
                {"ref": "source_block:smuggler_proposition", "role": "narration"},
                {"ref": "source_block:smuggler_secret", "role": "gm_guidance"},
            ],
        },
        {
            "id": "keeper_confrontation",
            "type": "decision",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "choice_mode": "exclusive",
            "name": "The Dark Lantern Room",
            "description": (
                "Waves crash against the lighthouse base. Keeper Marrow bars the "
                "lamp room door and insists the oil barge never came; the lamp "
                "stands cold while the storm closes in. His eyes flick toward a "
                "locked strongbox of receipts."
            ),
            "scene_ref": "scene:lighthouse",
            "npc_refs": ["npc:keeper_marrow"],
            "transitions": [
                {
                    "to": "ending_restored_confession",
                    "choice_id": "expose_keeper",
                    "choice_label": "Press the keeper until he confesses",
                },
                {
                    "to": "ending_restored_by_record",
                    "choice_id": "present_record",
                    "choice_label": "Restore the light using the maintenance record",
                },
                {
                    "to": "ending_restored_quiet",
                    "choice_id": "keep_secret",
                    "choice_label": "Light the lamp and keep the keeper's secret",
                },
            ],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "island.landed", "value": True}},
            ],
            "source_refs": [
                {"ref": "source_block:island_arrival", "role": "narration"},
                {"ref": "source_block:harbor_notice_adapted", "role": "reference",
                 "usage_hint": "Storm-season notice explaining why the light must burn."},
            ],
        },
        {
            "id": "ending_restored_confession",
            "type": "ending",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "name": "The Light Burns, the Truth Told",
            "description": (
                "Marrow confesses and the stored oil is poured into the lamp. The "
                "northern light sweeps the storm while the harbor council hears the "
                "full story and pays the settlement in open court."
            ),
            "transitions": [],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "keeper.exposed", "value": True}},
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "lighthouse.restored", "value": True}},
                {"type": "reveal", "kind": "fact",
                 "ref": "truth.lamp_oil_sold", "audience": "party"},
                {"type": "progress_event", "kind": "objective_completed",
                 "id": "o_restore_lighthouse"},
                {"type": "progress_event", "kind": "milestone_reached",
                 "id": "m_lighthouse_lit"},
                {"type": "currency_reward", "amount": 40},
            ],
        },
        {
            "id": "ending_restored_by_record",
            "type": "ending",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "name": "The Record Speaks",
            "description": (
                "The maintenance record proves the oil reached the tower. The party "
                "relights the lamp with the stored casks and rides out the storm "
                "without ever needing a confession."
            ),
            "transitions": [],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "lighthouse.restored", "value": True}},
                {"type": "reveal", "kind": "fact",
                 "ref": "truth.lamp_oil_sold", "audience": "party"},
                {"type": "progress_event", "kind": "objective_completed",
                 "id": "o_restore_lighthouse"},
                {"type": "progress_event", "kind": "milestone_reached",
                 "id": "m_lighthouse_lit"},
                {"type": "currency_reward", "amount": 30},
            ],
        },
        {
            "id": "ending_restored_quiet",
            "type": "ending",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "name": "A Quiet Settlement",
            "description": (
                "The lamp burns before the storm breaks. The keeper's secret stays "
                "behind the barred door and the harbor settles its account without "
                "a public hearing."
            ),
            "transitions": [],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "lighthouse.restored", "value": True}},
                {"type": "progress_event", "kind": "objective_completed",
                 "id": "o_restore_lighthouse"},
                {"type": "progress_event", "kind": "milestone_reached",
                 "id": "m_lighthouse_lit"},
                {"type": "currency_reward", "amount": 20},
            ],
        },
        {
            "id": "ending_smuggler_deal",
            "type": "ending",
            "chapter_id": "ch1",
            "visibility": "public",
            "optional": False,
            "name": "The Gull's Bargain",
            "description": (
                "The party takes the smuggler's purse and lets the Gull slip past "
                "the shoals in the dark. The northern light stays cold as the storm "
                "rolls in."
            ),
            "transitions": [],
            "on_complete": [
                {"type": "world_op", "op": {
                    "op": "set_fact", "key": "smuggler.deal_taken", "value": True}},
                {"type": "progress_event", "kind": "objective_completed",
                 "id": "o_smugglers_errand"},
                {"type": "currency_reward", "amount": 30},
            ],
        },
    ]

    return {
        "plan_version": 2,
        "runtime": "core:dnd2024",
        "profile": "tactical",
        "module": {
            "plugin_id": "lost-lighthouse",
            "adventure_id": "plugin:lost-lighthouse",
            "name": "The Lost Lighthouse",
            "version": "0.1.0",
            "language": "en",
            "runtime": "core:dnd2024",
            "world_policy": "fixed",
            "description": "An original harbor mystery about a dark lighthouse before a storm.",
            "chapter_dir": "lost_lighthouse",
            "source_policy": {
                "forced_opening": False,
                "invent_endings": False,
                "value_conflict": "source_wins",
                "unmodeled": "text_only",
            },
        },
        "source": {
            "files": [{
                "path": "lighthouse_record.pdf",
                "sha256": SOURCE_SHA256,
                "pages_total": len(PAGE_TEXTS),
            }],
            "sections": [
                {"section_id": "lighthouse_record", "pages": [1, 2], "deferred": False},
                {"section_id": "harbor_notices", "pages": [3, 3], "deferred": False},
            ],
        },
        "world": {
            "world_id": "lost_lighthouse",
            "template": {
                "world_name": "Gullhaven",
                "language": "en",
                "description": "A storm-bound harbor town beneath a dark lighthouse.",
                "world_setting": (
                    "Gullhaven lives by its fishing fleet and the northern light; "
                    "when the lamp goes dark before storm season, the harbor council "
                    "hires outsiders to set things right."
                ),
                "starter_scene": (
                    "Rain hammers the windows of the Salt Lantern Tavern on the "
                    "Gullhaven waterfront as a clerk unrolls a commission writ."
                ),
                "default_rule": "dnd2024_srd",
            },
        },
        "source_library": source_library,
        "adventure": {
            "name": "The Lost Lighthouse",
            "summary": (
                "Restore Gullhaven's northern light before the storm while a "
                "smuggler's offer and the keeper's lie pull the party in different "
                "directions."
            ),
            "automation_level": "guided",
            "estimated_minutes": 25,
            "recommended_level": 1,
            "chapters": [{"id": "ch1", "name": "Storm Over Gullhaven"}],
            "start_node_ids": ["tavern_commission"],
            "nodes": nodes,
            "objectives": [
                {
                    "id": "o_restore_lighthouse",
                    "name": "Restore the northern light",
                    "visibility": "public",
                    "node_ids": [
                        "keeper_confrontation",
                        "ending_restored_confession",
                        "ending_restored_by_record",
                        "ending_restored_quiet",
                    ],
                },
                {
                    "id": "o_smugglers_errand",
                    "name": "Settle the smuggler's offer",
                    "visibility": "public",
                    "node_ids": ["smuggler_offer", "ending_smuggler_deal"],
                },
            ],
            "milestones": [{
                "id": "m_lighthouse_lit",
                "name": "The northern light burns",
                "visibility": "public",
                "node_ids": [
                    "ending_restored_confession",
                    "ending_restored_by_record",
                    "ending_restored_quiet",
                ],
            }],
            "milestone_advancement": [{
                "milestone_id": "m_lighthouse_lit",
                "target_level": 2,
            }],
            "world_seed": {
                "entities": [],
                "relations": [],
                "facts": [
                    {"key": "commission.accepted", "value": False, "visibility": "public"},
                    {"key": "dock.investigated", "value": False, "visibility": "public"},
                    {"key": "island.landed", "value": False, "visibility": "public"},
                    {"key": "lighthouse.restored", "value": False, "visibility": "public"},
                    {"key": "keeper.exposed", "value": False, "visibility": "gm"},
                    {"key": "smuggler.contacted", "value": False, "visibility": "gm"},
                    {"key": "smuggler.deal_taken", "value": False, "visibility": "gm"},
                    {"key": "truth.lamp_oil_sold", "value": True, "visibility": "gm"},
                ],
                "processes": [],
            },
            "scenes": [
                {
                    "scene_id": "tavern",
                    "name": "The Salt Lantern Tavern",
                    "asset_id": "tavern_scene",
                    "tokens": [{
                        "token_id": "tok_clerk", "x": 120, "y": 140,
                        "npc_ref": "npc:clerk_avery",
                    }],
                    "walls": [{
                        "wall_id": "w_tavern_bar", "x0": 0, "y0": 40,
                        "x1": 180, "y1": 40, "door": 0, "door_state": 0,
                    }],
                    "source_refs": tavern_scene_refs,
                },
                {
                    "scene_id": "dock",
                    "name": "The Night Quay",
                    "asset_id": "dock_scene",
                    "tokens": [{
                        "token_id": "tok_dockhand", "x": 90, "y": 110,
                        "npc_ref": "npc:dockhand_brin",
                    }],
                    "walls": [{
                        "wall_id": "w_dock_edge", "x0": 0, "y0": 200,
                        "x1": 200, "y1": 200, "door": 0, "door_state": 0,
                    }],
                    "source_refs": dock_scene_refs,
                },
                {
                    "scene_id": "lighthouse",
                    "name": "Gullhaven Light",
                    "asset_id": "lighthouse_scene",
                    "tokens": [{
                        "token_id": "tok_keeper", "x": 100, "y": 100,
                        "npc_ref": "npc:keeper_marrow",
                    }],
                    "walls": [{
                        "wall_id": "w_lamp_door", "x0": 80, "y0": 60,
                        "x1": 120, "y1": 60, "door": 1, "door_state": 0,
                    }],
                    "source_refs": lighthouse_scene_refs,
                },
            ],
            "npc_entities": [
                {
                    "npc_id": "clerk_avery",
                    "name": "Clerk Avery",
                    "description": "Harbor clerk with a wax-sealed commission writ and a tidy ledger.",
                    "source_refs": [
                        {"ref": "source_block:clerk_greeting", "role": "narration"},
                        {"ref": "source_block:commission_terms", "role": "reference",
                         "usage_hint": "Avery can restate the commission terms and the prepayment."},
                    ],
                },
                {
                    "npc_id": "dockhand_brin",
                    "name": "Dockhand Brin",
                    "description": "Weathered dockhand who watched the evening barges.",
                    "source_refs": [
                        {"ref": "source_block:dockhand_hint", "role": "narration"},
                    ],
                },
                {
                    "npc_id": "smuggler_vey",
                    "name": "Smuggler Vey",
                    "description": "Hooded go-between with a sealed purse and a forged landing chit.",
                    "source_refs": [
                        {"ref": "source_block:smuggler_note", "role": "reference",
                         "usage_hint": "Vey's forged chit names the barge and the landing hour."},
                    ],
                },
                {
                    "npc_id": "keeper_marrow",
                    "name": "Keeper Marrow",
                    "description": "Lighthouse keeper who bars the lamp room door and avoids the party's eyes.",
                    "source_refs": [
                        {"ref": "source_block:keeper_truth", "role": "reference",
                         "usage_hint": "GM truth and motive for the keeper; read before adjudicating the confrontation."},
                        {"ref": "source_block:keeper_knowledge", "role": "reference",
                         "usage_hint": "What the keeper knows when questioned about the oil and the barge."},
                        {
                            "ref": "source_block:keeper_lie",
                            "role": "narration",
                            "conditions": [{
                                "type": "world.fact_equals",
                                "key": "keeper.exposed",
                                "value": False,
                            }],
                        },
                        {
                            "ref": "source_block:keeper_confession",
                            "role": "narration",
                            "conditions": [{
                                "type": "world.fact_equals",
                                "key": "keeper.exposed",
                                "value": True,
                            }],
                        },
                        {"ref": "source_block:keeper_exposure_rule", "role": "resolution"},
                    ],
                    "actor_view": {
                        "knowledge_refs": [
                            "source_block:keeper_knowledge",
                            "source_block:keeper_confession",
                        ],
                        "dialogue_refs": [
                            "source_block:keeper_lie",
                            "source_block:keeper_confession",
                        ],
                    },
                },
            ],
            "handouts": [{
                "handout_id": "commission_note",
                "name": "Writ of Commission",
                "description": (
                    "A wax-sealed writ from the harbor council: restore the northern "
                    "light before the storm; ten gold in advance and the balance on "
                    "settlement."
                ),
            }],
        },
        "catalogs": {"monsters": [], "encounters": [], "npcs": [], "items": []},
        "media": {
            "assets": [
                {
                    "asset_id": "tavern_scene", "kind": "illustration",
                    "handling": "packaged", "path": "media/tavern.png",
                    "role": "scene_image",
                },
                {
                    "asset_id": "dock_scene", "kind": "illustration",
                    "handling": "packaged", "path": "media/dock.png",
                    "role": "scene_image",
                },
                {
                    "asset_id": "lighthouse_scene", "kind": "illustration",
                    "handling": "packaged", "path": "media/lighthouse.png",
                    "role": "scene_image",
                },
            ],
        },
        "degradations": [],
        "decisions": [
            {
                "id": "policy_no_forced_combat",
                "kind": "policy",
                "what": (
                    "Set source_policy.forced_opening=false so the narrative sample "
                    "opens without a forced combat encounter."
                ),
                "why": "The sample is a 20-30 minute narrative short with no required battle.",
            },
        ],
        "open_questions": [],
        "verification": {
            "smoke_encounters": [],
            "expected_ending": True,
            "expected_terminal_nodes": [
                "ending_smuggler_deal",
                "ending_restored_confession",
                "ending_restored_by_record",
                "ending_restored_quiet",
            ],
        },
    }


# ---------------------------------------------------------------------------
# Pure-original "tavern short" Plan (no PDF, no source, authored only)
# ---------------------------------------------------------------------------


def tavern_short_plan() -> dict[str, Any]:
    """A minimal authored-only Plan v2 with no source file, pages or evidence."""

    return {
        "plan_version": 2,
        "runtime": "core:dnd2024",
        "profile": "tactical",
        "module": {
            "plugin_id": "tavern-short",
            "adventure_id": "plugin:tavern-short",
            "name": "The Tavern Bet",
            "version": "0.1.0",
            "language": "en",
            "runtime": "core:dnd2024",
            "world_policy": "fixed",
            "description": "A minimal original tavern vignette with no source PDF.",
            "chapter_dir": "tavern_short",
            "source_policy": {
                "forced_opening": False,
                "invent_endings": True,
                "value_conflict": "source_wins",
                "unmodeled": "text_only",
            },
        },
        "world": {
            "world_id": "tavern_short",
            "template": {
                "world_name": "Rainy Harbor",
                "language": "en",
                "description": "One rainy night in a harbor tavern.",
                "world_setting": "A firelit common room where travelers trade rumors and wagers.",
                "starter_scene": "Rain drums on the shutters of the Salt Lantern as a traveler makes a wager.",
                "default_rule": "dnd2024_srd",
            },
        },
        "source_library": {
            "sections": [{
                "section_id": "tavern_tale",
                "title": "The Tavern Bet",
                "order": 1,
            }],
            "blocks": [
                _block(
                    "tavern_intro", "Tavern Evening", "tavern_tale", 1,
                    "Rain drums on the shutters of the Salt Lantern. A traveler "
                    "offers a wager: one silver says the old bell in the tower rings "
                    "before midnight.",
                    _authored(),
                ),
                _block(
                    "bet_terms", "The Wager", "tavern_tale", 2,
                    "The traveler sets a silver coin on the table and waits for an "
                    "answer.",
                    _authored(),
                ),
                _block(
                    "ending_bell", "The Bell Rings", "tavern_tale", 3,
                    "Before the last stroke of midnight the old bell tolls across the "
                    "harbor; the traveler pays the silver and laughs.",
                    _authored(),
                ),
            ],
        },
        "adventure": {
            "name": "The Tavern Bet",
            "summary": "A traveler wagers one silver that the old tower bell will ring before midnight.",
            "automation_level": "guided",
            "estimated_minutes": 10,
            "recommended_level": 1,
            "chapters": [{"id": "ch1", "name": "One Night at the Quay"}],
            "start_node_ids": ["tavern_evening"],
            "nodes": [
                {
                    "id": "tavern_evening",
                    "type": "scene",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "name": "An Evening at the Tavern",
                    "description": (
                        "Rain drums on the shutters. A traveler slides a silver coin "
                        "across the table and offers a wager about the old tower bell."
                    ),
                    "transitions": [{
                        "to": "betting_table",
                        "conditions": [{
                            "type": "world.fact_equals",
                            "key": "bet.offered",
                            "value": True,
                        }],
                    }],
                    "on_complete": [
                        {"type": "world_op", "op": {
                            "op": "set_fact", "key": "bet.offered", "value": True}},
                    ],
                    "source_refs": [
                        {"ref": "source_block:tavern_intro", "role": "narration"},
                    ],
                },
                {
                    "id": "betting_table",
                    "type": "decision",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "choice_mode": "exclusive",
                    "name": "Taking the Bet",
                    "description": (
                        "The traveler sets the coin on the table and waits, one "
                        "eyebrow raised."
                    ),
                    "transitions": [
                        {
                            "to": "ending_bell_rang",
                            "choice_id": "take_bet",
                            "choice_label": "Take the bet",
                            "conditions": [{
                                "type": "world.fact_equals",
                                "key": "bet.offered",
                                "value": True,
                            }],
                        },
                        {
                            "to": "ending_walked_away",
                            "choice_id": "decline_bet",
                            "choice_label": "Decline the bet",
                        },
                    ],
                    "on_complete": [
                        {"type": "world_op", "op": {
                            "op": "set_fact", "key": "bet.decided", "value": True}},
                    ],
                    "source_refs": [
                        {"ref": "source_block:bet_terms", "role": "narration"},
                    ],
                },
                {
                    "id": "ending_bell_rang",
                    "type": "ending",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "name": "The Bell Rings",
                    "description": (
                        "Before the last stroke of midnight the old bell tolls across "
                        "the harbor; the traveler pays the silver and laughs."
                    ),
                    "transitions": [],
                    "on_complete": [
                        {"type": "world_op", "op": {
                            "op": "set_fact", "key": "bet.paid", "value": True}},
                        {"type": "progress_event", "kind": "objective_completed",
                         "id": "o_settle_bet"},
                        {"type": "progress_event", "kind": "milestone_reached",
                         "id": "m_tavern_night"},
                    ],
                    "source_refs": [
                        {"ref": "source_block:ending_bell", "role": "narration"},
                    ],
                },
                {
                    "id": "ending_walked_away",
                    "type": "ending",
                    "chapter_id": "ch1",
                    "visibility": "public",
                    "optional": False,
                    "name": "A Quiet Exit",
                    "description": (
                        "The traveler pockets the coin and turns back to the fire as "
                        "the rain eases."
                    ),
                    "transitions": [],
                    "on_complete": [
                        {"type": "world_op", "op": {
                            "op": "set_fact", "key": "bet.declined", "value": True}},
                        {"type": "progress_event", "kind": "objective_completed",
                         "id": "o_settle_bet"},
                        {"type": "progress_event", "kind": "milestone_reached",
                         "id": "m_tavern_night"},
                    ],
                },
            ],
            "objectives": [{
                "id": "o_settle_bet",
                "name": "Settle the wager",
                "visibility": "public",
                "node_ids": ["betting_table", "ending_bell_rang", "ending_walked_away"],
            }],
            "milestones": [{
                "id": "m_tavern_night",
                "name": "The wager is settled",
                "visibility": "public",
                "node_ids": ["ending_bell_rang", "ending_walked_away"],
            }],
            "world_seed": {
                "entities": [],
                "relations": [],
                "facts": [
                    {"key": "bet.offered", "value": False, "visibility": "public"},
                    {"key": "bet.decided", "value": False, "visibility": "public"},
                    {"key": "bet.paid", "value": False, "visibility": "public"},
                    {"key": "bet.declined", "value": False, "visibility": "public"},
                ],
                "processes": [],
            },
        },
        "catalogs": {"monsters": [], "encounters": [], "npcs": [], "items": []},
        "media": {"assets": []},
        "degradations": [],
        "decisions": [{
            "id": "policy_no_forced_combat",
            "kind": "policy",
            "what": "Set source_policy.forced_opening=false for a pure narrative vignette.",
            "why": "This original sample has no encounters and no forced battle.",
        }],
        "open_questions": [],
        "verification": {
            "smoke_encounters": [],
            "expected_ending": True,
            "expected_terminal_nodes": ["ending_bell_rang", "ending_walked_away"],
        },
    }


# ---------------------------------------------------------------------------
# Deterministic turn script (canonical, reused by R2-R5)
# ---------------------------------------------------------------------------


def lighthouse_turn_script() -> dict[str, Any]:
    """Return the canonical deterministic turn script for ``lost_lighthouse``."""

    tavern_start_projection = {
        "scene_status": "node_focused",
        "current_scene_ref": "scene:tavern",
        "focused_node_ids": ["tavern_commission"],
        "present_resource_refs": ["scene:tavern", "npc:clerk_avery"],
        "inline_refs": [
            "source_block:clerk_greeting",
            "source_block:commission_terms",
        ],
        "reference_refs_include": ["source_section:lighthouse_record"],
    }
    dock_projection = {
        "scene_status": "node_focused",
        "current_scene_ref": "scene:dock",
        "focused_node_ids": ["dock_quay"],
        "present_resource_refs": [
            "scene:dock",
            "npc:dockhand_brin",
        ],
        "inline_refs": [
            "source_block:dock_arrival",
            "source_block:dock_secret",
            "source_block:dockhand_hint",
        ],
        "reference_refs_include": ["source_block:lighthouse_log_delivery"],
    }
    smuggler_projection = {
        "scene_status": "node_focused",
        "current_scene_ref": "scene:dock",
        "focused_node_ids": ["smuggler_offer"],
        "present_resource_refs": [
            "scene:dock",
            "npc:dockhand_brin",
            "npc:smuggler_vey",
        ],
        "inline_refs": [
            "source_block:dockhand_hint",
            "source_block:smuggler_proposition",
            "source_block:smuggler_secret",
        ],
        "inline_refs_exclude": [
            "source_block:keeper_lie",
            "source_block:keeper_confession",
            "source_block:lighthouse_log_delivery",
        ],
        "reference_refs_include": [
            "source_block:lighthouse_log_delivery",
            "source_block:smuggler_note",
        ],
        "reference_refs_exclude": [
            "source_block:keeper_truth",
            "source_block:keeper_knowledge",
        ],
    }
    island_projection = {
        "scene_status": "node_focused",
        "current_scene_ref": "scene:lighthouse",
        "focused_node_ids": ["keeper_confrontation"],
        "present_resource_refs": ["scene:lighthouse", "npc:keeper_marrow"],
        "inline_refs": [
            "source_block:island_arrival",
            "source_block:keeper_lie",
            "source_block:lighthouse_log_delivery",
        ],
        "resolution_refs": ["source_block:keeper_exposure_rule"],
        "excluded_refs_include": ["source_block:keeper_confession"],
        "reference_refs_include": [
            "source_block:keeper_knowledge",
            "source_block:keeper_truth",
            "source_block:lamp_oil_source",
            "source_block:harbor_notice_adapted",
        ],
        "reference_refs_exclude": [
            "source_block:smuggler_secret",
            "source_block:smuggler_proposition",
        ],
        "reference_via_include": [{
            "ref": "source_block:lamp_oil_source",
            "via": "source_block:lighthouse_log_delivery",
        }],
        "reference_via_forbid": ["source_block:lamp_oil_source"],
    }
    island_presented_projection = {
        "scene_status": "node_focused",
        "current_scene_ref": "scene:lighthouse",
        "focused_node_ids": ["keeper_confrontation"],
        "inline_refs": [
            "source_block:keeper_lie",
            "source_block:lighthouse_log_delivery",
        ],
        "presented_narration_refs_include": ["source_block:island_arrival"],
        "reference_refs_include": ["source_block:lamp_oil_source"],
    }

    return {
        "schema_version": 1,
        "adventure": "lost_lighthouse",
        "plan": "plan.json",
        "source": "source",
        "scenarios": [
            {
                "id": "restore_by_confession",
                "summary": "Main line: commission, dock, refuse smugglers, expose the keeper.",
                "steps": [
                    {
                        "id": "open-tavern",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:tavern"},
                        "expect": {
                            "active_nodes": ["tavern_commission"],
                            "projection": tavern_start_projection,
                        },
                    },
                    {
                        "id": "complete-commission",
                        "action": {"type": "complete_node", "node_id": "tavern_commission"},
                        "expect": {
                            "completed_nodes": ["tavern_commission"],
                            "active_nodes": ["dock_quay"],
                            "facts": {"commission.accepted": True},
                            "reveals_handouts": ["handout:commission_note"],
                            "pending_reward_total": 10,
                            "projection": {
                                "scene_status": "free_scene",
                                "current_scene_ref": "scene:tavern",
                                "focused_node_ids": [],
                                "present_resource_refs": [
                                    "scene:tavern",
                                    "npc:clerk_avery",
                                ],
                                "inline_refs": ["source_block:clerk_greeting"],
                            },
                        },
                    },
                    {
                        "id": "walk-the-quay",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:dock"},
                        "expect": {"projection": dock_projection},
                    },
                    {
                        "id": "complete-dock",
                        "action": {"type": "complete_node", "node_id": "dock_quay"},
                        "expect": {
                            "active_nodes": ["keeper_confrontation", "smuggler_offer"],
                            "facts": {"dock.investigated": True},
                            "projection": smuggler_projection,
                        },
                    },
                    {
                        "id": "go-to-the-island",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:lighthouse"},
                        "expect": {"projection": island_projection},
                    },
                    {
                        "id": "retry-narration-before-presenting",
                        "action": {"type": "expect_only"},
                        "expect": {"projection": {
                            "inline_refs_include": ["source_block:island_arrival"],
                        }},
                    },
                    {
                        "id": "mark-island-narration-presented",
                        "action": {"type": "mark_presented", "node_id": "keeper_confrontation"},
                        "expect": {"projection": island_presented_projection},
                    },
                    {
                        "id": "presented-narration-stays-suppressed",
                        "action": {"type": "mark_presented", "node_id": "keeper_confrontation"},
                        "expect": {"projection": island_presented_projection},
                    },
                    {
                        "id": "refuse-smugglers",
                        "action": {
                            "type": "complete_node",
                            "node_id": "smuggler_offer",
                            "choice_id": "refuse_offer",
                        },
                        "expect": {
                            "active_nodes": ["keeper_confrontation"],
                            "facts": {"smuggler.contacted": True},
                        },
                    },
                    {
                        "id": "expose-keeper",
                        "action": {
                            "type": "complete_node",
                            "node_id": "keeper_confrontation",
                            "choice_id": "expose_keeper",
                        },
                        "expect": {
                            "active_nodes": ["ending_restored_confession"],
                            "facts": {"island.landed": True},
                            "projection": {
                                "scene_status": "free_scene",
                                "current_scene_ref": "scene:lighthouse",
                                "present_resource_refs": [
                                    "scene:lighthouse",
                                    "npc:keeper_marrow",
                                ],
                                "inline_refs": [
                                    "source_block:keeper_lie",
                                    "source_block:lighthouse_log_delivery",
                                ],
                                "excluded_refs_include": [
                                    "source_block:keeper_confession",
                                ],
                            },
                        },
                    },
                    {
                        "id": "finish-confession-ending",
                        "action": {
                            "type": "complete_node",
                            "node_id": "ending_restored_confession",
                        },
                        "expect": {
                            "active_nodes": [],
                            "ending_node_id": "ending_restored_confession",
                            "facts": {
                                "keeper.exposed": True,
                                "lighthouse.restored": True,
                            },
                            "fact_visibility": {"truth.lamp_oil_sold": "public"},
                            "reveals_facts": ["truth.lamp_oil_sold"],
                            "completed_objectives": ["o_restore_lighthouse"],
                            "completed_milestones": ["m_lighthouse_lit"],
                            "pending_reward_total": 50,
                            "projection": {
                                "scene_status": "free_scene",
                                "current_scene_ref": "scene:lighthouse",
                                "present_resource_refs": [
                                    "scene:lighthouse",
                                    "npc:keeper_marrow",
                                ],
                                "inline_refs": [
                                    "source_block:keeper_confession",
                                    "source_block:lighthouse_log_delivery",
                                ],
                                "excluded_refs_include": ["source_block:keeper_lie"],
                                "reference_refs_include": ["source_block:keeper_truth"],
                            },
                        },
                    },
                    {
                        "id": "revisit-tavern",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:tavern"},
                        "expect": {
                            "pending_reward_total": 50,
                            "projection": {
                                "scene_status": "free_scene",
                                "current_scene_ref": "scene:tavern",
                                "present_resource_refs": [
                                    "scene:tavern",
                                    "npc:clerk_avery",
                                ],
                                "inline_refs": ["source_block:clerk_greeting"],
                            },
                        },
                    },
                    {
                        "id": "revisit-does-not-reward",
                        "action": {
                            "type": "complete_node",
                            "node_id": "tavern_commission",
                            "expect_error": True,
                        },
                        "expect": {"pending_reward_total": 50},
                    },
                ],
            },
            {
                "id": "restore_by_record",
                "summary": "Physical-evidence solution: restore the light without a confession.",
                "steps": [
                    {
                        "id": "complete-commission",
                        "action": {"type": "complete_node", "node_id": "tavern_commission"},
                        "expect": {"active_nodes": ["dock_quay"]},
                    },
                    {
                        "id": "complete-dock",
                        "action": {"type": "complete_node", "node_id": "dock_quay"},
                        "expect": {"active_nodes": ["keeper_confrontation", "smuggler_offer"]},
                    },
                    {
                        "id": "present-the-record",
                        "action": {
                            "type": "complete_node",
                            "node_id": "keeper_confrontation",
                            "choice_id": "present_record",
                        },
                        "expect": {
                            "active_nodes": [
                                "smuggler_offer",
                                "ending_restored_by_record",
                            ],
                            "facts": {"island.landed": True},
                        },
                    },
                    {
                        "id": "finish-record-ending",
                        "action": {
                            "type": "complete_node",
                            "node_id": "ending_restored_by_record",
                        },
                        "expect": {
                            "active_nodes": [],
                            "ending_node_id": "ending_restored_by_record",
                            "facts": {
                                "keeper.exposed": False,
                                "lighthouse.restored": True,
                            },
                            "fact_visibility": {"truth.lamp_oil_sold": "public"},
                            "reveals_facts": ["truth.lamp_oil_sold"],
                            "completed_objectives": ["o_restore_lighthouse"],
                            "completed_milestones": ["m_lighthouse_lit"],
                            "pending_reward_total": 40,
                        },
                    },
                    {
                        "id": "keeper-still-denies",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:lighthouse"},
                        "expect": {"projection": {
                            "scene_status": "free_scene",
                            "inline_refs": [
                                "source_block:keeper_lie",
                                "source_block:lighthouse_log_delivery",
                            ],
                            "excluded_refs_include": ["source_block:keeper_confession"],
                        }},
                    },
                ],
            },
            {
                "id": "keep_keeper_secret",
                "summary": "Quiet restoration: the light burns, the truth stays hidden.",
                "steps": [
                    {
                        "id": "complete-commission",
                        "action": {"type": "complete_node", "node_id": "tavern_commission"},
                        "expect": {"active_nodes": ["dock_quay"]},
                    },
                    {
                        "id": "complete-dock",
                        "action": {"type": "complete_node", "node_id": "dock_quay"},
                        "expect": {"active_nodes": ["keeper_confrontation", "smuggler_offer"]},
                    },
                    {
                        "id": "keep-the-secret",
                        "action": {
                            "type": "complete_node",
                            "node_id": "keeper_confrontation",
                            "choice_id": "keep_secret",
                        },
                        "expect": {
                            "active_nodes": [
                                "smuggler_offer",
                                "ending_restored_quiet",
                            ],
                            "facts": {"island.landed": True},
                        },
                    },
                    {
                        "id": "finish-quiet-ending",
                        "action": {
                            "type": "complete_node",
                            "node_id": "ending_restored_quiet",
                        },
                        "expect": {
                            "active_nodes": [],
                            "ending_node_id": "ending_restored_quiet",
                            "facts": {
                                "keeper.exposed": False,
                                "lighthouse.restored": True,
                            },
                            "fact_visibility": {"truth.lamp_oil_sold": "gm"},
                            "reveals_facts": [],
                            "completed_objectives": ["o_restore_lighthouse"],
                            "completed_milestones": ["m_lighthouse_lit"],
                            "pending_reward_total": 30,
                        },
                    }
                ],
            },
            {
                "id": "accept_smuggler_deal",
                "summary": "Parallel smuggling branch: take the purse and let the light stay dark.",
                "steps": [
                    {
                        "id": "complete-commission",
                        "action": {"type": "complete_node", "node_id": "tavern_commission"},
                        "expect": {"active_nodes": ["dock_quay"]},
                    },
                    {
                        "id": "complete-dock",
                        "action": {"type": "complete_node", "node_id": "dock_quay"},
                        "expect": {"active_nodes": ["keeper_confrontation", "smuggler_offer"]},
                    },
                    {
                        "id": "accept-offer",
                        "action": {
                            "type": "complete_node",
                            "node_id": "smuggler_offer",
                            "choice_id": "accept_offer",
                        },
                        "expect": {
                            "active_nodes": [
                                "keeper_confrontation",
                                "ending_smuggler_deal",
                            ],
                            "facts": {
                                "smuggler.contacted": True,
                                "smuggler.deal_taken": False,
                                "lighthouse.restored": False,
                            },
                        },
                    },
                    {
                        "id": "finish-deal-ending",
                        "action": {
                            "type": "complete_node",
                            "node_id": "ending_smuggler_deal",
                        },
                        "expect": {
                            "active_nodes": [],
                            "ending_node_id": "ending_smuggler_deal",
                            "facts": {
                                "smuggler.contacted": True,
                                "smuggler.deal_taken": True,
                                "lighthouse.restored": False,
                            },
                            "completed_objectives": ["o_smugglers_errand"],
                            "pending_reward_total": 40,
                        },
                    },
                    {
                        "id": "after-the-deal-quay",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:dock"},
                        "expect": {"projection": {
                            "scene_status": "free_scene",
                            "present_resource_refs": [
                                "scene:dock",
                                "npc:dockhand_brin",
                            ],
                            "inline_refs": ["source_block:dockhand_hint"],
                        }},
                    },
                ],
            },
            {
                "id": "free_scene_bypass",
                "summary": "Free scene before the dock: go straight to the island, then back to the tavern.",
                "steps": [
                    {
                        "id": "bypass-to-island",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:lighthouse"},
                        "expect": {
                            "active_nodes": ["tavern_commission"],
                            "projection": {
                                "scene_status": "free_scene",
                                "current_scene_ref": "scene:lighthouse",
                                "focused_node_ids": [],
                                "present_resource_refs": [
                                    "scene:lighthouse",
                                    "npc:keeper_marrow",
                                ],
                                "inline_refs": [
                                    "source_block:keeper_lie",
                                    "source_block:lighthouse_log_delivery",
                                ],
                                "resolution_refs": ["source_block:keeper_exposure_rule"],
                                "reference_refs_include": [
                                    "source_block:lamp_oil_source",
                                    "source_block:keeper_knowledge",
                                    "source_block:keeper_truth",
                                ],
                            },
                        },
                    },
                    {
                        "id": "return-to-tavern",
                        "action": {"type": "set_scene_anchor", "scene_ref": "scene:tavern"},
                        "expect": {
                            "projection": tavern_start_projection,
                        },
                    },
                ],
            },
        ],
    }


__all__ = [
    "LIGHTHOUSE_MEDIA",
    "PAGE_TEXTS",
    "SOURCE_SHA256",
    "lighthouse_plan",
    "lighthouse_turn_script",
    "source_index",
    "source_pages",
    "tavern_short_plan",
    "write_lighthouse_media",
    "write_lighthouse_source",
]
