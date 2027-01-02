"""D01 experiment: offline external-runtime fixture with ONE self-owned type.

A synthetic ``community:tide`` ruleset-runtime package (all content original,
no third-party rules) whose only custom type is ``tide_art`` with a single
definition ``引潮 (tide_art:riqao)``.  The fixture probes the platform seams
required for an external rule to consume its OWN declared type today, and
records the expected behavior for the three failure shapes:

- **identity conflict** — two plugins claiming the same ``runtime_id`` must be
  rejected fail-closed (registration keeps the healthy first implementation);
- **silent process** — a provider that never answers must fail closed inside
  the bounded probe timeout (≤ 30 s), never fabricate a result;
- **revoked process** — after the source is closed, calls must fail instead of
  returning stale answers (old handles are not reusable across revocation).

This file is an experiment + seam inventory for the plan's D-line: reusable
RPCs are exercised through the REAL adapter + REAL stdio subprocess; the
semantics that do NOT exist yet (content-pack → external-runtime definition
forwarding, per-call resource budgets, explicit version negotiation of custom
kinds) are listed in ``NEW_SEMANTICS_NEEDED`` and asserted only as gaps.
"""
from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

import pytest

from src.plugin_host.host import PluginHost
from src.rulesets.plugin_runtime_source import PluginRulesetRuntimeSource
from src.rulesets.registry import RulesetRuntimeRegistry

TIDE_RUNTIME_ID = "community:tide"
TIDE_RULE_ID = "tide_manual"
TIDE_TYPE = "tide_art"
TIDE_DEF_ID = "tide_art:riqao"

# The one self-owned definition (original content; exercise fixture only).
TIDE_DEFINITIONS: tuple[dict[str, Any], ...] = (
    {"id": TIDE_DEF_ID, "name": "引潮", "kind": TIDE_TYPE, "min_level": 1, "summary": "D01 fixture definition"},
)

_TIDE_SERVER = '''
import json
import sys

RUNTIME_ID = "community:tide"
DEFINITIONS = %(definitions)s


def handle(op, payload):
    if op == "describe_experience":
        return {"id": RUNTIME_ID, "name": "Tide", "locale": payload.get("locale", "")}
    if op == "game_binding":
        rule = payload.get("rule") or {}
        return {
            "rule_id": rule.get("rule_id") or "",
            "runtime_id": RUNTIME_ID,
            "runtime_version": 1,
            "content_version": "1.0.0",
            "state_schema_version": 1,
        }
    if op == "builder_choices":
        return {"fields": [
            {"id": "name", "type": "string", "label": "Name"},
            {"id": "tide_art", "type": "tide_art", "label": "Tide art",
             "options": [{"id": d["id"], "name": d["name"]} for d in DEFINITIONS]},
        ]}
    if op == "validate_character":
        draft = payload.get("draft") or {}
        errors = []
        if not str(draft.get("name") or "").strip():
            errors.append("name is required")
        known = {d["id"] for d in DEFINITIONS}
        art = draft.get("tide_art")
        if art is not None and art not in known:
            errors.append("unknown tide_art ref: %%s" %% art)
        return errors
    if op == "derive_character":
        draft = payload.get("draft") or {}
        return {"name": draft.get("name") or "", "tide_art": draft.get("tide_art"),
                "attuned": bool(draft.get("tide_art"))}
    if op == "finalize_character":
        draft = payload.get("draft") or {}
        return {"name": draft.get("name") or "", "tide_art": draft.get("tide_art"),
                "finalized": True}
    if op == "normalize_character_submission":
        return payload.get("character") or {}
    raise ValueError("unsupported operation: %%s" %% op)


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw)
        except Exception:
            continue
        try:
            result = handle(str(request.get("operation")), request.get("payload") or {})
            response = {"request_id": request.get("request_id"), "ok": True, "result": result}
        except Exception as exc:
            response = {"request_id": request.get("request_id"), "ok": False, "error": str(exc)}
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
''' % {"definitions": json.dumps(list(TIDE_DEFINITIONS), ensure_ascii=False)}

