"""Architecture boundaries for the L5b pure composition modules."""
from __future__ import annotations

import ast
from pathlib import Path

from src.content_modules.composition import compose_definitions
from src.content_modules.composition_diagnostics import DEFINITION_DIAGNOSTIC_CODES
from src.content_modules.composition_types import (
    CompositionRequest,
    CompositionStrategy,
    CompositionTarget,
    RuntimeTargetMetadata,
)
from src.content_modules.kind_contracts import registered_kind_contracts

ROOT = Path(__file__).resolve().parents[2]
CM = ROOT / "src" / "content_modules"

NEW_MODULES = (
    "composition.py",
    "composition_diagnostics.py",
    "composition_graph.py",
    "composition_manifest.py",
    "composition_types.py",
    "content_paths.py",
    "custom_variant_records.py",
    "game_context.py",
    "module_selection.py",
    "snapshot.py",
    "version_requirements.py",
)

FORBIDDEN_PREFIXES = (
    "src.plugin_host", "plugin_host",
    "src.webui", "webui",
    "src.rulesets", "rulesets",
    "wasmtime", "aiohttp",
    "src.engine.world", "src.engine.game_instance",
)


def _imports(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                found.append(".relative:" + (node.module or ""))
            elif node.module:
                found.append(node.module)
    return found


def test_new_modules_have_no_forbidden_or_relative_imports() -> None:
    for name in NEW_MODULES:
        path = CM / name
        assert path.is_file(), name
        for target in _imports(path):
            assert not target.startswith(".relative:"), f"relative import in {name}: {target}"
            for forbidden in FORBIDDEN_PREFIXES:
                assert not (target == forbidden or target.startswith(forbidden + ".")), (
                    f"{name} imports forbidden {target}"
                )


def test_layering_direction_acyclic_and_no_reverse_custom_kinds() -> None:
    # Lower layers must never import custom_kinds (avoids cycle once L5b2 wires custom_kinds -> manifest).
    for name in ("composition_types.py", "custom_variant_records.py", "composition_manifest.py"):
        assert not any(t == "src.content_modules.custom_kinds" for t in _imports(CM / name)), name
    # kind_contracts must not depend on composition modules.
    assert not any("composition" in t for t in _imports(CM / "kind_contracts.py"))
    # composition_manifest must not import custom_variant_records upward cycle (it may import lower layer).
    edges = {
        name: {
            target.rsplit(".", 1)[-1] + ".py"
            for target in _imports(CM / name)
            if target.startswith("src.content_modules.") and (CM / (target.rsplit(".", 1)[-1] + ".py")).is_file()
        }
        for name in NEW_MODULES
    }
    visiting: set[str] = set()
    done: set[str] = set()

    def visit(node: str) -> None:
        assert node not in visiting, f"import cycle at {node}"
        if node in done:
            return
        visiting.add(node)
        for dep in sorted(edges.get(node, ())):
            if dep in NEW_MODULES:
                visit(dep)
        visiting.remove(node)
        done.add(node)

    for name in NEW_MODULES:
        visit(name)


def test_no_default_registry_mutation_or_host_field_opening_ast() -> None:
    for name in NEW_MODULES:
        text = (CM / name).read_text(encoding="utf-8")
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                assert node.func.attr not in {"register", "unregister"}, f"{name} calls registry mutation"
        assert "DEFAULT_REGISTRY.register" not in text
    from src.plugin_host.contributions import CONTRIBUTION_TYPES

    patch_desc = CONTRIBUTION_TYPES["definition_patch"]
    assert patch_desc.trust_tier == "static"
    assert patch_desc.inferred_permissions == ()
    assert patch_desc.owner == "content_module"


def test_diagnostic_literals_registered_in_closed_code_table() -> None:
    for path in sorted(CM.glob("composition*.py")) + [CM / "snapshot.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func_name = node.func.id if isinstance(node.func, ast.Name) else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
            if func_name in {"CompositionFailure", "diagnostic"} and node.args:
                first = node.args[0]
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    assert first.value in DEFINITION_DIAGNOSTIC_CODES, (
                        f"{path.name}:{node.lineno} unregistered code {first.value}"
                    )


def test_module_line_budgets_well_below_ratchet() -> None:
    limits = {
        "content_paths.py": 80,
        "version_requirements.py": 130,
        "composition_diagnostics.py": 250,
        "composition_types.py": 550,
        "custom_variant_records.py": 350,
        "composition_manifest.py": 750,
        "composition_graph.py": 450,
        "composition.py": 900,
        "module_selection.py": 400,
        "game_context.py": 400,
        "snapshot.py": 400,
    }
    for name, limit in limits.items():
        lines = (CM / name).read_text(encoding="utf-8").splitlines()
        assert len(lines) <= limit, f"{name} has {len(lines)} lines > {limit}"


def test_compose_does_not_change_global_kind_contract_registry() -> None:
    before = registered_kind_contracts()
    result = compose_definitions(CompositionRequest(
        target=CompositionTarget("host"),
        runtime=RuntimeTargetMetadata("core:dnd2024", 1, {}),
        packages=(), base_sources=(), strategy=CompositionStrategy(),
    ))
    assert result.ok
    assert registered_kind_contracts() == before
