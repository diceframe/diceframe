"""Doctor: the single deterministic delivery gate for an imported module.

The doctor inspects the *built* plugin directory and the plan it came from.
Every rule check goes through product code (bundle loader, graph validator,
progress / gate / outcome functions, scene-context projection, runtime catalog
and preset resolution, and the real assembly + combat smoke); nothing is
re-implemented here.  The only bespoke part is the pure-logic progress
simulation that walks the graph with product ``complete_node`` and records
what the player/GM projections look like along the way.

Graph / gate checks live in :mod:`tools.df_import.doctor_graph`, catalog /
world / smoke-report checks in :mod:`tools.df_import.doctor_world`.

Output shape (``doctor_report.json``)::

    {"ok": bool, "issues": [...], "checks": {id: bool},
     "plan_digest": "sha256:...", "package_digest": "sha256:...",
     "smoke": {...}}
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from scripts.validate_content_module import validate_module
from src.adventures.bundle import AdventureBundleError, AdventureBundleLoader
from src.adventures.graph_v2 import (
    AdventureGraphV2Error,
    project_graph_v2,
    validate_graph_v2,
)
from src.adventures.progress import (
    new_progress,
)
from src.adventures.scene_context import format_scene_context, project_scene_objectives
from src.engine.world_state import fresh_world_state

from tools.df_import.build import packaged_assets, validate_packaged_image
from tools.df_import.plan import (
    DEGRADATION_WHERE,
    PlanError,
    blocker_issues,
    check_plan,
    plan_digest,
    require_valid_plan,
)
from tools.df_import.report import scan_report_payload
from tools.df_import.smoke import run_smoke

from tools.df_import.doctor_common import (
    _add,
    _is_gm_reference,
    _load_json,
    _node_index,
    _node_map,
)
from tools.df_import.doctor_graph import (
    _check_forced_entry,
    _check_graph_structure,
    _check_transition_gates,
    _initial_world_state,
    _simulate,
)
from tools.df_import.doctor_world import (
    _check_catalogs,
    _check_runtime_references,
    _check_smoke_issues,
    _check_world,
)


DOCTOR_SCHEMA_VERSION = 1


DESCRIPTION_MAX_CHARS = 4096


DESCRIPTION_WARN_CHARS = 700


SCENE_CONTEXT_MAX_CHARS = 4096


SCENE_CONTEXT_WARN_RATIO = 0.9


MAX_SCENE_CONTEXT_PROBE = 65536


def package_digest(build_dir: str | Path) -> str:
    """Stable sha256 over a built plugin directory (relative path + content)."""

    root = Path(build_dir)
    if not root.is_dir():
        return ""
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = path.relative_to(root).as_posix()
        file_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(file_hash.encode("ascii"))
        digest.update(b"\n")
    return "sha256:" + digest.hexdigest()


def _contains_key(value: Any, key: str) -> bool:
    if isinstance(value, dict):
        if key in value:
            return True
        return any(_contains_key(item, key) for item in value.values())
    if isinstance(value, list):
        return any(_contains_key(item, key) for item in value)
    return False


def _chapter_dir(plan: dict[str, Any]) -> str:
    module = plan.get("module") or {}
    explicit = str(module.get("chapter_dir") or "").strip()
    if explicit:
        return explicit
    chapters = (plan.get("adventure") or {}).get("chapters") or []
    if chapters and isinstance(chapters[0], dict) and chapters[0].get("id"):
        return str(chapters[0]["id"])
    return "chapter"


def _gm_tokens(plan: dict[str, Any]) -> list[str]:
    tokens: list[str] = []

    def add(value: Any, minimum: int) -> None:
        text = str(value or "").strip()
        if len(text) >= minimum and text not in tokens:
            tokens.append(text)

    adventure = plan.get("adventure") or {}
    for node in adventure.get("nodes") or []:
        if not isinstance(node, dict) or node.get("visibility", "public") != "gm":
            continue
        add(node.get("id"), 3)
        add(node.get("name"), 3)
        add(node.get("description"), 8)
    book = ((plan.get("world") or {}).get("book") or {})
    for entry in book.get("entries") or []:
        if not isinstance(entry, dict) or entry.get("visibility", "gm") != "gm":
            continue
        add(entry.get("id"), 3)
        add(entry.get("name"), 3)
        add(entry.get("content"), 12)
    for fact in ((adventure.get("world_seed") or {}).get("facts") or []):
        if isinstance(fact, dict) and fact.get("visibility", "gm") == "gm":
            add(fact.get("key"), 3)
    return tokens


def _check_visibility(
    graph: dict[str, Any],
    plan: dict[str, Any],
    states: list[dict[str, Any]],
    issues: list[dict[str, str]],
) -> tuple[bool, bool]:
    nodes = _node_map(graph)
    tokens = _gm_tokens(plan)
    player_ok = True
    reported_tokens: set[str] = set()

    player_graph = project_graph_v2(graph, viewer_is_gm=False)
    leaked_ids = sorted(
        str(node.get("id"))
        for node in player_graph.get("nodes") or []
        if nodes.get(str(node.get("id")), {}).get("visibility", "public") == "gm"
    )
    for node_id in leaked_ids:
        player_ok = False
        _add(
            issues,
            "player_projection_leak",
            "blocker",
            f"adventure.nodes[{_node_index(graph, node_id)}].visibility",
            f"GM node {node_id} appears in the player graph projection",
            expected="player projection contains public nodes only",
            actual=f"leaked: {node_id}",
            fix="mark the node visibility=gm without public references, or make it public",
        )

    def flag(key: str, message: str, expected: str, actual: str, fix: str) -> None:
        nonlocal player_ok
        player_ok = False
        if key in reported_tokens:
            return
        reported_tokens.add(key)
        _add(issues, "player_projection_leak", "blocker", "scene_context.player", message,
             expected=expected, actual=actual, fix=fix)

    for state in states:
        view = project_scene_objectives(graph, state["progress"], viewer_is_gm=False)
        if not view:
            continue
        for record in view.get("current_nodes") or []:
            extra = set(record) - {"name", "description"}
            if extra:
                flag(f"keys:{','.join(sorted(extra))}", "player scene view carries non-public node fields",
                     "keys subset of ['description', 'name']", str(sorted(extra)),
                     "never expose ids/transitions/refs in the player view")
        for record in view.get("objectives") or []:
            extra = set(record) - {"name", "status"}
            if extra:
                flag(f"keys:{','.join(sorted(extra))}", "player scene view carries non-public objective fields",
                     "keys subset of ['name', 'status']", str(sorted(extra)),
                     "never expose objective ids in the player view")
        ending = view.get("ending")
        if isinstance(ending, dict):
            extra = set(ending) - {"name", "description"}
            if extra:
                flag(f"keys:{','.join(sorted(extra))}", "player scene view carries non-public ending fields",
                     "keys subset of ['description', 'name']", str(sorted(extra)),
                     "never expose ending ids in the player view")
        haystack = json.dumps(view, ensure_ascii=False).casefold()
        for token in tokens:
            if token.casefold() in haystack:
                flag(f"token:{token}", "player scene view repeats a GM-only string",
                     "no GM node/book/fact text in the player view",
                     "a GM-only string is present",
                     "remove GM-only text from public nodes or mark the source visibility=gm")

    gm_ok = True
    declared_refs = [
        str(node.get("id")) for node in graph.get("nodes") or []
        if _is_gm_reference(node)
    ]
    if declared_refs:
        start_ids = {str(item) for item in (graph.get("start_node_ids") or [])}
        opening = project_scene_objectives(graph, new_progress(graph), viewer_is_gm=True)
        visible_ids = {
            str(item.get("id")) for item in opening.get("current_nodes") or []
            if isinstance(item, dict) and item.get("id")
        }
        for node_id in declared_refs:
            if node_id in start_ids and node_id not in visible_ids:
                gm_ok = False
                _add(
                    issues,
                    "gm_reference_not_visible",
                    "blocker",
                    f"adventure.nodes[{_node_index(graph, node_id)}].visibility",
                    f"GM reference node {node_id} is in start_node_ids but absent from the opening GM view",
                    expected="present in GM current_nodes at start",
                    actual="missing",
                    fix="keep the node in start_node_ids with visibility=gm and type=reference",
                )
    return player_ok, gm_ok


def _check_budgets(
    graph: dict[str, Any],
    plan: dict[str, Any],
    states: list[dict[str, Any]],
    language: str,
    issues: list[dict[str, str]],
) -> tuple[bool, bool]:
    description_ok = True
    for index, node in enumerate((plan.get("adventure") or {}).get("nodes") or []):
        if not isinstance(node, dict):
            continue
        length = len(str(node.get("description") or ""))
        if length > DESCRIPTION_MAX_CHARS:
            description_ok = False
            _add(
                issues,
                "description_over_budget",
                "blocker",
                f"adventure.nodes[{index}].description",
                f"node description is {length} characters (hard limit {DESCRIPTION_MAX_CHARS})",
                expected=f"<= {DESCRIPTION_MAX_CHARS}",
                actual=f"{length} chars",
                fix="shorten the description and move long lore into the Book",
            )
        elif length > DESCRIPTION_WARN_CHARS:
            _add(
                issues,
                "description_over_budget",
                "warning",
                f"adventure.nodes[{index}].description",
                f"node description is {length} characters (recommended <= {DESCRIPTION_WARN_CHARS})",
                expected=f"<= {DESCRIPTION_WARN_CHARS}",
                actual=f"{length} chars",
                fix="move long lore into the Book",
            )

    scene_ok = True
    worst = 0
    for state in states:
        view = project_scene_objectives(graph, state["progress"], viewer_is_gm=True)
        if not view:
            continue
        text = format_scene_context(view, language, max_chars=MAX_SCENE_CONTEXT_PROBE)
        worst = max(worst, len(text))
    warn_limit = int(SCENE_CONTEXT_MAX_CHARS * SCENE_CONTEXT_WARN_RATIO)
    if worst > SCENE_CONTEXT_MAX_CHARS:
        scene_ok = False
        _add(
            issues,
            "scene_context_over_budget",
            "blocker",
            "scene_context",
            f"GM scene context reaches {worst} characters (limit {SCENE_CONTEXT_MAX_CHARS})",
            expected=f"<= {SCENE_CONTEXT_MAX_CHARS}",
            actual=f"{worst} chars",
            fix="shorten active node descriptions (move lore into the Book) or reduce parallel active branches",
        )
    elif worst > warn_limit:
        _add(
            issues,
            "scene_context_over_budget",
            "warning",
            "scene_context",
            f"GM scene context reaches {worst} characters (over 90% of {SCENE_CONTEXT_MAX_CHARS})",
            expected=f"<= {warn_limit}",
            actual=f"{worst} chars",
            fix="shorten active node descriptions",
        )
    return description_ok, scene_ok


def _resolve_target(
    target: str,
    nodes: dict[str, dict[str, Any]],
    book_entries: dict[str, dict[str, Any]],
    catalogs: dict[str, Any],
) -> tuple[str, dict[str, Any]] | None:
    parts = target.split(":")
    if len(parts) == 2 and parts[0] == "node" and parts[1] in nodes:
        return "node", nodes[parts[1]]
    if len(parts) == 2 and parts[0] == "book" and parts[1] in book_entries:
        return "book", book_entries[parts[1]]
    if len(parts) == 3 and parts[0] == "catalog":
        mapping = {
            "monster": ("monsters", "profile_id"),
            "npc": ("npcs", "statblock_id"),
            "encounter": ("encounters", "encounter_id"),
        }
        field_pair = mapping.get(parts[1])
        if field_pair is not None:
            field, id_field = field_pair
            for record in catalogs.get(field) or []:
                if isinstance(record, dict) and str(record.get(id_field) or "") == parts[2]:
                    return parts[1], record
    return None


def _check_degradations(
    plan: dict[str, Any],
    graph: dict[str, Any],
    issues: list[dict[str, str]],
) -> bool:
    nodes = _node_map(graph)
    book = ((plan.get("world") or {}).get("book") or {}) if isinstance(plan.get("world"), dict) else {}
    book_entries = {
        str(entry.get("id") or ""): entry
        for entry in book.get("entries") or []
        if isinstance(entry, dict)
    }
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    ok = True
    for index, item in enumerate(plan.get("degradations") or []):
        if not isinstance(item, dict):
            continue
        path = f"degradations[{index}]"
        target = str(item.get("target") or "")
        where = str(item.get("where") or "")
        resolved = _resolve_target(target, nodes, book_entries, catalogs)
        if resolved is None:
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.target",
                f"degradation target {target!r} does not exist in the module",
                expected="node:<id> | book:<entry_id> | catalog:monster:<id> | catalog:npc:<id> | catalog:encounter:<id>",
                actual=target or "(empty)",
                fix="point target at an existing node/book/catalog record id or drop the degradation",
            )
            continue
        kind, record = resolved
        if where not in DEGRADATION_WHERE:
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                f"degradation where is {where!r}",
                expected="/".join(DEGRADATION_WHERE),
                actual=where,
                fix="set where to description/book/gm_node/dropped",
            )
            continue
        if where == "dropped" and not str(item.get("why") or "").strip():
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.why",
                "dropped degradation requires why",
                expected="non-empty why",
                actual="",
                fix="explain why the content was dropped",
            )
            continue
        if where == "book" and kind != "book":
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                "where=book requires a book:<entry_id> target",
                expected="book:<entry_id>",
                actual=target,
                fix="point the target at the book entry that carries the text",
            )
        elif where == "gm_node" and (kind != "node" or record.get("visibility", "public") != "gm"):
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                "where=gm_node requires a node:<id> target with visibility gm",
                expected="node:<id> with visibility=gm",
                actual=target,
                fix="point the target at a GM-only node",
            )
        elif where == "description" and (kind == "book" or not str(record.get("description") or "").strip()):
            ok = False
            _add(
                issues,
                "degradation_orphan",
                "blocker",
                f"{path}.where",
                "where=description requires a node or catalog target with a non-empty description",
                expected="node/catalog record with description text",
                actual=target,
                fix="write the degraded text into the record description or change where",
            )
    return ok


def _check_provenance(plan: dict[str, Any], issues: list[dict[str, str]]) -> bool:
    missing = 0
    raw_adventure = plan.get("adventure")
    adventure: dict[str, Any] = raw_adventure if isinstance(raw_adventure, dict) else {}
    for index, node in enumerate(adventure.get("nodes") or []):
        if isinstance(node, dict) and not node.get("source_pages"):
            missing += 1
            _add(
                issues,
                "provenance_missing",
                "warning",
                f"adventure.nodes[{index}].source_pages",
                "node has no source_pages provenance",
                fix="record the source page numbers the node was built from",
            )
    raw_catalogs = plan.get("catalogs")
    catalogs: dict[str, Any] = raw_catalogs if isinstance(raw_catalogs, dict) else {}
    for field in ("monsters", "encounters", "npcs", "items"):
        for index, record in enumerate(catalogs.get(field) or []):
            if isinstance(record, dict) and not record.get("source_pages"):
                missing += 1
                _add(
                    issues,
                    "provenance_missing",
                    "warning",
                    f"catalogs.{field}[{index}].source_pages",
                    "catalog record has no source_pages provenance",
                    fix="record the source page numbers for this stat block",
                )
    raw_world = plan.get("world")
    world: dict[str, Any] = raw_world if isinstance(raw_world, dict) else {}
    raw_book = world.get("book")
    book: dict[str, Any] = raw_book if isinstance(raw_book, dict) else {}
    for index, entry in enumerate(book.get("entries") or []):
        if isinstance(entry, dict) and not entry.get("source_pages"):
            missing += 1
            _add(
                issues,
                "provenance_missing",
                "warning",
                f"world.book.entries[{index}].source_pages",
                "book entry has no source_pages provenance",
                fix="record the source page numbers for this entry",
            )
    return missing == 0


def _finalize(
    issues: list[dict[str, str]],
    checks: dict[str, bool],
    *,
    plan: dict[str, Any] | None,
    build_path: Path,
    smoke_result: dict[str, Any],
    smoke_required: bool,
) -> dict[str, Any]:
    blockers = [item for item in issues if item.get("severity") == "blocker"]
    if smoke_required:
        gate_ok = bool(smoke_result.get("ok"))
    else:
        gate_ok = True
    return {
        "doctor_schema_version": DOCTOR_SCHEMA_VERSION,
        "ok": not blockers and gate_ok,
        "issues": issues,
        "checks": checks,
        "plan_digest": plan_digest(plan) if isinstance(plan, dict) else "",
        "package_digest": (
            package_digest(build_path)
            if isinstance(plan, dict) and build_path.is_dir() else ""
        ),
        "smoke": smoke_result,
    }


def doctor(
    plan_raw: dict[str, Any],
    build_dir: str | Path,
    *,
    work_root: str | Path | None = None,
    run_dir: str | Path | None = None,
    run_smoke_checks: bool = True,
) -> dict[str, Any]:
    """Run every doctor check on ``plan_raw`` + built plugin directory."""

    build_path = Path(build_dir)
    issues: list[dict[str, str]] = []
    checks: dict[str, bool] = {}
    skipped_smoke: dict[str, Any] = {"ok": False, "skipped": True, "assembly": {"steps": [], "ok": False}, "combat": [], "errors": []}

    plan_issues = check_plan(plan_raw)
    plan_blockers = blocker_issues(plan_issues)
    checks["plan"] = not plan_blockers
    blocking_questions = [
        item for item in plan_issues if item.get("code") == "open_question_blocking"
    ]
    checks["open_questions"] = not blocking_questions
    # Always surface plan warnings in doctor reports; the node provenance warning is
    # superseded by doctor's own provenance_missing check below, so skip only that one
    # to avoid duplicate warnings for the same missing field.
    issues.extend(
        item for item in plan_issues
        if item.get("code") != "plan_source_pages_missing"
    )
    if plan_blockers:
        return _finalize(
            issues, checks, plan=None, build_path=build_path,
            smoke_result=skipped_smoke, smoke_required=False,
        )
    plan = require_valid_plan(plan_raw)
    module = plan.get("module") or {}
    plugin_id = str(module.get("plugin_id") or "")
    adventure_id = str(module.get("adventure_id") or f"plugin:{plugin_id}")
    language = str(module.get("language") or "")
    chapter_dir = _chapter_dir(plan)

    # --- package contract (same path as validate_content_module.py)
    package_ok = build_path.is_dir() and (build_path / "plugin.json").is_file()
    manifest: dict[str, Any] = {}
    adventure_manifest: dict[str, Any] = {}
    if not package_ok:
        _add(
            issues,
            "package_invalid",
            "blocker",
            "plugin.json",
            "build directory is missing or has no plugin.json",
            expected=f"built plugin directory at {build_path}",
            actual="missing",
            fix="run: df-import build plan.json --out run_dir/build/<plugin_id>",
        )
    else:
        manifest_raw = _load_json(build_path / "plugin.json")
        manifest = manifest_raw if isinstance(manifest_raw, dict) else {}
        adventure_manifest_raw = _load_json(
            build_path / "adventures" / chapter_dir / "manifest.json"
        )
        adventure_manifest = (
            adventure_manifest_raw if isinstance(adventure_manifest_raw, dict) else {}
        )
        try:
            report = validate_module(build_path)
        except Exception as exc:  # noqa: BLE001 - validator failures are doctor issues
            report = {"ok": False, "errors": [f"validator raised: {exc}"]}
        if not report.get("ok"):
            package_ok = False
            errors = report.get("errors") or ["validate_content_module rejected the package"]
            for message in errors:
                _add(
                    issues,
                    "package_invalid",
                    "blocker",
                    "plugin.json",
                    str(message),
                    expected="validate_content_module.py passes",
                    actual=str(message),
                    fix="fix the built package so the standard module validator accepts it",
                )
    checks["package"] = package_ok

    # --- packaged assets / media / reference_policy / runtime requirement on the built files
    non_json: list[str] = []
    reference_policy_files: list[str] = []
    packaged_ok = True
    packaged_specs: list[dict[str, str]] = []
    if build_path.is_dir():
        try:
            packaged_specs = packaged_assets(plan)
        except PlanError as exc:
            packaged_ok = False
            _add(
                issues,
                "packaged_asset_invalid",
                "blocker",
                "media.assets",
                str(exc),
                expected="packaged media entries with a valid role and image path",
                actual=str(exc),
                fix="fix the packaged media entries in plan.json and rebuild",
            )
        expected_packaged = {spec["target_path"] for spec in packaged_specs}
        seen_packaged: set[str] = set()
        for path in sorted(item for item in build_path.rglob("*") if item.is_file()):
            relative = path.relative_to(build_path).as_posix()
            if path.is_symlink():
                non_json.append(relative)
                continue
            if path.suffix != ".json":
                if relative in expected_packaged:
                    seen_packaged.add(relative)
                else:
                    non_json.append(relative)
                continue
            payload = _load_json(path)
            if payload is not None and _contains_key(payload, "reference_policy"):
                reference_policy_files.append(relative)
    media_ok = not non_json
    for relative in non_json[:8]:
        _add(
            issues,
            "media_in_package",
            "blocker",
            relative,
            "package contains a non-JSON file that is not a declared packaged image asset",
            expected="only .json files plus images declared by packaged media entries",
            actual=relative,
            fix="remove stray media/source files from the build (keep them in run_dir/media)",
        )
    checks["media"] = media_ok

    if build_path.is_dir():
        root = build_path.resolve()
        raw_contributes = manifest.get("contributes")
        contributes: dict[str, Any] = raw_contributes if isinstance(raw_contributes, dict) else {}
        for spec in packaged_specs:
            relative = spec["target_path"]
            target = build_path / relative
            problem = ""
            data = b""
            if relative not in seen_packaged:
                problem = "packaged image is missing from the build"
            else:
                try:
                    if target.is_symlink() or not target.resolve().is_relative_to(root):
                        raise PlanError("packaged image escapes the build directory")
                    data = target.read_bytes()
                    validate_packaged_image(spec["role"], relative, data)
                except (OSError, PlanError) as exc:
                    problem = str(exc)
            if not problem and spec["pattern"] not in (contributes.get(spec["family"]) or []):
                problem = f"plugin.json does not declare contributes.{spec['family']}"
            if not problem and run_dir is not None:
                source = Path(run_dir) / spec["source_path"]
                if source.is_file() and not source.is_symlink():
                    try:
                        if hashlib.sha256(source.read_bytes()).digest() != hashlib.sha256(data).digest():
                            problem = "packaged image differs from its source media file"
                    except OSError as exc:
                        problem = str(exc)
            if problem:
                packaged_ok = False
                _add(
                    issues,
                    "packaged_asset_invalid",
                    "blocker",
                    relative,
                    problem,
                    expected=f"{spec['role']} image declared in contributes.{spec['family']}",
                    actual=problem,
                    fix="rebuild the package with df-import build from plan.json; do not hand-edit generated images",
                )
        scene_specs = [spec for spec in packaged_specs if spec["role"] == "scene_image"]
        raw_world = plan.get("world")
        world: dict[str, Any] = raw_world if isinstance(raw_world, dict) else {}
        world_id = str(world.get("world_id") or "")
        template_path = build_path / "content" / "worlds" / f"{world_id}.json"
        if scene_specs and template_path.is_file():
            template_raw = _load_json(template_path)
            template: dict[str, Any] = template_raw if isinstance(template_raw, dict) else {}
            expected_refs = [{"kind": "asset", "path": spec["target_path"]} for spec in scene_specs]
            pool = template.get("scene_images") if isinstance(template.get("scene_images"), list) else []
            if template.get("scene_image") != expected_refs[0] or (
                len(expected_refs) > 1 and pool != expected_refs
            ):
                packaged_ok = False
                _add(
                    issues,
                    "packaged_asset_invalid",
                    "blocker",
                    f"content/worlds/{world_id}.json.scene_image",
                    "world template does not reference the packaged scene image",
                    expected=str(expected_refs),
                    actual=str(template.get("scene_image")),
                    fix="rebuild the package with df-import build from plan.json",
                )
    checks["packaged_assets"] = packaged_ok

    ref_ok = not reference_policy_files
    for relative in reference_policy_files:
        _add(
            issues,
            "reference_policy_present",
            "blocker",
            relative,
            "output declares reference_policy",
            expected="no reference_policy key in any output JSON",
            actual=relative,
            fix="remove reference_policy from the plan/build (adventure packages must not carry it)",
        )
    checks["reference_policy"] = ref_ok

    need_dnd = bool((plan.get("catalogs") or {}).get("encounters"))
    for node in (plan.get("adventure") or {}).get("nodes") or []:
        if not isinstance(node, dict):
            continue
        if any(
            isinstance(outcome, dict) and outcome.get("type") == "item_reward"
            for outcome in node.get("on_complete") or []
        ):
            need_dnd = True
        for transition in node.get("transitions") or []:
            if not isinstance(transition, dict):
                continue
            for gate in transition.get("conditions") or []:
                if isinstance(gate, dict) and str(gate.get("type") or "").startswith("rules."):
                    need_dnd = True
    runtime_ok = True
    raw_required_runtime = adventure_manifest.get("required_runtime")
    required_runtime: dict[str, Any] = (
        raw_required_runtime if isinstance(raw_required_runtime, dict) else {}
    )
    if need_dnd and str(required_runtime.get("id") or "") != "core:dnd2024":
        runtime_ok = False
        _add(
            issues,
            "runtime_requirement_wrong",
            "blocker",
            "adventures/" + chapter_dir + "/manifest.json.required_runtime",
            "package uses encounters/rules gates/item rewards but required_runtime is not core:dnd2024",
            expected="core:dnd2024",
            actual=str(required_runtime.get("id") or "(missing)"),
            fix="rebuild with df-import build (it always writes core:dnd2024)",
        )
    checks["runtime_requirement"] = runtime_ok

    # --- bundle loader + graph validation
    graph: dict[str, Any] | None = None
    bundle = None
    if build_path.is_dir():
        loader = AdventureBundleLoader(build_path / "adventures")
        try:
            bundle = loader.load(chapter_dir, language)
        except (AdventureBundleError, ValueError) as exc:
            _add(
                issues,
                "package_invalid",
                "blocker",
                f"adventures/{chapter_dir}",
                f"AdventureBundleLoader rejected the package: {exc}",
                expected="AdventureBundleLoader.load succeeds",
                actual=str(exc),
                fix="fix the adventure package structure/locale/ids",
            )
        if bundle is not None:
            try:
                graph = validate_graph_v2(bundle.adventure)
            except AdventureGraphV2Error as exc:
                _add(
                    issues,
                    "package_invalid",
                    "blocker",
                    f"adventures/{chapter_dir}/adventure.json",
                    f"validate_graph_v2 rejected the graph: {exc}",
                    expected="a valid diceframe:adventure-graph-v2 graph",
                    actual=str(exc),
                    fix="fix the adventure graph fields",
                )
    checks["bundle"] = graph is not None

    # --- catalogs
    if build_path.is_dir():
        catalog_checks, catalog = _check_catalogs(build_path, plan, graph or {"nodes": []}, manifest, issues)
        checks.update(catalog_checks)
    else:
        catalog = None

    if graph is None:
        checks.setdefault("world_template", False)
        smoke_result = skipped_smoke
        if run_smoke_checks and build_path.is_dir():
            try:
                smoke_result = run_smoke(plan, build_path, work_root or build_path.parent)
            except Exception as exc:  # noqa: BLE001 - smoke crashes become issues via errors
                smoke_result = {"ok": False, "assembly": {"steps": [], "ok": False}, "combat": [], "errors": [f"smoke crashed: {exc}"]}
        return _finalize(issues, checks, plan=plan, build_path=build_path,
                         smoke_result=smoke_result, smoke_required=run_smoke_checks)

    checks["runtime_references"] = _check_runtime_references(
        bundle, graph, catalog, plugin_id, issues,
    )

    # --- world / book
    template_ok, world_ok, lore_ok = _check_world(
        build_path, plan, graph, manifest, adventure_manifest, chapter_dir, issues,
    )
    checks["world_template"] = template_ok
    checks["world_id"] = world_ok
    checks["lorebook"] = lore_ok

    # --- graph structure / gates / simulation
    try:
        initial_state = _initial_world_state(bundle) if bundle is not None else fresh_world_state()
        seed_error = ""
    except Exception as exc:  # noqa: BLE001 - invalid world seed fails the simulation
        initial_state = fresh_world_state()
        seed_error = str(exc)
    if seed_error:
        _add(
            issues,
            "chapter_progress_sim_failed",
            "blocker",
            "adventure.world_seed",
            f"world seed ops were rejected: {seed_error}",
            expected="world_seed facts/entities accepted by the world state",
            actual=seed_error,
            fix="fix world_seed values or keys (facts need string keys and JSON values)",
        )
        simulation: dict[str, Any] = {"states": [], "terminal_reached": set(), "residual_at_terminal": {}, "failures": [], "truncated": False}
    else:
        simulation = _simulate(graph, initial_state)

    structure_checks = _check_graph_structure(graph, plan, simulation, issues)
    checks.update(structure_checks)
    checks["gates"] = _check_transition_gates(graph, issues)
    checks["forced_entry"] = _check_forced_entry(graph, plan, issues)

    player_ok, gm_ok = _check_visibility(graph, plan, simulation["states"], issues)
    checks["visibility_player"] = player_ok
    checks["visibility_gm"] = gm_ok

    description_ok, scene_ok = _check_budgets(graph, plan, simulation["states"], language, issues)
    checks["description_budget"] = description_ok
    checks["scene_context_budget"] = scene_ok

    checks["degradations"] = _check_degradations(plan, graph, issues)
    checks["provenance"] = _check_provenance(plan, issues)

    # --- report spoiler scan (only when a report already exists)
    spoiler_ok = True
    if run_dir is not None:
        report_path = Path(run_dir) / "report.json"
        if report_path.is_file():
            payload = _load_json(report_path)
            if payload is not None:
                found = scan_report_payload(payload, plan)
                if found:
                    spoiler_ok = False
                    _add(
                        issues,
                        "report_contains_spoiler",
                        "blocker",
                        "report.json",
                        f"report repeats {len(found)} item(s) the plan marks as spoilers",
                        expected="zero node/monster/book/secret strings in report.json",
                        actual=f"{len(found)} spoiler token(s)",
                        fix="delete report.json and regenerate it with df-import report",
                    )
    checks["report_spoiler"] = spoiler_ok

    # --- smoke (real product path)
    smoke_result = skipped_smoke
    if run_smoke_checks:
        try:
            smoke_result = run_smoke(plan, build_path, work_root or build_path.parent)
        except Exception as exc:  # noqa: BLE001
            smoke_result = {
                "ok": False,
                "assembly": {"steps": [], "ok": False},
                "combat": [],
                "errors": [f"smoke crashed: {exc}"],
            }
        assembly_ok, combat_ok = _check_smoke_issues(plan, graph, smoke_result, issues)
        checks["assembly"] = assembly_ok
        checks["combat"] = combat_ok

    return _finalize(
        issues, checks, plan=plan, build_path=build_path,
        smoke_result=smoke_result, smoke_required=run_smoke_checks,
    )


__all__ = ["DOCTOR_SCHEMA_VERSION", "doctor", "package_digest"]
