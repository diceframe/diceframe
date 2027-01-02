"""Explicit creation confirmation & pair preparation (C04).

Pure orchestration around already-verified seams; never imports sibling WebUI
services (dependencies are injected by the composition root) and never touches
an instance, world, book, or save file.  ``prepare`` is strictly read-only:
it recomputes the preview from LIVE inventory, verifies the client-supplied
``selection_revision`` against the recomputed one, diffs against the server's
stored revision snapshot on mismatch, re-checks selected package lock entries,
validates explicit card references against the closure, and builds the matched
``(module_selection, content_pack_lock)`` pair via the engine builder.

Creation is OFF by default (``DICEFRAME_MODULE_SELECTION_CREATE`` or injected
gate).  Turning the gate off never relaxes C03's protection of existing saves.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
import dataclasses
import hashlib
import json
import os
from typing import Any

from src.content_modules.refs import ContentRefError, collect_content_refs
from src.engine.module_state import ModuleStateError
import src.engine.modules.content_pack_lock as lock_mod
import src.engine.modules.module_selection as sel_mod
from src.localization.messages import t

_NS = "webui.services.module_selection_creation"
ENV_GATE = "DICEFRAME_MODULE_SELECTION_CREATE"
MAX_REQUEST_ID_CHARS = 128
MAX_REVISION_CHARS = 256


def explicit_module_selection_enabled() -> bool:
    """Default gate reader: closed unless the server env flag opts in."""

    return str(os.getenv(ENV_GATE, "") or "").strip().lower() in {"1", "true", "yes", "on"}


def failure(error_code: str, message_key: str, **extra: Any) -> dict[str, Any]:
    return {
        "ok": False,
        "error_code": error_code,
        "error": t(f"{_NS}.{message_key}"),
        **extra,
    }


def request_fingerprint(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(dict(payload), sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _selected_map(payload: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    raw_rows = payload.get("selected")
    rows: list[Any] = raw_rows if isinstance(raw_rows, list) else []
    return {str(r["id"]): r for r in rows if isinstance(r, Mapping) and r.get("id")}


def revision_diffs(before: Mapping[str, Any] | None, after: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Structured diffs between a stored preview payload and the live one."""

    if not isinstance(before, Mapping):
        return [{"change": "revision_not_recorded"}]
    diffs: list[dict[str, Any]] = []
    for key, code in (
        ("rule_id", "rule_changed"), ("world_id", "world_changed"),
        ("world_digest", "world_content_changed"),
        ("runtime", "runtime_changed"), ("adventure", "adventure_changed"),
        ("permissions_revision", "permissions_changed"), ("blockers", "blockers_changed"),
    ):
        if before.get(key) != after.get(key):
            diffs.append({"change": code})
    old_sel, new_sel = _selected_map(before), _selected_map(after)
    for pid in sorted(set(old_sel) | set(new_sel)):
        old_row, new_row = old_sel.get(pid), new_sel.get(pid)
        if old_row is not None and new_row is None:
            diffs.append({"id": pid, "change": "not_selected"})
        elif old_row is None and new_row is not None:
            diffs.append({"id": pid, "change": "newly_selected", "version": str(new_row.get("version") or "")})
        elif old_row is not None and new_row is not None:
            if old_row.get("version") != new_row.get("version"):
                diffs.append({
                    "id": pid, "change": "version_changed",
                    "expected_version": str(old_row.get("version") or ""),
                    "actual_version": str(new_row.get("version") or ""),
                })
            elif old_row.get("digest") != new_row.get("digest"):
                diffs.append({
                    "id": pid, "change": "digest_changed",
                    "expected_version": str(new_row.get("version") or ""),
                })
            elif old_row.get("reason") != new_row.get("reason") or old_row.get("required_by") != new_row.get("required_by"):
                diffs.append({"id": pid, "change": "closure_reason_changed"})
    return diffs or [{"change": "selection_revision_mismatch"}]


