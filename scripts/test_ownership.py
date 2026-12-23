"""Test-suite ownership manifest and boundary scanners.

Tests under ``tests/`` are partitioned into owners by ``tests/ownership.toml``.
The owner decides which CI suite runs a file: ``tests/conftest.py`` attaches
the ``ruleset_<owner>`` marker to every test item whose file belongs to a
ruleset owner; ``core``-owned files carry no marker and stay in the default
suite.

The scanners are deliberately syntax-based (AST for imports, manifest globs for
ownership) so that ownership follows real dependencies and one reviewable data
file, never filename conventions hidden inside pytest code.
"""

from __future__ import annotations

import ast
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

OWNERSHIP_RELATIVE_PATH = "tests/ownership.toml"
SCHEMA_VERSION = 1
DEFAULT_OWNER = "core"
DND2024_MODULE = "src.rulesets.dnd2024"

_OWNER_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
# Architecture tests inspect source code by design (they name concrete ruleset
# modules to enforce dependency direction); they are never ruleset-owned.
_ARCHITECTURE_TESTS_DIR = "architecture"


class OwnershipManifestError(ValueError):
    """Raised when tests/ownership.toml is missing or malformed."""


@dataclass(frozen=True)
class OwnerRule:
    name: str
    globs: tuple[str, ...]


@dataclass(frozen=True)
class OwnershipManifest:
    schema: int
    owners: tuple[OwnerRule, ...]

    @property
    def ruleset_owners(self) -> tuple[str, ...]:
        return tuple(rule.name for rule in self.owners if rule.name != DEFAULT_OWNER)


def marker_name(owner: str) -> str:
    """Return the pytest marker attached to items owned by ``owner``."""

    return f"ruleset_{owner}"


def load_ownership(root: Path) -> OwnershipManifest:
    """Load and validate ``tests/ownership.toml``; fail closed on any defect."""

    path = Path(root) / OWNERSHIP_RELATIVE_PATH
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise OwnershipManifestError(f"missing ownership manifest: {OWNERSHIP_RELATIVE_PATH}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise OwnershipManifestError(f"invalid TOML in {OWNERSHIP_RELATIVE_PATH}: {exc}") from exc

    if raw.get("schema") != SCHEMA_VERSION:
        raise OwnershipManifestError(
            f"{OWNERSHIP_RELATIVE_PATH}: schema must be {SCHEMA_VERSION}, got {raw.get('schema')!r}"
        )
    entries = raw.get("owners")
    if not isinstance(entries, list) or not entries:
        raise OwnershipManifestError(f"{OWNERSHIP_RELATIVE_PATH}: 'owners' must be a non-empty array of tables")

    seen_names: set[str] = set()
    rules: list[OwnerRule] = []
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict) or set(entry) - {"name", "globs"}:
            raise OwnershipManifestError(
                f"{OWNERSHIP_RELATIVE_PATH}: owners[{index}] must contain only 'name' and 'globs'"
            )
        name = entry.get("name")
        if not isinstance(name, str) or not _OWNER_NAME.match(name) or name == DEFAULT_OWNER:
            raise OwnershipManifestError(
                f"{OWNERSHIP_RELATIVE_PATH}: owners[{index}] has invalid name {name!r}"
            )
        if name in seen_names:
            raise OwnershipManifestError(f"{OWNERSHIP_RELATIVE_PATH}: duplicate owner {name!r}")
        seen_names.add(name)
        globs = entry.get("globs")
        if not isinstance(globs, list) or not globs or not all(isinstance(g, str) and g for g in globs):
            raise OwnershipManifestError(
                f"{OWNERSHIP_RELATIVE_PATH}: owner {name!r} must declare a non-empty list of glob strings"
            )
        rules.append(OwnerRule(name=name, globs=tuple(globs)))
    return OwnershipManifest(schema=SCHEMA_VERSION, owners=tuple(rules))


def classify_test_path(rel_path: str, manifest: OwnershipManifest) -> str:
    """Return the owner of a test file given its path relative to ``tests/``."""

    candidate = PurePosixPath(rel_path)
    for rule in manifest.owners:
        for glob in rule.globs:
            if candidate.match(glob):
                return rule.name
    return DEFAULT_OWNER


def relative_test_path(tests_root: Path, path: Path) -> str | None:
    """Return ``path`` relative to ``tests/`` as POSIX text, or None if outside."""

    try:
        return path.resolve().relative_to(tests_root.resolve()).as_posix()
    except ValueError:
        return None


def _imported_targets(tree: ast.Module) -> set[str]:
    """Every dotted module/name target reachable through static import syntax."""

    targets: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                targets.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                targets.add(node.module)
                for alias in node.names:
                    targets.add(f"{node.module}.{alias.name}")
            else:
                for alias in node.names:
                    targets.add(alias.name)
    return targets


def _imports_module(path: Path, module_prefix: str) -> bool:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        # Unparseable test modules already fail collection; never flake here.
        return False
    prefix = module_prefix + "."
    return any(target == module_prefix or target.startswith(prefix) for target in _imported_targets(tree))


def scan_test_ruleset_imports(root: Path, *, module_prefix: str = DND2024_MODULE) -> set[str]:
    """Repo-relative POSIX paths of tests importing a concrete ruleset module.

    Files under ``tests/architecture/`` are excluded: those tests scan source
    code by design and name ruleset modules to enforce dependency direction.
    """

    root_path = Path(root)
    tests_root = root_path / "tests"
    found: set[str] = set()
    for path in sorted(tests_root.rglob("*.py")):
        parts = path.relative_to(tests_root).parts
        if parts and parts[0] == _ARCHITECTURE_TESTS_DIR:
            continue
        if _imports_module(path, module_prefix):
            found.add(path.relative_to(root_path).as_posix())
    return found


def core_owned_rulesets_tests(root: Path, manifest: OwnershipManifest) -> set[str]:
    """Repo-relative paths of ``tests/rulesets`` files that fall through to core."""

    root_path = Path(root)
    tests_root = root_path / "tests"
    result: set[str] = set()
    for path in sorted((tests_root / "rulesets").rglob("*.py")):
        rel = path.relative_to(tests_root).as_posix()
        if classify_test_path(rel, manifest) == DEFAULT_OWNER:
            result.add(path.relative_to(root_path).as_posix())
    return result


def stale_owner_globs(root: Path, manifest: OwnershipManifest) -> tuple[str, ...]:
    """Declared globs that match no existing Python file under tests/."""

    tests_root = Path(root) / "tests"
    candidates = [path.relative_to(tests_root).as_posix() for path in tests_root.rglob("*.py")]
    stale: list[str] = []
    for rule in manifest.owners:
        for glob in rule.globs:
            if not any(PurePosixPath(candidate).match(glob) for candidate in candidates):
                stale.append(f"{rule.name}: {glob}")
    return tuple(stale)
