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
from collections import defaultdict
from collections.abc import Iterable, Mapping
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

#: Shrink-only COUNT baseline for direct GameInstance state mutations outside engine
#: owner modules. Key is (file_path_as_posix, mutation_description); the value is the
#: exact number of occurrences. Observed > allowed is new debt, observed < allowed is a
#: stale baseline: both fail, so the numbers can only ever go down.
STATE_MUTATION_ALLOWLIST: Mapping[tuple[str, str], int] = {
    ("src/commands/swipe_generator.py", "direct instance.log mutation"): 1,
    ("src/webui/services/characters.py", "direct inst.players.pop()"): 1,
}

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
    ("src.webui.services.content_pack_lock", "src.webui.services.runtime_lock_digest"),
    ("src.webui.services.ruleset_gameplay", "src.webui.services.ruleset_transactions"),
    # 休息 / 仪式 / 旅行 / 战斗外 field 动作都必须走 ``advance_game_time``，但它
    # 已经下沉到 ``src.engine.world_events``（``commands`` 也要用同一个门，webui
    # 服务不能被低层反向依赖），所以这条协作不再是 webui 服务之间的边。
    # 旅行必须选"这一局正在显示的那张图"，而选图逻辑只有 maps 有。复制一份
    # 选择器会让面板画 A 图、队伍走 B 图。
    ("src.webui.services.ruleset_travel", "src.webui.services.maps"),
    # 场景修订与旅行同属「规则集动作」世界事务：替换场景必须复用旅行服务的
    # 同一份地图/旅程上下文（否则重掷用的表与环境可能和来时那一程不同）。
    ("src.webui.services.ruleset_scene", "src.webui.services.ruleset_travel"),
    ("src.webui.services.game_controls", "src.webui.services.check_decisions"),
    ("src.webui.services.game_preferences", "src.webui.services.check_decisions"),
    # 单人叙事检定的玩家掷骰确认 helper 拆自 turns.py（避免单文件膨胀），同属回合服务域。
    ("src.webui.services.turns", "src.webui.services.turns_player_roll"),
    # 回合失败翻译与 SSE 通知 helper 拆自 turns.py（避免单文件膨胀），同属回合服务域。
    ("src.webui.services.turns", "src.webui.services.turn_failures"),
})

#: Shrink-only baseline for cross-service dependencies outside same-domain clusters.
#: Must only shrink, never grow. #974 removed the three ``*_recovery``/``ui_actions``
#: -> ``assistant_agent`` edges; the remaining entries are the exact observed set
#: (the alias expansion in ``_imports`` also surfaced previously hidden, real edges).
SERVICE_DEPENDENCY_ALLOWLIST: frozenset[tuple[str, str]] = frozenset({
    ("src.webui.services.characters", "src.webui.services.ruleset_characters"),
    ("src.webui.services.content_text_review", "src.webui.services.adventure_script_import"),
    ("src.webui.services.content_text_review", "src.webui.services.adventures"),
    ("src.webui.services.content_text_review", "src.webui.services.character_cards"),
    ("src.webui.services.content_text_review", "src.webui.services.lorebooks"),
    ("src.webui.services.content_text_review", "src.webui.services.worlds"),
    ("src.webui.services.game_lifecycle", "src.webui.services.game_creation_phases"),
    ("src.webui.services.game_lifecycle", "src.webui.services.game_seed_lifecycle"),
    ("src.webui.services.game_lifecycle", "src.webui.services.ruleset_characters"),
    ("src.webui.services.game_queries", "src.webui.services.combat_extension"),
    ("src.webui.services.game_queries", "src.webui.services.rest_activity"),
    ("src.webui.services.game_seed_lifecycle", "src.webui.services.game_creation_phases"),
    ("src.webui.services.game_seed_lifecycle", "src.webui.services.ruleset_characters"),
    ("src.webui.services.module_forks", "src.webui.services.adventures"),
    ("src.webui.services.module_forks", "src.webui.services.character_cards"),
    ("src.webui.services.module_forks", "src.webui.services.lorebooks"),
    ("src.webui.services.module_forks", "src.webui.services.worlds"),
    ("src.webui.services.module_resources", "src.webui.services.adventures"),
    ("src.webui.services.module_resources", "src.webui.services.lorebooks"),
    ("src.webui.services.plugins", "src.webui.services.content_pack_export"),
    ("src.webui.services.ruleset_gameplay", "src.webui.services.adventure_commands"),
    ("src.webui.services.ruleset_gameplay", "src.webui.services.hosted_combat"),
    ("src.webui.services.ruleset_gameplay", "src.webui.services.tactical_scene_ops"),
    ("src.webui.services.run_story", "src.webui.services.story_adventure"),
    ("src.webui.services.tavern", "src.webui.services.character_cards"),
})

