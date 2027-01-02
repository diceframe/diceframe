"""B01 regression: ruleset attribution vs filter tags, one classification owner.

Verifies that ``plugin_host.runtime_attribution`` is the single place that
classifies legacy ``ruleset_catalogs`` ownership, that ``compatible_rulesets``
stays a filter-only tag which never authorizes loading, and that the
composition loader's old-path behavior is preserved byte-for-byte (first-entry
/ host-default attribution) while ambiguity is exposed as explicit diagnostics
for the per-game selection path.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from src.plugin_host.runtime_attribution import (
    CATALOG_AMBIGUOUS,
    CATALOG_LEGACY_DEFAULT,
    CATALOG_NONE,
    CATALOG_REQUIRES_UNIQUE,
    attribution_runtime_id,
    derive_runtime_attribution,
)
from src.webui.services.module_composition import load_package_material

DND_RT = "core:dnd2024"


def _manifest(
    pid: str,
    *,
    requires_runtimes: list[str] | None = None,
    compatible: list[str] | None = None,
    catalogs: list[str] | None = None,
    contributions: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "id": pid, "version": "1.0.0", "plugin_type": "content-pack",
        "content_delivery_mode": "catalog",
    }
    requires: dict[str, Any] = {}
    if requires_runtimes:
        requires["rulesets"] = [{"id": rt, "minimum_version": 1} for rt in requires_runtimes]
    if requires:
        manifest["requires"] = requires
    if compatible:
        manifest["compatible_rulesets"] = compatible
    if catalogs:
        manifest["ruleset_catalogs"] = catalogs
    if contributions:
        manifest["declared_contributions"] = contributions
    return manifest


def test_single_requires_uniquely_owns_legacy_catalogs() -> None:
    attribution = derive_runtime_attribution(_manifest(
        "harbor-heroes", requires_runtimes=[DND_RT], catalogs=["packs/dnd2024"],
    ))
    assert attribution.catalog_attribution_mode == CATALOG_REQUIRES_UNIQUE
    assert attribution.catalog_runtime_id == DND_RT
    assert attribution.requires_runtime_ids == (DND_RT,)
    assert attribution.catalog_directories == ("packs/dnd2024",)
    assert attribution.diagnostics == ()
    # Old path keeps this exact runtime id.
    assert attribution_runtime_id(attribution) == DND_RT


def test_ruleset_neutral_catalogs_fall_back_to_host_default_only() -> None:
    # Old-pack read-compat boundary: no requires -> the CALLER-injected default
    # runtime owns the catalogs; the neutral module never hardcodes one.
    attribution = derive_runtime_attribution(_manifest("coast-art", catalogs=["packs/dnd2024"]))
    assert attribution.catalog_attribution_mode == CATALOG_LEGACY_DEFAULT
    assert attribution.catalog_runtime_id == ""
    assert attribution_runtime_id(attribution) == ""
    with_default = derive_runtime_attribution(
        _manifest("coast-art", catalogs=["packs/dnd2024"]), default_runtime_id=DND_RT,
    )
    assert with_default.catalog_runtime_id == DND_RT


def test_multiple_requires_never_lets_first_entry_own_all_catalogs() -> None:
    attribution = derive_runtime_attribution(_manifest(
        "dual-runtime", requires_runtimes=[DND_RT, "core:coc7"], catalogs=["packs/dnd2024", "packs/coc7"],
    ))
    assert attribution.catalog_attribution_mode == CATALOG_AMBIGUOUS
    assert attribution.catalog_runtime_id == ""
    assert any(
        diag.startswith("ruleset_catalog_attribution_ambiguous:dual-runtime:")
        and DND_RT in diag and "core:coc7" in diag
        for diag in attribution.diagnostics
    ), attribution.diagnostics
    assert any(diag.startswith("author_action:") for diag in attribution.diagnostics)
    # The legacy loader's old path still resolves to the historical first entry,
    # but new per-game consumers must block on the diagnostics instead.
    assert attribution_runtime_id(attribution) == DND_RT


def test_no_catalogs_and_explicit_targets_are_reported_separately() -> None:
    attribution = derive_runtime_attribution(_manifest("no-cats", requires_runtimes=[DND_RT]))
    assert attribution.catalog_attribution_mode == CATALOG_NONE
    assert attribution.catalog_runtime_id == ""
    # Regression (independent review probe): a catalogs-less pack with a hard
    # runtime requirement STILL records that runtime, because downstream
    # save-impact checks consume ruleset_runtime_id even without catalogs.
    assert attribution_runtime_id(attribution) == DND_RT
    # No requires and no default: the historical default fallback, not a guess.
    assert attribution_runtime_id(derive_runtime_attribution(_manifest("bare"))) == ""

    explicit = derive_runtime_attribution(_manifest(
        "targeted", catalogs=["packs/dnd2024"],
        contributions=[{
            "kind": "content", "contribution_id": "c1", "content_kind": "custom_feat",
            "target": {"scope": "ruleset", "runtime_id": "core:coc7"}, "directory": "data",
        }],
    ))
    assert explicit.explicit_target_runtime_ids == ("core:coc7",)
    # Catalog attribution and contribution targets are independent facts.
    assert explicit.catalog_runtime_id == ""  # no requires, no default injected
    assert explicit.explicit_target_runtime_ids != ()


def test_filter_tags_are_metadata_and_never_authorize(monkeypatch: Any, tmp_path: Path) -> None:
    from src.plugin_host.support import parse_compatible_rulesets

    manifest = _manifest("tagged", compatible=["dnd2024", "coc7"], catalogs=["packs/dnd2024"])
    # Strict parser accepts the labels as display metadata (declaration order)...
    assert parse_compatible_rulesets(manifest) == ["dnd2024", "coc7"]
    # ...and the attribution decision contains NO tag-derived runtime.
    attribution = derive_runtime_attribution(manifest, default_runtime_id=DND_RT)
    assert attribution.filter_tags == ()
    assert "coc7" not in attribution.requires_runtime_ids
    assert attribution.catalog_runtime_id == DND_RT  # host default, not the tag

    # A tag alone must not satisfy a hard runtime requirement: a consumer that
    # requires core:coc7 cannot be fed a pack that only TAGS coc7.
    attribution_only_tag = derive_runtime_attribution(_manifest("tag-only", compatible=["core:coc7"]))
    assert attribution_only_tag.requires_runtime_ids == ()
    assert attribution_runtime_id(attribution_only_tag) == ""

    # system_agnostic packs may not carry rule tags at all (existing contract).
    conflict = _manifest("agnostic", compatible=["dnd2024"])
    conflict["system_agnostic"] = True
    try:
        parse_compatible_rulesets(conflict)
        raise AssertionError("expected ValueError for system_agnostic conflict")
    except ValueError:
        pass


def test_composition_loader_preserves_legacy_attribution(tmp_path: Path) -> None:
    """load_package_material keeps first-entry / default attribution exactly."""
    # Single requires pack: catalogs load under that runtime (existing behavior).
    pack_dir = tmp_path / "pack-single"
    (pack_dir / "packs" / "dnd2024").mkdir(parents=True)
    (pack_dir / "packs" / "dnd2024" / "monsters.json").write_text("[]", encoding="utf-8")
    mat = load_package_material(
        _manifest("single-rt", requires_runtimes=[DND_RT], catalogs=["packs/dnd2024"]),
        pack_dir, enabled=True, default_runtime_id="",
    )
    assert mat.ruleset_runtime_id == DND_RT
    assert mat.blockers == ()

    # No-requires pack with default runtime injected: same legacy fallback.
    mat_default = load_package_material(
        _manifest("neutral-rt", catalogs=["packs/dnd2024"]),
        pack_dir, enabled=True, default_runtime_id=DND_RT,
    )
    assert mat_default.ruleset_runtime_id == DND_RT

    # Multi-requires pack: old path STILL attributes to the first entry (no
    # behavior change for existing packages) — the ambiguity belongs to the
    # new per-game selection path, which reads the classification directly.
    mat_dual = load_package_material(
        _manifest("dual-rt", requires_runtimes=[DND_RT, "core:coc7"], catalogs=["packs/dnd2024"]),
        pack_dir, enabled=True, default_runtime_id="",
    )
    assert mat_dual.ruleset_runtime_id == DND_RT

    # No requires and no default: fail closed downstream, no silent guessing.
    mat_none = load_package_material(
        _manifest("orphan-rt", catalogs=["packs/dnd2024"]),
        pack_dir, enabled=True, default_runtime_id="",
    )
    assert mat_none.ruleset_runtime_id == ""
    assert any(b.startswith("ruleset_catalog_invalid:") for b in mat_none.blockers), mat_none.blockers


def test_attribution_module_is_pure_and_neutral() -> None:
    # The classification module must stay a pure manifest reader: it may not
    # import the WebUI layer, install validation, or concrete rulesets.
    import src.plugin_host.runtime_attribution as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    import_lines = [line for line in source.splitlines() if line.lstrip().startswith(("import ", "from "))]
    for forbidden in ("src.webui", "src.rulesets.dnd2024", "module_validation", "content_pack_lock"):
        assert not any(forbidden in line for line in import_lines), forbidden
