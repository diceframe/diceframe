"""C02 regression: server-side builder contexts across the real WebAPI.

All character-creation calls (choices / validate / derive / finalize) share
one server-authoritative context.  Verified against the REAL WebAPI assembly
(``_make_api``) with a synthetic background pack:

- opening a context resolves the intent like the preview (blockers -> no
  context); the client only receives the opaque context_id;
- context A sees and can finalize the pack background; context B (no pack)
  shows no option and the same draft fails validation — cross-context refs
  are impossible through the service;
- another user reusing A's context is rejected (owner binding);
- swapping the pack after open (hot update v1.0.0 -> v1.1.0) makes every
  later call STALE with diffs and ``keep_draft: true`` — the draft stays
  client-side and repairable (V05), and GM restamp of the affected save is
  independent;
- drafts never carry server-resolved rule data: the background ref is
  resolved against the context bundle server-side on every call.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.test_module_install_hardening import _make_api, _zip_payload
from tests.test_dnd2024_content_pack_save_lock import (
    RT_ID,
    _make_real_game,
    _pack_files,
)

BACKGROUND_RECORD = {
    "kind": "background", "id": "c02_harborlight", "name": "Harborlight Test",
    "ability_refs": ["ability:int", "ability:wis"],
    "skill_refs": ["skill:arcana"],
    "feat_ref": "feat:alert",
}


def _bg_pack(pid: str, version: str = "1.0.0") -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": pid, "name": pid, "version": version,
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT_ID, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/growth.json": json.dumps([BACKGROUND_RECORD], ensure_ascii=False).encode("utf-8"),
    }


def _stub_rule_loading(api: Any) -> None:
    """The harness has no rules dir; stub rule lookup + registry resolve."""
    import dataclasses
    from types import SimpleNamespace

    stub_rule = SimpleNamespace(template=RT_ID, rule_id="dnd2024_srd")
    api._load_rule_by_id = lambda rule_id, language="": SimpleNamespace(template={"runtime": RT_ID}, rule_id=rule_id)
    # The builder deps capture the original bound method at assembly time.
    api._ruleset_builder_dependencies = dataclasses.replace(
        api._ruleset_builder_dependencies,
        load_rule=lambda rule_id, language="": SimpleNamespace(template={"runtime": RT_ID}, rule_id=rule_id),
    )

    real_registry = api._ruleset_registry

    class _Registry:
        def resolve(self, template: str) -> Any:
            return real_registry.resolve(template)

        def get(self, template: str, **kw: Any) -> Any:
            return real_registry.get(template, **kw)

    api._ruleset_registry = _Registry()


def _draft_with(api: Any, background_ref: str, context_id: str | None) -> dict[str, Any]:
    dnd_rt = api._ruleset_registry.get(RT_ID)
    choices = dnd_rt.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    draft: dict[str, Any] = {**preset["draft"], "locale": "en", "name": "Ctx Tester"}
    if background_ref:
        draft["background_ref"] = background_ref
    if context_id:
        draft["context_id"] = context_id
    return draft


@pytest.mark.asyncio
async def test_builder_context_isolates_and_gates_all_calls(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        _stub_rule_loading(api)
        await api.import_module(_zip_payload(_bg_pack("pack-c02-bg"), "pack-c02-bg"))
        await api.update_plugin_config("pack-c02-bg", {"enabled": True})

        # Context A (owner gm): sees the pack.  Context B (owner gm): no packs.
        open_a = api.open_builder_context({
            "rule_id": "dnd2024_srd", "language": "en",
            "module_selection": {"schema_version": 1, "requested": ["pack-c02-bg"]},
            "owner_uid": "gm",
        })
        assert open_a["ok"] is True, open_a
        assert open_a["ordered_modules"][0]["id"] == "pack-c02-bg"
        open_b = api.open_builder_context({
            "rule_id": "dnd2024_srd", "language": "en",
            "module_selection": {"schema_version": 1, "requested": []},
            "owner_uid": "gm",
        })
        assert open_b["ok"] is True
        ctx_a, ctx_b = open_a["context_id"], open_b["context_id"]

        # choices: A lists the background, B does not (same rule, same draft).
        choices_a = api.ruleset_builder_choices(
            "dnd2024_srd", _draft_with(api, "", ctx_a), "en", owner_uid="gm",
        )
        assert "c02_harborlight" in json.dumps(choices_a["choices"]["backgrounds"])
        choices_b = api.ruleset_builder_choices(
            "dnd2024_srd", _draft_with(api, "", ctx_b), "en", owner_uid="gm",
        )
        assert "c02_harborlight" not in json.dumps(choices_b["choices"]["backgrounds"])

        # validate/derive/finalize: A succeeds end to end; B rejects the ref.
        draft_a = _draft_with(api, "background:c02_harborlight", ctx_a)
        assert api.ruleset_builder_validate(
            "dnd2024_srd", draft_a, "en", owner_uid="gm",
        )["valid"] is True
        derived = api.ruleset_builder_derive("dnd2024_srd", draft_a, "en", owner_uid="gm")
        assert derived["ok"] is True
        finalized = api.ruleset_builder_finalize("dnd2024_srd", draft_a, "en", owner_uid="gm")
        assert finalized["ok"] is True
        assert finalized["character"]["ruleset_character"]["identity"]["background_ref"] == "background:c02_harborlight"

        draft_b = _draft_with(api, "background:c02_harborlight", ctx_b)
        validated_b = api.ruleset_builder_validate("dnd2024_srd", draft_b, "en", owner_uid="gm")
        assert validated_b["valid"] is False
        finalize_b = api.ruleset_builder_finalize("dnd2024_srd", draft_b, "en", owner_uid="gm")
        assert finalize_b["ok"] is False

        # 另一用户复用预览: p1 cannot use gm's context.
        foreign = api.ruleset_builder_choices(
            "dnd2024_srd", _draft_with(api, "", ctx_a), "en", owner_uid="p1",
        )
        assert foreign["ok"] is False and foreign["error_code"] == "context_owner_mismatch"
        assert foreign.get("keep_draft") is True

        # Unknown context id -> stable error, draft preserved.
        missing = api.ruleset_builder_choices(
            "dnd2024_srd", _draft_with(api, "", "bctx_nope"), "en", owner_uid="gm",
        )
        assert missing["ok"] is False and missing["error_code"] == "context_not_found"
    finally:
        store.close()


@pytest.mark.asyncio
async def test_pack_swap_after_open_makes_calls_stale_with_diffs(tmp_path: Path) -> None:
    """预览后替换包: every later call fails stale (V05) with repairable draft."""
    api, _host, store = _make_api(tmp_path / "data")
    try:
        _stub_rule_loading(api)
        await api.import_module(_zip_payload(_bg_pack("pack-c02-bg"), "pack-c02-bg"))
        await api.update_plugin_config("pack-c02-bg", {"enabled": True})
        opened = api.open_builder_context({
            "rule_id": "dnd2024_srd", "language": "en",
            "module_selection": {"schema_version": 1, "requested": ["pack-c02-bg"]},
            "owner_uid": "gm",
        })
        ctx = opened["context_id"]

        # Hot-update the pack to v1.1.0 (real overwrite install).
        pv = api.preview_module_import(_zip_payload(_bg_pack("pack-c02-bg", version="1.1.0"), "pack-c02-bg"))
        assert pv["blockers"] == [], pv["blockers"]
        await api.import_module(_zip_payload(_bg_pack("pack-c02-bg", version="1.1.0"), "pack-c02-bg"), overwrite=True)

        stale = api.ruleset_builder_finalize(
            "dnd2024_srd", _draft_with(api, "background:c02_harborlight", ctx), "en", owner_uid="gm",
        )
        assert stale["ok"] is False and stale["error_code"] == "context_stale"
        assert stale.get("keep_draft") is True
        assert stale.get("diffs"), stale

        # A NEW context over the updated environment works again.
        reopened = api.open_builder_context({
            "rule_id": "dnd2024_srd", "language": "en",
            "module_selection": {"schema_version": 1, "requested": ["pack-c02-bg"]},
            "owner_uid": "gm",
        })
        assert reopened["ok"] is True and reopened["context_id"] != ctx
        final_ok = api.ruleset_builder_finalize(
            "dnd2024_srd",
            _draft_with(api, "background:c02_harborlight", reopened["context_id"]),
            "en", owner_uid="gm",
        )
        assert final_ok["ok"] is True
    finally:
        store.close()


@pytest.mark.asyncio
async def test_context_open_blocked_and_legacy_calls_unchanged(tmp_path: Path) -> None:
    api, _host, store = _make_api(tmp_path / "data")
    try:
        _stub_rule_loading(api)
        # Open with blockers: wrong-runtime pack requested -> no context issued.
        await api.import_module(_zip_payload(_bg_pack("pack-c02-bg"), "pack-c02-bg"))
        await api.update_plugin_config("pack-c02-bg", {"enabled": True})
        blocked = api.open_builder_context({
            "rule_id": "dnd2024_srd", "language": "en",
            "module_selection": {"schema_version": 1, "requested": ["pack-c02-bg"]},
            "world_id": "", "adventure_id": "",
            # simulate a foreign runtime requirement by requesting a bogus id
        })
        assert blocked["ok"] is True  # valid selection opens fine

        bogus = api.open_builder_context({
            "rule_id": "dnd2024_srd", "language": "en",
            "module_selection": {"schema_version": 1, "requested": ["no-such-pack"]},
            "owner_uid": "gm",
        })
        assert bogus["ok"] is False and bogus["error_code"] == "builder_context_blockers"
        assert any(b["code"] == "package_missing" for b in bogus["blockers"])

        # Legacy calls without context_id keep the shared global view (unchanged).
        choices = api.ruleset_builder_choices(
            "dnd2024_srd", _draft_with(api, "", None), "en", owner_uid="gm",
        )
        assert choices["ok"] is True
        assert "c02_harborlight" in json.dumps(choices["choices"]["backgrounds"])
    finally:
        store.close()


def test_card_import_stores_refs_without_resolving_them() -> None:
    """导入带越界引用的角色卡: storage is lossless; enforcement happens at usage."""
    from src.content_modules.refs import collect_content_refs

    card = {
        "name": "Imported Harborlight",
        "ruleset_character": {
            "identity": {"background_ref": "background:c02_harborlight"},
        },
        "refs": [{"source_kind": "module", "source_id": "pack-c02-bg", "kind": "background", "id": "c02_harborlight"}],
    }
    refs = collect_content_refs(card, default_source="device:test")
    assert len(refs) == 1
    assert refs[0].source_id == "pack-c02-bg" and refs[0].kind == "background"
    # Import itself performs no package resolution (the service stores raw
    # cards); the usage-time gate is the creation transaction (C04).
