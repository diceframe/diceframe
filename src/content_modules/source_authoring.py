"""Rule-neutral source-authoring descriptor contract (R4-1).

Declares the closed field sets, provenance kinds, reference roles and batch
limits shared by the workbench API, the batch expansion module and the
descriptor payload returned to authoring clients.  No concrete ruleset name,
runtime identifier or rule-private field appears here; values are derived from
the core source-block and actor-view contracts where they already exist.
"""

from __future__ import annotations

from typing import Any

from src.adventures.actor_view import (
    ACTOR_VIEW_DIALOGUE,
    ACTOR_VIEW_KEYS,
    ACTOR_VIEW_KNOWLEDGE,
    MAX_ACTOR_VIEW_REFS,
)
from src.adventures.source_blocks import (
    MAX_SOURCE_BLOCK_TEXT_CHARS,
    MAX_SOURCE_REFS_PER_NODE,
    MAX_SOURCE_TITLE_CHARS,
    SOURCE_REF_ROLES,
)

ID_PATTERN = r"^[a-z0-9][a-z0-9_.-]*$"

PROVENANCE_KINDS = ("authored", "extracted", "adapted")
PROVENANCE_KEYS = ("kind", "revision", "relation")
PROVENANCE_RELATIONS = ("translation", "adaptation")
EVIDENCE_KEYS = (
    "source_sha256", "page", "block_id", "char_start", "char_end", "quote_sha256",
)
MAX_EVIDENCE_PER_BLOCK = 16

SOURCE_RESOLUTIONS = ("compile", "index_only", "dropped")
SOURCE_SECTION_KEYS = ("section_id", "title", "parent_ref", "order", "resolution")
SOURCE_BLOCK_KEYS = (
    "block_id", "name", "section_ref", "order", "text", "evidence",
    "see_also_refs", "resolution", "provenance",
)
MAX_SOURCE_LIBRARY_RECORDS = 512

SOURCE_REF_PREFIXES = ("source_block:", "source_section:")
SOURCE_REF_ENTRY_KEYS = ("ref", "role", "conditions", "usage_hint")
REFERENCE_ROLE = "reference"
SENSITIVE_SOURCE_REF_ROLES = ("narration", "resolution")

BATCH_OPERATIONS = ("upsert", "remove")
MAX_BATCH_CHANGED_NODES = 100
MAX_BATCH_TARGET_NODES = 512
SHARED_REFERENCE_STATUS = "pending-r1-6"


def source_authoring_descriptor() -> dict[str, Any]:
    """Return the rule-neutral descriptor payload section for authoring UIs."""

    return {
        "provenance": {
            "kinds": list(PROVENANCE_KINDS),
            "keys": list(PROVENANCE_KEYS),
            "relations": list(PROVENANCE_RELATIONS),
            "evidence_keys": list(EVIDENCE_KEYS),
            "max_evidence_per_block": MAX_EVIDENCE_PER_BLOCK,
            "authored_requires_evidence": False,
            "extracted_requires_evidence": True,
            "adapted_requires_evidence": True,
        },
        "sections": {
            "keys": list(SOURCE_SECTION_KEYS),
            "resolutions": list(SOURCE_RESOLUTIONS),
            "max_records": MAX_SOURCE_LIBRARY_RECORDS,
        },
        "blocks": {
            "keys": list(SOURCE_BLOCK_KEYS),
            "id_pattern": ID_PATTERN,
            "max_text_chars": MAX_SOURCE_BLOCK_TEXT_CHARS,
            "max_title_chars": MAX_SOURCE_TITLE_CHARS,
            "see_also_prefixes": list(SOURCE_REF_PREFIXES),
        },
        "references": {
            "entry_keys": list(SOURCE_REF_ENTRY_KEYS),
            "roles": list(SOURCE_REF_ROLES),
            "prefixes": list(SOURCE_REF_PREFIXES),
            "max_per_node": MAX_SOURCE_REFS_PER_NODE,
            "usage_hint_required_roles": [REFERENCE_ROLE],
            "sensitive_roles": list(SENSITIVE_SOURCE_REF_ROLES),
        },
        "actor_view": {
            "knowledge_key": ACTOR_VIEW_KNOWLEDGE,
            "dialogue_key": ACTOR_VIEW_DIALOGUE,
            "keys": [ACTOR_VIEW_KNOWLEDGE, ACTOR_VIEW_DIALOGUE],
            "max_refs": MAX_ACTOR_VIEW_REFS,
            "allowed_on": ["npc_entities"],
        },
        "batch": {
            "operations": list(BATCH_OPERATIONS),
            "identity": ["ref", "role"],
            "max_changed_nodes": MAX_BATCH_CHANGED_NODES,
            "max_target_nodes": MAX_BATCH_TARGET_NODES,
            "sensitive_roles": list(SENSITIVE_SOURCE_REF_ROLES),
            "default_chapter_spread": False,
        },
        "shared_references": {
            "status": SHARED_REFERENCE_STATUS,
            "resolution": "adventure-local-only",
        },
    }


__all__ = [
    "BATCH_OPERATIONS",
    "EVIDENCE_KEYS",
    "ID_PATTERN",
    "MAX_BATCH_CHANGED_NODES",
    "MAX_BATCH_TARGET_NODES",
    "MAX_EVIDENCE_PER_BLOCK",
    "MAX_SOURCE_LIBRARY_RECORDS",
    "PROVENANCE_KEYS",
    "PROVENANCE_KINDS",
    "PROVENANCE_RELATIONS",
    "REFERENCE_ROLE",
    "SENSITIVE_SOURCE_REF_ROLES",
    "SHARED_REFERENCE_STATUS",
    "SOURCE_BLOCK_KEYS",
    "SOURCE_REF_ENTRY_KEYS",
    "SOURCE_REF_PREFIXES",
    "SOURCE_RESOLUTIONS",
    "SOURCE_SECTION_KEYS",
    "source_authoring_descriptor",
]
