"""Executable invariant guards enforcing that architecture and API audits pass cleanly.

Enforces:
1. ``scripts/audit_api_contracts.py`` has zero unclassified routes, and handlers are
   resolved per source file (no cross-file name collisions can mask a route).
2. ``scripts/audit_architecture.py`` passes cleanly against domain owners and
   shrink-only baselines.
3. Baselines are shrink-only: new violations fail and stale entries fail. The synthetic
   tests prove the audit is not blinded by an existing allowlisted entry (a second cycle,
   or a second occurrence of an allowlisted mutation, still fails).
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.audit_api_contracts as audit_api_contracts
import scripts.audit_architecture as audit_architecture


@pytest.fixture(scope="module")
def import_graph() -> dict[str, set[str]]:
    paths = sorted(audit_architecture.SRC.rglob("*.py"))
    path_by_module = {audit_architecture._module_name(path): path for path in paths}
    modules = set(path_by_module)
    return {
        module: audit_architecture._imports(path, module, modules)
        for module, path in path_by_module.items()
    }


# --------------------------------------------------------------------------- real repo


def test_api_contracts_audit_has_zero_unclassified_routes() -> None:
    """Every WebUI route must be classified (ok, data, stream, binary, delegated)."""
    assert audit_api_contracts.main() == 0


def test_architecture_audit_passes_cleanly() -> None:
    """Dependency boundaries, domain owners, and turn facades must be intact."""
    assert audit_architecture.main() == 0


def test_architecture_audit_state_mutation_allowlist_matches_observed() -> None:
    """The mutation COUNT baseline must exactly match observed debt (shrink-only)."""
    findings = audit_architecture.state_mutation_findings(
        sorted(audit_architecture.SRC.rglob("*.py"))
    )
    assert (
        audit_architecture.mutation_ratchet_errors(
            findings, audit_architecture.STATE_MUTATION_ALLOWLIST
        )
        == []
    )


def test_architecture_audit_service_allowlist_matches_observed(
    import_graph: dict[str, set[str]],
) -> None:
    """The service dependency allowlist must exactly match observed debt (shrink-only)."""
    assert (
        audit_architecture.service_dependency_errors(
            import_graph, audit_architecture.SERVICE_DEPENDENCY_ALLOWLIST
        )
        == []
    )


def test_architecture_audit_cycle_allowlist_matches_every_observed_scc(
    import_graph: dict[str, set[str]],
) -> None:
    """Every SCC of the whole import graph must equal an allowlisted SCC, and vice versa."""
    assert (
        audit_architecture.import_cycle_errors(
            import_graph, audit_architecture.IMPORT_CYCLE_ALLOWLIST
        )
        == []
    )
    assert audit_architecture.import_cycles(import_graph) == set(
        audit_architecture.IMPORT_CYCLE_ALLOWLIST
    )


# ------------------------------------------------------------- synthetic: import cycles


def _baseline_cycle() -> frozenset[str]:
    return frozenset({"a", "b", "c"})


def test_import_cycle_guard_accepts_exactly_the_allowlisted_cycle() -> None:
    graph = {"a": {"b"}, "b": {"c"}, "c": {"a"}, "d": {"a"}}
    assert audit_architecture.import_cycle_errors(graph, frozenset({_baseline_cycle()})) == []


def test_import_cycle_guard_not_blinded_by_allowlisted_cycle() -> None:
    """A second cycle elsewhere must fail even though the allowlisted one exists."""
    graph = {
        "a": {"b"},
        "b": {"c"},
        "c": {"a"},
        "x": {"y"},
        "y": {"z"},
        "z": {"x"},
    }
    errors = audit_architecture.import_cycle_errors(graph, frozenset({_baseline_cycle()}))
    assert errors == ["import cycle: ['x', 'y', 'z']"]


def test_import_cycle_guard_detects_two_module_and_self_cycles() -> None:
    graph = {"a": {"b"}, "b": {"a"}, "s": {"s"}, "t": {"a"}}
    errors = audit_architecture.import_cycle_errors(graph, frozenset())
    assert sorted(errors) == ["import cycle: ['a', 'b']", "import cycle: ['s']"]


def test_import_cycle_guard_growing_baseline_cycle_fails() -> None:
    """Adding a module to the allowlisted SCC is new debt, not an accepted cycle."""
    graph = {"a": {"b"}, "b": {"c"}, "c": {"a", "d"}, "d": {"a"}}
    errors = audit_architecture.import_cycle_errors(graph, frozenset({_baseline_cycle()}))
    assert any(error.startswith("import cycle:") for error in errors)


def test_import_cycle_guard_forces_baseline_to_shrink() -> None:
    gone = audit_architecture.import_cycle_errors({"a": set()}, frozenset({_baseline_cycle()}))
    assert len(gone) == 1 and "stale import cycle allowlist entry" in gone[0]

    shrunk = audit_architecture.import_cycle_errors(
        {"a": {"b"}, "b": {"a"}, "c": set()}, frozenset({_baseline_cycle()})
    )
    assert len(shrunk) == 1 and "shrank" in shrunk[0]


def test_tarjan_matches_known_components_on_deep_chain() -> None:
    graph = {f"n{i}": {f"n{i + 1}"} for i in range(5000)}
    graph["n5000"] = {"n0"}
    components = audit_architecture.import_cycles(graph)
    assert len(components) == 1 and len(next(iter(components))) == 5001


# ------------------------------------------------------- synthetic: state mutation count


def _findings(source: str) -> dict[tuple[str, str], list[int]]:
    grouped: dict[tuple[str, str], list[int]] = {}
    for lineno, description in audit_architecture.mutation_findings(source):
        grouped.setdefault(("pkg/mod.py", description), []).append(lineno)
    return grouped


_ALLOWED_ONE = {("pkg/mod.py", "direct inst.players.pop()"): 1}


def test_state_mutation_guard_accepts_allowlisted_count() -> None:
    findings = _findings("def f(inst):\n    inst.players.pop(1)\n")
    assert audit_architecture.mutation_ratchet_errors(findings, _ALLOWED_ONE) == []


def test_state_mutation_guard_second_occurrence_in_allowlisted_file_fails() -> None:
    findings = _findings(
        "def f(inst):\n    inst.players.pop(1)\n\ndef g(inst):\n    inst.players.pop(2)\n"
    )
    errors = audit_architecture.mutation_ratchet_errors(findings, _ALLOWED_ONE)
    assert len(errors) == 1 and "observed 2 > allowed 1" in errors[0]


def test_state_mutation_guard_new_description_in_allowlisted_file_fails() -> None:
    findings = _findings("def f(inst):\n    inst.players.pop(1)\n    inst.log.append(1)\n")
    errors = audit_architecture.mutation_ratchet_errors(findings, _ALLOWED_ONE)
    assert len(errors) == 1 and "direct inst.log.append()" in errors[0]


def test_state_mutation_guard_forces_baseline_to_shrink() -> None:
    errors = audit_architecture.mutation_ratchet_errors({}, _ALLOWED_ONE)
    assert len(errors) == 1 and "stale state mutation allowlist entry" in errors[0]


# ------------------------------------------------------------- synthetic: service guard


def test_service_dependency_guard_flags_new_cross_domain_edge_and_stale_entry() -> None:
    caller = "src.webui.services.alpha"
    callee = "src.webui.services.beta"
    graph = {caller: {callee}, callee: set()}
    assert audit_architecture.service_dependency_errors(graph, frozenset({(caller, callee)})) == []
    assert audit_architecture.service_dependency_errors(graph, frozenset()) == [
        f"service -> service: {caller} imports {callee}"
    ]
    stale = audit_architecture.service_dependency_errors({caller: set()}, frozenset({(caller, callee)}))
    assert len(stale) == 1 and "stale service dependency allowlist entry" in stale[0]


def test_service_dependency_guard_allows_same_domain_assistant_splits() -> None:
    graph = {
        "src.webui.services.assistant_agent": {"src.webui.services.assistant_content"},
        "src.webui.services.assistant_content": set(),
    }
    assert audit_architecture.service_dependency_errors(graph, frozenset()) == []


def test_imports_expands_submodule_from_non_empty_package_module(tmp_path: Path) -> None:
    """``from src.webui.services import beta`` must yield the sibling-service edge."""
    alpha = _write(
        tmp_path,
        "src/webui/services/alpha.py",
        "from src.webui.services import beta\n",
    )
    _write(tmp_path, "src/webui/services/beta.py", "")
    modules = {"src.webui.services", "src.webui.services.alpha", "src.webui.services.beta"}
    imports = audit_architecture._imports(alpha, "src.webui.services.alpha", modules)
    assert imports == {"src.webui.services", "src.webui.services.beta"}


def test_imports_expands_submodule_from_relative_package_import(tmp_path: Path) -> None:
    """``from . import beta`` keeps working for the package-relative form."""
    alpha = _write(tmp_path, "src/webui/services/alpha.py", "from . import beta\n")
    _write(tmp_path, "src/webui/services/beta.py", "")
    modules = {"src.webui.services", "src.webui.services.alpha", "src.webui.services.beta"}
    imports = audit_architecture._imports(alpha, "src.webui.services.alpha", modules)
    assert imports == {"src.webui.services", "src.webui.services.beta"}


# ------------------------------------------------------------ synthetic: API handlers


def _write(root: Path, rel: str, source: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def test_api_audit_nested_handler_names_do_not_collide_across_files(tmp_path: Path) -> None:
    good = _write(
        tmp_path,
        "routes/good.py",
        "def register(app):\n"
        "    async def read(request):\n"
        '        return {"ok": True}\n'
        '    app.router.add_get("/api/good", read)\n',
    )
    bad = _write(
        tmp_path,
        "routes/bad.py",
        "def register(app):\n"
        "    async def read(request):\n"
        "        return request.rel_url\n"
        '    app.router.add_get("/api/bad", read)\n',
    )
    results = {
        route: marker
        for marker, _method, route, _handler in audit_api_contracts.audit_sources(
            [good, bad], tmp_path
        )
    }
    assert results == {"/api/good": "ok", "/api/bad": "review"}


def test_api_audit_nested_handler_names_resolve_by_scope_within_one_file(tmp_path: Path) -> None:
    routes = _write(
        tmp_path,
        "routes/both.py",
        "def register_a(app):\n"
        "    async def read(request):\n"
        '        return {"ok": True}\n'
        '    app.router.add_get("/api/a", read)\n'
        "\n"
        "def register_b(app):\n"
        "    async def read(request):\n"
        "        return request.rel_url\n"
        '    app.router.add_get("/api/b", read)\n',
    )
    results = {
        route: marker
        for marker, _method, route, _handler in audit_api_contracts.audit_sources(
            [routes], tmp_path
        )
    }
    assert results == {"/api/a": "ok", "/api/b": "review"}


def test_api_audit_follows_explicit_imports_only_into_audited_sources(tmp_path: Path) -> None:
    handlers = _write(
        tmp_path,
        "routes/handlers.py",
        'async def api_item(request):\n    return {"ok": True}\n',
    )
    registrar = _write(
        tmp_path,
        "routes/registrar.py",
        "from .handlers import api_item\n"
        "from helpers.unaudited import api_other\n"
        "\n"
        "def register(app):\n"
        '    app.router.add_get("/api/item", api_item)\n'
        '    app.router.add_get("/api/other", api_other)\n',
    )
    _write(
        tmp_path,
        "helpers/unaudited.py",
        'async def api_other(request):\n    return {"ok": True}\n',
    )
    results = {
        route: marker
        for marker, _method, route, _handler in audit_api_contracts.audit_sources(
            [registrar, handlers], tmp_path
        )
    }
    assert results == {"/api/item": "ok", "/api/other": "review"}


def test_api_audit_parses_multiline_route_registrations(tmp_path: Path) -> None:
    """Routes formatted across several lines must still be parsed and classified."""
    routes = _write(
        tmp_path,
        "routes/multiline.py",
        "def register(app):\n"
        "    async def read_ok(request):\n"
        '        return {"ok": True}\n'
        "    async def read_raw(request):\n"
        "        return request.rel_url\n"
        "    app.router.add_get(\n"
        '        "/api/good",\n'
        "        read_ok,\n"
        "    )\n"
        "    app.router.add_patch(\n"
        '        "/api/bad",\n'
        "        read_raw,\n"
        "    )\n"
        "    app.router.add_route(\n"
        '        "DELETE",\n'
        '        "/api/delete",\n'
        "        read_ok,\n"
        "    )\n",
    )
    parsed = audit_api_contracts.parse_routes_with_lines(routes.read_text(encoding="utf-8"))
    assert [(method, path, handler) for method, path, handler, _ in parsed] == [
        ("GET", "/api/good", "read_ok"),
        ("PATCH", "/api/bad", "read_raw"),
        ("DELETE", "/api/delete", "read_ok"),
    ]
    results = {
        route: marker
        for marker, _method, route, _handler in audit_api_contracts.audit_sources(
            [routes], tmp_path
        )
    }
    assert results == {"/api/good": "ok", "/api/bad": "review", "/api/delete": "ok"}


def test_api_audit_unknown_handler_fails_closed(tmp_path: Path) -> None:
    registrar = _write(
        tmp_path,
        "routes/registrar.py",
        'def register(app):\n    app.router.add_get("/api/ghost", missing_handler)\n',
    )
    results = audit_api_contracts.audit_sources([registrar], tmp_path)
    assert [marker for marker, *_ in results] == ["review"]
