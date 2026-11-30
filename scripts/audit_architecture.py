"""Enforce the dependency boundaries documented in ``docs/ARCHITECTURE_CN.md``.

The audit intentionally checks structural invariants that are cheap and stable:
core code cannot import the WebUI, service modules collaborate only within
recognized same-domain clusters or documented shrink-only baselines,
GameInstance state mutations stay within authoritative engine owner modules
(or documented shrink-only baselines), the turn HTTP handlers stay thin, and
import cycles are tracked against shrink-only baselines.
"""

from __future__ import annotations

import ast
import importlib.util
from graphlib import CycleError, TopologicalSorter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
CORE_PACKAGES = {
    "bots",
    "commands",
    "engine",
    "generation",
    "lorebook",
    "memory",
    "plugin_host",
    "rules",
}
TURN_HANDLERS = {"api_action", "api_luck_decision", "api_advance"}
FORBIDDEN_TURN_ATTRIBUTES = {"_reg", "_handler", "registry", "handler"}
INSTANCE_NAMES = {"inst", "instance"}
INSTANCE_STATE_FIELDS = {
    "action_queue",
    "gm_directives",
    "key_facts",
    "last_check",
    "last_checks",
    "log",
    "pending_actions",
    "pending_payments",
    "players",
    "private_log",
    "quick_actions",
    "summary",
}
MUTATING_METHODS = {"append", "clear", "extend", "insert", "pop", "remove", "setdefault", "update"}

#: Internal engine owner modules that decompose GameInstance state management.
#: Documented in tests/architecture/test_game_instance_helpers.py and docs/ARCHITECTURE_CN.md.
ENGINE_INSTANCE_OWNERS = {
    SRC / "engine" / "game_instance.py",
    SRC / "engine" / "instance_lifecycle.py",
    SRC / "engine" / "round_recovery.py",
    SRC / "engine" / "round_snapshots.py",
    SRC / "engine" / "turn_state.py",
}

#: Shrink-only baseline for direct GameInstance state mutations outside engine owner modules.
#: Key is (file_path_as_posix, mutation_description). Must only shrink, never grow.
STATE_MUTATION_ALLOWLIST: frozenset[tuple[str, str]] = frozenset({
    ("src/commands/swipe_generator.py", "direct instance.log mutation"),
    ("src/webui/services/characters.py", "direct inst.players.pop()"),
})

#: Explicit pairs of same-domain service collaborations (decomposed domain feature helpers).
SAME_DOMAIN_SERVICE_PAIRS: frozenset[tuple[str, str]] = frozenset({
    ("src.webui.services.assistant_authoring", "src.webui.services.lorebook_visibility_plans"),
    ("src.webui.services.lorebook_visibility_plans", "src.webui.services.assistant_content"),
    ("src.webui.services.adventure_script_import", "src.webui.services.adventures"),
    ("src.webui.services.story_adventure", "src.webui.services.adventures"),
    ("src.webui.services.map_scene_conversion", "src.webui.services.map_backgrounds"),
    ("src.webui.services.map_scene_conversion", "src.webui.services.tactical_scene_ops"),
    ("src.webui.services.portable_scene_import", "src.webui.services.tactical_scene_ops"),
    ("src.webui.services.resource_recovery", "src.webui.services.recovery_projection"),
    ("src.webui.services.characters", "src.webui.services.standing_portraits"),
    ("src.webui.services.ruleset_rest", "src.webui.services.world_time"),
    ("src.webui.services.ruleset_ritual", "src.webui.services.world_time"),
    ("src.webui.services.game_controls", "src.webui.services.check_decisions"),
    ("src.webui.services.game_preferences", "src.webui.services.check_decisions"),
})

