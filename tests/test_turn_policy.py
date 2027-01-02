"""R3a-2 execution tiers, work profiles and provider capability discovery."""

from __future__ import annotations

import pytest

from src.llm.turn_policy import (
    DEFAULT_EXECUTION_TIER,
    EXECUTION_TIERS,
    ON_DEMAND_READING_LIMITATION,
    ProviderCapabilities,
    classify_turn_work,
    discover_provider_capabilities,
    execution_trace_payload,
    normalize_execution_tier,
    provider_capability_notice,
    resolve_execution_tier,
    work_profile_for,
)


def test_resolve_tier_defaults_to_standard_and_never_upgrades(monkeypatch) -> None:
    monkeypatch.delenv("TRPG_TURN_EXECUTION_TIER", raising=False)
    assert resolve_execution_tier() == DEFAULT_EXECUTION_TIER == "standard"
    assert resolve_execution_tier("economy") == "economy"
    monkeypatch.setenv("TRPG_TURN_EXECUTION_TIER", "enhanced")
    # An explicit request wins; the server never silently upgrades economy.
    assert resolve_execution_tier("economy") == "economy"
    assert resolve_execution_tier() == "enhanced"
    with pytest.raises(ValueError):
        resolve_execution_tier("turbo")
    monkeypatch.setenv("TRPG_TURN_EXECUTION_TIER", "invalid")
    with pytest.raises(ValueError):
        resolve_execution_tier()
    for tier in EXECUTION_TIERS:
        assert normalize_execution_tier(tier.upper()) == tier


def test_work_profiles_are_monotonic_and_marked_provisional() -> None:
    profiles = {
        tier: work_profile_for(tier, "ordinary_narration")
        for tier in EXECUTION_TIERS
    }
    assert profiles["economy"].max_model_calls <= profiles["standard"].max_model_calls <= profiles["enhanced"].max_model_calls
    assert profiles["economy"].max_source_reads <= profiles["standard"].max_source_reads <= profiles["enhanced"].max_source_reads
    assert profiles["economy"].max_repairs <= profiles["standard"].max_repairs <= profiles["enhanced"].max_repairs
    assert profiles["economy"].max_input_tokens < profiles["standard"].max_input_tokens < profiles["enhanced"].max_input_tokens
    for profile in profiles.values():
        assert profile.provisional is True
        assert profile.upgrade_requires_consent is True
    with pytest.raises(ValueError):
        work_profile_for("turbo", "ordinary_narration")
    with pytest.raises(ValueError):
        work_profile_for("standard", "keyword_magic")


def test_provider_without_tool_capability_gets_zero_reads_and_limitation_notice() -> None:
    capabilities = discover_provider_capabilities(None)
    assert capabilities.tool_calls is False
    assert capabilities.on_demand_source_reading is False
    assert ON_DEMAND_READING_LIMITATION in capabilities.limitation_codes
    profile = work_profile_for("enhanced", "source_reference", capabilities=capabilities)
    assert profile.max_tool_calls == 0
    assert profile.max_source_reads == 0
    notice = provider_capability_notice(capabilities, "en")
    assert notice and "on-demand source reading is unavailable" in notice
    assert provider_capability_notice(capabilities, "zh-CN")


def test_declared_provider_capability_requires_both_tokens() -> None:
    class _Provider:
        provider_name = "declared"

    class _Client:
        providers = {"main": _Provider()}
        default = "main"
        capabilities = ["tool_calls"]

    only_tools = discover_provider_capabilities(_Client())
    assert only_tools.tool_calls is True
    assert only_tools.on_demand_source_reading is False
    assert only_tools.limitation_codes == (ON_DEMAND_READING_LIMITATION,)

    full = discover_provider_capabilities(
        _Client(), declared=["tool_calls", "on_demand_source_reading"],
    )
    assert full.tool_calls is True
    assert full.on_demand_source_reading is True
    assert full.limitation_codes == ()
    assert provider_capability_notice(full, "en") == ""
    profile = work_profile_for("standard", "source_reference", capabilities=full)
    assert profile.max_tool_calls > 0 and profile.max_source_reads > 0


@pytest.mark.parametrize(
    ("projection", "flags", "expected"),
    [
        (None, {}, "ordinary_narration"),
        ({"active_node_ids": ["a"], "scene_status": "node_focused"}, {}, "ordinary_narration"),
        (
            {"active_node_ids": ["a"], "scene_status": "node_focused",
             "sources": {"references": [{"ref": "source_section:x"}]}},
            {}, "source_reference",
        ),
        ({"active_node_ids": ["a", "b"], "scene_status": "node_focused"}, {}, "multi_task_progress"),
        ({"active_node_ids": ["a"], "plot_candidate_node_ids": ["b", "c"]}, {}, "multi_task_progress"),
        (
            {"active_node_ids": ["a"], "scene_status": "free_scene",
             "applicability": {"unresolved_conditions": [{"ref": "source_block:x"}]}},
            {}, "complex_high_risk",
        ),
        ({"active_node_ids": ["a"], "scene_status": "unresolved"}, {}, "complex_high_risk"),
        ({"active_node_ids": ["a"], "scene_anchor_conflict": True}, {}, "complex_high_risk"),
        ({"active_node_ids": ["a"], "scene_status": "node_focused"},
         {"has_rules_action": True}, "rules_action"),
        ({"active_node_ids": ["a"], "scene_status": "node_focused"},
         {"has_authoritative_events": True}, "rules_action"),
        ({"active_node_ids": ["a"], "scene_status": "node_focused"},
         {"restricted_role_dialogue": True}, "restricted_role_dialogue"),
    ],
)
def test_work_type_classification_uses_structured_state(projection, flags, expected) -> None:
    assert classify_turn_work(projection=projection, **flags) == expected


def test_execution_trace_payload_records_tier_profile_and_no_silent_upgrade() -> None:
    capabilities = ProviderCapabilities(provider_name="p", tool_calls=True, on_demand_source_reading=False)
    profile = work_profile_for("economy", "source_reference", capabilities=capabilities)
    payload = execution_trace_payload(
        profile, capabilities, recipe="structured", optional_omitted=["history"],
    )
    assert payload["recipe"] == "structured"
    assert payload["tier"] == "economy"
    assert payload["work_type"] == "source_reference"
    assert payload["work_profile"]["tier"] == "economy"
    assert payload["provider_capabilities"]["tool_calls"] is True
    assert payload["optional_omitted"] == ["history"]
    assert payload["silent_tier_upgrade"] is False