#: Shrink-only baseline for legacy import cycles, stored as canonical strongly connected
#: components (the full member set of each non-trivial SCC of the import graph, which
#: counts function-level lazy imports). Every SCC of the whole graph is checked, so a new
#: cycle anywhere fails, a baseline SCC that grows fails, and one that shrinks or vanishes
#: also fails until it is updated here. The previous TopologicalSorter check stopped at
#: the first cycle it met and therefore never reported these other cycles.
IMPORT_CYCLE_ALLOWLIST: frozenset[frozenset[str]] = frozenset({
    # commands: GameHandler <-> round_processor (3 modules)
    frozenset({
        "src.commands",
        "src.commands.game_handler",
        "src.commands.round_processor",
    }),
    # engine: GameInstance <-> registry <-> luck/persistence (4 modules)
    frozenset({
        "src.engine.game_instance",
        "src.engine.game_registry",
        "src.engine.luck_resolver",
        "src.engine.persistence",
    }),
    # plugin_host: package + host responsibilities (7 modules)
    frozenset({
        "src.plugin_host",
        "src.plugin_host.auth",
        "src.plugin_host.capabilities",
        "src.plugin_host.host",
        "src.plugin_host.installer",
        "src.plugin_host.storage",
        "src.plugin_host.supervisor",
    }),
    # adventures/engine: gate progress <-> module state <-> sanity (16 modules)
    frozenset({
        "src.adventures.gates",
        "src.adventures.graph_v2",
        "src.adventures.progress",
        "src.engine.check_decisions",
        "src.engine.modules",
        "src.engine.modules.combat_extension_state",
        "src.engine.modules.legacy_combat",
        "src.engine.modules.profile_progression",
        "src.engine.modules.resource_recovery",
        "src.engine.modules.run_finale",
        "src.engine.modules.skill_growth",
        "src.engine.modules.storytelling",
        "src.engine.progression",
        "src.engine.story",
        "src.engine.world_state",
        "src.rulesets.sanity",
    }),
    # compat <-> engine: verdict label projection (2 modules)
    frozenset({
        "src.compat.verdict_labels",
        "src.engine.check_verdict",
    }),
    # dnd2024: package <-> finale <-> runtime (3 modules)
    frozenset({
        "src.rulesets.dnd2024",
        "src.rulesets.dnd2024.finale",
        "src.rulesets.dnd2024.runtime",
    }),
    # dnd2024: character builder/derivation/validation <-> features (19 modules)
    frozenset({
        "src.rulesets.dnd2024.character.builder",
        "src.rulesets.dnd2024.character.derivation",
        "src.rulesets.dnd2024.character.validation",
        "src.rulesets.dnd2024.combat.action_adapter",
        "src.rulesets.dnd2024.features",
        "src.rulesets.dnd2024.features.activation_effects",
        "src.rulesets.dnd2024.features.combat",
        "src.rulesets.dnd2024.features.equipment",
        "src.rulesets.dnd2024.features.feat_capabilities",
        "src.rulesets.dnd2024.features.feat_models",
        "src.rulesets.dnd2024.features.feat_parameters",
        "src.rulesets.dnd2024.features.feat_provenance",
        "src.rulesets.dnd2024.features.feat_slots",
        "src.rulesets.dnd2024.features.kinds",
        "src.rulesets.dnd2024.features.models",
        "src.rulesets.dnd2024.features.resolver",
        "src.rulesets.dnd2024.features.resources",
        "src.rulesets.dnd2024.features.validation",
        "src.rulesets.dnd2024.spells.font_of_magic",
    }),
    # dnd2024: combat engine cluster (17 modules)
    # `availability_minor` joined when the wild-shape/companion/AI availability
    # helpers were extracted out of `availability` for the size ratchet; it is
    # the same SCC with one more node, not a new cycle.
    # `area_settlement` joined it in S0-GEO1: the settlement engine reads the
    # reducer-owned spatial facts and is called from spell resolution, so it is
    # inside the cluster rather than beside it. `settlement_declarations` and
    # `spell_overchannel` stay out -- they are leaves precisely so that loading
    # a catalog does not drag the whole engine in. `pending_movement` (the
    # resume half of an interrupted move) joined with it: it is the same
    # position.changed path and belongs beside `area_settlement`, not in
    # `resolution`. `director.temporary_encounter` left in S4 when the encounter
    # bounds moved to `encounters.temporary`: combat no longer imports the
    # director at all, and the two changes cancel out in the count.
    # `terrain` and `obscurement` left in the S0-TERRAIN1 review fix: their
    # ``from . import spatial`` was a false edge to the package root rather than
    # to the leaf module they actually read. Replacing it with explicit leaf
    # imports also released the modules whose only route back to the root ran
    # through `obscurement` (check_modes, environment, saving_throws, ...).
    # They now sit outside the cycle, alongside `spatial` and `statblock`.
    # C01 shrank this SCC again: `targeting` moved to leaf imports (`spatial`,
    # `apex`, `spell_area_facts` instead of the package root and
    # `area_settlement`), so it and `availability_minor` now sit outside the
    # cycle and turn_control can share the area-origin geometry without
    # joining it.
    frozenset({
        "src.rulesets.dnd2024.combat",
        "src.rulesets.dnd2024.combat.area_settlement",
        "src.rulesets.dnd2024.combat.attack_riders",
        "src.rulesets.dnd2024.combat.availability",
        "src.rulesets.dnd2024.combat.engine",
        "src.rulesets.dnd2024.combat.martial_actions",
        "src.rulesets.dnd2024.combat.pending_movement",
        "src.rulesets.dnd2024.combat.reducer",
        "src.rulesets.dnd2024.combat.reducer_spatial",
        "src.rulesets.dnd2024.combat.reducer_turn",
        "src.rulesets.dnd2024.combat.resolution",
        "src.rulesets.dnd2024.combat.spell_resolution",
        "src.rulesets.dnd2024.combat.validation",
        "src.rulesets.dnd2024.combat.validation_spells",
        "src.rulesets.dnd2024.combat.view",
    }),
    # dnd2024: combat.catalog <-> items activation (2 modules).
    # IT-8 shrank this SCC: items/charges no longer borrows DICE_RE from
    # combat.catalog (recharge has its own dice regex).  The entry is
    # shrink-only, so the old 3-module frozenset is replaced rather than kept.
    frozenset({
        "src.rulesets.dnd2024.combat.catalog",
        "src.rulesets.dnd2024.items.activation",
    }),
    # webui: package <-> api <-> domain assembly (5 modules)
    # #974 severed content recovery / ui_actions edges; #975 extracted
    # src.webui.assembly.* under src.webui (whose __init__ re-exports WebAPI);
    # assistant/agent services and platform_domain left this SCC once
    # services.assistant stopped importing via package root src.webui.
    frozenset({
        "src.webui",
        "src.webui.api",
        "src.webui.assembly",
        "src.webui.assembly.content_creator_domain",
        "src.webui.assembly.game_domain",
    }),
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
            # ``from pkg import submodule`` binds ``pkg.submodule`` even when the
            # ``pkg`` part is present, so the alias must be resolved to its module
            # target too (otherwise sibling-service edges and import cycles hide).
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


def mutation_findings(source: str, filename: str = "<string>") -> list[tuple[int, str]]:
    """Return ``(lineno, description)`` for every direct GameInstance state mutation."""
    tree = ast.parse(source, filename=filename)
    findings: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        targets: list[ast.AST] = []
        if isinstance(node, (ast.Assign, ast.Delete)):
            targets = list(node.targets)
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for target in targets:
            reference = _instance_state_reference(target)
            if reference:
                findings.append((node.lineno, f"direct {reference[0]}.{reference[1]} mutation"))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in MUTATING_METHODS
        ):
            reference = _instance_state_reference(node.func.value)
            if reference:
                findings.append(
                    (node.lineno, f"direct {reference[0]}.{reference[1]}.{node.func.attr}()")
                )
    return sorted(findings)


def state_mutation_findings(paths: Iterable[Path]) -> dict[tuple[str, str], list[int]]:
    """Group mutation line numbers by ``(rel_path, description)``, skipping engine owners."""
    grouped: dict[tuple[str, str], list[int]] = defaultdict(list)
    for path in paths:
        if path in ENGINE_INSTANCE_OWNERS:
            continue
        rel = path.relative_to(ROOT).as_posix()
        source = path.read_text(encoding="utf-8-sig")
        for lineno, description in mutation_findings(source, str(path)):
            grouped[(rel, description)].append(lineno)
    return dict(grouped)


def mutation_ratchet_errors(
    findings: Mapping[tuple[str, str], list[int]],
    allowlist: Mapping[tuple[str, str], int],
) -> list[str]:
    """Count ratchet: observed must equal the allowed count (new debt / stale baseline)."""
    errors: list[str] = []
    for key in sorted(findings):
        rel, description = key
        lines = findings[key]
        allowed = allowlist.get(key, 0)
        if len(lines) > allowed:
            where = ", ".join(f"{rel}:{lineno}" for lineno in lines)
            errors.append(
                f"{description} in {rel}: observed {len(lines)} > allowed {allowed} ({where})"
            )
    for key in sorted(allowlist):
        observed = len(findings.get(key, []))
        if observed < allowlist[key]:
            errors.append(
                f"stale state mutation allowlist entry: {key[0]} ({key[1]}) "
                f"allowed {allowlist[key]} > observed {observed} (shrink baseline!)"
            )
    return errors


def strongly_connected_components(graph: Mapping[str, Iterable[str]]) -> list[frozenset[str]]:
    """Iterative Tarjan SCC over the WHOLE graph (no early exit on the first cycle)."""
    neighbours = {node: sorted(targets) for node, targets in graph.items()}
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    on_stack: set[str] = set()
    stack: list[str] = []
    components: list[frozenset[str]] = []
    counter = 0
    for root in sorted(neighbours):
        if root in index:
            continue
        index[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack.add(root)
        work = [(root, iter(neighbours.get(root, ())))]
        while work:
            node, targets = work[-1]
            descended = False
            for target in targets:
                if target not in index:
                    index[target] = low[target] = counter
                    counter += 1
                    stack.append(target)
                    on_stack.add(target)
                    work.append((target, iter(neighbours.get(target, ()))))
                    descended = True
                    break
                if target in on_stack:
                    low[node] = min(low[node], index[target])
            if descended:
                continue
            work.pop()
            if work:
                parent = work[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == index[node]:
                members: set[str] = set()
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    members.add(member)
                    if member == node:
                        break
                components.append(frozenset(members))
    return components


def import_cycles(graph: Mapping[str, Iterable[str]]) -> set[frozenset[str]]:
    """Every non-trivial SCC (size > 1 or a self-loop) of the import graph."""
    return {
        component
        for component in strongly_connected_components(graph)
        if len(component) > 1
        or any(member in set(graph.get(member, ())) for member in component)
    }


def import_cycle_errors(
    graph: Mapping[str, Iterable[str]],
    allowlist: frozenset[frozenset[str]],
) -> list[str]:
    errors: list[str] = []
    observed = import_cycles(graph)
    for cycle in sorted(observed, key=sorted):
        if cycle in allowlist:
            continue
        if any(cycle < allowed for allowed in allowlist):
            errors.append(
                f"allowlisted import cycle shrank to {sorted(cycle)}: update IMPORT_CYCLE_ALLOWLIST "
                "(shrink baseline!)"
            )
        else:
            errors.append(f"import cycle: {sorted(cycle)}")
    for allowed in sorted(allowlist, key=sorted):
        if allowed not in observed and not any(cycle < allowed for cycle in observed):
            errors.append(f"stale import cycle allowlist entry: {sorted(allowed)} (shrink baseline!)")
    return errors


def service_dependency_errors(
    graph: Mapping[str, Iterable[str]],
    allowlist: frozenset[tuple[str, str]],
) -> list[str]:
    errors: list[str] = []
    observed_allowlisted: set[tuple[str, str]] = set()
    for module, dependencies in graph.items():
        if not module.startswith("src.webui.services.") or module == "src.webui.services._common":
            continue
        for dependency in sorted(dependencies):
            if (
                not dependency.startswith("src.webui.services.")
                or dependency == "src.webui.services._common"
                or _is_same_domain_service(module, dependency)
            ):
                continue
            if (module, dependency) in allowlist:
                observed_allowlisted.add((module, dependency))
            else:
                errors.append(f"service -> service: {module} imports {dependency}")
    for stale_caller, stale_target in sorted(allowlist - observed_allowlisted):
        errors.append(
            f"stale service dependency allowlist entry: {stale_caller} -> {stale_target} (shrink baseline!)"
        )
    return errors


def core_webui_errors(graph: Mapping[str, Iterable[str]]) -> list[str]:
    errors: list[str] = []
    for module, dependencies in graph.items():
        parts = module.split(".")
        if len(parts) >= 2 and parts[0] == "src" and parts[1] in CORE_PACKAGES:
            for dependency in sorted(dependencies):
                if dependency == "src.webui" or dependency.startswith("src.webui."):
                    errors.append(f"core -> webui: {module} imports {dependency}")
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
    errors.extend(core_webui_errors(graph))
    errors.extend(service_dependency_errors(graph, SERVICE_DEPENDENCY_ALLOWLIST))
    errors.extend(import_cycle_errors(graph, IMPORT_CYCLE_ALLOWLIST))
    errors.extend(_turn_handler_errors(SRC / "webui" / "routes" / "games.py"))
    errors.extend(
        mutation_ratchet_errors(state_mutation_findings(paths), STATE_MUTATION_ALLOWLIST)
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
