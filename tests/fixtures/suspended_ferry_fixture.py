"""Original test fixture: "Suspended Ferry Day" (《停航日》) for CoC & Investigation acceptance.

Strictly lives under ``tests/fixtures/`` — never imported by production ``src/`` code.
Provides deterministic investigators, scene/evidence definitions, and a second-era
generic fixture factory so engine decoupling can be verified without sample IDs.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

# Unique synthetic canary token for leak assertions (R08).
SECRET_BACK_CANARY = "DF-CANARY-B7-HOLD-991"
SECRET_BACK_PARAPHRASE = "cargo bay B7"

INVESTIGATOR_A_UID = "player_a"
INVESTIGATOR_B_UID = "player_b"
AI_COMPANION_UID = "ai_companion"
SPECTATOR_UID = "spectator_guest"
KEEPER_UID = "keeper_gm"


def suspended_ferry_players() -> dict[str, dict[str, Any]]:
    """Build Investigator A, Investigator B, and an AI companion following B."""
    return {
        INVESTIGATOR_A_UID: {
            "user_id": INVESTIGATOR_A_UID,
            "character_name": "Investigator A",
            "control_mode": "human",
            "character_sheet": {
                "character_id": "char_alpha",
                "name": "Investigator A",
                "hp": 12,
                "max_hp": 12,
                "sanity": 65,
                "max_sanity": 99,
                "luck": 55,
                "max_luck": 99,
                "attributes": {
                    "str": 50, "con": 60, "siz": 60, "dex": 55,
                    "app": 50, "int": 70, "pow": 65, "edu": 75,
                },
                "skills": [
                    {"name": "Spot Hidden", "key": "spot_hidden", "value": 55},
                    {"name": "Library Use", "key": "library_use", "value": 60},
                    {"name": "Persuade", "key": "persuade", "value": 45},
                ],
                "resources": {
                    "luck": {"current": 55, "max": 99},
                    "sanity": {"current": 65, "max": 99},
                },
            },
        },
        INVESTIGATOR_B_UID: {
            "user_id": INVESTIGATOR_B_UID,
            "character_name": "Investigator B",
            "control_mode": "human",
            "character_sheet": {
                "character_id": "char_beta",
                "name": "Investigator B",
                "hp": 11,
                "max_hp": 11,
                "sanity": 60,
                "max_sanity": 99,
                "luck": 50,
                "max_luck": 99,
                "attributes": {
                    "str": 55, "con": 55, "siz": 55, "dex": 60,
                    "app": 55, "int": 65, "pow": 60, "edu": 65,
                },
                "skills": [
                    {"name": "Spot Hidden", "key": "spot_hidden", "value": 40},
                    {"name": "Charm", "key": "charm", "value": 60},
                    {"name": "Accounting", "key": "accounting", "value": 50},
                ],
                "resources": {
                    "luck": {"current": 50, "max": 99},
                    "sanity": {"current": 60, "max": 99},
                },
            },
        },
        AI_COMPANION_UID: {
            "user_id": AI_COMPANION_UID,
            "character_name": "Deckhand Helper (AI)",
            "control_mode": "ai",
            "character_sheet": {
                "character_id": "char_ai_helper",
                "name": "Deckhand Helper (AI)",
                "hp": 10,
                "max_hp": 10,
                "sanity": 55,
                "max_sanity": 99,
                "luck": 45,
                "max_luck": 99,
                "attributes": {
                    "str": 50, "con": 50, "siz": 50, "dex": 55,
                    "app": 50, "int": 55, "pow": 55, "edu": 50,
                },
                "skills": [
                    {"name": "Spot Hidden", "key": "spot_hidden", "value": 35},
                ],
                "resources": {
                    "luck": {"current": 45, "max": 99},
                    "sanity": {"current": 55, "max": 99},
                },
            },
        },
    }


def suspended_ferry_evidence_catalog() -> dict[str, dict[str, Any]]:
    """Declarative evidence definitions for 《停航日》 (pure data, zero engine hardcoding)."""
    return deepcopy({
        "notice_suspension": {
            "item_id": "notice_suspension",
            "title": "Ferry Suspension Notice",
            "source_location": "pier_gate",
            "acquisition": "passive",
            "visibility": "public",
            "facets": {
                "notice_body": {
                    "facet_id": "notice_body",
                    "label": "Notice",
                    "text": "Passenger ferries are suspended today; maintenance launches remain exempt.",
                    "requires_action": False,
                    "requires_check": False,
                    "supports_hypotheses": ["maintenance_launch_exemption"],
                },
            },
        },
        "ticket_stub_17": {
            "item_id": "ticket_stub_17",
            "title": "Ticket Stub #17",
            "source_location": "ticket_office",
            "acquisition": "active",
            "visibility": "recipient_only",
            "facets": {
                "front": {
                    "facet_id": "front",
                    "label": "Ticket Front",
                    "text": "Blue departure stamp dated on the suspension day, serial #17.",
                    "requires_action": True,
                    "required_action_tag": "inspect_shift_log",
                    "requires_check": False,
                    "time_cost_minutes": 2,
                    "supports_hypotheses": ["someone_cleared_boarding"],
                },
                "back": {
                    "facet_id": "back",
                    "label": "Ticket Back Impression",
                    "text": f"Under raking light, an indented mark reads {SECRET_BACK_PARAPHRASE} [{SECRET_BACK_CANARY}].",
                    "requires_action": True,
                    "required_action_tag": "inspect_ticket_back",
                    "prerequisite_facets": ["ticket_stub_17:front"],
                    "requires_check": True,
                    "required_skill": "spot_hidden",
                    "required_difficulty": "hard",
                    "required_verdict_rank": 2,
                    "supports_hypotheses": ["smuggled_crate_b7"],
                },
            },
        },
        "boatman_statement": {
            "item_id": "boatman_statement",
            "title": "Boatman's Statement",
            "source_location": "warehouse",
            "acquisition": "active",
            "visibility": "recipient_only",
            "facets": {
                "testimony": {
                    "facet_id": "testimony",
                    "label": "Testimony",
                    "text": "He saw someone holding Ticket #17 claim a wooden crate before shift change.",
                    "requires_action": True,
                    "required_action_tag": "question_boatman",
                    "prerequisite_facets": ["ticket_stub_17:front"],
                    "requires_check": False,
                    "blocked_after_minute": 18 * 60,  # 18:00 shift change
                    "supports_hypotheses": ["crate_claimed_with_ticket_17"],
                },
            },
        },
        "channel_log": {
            "item_id": "channel_log",
            "title": "Harbor Channel Log",
            "source_location": "duty_office",
            "acquisition": "active",
            "visibility": "recipient_only",
            "facets": {
                "manifest_entry": {
                    "facet_id": "manifest_entry",
                    "label": "Departure Entry",
                    "text": "Maintenance launch departed at 16:40 with one undeclared extra crate on board.",
                    "requires_action": True,
                    "required_action_tag": "check_channel_log",
                    "requires_check": False,
                    "time_cost_minutes": 8,
                    "supports_hypotheses": ["smuggled_crate_b7", "maintenance_launch_exemption"],
                },
            },
        },
    })


def suspended_ferry_world_clock_start() -> dict[str, int]:
    """Start at 17:50 (day 1, hour 17, minute 50 -> total 1070 minutes)."""
    return {"day": 1, "hour": 17, "minute": 50, "total_minutes": 17 * 60 + 50}
