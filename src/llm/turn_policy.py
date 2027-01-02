"""Server-side execution policy, work profiles and provider capabilities (R3a-2).

The three execution tiers are server-side strategies sharing one SceneProjection,
one ruleset authority and one permission/secret boundary. A tier only changes how
much work the server is allowed to schedule for a turn; it never skips required
source content, changes adjudication, or relaxes the NPC/secret boundary. No
tier silently upgrades another: a caller asking for one tier gets that tier.

The limits below are provisional initial values used for structure and tests;
they are intentionally marked provisional and are expected to be calibrated
with real turn data before becoming a permanent product contract.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from src.localization.messages import t as _message_t

logger = logging.getLogger("trpg")

EXECUTION_TIERS = ("economy", "standard", "enhanced")
DEFAULT_EXECUTION_TIER = "standard"
EXECUTION_TIER_ENV = "TRPG_TURN_EXECUTION_TIER"

WORK_TYPES = frozenset({
    "ordinary_narration",
    "source_reference",
    "rules_action",
    "multi_task_progress",
    "restricted_role_dialogue",
    "complex_high_risk",
})

# Provisional caps until calibrated against the same real-turn fixture set
# (T12). Ordered so proximity is preserved: economy <= standard <= enhanced.
_PROVISIONAL_TIER_LIMITS: dict[str, dict[str, Any]] = {
    "economy": {
        "max_model_calls": 2,
        "max_source_reads": 1,
        "max_tool_calls": 1,
        "max_repairs": 0,
        "max_input_tokens": 16000,
        "max_output_tokens": 4096,
        "max_latency_ms": 120000,
        "independent_planning": False,
        "quality_review": False,
        "bounded_source_exception": True,
    },
    "standard": {
        "max_model_calls": 3,
        "max_source_reads": 3,
        "max_tool_calls": 3,
        "max_repairs": 1,
        "max_input_tokens": 32000,
        "max_output_tokens": 6144,
        "max_latency_ms": 180000,
        "independent_planning": True,
        "quality_review": True,
        "bounded_source_exception": True,
    },
    "enhanced": {
        "max_model_calls": 5,
        "max_source_reads": 8,
        "max_tool_calls": 8,
        "max_repairs": 2,
        "max_input_tokens": 64000,
        "max_output_tokens": 8192,
        "max_latency_ms": 300000,
        "independent_planning": True,
        "quality_review": True,
        "bounded_source_exception": True,
    },
}

ON_DEMAND_READING_LIMITATION = "on_demand_source_reading_unavailable"


@dataclass(frozen=True)
class ProviderCapabilities:
    """Declared provider capabilities relevant to structured turn work."""

    provider_name: str = ""
    tool_calls: bool = False
    on_demand_source_reading: bool = False
    limitation_codes: tuple[str, ...] = (ON_DEMAND_READING_LIMITATION,)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider_name": self.provider_name,
            "tool_calls": self.tool_calls,
            "on_demand_source_reading": self.on_demand_source_reading,
            "limitation_codes": list(self.limitation_codes),
        }


@dataclass(frozen=True)
class TurnWorkProfile:
    """Resolved server-side work profile for one turn of one consumer."""

    tier: str
    work_type: str
    max_model_calls: int
    max_source_reads: int
    max_tool_calls: int
    max_repairs: int
    max_input_tokens: int
    max_output_tokens: int
    max_latency_ms: int
    independent_planning: bool
    quality_review: bool
    bounded_source_exception: bool
    upgrade_requires_consent: bool = True
    provisional: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "tier": self.tier,
            "work_type": self.work_type,
            "max_model_calls": self.max_model_calls,
            "max_source_reads": self.max_source_reads,
            "max_tool_calls": self.max_tool_calls,
            "max_repairs": self.max_repairs,
            "max_input_tokens": self.max_input_tokens,
            "max_output_tokens": self.max_output_tokens,
            "max_latency_ms": self.max_latency_ms,
            "independent_planning": self.independent_planning,
            "quality_review": self.quality_review,
            "bounded_source_exception": self.bounded_source_exception,
            "upgrade_requires_consent": self.upgrade_requires_consent,
            "provisional": self.provisional,
        }


def normalize_execution_tier(value: Any) -> str:
    tier = str(value or "").strip().lower()
    if tier not in EXECUTION_TIERS:
        raise ValueError(f"unknown execution tier: {value!r}")
    return tier


def resolve_execution_tier(requested: str | None = None) -> str:
    """Resolve the explicitly configured tier without ever upgrading it."""
    if requested is not None and str(requested).strip():
        return normalize_execution_tier(requested)
    configured = os.getenv(EXECUTION_TIER_ENV, "").strip()
    if configured:
        return normalize_execution_tier(configured)
    return DEFAULT_EXECUTION_TIER


def discover_provider_capabilities(
    client: Any = None,
    *,
    declared: Iterable[str] | None = None,
) -> ProviderCapabilities:
    """Resolve declared provider capabilities; absence is never guessed.

    R3b-2's read-tool loop is not implemented yet, so without an explicit
    ``tool_calls`` + ``on_demand_source_reading`` declaration a provider is
    reported as supporting automatic inline material only. The caller must not
    pretend a free-text protocol is a tool loop.
    """
    tokens: set[str] = {str(item).strip().lower() for item in (declared or ())}
    provider_name = ""
    providers = getattr(client, "providers", None)
    default_name = str(getattr(client, "default", "") or "")
    provider = providers.get(default_name) if isinstance(providers, dict) and default_name else None
    if provider is not None:
        provider_name = str(getattr(provider, "provider_name", "") or default_name)
    else:
        provider_name = default_name
    for source in (client, provider):
        if source is None:
            continue
        raw = getattr(source, "capabilities", None)
        if isinstance(raw, dict):
            tokens.update(str(key).strip().lower() for key, enabled in raw.items() if enabled)
        elif isinstance(raw, (list, tuple, set, frozenset)):
            tokens.update(str(item).strip().lower() for item in raw)
    tool_calls = "tool_calls" in tokens
    reading = tool_calls and "on_demand_source_reading" in tokens
    limitations: tuple[str, ...] = () if reading else (ON_DEMAND_READING_LIMITATION,)
    return ProviderCapabilities(
        provider_name=provider_name,
        tool_calls=tool_calls,
        on_demand_source_reading=reading,
        limitation_codes=limitations,
    )


def provider_capability_notice(
    capabilities: ProviderCapabilities, language: str | None = None,
) -> str:
    """Localized limitation notice for game setup when on-demand reading is absent."""
    if ON_DEMAND_READING_LIMITATION not in capabilities.limitation_codes:
        return ""
    return _message_t(
        "llm.turn_policy.limitation_on_demand_source_reading",
        language or "zh-CN",
    )


def classify_turn_work(
    *,
    projection: dict[str, Any] | None = None,
    has_rules_action: bool = False,
    has_authoritative_events: bool = False,
    restricted_role_dialogue: bool = False,
) -> str:
    """Classify the turn's work type mainly from structured state, not keywords."""
    if restricted_role_dialogue:
        return "restricted_role_dialogue"
    if has_rules_action or has_authoritative_events:
        return "rules_action"
    if not isinstance(projection, dict):
        return "ordinary_narration"
    active_ids = projection.get("active_node_ids")
    active_count = len(active_ids) if isinstance(active_ids, list) else 0
    candidates = projection.get("plot_candidate_node_ids")
    candidate_count = len(candidates) if isinstance(candidates, list) else 0
    if active_count > 1 or candidate_count > 1:
        return "multi_task_progress"
    applicability = projection.get("applicability")
    unresolved = (
        applicability.get("unresolved_conditions")
        if isinstance(applicability, dict)
        else []
    )
    if unresolved or projection.get("scene_status") == "unresolved" or projection.get("scene_anchor_conflict"):
        return "complex_high_risk"
    sources = projection.get("sources")
    references = sources.get("references") if isinstance(sources, dict) else []
    if references:
        return "source_reference"
    return "ordinary_narration"


