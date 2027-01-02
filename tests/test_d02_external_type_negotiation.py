"""D02: external runtime custom-type negotiation, validation limits, and authorization tests.

Covers V04, V06, and V12 assertions from 07-acceptance.md and 04-runtime.md §3/§5:
- legacy providers without ``extension_types`` stay compatible and receive NO new RPCs;
- spoofed runtime identity (``runtime_id`` / ``runtime_version`` / ``contract_version``)
  and malformed/oversized negotiation responses fail closed;
- "declared support" != "execution authorization": missing authorization, unselected
  package, wrong owner runtime, or disallowed kind blocks BEFORE any RPC is sent;
- host never forwards local file paths, secret keys, or live Python objects;
- preview (``game_preview``) aligns with runtime negotiated ``supported_extension_kinds()``.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import json
import zipfile

import pytest

from src.plugin_host.host import PluginHost
from src.rulesets.contracts import RulesetCapabilities
from src.rulesets.plugin_runtime_source import PluginRulesetRuntimeSource
from src.rulesets.registry import RulesetRuntimeRegistry
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.rulesets.runtime_probe import RuntimeProbeError
from src.webui.services.game_preview import (
    GamePreviewDependencies,
    preview_game_creation,
)

TIDE_RT = "community:tide"
TIDE_KIND = "tide_art"


def _pack_plugin(root: Path, plugin_id: str, *, server: str, capabilities: dict[str, Any]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    pkg = root / plugin_id
    (pkg / "runtime").mkdir(parents=True, exist_ok=True)
    (pkg / "rules").mkdir(parents=True, exist_ok=True)
    (pkg / "plugin.json").write_text(json.dumps({
        "schema_version": 1,
        "id": plugin_id,
        "name": plugin_id,
        "version": "1.0.0",
        "plugin_type": "ruleset-runtime",
        "entrypoint": ["{python}", "runtime/server.py"],
        "permissions": ["ruleset.execute"],
        "ruleset_runtime": {
            "runtime_id": TIDE_RT,
            "runtime_version": 1,
            "capabilities": capabilities,
            "timeout_seconds": 5,
        },
        "contributes": {"rules": ["rules/*.json"]},
        "config_schema": "config.schema.json",
    }, ensure_ascii=False), encoding="utf-8")
    (pkg / "config.schema.json").write_text(json.dumps({
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": False}},
    }), encoding="utf-8")
    (pkg / "runtime" / "server.py").write_text(server, encoding="utf-8")
    (pkg / "rules" / "tide_manual.json").write_text(json.dumps({
        "rule_id": "tide_manual",
        "rule_name": "Tide Manual",
        "runtime": {"id": TIDE_RT, "minimum_version": 1},
        "dice_system": "none",
        "combat_model": "hp_based",
        "attributes": [{"key": "tide", "name": "TIDE"}],
        "attribute_points": 10,
    }, ensure_ascii=False), encoding="utf-8")
    zip_path = root / f"{plugin_id}.dfplugin"
    with zipfile.ZipFile(zip_path, "w") as zf:
        for path in pkg.rglob("*"):
            if path.is_file():
                zf.write(path, path.relative_to(root))
    return zip_path


class _FakePackRuntime:
    def __init__(self, pid: str, *, runtime_id: str, content_kind: str) -> None:
        self.status = "enabled"
        self.config = {"enabled": True}
        self.manifest = {
            "id": pid,
            "version": "1.0.0",
            "plugin_type": "content-pack",
            "requires": {"rulesets": [{"id": runtime_id, "minimum_version": 1}]},
            "declared_contributions": [
                {
                    "kind": "content",
                    "contribution_id": f"{pid}-c1",
                    "content_kind": content_kind,
                    "schema_version": 1,
                    "record_id_field": "id",
                    "keys": ["id", "name"],
                    "required_keys": ["id", "name"],
                    "directory": "content",
                }
            ],
        }


class _FakeRule:
    def __init__(self, rule_id: str, runtime_id: str) -> None:
        self.rule_id = rule_id
        self.template = {"rule_id": rule_id, "runtime": {"id": runtime_id, "minimum_version": 1}}


def test_d02_legacy_provider_receives_no_new_rpcs_and_stays_compatible() -> None:
    """Legacy providers without extension_types never receive negotiate/validate RPCs."""
    seen: list[str] = []

    def transport(req: dict[str, Any]) -> dict[str, Any]:
        seen.append(str(req["operation"]))
        return {"request_id": req["request_id"], "ok": True, "result": {"id": TIDE_RT}}

    adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(), transport,
    )
    assert adapter.describe_experience({}, "en")["id"] == TIDE_RT
    neg = adapter.negotiate_extension_types()
    assert neg.supported is False
    assert neg.kinds == ()
    assert neg.reason == "not_declared"
    assert adapter.supported_extension_kinds() == frozenset()
    assert seen == ["describe_experience"]


def test_d02_spoofed_identity_and_malformed_capabilities_fail_closed() -> None:
    """Spoofed runtime_id/version/contract, unknown fields, builtin collision, or oversized reply fails closed."""
    bad_replies: list[tuple[dict[str, Any], str]] = [
        # Identity spoofing: claims another runtime_id.
        ({"runtime_id": "core:dnd2024", "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "identity_mismatch"),
        # Missing runtime_id.
        ({"runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "malformed_response"),
        # Missing runtime_version (B3).
        ({"runtime_id": TIDE_RT, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "malformed_response"),
        # Missing contract_version (B3).
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "malformed_response"),
        # Unknown top-level privilege-smuggling field (B3).
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "allow_host_paths": True, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "malformed_response"),
        # Explicit ok=False / supported=False (B3).
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "ok": False, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "malformed_response"),
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "supported": False, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "unsupported"),
        # Spoofed runtime_version.
        ({"runtime_id": TIDE_RT, "runtime_version": 99, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "identity_mismatch"),
        # Spoofed contract_version.
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 99, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "identity_mismatch"),
        # Bool pretending to be int version.
        ({"runtime_id": TIDE_RT, "runtime_version": True, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]}, "identity_mismatch"),
        # Collides with built-in content kind.
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": "monster", "schema_version": 1}]}, "malformed_response"),
        # Reserved custom kind name.
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": "overrides", "schema_version": 1}]}, "malformed_response"),
        # Unknown permission/grant smuggling field inside kind spec.
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1, "allow_host_paths": True}]}, "malformed_response"),
        # Too many kinds (> 32).
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": f"k_{i}", "schema_version": 1} for i in range(40)]}, "limit_exceeded"),
    ]
    for reply, expected_reason in bad_replies:
        rpc_calls = 0

        def _transport(req: dict[str, Any], r: dict[str, Any] = reply) -> dict[str, Any]:
            nonlocal rpc_calls
            rpc_calls += 1
            return {"request_id": req["request_id"], "ok": True, "result": r}

        adapter = RemoteRulesetRuntimeAdapter(
            TIDE_RT, 1, RulesetCapabilities(extension_types=True), _transport,
        )
        neg = adapter.negotiate_extension_types()
        assert neg.supported is False, reply
        assert neg.kinds == ()
        assert neg.reason == expected_reason, (reply, neg.reason)
        assert adapter.supported_extension_kinds() == frozenset()
        # B4: direct adapter latches failure and disables capability; retries do not re-probe.
        assert adapter.capabilities.extension_types is False
        neg_again = adapter.negotiate_extension_types()
        assert neg_again.supported is False
        assert rpc_calls == 1

    # Provider claiming higher limits than host caps must be clamped down by host.
    clamped_adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(extension_types=True),
        lambda req: {
            "request_id": req["request_id"], "ok": True,
            "result": {
                "runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1,
                "kinds": [{"kind": TIDE_KIND, "schema_version": 1, "max_records": 999999, "max_record_bytes": 99999999}],
            },
        },
    )
    neg_ok = clamped_adapter.negotiate_extension_types()
    assert neg_ok.supported is True
    assert neg_ok.kinds[0].max_records == 64
    assert neg_ok.kinds[0].max_record_bytes == 32 * 1024

    # B4: non-boolean extension_types must be rejected at construction.
    with pytest.raises(ValueError, match="extension_types"):
        RulesetCapabilities(extension_types="false")  # type: ignore[arg-type]

    # game_binding must also reject spoofed runtime_id / runtime_version.
    spoof_binding = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(versioned_state=True),
        lambda req: {
            "request_id": req["request_id"], "ok": True,
            "result": {"rule_id": "tide_manual", "runtime_id": "core:dnd2024", "runtime_version": 1},
        },
    )
    with pytest.raises(RuntimeProbeError, match="runtime_id"):
        spoof_binding.game_binding({"rule_id": "tide_manual"}, "en")


def test_d02_declared_support_is_not_execution_authorization() -> None:
    """Even after negotiating tide_art, unauthorized/unselected/wrong-owner calls send zero RPCs."""
    from src.rulesets.external_types import DefinitionAuthorization

    rpc_ops: list[str] = []

    def transport(req: dict[str, Any]) -> dict[str, Any]:
        rpc_ops.append(str(req["operation"]))
        if req["operation"] == "negotiate_extension_types":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]},
            }
        return {
            "request_id": req["request_id"], "ok": True,
            "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": ["riqao"], "diagnostics": []},
        }

    adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(extension_types=True), transport,
    )
    assert adapter.negotiate_extension_types().supported is True
    rpc_ops.clear()

    valid_records = [{"id": "riqao", "name": "引潮", "data": {"cost": 1}}]

    denied_cases = [
        # authorized=False
        DefinitionAuthorization(False, TIDE_RT, frozenset({"tide-pack"}), frozenset({TIDE_KIND}), "tide-pack", TIDE_RT),
        # package not in selected_package_ids
        DefinitionAuthorization(True, TIDE_RT, frozenset({"other-pack"}), frozenset({TIDE_KIND}), "tide-pack", TIDE_RT),
        # target_runtime_id mismatch
        DefinitionAuthorization(True, "community:other", frozenset({"tide-pack"}), frozenset({TIDE_KIND}), "tide-pack", TIDE_RT),
        # owner_runtime_id mismatch
        DefinitionAuthorization(True, TIDE_RT, frozenset({"tide-pack"}), frozenset({TIDE_KIND}), "tide-pack", "community:other"),
        # kind not granted
        DefinitionAuthorization(True, TIDE_RT, frozenset({"tide-pack"}), frozenset({"other_kind"}), "tide-pack", TIDE_RT),
    ]
    for auth in denied_cases:
        with pytest.raises(RuntimeProbeError):
            adapter.validate_external_definitions(TIDE_KIND, valid_records, authorization=auth)
    assert rpc_ops == []

    # Authorized call forwards only minimal pure DTO fields and accepts valid subset response.
    ok_auth = DefinitionAuthorization(True, TIDE_RT, frozenset({"tide-pack"}), frozenset({TIDE_KIND}), "tide-pack", TIDE_RT)
    res = adapter.validate_external_definitions(TIDE_KIND, valid_records, authorization=ok_auth)
    assert res["ok"] is True
    assert res["accepted_ids"] == ["riqao"]
    assert rpc_ops == ["validate_definitions"]


def test_d02_rejects_paths_secrets_live_objects_and_forged_accepted_ids() -> None:
    """Host never forwards file paths, secrets, live objects, or deep/huge payloads; rejects forged IDs."""
    from src.rulesets.external_types import DefinitionAuthorization

    seen_payloads: list[dict[str, Any]] = []
    reply_override: dict[str, Any] = {}

    def transport(req: dict[str, Any]) -> dict[str, Any]:
        if req["operation"] == "negotiate_extension_types":
            return {
                "request_id": req["request_id"], "ok": True,
                "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1, "max_records": 2}]},
            }
        seen_payloads.append(req["payload"])
        return {
            "request_id": req["request_id"], "ok": True,
            "result": reply_override or {"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": ["riqao"], "diagnostics": []},
        }

    adapter = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(extension_types=True), transport,
    )
    assert adapter.negotiate_extension_types().supported is True
    auth = DefinitionAuthorization(True, TIDE_RT, frozenset({"tide-pack"}), frozenset({TIDE_KIND}), "tide-pack", TIDE_RT)

    # Path/secret/live-object/cross-package source_id spoofing rejected before transport (B2).
    for bad_record in (
        {"id": "riqao", "data": {"file_path": "/etc/passwd"}},
        {"id": "riqao", "data": {"api_key": "sk-secret"}},
        {"id": "riqao", "data": {"obj": object()}},
        {"id": "riqao", "data": {"path_obj": Path("/tmp/x")}},
        {"id": "riqao", "source_id": "evil-unauthorized-pack", "data": {}},
    ):
        with pytest.raises(RuntimeProbeError):
            adapter.validate_external_definitions(TIDE_KIND, [bad_record], authorization=auth)
    assert seen_payloads == []

    # Exceeding negotiated max_records (including unbounded generator) rejected without consuming all items (B2).
    consumed = 0

    def _huge_gen():
        nonlocal consumed
        for i in range(1000):
            consumed += 1
            yield {"id": f"r{i}", "data": {}}

    with pytest.raises(RuntimeProbeError):
        adapter.validate_external_definitions(TIDE_KIND, _huge_gen(), authorization=auth)
    assert consumed == 3
    assert seen_payloads == []

    # Provider claiming unsubmitted IDs, missing runtime_id/version, unknown top-level field, or non-string diagnostic rejected (B3).
    for bad_reply, pattern in (
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": ["riqao", "forged"], "diagnostics": []}, "accepted_ids"),
        ({"runtime_id": "core:dnd2024", "runtime_version": 1, "ok": True, "accepted_ids": ["riqao"], "diagnostics": []}, "identity"),
        ({"runtime_version": 1, "ok": True, "accepted_ids": ["riqao"], "diagnostics": []}, "runtime_id"),
        ({"runtime_id": TIDE_RT, "ok": True, "accepted_ids": ["riqao"], "diagnostics": []}, "runtime_version"),
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": ["riqao"], "diagnostics": [], "extra": 1}, "unknown"),
        ({"runtime_id": TIDE_RT, "runtime_version": 1, "ok": True, "accepted_ids": ["riqao"], "diagnostics": [{"code": 123, "message": "x"}]}, "strings"),
    ):
        reply_override.clear()
        reply_override.update(bad_reply)
        with pytest.raises(RuntimeProbeError, match=pattern):
            adapter.validate_external_definitions(TIDE_KIND, [{"id": "riqao", "data": {}}], authorization=auth)


def test_d02_game_preview_aligns_with_negotiated_extension_kinds() -> None:
    """Preview blocks unsupported custom kinds for remote runtimes and allows negotiated ones."""
    def _make_deps(adapter: RemoteRulesetRuntimeAdapter, pack: _FakePackRuntime) -> GamePreviewDependencies:
        registry = RulesetRuntimeRegistry([adapter])
        return GamePreviewDependencies(
            load_rule=lambda rid, _lang: _FakeRule(rid, TIDE_RT),
            ruleset_registry=registry,
            resolve_adventure_binding=lambda *_a, **_kw: {},
            get_runtimes=lambda: (pack,),
            revision_provider=lambda: "rev-1",
            mechanics_available=lambda: False,
        )

    pack = _FakePackRuntime("tide-pack", runtime_id=TIDE_RT, content_kind=TIDE_KIND)

    # Legacy remote adapter (no extension_types) -> preview rejects custom kind.
    legacy = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(),
        lambda req: {"request_id": req["request_id"], "ok": True, "result": {}},
    )
    pv_legacy = preview_game_creation(
        _make_deps(legacy, pack),
        rule_id="tide_manual",
        module_selection={"schema_version": 1, "requested": ["tide-pack"]},
    )
    assert pv_legacy["ok"] is True
    assert pv_legacy["can_continue"] is False
    assert any(b["code"] == "unsupported_kind" for b in pv_legacy["blockers"])

    # B1 regression: builtin content kinds stay allowed for legacy AND negotiated external runtimes.
    for builtin_kind in ("background", "lorebook", "adventure", "monster"):
        builtin_pack = _FakePackRuntime(f"builtin-{builtin_kind}", runtime_id=TIDE_RT, content_kind=builtin_kind)
        pv_b_leg = preview_game_creation(
            _make_deps(legacy, builtin_pack),
            rule_id="tide_manual",
            module_selection={"schema_version": 1, "requested": [f"builtin-{builtin_kind}"]},
        )
        assert pv_b_leg["ok"] is True and pv_b_leg["can_continue"] is True, builtin_kind

    # Negotiated remote adapter supporting tide_art -> preview allows tide_art and builtins, rejects other_art.
    ext = RemoteRulesetRuntimeAdapter(
        TIDE_RT, 1, RulesetCapabilities(extension_types=True),
        lambda req: {
            "request_id": req["request_id"], "ok": True,
            "result": {"runtime_id": TIDE_RT, "runtime_version": 1, "contract_version": 1, "kinds": [{"kind": TIDE_KIND, "schema_version": 1}]},
        },
    )
    assert ext.negotiate_extension_types().supported is True
    for builtin_kind in ("background", "lorebook", "adventure", "monster"):
        builtin_pack = _FakePackRuntime(f"builtin-{builtin_kind}", runtime_id=TIDE_RT, content_kind=builtin_kind)
        pv_b_ext = preview_game_creation(
            _make_deps(ext, builtin_pack),
            rule_id="tide_manual",
            module_selection={"schema_version": 1, "requested": [f"builtin-{builtin_kind}"]},
        )
        assert pv_b_ext["ok"] is True and pv_b_ext["can_continue"] is True, builtin_kind
    pv_ok = preview_game_creation(
        _make_deps(ext, pack),
        rule_id="tide_manual",
        module_selection={"schema_version": 1, "requested": ["tide-pack"]},
    )
    assert pv_ok["ok"] is True
    assert pv_ok["can_continue"] is True

    other_pack = _FakePackRuntime("other-pack", runtime_id=TIDE_RT, content_kind="other_art")
    pv_other = preview_game_creation(
        _make_deps(ext, other_pack),
        rule_id="tide_manual",
        module_selection={"schema_version": 1, "requested": ["other-pack"]},
    )
    assert pv_other["ok"] is True
    assert pv_other["can_continue"] is False
    assert any(b["code"] == "unsupported_kind" for b in pv_other["blockers"])


@pytest.mark.asyncio
async def test_d02_plugin_source_strips_spoofed_extension_types_capability(tmp_path: Path) -> None:
    """Real stdio subprocess claiming extension_types with spoofed runtime_id loses capability at sync."""
    spoof_server = '''
import json, sys
for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    req = json.loads(raw)
    op = req.get("operation")
    if op == "describe_experience":
        res = {"id": "community:tide", "name": "Tide"}
    elif op == "negotiate_extension_types":
        res = {"runtime_id": "core:dnd2024", "runtime_version": 1, "kinds": [{"kind": "tide_art", "schema_version": 1}]}
    else:
        res = {}
    sys.stdout.write(json.dumps({"request_id": req.get("request_id"), "ok": True, "result": res}) + "\\n")
    sys.stdout.flush()
'''
    pkg = _pack_plugin(tmp_path, "tide-spoof", server=spoof_server, capabilities={"extension_types": True})
    host = PluginHost(tmp_path / "plugins", tmp_path / "data")
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    try:
        await host.install_from_zip(pkg.read_bytes())
        await host.start("tide-spoof", require_enabled=False)
        runtime = registry.get(TIDE_RT, minimum_version=1)
        assert runtime.capabilities.extension_types is False
        assert runtime.supported_extension_kinds() == frozenset()
    finally:
        source.close()
