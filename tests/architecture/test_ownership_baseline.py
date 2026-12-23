"""Debt baselines for the test-suite ownership boundary.

Both sets must only shrink: the scanners in tests/architecture/test_test_boundaries.py
reject new entries and stale entries left behind after a migration.
"""

# Core-owned test files that still import src.rulesets.dnd2024 directly.
#
# The character-workbench protocol tests own the generic contract in
# src/rulesets/contracts.py and only bind the dnd2024 runtime as their fixture;
# the rest are integration tests that reach into dnd2024 internals today.
# Entries move out when the conformance suite supplies a reference runtime or
# when the owning test stops importing the concrete runtime.  Do not add.
CORE_DND2024_IMPORT_ALLOWLIST: frozenset[str] = frozenset({
    "tests/rulesets/test_character_workbench_advancement_editing.py",
    "tests/rulesets/test_character_workbench_content_readers.py",
    "tests/rulesets/test_character_workbench_contracts.py",
    "tests/rulesets/test_character_workbench_protocol.py",
    "tests/rulesets/test_character_workbench_types.py",
    "tests/rulesets/test_event_batch_replay_contract.py",
    "tests/rulesets/test_read_purity_projections.py",
    "tests/test_adventure_bundles.py",
    "tests/test_adventure_outcomes.py",
    "tests/test_adventure_runtime_validation.py",
    "tests/test_adventure_v2_runtime.py",
    "tests/test_ai_combat_choices.py",
    "tests/test_ai_exploration_casting.py",
    "tests/test_ai_player_combat.py",
    "tests/test_ai_player_takeover.py",
    "tests/test_encounter_map.py",
    "tests/test_encounter_map_route.py",
    "tests/test_encounter_readiness_ai.py",
    "tests/test_game_instance_reset_characterization.py",
    "tests/test_game_queries.py",
    "tests/test_golden_e2e_54pr.py",
    "tests/test_legacy_combat_module.py",
    "tests/test_narrative_notes_transaction_preflight.py",
    "tests/test_ruleset_binding_fail_closed.py",
    "tests/test_ruleset_creation_binding.py",
    "tests/test_ruleset_runtime_module.py",
    "tests/test_ruleset_runtime_transaction_preflight.py",
    "tests/test_ruleset_workbench_routes.py",
    "tests/test_spell_fill_batch_tools.py",
    "tests/test_universal_adventures.py",
    "tests/test_v3_export_builder_and_planner_upgrades.py",
    "tests/test_webui_domain_assembly.py",
})

# Test files under tests/rulesets/ that fall through to core ownership.
#
# tests/rulesets/ is the ruleset-suite directory: a new file placed there must
# either be claimed by a ruleset owner in tests/ownership.toml or be added here
# as a generic contract test.  Existing entries are allowed to stay; removing
# one means the file was claimed or moved.
GENERIC_TESTS_IN_RULESETS: frozenset[str] = frozenset({
    "tests/rulesets/test_adventure_runtime_intent_preflight.py",
    "tests/rulesets/test_bundle_loader.py",
    "tests/rulesets/test_character_workbench_advancement_editing.py",
    "tests/rulesets/test_character_workbench_content_readers.py",
    "tests/rulesets/test_character_workbench_contracts.py",
    "tests/rulesets/test_character_workbench_protocol.py",
    "tests/rulesets/test_character_workbench_types.py",
    "tests/rulesets/test_event_batch_replay_contract.py",
    "tests/rulesets/test_event_batches.py",
    "tests/rulesets/test_intent_judgment_gate.py",
    "tests/rulesets/test_read_purity_projections.py",
    "tests/rulesets/test_ruleset_automation.py",
    "tests/rulesets/test_runtime_registry.py",
    "tests/rulesets/test_seat_activity_intents.py",
})
