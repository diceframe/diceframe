"""Minimal Advanced CoC 7e RulesetRuntime (Work Order 02).

Design boundaries (03-Architecture.md):
- Coexists with ``freeform_coc`` (which stays on ``core:legacy``) and D&D 2024.
- Delegates all d100 math and verdict ladders to ``src.engine.dice_rules_coc``
  and ``src.engine.check_verdict`` — never duplicates percentile math.
- Owns versioned ruleset state inside the ``ruleset_runtime`` slot and issues
  stable, branch-bound :func:`build_check_resolution_ref` receipts so
  downstream investigation modules can verify finalized outcomes without
  reading locale text or re-rolling dice.
- Never modifies investigation grants, scene progress, or other actors' views.
"""
from __future__ import annotations

import asyncio
import uuid
import weakref
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from src.adventures.graph_v2 import ADVENTURE_GRAPH_FORMAT_V2
from src.engine.dice_rules_coc import check_coc
from src.engine.game_state import GameState
from src.engine.legacy_game_projection import project_legacy_game_context
from src.engine.modules import checks, progression_state, ruleset_runtime
from src.rulesets.contracts import RulesetCapabilities

COC7_RUNTIME_ID = "coc7:advanced"
COC7_RUNTIME_VERSION = 1
COC7_CONTENT_VERSION = "coc7-advanced-1.0"
COC7_STATE_SCHEMA_VERSION = 1


class Coc7StateError(ValueError):
    """Fail-closed error for unsupported or corrupted Coc7AdvancedRuntime state."""


def _require_coc7_state(instance: Any) -> dict[str, Any]:
    """Validate binding and state schema before reading/writing ruleset state."""
    ruleset_runtime.require_writable(instance)
    ruleset_runtime.require_binding(instance, COC7_RUNTIME_ID)
    slot_state = ruleset_runtime.state(instance)
    schema = slot_state.get("state_schema_version")
    if schema != COC7_STATE_SCHEMA_VERSION:
        raise Coc7StateError(f"unsupported coc7 state_schema_version: {schema!r}")
    coc_state = slot_state.setdefault("coc7", {"resolutions": {}, "decisions": {}})
    if not isinstance(coc_state, dict):
        raise Coc7StateError("corrupted coc7 runtime state container")
    if not isinstance(coc_state.get("resolutions"), dict):
        coc_state["resolutions"] = {}
    if not isinstance(coc_state.get("decisions"), dict):
        coc_state["decisions"] = {}
    return coc_state


def _find_skill_entry(sheet: dict[str, Any], skill_key: str) -> dict[str, Any] | None:
    target = str(skill_key or "").strip().casefold()
    if not target:
        return None
    for entry in sheet.get("skills") or ():
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or "").strip().casefold()
        name = str(entry.get("name") or "").strip().casefold()
        if target in {key, name}:
            return entry
    return None


