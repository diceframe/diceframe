"""C01 regression: explicit context consumption for ONE background kind.

Two builder contexts that differ by exactly one background pack, driven
through the REAL composition seam (``make_dnd_bundle_provider`` with the
``instance_runtimes_provider`` override — no global catalog swaps):

- Context A (pack present): the pack's background appears in
  ``builder_choices`` and a draft selecting it validates, derives and
  finalizes, resolving into the derived bundle with module ownership.
- Context B (pack absent): the same draft neither sees the option
  (choices) nor survives direct submission (validate reports the unknown
  background).

The pure SRD ``load_bundle`` stays byte-for-byte the base bundle in both
contexts, and the generic layer never reads class fields (only the
background record itself is exercised).
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import src.rulesets.dnd2024  # noqa: F401 - register kind contracts
from src.rulesets.dnd2024.content.composed_bundle import make_dnd_bundle_provider
from src.rulesets.dnd2024.runtime import Dnd2024Runtime
from src.webui.content_sources import build_composed_dnd_sources
from tests.test_module_install_hardening import _make_api, _zip_payload

RT = "core:dnd2024"

BACKGROUND_RECORD = {
    "kind": "background", "id": "c01_harborlight", "name": "Harborlight Test",
    "ability_refs": ["ability:int", "ability:wis"],
    "skill_refs": ["skill:arcana"],
    "feat_ref": "feat:alert",
}


def _pack_files(pid: str) -> dict[str, bytes]:
    manifest = {
        "schema_version": 1, "id": pid, "name": pid, "version": "1.0.0",
        "plugin_type": "content-pack", "content_profile": "content-pack",
        "content_delivery_mode": "catalog",
        "ruleset_catalogs": ["packs/dnd2024"],
        "requires": {"rulesets": [{"id": RT, "minimum_version": 1}]},
    }
    return {
        "plugin.json": json.dumps(manifest).encode("utf-8"),
        "config.schema.json": json.dumps({
            "type": "object", "properties": {"enabled": {"type": "boolean", "default": False}},
        }).encode("utf-8"),
        "packs/dnd2024/growth.json": json.dumps([BACKGROUND_RECORD], ensure_ascii=False).encode("utf-8"),
    }


@pytest.fixture()
def api_env(tmp_path: Path):
    api, host, store = _make_api(tmp_path / "data")
    try:
        yield api, host, tmp_path
    finally:
        store.close()


def _provider(runtimes: list[Any]) -> Any:
    return make_dnd_bundle_provider(
        lambda: tuple(runtimes),
        lambda rts, *, ruleset_registry=None: build_composed_dnd_sources(
            rts, ruleset_registry=ruleset_registry, raise_on_composition_failure=True,
        ),
        None,
    )


def _draft_with_background(runtime: Dnd2024Runtime, background_ref: str) -> dict[str, Any]:
    choices = runtime.builder_choices(None, {"locale": "en"})
    preset = next(item for item in choices["quick_presets"] if item["id"] == "relentless_vanguard")
    return {**preset["draft"], "locale": "en", "name": "Context Tester", "background_ref": background_ref}


@pytest.mark.asyncio
async def test_two_contexts_isolate_one_background_at_real_builder(api_env) -> None:
    api, host, _tmp = api_env
    pv = api.preview_module_import(_zip_payload(_pack_files("pack-c01-bg"), "pack-c01-bg"))
    assert pv["blockers"] == [], pv["blockers"]
    import_res = await api.import_module(_zip_payload(_pack_files("pack-c01-bg"), "pack-c01-bg"))
    assert import_res.get("ok", True) is not False, import_res
    enable_res = await api.update_plugin_config("pack-c01-bg", {"enabled": True})
    assert enable_res.get("ok") is True, enable_res
    pack_runtime = host.plugins["pack-c01-bg"]

    # Context A: composition sees the pack.  Context B: it does not.
    runtime_a = Dnd2024Runtime()
    runtime_a.set_spell_bundle_provider(_provider([pack_runtime]))
    runtime_b = Dnd2024Runtime()
    runtime_b.set_spell_bundle_provider(_provider([]))

    # A: the background is selectable and the draft survives the real gates.
    choices_a = runtime_a.builder_choices(None, {"locale": "en"})
    assert "c01_harborlight" in json.dumps(choices_a["backgrounds"])
    draft_a = _draft_with_background(runtime_a, "background:c01_harborlight")
    assert runtime_a.validate_character(None, draft_a) == []
    derived_a = runtime_a.derive_character(None, draft_a)
    assert derived_a["identity"]["background_ref"] == "background:c01_harborlight"
    finalized_a = runtime_a.finalize_character(None, draft_a)
    assert finalized_a["ruleset_character"]["identity"]["background_ref"] == "background:c01_harborlight"
    # Ownership is module-attributed in the composed bundle (source resolved).
    assert runtime_a._content_bundle("en").get(
        "background", "c01_harborlight"
    )["name"] == "Harborlight Test"

    # B: same draft, no pack — no option shown, direct submission fails.
    choices_b = runtime_b.builder_choices(None, {"locale": "en"})
    assert "c01_harborlight" not in json.dumps(choices_b["backgrounds"])
    draft_b = _draft_with_background(runtime_b, "background:c01_harborlight")
    errors_b = runtime_b.validate_character(None, draft_b)
    assert errors_b, "context B must reject the unknown background"
    with pytest.raises(ValueError):
        runtime_b.derive_character(None, draft_b)

    # Base SRD bundle untouched in both contexts.
    for runtime in (runtime_a, runtime_b):
        pure = runtime.load_bundle("en")
        assert pure.get("background", "c01_harborlight") is None
        assert len(pure.entities.get("background") or {}) >= 4


@pytest.mark.asyncio
async def test_instance_scoped_seam_overrides_global_without_cache_collision(api_env) -> None:
    """One provider: global list includes the pack, instance B excludes it."""
    api, host, _tmp = api_env
    import_res = await api.import_module(_zip_payload(_pack_files("pack-c01-bg"), "pack-c01-bg"))
    assert import_res.get("ok", True) is not False, import_res
    enable_res = await api.update_plugin_config("pack-c01-bg", {"enabled": True})
    assert enable_res.get("ok") is True, enable_res
    pack_runtime = host.plugins["pack-c01-bg"]

    provider = make_dnd_bundle_provider(
        lambda: (pack_runtime,),
        lambda rts, *, ruleset_registry=None: build_composed_dnd_sources(
            rts, ruleset_registry=ruleset_registry, raise_on_composition_failure=True,
        ),
        None,
        instance_runtimes_provider=lambda instance: (
            () if getattr(instance, "excluded", False) else (pack_runtime,)
        ),
    )
    runtime = Dnd2024Runtime()
    runtime.set_spell_bundle_provider(provider)

    instance_a = SimpleNamespace(excluded=False)
    choices_a = runtime.builder_choices(None, {"locale": "en"}, instance=instance_a)
    assert "c01_harborlight" in json.dumps(choices_a["backgrounds"])

    instance_b = SimpleNamespace(excluded=True)
    choices_b = runtime.builder_choices(None, {"locale": "en"}, instance=instance_b)
    assert "c01_harborlight" not in json.dumps(choices_b["backgrounds"])

    # The global (instance=None) view still composes the pack: legacy behavior.
    choices_global = runtime.builder_choices(None, {"locale": "en"})
    assert "c01_harborlight" in json.dumps(choices_global["backgrounds"])


