"""巡检 WebUI 路由与返回契约。

这个脚本不替代集成测试，只用于快速发现：
- 新增路由是否没有登记到契约清单
- handler 是否直接返回 404/原始数据，方便后续统一前端处理
"""

from __future__ import annotations

import ast
from pathlib import Path
from typing import NamedTuple


ROOT = Path(__file__).resolve().parents[1]
SERVER_PATH = ROOT / "web_server.py"
APPLICATION_PATH = ROOT / "src" / "webui" / "application.py"
ROUTES_DIR = ROOT / "src" / "webui" / "routes"
SOURCES = [SERVER_PATH, APPLICATION_PATH] + sorted(ROUTES_DIR.glob("*.py"))

DATA_ENDPOINTS = {
    "/api/games",
    "/api/games/{game_key}/characters",
    "/api/games/{game_key}/log",
    "/api/worlds",
    "/api/world-templates",
    "/api/lorebook/{world_id}",
    "/api/rules",
    "/api/rules/{rule_id}/character-schema",
    "/api/character-cards",
    "/api/config",
    "/api/image-generation",
    "/api/login-history",
    "/api/me",
    "/api/system/update/status",
    "/api/games/{game_key}/map",
    "/api/avatars/{asset_id}",
    "/api/games/{game_key}/avatars/{asset_id}",
    "/api/tts/profiles",
    "/api/tts/profiles/{profile_id}",
}

STREAM_ENDPOINTS = {
    "/api/games/{game_key}/stream",
    "/api/games/{game_key}/stream-action",
    "/api/games/{game_key}/sse",
}

BINARY_ENDPOINTS = {
    "/api/asr/test",
    "/api/games/{game_key}/transcription",
    "/api/tts/test",
    "/api/games/{game_key}/speech",
}


ROUTE_METHODS = frozenset({"get", "post", "put", "delete", "patch"})


def _route_registration(node: ast.Call) -> tuple[str | ast.expr, ast.expr, ast.expr] | None:
    """Return ``(method, path_expr, handler_expr)`` for a router registration call.

    Matches ``<app>.router.add_<verb>(...)`` and ``<app>.router.add_route(...)``.
    The method is a literal string for ``add_<verb>`` and the first argument
    expression for ``add_route``. Parsing the AST rather than a per-line regex
    keeps registrations that are formatted across several lines in scope.
    """
    func = node.func
    if not isinstance(func, ast.Attribute) or not isinstance(func.value, ast.Attribute):
        return None
    if func.value.attr != "router":
        return None
    if func.attr == "add_route":
        if len(node.args) < 3:
            return None
        return node.args[0], node.args[1], node.args[2]
    verb = func.attr.removeprefix("add_")
    if not func.attr.startswith("add_") or verb not in ROUTE_METHODS:
        return None
    if len(node.args) < 2:
        return None
    return verb.upper(), node.args[0], node.args[1]


