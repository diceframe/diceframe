"""Semantic digest for ruleset-runtime plugins used by the save lock.

The save lock must notice changes to rule semantics (runtime entrypoint
scripts, declared ``semantic_files``, ruleset catalogs and contributed rule
templates) without locking a save for README or locale edits.  The whole
directory fingerprint used for adapter lifecycle reuse is deliberately not
reused here: it also hashes documentation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable, Mapping

MAX_SEMANTIC_FILES = 512
MAX_SEMANTIC_BYTES = 64 * 1024 * 1024
_DOC_SUFFIXES = (".md", ".markdown")
_DIGEST_CACHE: dict[tuple[Any, ...], str] = {}


class RuntimeLockError(ValueError):
    """A runtime's semantic file set is invalid or unreadable (fail closed)."""


def clear_digest_cache() -> None:
    _DIGEST_CACHE.clear()


def _is_non_semantic(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    name = parts[-1].casefold()
    return (
        any(part.casefold() == "locales" for part in parts)
        or name.endswith(_DOC_SUFFIXES)
        or name.startswith("readme")
    )


def _resolve_inside(root: Path, path: Path, label: str) -> tuple[str, Path]:
    if path.is_symlink():
        raise RuntimeLockError(f"{label} must not be a symlink")
    try:
        resolved = path.resolve()
        rel = resolved.relative_to(root).as_posix()
    except (OSError, ValueError) as exc:
        raise RuntimeLockError(f"{label} escapes the plugin directory") from exc
    if not resolved.is_file():
        raise RuntimeLockError(f"{label} is missing")
    return rel, resolved


def _entrypoint_relpaths(root: Path, entrypoint: Any) -> list[str]:
    if not isinstance(entrypoint, list):
        return []
    out: list[str] = []
    for raw in entrypoint:
        if not isinstance(raw, str):
            continue
        token = raw.strip()
        if not token or token in {"{python}", "{plugin_dir}"}:
            continue
        if token.startswith("{plugin_dir}/") or token.startswith("{plugin_dir}\\"):
            token = token[len("{plugin_dir}") + 1:]
        elif token.startswith("{plugin_dir}"):
            continue
        if token.startswith("/") or (len(token) > 1 and token[1] == ":"):
            candidate = Path(token)
            if candidate.is_symlink():
                raise RuntimeLockError("ruleset runtime entrypoint must not be a symlink")
            try:
                resolved = candidate.resolve()
                rel = resolved.relative_to(root).as_posix()
            except (OSError, ValueError):
                continue  # host interpreter path, not part of the package
            if resolved.is_file():
                out.append(rel)
            continue
        rel = token.replace("\\", "/")
        if any(part == ".." for part in rel.split("/")):
            continue
        path = root / rel
        if not path.exists():
            continue  # bare command name on PATH, e.g. "node"
        resolved_rel, _resolved = _resolve_inside(
            root, path, "ruleset runtime entrypoint",
        )
        out.append(resolved_rel)
    return out


def _expand_semantic_files(root: Path, patterns: list[str]) -> list[str]:
    out: list[str] = []
    for pattern in patterns:
        try:
            matches = sorted(root.glob(pattern))
        except (OSError, ValueError) as exc:
            raise RuntimeLockError(
                f"invalid ruleset_runtime.semantic_files pattern: {pattern}"
            ) from exc
        added = 0
        for match in matches:
            if match.is_symlink():
                raise RuntimeLockError("ruleset runtime semantic file must not be a symlink")
            candidates = sorted(match.rglob("*")) if match.is_dir() else [match]
            for path in candidates:
                if path.is_symlink():
                    raise RuntimeLockError("ruleset runtime semantic file must not be a symlink")
                if not path.is_file():
                    continue
                rel, _resolved = _resolve_inside(
                    root, path, "ruleset runtime semantic file",
                )
                if _is_non_semantic(rel):
                    continue
                out.append(rel)
                added += 1
        if added == 0:
            raise RuntimeLockError(
                f"ruleset_runtime.semantic_files pattern matched no semantic files: {pattern}"
            )
    return out


def _collect_runtime_files(
    runtime: Any,
    manifest: Mapping[str, Any],
    declaration: Mapping[str, Any],
    base_files: Iterable[tuple[str, Path]],
) -> tuple[Path, list[tuple[str, Path]]]:
    root_raw = getattr(runtime, "directory", None)
    if not root_raw:
        raise RuntimeLockError("ruleset runtime directory is unavailable")
    try:
        root = Path(root_raw).resolve()
    except OSError as exc:
        raise RuntimeLockError("ruleset runtime directory is unavailable") from exc
    if not root.is_dir():
        raise RuntimeLockError("ruleset runtime directory is unavailable")

    by_rel: dict[str, Path] = {}
    for _rel, path in base_files or ():
        resolved_rel, resolved = _resolve_inside(
            root, Path(path), "ruleset runtime semantic file",
        )
        if not _is_non_semantic(resolved_rel):
            by_rel[resolved_rel] = resolved
    for rel in _entrypoint_relpaths(root, manifest.get("entrypoint")):
        if not _is_non_semantic(rel):
            by_rel[rel] = (root / rel).resolve()
    for rel in _expand_semantic_files(root, list(declaration.get("semantic_files") or [])):
        by_rel[rel] = (root / rel).resolve()
    return root, sorted(by_rel.items())


def runtime_semantic_digest(
    runtime: Any,
    *,
    manifest: Mapping[str, Any] | None = None,
    declaration: Mapping[str, Any] | None = None,
    base_files: Iterable[tuple[str, Path]] = (),
) -> str:
    """Digest rule semantics of a ruleset-runtime plugin, ignoring docs/locales."""

    m = dict(manifest if manifest is not None else (getattr(runtime, "manifest", None) or {}))
    if declaration is None:
        from src.plugin_host.requirements import parse_ruleset_runtime_declaration

        declaration = parse_ruleset_runtime_declaration(m)
    decl = dict(declaration)
    root, files = _collect_runtime_files(runtime, m, decl, base_files)
    if len(files) > MAX_SEMANTIC_FILES:
        raise RuntimeLockError(
            f"ruleset runtime has too many semantic files (max {MAX_SEMANTIC_FILES})"
        )
    entrypoint = m.get("entrypoint")
    entrypoint_list = [str(item) for item in entrypoint] if isinstance(entrypoint, list) else []
    capabilities = dict(decl.get("capabilities") or {})
    capability_signature = json.dumps(capabilities, sort_keys=True, separators=(",", ":"))
    stat_sig: list[tuple[str, int, int]] = []
    total_bytes = 0
    for rel, path in files:
        try:
            st = path.stat()
        except OSError as exc:
            raise RuntimeLockError(f"ruleset runtime semantic file is unreadable: {rel}") from exc
        total_bytes += int(st.st_size)
        stat_sig.append((rel, st.st_mtime_ns, st.st_size))
    if total_bytes > MAX_SEMANTIC_BYTES:
        raise RuntimeLockError("ruleset runtime semantic files are too large")
    key = (
        str(root), str(m.get("version") or ""), decl.get("runtime_version"),
        decl.get("contract_version"), capability_signature, tuple(entrypoint_list), tuple(stat_sig),
    )
    cached = _DIGEST_CACHE.get(key)
    if cached is not None:
        return cached
    rows: list[list[str]] = []
    for rel, path in files:
        try:
            rows.append([rel, hashlib.sha256(path.read_bytes()).hexdigest()])
        except OSError as exc:
            raise RuntimeLockError(f"ruleset runtime semantic file is unreadable: {rel}") from exc
    payload = {
        "version": str(m.get("version") or ""),
        "runtime_version": decl.get("runtime_version"),
        "contract_version": decl.get("contract_version"),
        "capabilities": capabilities,
        "entrypoint": entrypoint_list,
        "files": rows,
    }
    raw = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    if len(_DIGEST_CACHE) > 512:
        _DIGEST_CACHE.clear()
    _DIGEST_CACHE[key] = digest
    return digest
