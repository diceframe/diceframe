"""Occupational Contacts adjudication for Advanced CoC 7e (Stage B).

Rule-side responsibility:
- Determines check difficulty & social cost from occupation domains, Credit Rating,
  and request tier.
- Records contact outcomes bound to branch_epoch and CheckResolutionRef.
- Failed contact attempts NEVER fabricate favors or mutate world NPC relationships.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

from src.rulesets.coc7.creation import OCCUPATIONS

REQUEST_TIERS: dict[str, dict[str, Any]] = {
    "routine": {"base_difficulty": "regular", "min_credit_rating": 10, "cost_note": "none"},
    "sensitive": {"base_difficulty": "hard", "min_credit_rating": 30, "cost_note": "favor_owed"},
    "risky": {"base_difficulty": "hard", "min_credit_rating": 50, "cost_note": "significant_favor"},
    "illegal": {"base_difficulty": "extreme", "min_credit_rating": 60, "cost_note": "severe_liability"},
}

DIFFICULTY_LADDER: tuple[str, ...] = ("regular", "hard", "extreme")


def _shift_difficulty(base: str, delta: int) -> str:
    idx = DIFFICULTY_LADDER.index(base) if base in DIFFICULTY_LADDER else 0
    return DIFFICULTY_LADDER[max(0, min(len(DIFFICULTY_LADDER) - 1, idx + delta))]


def adjudicate_contact_request(
    *,
    occupation_id: str,
    credit_rating: int,
    domain: str,
    tier: str = "routine",
    preferred_skill: str = "persuade",
) -> dict[str, Any]:
    """Compute required difficulty and social cost for an occupational contact request."""
    clean_tier = str(tier or "routine").strip().casefold()
    if clean_tier not in REQUEST_TIERS:
        raise ValueError(f"unsupported contact request tier: {tier!r}")
    spec = REQUEST_TIERS[clean_tier]
    occ = OCCUPATIONS.get(str(occupation_id or "").strip().casefold())
    clean_domain = str(domain or "").strip().casefold()
    in_domain = bool(occ and clean_domain in set(occ.get("contact_domains") or ()))

    delta = 0
    if not in_domain:
        delta += 1
    if int(credit_rating) >= int(spec["min_credit_rating"]) + 20 and in_domain:
        delta -= 1
    elif int(credit_rating) < int(spec["min_credit_rating"]):
        delta += 1

    difficulty = _shift_difficulty(str(spec["base_difficulty"]), delta)
    skill = str(preferred_skill or "persuade").strip().casefold()
    if skill not in {"charm", "fast_talk", "intimidate", "persuade", "credit_rating"}:
        skill = "persuade"

    return {
        "occupation_id": str(occupation_id or "").strip().casefold(),
        "domain": clean_domain,
        "in_occupation_domain": in_domain,
        "tier": clean_tier,
        "recommended_skill": skill,
        "required_difficulty": difficulty,
        "cost_note": spec["cost_note"],
        "credit_rating": int(credit_rating),
    }


def record_contact_outcome(
    coc_state: dict[str, Any],
    *,
    actor_uid: str,
    adjudication: Mapping[str, Any],
    check_succeeded: bool,
    branch_epoch: int,
    resolution_id: str = "",
    contact_name: str = "",
) -> dict[str, Any]:
    """Persist an auditable contact request outcome; failure NEVER grants a favor."""
    contacts = coc_state.setdefault("contacts", [])
    if not isinstance(contacts, list):
        contacts = []
        coc_state["contacts"] = contacts

    entry = {
        "contact_request_id": f"cnt_{uuid.uuid4().hex[:12]}",
        "actor_uid": str(actor_uid),
        "contact_name": str(contact_name or "").strip(),
        "domain": str(adjudication.get("domain") or ""),
        "tier": str(adjudication.get("tier") or "routine"),
        "required_difficulty": str(adjudication.get("required_difficulty") or "regular"),
        "in_occupation_domain": bool(adjudication.get("in_occupation_domain")),
        "check_succeeded": bool(check_succeeded),
        "favor_granted": bool(check_succeeded),
        "cost_note": str(adjudication.get("cost_note") or "none") if check_succeeded else "none",
        "branch_epoch": int(branch_epoch),
        "resolution_id": str(resolution_id or ""),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    contacts.append(entry)
    return deepcopy(entry)