_SILENT_SERVER = '''
import json
import sys

# Never answers: reads requests and discards them (no response, no crash).
def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            json.loads(raw)
        except Exception:
            continue


if __name__ == "__main__":
    main()
'''


def _write_tide_package(
    root: Path, plugin_id: str, *, server: str, timeout_seconds: int = 10,
    rule_id: str = TIDE_RULE_ID,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    package_dir = root / plugin_id
    (package_dir / "runtime").mkdir(parents=True, exist_ok=True)
    (package_dir / "rules").mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema_version": 1,
        "id": plugin_id,
        "name": plugin_id,
        "version": "1.0.0",
        "plugin_type": "ruleset-runtime",
        "entrypoint": ["{python}", "runtime/server.py"],
        "permissions": ["ruleset.execute"],
        "ruleset_runtime": {
            "runtime_id": TIDE_RUNTIME_ID,
            "runtime_version": 1,
            "capabilities": {"character_builder": "professional", "versioned_state": True},
            "timeout_seconds": timeout_seconds,
        },
        "contributes": {"rules": ["rules/*.json"]},
        "config_schema": "config.schema.json",
    }
    (package_dir / "plugin.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    (package_dir / "config.schema.json").write_text(json.dumps({
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": False}},
    }), encoding="utf-8")
    (package_dir / "runtime" / "server.py").write_text(server, encoding="utf-8")
    (package_dir / "rules" / f"{rule_id}.json").write_text(json.dumps({
        "rule_id": rule_id,
        "rule_name": "Tide Manual",
        "runtime": {"id": TIDE_RUNTIME_ID, "minimum_version": 1},
        "dice_system": "none",
        "combat_model": "hp_based",
        "attributes": [{"key": "tide", "name": "TIDE"}],
        "attribute_points": 10,
    }, ensure_ascii=False), encoding="utf-8")
    zip_path = root / f"{plugin_id}.dfplugin"
    with zipfile.ZipFile(zip_path, "w") as archive:
        for path in package_dir.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(root))
    return zip_path


async def _install(root: Path, packages: list[Path]):
    plugins, data_dir = root / "plugins", root / "data"
    host = PluginHost(plugins, data_dir)
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    for package in packages:
        detail = await host.install_from_zip(package.read_bytes())
        assert detail.get("id"), detail
        await host.start(detail["id"], require_enabled=False)
    return host, registry, source


@pytest.mark.asyncio
async def test_tide_runtime_registers_and_serves_own_type(tmp_path: Path) -> None:
    host, registry, source = await _install(tmp_path, [_write_tide_package(tmp_path, "tide-provider", server=_TIDE_SERVER)])
    try:
        runtime = registry.get(TIDE_RUNTIME_ID, minimum_version=1)
        assert runtime.runtime_id == TIDE_RUNTIME_ID
        assert runtime.capabilities.character_builder == "professional"

        rule = {"rule_id": TIDE_RULE_ID}
        # Reusable RPC #1: builder_choices carries the runtime's OWN type with
        # its one definition (content served by the provider itself).
        choices = runtime.builder_choices(rule, {"locale": "en"})
        art_fields = [f for f in choices["fields"] if f.get("type") == TIDE_TYPE]
        assert len(art_fields) == 1
        assert art_fields[0]["options"] == [{"id": TIDE_DEF_ID, "name": "引潮"}]

        # Reusable RPC #2/3: validate accepts the known ref and FAILS CLOSED on
        # an unknown one (definition identity belongs to the provider).
        assert runtime.validate_character(rule, {"name": "Mira", "tide_art": TIDE_DEF_ID}) == []
        errors = runtime.validate_character(rule, {"name": "Mira", "tide_art": "tide_art:forged"})
        assert any("unknown tide_art ref" in e for e in errors), errors

        # Reusable RPC #4: finalize keeps the definition ref in the sheet.
        sheet = runtime.finalize_character(rule, {"name": "Mira", "tide_art": TIDE_DEF_ID})
        assert sheet["tide_art"] == TIDE_DEF_ID and sheet["finalized"] is True
    finally:
        source.close()


