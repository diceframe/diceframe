"""Catalog, world-template, book and smoke-report checks for df-import doctor."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from src.rulesets.dnd2024.combat.preset_enemies import resolve_preset_enemies
from src.rulesets.dnd2024.content.catalog import (
    CatalogLoadError,
    DndContentCatalog,
    core_catalog_sources,
    load_catalog_dir,
    validate_catalog_source,
)
from src.rulesets.dnd2024.content.rewards import (
    RewardIntentError,
    reward_intent_from_ref,
)

from tools.df_import.build import CATALOG_DIR

from tools.df_import.doctor_common import _add, _load_json
from tools.df_import.doctor_graph import _forced_encounter


_SMOKE_COMBAT_OK = ("ended", "victory", "defeat")


def _check_catalogs(
    build_path: Path,
    plan: dict[str, Any],
    graph: dict[str, Any],
    plugin_manifest: dict[str, Any],
    issues: list[dict[str, str]],
) -> tuple[dict[str, bool], DndContentCatalog | None]:
    raw_module = plan.get("module")
    module: dict[str, Any] = raw_module if isinstance(raw_module, dict) else {}
    plugin_id = str(module.get("plugin_id") or "")
    checks: dict[str, bool] = {}
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    expected_any = any(catalogs.get(field) for field in ("monsters", "encounters", "npcs", "items"))
    catalog: DndContentCatalog | None = None
    contract_ok = True
    module_source = None

    if str(plugin_manifest.get("id") or "") != plugin_id:
        contract_ok = False
        _add(
            issues,
            "catalog_contract_invalid",
            "blocker",
            "plugin.json.id",
            "plugin manifest id does not match the plan plugin_id",
            expected=plugin_id,
            actual=str(plugin_manifest.get("id") or ""),
            fix="rebuild with df-import build so the manifest matches the plan",
        )
    if build_path.name != plugin_id:
        contract_ok = False
        _add(
            issues,
            "catalog_contract_invalid",
            "blocker",
            "plugin.json",
            "plugin directory name must equal the plugin id",
            expected=f"directory named {plugin_id}",
            actual=f"directory named {build_path.name}",
            fix=f"build into a directory named {plugin_id} (e.g. run_dir/build/{plugin_id})",
        )

    catalog_dir = build_path / CATALOG_DIR
    if expected_any and not catalog_dir.is_dir():
        contract_ok = False
        _add(
            issues,
            "catalog_contract_invalid",
            "blocker",
            CATALOG_DIR,
            "plan declares catalogs but the built pack has no catalog directory",
            expected=f"{CATALOG_DIR}/ with json records",
            actual="missing",
            fix="rebuild with df-import build",
        )
    elif catalog_dir.is_dir():
        try:
            source = load_catalog_dir(catalog_dir, source_label=f"module:{plugin_id}")
            # Same gate as validate_content_module: resolve variants against
            # the injected core:srd source and reject encounter entries whose
            # overrides merge into an invalid stat block.
            validate_catalog_source([source])
            catalog = DndContentCatalog([source, *core_catalog_sources()])
            module_source = next(
                (item for item in catalog.sources() if item.label == source.label),
                None,
            )
        except CatalogLoadError as exc:
            contract_ok = False
            _add(
                issues,
                "catalog_contract_invalid",
                "blocker",
                CATALOG_DIR,
                f"catalog records violate the DnD 2024 contract: {exc}",
                expected="every catalog record passes validate_catalog_record",
                actual=str(exc),
                fix="fix the catalog records in the plan and rebuild",
            )

    if module_source is not None:
        expected_source = f"module:{plugin_id}"
        for (kind, record_id), record in sorted(module_source.records.items()):
            ref = str(record.get("source_ref") or "")
            if ref != expected_source:
                contract_ok = False
                _add(
                    issues,
                    "catalog_contract_invalid",
                    "blocker",
                    f"{CATALOG_DIR} ({kind}:{record_id})",
                    f"catalog record source_ref is {ref!r}",
                    expected=expected_source,
                    actual=ref,
                    fix="rebuild with df-import build so source_ref matches the plugin id",
                )
    checks["catalog_contract"] = contract_ok

    module_records = module_source.records if module_source is not None else {}
    encounter_records = {
        record_id: record
        for (kind, record_id), record in module_records.items()
        if kind == "encounter_profile"
    }
    monster_records = {
        record_id: record
        for (kind, record_id), record in module_records.items()
        if kind == "monster"
    }

    encounter_ok = True
    if catalog is not None:
        for index, node in enumerate(graph.get("nodes") or []):
            if node.get("type") != "encounter":
                continue
            ref = str(node.get("encounter_ref") or "")
            prefix, _, record_id = ref.partition(":")
            if prefix != "encounter_profile" or record_id not in encounter_records:
                encounter_ok = False
                _add(
                    issues,
                    "encounter_ref_unresolved",
                    "blocker",
                    f"adventure.nodes[{index}].encounter_ref",
                    f"encounter node references {ref or '(empty)'} which is not in the module catalog",
                    expected="encounter_profile:<id> declared in plan.catalogs.encounters",
                    actual=ref or "(empty)",
                    fix="add the encounter to plan.catalogs.encounters or fix encounter_ref",
                )
    else:
        encounter_ok = not any(node.get("type") == "encounter" for node in graph.get("nodes") or [])
    checks["encounter_refs"] = encounter_ok

    enemy_ok = True
    if catalog is not None:
        raw_encounters = _load_json(build_path / CATALOG_DIR / "encounters.json")
        for record in raw_encounters if isinstance(raw_encounters, list) else []:
            if not isinstance(record, dict):
                continue
            encounter_id = str(record.get("encounter_id") or "")
            for enemy in record.get("enemies") or []:
                if not isinstance(enemy, dict):
                    continue
                ref = str(enemy.get("ref") or "")
                prefix, _, monster_id = ref.partition(":")
                if prefix != "monster" or monster_id not in monster_records:
                    enemy_ok = False
                    _add(
                        issues,
                        "enemy_ref_unresolved",
                        "blocker",
                        f"{CATALOG_DIR}/encounters.json.{encounter_id}.enemies",
                        f"encounter {encounter_id} references enemy {ref or '(empty)'} which is not a monster in this module",
                        expected="monster:<id> present in plan.catalogs.monsters",
                        actual=ref or "(empty)",
                        fix="add the monster to plan.catalogs.monsters or fix the enemy ref",
                    )
    checks["enemy_refs"] = enemy_ok

    preset_ok = True
    if catalog is not None:
        for encounter_id, record in sorted(encounter_records.items()):
            preset = {
                "id": encounter_id,
                "name": str(record.get("name") or encounter_id),
                "description": str(record.get("description") or ""),
                "difficulty": str(record.get("difficulty") or "standard"),
                "source_ref": str(record.get("source_ref") or ""),
                "enemies": copy.deepcopy(record.get("enemies") or []),
            }
            detail = ""
            try:
                expanded = resolve_preset_enemies(
                    preset, {}, content_catalog=catalog, content_source=f"module:{plugin_id}",
                )
            except Exception as exc:  # noqa: BLE001 - preset resolution failure is a doctor issue
                expanded = None
                detail = str(exc)
            else:
                if not expanded:
                    detail = "preset was skipped by the runtime preset table"
            if not expanded:
                preset_ok = False
                _add(
                    issues,
                    "preset_resolution_failed",
                    "blocker",
                    f"{CATALOG_DIR}/encounters.json.{encounter_id}",
                    "encounter preset cannot be resolved by the DnD 2024 runtime",
                    expected="resolve_preset_enemies returns an enemy list",
                    actual=detail or "empty enemy list",
                    fix="fix the encounter enemies so the runtime preset table lists it",
                )
    checks["preset_resolution"] = preset_ok
    return checks, catalog


def _check_runtime_references(
    bundle: Any,
    graph: dict[str, Any],
    catalog: DndContentCatalog | None,
    plugin_id: str,
    issues: list[dict[str, str]],
) -> bool:
    """Resolve node resources and item rewards through the runtime contracts.

    The built package deliberately has no reference_policy, so the generic
    bundle loader only checks syntax. Doctor must prove every declared
    scene_ref, npc_refs entry and item_reward points at something the game can
    actually resolve before reporting the package deliverable.
    """

    entities = getattr(bundle, "entities", {}) or {}
    checks_ok = True
    reward_catalog = catalog or DndContentCatalog(core_catalog_sources())
    for node_index, node in enumerate(graph.get("nodes") or []):
        if not isinstance(node, dict):
            continue
        node_id = str(node.get("id") or "")
        scene_ref = node.get("scene_ref")
        if scene_ref:
            prefix, sep, entity_id = str(scene_ref).partition(":")
            if prefix != "scene" or not sep or entity_id not in (entities.get("scene") or {}):
                checks_ok = False
                _add(
                    issues,
                    "scene_ref_unresolved",
                    "blocker",
                    f"adventure.nodes[{node_index}].scene_ref",
                    f"node {node_id} references scene {scene_ref} which the package does not provide",
                    expected="omit scene_ref or reference a packaged scene",
                    actual=str(scene_ref),
                    fix="remove scene_ref until scene packaging is supported; rebuild from Plan instead of editing output",
                )
        for ref_index, npc_ref in enumerate(node.get("npc_refs") or []):
            prefix, sep, entity_id = str(npc_ref).partition(":")
            if prefix != "npc" or not sep or entity_id not in (entities.get("npc") or {}):
                checks_ok = False
                _add(
                    issues,
                    "npc_refs_unresolved",
                    "blocker",
                    f"adventure.nodes[{node_index}].npc_refs[{ref_index}]",
                    f"node {node_id} references npc {npc_ref} which the package does not provide",
                    expected="omit npc_refs or reference a packaged npc record",
                    actual=str(npc_ref),
                    fix="remove npc_refs until NPC profiles are packaged; rebuild from Plan instead of editing output",
                )
        for outcome_index, outcome in enumerate(node.get("on_complete") or []):
            if not isinstance(outcome, dict) or outcome.get("type") != "item_reward":
                continue
            try:
                reward_intent_from_ref(
                    reward_catalog,
                    outcome.get("ref"),
                    default_source=f"module:{plugin_id}",
                    recipient_uid="",
                )
            except RewardIntentError as exc:
                checks_ok = False
                _add(
                    issues,
                    "item_reward_unresolved",
                    "blocker",
                    f"adventure.nodes[{node_index}].on_complete[{outcome_index}].ref",
                    f"node {node_id} declares an item reward the runtime cannot resolve: {exc}",
                    expected="omit item_reward or reference a packaged item record",
                    actual=str(outcome.get("ref")),
                    fix="remove item_reward until item catalogs and rewards are supported; rebuild from Plan",
                )
    return checks_ok


def _check_world(
    build_path: Path,
    plan: dict[str, Any],
    graph: dict[str, Any],
    plugin_manifest: dict[str, Any],
    adventure_manifest: dict[str, Any],
    chapter_dir: str,
    issues: list[dict[str, str]],
) -> tuple[bool, bool, bool]:
    raw_world = plan.get("world")
    world: dict[str, Any] = raw_world if isinstance(raw_world, dict) else {}
    world_id = str(world.get("world_id") or "")
    raw_contributes = plugin_manifest.get("contributes")
    contributes: dict[str, Any] = raw_contributes if isinstance(raw_contributes, dict) else {}
    template_ok = True
    world_ok = True
    lore_ok = True

    world_patterns = contributes.get("world_templates") or []
    lore_patterns = contributes.get("lorebooks") or []
    template: dict[str, Any] | None = None
    if not world or not world_id:
        template_ok = False
        _add(
            issues,
            "world_template_missing",
            "blocker",
            "world",
            "plan declares no world template",
            expected="world.world_id and world.template",
            actual="missing",
            fix="add the world template to plan.world",
        )
    else:
        if "content/worlds/*.json" not in world_patterns:
            template_ok = False
            _add(
                issues,
                "world_template_missing",
                "blocker",
                "plugin.json.contributes.world_templates",
                "plugin manifest does not declare world_templates",
                expected="content/worlds/*.json",
                actual=str(world_patterns),
                fix="rebuild with df-import build",
            )
        world_dir = build_path / "content" / "worlds"
        if world_dir.is_dir():
            for path in sorted(world_dir.glob("*.json")):
                payload = _load_json(path)
                if isinstance(payload, dict) and str(payload.get("world_id") or "") == world_id:
                    template = payload
                    break
        if template is None:
            template_ok = False
            _add(
                issues,
                "world_template_missing",
                "blocker",
                f"content/worlds/{world_id}.json",
                "world template file for the plan world_id is missing",
                expected=f"content/worlds/{world_id}.json declaring world_id {world_id}",
                actual="missing",
                fix="rebuild with df-import build",
            )
        else:
            if str(template.get("id") or "") != world_id or str(template.get("world_id") or "") != world_id:
                template_ok = False
                _add(
                    issues,
                    "world_template_missing",
                    "blocker",
                    f"content/worlds/{world_id}.json",
                    "world template id fields do not match the world_id",
                    expected=world_id,
                    actual=f"id={template.get('id')!r} world_id={template.get('world_id')!r}",
                    fix="rebuild with df-import build",
                )
            if str(template.get("language") or "") != str((plan.get("module") or {}).get("language") or ""):
                template_ok = False
                _add(
                    issues,
                    "world_template_missing",
                    "blocker",
                    f"content/worlds/{world_id}.json.language",
                    "world template language differs from the module language",
                    expected=str((plan.get("module") or {}).get("language") or ""),
                    actual=str(template.get("language") or ""),
                    fix="rebuild with df-import build",
                )

    if world and world_id:
        manifest_world = str(adventure_manifest.get("recommended_world_id") or "")
        adventure_doc = _load_json(build_path / "adventures" / chapter_dir / "adventure.json")
        adventure_doc = adventure_doc if isinstance(adventure_doc, dict) else {}
        graph_world = str(adventure_doc.get("recommended_world_id") or "")
        if manifest_world != world_id:
            world_ok = False
            _add(
                issues,
                "world_id_mismatch",
                "blocker",
                f"adventures/{chapter_dir}/manifest.json.recommended_world_id",
                "adventure manifest recommended_world_id differs from the world template id",
                expected=world_id,
                actual=manifest_world,
                fix="rebuild with df-import build",
            )
        if graph_world != world_id:
            world_ok = False
            _add(
                issues,
                "world_id_mismatch",
                "blocker",
                f"adventures/{chapter_dir}/adventure.json.recommended_world_id",
                "adventure recommended_world_id differs from the world template id",
                expected=world_id,
                actual=graph_world,
                fix="rebuild with df-import build",
            )
        if str(adventure_manifest.get("world_policy") or "") != str((plan.get("module") or {}).get("world_policy") or "fixed"):
            world_ok = False
            _add(
                issues,
                "world_id_mismatch",
                "blocker",
                f"adventures/{chapter_dir}/manifest.json.world_policy",
                "adventure manifest world_policy differs from the plan",
                expected=str((plan.get("module") or {}).get("world_policy") or "fixed"),
                actual=str(adventure_manifest.get("world_policy") or ""),
                fix="rebuild with df-import build",
            )

    raw_book = world.get("book")
    book: dict[str, Any] = raw_book if isinstance(raw_book, dict) else {}
    entries = book.get("entries") or []
    if entries:
        plugin_id = str((plan.get("module") or {}).get("plugin_id") or "")
        book_id = str(book.get("id") or "")
        if isinstance(template, dict):
            version = int(template.get("world_schema_version", 1) or 1)
            if version != 3 or "starter_lorebook" in template:
                template_ok = False
                _add(
                    issues,
                    "world_template_missing",
                    "blocker",
                    f"content/worlds/{world_id}.json",
                    "world template with a declared Book must use world_schema_version 3",
                    expected="world_schema_version 3 without starter_lorebook",
                    actual=f"version={version} starter_lorebook={'starter_lorebook' in template}",
                    fix="rebuild with df-import build",
                )
            expected_ref = f"module:{plugin_id}:lorebook:{book_id}"
            if str(template.get("primary_lorebook_ref") or "") != expected_ref:
                lore_ok = False
                _add(
                    issues,
                    "lorebook_not_bound",
                    "blocker",
                    f"content/worlds/{world_id}.json.primary_lorebook_ref",
                    "world template does not reference the module default Book",
                    expected=expected_ref,
                    actual=str(template.get("primary_lorebook_ref") or ""),
                    fix="rebuild with df-import build",
                )
        if "content/lorebooks/*.json" not in lore_patterns:
            lore_ok = False
            _add(
                issues,
                "lorebook_not_bound",
                "blocker",
                "plugin.json.contributes.lorebooks",
                "plugin manifest does not declare lorebooks",
                expected="content/lorebooks/*.json",
                actual=str(lore_patterns),
                fix="rebuild with df-import build",
            )
        book_path = build_path / "content" / "lorebooks" / f"{book_id}.json"
        if not book_path.is_file():
            lore_ok = False
            _add(
                issues,
                "lorebook_not_bound",
                "blocker",
                f"content/lorebooks/{book_id}.json",
                "book resource file is missing from the built pack",
                expected=f"content/lorebooks/{book_id}.json",
                actual="missing",
                fix="rebuild with df-import build",
            )
        else:
            payload = _load_json(book_path)
            stored = [
                item for item in (payload or {}).get("entries") or []
                if isinstance(item, dict)
            ]
            if len(stored) != len(entries):
                lore_ok = False
                _add(
                    issues,
                    "lorebook_not_bound",
                    "blocker",
                    f"content/lorebooks/{book_id}.json.entries",
                    "book entry count differs from the plan",
                    expected=str(len(entries)),
                    actual=str(len(stored)),
                    fix="rebuild with df-import build",
                )
            if not any(str(item.get("visibility") or "gm") == "gm" for item in stored):
                lore_ok = False
                _add(
                    issues,
                    "lorebook_not_bound",
                    "blocker",
                    f"content/lorebooks/{book_id}.json.entries",
                    "book has no GM-visible entry",
                    expected="at least one entry with visibility gm",
                    actual="0",
                    fix="mark at least one book entry visibility=gm",
                )
    return template_ok, world_ok, lore_ok


def _check_smoke_issues(
    plan: dict[str, Any],
    graph: dict[str, Any],
    smoke_result: dict[str, Any],
    issues: list[dict[str, str]],
) -> tuple[bool, bool]:
    raw_assembly = smoke_result.get("assembly")
    assembly: dict[str, Any] = raw_assembly if isinstance(raw_assembly, dict) else {}
    assembly_ok = bool(assembly.get("ok"))
    steps = [item for item in assembly.get("steps") or [] if isinstance(item, dict)]
    if not steps and smoke_result.get("errors"):
        assembly_ok = False
        _add(
            issues,
            "assembly_failed",
            "blocker",
            "smoke",
            "assembly smoke did not finish",
            expected="install -> enable -> create_game -> load_adventure -> catalog -> presets",
            actual=str((smoke_result.get("errors") or [""])[0])[:400],
            fix="inspect the smoke errors and fix the module package",
        )
    for step in steps:
        if step.get("ok"):
            continue
        name = str(step.get("step") or "")
        detail = str(step.get("message") or step.get("missing") or step.get("result") or "")
        if name == "presets":
            code = "preset_resolution_failed"
            message = f"runtime encounter preset table is missing smoke encounters: {step.get('missing')}"
            fix = "make sure every encounter in plan.catalogs.encounters resolves to a runtime preset"
        elif name == "book_binding":
            code = "lorebook_not_bound"
            message = f"module lorebook failed to materialize or bind to the world: {step}"
            fix = "declare contributes.lorebooks, a book with at least one GM entry, and bind it at game creation"
        elif name in ("create_game", "binding") and "world" in detail.lower():
            code = "world_id_mismatch"
            message = f"game creation/binding did not accept the module world template id: {detail[:300]}"
            fix = "keep recommended_world_id equal to the world template world_id (world_policy: fixed)"
        else:
            code = "assembly_failed"
            message = f"assembly step {name!r} failed: {detail[:300]}"
            fix = "fix the package so the product installation path accepts it"
        _add(issues, code, "blocker", f"smoke.assembly.{name}", message,
             expected="step succeeds", actual=detail[:300] or "failed", fix=fix)

    combat_ok = True
    verification = plan.get("verification") or {}
    smoke_presets = [str(item) for item in verification.get("smoke_encounters") or []]
    encounter_ids = [
        str(record.get("encounter_id"))
        for record in (plan.get("catalogs") or {}).get("encounters") or []
        if isinstance(record, dict)
    ]
    encounter_nodes = [
        str(node.get("id"))
        for node in (graph.get("nodes") or [])
        if isinstance(node, dict) and str(node.get("encounter_ref") or "")
    ]
    forced = _forced_encounter(graph)
    narrative_only = not (encounter_ids or encounter_nodes or forced)
    if not smoke_presets and not narrative_only:
        combat_ok = False
        _add(
            issues,
            "combat_smoke_failed",
            "blocker",
            "verification.smoke_encounters",
            "no smoke_encounters declared",
            expected="at least the forced opening encounter",
            actual="[]",
            fix="list at least the forced opening encounter id in verification.smoke_encounters",
        )
    elif not smoke_presets and narrative_only:
        # R2-3：无遭遇的纯叙事模组（无 catalogs.encounters、无 encounter 节点、
        # 无强制开场）不要求战斗 smoke，只走装配/场景 smoke。
        pass
    else:
        if forced and forced not in smoke_presets:
            combat_ok = False
            _add(
                issues,
                "combat_smoke_failed",
                "blocker",
                "verification.smoke_encounters",
                "smoke_encounters does not include the forced opening encounter",
                expected=forced,
                actual=", ".join(smoke_presets),
                fix=f"add {forced} to verification.smoke_encounters",
            )
        if len(set(encounter_ids)) >= 2 and len(set(smoke_presets)) < 2:
            combat_ok = False
            _add(
                issues,
                "combat_smoke_failed",
                "blocker",
                "verification.smoke_encounters",
                "only one encounter is covered although the module declares more",
                expected=">= 2 encounters (forced opening + one more)",
                actual=str(smoke_presets),
                fix="add one more encounter id from plan.catalogs.encounters to verification.smoke_encounters",
            )
    if assembly_ok:
        records = {
            str(record.get("preset_id")): record
            for record in smoke_result.get("combat") or []
            if isinstance(record, dict)
        }
        for index, preset_id in enumerate(smoke_presets):
            record = records.get(preset_id)
            if record is None:
                combat_ok = False
                _add(
                    issues,
                    "combat_smoke_failed",
                    "blocker",
                    f"verification.smoke_encounters[{index}]",
                    f"no combat smoke record for {preset_id}",
                    expected="combat starts and settles",
                    actual="missing",
                    fix="check the assembly presets step and the runtime preset table",
                )
                continue
            if not record.get("started"):
                combat_ok = False
                _add(
                    issues,
                    "combat_smoke_failed",
                    "blocker",
                    f"verification.smoke_encounters[{index}]",
                    f"combat for {preset_id} did not start",
                    expected="combat.start accepted",
                    actual=str(record.get("errors") or "")[:300],
                    fix="check enemy refs and catalog resolution",
                )
                continue
            outcome = str(record.get("outcome") or "")
            if record.get("errors") or outcome not in _SMOKE_COMBAT_OK:
                combat_ok = False
                _add(
                    issues,
                    "combat_smoke_failed",
                    "blocker",
                    f"verification.smoke_encounters[{index}]",
                    f"combat for {preset_id} did not settle",
                    expected="outcome ended/victory/defeat with no errors",
                    actual=f"outcome={outcome} errors={str(record.get('errors') or '')[:200]}",
                    fix="inspect smoke.combat for the stuck intent; check monster stats/attacks",
                )
    return assembly_ok, combat_ok
