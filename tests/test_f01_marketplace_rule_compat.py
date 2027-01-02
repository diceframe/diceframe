"""F01: Marketplace rule-browsing, local compatibility projection & source dedupe (V03/V06/V10/V20/V23)."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from src.webui.services.modules import ModuleDependencies, module_marketplace


class _FakeRulesetRegistry:
    def __init__(self, versions: dict[str, int]) -> None:
        self._versions = dict(versions)

    def list_runtimes(self) -> list[Any]:
        return [
            SimpleNamespace(runtime_id=rt_id, runtime_version=ver)
            for rt_id, ver in self._versions.items()
        ]


def _make_deps(
    items: list[dict[str, Any]],
    *,
    runtime_versions: dict[str, int] | None = None,
    source: dict[str, Any] | None = None,
) -> ModuleDependencies:
    async def _list() -> dict[str, Any]:
        return {"ok": True, "plugins": items, "source": source or {"id": "official"}}

    registry = _FakeRulesetRegistry(runtime_versions) if runtime_versions is not None else None
    return ModuleDependencies(
        plugin_host=None,
        adventure_registry=None,
        ruleset_registry=registry,
        list_marketplace_plugins=_list,
    )


def _pack(
    pid: str,
    *,
    source_id: str = "",
    ruleset_targets: list[str] | None = None,
    ruleset_requirements: list[dict[str, Any]] | None = None,
    system_agnostic: bool = False,
    tags: list[str] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "id": pid,
        "name": f"Pack {pid}",
        "version": "1.0.0",
        "plugin_type": "content-pack",
        "content_profile": "content-pack",
        "ruleset_targets": ruleset_targets or [],
        "system_agnostic": system_agnostic,
        "tags": tags or [],
    }
    if source_id:
        row["source_id"] = source_id
    if ruleset_requirements is not None:
        row["ruleset_requirements"] = ruleset_requirements
    return row


@pytest.mark.asyncio
async def test_f01_multi_tag_pack_deduped_and_matches_each_rule_filter() -> None:
    """One pack declaring multiple ruleset targets appears once per filter without duplicating cards."""
    pack = _pack(
        "multi-rule-pack",
        ruleset_targets=["core:alpha", "core:beta"],
        ruleset_requirements=[{"id": "core:alpha", "minimum_version": 1}],
        tags=["alpha", "beta"],
    )
    deps = _make_deps([pack, dict(pack)], runtime_versions={"core:alpha": 1, "core:beta": 1})

    res_all = await module_marketplace(deps)
    assert res_all["ok"] is True
    assert len(res_all["modules"]) == 1
    assert res_all["modules"][0]["local_compatibility"]["status"] == "compatible"

    res_alpha = await module_marketplace(deps, ruleset="alpha")
    res_beta = await module_marketplace(deps, ruleset="beta")
    assert [m["id"] for m in res_alpha["modules"]] == ["multi-rule-pack"]
    assert [m["id"] for m in res_beta["modules"]] == ["multi-rule-pack"]


@pytest.mark.asyncio
async def test_f01_legacy_index_and_tag_only_pack_report_unknown_not_compatible() -> None:
    """Old index entries lacking ruleset_requirements report unknown even if display tags mention a rule."""
    legacy = _pack("legacy-index-pack")
    tag_only = _pack(
        "tag-only-pack",
        ruleset_targets=["core:alpha"],
        tags=["alpha", "recommended"],
    )
    deps = _make_deps([legacy, tag_only], runtime_versions={"core:alpha": 1})

    res = await module_marketplace(deps)
    by_id = {m["id"]: m for m in res["modules"]}
    assert by_id["legacy-index-pack"]["local_compatibility"]["status"] == "unknown"
    assert by_id["tag-only-pack"]["local_compatibility"]["status"] == "unknown"


@pytest.mark.asyncio
async def test_f01_system_agnostic_distinguished_from_missing_external_provider() -> None:
    """Generic art pack reports system_agnostic; missing external runtime reports incompatible + missing_runtimes."""
    art_pack = _pack("generic-art-pack", system_agnostic=True, tags=["maps", "art"])
    ext_pack = _pack(
        "tide-ext-pack",
        ruleset_targets=["community:tide"],
        ruleset_requirements=[{"id": "community:tide", "minimum_version": 2}],
    )
    old_ver_pack = _pack(
        "old-core-pack",
        ruleset_targets=["core:alpha"],
        ruleset_requirements=[{"id": "core:alpha", "minimum_version": 3}],
    )
    deps = _make_deps(
        [art_pack, ext_pack, old_ver_pack],
        runtime_versions={"core:alpha": 1},
    )

    res = await module_marketplace(deps, ruleset="alpha")
    by_id = {m["id"]: m for m in res["modules"]}
    assert by_id["generic-art-pack"]["local_compatibility"]["status"] == "system_agnostic"
    assert by_id["old-core-pack"]["local_compatibility"]["status"] == "incompatible"
    assert by_id["old-core-pack"]["local_compatibility"]["incompatible_runtimes"][0]["id"] == "core:alpha"

    res_all = await module_marketplace(deps)
    all_by_id = {m["id"]: m for m in res_all["modules"]}
    tide_compat = all_by_id["tide-ext-pack"]["local_compatibility"]
    assert tide_compat["status"] == "incompatible"
    assert tide_compat["missing_runtimes"] == ["community:tide"]


@pytest.mark.asyncio
async def test_f01_same_id_different_sources_are_never_merged() -> None:
    """Entries sharing the same package id across distinct stores remain separate identities."""
    from_official = _pack("harbor-pack", source_id="official", tags=["official"])
    from_store_a = _pack("harbor-pack", source_id="store-a", tags=["community"])
    from_store_b = _pack("harbor-pack", source_id="store-b", tags=["community"])
    deps = _make_deps([from_official, from_store_a, from_store_b], runtime_versions={"core:alpha": 1})

    res = await module_marketplace(deps)
    assert res["ok"] is True
    assert len(res["modules"]) == 3
    keys = {(m["source_id"], m["id"], m["source_key"]) for m in res["modules"]}
    assert keys == {
        ("official", "harbor-pack", "official:harbor-pack"),
        ("store-a", "harbor-pack", "store-a:harbor-pack"),
        ("store-b", "harbor-pack", "store-b:harbor-pack"),
    }


@pytest.mark.asyncio
async def test_f01_browse_is_strictly_read_only_without_host_mutation() -> None:
    """Browsing marketplace never calls install/download/enable on PluginHost."""
    called: list[str] = []

    class _ReadOnlyHost:
        def __getattr__(self, name: str) -> Any:
            called.append(name)
            raise AssertionError(f"unexpected host call during browse: {name}")

    pack = _pack(
        "ro-pack",
        ruleset_targets=["community:tide"],
        ruleset_requirements=[{"id": "community:tide", "minimum_version": 1}],
    )
    deps = ModuleDependencies(
        plugin_host=_ReadOnlyHost(),
        adventure_registry=None,
        ruleset_registry=_FakeRulesetRegistry({}),
        list_marketplace_plugins=lambda: _async_ok([pack]),
    )
    res = await module_marketplace(deps, ruleset="community:tide")
    assert res["ok"] is True
    assert res["modules"][0]["local_compatibility"]["status"] == "incompatible"
    assert called == []


async def _async_ok(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"ok": True, "plugins": items, "source": {"id": "official"}}
