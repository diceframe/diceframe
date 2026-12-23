"""Ruleset contract version: declaration, binding, and fail-closed load checks."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.engine.game_instance import GameInstance
from src.engine.modules import ruleset_runtime
from src.plugin_host.host import PluginHost
from src.plugin_host.requirements import parse_ruleset_runtime_declaration
from src.ruleset_contract_version import (
    BASELINE_RULESET_CONTRACT_VERSION,
    RULESET_CONTRACT_VERSION,
)
from src.rulesets.contracts import RulesetCapabilities
from src.rulesets.plugin_runtime_source import PluginRulesetRuntimeSource
from src.rulesets.registry import (
    InvalidRulesetBindingError,
    RulesetRuntimeRegistry,
)
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.rulesets.runtime_probe import RuntimeProbeError
from src.webui.services import game_creation_phases


def test_declaration_contract_version_defaults_and_fails_closed():
    default = parse_ruleset_runtime_declaration({"ruleset_runtime": {"runtime_id": "x:y"}})
    assert default["contract_version"] == BASELINE_RULESET_CONTRACT_VERSION
    explicit = parse_ruleset_runtime_declaration({
        "ruleset_runtime": {"runtime_id": "x:y", "contract_version": RULESET_CONTRACT_VERSION},
    })
    assert explicit["contract_version"] == RULESET_CONTRACT_VERSION
    for invalid in (0, -1, True, "1", 1.5):
        with pytest.raises(ValueError):
            parse_ruleset_runtime_declaration({
                "ruleset_runtime": {"runtime_id": "x:y", "contract_version": invalid},
            })
    with pytest.raises(ValueError, match="newer than supported"):
        parse_ruleset_runtime_declaration({
            "ruleset_runtime": {
                "runtime_id": "x:y",
                "contract_version": RULESET_CONTRACT_VERSION + 1,
            },
        })


def _remote_transport(result: dict):
    def transport(request):
        return {"request_id": request["request_id"], "ok": True, "result": dict(result)}

    return transport


def test_remote_adapter_validates_and_reports_contract_version():
    binding = {
        "rule_id": "r1", "runtime_id": "external:rt", "runtime_version": 1,
        "content_version": "1", "state_schema_version": 1,
    }
    adapter = RemoteRulesetRuntimeAdapter("external:rt", 1, RulesetCapabilities(), _remote_transport(binding))
    assert adapter.contract_version == BASELINE_RULESET_CONTRACT_VERSION
    assert adapter.game_binding({}, "en")["contract_version"] == BASELINE_RULESET_CONTRACT_VERSION

    mismatch = RemoteRulesetRuntimeAdapter(
        "external:rt", 1, RulesetCapabilities(),
        _remote_transport({**binding, "contract_version": 2}),
    )
    with pytest.raises(RuntimeProbeError, match="contract_version"):
        mismatch.game_binding({}, "en")

    with pytest.raises(ValueError, match="contract version"):
        RemoteRulesetRuntimeAdapter(
            "external:rt", 1, RulesetCapabilities(), _remote_transport(binding),
            contract_version=RULESET_CONTRACT_VERSION + 1,
        )


def test_registry_rejects_runtime_declaring_newer_contract():
    class FutureRuntime:
        runtime_id = "external:future"
        runtime_version = 1
        contract_version = RULESET_CONTRACT_VERSION + 1
        capabilities = RulesetCapabilities()

    with pytest.raises(InvalidRulesetBindingError, match="contract version"):
        RulesetRuntimeRegistry([FutureRuntime()])

    class LegacyRuntime:
        runtime_id = "external:legacy"
        runtime_version = 1
        capabilities = RulesetCapabilities()

    registry = RulesetRuntimeRegistry([LegacyRuntime()])
    assert registry.get("external:legacy").runtime_id == "external:legacy"


def test_creation_binding_records_contract_version_and_accepts_legacy_shapes():
    transaction = Mock()
    instance = GameInstance(game_key=("web", "contract", "bot"))
    binding = {
        "rule_id": "r1", "runtime_id": "test:rt", "runtime_version": 1,
        "content_version": "v1", "state_schema_version": 1,
    }
    runtime = SimpleNamespace(
        runtime_id="test:rt",
        contract_version=BASELINE_RULESET_CONTRACT_VERSION,
        capabilities=RulesetCapabilities(versioned_state=True),
        game_binding=Mock(return_value=binding),
    )
    assert game_creation_phases.bind_ruleset_runtime(transaction, instance, runtime, object(), "en") is None
    stored = ruleset_runtime.binding(instance)
    assert stored["contract_version"] == BASELINE_RULESET_CONTRACT_VERSION
    # Legacy cards/bindings that predate the field still match (baseline).
    assert instance.ruleset_binding_matches(binding)
    before = dict(stored)
    assert instance.bind_ruleset_runtime(binding)
    assert ruleset_runtime.binding(instance) == before


def test_creation_binding_rejects_unsupported_or_mismatched_contract():
    binding = {
        "rule_id": "r1", "runtime_id": "test:rt", "runtime_version": 1,
        "content_version": "v1", "state_schema_version": 1,
    }
    future = SimpleNamespace(
        runtime_id="test:rt",
        contract_version=RULESET_CONTRACT_VERSION + 1,
        capabilities=RulesetCapabilities(versioned_state=True),
        game_binding=Mock(return_value=binding),
    )
    transaction, instance = Mock(), GameInstance(game_key=("web", "contract", "bot"))
    result = game_creation_phases.bind_ruleset_runtime(transaction, instance, future, object(), "en")
    assert result is not None and result["error_code"] == "RULESET_BINDING_FAILED"
    assert not ruleset_runtime.binding(instance)
    transaction.rollback.assert_called_once_with()

    lying = SimpleNamespace(
        runtime_id="test:rt",
        contract_version=BASELINE_RULESET_CONTRACT_VERSION,
        capabilities=RulesetCapabilities(versioned_state=True),
        game_binding=Mock(return_value={**binding, "contract_version": RULESET_CONTRACT_VERSION + 1}),
    )
    transaction, instance = Mock(), GameInstance(game_key=("web", "contract", "bot"))
    result = game_creation_phases.bind_ruleset_runtime(transaction, instance, lying, object(), "en")
    assert result is not None and result["error_code"] == "RULESET_BINDING_FAILED"
    assert not ruleset_runtime.binding(instance)


def test_binding_contract_compatibility_fails_closed():
    runtime = SimpleNamespace(contract_version=1)
    assert ruleset_runtime.binding_contract_compatible({}, runtime)
    assert ruleset_runtime.binding_contract_compatible({"id": "x"}, runtime)
    assert ruleset_runtime.binding_contract_compatible({"id": "x", "contract_version": 1}, runtime)
    assert not ruleset_runtime.binding_contract_compatible({"id": "x", "contract_version": 2}, runtime)
    assert not ruleset_runtime.binding_contract_compatible({"id": "x", "contract_version": True}, runtime)
    assert not ruleset_runtime.binding_contract_compatible("not-a-dict", runtime)
    future_runtime = SimpleNamespace(contract_version=RULESET_CONTRACT_VERSION + 1)
    assert not ruleset_runtime.binding_contract_compatible({"id": "x"}, future_runtime)


def test_load_rejects_save_bound_to_newer_contract():
    instance = GameInstance(game_key=("web", "contract", "bot"))
    assert instance.bind_ruleset_runtime({
        "runtime_id": "test:rt", "runtime_version": 1,
        "content_version": "v1", "state_schema_version": 1,
    })
    payload = instance.to_dict()
    slot = payload["modules"]["ruleset_runtime"]
    assert "contract_version" not in slot["binding"]
    # Legacy save without the field loads unchanged (baseline, not rewritten).
    restored = GameInstance.from_dict(payload)
    assert ruleset_runtime.binding(restored) == slot["binding"]

    slot["binding"]["contract_version"] = RULESET_CONTRACT_VERSION + 1
    with pytest.raises(ValueError, match="unsupported ruleset contract version"):
        GameInstance.from_dict(payload)
    slot["binding"]["contract_version"] = "1"
    with pytest.raises(ValueError, match="unsupported ruleset contract version"):
        GameInstance.from_dict(payload)
    slot["binding"]["contract_version"] = RULESET_CONTRACT_VERSION
    assert GameInstance.from_dict(payload) is not None

    # Unknown module slot schemas stay opaque (loading must not interpret them).
    slot["schema_version"] = 99
    slot["binding"]["contract_version"] = RULESET_CONTRACT_VERSION + 1
    assert GameInstance.from_dict(payload) is not None


@pytest.mark.asyncio
async def test_plugin_declaration_contract_version_reaches_adapter_and_binding(tmp_path):
    from tests.test_plugin_ruleset_runtimes import _write_runtime_package

    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    try:
        rejected = _write_runtime_package(
            tmp_path / "future", "future-pack",
            contract_version=RULESET_CONTRACT_VERSION + 1,
        )
        with pytest.raises(ValueError, match="newer than supported"):
            await host.install_from_zip(rejected.read_bytes())

        package = _write_runtime_package(tmp_path, "contract-pack")
        await host.install_from_zip(package.read_bytes())
        await host.start("contract-pack", require_enabled=False)
        runtime = registry.get("external:t3-sample", minimum_version=1)
        assert runtime.contract_version == BASELINE_RULESET_CONTRACT_VERSION

        transaction = Mock()
        instance = GameInstance(game_key=("web", "contract", "bot"))
        assert game_creation_phases.bind_ruleset_runtime(
            transaction, instance, runtime, {"rule_id": "t3sample", "runtime": {"id": "external:t3-sample"}}, "en",
        ) is None
        stored = ruleset_runtime.binding(instance)
        assert stored["id"] == "external:t3-sample"
        assert stored["contract_version"] == BASELINE_RULESET_CONTRACT_VERSION
        transaction.rollback.assert_not_called()
    finally:
        source.close()