def work_profile_for(
    tier: str,
    work_type: str,
    *,
    capabilities: ProviderCapabilities | None = None,
) -> TurnWorkProfile:
    normalized_tier = normalize_execution_tier(tier)
    if work_type not in WORK_TYPES:
        raise ValueError(f"unknown turn work type: {work_type!r}")
    limits = dict(_PROVISIONAL_TIER_LIMITS[normalized_tier])
    if capabilities is not None and not capabilities.tool_calls:
        limits["max_tool_calls"] = 0
        limits["max_source_reads"] = 0
    return TurnWorkProfile(tier=normalized_tier, work_type=work_type, **limits)


def execution_trace_payload(
    profile: TurnWorkProfile,
    capabilities: ProviderCapabilities | None,
    *,
    recipe: str,
    optional_omitted: Iterable[str] = (),
) -> dict[str, Any]:
    """Audit payload stored in the GM-only context trace."""
    omitted = [str(item) for item in optional_omitted]
    return {
        "recipe": recipe,
        "tier": profile.tier,
        "work_type": profile.work_type,
        "work_profile": profile.to_dict(),
        "provider_capabilities": capabilities.to_dict() if capabilities is not None else None,
        "optional_omitted": omitted,
        "silent_tier_upgrade": False,
    }


__all__ = [
    "DEFAULT_EXECUTION_TIER",
    "EXECUTION_TIERS",
    "EXECUTION_TIER_ENV",
    "ON_DEMAND_READING_LIMITATION",
    "ProviderCapabilities",
    "TurnWorkProfile",
    "WORK_TYPES",
    "classify_turn_work",
    "discover_provider_capabilities",
    "execution_trace_payload",
    "normalize_execution_tier",
    "provider_capability_notice",
    "resolve_execution_tier",
    "work_profile_for",
]
