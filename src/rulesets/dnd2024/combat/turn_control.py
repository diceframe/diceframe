"""D&D 2024 bridge between combat decision points and generic turn control.

Only ordinary enemy turns (explicit actor kind ``enemy``) participate in the
encounter control plane. Player seats keep ``player_control`` ownership, and
unmigrated windows (pending decisions, legendary windows) are never gated by
normal-turn sessions. Pure projections never write ``instance.modules``.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

from src.engine import decision_control as dc
from src.engine import turn_control as generic_tc
from src.engine.modules import ruleset_runtime
from src.rulesets.dnd2024.combat.primitives import CombatIntentError, actor_kind

_K_TYPE = "type"
_K_ACTOR = "actor_id"
_K_SESSION = "session_id"
_K_REVISION = "combat_revision"
_K_EPOCH = "controller_epoch"
_K_TARGET = "target_id"
_K_TARGETS = "target_ids"
_K_WEAPON = "weapon_ref"
_K_ATTACK = "attack_id"
_K_SPELL = "spell_ref"
_K_SLOT = "slot_level"
_K_DIST = "distance"
_K_CELL = "target_cell"
_K_DIR = "direction_deg"
_K_AREA = "area_origin"
_K_CAP = "capability_id"
_K_CHOICE = "choice_id"
_K_IDIGEST = "intent_digest"
_K_IDEM = "idempotency_key"

_WINDOW_INTENT_TYPES = frozenset({
    "decision.resolve", "legendary_action", "legendary_action.skip",
})

_MECHANICS_KEYS: tuple[str, ...] = (
    _K_TYPE, _K_ACTOR, _K_TARGET, _K_TARGETS, _K_WEAPON, _K_ATTACK,
    _K_SPELL, _K_SLOT, _K_DIST, _K_CELL, _K_DIR, _K_AREA, _K_CAP,
)

_BASIC_TURN_ACTIONS: tuple[str, ...] = (
    "end_turn", "dodge", "disengage", "dash", "hide",
)

_TURN_CONTROLLED_INTENT_TYPES = frozenset({
    "attack", "move", *_BASIC_TURN_ACTIONS,
})

TURN_CONTROL_ACTIONS: tuple[str, ...] = (
    "takeover", "restore_for_turn", "restore_persistent",
)
TURN_CHOICES_SCOPE = "b04_turn_catalog"

_MAX_TURN_CANDIDATES = 256


class TurnControlRefusal(CombatIntentError):
    """Normal-turn control fence refusal carrying a stable machine code."""


def encounter_scope_id(instance: Any) -> str:
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    explicit = str(combat.get("encounter_instance_id") or "")
    if explicit:
        return explicit
    for row in ruleset_runtime.event_ledger(instance):
        if isinstance(row, Mapping) and str(row.get("intent_type") or "") == "combat.start":
            return str(row.get("batch_id") or "")
    return ""


def is_managed_enemy_actor(instance: Any, actor_ref: str) -> bool:
    """Explicit enemy-kind membership check (not ``not actor_ref.startswith(player)``)."""

    kind, raw_id = actor_kind(str(actor_ref or ""))
    if kind != "enemy" or not raw_id:
        return False
    combat = ruleset_runtime.read_state(instance).get("combat") or {}
    return raw_id in (combat.get("enemies") or {})


def _combat_read(instance: Any) -> dict[str, Any]:
    return ruleset_runtime.read_state(instance).get("combat") or {}


def _stable_normal_point(engine: Any, combat: Mapping[str, Any]) -> bool:
    if combat.get("status") != "active":
        return False
    if combat.get("pending_decisions") or combat.get("legendary_window"):
        return False
    try:
        engine._current_actor(dict(combat))
    except CombatIntentError:
        return False
    return True


def _version_of(instance: Any) -> int:
    return int(ruleset_runtime.read_state(instance).get("version", 0) or 0)


def _mode_fingerprint(parts: Mapping[str, Any]) -> str:
    raw = json.dumps(dict(parts), sort_keys=True, ensure_ascii=True)
    return "tc1:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, separators=(",", ":"), default=str,
    )


def _mechanics_payload(intent: Mapping[str, Any]) -> dict[str, Any]:
    """Whitelisted mechanics fields that bind a choice to an intent."""

    return {
        key: deepcopy(intent.get(key))
        for key in _MECHANICS_KEYS
        if intent.get(key) is not None
    }


def _payload_digest(intent: Mapping[str, Any]) -> str:
    raw = _canonical_json(_mechanics_payload(intent))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _candidate_payloads(engine: Any, instance: Any, actor_id: str) -> list[dict[str, Any]]:
    # available_intents keys its GM branch off gm_uid; querying with the enemy
    # actor id returns the non-GM communication-only view.  Query as the host GM
    # and expand concrete actions/attacks for this turn's actor only.
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    options = engine.available_intents(instance, gm_uid) if gm_uid else []
    payloads: list[dict[str, Any]] = []
    for row in options:
        if not isinstance(row, Mapping) or row.get(_K_ACTOR) != actor_id:
            continue
        row_type = row.get(_K_TYPE)
        if row_type == "attack":
            weapons = [
                weapon for weapon in (row.get("weapons") or [])
                if isinstance(weapon, Mapping)
            ]
            targets = sorted(
                (
                    str(target.get("actor_id"))
                    for target in (row.get("targets") or [])
                    if isinstance(target, Mapping) and target.get("actor_id")
                    and not target.get("is_dead")
                ),
            )
            attack_ids = sorted(
                {
                    str(
                        weapon.get(_K_ATTACK) or weapon.get("id")
                        or weapon.get(_K_WEAPON) or ""
                    )
                    for weapon in weapons
                }
                - {""},
            )
            for attack_id in attack_ids:
                for target_id in targets:
                    payloads.append({
                        _K_TYPE: "attack",
                        _K_ACTOR: actor_id,
                        _K_ATTACK: attack_id,
                        _K_TARGET: target_id,
                    })
        elif row_type in _BASIC_TURN_ACTIONS:
            payloads.append({_K_TYPE: str(row_type), _K_ACTOR: actor_id})
        elif row_type == "move" and not any(p.get(_K_TYPE) == "move" for p in payloads):
            payloads.extend(_move_candidate_payloads(engine, instance, actor_id))
    return payloads


def _move_candidate_payloads(
    engine: Any, instance: Any, actor_id: str,
) -> list[dict[str, Any]]:
    combat = _combat_read(instance)
    if str(combat.get("position_mode") or "") == "grid":
        projection = engine._reachable_projection(instance, combat, actor_id) or {}
        cells = projection.get("cells") or {}
        moves: list[dict[str, Any]] = []
        for key in sorted(cells, key=str):
            try:
                sx, sy = str(key).split(",", 1)
                cell = {"x": int(sx), "y": int(sy)}
            except (ValueError, TypeError):
                continue
            moves.append({_K_TYPE: "move", _K_ACTOR: actor_id, _K_CELL: cell})
        return moves
    economy = combat.get("economy") or {}
    budget = int(economy.get("movement", 0) or 0)
    if budget <= 0:
        return []
    distances = {step * 5 for step in range(1, budget // 5 + 1)} | {budget}
    out: list[dict[str, Any]] = []
    for value in sorted(distances):
        out.append({_K_TYPE: "move", _K_ACTOR: actor_id, _K_DIST: value})
        out.append({_K_TYPE: "move", _K_ACTOR: actor_id, _K_DIST: -value})
    return out


def _catalog(
    instance: Any, engine: Any, actor_id: str, version: int,
) -> dict[str, Any]:
    """Rebuild the server-authoritative normal-turn candidate set (derived).

    Scope contract (B04): enemy attack choices (``attack_id`` + ``target_id``),
    validated basic turn actions (``end_turn``/``dodge``/``disengage``/``dash``/
    ``hide``) and reachable ``move`` destinations, capped at 256. Non-move
    choices sort first so movement cells never evict attacks or basic actions;
    spells remain a C01 handoff and are refused ``choice_not_in_set`` here.
    """

    scope = encounter_scope_id(instance)
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    control = generic_tc.read_control(instance, scope) if scope else None
    active = control.get("active_session") if isinstance(control, Mapping) else None
    fence_fields: dict[str, Any] = {}
    if isinstance(active, Mapping) and active.get("session_id"):
        fence_fields = {
            _K_SESSION: str(active["session_id"]),
            _K_REVISION: version,
            _K_EPOCH: active.get("controller_epoch") or (
                control.get("controller_epoch") if isinstance(control, Mapping) else 1
            ),
        }

    deduped: dict[str, dict[str, Any]] = {}
    raw_payloads = sorted(
        _candidate_payloads(engine, instance, actor_id),
        key=lambda p: (0 if p.get(_K_TYPE) != "move" else 1, _canonical_json(p)),
    )
    for payload in raw_payloads:
        key = _canonical_json(payload)
        if key in deduped:
            continue
        probe = {
            "intent_id": f"tc-probe-{version}-{len(deduped)}",
            "expected_version": version,
            "submitted_by": gm_uid or "gm",
            **payload,
            **fence_fields,
        }
        verdict = engine.validate_intent(instance, probe)
        if not isinstance(verdict, Mapping) or verdict.get("ok") is not True:
            continue
        digest = _payload_digest(payload)
        choice_id = f"ic_{digest[:16]}"
        deduped[key] = {
            _K_CHOICE: choice_id,
            _K_IDIGEST: digest,
            "intent": payload,
        }
        if len(deduped) >= _MAX_TURN_CANDIDATES:
            break

    items = sorted(deduped.values(), key=lambda item: str(item[_K_CHOICE]))
    digest_lines = "\n".join(
        f"{item[_K_CHOICE]}:{item[_K_IDIGEST]}" for item in items
    )
    set_digest = hashlib.sha256(digest_lines.encode("utf-8")).hexdigest()
    members = {str(item[_K_CHOICE]): str(item[_K_IDIGEST]) for item in items}
    return {
        "id": f"{scope}:{actor_id}:{version}:{set_digest[:12]}",
        "digest": set_digest,
        "count": len(items),
        "choices": members,
        "items": items,
    }


def _public_choice_set(catalog: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "id": str(catalog["id"]),
        "digest": str(catalog["digest"]),
        "count": int(catalog["count"]),
        "choices": dict(catalog.get("choices") or {}),
    }


def legal_turn_choices(instance: Any, engine: Any) -> list[dict[str, Any]]:
    """Derived legal candidates for the current turn (pure read, not stored)."""

    scope = encounter_scope_id(instance)
    control = generic_tc.read_control(instance, scope) if scope else None
    combat = _combat_read(instance)
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        current_actor = ""
    if not current_actor:
        return []
    catalog = _catalog(instance, engine, current_actor, _version_of(instance))
    return [
        {
            _K_CHOICE: item[_K_CHOICE],
            _K_IDIGEST: item[_K_IDIGEST],
            **deepcopy(item["intent"]),
        }
        for item in catalog["items"]
    ]


def _retain_override_actors(
    combat: Mapping[str, Any], current_actor: str,
) -> set[str]:
    """Living scheduled enemy refs plus the current actor (prunes dead future holds)."""

    retain: set[str] = {current_actor} if current_actor else set()
    refs = [str(ref) for ref in (combat.get("initiative") or [])]
    for row in combat.get("turn_slots") or []:
        if isinstance(row, Mapping) and row.get("actor_id"):
            refs.append(str(row["actor_id"]))
    enemies = combat.get("enemies") or {}
    if not isinstance(enemies, Mapping):
        return retain
    for ref in refs:
        kind, raw_id = actor_kind(ref)
        if kind != "enemy" or raw_id not in enemies:
            continue
        row = enemies.get(raw_id)
        hp = row.get("hp", 0) if isinstance(row, Mapping) else 0
        dead = bool(row.get("dead")) if isinstance(row, Mapping) else True
        if isinstance(hp, (int, float)) and hp > 0 and not dead:
            retain.add(ref)
    return retain


def sync_instance(
    instance: Any, engine: Any, *, receipt_ref: str | None = None,
) -> None:
    """Materialise or reconcile the waiting session on the given instance."""

    scope = encounter_scope_id(instance)
    if not scope or generic_tc.read_entry(instance, scope) is None:
        return
    combat = _combat_read(instance)
    if combat.get("status") != "active":
        generic_tc.sync_waiting_session(
            instance,
            scope_id=scope,
            current_actor_ref="",
            stable_normal_point=False,
            managed_actor=False,
            combat_revision=_version_of(instance),
            legal_choice_set={"id": f"{scope}:ended", "digest": "0" * 64, "count": 0},
            decision_ref="dnd2024.actor_turn",
            receipt_ref=receipt_ref,
            retain_override_actors=set(),
        )
        return
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        return
    stable = _stable_normal_point(engine, combat)
    managed = is_managed_enemy_actor(instance, current_actor)
    version = _version_of(instance)
    legal_choice_set: Mapping[str, Any] | Callable[[], Mapping[str, Any]] = (
        (lambda: _catalog_public(instance, engine, current_actor, version))
        if (stable and managed)
        else {"id": f"{scope}:{version}:inactive", "digest": "0" * 64, "count": 0}
    )
    generic_tc.sync_waiting_session(
        instance,
        scope_id=scope,
        current_actor_ref=current_actor,
        stable_normal_point=stable,
        managed_actor=managed,
        combat_revision=version,
        legal_choice_set=legal_choice_set,
        decision_ref="dnd2024.actor_turn",
        receipt_ref=receipt_ref,
        retain_override_actors=_retain_override_actors(combat, current_actor),
    )


def _catalog_public(
    instance: Any, engine: Any, actor_id: str, version: int,
) -> dict[str, Any]:
    catalog = _catalog(instance, engine, actor_id, version)
    return {
        "id": str(catalog["id"]),
        "digest": str(catalog["digest"]),
        "count": int(catalog["count"]),
    }


def controlled_actor_context(
    instance: Any, engine: Any, *,
    viewer_is_authorized: bool,
    outcome_receipt: Any = None,
) -> dict[str, Any]:
    scope = encounter_scope_id(instance)
    combat = _combat_read(instance)
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        current_actor = ""
    stable = _stable_normal_point(engine, combat)
    managed = is_managed_enemy_actor(instance, current_actor) if current_actor else False
    return generic_tc.controlled_actor_context(
        instance,
        scope_id=scope,
        current_actor_ref=current_actor,
        combat_revision=_version_of(instance),
        stable_normal_point=stable,
        managed_actor=managed,
        viewer_is_authorized=viewer_is_authorized is True,
        outcome_receipt=outcome_receipt,
    )


def _require_b01_mode(mode: str) -> None:
    if mode not in {"human", "rules_auto"}:
        raise CombatIntentError(
            "mode is not enabled in the B01 basic turn stage", code="mode_not_supported",
        )


def configure_enemy_mode(
    instance: Any, engine: Any, *, actor_ref: str, mode: str,
) -> dict[str, Any]:
    """Explicit test-fixture / admin entry point to set an enemy's control mode."""

    _require_b01_mode(mode)
    if not is_managed_enemy_actor(instance, actor_ref):
        raise CombatIntentError("actor is not an encounter enemy", code="actor_domain_violation")
    scope = encounter_scope_id(instance)
    if not scope:
        raise CombatIntentError("no active encounter", code="no_active_encounter")
    generic_tc.configure_actor_mode(
        instance,
        scope_id=scope,
        actor_ref=actor_ref,
        mode=mode,
        run_id=str(getattr(instance, "run_id", "") or ""),
        config_fingerprint=_mode_fingerprint({"scope": scope, "actor": actor_ref, "mode": mode}),
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def set_encounter_default_mode(
    instance: Any, engine: Any, *, mode: str,
) -> dict[str, Any]:
    _require_b01_mode(mode)
    scope = encounter_scope_id(instance)
    if not scope:
        raise CombatIntentError("no active encounter", code="no_active_encounter")
    generic_tc.set_default_mode(
        instance,
        scope_id=scope,
        mode=mode,
        run_id=str(getattr(instance, "run_id", "") or ""),
        config_fingerprint=_mode_fingerprint({"scope": scope, "default": mode}),
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def _enemy_is_actionable(instance: Any, actor_ref: str) -> bool:
    _, raw_id = actor_kind(str(actor_ref or ""))
    enemies = _combat_read(instance).get("enemies") or {}
    row = enemies.get(raw_id) if isinstance(enemies, Mapping) else None
    if not isinstance(row, Mapping):
        return False
    hp = row.get("hp", 0)
    if row.get("dead") or (isinstance(hp, (int, float)) and hp <= 0):
        return False
    return True


def takeover_enemy(
    instance: Any, engine: Any, *, actor_ref: str, mode: str = "human",
) -> dict[str, Any]:
    """Temporary decision-point takeover (B01/B02 support human/rules_auto)."""

    _require_b01_mode(mode)
    if not is_managed_enemy_actor(instance, actor_ref):
        raise CombatIntentError("actor is not an encounter enemy", code="actor_domain_violation")
    if not _enemy_is_actionable(instance, actor_ref):
        raise CombatIntentError("actor is not actionable", code="actor_not_actionable")
    scope = encounter_scope_id(instance)
    generic_tc.takeover_actor(
        instance, scope_id=scope, actor_ref=actor_ref, mode=mode,
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def restore_enemy_for_turn(
    instance: Any, engine: Any, *, actor_ref: str,
) -> dict[str, Any]:
    """Give the current human enemy's remaining actions to rules_auto (this turn only)."""

    combat = _combat_read(instance)
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        current_actor = ""
    if not current_actor or actor_ref != current_actor:
        raise CombatIntentError(
            "actor is not the current turn actor", code="actor_not_current",
        )
    if not is_managed_enemy_actor(instance, actor_ref):
        raise CombatIntentError("actor is not an encounter enemy", code="actor_domain_violation")
    # Writes only a temporary decision_overrides entry: persistent actor_overrides
    # stay untouched and the temporary hold is pruned when the turn hands off.
    return takeover_enemy(instance, engine, actor_ref=actor_ref, mode="rules_auto")


def restore_enemy_persistent_auto(
    instance: Any, engine: Any, *, actor_ref: str,
) -> dict[str, Any]:
    """Persist actor mode rules_auto and resume automatic handling from now on."""

    if not is_managed_enemy_actor(instance, actor_ref):
        raise CombatIntentError("actor is not an encounter enemy", code="actor_domain_violation")
    scope = encounter_scope_id(instance)
    if not scope:
        raise CombatIntentError("no active encounter", code="no_active_encounter")
    generic_tc.restore_persistent_mode(
        instance, scope_id=scope, actor_ref=actor_ref, mode="rules_auto",
    )
    sync_instance(instance, engine)
    return controlled_actor_context(instance, engine, viewer_is_authorized=True)


def _refusal(code: str, message: str = "") -> dict[str, Any]:
    text = message or code
    return {
        "handled": True, "ok": False,
        "code": code, "error_code": code, "error": text,
    }


def _replayed_result(
    instance: Any, engine: Any, receipt_ref: str, timeline_id: str | None,
    *,
    receipt_rebuilder: Callable[[Any, Any, str], Any] | None = None,
    viewer_is_authorized: bool = True,
) -> dict[str, Any]:
    """Rebuild a settled receipt via injected callable (avoids outcome_receipt cycle)."""

    rebuilt = (
        receipt_rebuilder(instance, engine, receipt_ref)
        if receipt_rebuilder is not None else None
    )
    if receipt_rebuilder is not None and rebuilt is None:
        return _refusal("receipt_not_found")
    body: dict[str, Any] = {
        "receipt_ref": receipt_ref,
        "replayed": True,
        "applied": False,
    }
    if rebuilt is not None:
        body["ok"] = True
        body["outcome_receipt"] = rebuilt if viewer_is_authorized else None
        body["timeline_id"] = timeline_id
    return {
        "handled": True,
        "ok": True,
        "replayed": True,
        "receipt_ref": receipt_ref,
        "result": body,
    }


def make_turn_decision_preparer(
    engine: Any, *,
    viewer_is_authorized: bool = True,
    receipt_rebuilder: Callable[[Any, Any, str], Any] | None = None,
) -> Callable[[Any, dict[str, Any]], dict[str, Any] | None]:
    """Build the staged pre-resolution hook for human normal-turn submissions.

    Runs exclusively on the staged transaction aggregate.  Verified choices
    move the session to ``committing`` via A05 ``dc.submit_decision`` (registering
    the idempotency hold on staged only); non-choices, mechanic mismatches and
    broken fences return a structured refusal without touching live state.
    """

    def _prepare(instance: Any, intent: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(intent, Mapping):
            return None
        scope = encounter_scope_id(instance)
        if not scope:
            return None
        try:
            entry = generic_tc.read_entry(instance, scope)
            current_timeline = generic_tc.read_timeline_id(instance)
        except dc.DecisionContractError as exc:
            return _refusal(exc.code or "invalid_control_state", str(exc))
        if entry is None:
            return None
        itype = str(intent.get(_K_TYPE) or "")
        control = entry["control"]
        version = _version_of(instance)
        idem_key = intent.get(_K_IDEM)
        payload_digest = _payload_digest(intent)
        ledger = control.get("idempotency") or {}
        # D18 idempotent replay lookup runs before current-actor/mode/session
        # gates so a lost response can be refetched after segment handoff, yet
        # never across a takeover epoch, a new timeline or by an unauthorized viewer.
        if isinstance(idem_key, str) and idem_key and isinstance(ledger, Mapping):
            record = ledger.get(idem_key)
            if isinstance(record, Mapping):
                fp = record.get("fingerprint")
                fp_map = fp if isinstance(fp, Mapping) else {}
                if (
                    current_timeline is not None
                    and intent.get("timeline_id") is not None
                    and str(intent["timeline_id"]) != current_timeline
                ):
                    return _refusal("timeline_mismatch")
                rec_tl = record.get("timeline_id")
                if rec_tl is not None and rec_tl != current_timeline:
                    return _refusal("timeline_mismatch")
                if (
                    fp_map.get("controller_epoch") != control.get("controller_epoch")
                    or (
                        intent.get(_K_EPOCH) is not None
                        and intent.get(_K_EPOCH) != control.get("controller_epoch")
                    )
                ):
                    return _refusal("stale_epoch")
                matches = fp_map.get(_K_IDIGEST) == payload_digest
                for req_key, fp_key in (
                    (_K_SESSION, "session_id"),
                    (_K_REVISION, "combat_revision"),
                ):
                    if intent.get(req_key) is not None and fp_map.get(fp_key) != intent.get(req_key):
                        matches = False
                if not matches:
                    return _refusal("idempotency_conflict")
                if record.get("receipt_ref") is None:
                    return _refusal("commit_not_settled")
                if viewer_is_authorized is not True:
                    return _refusal("turn_control_not_authorized")
                return _replayed_result(
                    instance, engine, str(record["receipt_ref"]), current_timeline,
                    receipt_rebuilder=receipt_rebuilder,
                    viewer_is_authorized=viewer_is_authorized,
                )

        if itype not in _TURN_CONTROLLED_INTENT_TYPES:
            return None
        if (
            current_timeline is not None
            and intent.get("timeline_id") is not None
            and str(intent["timeline_id"]) != current_timeline
        ):
            return _refusal("timeline_mismatch")

        combat = _combat_read(instance)
        if not _stable_normal_point(engine, combat):
            return None
        try:
            current_actor = str(engine._current_actor(combat))
        except CombatIntentError:
            return None
        if not is_managed_enemy_actor(instance, current_actor):
            return None
        turn_mode = dc.effective_mode(control, current_actor)
        if turn_mode not in {"human", "rules_auto"}:
            # Persisted tampering with an unenabled mode (F-R2) fails closed.
            return _refusal("mode_not_supported")
        if turn_mode != "human":
            return None
        actor_id = intent.get(_K_ACTOR)
        if actor_id is not None and str(actor_id) != current_actor:
            return None

        active = control.get("active_session")
        if not isinstance(active, Mapping):
            return _refusal("no_active_session")

        catalog = _catalog(instance, engine, current_actor, version)
        if int(catalog["count"]) <= 0:
            return _refusal("choice_set_unavailable")
        by_digest = {
            str(item[_K_IDIGEST]): str(item[_K_CHOICE])
            for item in catalog["items"]
        }
        choice_id = by_digest.get(payload_digest)
        if choice_id is None:
            return _refusal("choice_not_in_set")
        if intent.get(_K_CHOICE) is not None and str(intent.get(_K_CHOICE)) != choice_id:
            return _refusal("choice_not_in_set")
        if intent.get(_K_IDIGEST) is not None and str(intent.get(_K_IDIGEST)) != payload_digest:
            return _refusal("intent_digest_mismatch")

        req_session = (
            str(intent[_K_SESSION]) if intent.get(_K_SESSION) is not None
            else str(active["session_id"])
        )
        req_revision = (
            intent[_K_REVISION] if _K_REVISION in intent else version
        )
        req_epoch = (
            intent[_K_EPOCH] if _K_EPOCH in intent
            else active.get("controller_epoch")
        )
        key_text = (
            str(idem_key)
            if isinstance(idem_key, str) and idem_key.strip()
            else f"auto:{active['session_id']}:{payload_digest[:24]}"
        )
        request = {
            _K_IDEM: key_text,
            "run_id": entry["run_id"],
            "config_fingerprint": entry["config_fingerprint"],
            _K_REVISION: req_revision,
            _K_EPOCH: req_epoch,
            "legal_choice_set": _public_choice_set(catalog),
            _K_CHOICE: choice_id,
            _K_IDIGEST: payload_digest,
        }
        try:
            new_control, outcome = dc.submit_decision(
                control, session_id=req_session, request=request,
            )
        except dc.DecisionContractError as exc:
            return _refusal(exc.code or "invalid_control_state", str(exc))
        if outcome.get("replayed"):
            receipt = outcome.get("receipt_ref")
            if receipt:
                if viewer_is_authorized is not True:
                    return _refusal("turn_control_not_authorized")
                return _replayed_result(
                    instance, engine, str(receipt), current_timeline,
                    receipt_rebuilder=receipt_rebuilder,
                    viewer_is_authorized=viewer_is_authorized,
                )
            return _refusal("session_committing")
        ledger_out = new_control.get("idempotency")
        if (
            current_timeline is not None
            and isinstance(ledger_out, dict)
            and isinstance(ledger_out.get(key_text), dict)
        ):
            ledger_out[key_text]["timeline_id"] = current_timeline
        generic_tc.write_control(instance, scope_id=scope, control=new_control)
        return None

    return _prepare


def make_turn_recovery_repair(
    engine: Any, *, rebuild_candidates: bool = True,
) -> Callable[[Any], dict[str, Any]]:
    """Build a restart recovery repair callback (runs on staged aggregate)."""

    def _repair(instance: Any) -> dict[str, Any]:
        scope = encounter_scope_id(instance)
        entry = generic_tc.read_entry(instance, scope) if scope else None
        if entry is None:
            return {
                "changed": False, "status": "unconfigured",
                "reason": "", "proposal_valid": False,
            }
        before_control = entry["control"]
        version = _version_of(instance)
        active = before_control.get("active_session")
        rebuilt: dict[str, Any] | None = None
        if rebuild_candidates and isinstance(active, Mapping):
            combat = _combat_read(instance)
            try:
                current_actor = str(engine._current_actor(combat))
            except CombatIntentError:
                current_actor = ""
            if (
                current_actor
                and active.get("actor_ref") == current_actor
                and is_managed_enemy_actor(instance, current_actor)
            ):
                rebuilt = _public_choice_set(
                    _catalog(instance, engine, current_actor, version),
                )
        new_control, dc_report = dc.recover_after_restore(
            before_control,
            run_id=str(entry["run_id"]),
            config_fingerprint=str(entry["config_fingerprint"]),
            combat_revision=version,
            rebuilt_choice_set=rebuilt,
        )
        generic_tc.write_control(instance, scope_id=scope, control=new_control)
        try:
            sync_instance(instance, engine)
        except dc.DecisionContractError:
            # Never mask recovery's invalidation report with reconciliation noise.
            pass
        after_entry = generic_tc.read_entry(instance, scope)
        after_control = after_entry["control"] if after_entry is not None else None
        return {
            **dc_report,
            "changed": after_control != before_control,
        }

    return _repair


def should_route_intent(
    instance: Any, engine: Any, intent: Mapping[str, Any], requester_is_gm: bool,
) -> bool:
    """True when a GM normal-turn intent belongs to the turn-control pipeline."""

    if requester_is_gm is not True or not isinstance(intent, Mapping):
        return False
    if intent.get("timeline_id") is not None:
        try:
            current_timeline = generic_tc.read_timeline_id(instance)
        except dc.DecisionContractError:
            return False
        if current_timeline is None or str(intent["timeline_id"]) != current_timeline:
            return False
    itype = str(intent.get(_K_TYPE) or "")
    if itype not in _TURN_CONTROLLED_INTENT_TYPES and intent.get(_K_SESSION) is None:
        return False
    scope = encounter_scope_id(instance)
    if not scope:
        return False
    try:
        entry = generic_tc.read_entry(instance, scope)
    except dc.DecisionContractError:
        return False
    if entry is None:
        return False
    combat = _combat_read(instance)
    if not _stable_normal_point(engine, combat):
        return False
    try:
        current_actor = str(engine._current_actor(combat))
    except CombatIntentError:
        return False
    if not is_managed_enemy_actor(instance, current_actor):
        return False
    if dc.effective_mode(entry["control"], current_actor) != "human":
        return intent.get(_K_SESSION) is not None
    return True


def apply_control_action(
    instance: Any, engine: Any, action: str, payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Apply a B04 control command on a staged aggregate (no publish/save)."""

    if action not in TURN_CONTROL_ACTIONS:
        return {
            "ok": False, "code": "unsupported_action",
            "error_code": "unsupported_action",
            "error": f"unsupported turn control action: {action}",
        }
    data = payload if isinstance(payload, Mapping) else {}
    actor_ref = str(data.get("actor_ref") or "")
    scope = encounter_scope_id(instance)
    try:
        if action == "takeover":
            if not actor_ref:
                actor_ref = str(engine._current_actor(_combat_read(instance)))
            if not scope or generic_tc.read_entry(instance, scope) is None:
                set_encounter_default_mode(instance, engine, mode="rules_auto")
            ctx = takeover_enemy(instance, engine, actor_ref=actor_ref, mode="human")
            return {
                "ok": True, "action": action, "actor_ref": actor_ref,
                "resume_auto": False, "context": ctx,
            }
        if not actor_ref:
            return {
                "ok": False, "code": "actor_required",
                "error_code": "actor_required", "error": "actor_ref is required",
            }
        if action == "restore_for_turn":
            ctx = restore_enemy_for_turn(instance, engine, actor_ref=actor_ref)
            return {
                "ok": True, "action": action, "actor_ref": actor_ref,
                "resume_auto": True, "context": ctx,
            }
        ctx = restore_enemy_persistent_auto(instance, engine, actor_ref=actor_ref)
        return {
            "ok": True, "action": action, "actor_ref": actor_ref,
            "resume_auto": True, "context": ctx,
        }
    except CombatIntentError as exc:
        code = str(getattr(exc, "code", "") or "turn_control_refused")
        return {"ok": False, "code": code, "error_code": code, "error": str(exc)}
    except dc.DecisionContractError as exc:
        code = exc.code or "invalid_control_state"
        return {"ok": False, "code": code, "error_code": code, "error": str(exc)}


def after_batch(
    engine: Any, instance: Any, batch_id: str | None = None,
) -> None:
    """Post-apply hook on the applied instance (staged during transactions)."""

    sync_instance(instance, engine, receipt_ref=batch_id or None)


def guard_automatic_intent(
    engine: Any, instance: Any, intent: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    """Stop the server automatic ladder before a ``human``-mode enemy normal turn."""

    if not isinstance(intent, Mapping):
        return None
    result = dict(intent)
    if str(result.get(_K_TYPE) or "") in _WINDOW_INTENT_TYPES:
        return result
    scope = encounter_scope_id(instance)
    if not scope:
        return result
    try:
        entry = generic_tc.read_entry(instance, scope)
        if entry is None:
            return result
        combat = _combat_read(instance)
        if not _stable_normal_point(engine, combat):
            return result
        current_actor = str(engine._current_actor(combat))
        actor_id = str(result.get(_K_ACTOR) or "")
        if (
            actor_id
            and actor_id == current_actor
            and is_managed_enemy_actor(instance, actor_id)
        ):
            # Only explicit rules_auto may run the deterministic ladder;
            # human and any unenabled persisted mode pause it (F-R2).
            if dc.effective_mode(entry["control"], actor_id) != "rules_auto":
                return None
        return result
    except CombatIntentError:
        return result
    except dc.DecisionContractError:
        # Broken persisted control state: fail closed (pause ladder, never blind-act).
        return None


def check_normal_turn_intent(
    engine: Any, instance: Any, intent: Mapping[str, Any],
    combat: Mapping[str, Any], current_version: int,
) -> None:
    """Fence ordinary turn intents on connected ``human`` decision points only."""

    # Fail closed on cross-timeline writes regardless of routing branch (D18).
    if intent.get("timeline_id") is not None:
        try:
            current_timeline = generic_tc.read_timeline_id(instance)
        except dc.DecisionContractError as exc:
            raise TurnControlRefusal(
                str(exc), code=exc.code or "unsupported_schema_version",
            ) from exc
        if current_timeline is None or str(intent["timeline_id"]) != current_timeline:
            raise TurnControlRefusal(
                "timeline_id does not match current timeline", code="timeline_mismatch",
            )
    scope = encounter_scope_id(instance)
    if not scope:
        return
    try:
        entry = generic_tc.read_entry(instance, scope)
        if entry is None:
            return
        if not _stable_normal_point(engine, combat):
            return
        current_actor = str(engine._current_actor(dict(combat)))
        control = entry["control"]
        active = control.get("active_session")
        current_kind = actor_kind(current_actor)[0]
        current_human = (
            current_kind == "enemy"
            and is_managed_enemy_actor(instance, current_actor)
            and dc.effective_mode(control, current_actor) == "human"
        )
        active_for_current = (
            isinstance(active, Mapping)
            and active.get("actor_ref") == current_actor
            and active.get("state") in dc.ACTIVE_STATES
        )
        # An explicitly presented session token must also be live and matching,
        # so a closed pre-takeover session can never be replayed on a released turn.
        session_presented = intent.get(_K_SESSION) is not None
        if not (current_human or active_for_current or session_presented):
            return
        generic_tc.assert_session_fences(
            entry,
            actor_id=str(intent.get(_K_ACTOR) or ""),
            current_actor_id=current_actor,
            session_id=intent.get(_K_SESSION),
            combat_revision=intent.get(_K_REVISION),
            controller_epoch=intent.get(_K_EPOCH),
            current_revision=int(current_version),
        )
    except CombatIntentError:
        # _current_actor refused an unreadable order: leave mechanics validation.
        return
    except dc.DecisionContractError as exc:
        raise TurnControlRefusal(str(exc), code=exc.code or "invalid_control_state") from exc
