"""Server-side builder contexts (C02).

Every character-creation call (choices / validate / derive / finalize /
ability rerolls) resolves content through ONE server-authoritative context
instead of trusting the client draft:

- ``open`` resolves a creation intent exactly like the preview does (same
  resolver, same blockers) and stores the resulting allowed-package set with
  the owner that opened it.  The client only ever holds the opaque
  ``context_id`` and the ``selection_revision``;
- every later call re-checks, per call: the context exists, the authorized
  subject matches, it has not expired, and the environment still matches the
  revision (package version/semantic digest).  Any mismatch fails with a
  stable code and the DIFFS — the draft stays client-side and repairable,
  nothing is auto-migrated;
- the store is bounded (max contexts, TTL) and server-side only: a stale or
  foreign context can never compose content for another user's view.
"""
from __future__ import annotations

import hashlib
import secrets
import time
from collections.abc import Callable, Mapping
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any

from src.content_modules.snapshot import canonical_record_bytes
from src.localization.messages import t

_NS = "webui.services.builder_context"

MAX_CONTEXTS = 64
TTL_NS = 30 * 60 * 1_000_000_000  # 30 minutes


@dataclass(frozen=True)
class BuilderContext:
    context_id: str
    owner: str
    rule_id: str
    allowed_package_ids: tuple[str, ...]
    selection_revision: str
    packages_digest: str
    created_ns: int
    last_used_ns: int
    packages_entries: dict[str, dict[str, str]] = field(default_factory=dict)


def _packages_digest(entries: dict[str, dict[str, str]]) -> str:
    return "sha256:" + hashlib.sha256(
        canonical_record_bytes(dict(entries)),
    ).hexdigest()


class BuilderContextError(ValueError):
    def __init__(self, code: str, **params: Any) -> None:
        self.code = code
        self.params = params
        self.diffs: list[dict[str, Any]] = []
        super().__init__(t(f"{_NS}.{code}", **params))


class BuilderContextStore:
    """Bounded server-side registry of open builder contexts."""

    def __init__(self, *, max_contexts: int = MAX_CONTEXTS, ttl_ns: int = TTL_NS) -> None:
        self._contexts: "OrderedDict[str, BuilderContext]" = OrderedDict()
        self._max = max_contexts
        self._ttl = ttl_ns

    def open(
        self,
        *,
        owner: str,
        rule_id: str,
        allowed_package_ids: tuple[str, ...],
        selection_revision: str,
        packages_entries: dict[str, dict[str, str]],
    ) -> BuilderContext:
        now = time.monotonic_ns()
        self._evict_expired(now)
        while len(self._contexts) >= self._max:
            self._contexts.popitem(last=False)
        context_id = f"bctx_{secrets.token_urlsafe(16)}"
        baseline = {pid: dict(entry) for pid, entry in packages_entries.items() if pid in set(allowed_package_ids)}
        record = BuilderContext(
            context_id=context_id,
            owner=str(owner or ""),
            rule_id=str(rule_id or ""),
            allowed_package_ids=tuple(allowed_package_ids),
            selection_revision=str(selection_revision or ""),
            packages_digest=_packages_digest(baseline),
            created_ns=now,
            last_used_ns=now,
            packages_entries=baseline,
        )
        self._contexts[context_id] = record
        return record

    def resolve(
        self,
        context_id: str,
        owner: str,
        *,
        packages_entries_now: dict[str, dict[str, str]],
        rule_id: str = "",
    ) -> BuilderContext:
        """Authorize and re-check one context; raises BuilderContextError."""
        now = time.monotonic_ns()
        self._evict_expired(now)
        record = self._contexts.get(str(context_id or ""))
        if record is None:
            raise BuilderContextError("context_not_found")
        if record.owner != str(owner or ""):
            raise BuilderContextError("context_owner_mismatch")
        if str(rule_id or "") and record.rule_id != str(rule_id or ""):
            raise BuilderContextError("context_rule_mismatch")
        if now - record.last_used_ns > self._ttl:
            self._contexts.pop(record.context_id, None)
            raise BuilderContextError("context_expired")
        current_entries = {
            pid: entry for pid, entry in packages_entries_now.items()
            if pid in set(record.allowed_package_ids)
        }
        current = _packages_digest(current_entries)
        if current != record.packages_digest:
            diffs: list[dict[str, Any]] = []
            for pid in record.allowed_package_ids:
                baseline = record.packages_entries.get(pid)
                now_entry = current_entries.get(pid)
                if baseline is not None and now_entry is None:
                    diffs.append({"id": pid, "change": "not_enabled", "expected_version": baseline["version"]})
                elif baseline is None and now_entry is not None:
                    diffs.append({"id": pid, "change": "newly_enabled", "actual_version": now_entry["version"]})
                elif baseline is not None and now_entry is not None:
                    if now_entry["version"] != baseline["version"]:
                        diffs.append({"id": pid, "change": "version_changed", "expected_version": baseline["version"], "actual_version": now_entry["version"]})
                    elif now_entry["digest"] != baseline["digest"]:
                        diffs.append({"id": pid, "change": "digest_changed", "expected_version": baseline["version"]})
            error = BuilderContextError("context_stale")
            error.diffs = diffs
            raise error
        touched = BuilderContext(
            context_id=record.context_id, owner=record.owner, rule_id=record.rule_id,
            allowed_package_ids=record.allowed_package_ids,
            selection_revision=record.selection_revision,
            packages_digest=record.packages_digest,
            created_ns=record.created_ns, last_used_ns=now,
            packages_entries=record.packages_entries,
        )
        self._contexts[record.context_id] = touched
        return touched

    def peek(self, context_id: str) -> BuilderContext | None:
        return self._contexts.get(str(context_id or ""))

    def _evict_expired(self, now: int) -> None:
        for cid in [cid for cid, rec in self._contexts.items() if now - rec.last_used_ns > self._ttl]:
            self._contexts.pop(cid, None)


