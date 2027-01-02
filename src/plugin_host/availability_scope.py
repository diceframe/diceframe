"""Availability scope for installed packages (B05).

A plugin can be installed as a **candidate for explicit new games only**
(``explicit_games_only``) instead of joining the legacy global environment
(``global``, the default for every existing and newly installed package):

- Old games' global paths must never consume an explicit-only package:
  module catalogs, plugin adventure sources, and the content-pack lock's
  drift/stamp domain all skip it, so enabling it for a future new game
  cannot make an old save read-only nor change what an old save can parse.
- Only **isolatable** package shapes may opt in during this phase: static
  ``content-pack``s in ``catalog`` delivery mode.  Anything that executes
  (entrypoint, mechanics contributions) or ships legacy delivery semantics
  cannot be isolated from the old environment yet, so the scope change is
  rejected with a concrete explanation before it can do any harm.
- Disabled packages stay non-executable regardless of scope; the scope flag
  never turns a disabled package into a loadable one.
- The store is host-owned persistence (one JSON file under the host data
  dir); removing the package deletes its record.
"""
from __future__ import annotations

import json
import logging
import os
import tempfile
from threading import Lock
from pathlib import Path
from typing import Any

from src.localization.messages import t

_NS = "plugin_host.availability_scope"

AVAILABILITY_GLOBAL = "global"
AVAILABILITY_EXPLICIT_GAMES_ONLY = "explicit_games_only"
SCOPES = (AVAILABILITY_GLOBAL, AVAILABILITY_EXPLICIT_GAMES_ONLY)


def validate_scope_change(manifest: Any, scope: str) -> None:
    """Raise ValueError with a concrete explanation for non-isolatable shapes."""

    if scope not in SCOPES:
        raise ValueError(t(f"{_NS}.scope_unknown", scope=str(scope)))
    if scope == AVAILABILITY_GLOBAL:
        return
    manifest = dict(manifest or {})
    if str(manifest.get("plugin_type") or "") != "content-pack":
        raise ValueError(t(f"{_NS}.requires_content_pack", plugin_type=str(manifest.get("plugin_type") or "")))
    if str(manifest.get("content_delivery_mode") or "") != "catalog":
        raise ValueError(t(f"{_NS}.requires_catalog_delivery", delivery_mode=str(manifest.get("content_delivery_mode") or "")))
    for entry in manifest.get("declared_contributions") or ():
        if isinstance(entry, dict) and entry.get("kind") == "mechanics":
            raise ValueError(t(f"{_NS}.mechanics_not_isolatable"))
    if manifest.get("entrypoint"):
        raise ValueError(t(f"{_NS}.entrypoint_not_isolatable"))


class AvailabilityScopeStore:
    """Host-owned, restart-persistent {plugin_id: scope} record."""

    def __init__(self, path: Path) -> None:
        self._path = Path(path)
        self._scopes: dict[str, str] = {}
        self._lock = Lock()
        self._invalid = False
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or any(not key or val not in SCOPES for key, val in raw.items()):
                raise ValueError("invalid availability scopes")
            self._scopes = raw
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError):
            self._invalid = True
            logging.getLogger(__name__).exception("Cannot load availability scopes at %s", self._path)

    def _save(self, updated: dict[str, str]) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=self._path.parent, mode="w", encoding="utf-8", delete=False,
        ) as stream:
            temporary = Path(stream.name)
            try:
                json.dump(updated, stream, sort_keys=True, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            except OSError:
                stream.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(self._path)
        finally:
            temporary.unlink(missing_ok=True)
        self._scopes = updated

    def scope_of(self, plugin_id: str) -> str:
        if self._invalid:
            return AVAILABILITY_EXPLICIT_GAMES_ONLY
        return self._scopes.get(str(plugin_id or ""), AVAILABILITY_GLOBAL)

    def set_scope(self, plugin_id: str, scope: str, *, manifest: Any) -> None:
        if self._invalid:
            raise ValueError(t(f"{_NS}.store_unavailable"))
        validate_scope_change(manifest, scope)
        pid = str(plugin_id or "")
        if not pid:
            raise ValueError(t(f"{_NS}.plugin_id_required"))
        with self._lock:
            updated = self._scopes.copy()
            if scope == AVAILABILITY_GLOBAL:
                updated.pop(pid, None)
            else:
                updated[pid] = scope
            self._save(updated)

    def forget(self, plugin_id: str) -> None:
        with self._lock:
            updated = self._scopes.copy()
            if updated.pop(str(plugin_id or ""), None) is not None:
                self._save(updated)

    def all_scopes(self) -> dict[str, str]:
        return dict(self._scopes)


def runtime_in_global_scope(runtime: Any, store: Any) -> bool:
    """True when the runtime participates in the legacy global environment."""

    if store is None:
        return True
    pid = str((getattr(runtime, "manifest", None) or {}).get("id") or "")
    return store.scope_of(pid) == AVAILABILITY_GLOBAL


__all__ = [
    "AVAILABILITY_EXPLICIT_GAMES_ONLY",
    "AVAILABILITY_GLOBAL",
    "AvailabilityScopeStore",
    "SCOPES",
    "runtime_in_global_scope",
    "validate_scope_change",
]