#: Shrink-only baseline for cross-service dependencies outside same-domain clusters.
#: Must only shrink, never grow.
SERVICE_DEPENDENCY_ALLOWLIST: frozenset[tuple[str, str]] = frozenset({
    ("src.webui.services.content_metadata_recovery", "src.webui.services.assistant_agent"),
    ("src.webui.services.content_recovery", "src.webui.services.assistant_agent"),
    ("src.webui.services.ui_actions", "src.webui.services.assistant_agent"),
    ("src.webui.services.tavern", "src.webui.services.character_cards"),
    ("src.webui.services.plugins", "src.webui.services.content_pack_export"),
    ("src.webui.services.ruleset_gameplay", "src.webui.services.tactical_scene_ops"),
    ("src.webui.services.game_queries", "src.webui.services.rest_activity"),
    ("src.webui.services.run_story", "src.webui.services.story_adventure"),
})

#: Shrink-only baseline for legacy import cycles. Must only shrink, never grow.
IMPORT_CYCLE_ALLOWLIST: frozenset[str] = frozenset({
    "src.commands.game_handler -> src.commands -> src.commands.round_processor -> src.commands.game_handler",
})


def _is_same_domain_service(module: str, dependency: str) -> bool:
    if module.startswith("src.webui.services.assistant") and dependency.startswith("src.webui.services.assistant"):
        return True
    if module.startswith("src.webui.services.module") and dependency.startswith("src.webui.services.module"):
        return True
    return (module, dependency) in SAME_DOMAIN_SERVICE_PAIRS


def _module_name(path: Path) -> str:
    relative = path.relative_to(ROOT).with_suffix("")
    parts = list(relative.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _resolve_import(module: str, is_package: bool, node: ast.ImportFrom) -> str:
    if node.level == 0:
        return node.module or ""
    package = module if is_package else module.rpartition(".")[0]
    target = "." * node.level + (node.module or "")
    try:
        return importlib.util.resolve_name(target, package)
    except (ImportError, ValueError):
        return ""


def _known_target(name: str, modules: set[str]) -> str | None:
    candidate = name
    while candidate:
        if candidate in modules:
            return candidate
        candidate = candidate.rpartition(".")[0]
    return None


def _is_type_checking_guard(node: ast.expr) -> bool:
    return (
        isinstance(node, ast.Name)
        and node.id == "TYPE_CHECKING"
    ) or (
        isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "typing"
        and node.attr == "TYPE_CHECKING"
    )


def _imports(path: Path, module: str, modules: set[str]) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    is_package = path.name == "__init__.py"
    typing_only_imports = {
        id(child)
        for guard in ast.walk(tree)
        if isinstance(guard, ast.If) and _is_type_checking_guard(guard.test)
        for statement in guard.body
        for child in ast.walk(statement)
        if isinstance(child, (ast.Import, ast.ImportFrom))
    }
    found: set[str] = set()
    for node in ast.walk(tree):
        if id(node) in typing_only_imports:
            continue
        names: list[str] = []
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = _resolve_import(module, is_package, node)
            names.append(base)
            if not node.module:
                names.extend(f"{base}.{alias.name}" for alias in node.names)
        for name in names:
            target = _known_target(name, modules)
            if target and target != module:
                found.add(target)
    return found


def _turn_handler_errors(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    errors: list[str] = []
    for node in tree.body:
        if not isinstance(node, (ast.AsyncFunctionDef, ast.FunctionDef)) or node.name not in TURN_HANDLERS:
            continue
        used = {
            child.attr
            for child in ast.walk(node)
            if isinstance(child, ast.Attribute) and child.attr in FORBIDDEN_TURN_ATTRIBUTES
        }
        if used:
            errors.append(f"{path.relative_to(ROOT)}:{node.lineno}: {node.name} accesses {sorted(used)}")
    return errors


def _instance_state_reference(node: ast.AST) -> tuple[str, str] | None:
    current = node
    while isinstance(current, ast.Subscript):
        current = current.value
    if not isinstance(current, ast.Attribute) or current.attr not in INSTANCE_STATE_FIELDS:
        return None
    if isinstance(current.value, ast.Name) and current.value.id in INSTANCE_NAMES:
        return current.value.id, current.attr
    return None


def _state_mutation_errors(path: Path) -> list[str]:
    if path in ENGINE_INSTANCE_OWNERS:
        return []
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    errors: list[str] = []
    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, (ast.Assign, ast.Delete)):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for target in targets:
            reference = _instance_state_reference(target)
            if reference:
                errors.append(
                    f"{path.relative_to(ROOT)}:{node.lineno}: direct {reference[0]}.{reference[1]} mutation"
                )
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in MUTATING_METHODS
        ):
            reference = _instance_state_reference(node.func.value)
            if reference:
                errors.append(
                    f"{path.relative_to(ROOT)}:{node.lineno}: direct {reference[0]}.{reference[1]}.{node.func.attr}()"
                )
    return errors