def _stored_entry(entries: dict[str, dict[str, str]], pid: str) -> dict[str, str] | None:
    return entries.get(pid)


def allowed_packages_entries(
    get_runtimes: Callable[[], Any],
    allowed_ids: tuple[str, ...] = (),
    *,
    digest_of: Callable[[Any], str],
) -> dict[str, dict[str, str]]:
    """Current (version, semantic digest) entries; empty ids = every package.

    Disabled/failed runtimes are SKIPPED entirely so that disabling a package
    flips the context digest (the re-check then reports ``not_enabled``).
    ``digest_of`` is injected by the caller (the composition root already
    owns the rule-semantic digest implementation); this module must not
    import sibling services (architecture audit guard).
    """

    def _enabled(runtime: Any) -> bool:
        if str(getattr(runtime, "status", "") or "") in {"disabled", "failed"}:
            return False
        config = getattr(runtime, "config", None)
        return not (isinstance(config, Mapping) and config.get("enabled") is False)

    entries: dict[str, dict[str, str]] = {}
    for runtime in get_runtimes() or ():
        manifest = getattr(runtime, "manifest", None) or {}
        pid = str(manifest.get("id") or "")
        if not pid or (allowed_ids and pid not in allowed_ids):
            continue
        if not _enabled(runtime):
            continue
        entries[pid] = {
            "version": str(manifest.get("version") or ""),
            "digest": digest_of(runtime),
        }
    return entries


class BuilderContextRejected(Exception):
    """Carries a ready-to-serialize payload for a rejected builder context."""

    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        super().__init__(str(payload.get("error_code") or "builder_context_rejected"))


class BuilderContextCoordinator:
    """WebAPI-facing builder context & availability-scope coordinator (C02/C04).

    Pure delegation over injected callables only — never imports sibling WebUI
    services (architecture audit guard).  Preview identity is shared with the
    explicit-creation coordinator via the injected ``preview`` callable.
    """

    def __init__(
        self,
        *,
        store: BuilderContextStore,
        preview: Callable[[dict[str, Any]], dict[str, Any]],
        get_runtimes: Callable[[], Any],
        digest_of: Callable[[Any], str],
        plugin_host: Callable[[], Any],
        refresh_sources: Callable[[], Any],
    ) -> None:
        self._store = store
        self._preview = preview
        self._get_runtimes = get_runtimes
        self._digest_of = digest_of
        self._plugin_host = plugin_host
        self._refresh_sources = refresh_sources

    def entries(self, allowed_ids: tuple[str, ...] = ()) -> dict[str, dict[str, str]]:
        return allowed_packages_entries(self._get_runtimes, allowed_ids, digest_of=self._digest_of)

    def open(self, payload: dict[str, Any]) -> dict[str, Any]:
        owner = str(payload.get("owner_uid") or "")
        preview = self._preview({**payload, "viewer_is_gm": False})
        if not preview.get("ok"):
            return preview
        if not preview.get("can_continue"):
            return {
                "ok": False,
                "error_code": "builder_context_blockers",
                "error": t(f"{_NS}.context_blockers"),
                "blockers": preview.get("blockers", []),
            }
        allowed = tuple(row["id"] for row in preview.get("ordered_modules", []))
        record = self._store.open(
            owner=owner,
            rule_id=str(payload.get("rule_id") or ""),
            allowed_package_ids=allowed,
            selection_revision=str(preview.get("selection_revision") or ""),
            packages_entries=self.entries(allowed),
        )
        return {
            "ok": True,
            "context_id": record.context_id,
            "selection_revision": record.selection_revision,
            "ordered_modules": preview.get("ordered_modules", []),
            "resolved_runtime": preview.get("resolved_runtime"),
        }

    def resolve(self, draft: dict[str, Any], owner_uid: str = "", rule_id: str = "") -> Any:
        context_id = str(draft.get("context_id") or "") if isinstance(draft, Mapping) else ""
        if not context_id:
            return None
        try:
            return self._store.resolve(
                context_id,
                owner_uid,
                packages_entries_now=self.entries(),
                rule_id=str(rule_id or ""),
            )
        except BuilderContextError as exc:
            payload: dict[str, Any] = {
                "ok": False, "error_code": exc.code, "error": str(exc), "keep_draft": True,
            }
            if exc.diffs:
                payload["diffs"] = exc.diffs
            raise BuilderContextRejected(payload) from exc

    def set_availability_scope(self, plugin_id: str, scope: str) -> dict[str, Any]:
        host = self._plugin_host()
        if host is None:
            return {"ok": False, "error_code": "plugin_host_disabled"}
        try:
            resolved = host.set_availability_scope(plugin_id, scope)
        except ValueError as exc:
            return {"ok": False, "error_code": "availability_scope_rejected", "error": str(exc)}
        self._refresh_sources()
        return {"ok": True, "plugin_id": plugin_id, "availability_scope": resolved}


__all__ = [
    "BuilderContext",
    "BuilderContextCoordinator",
    "BuilderContextError",
    "BuilderContextRejected",
    "BuilderContextStore",
    "allowed_packages_entries",
    "MAX_CONTEXTS",
]
