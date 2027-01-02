"""R2-2 source-library compiler and doctor checks.

``compile_source_library`` turns the validated Plan ``source_library`` into
bundle entities (``content/source_sections/*.json``, ``content/source_blocks/*.json``)
deterministically: it copies provenance verbatim, computes ``text_sha256`` from
the exact block text at build time and never emits ``dropped`` records.
``check_source_library`` is the doctor-side counterpart: expected-vs-actual
coverage in both directions, static composition-budget checks, optional T10
evidence re-verification against the extraction workspace and the
no-lorebook rule for source-backed packages.  Both keep public issue messages
count/path/code-only (no block text, titles or entity refs).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from src.adventures.scene_projection import (
    MAX_INLINE_BLOCK_CHARS,
    MAX_RESOLUTION_BLOCKS_PER_NODE,
)
from src.adventures.source_blocks import (
    MAX_SOURCE_REFS_PER_NODE,
    SOURCE_BLOCK_KIND,
    SOURCE_ENTITY_AUTOMATION_LEVEL,
    SOURCE_SECTION_KIND,
    SOURCE_REF_ROLES,
    source_block_text_sha256,
    validate_source_entities,
)
from src.content_modules.import_workspace import (
    WorkspaceError,
    resolve_evidence,
    workspace_db_path,
)
from tools.df_import.doctor_common import _add, _load_json
from tools.df_import.plan_schema import (
    SOURCE_PROVENANCE_KINDS,
    SOURCE_RESOLUTIONS,
    PlanError,
    issue,
)
from tools.df_import.plan_v2 import source_library_has_content

_SECTION_DIR = "content/source_sections"
_BLOCK_DIR = "content/source_blocks"


def _mapping(value: Any) -> dict[str, Any]:
    return dict(value) if isinstance(value, Mapping) else {}


def _records(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [dict(item) for item in value if isinstance(item, Mapping)]


def _library(plan: Mapping[str, Any]) -> dict[str, Any]:
    return _mapping(plan.get("source_library"))


def _resolution_index(sections: list[dict[str, Any]], blocks: list[dict[str, Any]]) -> dict[str, str]:
    index: dict[str, str] = {}
    for section in sections:
        section_id = section.get("section_id")
        if isinstance(section_id, str) and section_id:
            index[f"source_section:{section_id}"] = str(section.get("resolution", "compile"))
    for block in blocks:
        block_id = block.get("block_id")
        if isinstance(block_id, str) and block_id:
            index[f"source_block:{block_id}"] = str(block.get("resolution", "compile"))
    return index


def _provenance_kind(block: Mapping[str, Any], block_id: str) -> str:
    provenance = block.get("provenance")
    if not isinstance(provenance, Mapping):
        raise PlanError(f"source_block {block_id!r} is missing provenance")
    kind = provenance.get("kind")
    if kind not in SOURCE_PROVENANCE_KINDS:
        raise PlanError(f"source_block {block_id!r} provenance kind is invalid")
    return str(kind)


def _validate_plan_references(
    plan: Mapping[str, Any], index: Mapping[str, str],
    sections: list[dict[str, Any]], blocks: list[dict[str, Any]],
) -> None:
    dropped = {ref for ref, resolution in index.items() if resolution == "dropped"}
    index_only = {ref for ref, resolution in index.items() if resolution == "index_only"}
    for section in sections:
        if str(section.get("resolution", "compile")) == "dropped":
            continue
        parent_ref = section.get("parent_ref")
        if parent_ref is None:
            continue
        target = str(parent_ref)
        if target in dropped:
            raise PlanError("a kept source_section references a dropped parent section")
        if target not in index or not target.startswith("source_section:"):
            raise PlanError("a source_section parent_ref target is missing")
    for block in blocks:
        if str(block.get("resolution", "compile")) == "dropped":
            continue
        section_ref = str(block.get("section_ref") or "")
        if section_ref in dropped:
            raise PlanError("a kept source_block references a dropped section")
        if section_ref not in index or not section_ref.startswith("source_section:"):
            raise PlanError("a source_block section_ref target is missing")
        see_also = block.get("see_also_refs")
        if see_also is None:
            continue
        if not isinstance(see_also, list):
            raise PlanError("a source_block see_also_refs must be an array")
        for ref in see_also:
            target = str(ref)
            if target in dropped:
                raise PlanError("a source_block see_also_refs entry points at a dropped target")
            if target not in index:
                raise PlanError("a source_block see_also_refs entry does not resolve")
    adventure = plan.get("adventure")
    nodes = _records(adventure.get("nodes") if isinstance(adventure, Mapping) else None)
    resources: list[dict[str, Any]] = []
    if isinstance(adventure, Mapping):
        resources.extend(_records(adventure.get("scenes")))
        resources.extend(_records(adventure.get("npc_entities")))
    for owner in resources:
        if owner.get("actor_view") is None:
            continue
        view = owner["actor_view"]
        if not isinstance(view, dict):
            raise PlanError("actor_view must be an object")
        gm_refs = {
            str(entry.get("ref") or "")
            for entry in _records(owner.get("source_refs"))
            if isinstance(entry, Mapping)
        }
        for key, value in view.items():
            if key not in ("knowledge_refs", "dialogue_refs") or not isinstance(value, list):
                raise PlanError(f"actor_view.{key} is invalid")
            if len(value) > MAX_SOURCE_REFS_PER_NODE:
                raise PlanError(f"actor_view.{key} exceeds maximum entries")
            for ref in value:
                target = str(ref)
                if target in dropped or target not in index:
                    raise PlanError("an actor_view entry points at a dropped or missing target")
                if target not in gm_refs:
                    raise PlanError("an actor_view entry is not declared in source_refs")

    for owner in [*nodes, *resources]:
        refs = owner.get("source_refs")
        if refs is None:
            continue
        if not isinstance(refs, list):
            raise PlanError("a source_refs must be an array")
        for entry in refs:
            if not isinstance(entry, Mapping):
                raise PlanError("a source_refs entry must be an object")
            ref = str(entry.get("ref") or "")
            if ref in dropped:
                raise PlanError("a source_refs entry points at a dropped target")
            if ref not in index:
                raise PlanError("a source_refs entry does not resolve")
            role = entry.get("role")
            if role not in SOURCE_REF_ROLES:
                raise PlanError("a source_refs entry has an invalid role")
            if ref in index_only and role != "reference":
                raise PlanError("index_only source targets allow only role 'reference'")


def compile_source_library(plan: Mapping[str, Any], plugin_id: str) -> dict[str, Any]:
    """Compile ``plan['source_library']`` into deterministic bundle entity files."""

    library = _library(plan)
    sections = _records(library.get("sections"))
    blocks = _records(library.get("blocks"))
    index = _resolution_index(sections, blocks)
    for ref, resolution in index.items():
        if resolution not in SOURCE_RESOLUTIONS:
            raise PlanError(f"source document {ref.split(':', 1)[0]} has an invalid resolution")
    _validate_plan_references(plan, index, sections, blocks)

    files: dict[str, dict[str, Any]] = {}
    counts: dict[str, dict[str, int]] = {
        "sections": {resolution: 0 for resolution in SOURCE_RESOLUTIONS},
        "blocks": {resolution: 0 for resolution in SOURCE_RESOLUTIONS},
        "provenance": {kind: 0 for kind in SOURCE_PROVENANCE_KINDS},
    }
    source_ref = f"module:{plugin_id}"
    for section in sections:
        section_id = str(section.get("section_id") or "")
        resolution = str(section.get("resolution", "compile"))
        if not section_id:
            raise PlanError("source_section is missing section_id")
        counts["sections"][resolution] += 1
        if resolution == "dropped":
            continue
        entity: dict[str, Any] = {
            "schema_version": 1,
            "kind": SOURCE_SECTION_KIND,
            "id": section_id,
            "source_ref": source_ref,
            "automation_level": SOURCE_ENTITY_AUTOMATION_LEVEL,
            "title": str(section.get("title") or ""),
            "order": int(section.get("order") or 0),
        }
        if section.get("parent_ref") is not None:
            entity["parent_ref"] = str(section["parent_ref"])
        files[f"{_SECTION_DIR}/{section_id}.json"] = entity
    for block in blocks:
        block_id = str(block.get("block_id") or "")
        resolution = str(block.get("resolution", "compile"))
        if not block_id:
            raise PlanError("source_block is missing block_id")
        kind = _provenance_kind(block, block_id)
        counts["blocks"][resolution] += 1
        counts["provenance"][kind] += 1
        if resolution == "dropped":
            continue
        text = block.get("text")
        if not isinstance(text, str) or not text.strip():
            raise PlanError(f"source_block {block_id!r} text must be a non-empty string")
        entity = {
            "schema_version": 1,
            "kind": SOURCE_BLOCK_KIND,
            "id": block_id,
            "source_ref": source_ref,
            "automation_level": SOURCE_ENTITY_AUTOMATION_LEVEL,
            "name": str(block.get("name") or ""),
            "section_ref": str(block.get("section_ref") or ""),
            "order": int(block.get("order") or 0),
            "text": text,
            "provenance": dict(_mapping(block.get("provenance"))),
            "text_sha256": source_block_text_sha256(text),
        }
        if kind != "authored":
            evidence = block.get("evidence")
            if not isinstance(evidence, list) or not evidence:
                raise PlanError(f"source_block {block_id!r} requires evidence")
            entity["evidence"] = [
                dict(item) for item in evidence if isinstance(item, Mapping)
            ]
            if len(entity["evidence"]) != len(evidence):
                raise PlanError(f"source_block {block_id!r} has an invalid evidence entry")
        see_also = block.get("see_also_refs")
        if see_also is not None:
            if not isinstance(see_also, list):
                raise PlanError(f"source_block {block_id!r} see_also_refs must be an array")
            entity["see_also_refs"] = [str(ref) for ref in see_also]
        files[f"{_BLOCK_DIR}/{block_id}.json"] = entity

    entities: dict[str, dict[str, dict[str, Any]]] = {
        SOURCE_SECTION_KIND: {},
        SOURCE_BLOCK_KIND: {},
    }
    for entity in files.values():
        entities.setdefault(str(entity["kind"]), {})[str(entity["id"])] = entity
    validate_source_entities(entities)

    degraded = sum(
        1
        for resolution in index.values()
        if resolution in ("index_only", "dropped")
    )
    issues: list[dict[str, str]] = []
    if degraded:
        issues.append(issue(
            "source_resolution_degraded", "warning", "source_library",
            f"{degraded} source record(s) are compiled with degraded resolution "
            "(index_only or dropped) as declared by the plan",
            fix="no action needed when the degradation is intentional",
        ))
    return {"files": files, "counts": counts, "issues": issues}


def _plan_source_index(plan: Mapping[str, Any]) -> dict[str, tuple[str, dict[str, Any] | None]]:
    library = _library(plan)
    index: dict[str, tuple[str, dict[str, Any] | None]] = {}
    for section in _records(library.get("sections")):
        section_id = section.get("section_id")
        if isinstance(section_id, str) and section_id:
            index[f"source_section:{section_id}"] = (
                str(section.get("resolution", "compile")), None,
            )
    for block in _records(library.get("blocks")):
        block_id = block.get("block_id")
        if isinstance(block_id, str) and block_id:
            index[f"source_block:{block_id}"] = (
                str(block.get("resolution", "compile")), block,
            )
    return index


def _check_static_roles_and_budget(
    plan: Mapping[str, Any], issues: list[dict[str, str]],
) -> bool:
    ok = True
    index = _plan_source_index(plan)
    adventure = _mapping(plan.get("adventure"))
    for owner_index, node in enumerate(_records(adventure.get("nodes"))):
        resolution_targets: list[str] = []
        for ref_index, entry in enumerate(_records(node.get("source_refs"))):
            ref = str(entry.get("ref") or "")
            role = str(entry.get("role") or "")
            if ref not in index:
                continue
            resolution, block = index[ref]
            path = f"adventure.nodes[{owner_index}].source_refs[{ref_index}]"
            if resolution == "dropped":
                ok = False
                _add(
                    issues, "source_target_dropped", "blocker",
                    f"{path}.ref",
                    "node source_refs points at a source target the plan dropped",
                    expected="a compiled or index_only source target",
                    actual="dropped",
                    fix="remove the reference or compile the source target",
                )
                continue
            if resolution == "index_only" and role != "reference":
                ok = False
                _add(
                    issues, "source_role_not_allowed", "blocker",
                    f"{path}.role",
                    "index_only source targets allow only role 'reference'",
                    expected="reference",
                    actual=role or "(missing)",
                    fix="use role 'reference' with a usage_hint or compile the source target",
                )
                continue
            if role == "resolution" and block is not None:
                resolution_targets.append(ref)
            if role in ("narration", "gm_guidance") and block is not None:
                text = str(block.get("text") or "")
                if len(text) > MAX_INLINE_BLOCK_CHARS:
                    ok = False
                    _add(
                        issues, "source_block_budget_exceeded", "blocker",
                        f"{path}.ref",
                        "inline source block exceeds the projection block budget and would fail closed",
                        expected=f"<= {MAX_INLINE_BLOCK_CHARS} characters",
                        actual=f"{len(text)} characters",
                        fix="split the block or reference a shorter block",
                    )
        if len(set(resolution_targets)) > MAX_RESOLUTION_BLOCKS_PER_NODE:
            ok = False
            _add(
                issues, "source_resolution_budget_exceeded", "blocker",
                f"adventure.nodes[{owner_index}].source_refs",
                "node references more than one resolution source block",
                expected=f"<= {MAX_RESOLUTION_BLOCKS_PER_NODE}",
                actual=str(len(set(resolution_targets))),
                fix="keep only one resolution block per node",
            )
    # R2-3：资源级 source_refs 同受角色/目标降级与内联块长度预算约束。
    resource_owners = [
        ("adventure.scenes", _records(adventure.get("scenes"))),
        ("adventure.npc_entities", _records(adventure.get("npc_entities"))),
    ]
    for label, rows in resource_owners:
        for owner_index, resource in enumerate(rows):
            for ref_index, entry in enumerate(_records(resource.get("source_refs"))):
                ref = str(entry.get("ref") or "")
                role = str(entry.get("role") or "")
                if ref not in index:
                    continue
                resolution, block = index[ref]
                path = f"{label}[{owner_index}].source_refs[{ref_index}]"
                if resolution == "dropped":
                    ok = False
                    _add(
                        issues, "source_target_dropped", "blocker",
                        f"{path}.ref",
                        "resource source_refs points at a source target the plan dropped",
                        expected="a compiled or index_only source target",
                        actual="dropped",
                        fix="remove the reference or compile the source target",
                    )
                    continue
                if resolution == "index_only" and role != "reference":
                    ok = False
                    _add(
                        issues, "source_role_not_allowed", "blocker",
                        f"{path}.role",
                        "index_only source targets allow only role 'reference'",
                        expected="reference",
                        actual=role or "(missing)",
                        fix="use role 'reference' with a usage_hint or compile the source target",
                    )
                    continue
                if role in ("narration", "gm_guidance") and block is not None:
                    text = str(block.get("text") or "")
                    if len(text) > MAX_INLINE_BLOCK_CHARS:
                        ok = False
                        _add(
                            issues, "source_block_budget_exceeded", "blocker",
                            f"{path}.ref",
                            "inline source block exceeds the projection block budget and would fail closed",
                            expected=f"<= {MAX_INLINE_BLOCK_CHARS} characters",
                            actual=f"{len(text)} characters",
                            fix="split the block or reference a shorter block",
                        )
    return ok


def _check_workspace_evidence(
    plan: Mapping[str, Any], run_dir: str | Path | None, issues: list[dict[str, str]],
) -> bool:
    if run_dir is None:
        return True
    try:
        db_path = workspace_db_path(run_dir)
    except OSError:
        return True
    if isinstance(db_path, Path) and db_path.is_symlink():
        return True
    if not db_path.is_file():
        return True
    ok = True
    library = _library(plan)
    for b_index, block in enumerate(_records(library.get("blocks"))):
        provenance = _mapping(block.get("provenance"))
        if provenance.get("kind") not in ("extracted", "adapted"):
            continue
        for e_index, row in enumerate(_records(block.get("evidence"))):
            try:
                resolve_evidence(db_path, row)
            except WorkspaceError as exc:
                ok = False
                _add(
                    issues, "source_evidence_unresolved", "blocker",
                    f"source_library.blocks[{b_index}].evidence[{e_index}]",
                    f"evidence failed workspace verification: {exc.code}",
                    expected="evidence resolves against the extraction workspace",
                    actual=exc.code,
                    fix="re-extract the source or fix the evidence span/digest and rebuild",
                )
            except Exception:  # noqa: BLE001 - workspace failures fail closed without leaking detail
                ok = False
                _add(
                    issues, "source_evidence_unresolved", "blocker",
                    f"source_library.blocks[{b_index}].evidence[{e_index}]",
                    "evidence failed workspace verification: workspace_error",
                    expected="evidence resolves against the extraction workspace",
                    actual="workspace_error",
                    fix="re-extract the source or fix the evidence span/digest and rebuild",
                )
    return ok


def _check_no_lorebook_for_source(
    plan: Mapping[str, Any], build_path: Path, issues: list[dict[str, str]],
) -> bool:
    world = _mapping(plan.get("world"))
    world_id = str(world.get("world_id") or "")
    lore_dir = build_path / "content" / "lorebooks"
    lore_files = sorted(lore_dir.glob("*.json")) if lore_dir.is_dir() else []
    manifest = _mapping(_load_json(build_path / "plugin.json"))
    contributes = _mapping(manifest.get("contributes"))
    template = _mapping(_load_json(build_path / "content" / "worlds" / f"{world_id}.json"))
    if lore_files or contributes.get("lorebooks") or template.get("primary_lorebook_ref"):
        _add(
            issues, "source_lorebook_conflict", "blocker", "content/lorebooks",
            "source-backed package must not emit a lorebook file, contribution or primary_lorebook_ref",
            expected="no lorebook artifacts for source_library packages",
            actual="lorebook artifacts present",
            fix="rebuild with df-import build from a plan without world.book",
        )
        return False
    return True


def check_source_library(
    bundle: Any,
    plan: Mapping[str, Any],
    build_path: str | Path,
    *,
    run_dir: str | Path | None = None,
) -> tuple[bool, list[dict[str, str]]]:
    """Doctor source-library check; returns ``(ok, issues)`` with spoiler-free text."""

    issues: list[dict[str, str]] = []
    entities = bundle.entities if isinstance(getattr(bundle, "entities", None), Mapping) else {}
    actual_sections = {
        str(key): dict(value)
        for key, value in (_mapping(entities.get(SOURCE_SECTION_KIND))).items()
        if isinstance(value, Mapping)
    }
    actual_blocks = {
        str(key): dict(value)
        for key, value in (_mapping(entities.get(SOURCE_BLOCK_KIND))).items()
        if isinstance(value, Mapping)
    }
    has_library = source_library_has_content(plan)
    if not has_library and not actual_sections and not actual_blocks:
        return True, issues

    ok = True
    module = _mapping(plan.get("module"))
    plugin_id = str(module.get("plugin_id") or "")
    try:
        compiled = compile_source_library(plan, plugin_id)
    except PlanError:
        _add(
            issues, "source_compile_failed", "blocker", "source_library",
            "source library failed deterministic compilation",
            expected="a compilable source library",
            actual="compilation rejected the plan",
            fix="fix the plan source_library and rebuild with df-import build",
        )
        return False, issues
    issues.extend(compiled["issues"])
    expected_sections: dict[str, dict[str, Any]] = {}
    expected_blocks: dict[str, dict[str, Any]] = {}
    for entity in compiled["files"].values():
        if entity["kind"] == SOURCE_SECTION_KIND:
            expected_sections[str(entity["id"])] = entity
        elif entity["kind"] == SOURCE_BLOCK_KIND:
            expected_blocks[str(entity["id"])] = entity

    pairs = (
        ("source_section", expected_sections, actual_sections, "content/source_sections"),
        ("source_block", expected_blocks, actual_blocks, "content/source_blocks"),
    )
    for label, expected, actual, path in pairs:
        missing = set(expected) - set(actual)
        extra = set(actual) - set(expected)
        mismatched = {
            key for key in set(expected) & set(actual) if actual[key] != expected[key]
        }
        if missing:
            ok = False
            _add(
                issues, "source_entities_missing", "blocker", path,
                "compiled bundle is missing source entities declared by the plan",
                expected=f"{len(expected)} {label} entities",
                actual=f"missing {len(missing)}",
                fix="rebuild with df-import build",
            )
        if extra:
            ok = False
            _add(
                issues, "source_entities_unexpected", "blocker", path,
                "compiled bundle contains source entities not declared by the plan",
                expected=f"{len(expected)} {label} entities",
                actual=f"{len(actual)}",
                fix="remove the stray entities or rebuild with df-import build",
            )
        if mismatched:
            ok = False
            _add(
                issues, "source_entities_mismatch", "blocker", path,
                "compiled source entities differ from the plan (text digest, provenance, evidence or fields)",
                expected=f"{len(expected)} matching {label} entities",
                actual=f"{len(mismatched)} differ",
                fix="rebuild with df-import build from the plan",
            )

    if not _check_static_roles_and_budget(plan, issues):
        ok = False
    if not _check_workspace_evidence(plan, run_dir, issues):
        ok = False
    if has_library and not _check_no_lorebook_for_source(plan, Path(build_path), issues):
        ok = False
    return ok, issues


__all__ = ["check_source_library", "compile_source_library"]
