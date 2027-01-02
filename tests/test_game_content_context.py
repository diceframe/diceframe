"""B03 regression: immutable per-game content contexts (experiment card).

Synthetic original records only.  The context builder is the production
``src/content_modules/game_context.py``; composition semantics come from the
REAL kernel (``compose_definitions``).  Verified behaviors:

1. Two games build different immutable views from the same inventory;
   post-build input mutation never leaks between them (no shared state).
2. A corrupted required piece in game A fails A's build (fail closed, no
   silent fallback to fewer packages); game B built in between is unaffected.
3. Explicit refs resolve only inside their named source; missing/foreign refs
   and bare refs fail closed.
4. Replayed confirmation staleness (V05): any change to selection, package
   content/digest, or the permissions revision invalidates the old context.
5. The restricted inventory cannot smuggle unselected packages, and the
   builder is neutral (no webui/plugin_host/rulesets imports).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from src.content_modules.game_context import (
    ContextPackage,
    GameContextError,
    GameContextInput,
    build_game_content_context,
    context_matches,
)
from src.content_modules.kind_contracts import CompositionPolicy, KindContract
from src.content_modules.module_selection import SelectionPackage, SelectionRequest, resolve_selection

DND_RT = "core:dnd2024"

# Synthetic kind contracts for the fixture kinds (the service layer would
# inject the real runtime's registered contracts).
def _accept_record(record: Any) -> Any:
    # The kernel consumes the validator's normalized return value.
    return dict(record)


FIXTURE_CONTRACTS: tuple[Any, ...] = (
    KindContract(kind="background", owner_runtime=DND_RT, support_level="supported",
                 record_id_field="id",
                 keys=("id", "name", "text"), required_keys=("id",),
                 validator=_accept_record,
                 composition=CompositionPolicy(patch_fields=("text",), patch_operations=("set",))),
    KindContract(kind="scene_image_asset", owner_runtime=DND_RT, support_level="supported",
                 record_id_field="id",
                 keys=("id", "kind"), required_keys=("id",),
                 validator=_accept_record),
)


def _selection(inventory: dict[str, list[SelectionPackage]], requested: tuple[str, ...]) -> Any:
    return resolve_selection(inventory, SelectionRequest(requested=requested, runtime_id=DND_RT))


def _inv() -> dict[str, list[SelectionPackage]]:
    return {
        "harbor-heroes": [SelectionPackage(package_id="harbor-heroes", version="1.2.0")],
        "coast-art": [SelectionPackage(package_id="coast-art", version="1.0.0")],
    }


def _packages_for(selected: tuple[str, ...], *, hero_record: str = "v1") -> tuple[ContextPackage, ...]:
    packages: list[ContextPackage] = []
    if "harbor-heroes" in selected:
        packages.append(ContextPackage(
            package_id="harbor-heroes", version="1.2.0", package_digest="sha256:hero",
            records={("background", "dockhand"): {"id": "dockhand", "name": "Dockhand", "text": hero_record}},
            kind_owners={"background": "core:dnd2024"},
        ))
    if "coast-art" in selected:
        packages.append(ContextPackage(
            package_id="coast-art", version="1.0.0", package_digest="sha256:art",
            records={("scene_image_asset", "cliff"): {"id": "cliff", "kind": "art_asset"}},
            kind_owners={},
        ))
    return tuple(packages)


def _input(selected: tuple[str, ...], inventory: dict[str, list[SelectionPackage]], **kw: Any) -> GameContextInput:
    kw.setdefault("packages", _packages_for(selected))
    kw.setdefault("permissions_revision", "perm-1")
    return GameContextInput(
        runtime_id=DND_RT,
        runtime_version=1,
        selection=_selection(inventory, selected),
        core_records={("background", "sailor"): {"id": "sailor", "name": "Sailor"}},
        base_kind_contracts=FIXTURE_CONTRACTS,
        **kw,
    )


def test_two_games_interleaved_build_isolated_immutable_views() -> None:
    inventory = _inv()
    hero_records = {"text": "v1"}
    # Interleave: B is built between A's input construction and A's build.
    input_b = _input(("coast-art",), inventory)
    context_b = build_game_content_context(input_b)
    input_a = _input(("harbor-heroes", "lost-beacon-not-here"[:0] or "harbor-heroes"), inventory,
                     packages=_packages_for(("harbor-heroes",), hero_record=hero_records["text"]))
    context_a = build_game_content_context(input_a)

    assert context_a.selected_package_ids == ("harbor-heroes",)
    assert set(context_b.selected_package_ids) == {"coast-art"}
    # Disjoint views over the same inventory.
    assert ("background", "dockhand") in context_a.records
    assert ("background", "dockhand") not in context_b.records
    assert ("scene_image_asset", "cliff") in context_b.records
    assert ("scene_image_asset", "cliff") not in context_a.records
    # Core base content is present in both, attributed to core.
    assert context_a.records[("background", "sailor")][0] == "core"
    assert context_b.records[("background", "sailor")][0] == "core"

    # Post-build input mutation must never leak into either frozen context.
    hero_records["text"] = "MUTATED"
    assert context_a.records[("background", "dockhand")][1]["text"] == "v1"
    assert context_b.records[("scene_image_asset", "cliff")][1] == {"id": "cliff", "kind": "art_asset"}
    # The frozen contexts are genuinely immutable mappings.
    with pytest.raises(Exception):
        context_a.records[("background", "dockhand")] = ("core", {})  # type: ignore[index]


def test_corrupted_required_piece_fails_closed_without_polluting_b() -> None:
    inventory = _inv()

    def _reject_grouped(grouped: Any) -> None:
        raise ValueError("corrupt record")

    # Interleave B's successful build with A's corrupted build.
    context_b = build_game_content_context(_input(("coast-art",), inventory))
    with pytest.raises(GameContextError) as failure:
        build_game_content_context(_input(
            ("harbor-heroes",), inventory,
            packages=_packages_for(("harbor-heroes",)),
            post_validate=_reject_grouped,
        ))
    assert "composition_failed" in str(failure.value)
    # B (built before the corruption) is untouched and still usable.
    assert context_b.records[("scene_image_asset", "cliff")][0] == "module:coast-art"
    context_b_again = build_game_content_context(_input(("coast-art",), inventory))
    assert context_b_again.input_digest == context_b.input_digest


def test_explicit_refs_resolve_inside_their_source_only() -> None:
    context = build_game_content_context(_input(("harbor-heroes",), _inv()))
    record = context.resolve_ref(source="harbor-heroes", kind="background", record_id="dockhand")
    assert record["name"] == "Dockhand"
    core_record = context.resolve_ref(source="core", kind="background", record_id="sailor")
    assert core_record["name"] == "Sailor"

    with pytest.raises(GameContextError):
        context.resolve_ref(source="coast-art", kind="background", record_id="dockhand")
    with pytest.raises(GameContextError):
        context.resolve_ref(source="harbor-heroes", kind="background", record_id="missing")
    with pytest.raises(GameContextError):
        context.bare_ref("background", "dockhand")


def test_replayed_confirmation_detects_every_staleness_shape() -> None:
    inventory = _inv()
    selected = ("harbor-heroes",)
    base = _input(selected, inventory)
    context = build_game_content_context(base)
    assert context_matches(context, _input(selected, inventory)) is True

    # Permission revision changed -> replay must re-confirm.
    assert context_matches(context, _input(selected, inventory, permissions_revision="perm-2")) is False
    # Package content changed -> stale.
    changed_content = _input(selected, inventory, packages=_packages_for(selected, hero_record="v2"))
    assert context_matches(context, changed_content) is False
    # Selection changed -> stale.
    assert context_matches(context, _input(("coast-art",), inventory)) is False


def test_restricted_inventory_cannot_smuggle_or_omit() -> None:
    # A package outside the selection in the input is rejected.
    smuggled = _packages_for(("harbor-heroes",)) + _packages_for(("coast-art",),)
    with pytest.raises(GameContextError) as smuggle_failure:
        build_game_content_context(_input(("harbor-heroes",), _inv(), packages=smuggled))
    assert "context_input_outside_selection" in str(smuggle_failure.value)

    # A selected package with no contribution input is rejected.
    with pytest.raises(GameContextError) as missing_failure:
        build_game_content_context(_input(("harbor-heroes",), _inv(), packages=()))
    assert "context_package_missing" in str(missing_failure.value)

    # No valid selection -> no context at all (legacy path untouched).
    failed_selection = resolve_selection(_inv(), SelectionRequest(requested=("harbor-heroes",), runtime_id="core:coc7"))
    with pytest.raises(GameContextError):
        build_game_content_context(GameContextInput(runtime_id="core:coc7", selection=failed_selection))


def _hero_packages(*, text: str = "v1", patches: tuple[Any, ...] = ()) -> tuple[ContextPackage, ...]:
    return (ContextPackage(
        package_id="harbor-heroes", version="1.2.0", package_digest="sha256:hero",
        records={("background", "dockhand"): {"id": "dockhand", "name": "Dockhand", "text": text}},
        kind_owners={"background": "core:dnd2024"},
        patches=patches,
    ),)


def test_patches_flow_through_the_real_kernel_and_invalidate_digest() -> None:
    from src.content_modules.composition_types import CompositionTarget, DefinitionPatch
    from src.content_modules.snapshot import record_digest

    inventory = _inv()
    selected = ("harbor-heroes",)
    target_record = {"id": "dockhand", "name": "Dockhand", "text": "v1"}
    patch = DefinitionPatch(
        patch_id="dockhand-text", contribution_id="dockhand-text", package_id="harbor-heroes",
        target=CompositionTarget("ruleset", DND_RT, 1),
        target_ref={"source_kind": "module", "source_id": "harbor-heroes", "kind": "background", "id": "dockhand"},
        expected_digest=record_digest(target_record),
        operations=[{"op": "set", "field": "text", "value": "patched"}],
    )
    patched = _input(selected, inventory, packages=_hero_packages(patches=(patch,)))
    context = build_game_content_context(patched)
    assert context.records[("background", "dockhand")][1]["text"] == "patched"
    # Same patch -> digest stable; a changed patch operation -> stale (V05).
    assert context_matches(context, _input(selected, inventory, packages=_hero_packages(patches=(patch,)))) is True
    changed_patch = DefinitionPatch(
        patch_id="dockhand-text", contribution_id="dockhand-text", package_id="harbor-heroes",
        target=CompositionTarget("ruleset", DND_RT, 1),
        target_ref={"source_kind": "module", "source_id": "harbor-heroes", "kind": "background", "id": "dockhand"},
        operations=[{"op": "set", "field": "text", "value": "patched-2"}],
    )
    changed = _input(selected, inventory, packages=_hero_packages(patches=(changed_patch,)))
    assert context_matches(context, changed) is False

    # A patch whose kernel application fails must raise GameContextError,
    # never leak the kernel's raw exception contract.
    broken = DefinitionPatch(
        patch_id="broken", contribution_id="broken", package_id="harbor-heroes",
        target=CompositionTarget("ruleset", DND_RT, 1),
        target_ref={"source_kind": "module", "source_id": "harbor-heroes", "kind": "background", "id": "missing-target"},
        operations=[{"op": "set", "field": "text", "value": "x"}],
    )
    with pytest.raises(GameContextError):
        build_game_content_context(_input(selected, inventory, packages=_hero_packages(patches=(broken,))))


def test_context_builder_is_neutral() -> None:
    import src.content_modules.game_context as mod

    source = Path(mod.__file__).read_text(encoding="utf-8")
    import_lines = [line for line in source.splitlines() if line.lstrip().startswith(("import ", "from "))]
    for forbidden in ("plugin_host", "webui", "src.rulesets", "content_pack_lock"):
        assert not any(forbidden in line for line in import_lines), forbidden