class ExplicitSelectionCoordinator:
    """Server-side explicit creation port consumed by lifecycle & WebAPI."""

    def __init__(
        self,
        *,
        preview_dependencies: Any,
        preview_fn: Callable[..., dict[str, Any]],
        entries_for_scope: Callable[[set[str], str], dict[str, dict[str, str]]],
        gate: Callable[[], bool] | None = None,
        world_digest_of: Callable[[str], str] | None = None,
        adventure_entry_of: Callable[[str, Mapping[str, Any]], dict[str, Any]] | None = None,
    ) -> None:
        self._preview_deps = preview_dependencies
        self._preview_fn = preview_fn
        self._entries_for_scope = entries_for_scope
        self._gate = gate
        self._world_digest_of = world_digest_of
        self._adventure_entry_of = adventure_entry_of
        self._preview_overrides: Callable[[], Mapping[str, Any]] | None = None

    @property
    def preview_dependencies(self) -> Any:
        return self._preview_deps

    def set_preview_overrides(self, provider: Callable[[], Mapping[str, Any]] | None) -> None:
        """Bind late-bound WebAPI lookup hooks (tests swap rule loader/registry)."""

        self._preview_overrides = provider

    def gate_enabled(self) -> bool:
        return bool((self._gate or explicit_module_selection_enabled)())

    def preview(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        deps = self._preview_deps
        if self._preview_overrides is not None:
            overrides = {
                key: value for key, value in dict(self._preview_overrides()).items()
                if key in {"load_rule", "ruleset_registry", "resolve_adventure_binding", "get_runtimes"}
            }
            deps = dataclasses.replace(self._preview_deps, **overrides)
        result = self._preview_fn(
            deps,
            rule_id=str(payload.get("rule_id") or ""),
            language=str(payload.get("language") or ""),
            world_id=str(payload.get("world_id") or ""),
            adventure_id=str(payload.get("adventure_id") or ""),
            adventure_source_kind=str(payload.get("adventure_source_kind") or ""),
            adventure_source_id=str(payload.get("adventure_source_id") or ""),
            module_selection=payload.get("module_selection"),
            viewer_is_gm=bool(payload.get("viewer_is_gm")),
        )
        if isinstance(result, dict) and result.get("ok") is True:
            result = {**result, "explicit_create_enabled": self.gate_enabled()}
        return result

    def _diffs_against_stored(self, client_revision: str, current_payload: Mapping[str, Any]) -> list[dict[str, Any]]:
        store = getattr(self._preview_deps, "revision_store", None)
        before = store.get(client_revision) if store is not None else None
        return revision_diffs(before, current_payload)

    def prepare(
        self,
        *,
        rule_id: str,
        language: str,
        world_id: str,
        adventure_id: str,
        adventure_source_kind: str,
        adventure_source_id: str,
        module_selection: Any,
        selection_revision: Any,
        players: Sequence[Any] | None = None,
        default_source: str = "",
    ) -> dict[str, Any]:
        if not isinstance(selection_revision, str) or not selection_revision.strip() or len(selection_revision) > MAX_REVISION_CHARS:
            return failure("MODULE_SELECTION_INVALID", "selection_invalid")
        pv = self.preview({
            "rule_id": rule_id, "language": language, "world_id": world_id,
            "adventure_id": adventure_id, "adventure_source_kind": adventure_source_kind,
            "adventure_source_id": adventure_source_id, "module_selection": module_selection,
            "viewer_is_gm": False,
        })
        if not pv.get("ok"):
            return failure(
                "MODULE_SELECTION_INVALID", "selection_invalid",
                detail_code=str(pv.get("error_code") or ""),
            )
        if selection_revision != pv.get("selection_revision"):
            after_payload = self._current_full_payload(pv)
            diffs = self._diffs_against_stored(selection_revision, after_payload)
            return failure(
                "MODULE_SELECTION_STALE", "selection_stale",
                diffs=diffs,
                selection_revision=pv.get("selection_revision"),
                keep_draft=True,
                requires_reconfirmation=True,
            )
        if not pv.get("can_continue"):
            return failure(
                "MODULE_SELECTION_BLOCKED", "selection_blocked",
                blockers=pv.get("blockers", []), keep_draft=True,
            )

        rt_id = str((pv.get("resolved_runtime") or {}).get("id") or "")
        rt_version = int((pv.get("resolved_runtime") or {}).get("version") or 1)
        ordered = list(pv.get("ordered_modules") or [])
        pids = {str(row["id"]) for row in ordered}

        # Explicit v2 module/plugin references in submitted characters must land inside the closure.
        for card in players or ():
            if not isinstance(card, Mapping):
                continue
            try:
                refs = collect_content_refs(card, default_source=default_source or f"world:{world_id}")
            except ContentRefError:
                return failure("MODULE_SELECTION_INVALID", "selection_invalid")
            for ref in refs:
                if ref.source_kind in {"module", "plugin"} and ref.source_id not in pids:
                    return failure(
                        "MODULE_SELECTION_REFERENCE_OUTSIDE_SCOPE",
                        "selection_reference_outside_scope",
                        reference=f"{ref.source_kind}:{ref.source_id}",
                        keep_draft=True,
                    )

        try:
            entries = self._entries_for_scope(set(pids), rt_id) or {}
        except Exception:
            entries = {}
        if not isinstance(entries, Mapping) or not pids or set(entries) != pids:
            diffs = [
                {"id": pid, "change": "not_enabled"}
                for pid in sorted(pids - {str(k) for k in entries})
            ] or [{"change": "selection_unrepresentable"}]
            return failure("MODULE_SELECTION_BLOCKED", "selection_blocked", diffs=diffs, keep_draft=True)

        requested_raw = module_selection.get("requested") if isinstance(module_selection, Mapping) else []
        requested = [str(v) for v in (requested_raw or [])]
        try:
            slots = sel_mod.build_explicit_slots(
                runtime_id=rt_id, requested=requested, closure=ordered, packages=entries,
            )
        except (ModuleStateError, ValueError, TypeError):
            return failure("MODULE_SELECTION_UNREPRESENTABLE", "selection_unrepresentable")

        store = getattr(self._preview_deps, "revision_store", None)
        recorded = store.get(str(pv.get("selection_revision") or "")) if store is not None else None
        if isinstance(recorded, Mapping) and "world_digest" in recorded:
            fingerprints = {
                "world_digest": str(recorded.get("world_digest") or ""),
                "adventure": dict(recorded.get("adventure") or {}),
            }
        else:
            binding: Mapping[str, Any] = {}
            if adventure_id:
                try:
                    rt_obj = self._preview_deps.ruleset_registry.resolve(rt_id)
                    binding = self._preview_deps.resolve_adventure_binding(
                        adventure_id, rt_obj, world_id, language,
                        adventure_source_kind, adventure_source_id, rule_id,
                    ) or {}
                except Exception:
                    binding = {}
            fingerprints = self._fingerprints_for_binding(world_id, adventure_id, binding)

        return {
            "ok": True,
            "slots": slots,
            "runtime_id": rt_id,
            "runtime_version": rt_version,
            "requested": sorted(set(requested)),
            "package_ids": sorted(pids),
            "ordered_modules": ordered,
            "fingerprints": fingerprints,
        }

    def _world_digest(self, world_id: str) -> str:
        return str(self._world_digest_of(world_id)) if self._world_digest_of is not None else ""

    def _adventure_entry(self, adventure_id: str, binding: Mapping[str, Any]) -> dict[str, Any]:
        if self._adventure_entry_of is not None:
            return dict(self._adventure_entry_of(adventure_id, binding))
        return {"id": str(adventure_id or binding.get("adventure_id") or "")}

    def _fingerprints_for_binding(
        self, world_id: str, adventure_id: str, binding: Mapping[str, Any],
    ) -> dict[str, Any]:
        return {
            "world_digest": self._world_digest(world_id),
            "adventure": self._adventure_entry(adventure_id, binding),
        }

    def verify_materialization_inputs(
        self, expected: Mapping[str, Any], *, world_id: str, adventure_id: str,
        adventure_binding: Mapping[str, Any],
    ) -> list[dict[str, Any]]:
        """Close the prepare->materialize TOCTOU window on world & adventure identity."""

        expected = expected if isinstance(expected, Mapping) else {}
        current = self._fingerprints_for_binding(world_id, adventure_id, adventure_binding)
        diffs: list[dict[str, Any]] = []
        if expected.get("world_digest", "") != current["world_digest"]:
            diffs.append({"change": "world_content_changed"})
        if expected.get("adventure") != current["adventure"]:
            diffs.append({"change": "adventure_changed"})
        return diffs

    @staticmethod
    def record_digest(prepared: Mapping[str, Any]) -> str:
        return str(prepared["slots"][sel_mod.MODULE_NAME]["record_digest"])

    def install_pair(self, instance: Any, slots: Mapping[str, Any]) -> bool:
        """Install the matched pair on the unpublished candidate; True on verified success."""

        try:
            sel_mod.install_explicit_slots(instance, dict(slots))
            installed = sel_mod.inspect_selection(instance)
            return bool(installed["mode"] == sel_mod.MODE_EXPLICIT and not installed["locked"])
        except Exception:
            return False

    def verify_pair_before_commit(self, instance: Any) -> dict[str, Any]:
        sel_now = sel_mod.inspect_selection(instance)
        lock_now = lock_mod.evaluate(instance)
        if sel_now["mode"] != sel_mod.MODE_EXPLICIT or sel_now["locked"] or lock_now["locked"]:
            return {"ok": False, "diffs": list(lock_now.get("diffs") or [])}
        return {"ok": True}

    def _current_full_payload(self, pv: Mapping[str, Any]) -> dict[str, Any]:
        # The store already recorded the exact revision_payload shape of this preview.
        store = getattr(self._preview_deps, "revision_store", None)
        if store is not None:
            recorded = store.get(str(pv.get("selection_revision") or ""))
            if isinstance(recorded, dict):
                return recorded
        return {
            "rule_id": "", "runtime": pv.get("resolved_runtime"), "world_id": "",
            "adventure": pv.get("adventure"),
            "selected": [
                {"id": row["id"], "version": row.get("version"), "digest": "", "reason": row.get("reason")}
                for row in pv.get("ordered_modules", [])
            ],
            "blockers": pv.get("blockers", []),
        }