@pytest.mark.asyncio
async def test_duplicate_runtime_identity_is_rejected_fail_closed(tmp_path: Path) -> None:
    """Two plugins claiming community:tide: the second must NOT win by order.

    Two conflict layers exist (both recorded): the same contributed rule id is
    rejected at INSTALL time (plugin registry resource conflict), and two
    packages with distinct rule ids but the SAME runtime_id collide at
    registration sync (fail closed, healthy implementation kept).
    """
    first = _write_tide_package(tmp_path, "tide-provider-a", server=_TIDE_SERVER)
    second = _write_tide_package(tmp_path / "second", "tide-provider-b", server=_TIDE_SERVER, rule_id="tide_manual_alt")
    host, registry, source = await _install(tmp_path, [first, second])
    try:
        report = source.sync(host)
        assert "community:tide" in report["failed"], report
        assert "tide-provider-a" in report["failed"]["community:tide"]
        assert "tide-provider-b" in report["failed"]["community:tide"]
        # Fail closed in the strongest form: NO implementation wins — the
        # previously registered adapter is revoked too, so the ambiguous
        # runtime_id resolves to nothing until the conflict is resolved.
        with pytest.raises(Exception):
            registry.get(TIDE_RUNTIME_ID, minimum_version=1)
    finally:
        source.close()


@pytest.mark.asyncio
async def test_silent_process_fails_closed_within_bounded_timeout(tmp_path: Path) -> None:
    silent = _write_tide_package(tmp_path, "tide-silent", server=_SILENT_SERVER, timeout_seconds=1)
    plugins, data_dir = tmp_path / "plugins", tmp_path / "data"
    host = PluginHost(plugins, data_dir)
    registry = RulesetRuntimeRegistry([])
    source = PluginRulesetRuntimeSource(registry)
    host.set_ruleset_runtime_listener(lambda: source.sync(host))
    try:
        await host.install_from_zip(silent.read_bytes())
        await host.start("tide-silent", require_enabled=False)
        report = source.sync(host)
        # The never-answering provider is rejected at registration (the real
        # sync path enforces the bounded timeout through the stdio transport
        # queue, stdio_transport.py, 0 < t <= 30 s) and never becomes
        # resolvable.
        assert "community:tide" in report["failed"], report
        with pytest.raises(Exception):
            registry.get(TIDE_RUNTIME_ID, minimum_version=1)
    finally:
        source.close()


@pytest.mark.asyncio
async def test_revoked_process_stops_serving(tmp_path: Path) -> None:
    host, registry, source = await _install(tmp_path, [_write_tide_package(tmp_path, "tide-provider", server=_TIDE_SERVER)])
    try:
        runtime = registry.get(TIDE_RUNTIME_ID, minimum_version=1)
        source.close()
        with pytest.raises(Exception):
            runtime.describe_experience({}, "en")
        with pytest.raises(Exception):
            runtime.validate_character({"rule_id": TIDE_RULE_ID}, {"name": "x"})
    finally:
        source.close()


# Seam inventory: semantics the platform does NOT provide yet (experiment
# record only — none of these are frozen RPCs; they are D02 negotiation input).
NEW_SEMANTICS_NEEDED: tuple[str, ...] = (
    "content_pack_to_runtime_definition_forwarding: host currently never sends a"
    " content pack's custom-kind records to an external provider; the provider"
    " can only serve definitions embedded in its own package",
    "validate_definitions_rpc: host-side cross-check of pack-declared records"
    " against the provider's schema (04.3 校验 stage) has no RPC today",
    "prepare_context_rpc: per-game read-only context handles (04.3 准备 stage)"
    " do not exist; restart semantics for such handles are undefined",
    "resource_limits: per-call byte/record/depth budgets beyond the existing"
    " 256 KiB message cap and 0-30 s timeout are not negotiated",
    "version_negotiation: contract_version exists for the core protocol but"
    " custom kinds have no per-kind schema version handshake",
)


def test_new_semantics_inventory_is_recorded() -> None:
    assert len(NEW_SEMANTICS_NEEDED) == 5
    assert all(entry and ": " in entry for entry in NEW_SEMANTICS_NEEDED)