class Coc7AdvancedRuntime:
    """First-party Advanced CoC 7e runtime (Stage A minimal surface)."""

    runtime_id = COC7_RUNTIME_ID
    runtime_version = COC7_RUNTIME_VERSION
    capabilities = RulesetCapabilities(
        experience_profile="coc7_advanced",
        versioned_state=True,
        narrative_turns=True,
        adventure_formats=(ADVENTURE_GRAPH_FORMAT_V2,),
    )

    def __init__(self) -> None:
        self._decision_locks: dict[int, asyncio.Lock] = {}

    def _decision_lock(self, instance: Any) -> asyncio.Lock:
        key = id(instance)
        lock = self._decision_locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._decision_locks[key] = lock
            try:
                weakref.finalize(instance, self._decision_locks.pop, key, None)
            except TypeError:
                pass
        return lock

    def game_binding(self, rule: Any, locale: str = "en") -> dict[str, Any]:
        """VersionedStateRuntime binding identity (locale-independent)."""
        del locale
        rule_id = str(getattr(rule, "rule_id", "") or "coc7_advanced")
        return {
            "rule_id": rule_id,
            "runtime_id": self.runtime_id,
            "runtime_version": self.runtime_version,
            "content_version": COC7_CONTENT_VERSION,
            "state_schema_version": COC7_STATE_SCHEMA_VERSION,
        }

    def bind_game(self, instance: Any, rule: Any, locale: str = "en") -> dict[str, Any]:
        """Bind a fresh or matching game instance to coc7:advanced (fail closed on mismatch)."""
        ruleset_runtime.require_writable(instance)
        current_binding = ruleset_runtime.read_binding(instance)
        expected = ruleset_runtime.normalized_runtime_binding(self.game_binding(rule, locale))
        assert expected is not None
        if current_binding:
            if not ruleset_runtime.bindings_satisfied(current_binding, expected):
                raise ruleset_runtime.RulesetBindingError()
            _require_coc7_state(instance)
            return deepcopy(current_binding)
        ruleset_runtime.bind(instance, expected)
        _require_coc7_state(instance)
        return deepcopy(expected)

    def check_mode_policy(self, instance: Any, rule: Any, uid: str) -> dict[str, Any]:
        del rule, uid
        return {
            "kind": "coc_bonus_penalty",
            "context_id": f"round:{progression_state.round_value(instance)}",
            "scope": "narrative_round",
            "blocked_reason": "",
            "previews": [],
        }

    def describe_experience(self, rule: Any, locale: str) -> dict[str, Any]:
        del locale
        return {
            "profile": "coc7_advanced",
            "rule_id": str(getattr(rule, "rule_id", "") or "coc7_advanced"),
            "builder_mode": "legacy",
            "experimental": True,
        }

    def builder_choices(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]:
        del rule, draft
        raise NotImplementedError("Stage A uses preset or legacy character creation")

    def validate_character(self, rule: Any, draft: dict[str, Any]) -> list[str]:
        return list(rule.validate_character(draft)) if hasattr(rule, "validate_character") else []

    def derive_character(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]:
        del rule
        return deepcopy(draft)

    def finalize_character(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]:
        errors = self.validate_character(rule, draft)
        if errors:
            raise ValueError("; ".join(errors))
        return self.derive_character(rule, draft)

    def normalize_character_submission(
        self, rule: Any, character: dict[str, Any], locale: str = "",
    ) -> dict[str, Any]:
        del rule, locale
        return deepcopy(character)

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        del instance, actor_id
        return []

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
        del instance, intent
        return {"ok": False, "code": "UNSUPPORTED_INTENT", "error": "intent not supported in stage A"}

    def resolve_intent(self, instance: Any, intent: dict[str, Any], rng: Any) -> dict[str, Any]:
        del instance, intent, rng
        raise NotImplementedError("Stage A does not expose structured combat intents")

    def apply_event_batch(self, instance: Any, batch: dict[str, Any]) -> dict[str, Any]:
        """Apply an idempotent check-resolution event batch into the ruleset ledger."""
        coc_state = _require_coc7_state(instance)
        batch_id = str(batch.get("batch_id") or "").strip()
        if not batch_id:
            raise ValueError("event batch requires batch_id")
        ledger = ruleset_runtime.event_ledger(instance)
        if any(isinstance(item, dict) and item.get("batch_id") == batch_id for item in ledger):
            return {"ok": True, "already_applied": True, "batch_id": batch_id}
        resolution = batch.get("resolution")
        if isinstance(resolution, dict) and resolution.get("check_id"):
            coc_state["resolutions"][str(resolution["check_id"])] = deepcopy(resolution)
        ledger.append(deepcopy(batch))
        return {"ok": True, "already_applied": False, "batch_id": batch_id}

    def gameplay_view(
        self, instance: Any, viewer_id: str = "", viewer_is_gm: bool = False,
    ) -> dict[str, Any]:
        del viewer_id, viewer_is_gm
        if ruleset_runtime.bound_runtime_id(instance) != self.runtime_id:
            return {}
        return {
            "runtime_id": self.runtime_id,
            "runtime_version": self.runtime_version,
            "branch_epoch": checks.branch_epoch(instance),
        }

    def build_llm_view(self, instance: Any) -> dict[str, Any]:
        return project_legacy_game_context(instance)

    def project_legacy_character(self, character: dict[str, Any]) -> dict[str, Any]:
        return deepcopy(character)

    def migrate_state(self, payload: dict[str, Any], from_version: int) -> dict[str, Any]:
        if from_version != COC7_STATE_SCHEMA_VERSION:
            raise Coc7StateError(f"cannot migrate coc7 state from version {from_version!r}")
        return deepcopy(payload)

    # ---- Stage A authoritative check & post-roll decision API ----

    def stage_skill_check(
        self,
        instance: Any,
        rule: Any,
        *,
        actor_uid: str,
        skill_key: str,
        difficulty: str = "regular",
        roll_value: int | None = None,
        check_id: str = "",
        action_id: str = "",
        target_ref: str = "",
        label: str = "",
    ) -> dict[str, Any]:
        """Resolve an initial d100 skill check via core math and stage Luck/Push if needed."""
        from src.engine import check_decisions
        from src.engine.check_resolution import build_check_resolution_ref
        from src.engine.checks import resolve_check_request
        from src.engine.player_control import control_mode

        _require_coc7_state(instance)
        if instance.state != GameState.ACTIVE_JUDGMENT:
            raise ValueError("checks can only be staged during active judgment")
        if actor_uid not in instance.players:
            raise ValueError(f"unknown actor_uid: {actor_uid}")

        sheet = instance.get_character_sheet(actor_uid)
        skill_entry = _find_skill_entry(sheet, skill_key)
        skill_name = str(skill_entry.get("name") if skill_entry else skill_key)
        threshold = int(skill_entry.get("value", 20) if skill_entry else 20)
        if roll_value is None:
            rolled, _ = check_coc(threshold)
            actual_roll = int(rolled.natural)
        else:
            actual_roll = int(roll_value)
            if not 1 <= actual_roll <= 100:
                raise ValueError("d100 roll must be between 1 and 100")

        cid = str(check_id or "").strip() or f"coc7_{uuid.uuid4().hex[:16]}"
        clean_skill_key = str((skill_entry or {}).get("key") or skill_key).strip().casefold()
        action = {
            "user_id": actor_uid,
            "text": label or f"{skill_name} ({difficulty})",
            "selected_skill": skill_name,
            "dice_value": actual_roll,
            "dice_rolls": [actual_roll],
            "dice_system": "d100",
            "dice_roll_source": "system",
            "check_request": {
                "check_id": cid,
                "required": True,
                "actor_uid": actor_uid,
                "actor_name": instance.players[actor_uid].get("character_name") or actor_uid,
                "dice_system": "d100",
                "label": label or skill_name,
                "skill": skill_name,
                "attribute": "",
                "difficulty": difficulty,
                "advantage_mode": "",
                "kind": "check",
                "planner_source": "ai",
            },
        }
        resolved = resolve_check_request(instance, action, rule)
        if not resolved:
            raise RuntimeError("failed to resolve d100 check request")
        resolved["skill_key"] = clean_skill_key
        resolved["action_id"] = str(action_id or "").strip()
        resolved["target_ref"] = str(target_ref or "").strip()
        resolved["runtime_id"] = self.runtime_id
        if actor_uid in instance.players:
            resolved["actor_control"] = control_mode(instance, actor_uid)
        if resolved.get("luck_spend_available"):
            resolved["luck_decision"] = "pending"
        instance.record_check(resolved)
        check_decisions.prepare(instance, rule)
        instance.complete_round_check_preparation()

        stored = next(
            (c for c in checks.last_checks(instance) if c.get("check_id") == cid),
            resolved,
        )
        ref = build_check_resolution_ref(
            instance,
            stored,
            action_id=resolved["action_id"],
            target_ref=resolved["target_ref"],
        )
        if ref["finalized"]:
            self._record_final_resolution(instance, ref)
        return {"check": deepcopy(stored), "resolution": ref}

    async def decide_post_roll(
        self,
        instance: Any,
        rule: Any,
        *,
        check_id: str,
        actor_uid: str,
        decision: str,
        push_reason: str = "",
        push_consequence: str = "",
        reroll_value: int | None = None,
        allow_gm: bool = False,
    ) -> dict[str, Any]:
        """Atomically settle Luck or Push under ``instance._lock`` with single-effect idempotency.

        Supported decisions:
        - ``"spend_luck"``: spend exact Luck cost to upgrade failure to required difficulty.
        - ``"decline"``: decline both Luck and Push, finalizing the original failure.
        - ``"push_self"``: solo/GM-authorized push reroll with explicit reason & consequence.
        """
        if decision not in {"spend_luck", "decline", "push_self"}:
            raise ValueError(f"unsupported post-roll decision: {decision!r}")

        async with self._decision_lock(instance):
            return await self._decide_post_roll_serialized(
                instance,
                rule,
                check_id=check_id,
                actor_uid=actor_uid,
                decision=decision,
                push_reason=push_reason,
                push_consequence=push_consequence,
                reroll_value=reroll_value,
                allow_gm=allow_gm,
            )

    async def _decide_post_roll_serialized(
        self,
        instance: Any,
        rule: Any,
        *,
        check_id: str,
        actor_uid: str,
        decision: str,
        push_reason: str = "",
        push_consequence: str = "",
        reroll_value: int | None = None,
        allow_gm: bool = False,
    ) -> dict[str, Any]:
        from src.engine import check_decisions
        from src.engine.check_resolution import build_check_resolution_ref, is_check_finalized

        async with instance._lock:
            coc_state = _require_coc7_state(instance)
            target = next(
                (c for c in checks.last_checks(instance) if str(c.get("check_id") or "") == check_id),
                None,
            )
            if target is None:
                return {"ok": False, "code": "CHECK_NOT_FOUND"}
            owner_uid = str(target.get("actor_uid") or "")
            if actor_uid != owner_uid and not (allow_gm and actor_uid == instance.gm_uid):
                return {"ok": False, "code": "FORBIDDEN"}

            existing_decision = coc_state["decisions"].get(check_id)
            if isinstance(existing_decision, dict):
                existing_ref = coc_state["resolutions"].get(check_id)
                if existing_decision.get("decision") == decision:
                    return {
                        "ok": True,
                        "already_resolved": True,
                        "check": deepcopy(target),
                        "resolution": deepcopy(existing_ref),
                    }
                return {
                    "ok": False,
                    "code": "DECISION_ALREADY_RESOLVED",
                    "check": deepcopy(target),
                    "resolution": deepcopy(existing_ref),
                }

        # Execute the authoritative mutation through existing locked domain resolvers.
        if decision == "spend_luck":
            res = await instance.resolve_luck_decision(
                check_id, actor_uid, spend=True, rule=rule, allow_gm=allow_gm,
            )
            if not res.get("ok"):
                return {
                    "ok": False,
                    "code": res.get("code") or "LUCK_FAILED",
                    "error": res.get("error") or "",
                }
        elif decision == "decline":
            if str(target.get("luck_decision") or "") == "pending":
                res = await instance.resolve_luck_decision(
                    check_id, actor_uid, spend=False, rule=rule, allow_gm=allow_gm,
                )
                if not res.get("ok"):
                    return {
                        "ok": False,
                        "code": res.get("code") or "DECLINE_FAILED",
                        "error": res.get("error") or "",
                    }
            # Close Push under the same lock if still open.
            async with instance._lock:
                live = next(
                    (c for c in checks.last_checks(instance) if str(c.get("check_id") or "") == check_id),
                    None,
                )
                if live and isinstance(live.get("push"), dict) and live["push"].get("status") in check_decisions.OPEN:
                    check_decisions.change(
                        instance,
                        check_id,
                        owner_uid,
                        "decline",
                        run_id=instance.run_id,
                        round_number=progression_state.round_value(instance),
                        expected_revision=int(live["push"].get("revision") or 0),
                    )
        elif decision == "push_self":
            rng = (lambda: int(reroll_value)) if reroll_value is not None else None
            async with instance._lock:
                live = next(
                    (c for c in checks.last_checks(instance) if str(c.get("check_id") or "") == check_id),
                    None,
                )
                if live is None or not isinstance(live.get("push"), dict):
                    return {"ok": False, "code": "PUSH_UNAVAILABLE"}
                if live["push"].get("status") not in check_decisions.OPEN:
                    return {"ok": False, "code": "DECISION_ALREADY_RESOLVED"}
                check_decisions.change(
                    instance,
                    check_id,
                    actor_uid,
                    "self",
                    run_id=instance.run_id,
                    round_number=progression_state.round_value(instance),
                    expected_revision=int(live["push"].get("revision") or 0),
                    reason=push_reason,
                    consequence=push_consequence,
                    rng=rng,
                    viewer_is_gm=True,
                )

        async with instance._lock:
            coc_state = _require_coc7_state(instance)
            live = next(
                (c for c in checks.last_checks(instance) if str(c.get("check_id") or "") == check_id),
                None,
            )
            if live is None or not is_check_finalized(live):
                return {"ok": False, "code": "CHECK_NOT_FINALIZED"}
            ref = build_check_resolution_ref(
                instance,
                live,
                action_id=str(live.get("action_id") or ""),
                target_ref=str(live.get("target_ref") or ""),
            )
            coc_state["decisions"][check_id] = {
                "decision": decision,
                "actor_uid": actor_uid,
                "resolution_id": ref["resolution_id"],
                "resolved_at": datetime.now(timezone.utc).isoformat(),
            }
            self._record_final_resolution(instance, ref)
            return {
                "ok": True,
                "already_resolved": False,
                "check": deepcopy(live),
                "resolution": ref,
            }

    def _record_final_resolution(self, instance: Any, ref: dict[str, Any]) -> None:
        batch = {
            "batch_id": f"coc7:{ref['resolution_id']}",
            "kind": "check_finalized",
            "runtime_id": self.runtime_id,
            "resolution": deepcopy(ref),
            "at": datetime.now(timezone.utc).isoformat(),
        }
        self.apply_event_batch(instance, batch)

    def get_final_resolution(self, instance: Any, check_id: str) -> dict[str, Any] | None:
        """Return the finalized resolution ONLY if it is still valid for the live branch."""
        from src.engine.check_resolution import validate_resolution_for_instance

        coc_state = _require_coc7_state(instance)
        ref = coc_state["resolutions"].get(check_id)
        if not isinstance(ref, dict):
            return None
        valid, _reason = validate_resolution_for_instance(instance, ref)
        return deepcopy(ref) if valid else None