def main() -> int:
    paths = sorted(SRC.rglob("*.py"))
    path_by_module = {_module_name(path): path for path in paths}
    modules = set(path_by_module)
    graph = {
        module: _imports(path, module, modules)
        for module, path in path_by_module.items()
    }
    errors: list[str] = []

    observed_service_allowlist: set[tuple[str, str]] = set()
    for module, dependencies in graph.items():
        parts = module.split(".")
        if len(parts) >= 2 and parts[0] == "src" and parts[1] in CORE_PACKAGES:
            for dependency in dependencies:
                if dependency == "src.webui" or dependency.startswith("src.webui."):
                    errors.append(f"core -> webui: {module} imports {dependency}")

        if module.startswith("src.webui.services.") and module != "src.webui.services._common":
            for dependency in dependencies:
                if (
                    dependency.startswith("src.webui.services.")
                    and dependency != "src.webui.services._common"
                ):
                    if _is_same_domain_service(module, dependency):
                        continue
                    if (module, dependency) in SERVICE_DEPENDENCY_ALLOWLIST:
                        observed_service_allowlist.add((module, dependency))
                        continue
                    errors.append(f"service -> service: {module} imports {dependency}")

    stale_service_allowlist = SERVICE_DEPENDENCY_ALLOWLIST - observed_service_allowlist
    for stale_caller, stale_target in sorted(stale_service_allowlist):
        errors.append(
            f"stale service dependency allowlist entry: {stale_caller} -> {stale_target} (shrink baseline!)"
        )

    observed_cycle_allowlist: set[str] = set()
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError as exc:
        cycle = " -> ".join(str(item) for item in (exc.args[1] if len(exc.args) > 1 else []))
        if cycle in IMPORT_CYCLE_ALLOWLIST:
            observed_cycle_allowlist.add(cycle)
        else:
            errors.append(f"import cycle: {cycle or exc}")

    stale_cycles = IMPORT_CYCLE_ALLOWLIST - observed_cycle_allowlist
    for stale in sorted(stale_cycles):
        errors.append(f"stale import cycle allowlist entry: {stale} (shrink baseline!)")

    errors.extend(_turn_handler_errors(SRC / "webui" / "routes" / "games.py"))

    observed_mutation_allowlist: set[tuple[str, str]] = set()
    for path in paths:
        if path in ENGINE_INSTANCE_OWNERS:
            continue
        rel = path.relative_to(ROOT).as_posix()
        for raw_err in _state_mutation_errors(path):
            parts = raw_err.split(": ", 1)
            desc = parts[1] if len(parts) > 1 else raw_err
            key = (rel, desc)
            if key in STATE_MUTATION_ALLOWLIST:
                observed_mutation_allowlist.add(key)
            else:
                errors.append(raw_err)

    stale_mutations = STATE_MUTATION_ALLOWLIST - observed_mutation_allowlist
    for stale_path, stale_desc in sorted(stale_mutations):
        errors.append(
            f"stale state mutation allowlist entry: {stale_path} ({stale_desc}) (shrink baseline!)"
        )

    print(f"Architecture audit: {len(modules)} modules, {sum(map(len, graph.values()))} local imports")
    if errors:
        for error in errors:
            print(f"  ERROR: {error}")
        return 1
    print("  OK: dependency boundaries, domain owners, and turn route facade are intact")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