def parse_routes_with_lines(source: str) -> list[tuple[str, str, str, int]]:
    """Parse route registrations, keeping the 1-based source line of each."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    routes: list[tuple[str, str, str, int]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        registration = _route_registration(node)
        if registration is None:
            continue
        method_node, path_node, handler_node = registration
        try:
            method = method_node if isinstance(method_node, str) else ast.literal_eval(method_node)
            path = ast.literal_eval(path_node)
        except (SyntaxError, TypeError, ValueError):
            continue
        if not isinstance(method, str) or not isinstance(path, str):
            continue
        handler = handler_node.id if isinstance(handler_node, ast.Name) else ast.unparse(handler_node)
        routes.append((method.upper(), path, handler, node.lineno))
    routes.sort(key=lambda route: (route[3], route[1], route[0]))
    return routes


def parse_routes(source: str) -> list[tuple[str, str, str]]:
    return [(method, path, handler) for method, path, handler, _ in parse_routes_with_lines(source)]


class FunctionInfo(NamedTuple):
    name: str
    start: int
    end: int
    parent: int | None
    body: str
    calls: frozenset[str]


def collect_functions(source: str) -> list[FunctionInfo]:
    """Collect every (nested) function of ONE source file with lexical parents."""
    tree = ast.parse(source)
    lines = source.splitlines()
    functions: list[FunctionInfo] = []

    def visit(node: ast.AST, parent: int | None) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.AsyncFunctionDef | ast.FunctionDef):
                index = len(functions)
                functions.append(
                    FunctionInfo(
                        name=child.name,
                        start=child.lineno,
                        end=child.end_lineno or child.lineno,
                        parent=parent,
                        body="\n".join(lines[child.lineno - 1: child.end_lineno]),
                        calls=frozenset(
                            call.func.id
                            for call in ast.walk(child)
                            if isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                        ),
                    )
                )
                visit(child, index)
            else:
                visit(child, parent)

    visit(tree, None)
    return functions


def resolve_function(functions: list[FunctionInfo], name: str, line: int) -> int | None:
    """Resolve ``name`` as Python would from ``line``: innermost enclosing scope outward.

    Handlers are looked up strictly inside the file that registered the route (or the
    module they are explicitly imported from), so a same-named nested handler in an
    unrelated route module can never be inherited.
    """
    enclosing = sorted(
        (index for index, fn in enumerate(functions) if fn.start <= line <= fn.end),
        key=lambda index: functions[index].end - functions[index].start,
    )
    for scope in [*enclosing, None]:
        for index, fn in enumerate(functions):
            if fn.name == name and fn.parent == scope:
                return index
    return None


class SourceIndex:
    """Per-file function tables plus explicit ``from x import y`` re-resolution."""

    MAX_IMPORT_DEPTH = 5

    def __init__(self, root: Path = ROOT, allowed: frozenset[Path] | None = None) -> None:
        self.root = root
        # Imports are only followed into the audited route sources: following helpers
        # into arbitrary modules would let unrelated ``"ok"``/``status=`` text mask
        # an unclassified route.
        self.allowed = allowed
        self._functions: dict[Path, list[FunctionInfo]] = {}
        self._imports: dict[Path, dict[str, tuple[Path, str]]] = {}

    def functions(self, path: Path) -> list[FunctionInfo]:
        if path not in self._functions:
            self._functions[path] = collect_functions(path.read_text(encoding="utf-8-sig"))
        return self._functions[path]

    def _module_file(self, dotted: str) -> Path | None:
        base = self.root.joinpath(*dotted.split("."))
        for candidate in (base.with_suffix(".py"), base / "__init__.py"):
            if candidate.is_file():
                return candidate
        return None

    def imports(self, path: Path) -> dict[str, tuple[Path, str]]:
        if path in self._imports:
            return self._imports[path]
        found: dict[str, tuple[Path, str]] = {}
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        package = list(path.relative_to(self.root).parent.parts)
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not node.module:
                continue
            if node.level:
                keep = len(package) - (node.level - 1)
                if keep < 0:
                    continue
                dotted = ".".join([*package[:keep], node.module])
            else:
                dotted = node.module
            target = self._module_file(dotted)
            if target is None or (self.allowed is not None and target not in self.allowed):
                continue
            for alias in node.names:
                found[alias.asname or alias.name] = (target, alias.name)
        self._imports[path] = found
        return found

    def resolve(
        self, path: Path, name: str, line: int | None, depth: int = 0
    ) -> tuple[Path, int] | None:
        functions = self.functions(path)
        index = resolve_function(functions, name, line) if line is not None else None
        if index is None:
            index = next(
                (i for i, fn in enumerate(functions) if fn.name == name and fn.parent is None),
                None,
            )
        if index is not None:
            return path, index
        imported = self.imports(path).get(name)
        if imported is not None and depth < self.MAX_IMPORT_DEPTH:
            target, original = imported
            return self.resolve(target, original, None, depth + 1)
        return None

    def expanded_body(self, path: Path, handler: str, line: int) -> str:
        """Include local helper bodies reached by a route handler.

        Route modules deliberately keep parsing/status logic in bounded helper
        functions. Looking only at the one-line wrapper produces false review
        failures even though the request is delegated through the same contract.
        """
        first = self.resolve(path, handler, line)
        pending = [first] if first is not None else []
        seen: set[tuple[Path, int]] = set()
        bodies: list[str] = []
        while pending:
            file, index = pending.pop()
            if (file, index) in seen:
                continue
            seen.add((file, index))
            fn = self.functions(file)[index]
            bodies.append(fn.body)
            for call in fn.calls:
                target = self.resolve(file, call, fn.start)
                if target is not None and target not in seen:
                    pending.append(target)
        return "\n".join(bodies)


def classify(path: str, handler: str, body: str) -> str:
    has_ok = '"ok"' in body or "'ok'" in body
    has_error = '"error"' in body or "'error'" in body
    has_status = "status=" in body
    if path in DATA_ENDPOINTS:
        return "data"
    if path in STREAM_ENDPOINTS:
        return "stream"
    if path in BINARY_ENDPOINTS:
        return "binary"
    if (
        handler.startswith("dependencies.")
        or "_get_api(request)." in body
        or "api.resolve_payment(" in body
        or "request.app[" in body
    ):
        return "delegated"
    if path.startswith("/api/") and not (has_ok or has_error or has_status):
        return "review"
    return "ok"


def audit_sources(
    sources: list[Path], root: Path = ROOT
) -> list[tuple[str, str, str, str]]:
    """Classify every route registered in ``sources``; handlers resolve per file."""
    index = SourceIndex(root, frozenset(sources))
    results: list[tuple[str, str, str, str]] = []
    for source_path in sources:
        source = source_path.read_text(encoding="utf-8-sig")
        for method, route, handler, line in parse_routes_with_lines(source):
            body = index.expanded_body(source_path, handler, line)
            results.append((classify(route, handler, body), method, route, handler))
    return results


def main() -> int:
    print("API route contract audit:")
    review_routes: list[tuple[str, str, str, str]] = []
    for marker, method, path, handler in audit_sources(SOURCES):
        if marker == "review":
            review_routes.append((marker, method, path, handler))
        print(f"  - [{marker}] {method:6} {path} -> {handler}")
    if review_routes:
        print(f"API route contract audit failed: {len(review_routes)} unclassified route(s)")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
