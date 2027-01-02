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

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from src.adventures.graph_v2 import ADVENTURE_GRAPH_FORMAT_V2
from src.rulesets.sanity import register_sanity_settler
from src.engine import module_hooks
from src.engine.character_utils import mark_character_dead, set_hp
from src.engine.dice_rules_coc import check_coc
from src.engine.game_state import GameState
from src.engine.legacy_game_projection import project_legacy_game_context
from src.engine.modules import checks, legacy_combat, progression_state, ruleset_runtime, skill_growth
from src.rulesets.contracts import RulesetCapabilities

COC7_RUNTIME_ID = "coc7:advanced"
COC7_RUNTIME_VERSION = 1
COC7_CONTENT_VERSION = "coc7-advanced-1.0"
COC7_STATE_SCHEMA_VERSION = 1
_HOOK_OWNER = "ruleset_coc7_advanced"


class Coc7StateError(ValueError):
    """Fail-closed error for unsupported or corrupted Coc7AdvancedRuntime state."""


def _is_valid_schema(value: Any) -> bool:
    return not isinstance(value, bool) and value == COC7_STATE_SCHEMA_VERSION


def _read_coc7_state(instance: Any) -> dict[str, Any] | None:
    """Read-only lookup of coc7 state without materializing or mutating slots."""
    if ruleset_runtime.bound_runtime_id(instance) != COC7_RUNTIME_ID:
        return None
    slot_state = ruleset_runtime.read_state(instance)
    schema = slot_state.get("state_schema_version")
    if not _is_valid_schema(schema):
        raise Coc7StateError(f"unsupported coc7 state_schema_version: {schema!r}")
    coc_state = slot_state.get("coc7")
    if coc_state is None:
        return {"resolutions": {}, "decisions": {}}
    if not isinstance(coc_state, dict):
        raise Coc7StateError("corrupted coc7 runtime state container")
    return coc_state


def _require_coc7_state(instance: Any) -> dict[str, Any]:
    """Validate binding and state schema before mutating ruleset state."""
    ruleset_runtime.require_writable(instance)
    ruleset_runtime.require_binding(instance, COC7_RUNTIME_ID)
    slot_state = ruleset_runtime.state(instance)
    schema = slot_state.get("state_schema_version")
    if not _is_valid_schema(schema):
        raise Coc7StateError(f"unsupported coc7 state_schema_version: {schema!r}")
    coc_state = slot_state.setdefault("coc7", {
        "resolutions": {},
        "decisions": {},
        "sanity_states": {},
        "contacts": [],
        "combined_rolls": [],
        "group_luck_rolls": [],
        "growth_evaluations": [],
        "combat": None,
        "chase": None,
        "mythos": {"studied": {}, "known_spells": {}, "casts": []},
        "_before_round": None,
        "_round_snapshots": {},
    })
    if not isinstance(coc_state, dict):
        raise Coc7StateError("corrupted coc7 runtime state container")
    for dict_key in ("resolutions", "decisions", "sanity_states", "_round_snapshots"):
        if not isinstance(coc_state.get(dict_key), dict):
            coc_state[dict_key] = {}
    for list_key in ("contacts", "combined_rolls", "group_luck_rolls", "growth_evaluations"):
        if not isinstance(coc_state.get(list_key), list):
            coc_state[list_key] = []
    if not isinstance(coc_state.get("mythos"), dict):
        coc_state["mythos"] = {"studied": {}, "known_spells": {}, "casts": []}
    return coc_state


def _ensure_before_round(coc_state: dict[str, Any]) -> None:
    if coc_state.get("_before_round") is None:
        coc_state["_before_round"] = _coc7_slice(coc_state)


def _coc7_slice(coc_state: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "resolutions": deepcopy(coc_state.get("resolutions") or {}),
        "decisions": deepcopy(coc_state.get("decisions") or {}),
        "sanity_states": deepcopy(coc_state.get("sanity_states") or {}),
        "contacts": deepcopy(coc_state.get("contacts") or []),
        "combined_rolls": deepcopy(coc_state.get("combined_rolls") or []),
        "group_luck_rolls": deepcopy(coc_state.get("group_luck_rolls") or []),
        "growth_evaluations": deepcopy(coc_state.get("growth_evaluations") or []),
        "combat": deepcopy(coc_state.get("combat")),
        "chase": deepcopy(coc_state.get("chase")),
        "mythos": deepcopy(coc_state.get("mythos") or {"studied": {}, "known_spells": {}, "casts": []}),
    }


def _restore_coc7_slice(instance: Any, coc_state: dict[str, Any], snap: Mapping[str, Any]) -> None:
    coc_state["resolutions"] = deepcopy(snap.get("resolutions") or {})
    coc_state["decisions"] = deepcopy(snap.get("decisions") or {})
    coc_state["sanity_states"] = deepcopy(snap.get("sanity_states") or {})
    coc_state["contacts"] = deepcopy(snap.get("contacts") or [])
    coc_state["combined_rolls"] = deepcopy(snap.get("combined_rolls") or [])
    coc_state["group_luck_rolls"] = deepcopy(snap.get("group_luck_rolls") or [])
    coc_state["growth_evaluations"] = deepcopy(snap.get("growth_evaluations") or [])
    coc_state["combat"] = deepcopy(snap.get("combat"))
    coc_state["chase"] = deepcopy(snap.get("chase"))
    coc_state["mythos"] = deepcopy(snap.get("mythos") or {"studied": {}, "known_spells": {}, "casts": []})
    # Prune ledger batches for resolutions that were rewound out of coc_state.
    surviving_batch_ids = {
        f"coc7:{ref['resolution_id']}"
        for ref in coc_state["resolutions"].values()
        if isinstance(ref, Mapping) and ref.get("resolution_id")
    }
    ledger = ruleset_runtime.event_ledger(instance)
    ledger[:] = [
        item for item in ledger
        if not (
            isinstance(item, Mapping)
            and item.get("runtime_id") == COC7_RUNTIME_ID
            and str(item.get("batch_id") or "") not in surviving_batch_ids
        )
    ]


def _find_skill_entry(sheet: dict[str, Any], skill_key: str) -> dict[str, Any] | None:
    target = str(skill_key or "").strip().casefold()
    if not target:
        return None
    for entry in sheet.get("skills") or ():
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("key") or entry.get("id") or "").strip().casefold()
        if target == key:
            return entry
    return None


def _matches_external_decision(target: Mapping[str, Any], decision: str) -> bool:
    """Check whether an already-finalized check matches the requested decision."""
    luck_dec = str(target.get("luck_decision") or "")
    raw_push = target.get("push")
    push: Mapping[str, Any] = raw_push if isinstance(raw_push, Mapping) else {}
    push_status = str(push.get("status") or "")
    if decision == "spend_luck":
        return luck_dec == "spent"
    if decision == "push_self":
        return push_status == "resolved"
    if decision == "decline":
        return luck_dec in {"", "declined"} and push_status in {"", "declined", "rejected"}
    return False


def _sheet_attr(sheet: Mapping[str, Any], key: str, default: int) -> int:
    attrs = sheet.get("attributes")
    if isinstance(attrs, Mapping):
        val = attrs.get(key) if key in attrs else attrs.get(key.lower())
        if type(val) is int:
            return val
    return default


def _sheet_skill(sheet: Mapping[str, Any], keys: tuple[str, ...], default: int) -> int:
    for key in keys:
        entry = _find_skill_entry(dict(sheet), key)
        if isinstance(entry, Mapping) and type(entry.get("value")) is int:
            return max(1, min(99, int(entry["value"])))
    return default


def _with_sheet_hp(instance: Any, actor: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(actor, Mapping):
        raise ValueError("invalid combatant")
    uid = str(actor.get("actor_id") or "").strip()
    if uid not in instance.players:
        return dict(actor)
    sheet = instance.get_character_sheet(uid)
    if not all(type(sheet.get(key)) is int for key in ("hp", "max_hp")):
        raise ValueError("player HP missing")
    dex = _sheet_attr(sheet, "DEX", 50)
    con = _sheet_attr(sheet, "CON", 50)
    player_row = instance.players.get(uid) or {}
    merged = dict(actor)
    merged.setdefault("name", str(player_row.get("character_name") or uid))
    merged.setdefault("side", "player")
    merged.setdefault("dex", dex)
    merged.setdefault("con", con)
    merged.setdefault("melee_skill", _sheet_skill(sheet, ("fighting_brawl", "brawl", "fighting"), 25))
    merged.setdefault("dodge_skill", _sheet_skill(sheet, ("dodge",), max(1, dex // 2)))
    merged.setdefault("firearm_skill", _sheet_skill(sheet, ("firearms_handgun", "firearms_rifle", "firearms", "handgun"), 20))
    merged.setdefault("first_aid_skill", _sheet_skill(sheet, ("first_aid", "medicine"), 30))
    merged["hp"] = sheet["hp"]
    merged["max_hp"] = sheet["max_hp"]
    merged["dead"] = bool(sheet.get("deceased"))
    return merged


def _with_chase_sheet_defaults(instance: Any, actor: Mapping[str, Any], mode: str) -> dict[str, Any]:
    if not isinstance(actor, Mapping):
        raise ValueError("invalid chase participant")
    uid = str(actor.get("actor_id") or "").strip()
    if uid not in instance.players:
        return dict(actor)
    sheet = instance.get_character_sheet(uid)
    player_row = instance.players.get(uid) or {}
    dex = _sheet_attr(sheet, "DEX", 50)
    derived = sheet.get("derived") if isinstance(sheet.get("derived"), Mapping) else {}
    mov = int(derived.get("mov", 8)) if type(derived.get("mov")) is int else 8
    skill_keys = ("drive_auto", "pilot") if str(mode).strip().casefold() == "vehicle" else ("climb", "jump", "dodge")
    merged = dict(actor)
    merged.setdefault("name", str(player_row.get("character_name") or uid))
    merged.setdefault("role", "quarry")
    merged.setdefault("dex", dex)
    merged.setdefault("mov", max(1, mov))
    merged.setdefault("hazard_skill", _sheet_skill(sheet, skill_keys, 20))
    return merged


def _sync_combat_for_read(instance: Any, combat: Any) -> dict[str, Any] | None:
    """Build a read-only normalized combat copy synced with live player sheet HP/dead."""
    if not isinstance(combat, Mapping):
        return None
    from src.rulesets.coc7.combat import normalize_combat_state

    work = deepcopy(dict(combat))
    participants = work.get("participants")
    players = getattr(instance, "players", None) or {}
    if isinstance(participants, dict) and work.get("active"):
        for uid, actor in list(participants.items()):
            if uid in players and isinstance(actor, Mapping):
                sheet = instance.get_character_sheet(uid)
                if isinstance(sheet, Mapping) and type(sheet.get("hp")) is int and type(sheet.get("max_hp")) is int:
                    participants[uid] = _with_sheet_hp(instance, actor)
    return normalize_combat_state(work)


def _combat_action(instance: Any, action: Callable[..., dict[str, Any]], **kwargs: Any) -> dict[str, Any]:
    """Stage combat separately so failed actions cannot spend ammo or change sheets."""
    from src.rulesets.coc7.combat import normalize_combat_state

    state = _require_coc7_state(instance)
    combat = state.get("combat")
    if not isinstance(combat, dict) or not combat.get("active"):
        raise ValueError("no active combat")
    staged = deepcopy(combat)
    staged["participants"] = {uid: _with_sheet_hp(instance, actor) for uid, actor in (combat.get("participants") or {}).items()}
    staged["log"] = list(combat.get("log", []))
    prev_actor_id = combat.get("current_actor_id")
    prev_turn_index = combat.get("turn_index")
    prev_round = combat.get("round")
    normalize_combat_state(staged)
    if (
        staged.get("current_actor_id") != prev_actor_id
        or staged.get("turn_index") != prev_turn_index
        or staged.get("round") != prev_round
    ):
        _ensure_before_round(state)
        state["combat"] = deepcopy(staged)
    roster = staged["participants"]
    result = action({"combat": staged}, **kwargs)
    if result.get("ok") is False:
        return result
    _ensure_before_round(state)
    for uid in roster.keys() & instance.players.keys():
        sheet = instance.get_character_sheet(uid)
        if sheet["hp"] != roster[uid]["hp"] or (roster[uid]["dead"] and not sheet.get("deceased")):
            updated = deepcopy(sheet)
            set_hp(updated, roster[uid]["hp"])
            if roster[uid]["dead"]:
                mark_character_dead(updated, progression_state.round_value(instance))
            instance.set_character_sheet(uid, updated)
    state["combat"] = staged
    return result


def _public_enemy_summary(cid: str, p: Mapping[str, Any]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        "actor_id": p.get("actor_id", cid),
        "name": p.get("name", cid),
        "side": p.get("side", "enemy"),
        "major_wound": bool(p.get("major_wound", False)),
        "unconscious": bool(p.get("unconscious", False)),
        "dying": bool(p.get("dying", False)),
        "dead": bool(p.get("dead", False)),
        "jammed": bool(p.get("jammed", False)),
    }
    if "stabilized" in p:
        summary["stabilized"] = bool(p.get("stabilized", False))
    return summary


def _project_combat_for_viewer(combat: Any, viewer_id: str, viewer_is_gm: bool) -> dict[str, Any] | None:
    if not isinstance(combat, Mapping):
        return None
    from src.rulesets.coc7.combat import available_combat_actions, normalize_combat_state

    work = normalize_combat_state(deepcopy(dict(combat)))
    actions = available_combat_actions(work, viewer_id, is_gm=viewer_is_gm)
    pending = work.get("pending_defense")
    if viewer_is_gm:
        viewer_role = "gm"
    elif isinstance(pending, Mapping) and str(pending.get("defender_id") or "") == viewer_id:
        viewer_role = "defending"
    elif not isinstance(pending, Mapping) and str(work.get("current_actor_id") or "") == viewer_id:
        viewer_role = "acting"
    else:
        viewer_role = "waiting"

    if viewer_is_gm:
        work["available_actions"] = actions
        work["viewer_role"] = viewer_role
        return work

    raw_participants = work.get("participants") if isinstance(work.get("participants"), Mapping) else {}

    def _is_hidden_combatant(cid: str) -> bool:
        row = raw_participants.get(cid)
        if not isinstance(row, Mapping):
            return False
        return row.get("side") != "player" and cid != viewer_id

    out = deepcopy(work)
    participants = out.get("participants")
    if isinstance(participants, dict):
        scrubbed: dict[str, Any] = {}
        for cid, p in participants.items():
            if not isinstance(p, Mapping):
                continue
            if p.get("side") == "player" or cid == viewer_id:
                scrubbed[cid] = deepcopy(dict(p))
            else:
                scrubbed[cid] = _public_enemy_summary(cid, p)
        out["participants"] = scrubbed
    if isinstance(out.get("pending_defense"), dict):
        pd = out["pending_defense"]
        attacker_id = str(pd.get("attacker_id") or "")
        if _is_hidden_combatant(attacker_id):
            pd.pop("attacker_skill", None)
            pd.pop("attacker_damage", None)
    if isinstance(out.get("log"), list):
        for entry in out["log"]:
            if not isinstance(entry, dict):
                continue
            dr = entry.get("damage_report")
            if isinstance(dr, dict):
                target_id = str(dr.get("target_id") or "")
                if _is_hidden_combatant(target_id):
                    dr.pop("before_hp", None)
                    dr.pop("after_hp", None)
                    if isinstance(dr.get("con_check"), dict):
                        dr["con_check"].pop("threshold", None)
            if entry.get("kind") == "stabilize" and isinstance(entry.get("target"), Mapping):
                target_id = str(entry.get("target_id") or entry["target"].get("actor_id") or "")
                if _is_hidden_combatant(target_id):
                    entry["target"] = _public_enemy_summary(target_id, entry["target"])
            if "ammo_remaining" in entry:
                shooter_id = str(entry.get("attacker_id") or entry.get("actor_id") or "")
                if _is_hidden_combatant(shooter_id):
                    entry.pop("ammo_remaining", None)
    out["available_actions"] = actions
    out["viewer_role"] = viewer_role
    return out


def _project_chase_for_viewer(chase: Any, viewer_id: str, viewer_is_gm: bool) -> dict[str, Any] | None:
    if not isinstance(chase, Mapping):
        return None
    from src.rulesets.coc7.chase import available_chase_actions, normalize_chase_state

    work = normalize_chase_state(deepcopy(dict(chase)))
    actions = available_chase_actions(work, viewer_id, is_gm=viewer_is_gm)
    if viewer_is_gm:
        viewer_role = "gm"
    elif str(work.get("current_actor_id") or "") == viewer_id:
        viewer_role = "acting"
    else:
        viewer_role = "waiting"

    if viewer_is_gm:
        work["available_actions"] = actions
        work["viewer_role"] = viewer_role
        return work

    raw_participants = work.get("participants") if isinstance(work.get("participants"), Mapping) else {}

    def _is_hidden_runner(pid: str) -> bool:
        row = raw_participants.get(pid)
        if not isinstance(row, Mapping):
            return False
        return row.get("role") != "quarry" and pid != viewer_id

    out = deepcopy(work)
    participants = out.get("participants")
    max_revealed_slot = -1
    if isinstance(participants, dict):
        scrubbed: dict[str, Any] = {}
        for pid, p in participants.items():
            if not isinstance(p, Mapping):
                continue
            pos = int(p.get("position", 0))
            if p.get("role") == "quarry" or pid == viewer_id:
                max_revealed_slot = max(max_revealed_slot, pos)
                scrubbed[pid] = deepcopy(dict(p))
            else:
                scrubbed[pid] = {
                    "actor_id": p.get("actor_id", pid),
                    "name": p.get("name", pid),
                    "role": p.get("role", "pursuer"),
                    "position": pos,
                    "status": p.get("status", "active"),
                }
        out["participants"] = scrubbed
    revealed_from_log: set[str] = set()
    if isinstance(out.get("log"), list):
        for entry in out["log"]:
            if not isinstance(entry, dict):
                continue
            hz = entry.get("hazard")
            if isinstance(hz, Mapping) and "slot" in hz:
                revealed_from_log.add(str(hz["slot"]))
            for h_item in (entry.get("hazards_triggered") or ()):
                if isinstance(h_item, Mapping) and "slot" in h_item:
                    revealed_from_log.add(str(h_item["slot"]))
            if "action_points_remaining" in entry and _is_hidden_runner(str(entry.get("actor_id") or "")):
                entry.pop("action_points_remaining", None)
    hazards = out.get("hazards")
    if isinstance(hazards, dict):
        out["hazards"] = {
            k: v
            for k, v in hazards.items()
            if k in revealed_from_log or (k.isdigit() and int(k) <= max_revealed_slot)
        }
    out["available_actions"] = actions
    out["viewer_role"] = viewer_role
    return out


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
            "builder_mode": "coc7_formal",
            "stage": "D",
            "experimental": False,
        }

    def builder_choices(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]:
        del rule, draft
        from src.rulesets.coc7.creation import builder_options

        return builder_options()

    def validate_character(self, rule: Any, draft: dict[str, Any]) -> list[str]:
        from src.rulesets.coc7.creation import validate_investigator

        errors = validate_investigator(draft)
        if hasattr(rule, "validate_character"):
            for err in rule.validate_character(draft) or ():
                if err not in errors:
                    errors.append(str(err))
        return errors

    def derive_character(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]:
        del rule
        from src.rulesets.coc7.creation import derive_investigator

        return derive_investigator(draft)

    def finalize_character(self, rule: Any, draft: dict[str, Any]) -> dict[str, Any]:
        errors = self.validate_character(rule, draft)
        if errors:
            raise ValueError("; ".join(errors))
        return self.derive_character(rule, draft)

    def normalize_character_submission(
        self, rule: Any, character: dict[str, Any], locale: str = "", *, instance: Any = None,
    ) -> dict[str, Any]:
        del rule, locale, instance
        return deepcopy(character)

    def available_intents(self, instance: Any, actor_id: str) -> list[dict[str, Any]]:
        del instance, actor_id
        return []

    def validate_intent(self, instance: Any, intent: dict[str, Any]) -> dict[str, Any]:
        del instance, intent
        return {"ok": False, "code": "unsupported_intent", "error": "intent not supported in stage A"}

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
        if ruleset_runtime.bound_runtime_id(instance) != self.runtime_id:
            return {}
        from src.rulesets.coc7.llm_projection import (
            project_contacts_for_viewer,
            project_mythos_for_viewer,
        )
        from src.rulesets.coc7.sanity import project_sanity_for_viewer

        coc_state = _read_coc7_state(instance) or {}
        combined = [
            deepcopy(r)
            for r in (coc_state.get("combined_rolls") or [])
            if isinstance(r, Mapping) and (viewer_is_gm or r.get("actor_uid") == viewer_id)
        ]
        group_luck = [
            deepcopy(r)
            for r in (coc_state.get("group_luck_rolls") or [])
            if isinstance(r, Mapping) and (viewer_is_gm or viewer_id in (r.get("present_uids") or ()))
        ]
        growth_evals = [
            deepcopy(g)
            for g in (coc_state.get("growth_evaluations") or [])
            if isinstance(g, Mapping) and (viewer_is_gm or g.get("actor_uid") == viewer_id)
        ]
        return {
            "runtime_id": self.runtime_id,
            "runtime_version": self.runtime_version,
            "branch_epoch": checks.branch_epoch(instance),
            "sanity": project_sanity_for_viewer(coc_state, instance, viewer_id, viewer_is_gm=viewer_is_gm),
            "combined_rolls": combined[-10:],
            "group_luck_rolls": group_luck[-10:],
            "growth_evaluations": growth_evals[-20:],
            "combat": _project_combat_for_viewer(
                _sync_combat_for_read(instance, coc_state.get("combat")),
                viewer_id,
                viewer_is_gm,
            ),
            "chase": _project_chase_for_viewer(coc_state.get("chase"), viewer_id, viewer_is_gm),
            "mythos": project_mythos_for_viewer(coc_state, viewer_id, viewer_is_gm=viewer_is_gm),
            "contacts": project_contacts_for_viewer(coc_state, viewer_id, viewer_is_gm=viewer_is_gm),
        }

    def build_llm_view(self, instance: Any) -> dict[str, Any]:
        state = project_legacy_game_context(instance)
        if ruleset_runtime.bound_runtime_id(instance) != self.runtime_id:
            return state
        from src.rulesets.coc7.llm_projection import (
            build_coc7_llm_authority,
            project_contacts_for_viewer,
            project_mythos_for_viewer,
        )
        from src.rulesets.coc7.sanity import project_sanity_for_viewer

        coc_state = _read_coc7_state(instance) or {}
        gm_uid = str(getattr(instance, "gm_uid", "") or "")
        sanity_view = project_sanity_for_viewer(coc_state, instance, gm_uid, viewer_is_gm=True)
        mythos_view = project_mythos_for_viewer(coc_state, gm_uid, viewer_is_gm=True)
        contacts_view = project_contacts_for_viewer(coc_state, gm_uid, viewer_is_gm=True)
        state["ruleset_authority"] = build_coc7_llm_authority(
            runtime_id=self.runtime_id,
            branch_epoch=checks.branch_epoch(instance),
            sanity_view=sanity_view,
            combat=_sync_combat_for_read(instance, coc_state.get("combat")),
            chase=coc_state.get("chase"),
            mythos_view=mythos_view,
            contacts_view=contacts_view,
        )
        return state

    def project_legacy_character(self, character: dict[str, Any]) -> dict[str, Any]:
        return deepcopy(character)

    def migrate_state(self, payload: dict[str, Any], from_version: int) -> dict[str, Any]:
        if isinstance(from_version, bool) or from_version != COC7_STATE_SCHEMA_VERSION:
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

        coc_state = _require_coc7_state(instance)
        if coc_state.get("_before_round") is None:
            coc_state["_before_round"] = _coc7_slice(coc_state)
        if instance.state != GameState.ACTIVE_JUDGMENT:
            raise ValueError("checks can only be staged during active judgment")
        if actor_uid not in instance.players:
            raise ValueError(f"unknown actor_uid: {actor_uid}")

        sheet = instance.get_character_sheet(actor_uid)
        skill_entry = _find_skill_entry(sheet, skill_key)
        skill_name = str((skill_entry or {}).get("name") or skill_key)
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
        """Atomically settle Luck or Push under a SINGLE ``instance._lock`` acquisition.

        Eliminates cross-lock TOCTOU races with external luck/push routes or timers,
        verifies ``branch_epoch`` on cached decisions, and enforces Keeper authority
        for ``push_self``.
        """
        if decision not in {"spend_luck", "decline", "push_self"}:
            raise ValueError(f"unsupported post-roll decision: {decision!r}")

        from src.engine import check_decisions
        from src.engine.check_resolution import (
            build_check_resolution_ref,
            is_check_finalized,
            validate_resolution_for_instance,
        )
        from src.engine.luck_resolver import _resolve_luck_decision_unlocked

        async with instance._lock:
            coc_state = _require_coc7_state(instance)
            if coc_state.get("_before_round") is None:
                coc_state["_before_round"] = _coc7_slice(coc_state)
            target = next(
                (c for c in checks.last_checks(instance) if str(c.get("check_id") or "") == check_id),
                None,
            )
            if target is None:
                return {"ok": False, "code": "CHECK_NOT_FOUND"}
            owner_uid = str(target.get("actor_uid") or "")
            is_gm_actor = bool(allow_gm or (actor_uid and actor_uid == str(instance.gm_uid or "")))
            if actor_uid != owner_uid and not (allow_gm and actor_uid == str(instance.gm_uid or "")):
                return {"ok": False, "code": "FORBIDDEN"}

            live_epoch = checks.branch_epoch(instance)
            existing_decision = coc_state["decisions"].get(check_id)
            if isinstance(existing_decision, dict):
                dec_epoch = existing_decision.get("branch_epoch")
                existing_ref = coc_state["resolutions"].get(check_id)
                ref_ok, _ = validate_resolution_for_instance(instance, existing_ref)
                if dec_epoch == live_epoch and ref_ok:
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
                # Stale decision from a rewound branch: discard before processing new branch.
                coc_state["decisions"].pop(check_id, None)
                coc_state["resolutions"].pop(check_id, None)

            # If already finalized via external route/timer, never overwrite or claim fresh resolution.
            if is_check_finalized(target):
                ref = build_check_resolution_ref(
                    instance,
                    target,
                    action_id=str(target.get("action_id") or ""),
                    target_ref=str(target.get("target_ref") or ""),
                )
                if _matches_external_decision(target, decision):
                    coc_state["decisions"][check_id] = {
                        "decision": decision,
                        "actor_uid": actor_uid,
                        "branch_epoch": live_epoch,
                        "resolution_id": ref["resolution_id"],
                        "resolved_at": datetime.now(timezone.utc).isoformat(),
                    }
                    self._record_final_resolution(instance, ref)
                    return {
                        "ok": True,
                        "already_resolved": True,
                        "check": deepcopy(target),
                        "resolution": ref,
                    }
                return {
                    "ok": False,
                    "code": "DECISION_ALREADY_RESOLVED",
                    "check": deepcopy(target),
                    "resolution": ref,
                }

            # Single-lock mutation execution.
            if decision == "spend_luck":
                res = _resolve_luck_decision_unlocked(
                    instance, check_id, actor_uid, spend=True, rule=rule, allow_gm=allow_gm,
                )
                if not res.get("ok"):
                    return {
                        "ok": False,
                        "code": res.get("code") or "LUCK_FAILED",
                        "error": res.get("error") or "",
                    }
            elif decision == "decline":
                if str(target.get("luck_decision") or "") == "pending":
                    res = _resolve_luck_decision_unlocked(
                        instance, check_id, actor_uid, spend=False, rule=rule, allow_gm=allow_gm,
                    )
                    if not res.get("ok"):
                        return {
                            "ok": False,
                            "code": res.get("code") or "DECLINE_FAILED",
                            "error": res.get("error") or "",
                        }
                if isinstance(target.get("push"), dict) and target["push"].get("status") in check_decisions.OPEN:
                    check_decisions.change(
                        instance,
                        check_id,
                        owner_uid,
                        "decline",
                        run_id=instance.run_id,
                        round_number=progression_state.round_value(instance),
                        expected_revision=int(target["push"].get("revision") or 0),
                    )
            elif decision == "push_self":
                # Quick self-Push requires Keeper authority (solo/self-GM or GM override); never open to ordinary players.
                if not is_gm_actor:
                    return {"ok": False, "code": "FORBIDDEN"}
                if not isinstance(target.get("push"), dict):
                    return {"ok": False, "code": "PUSH_UNAVAILABLE"}
                if target["push"].get("status") not in check_decisions.OPEN:
                    return {"ok": False, "code": "DECISION_ALREADY_RESOLVED"}
                rng = (lambda: int(reroll_value)) if reroll_value is not None else None
                check_decisions.change(
                    instance,
                    check_id,
                    owner_uid,
                    "self",
                    run_id=instance.run_id,
                    round_number=progression_state.round_value(instance),
                    expected_revision=int(target["push"].get("revision") or 0),
                    reason=push_reason,
                    consequence=push_consequence,
                    rng=rng,
                    viewer_is_gm=True,
                )

            if not is_check_finalized(target):
                return {"ok": False, "code": "CHECK_NOT_FINALIZED"}
            ref = build_check_resolution_ref(
                instance,
                target,
                action_id=str(target.get("action_id") or ""),
                target_ref=str(target.get("target_ref") or ""),
            )
            coc_state["decisions"][check_id] = {
                "decision": decision,
                "actor_uid": actor_uid,
                "branch_epoch": live_epoch,
                "resolution_id": ref["resolution_id"],
                "resolved_at": datetime.now(timezone.utc).isoformat(),
            }
            self._record_final_resolution(instance, ref)
            return {
                "ok": True,
                "already_resolved": False,
                "check": deepcopy(target),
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
        """Read-only lookup of a finalized resolution still valid for the active branch."""
        from src.engine.check_resolution import validate_resolution_for_instance

        coc_state = _read_coc7_state(instance)
        if coc_state is None:
            return None
        resolutions = coc_state.get("resolutions")
        if not isinstance(resolutions, Mapping):
            return None
        ref = resolutions.get(check_id)
        if not isinstance(ref, Mapping):
            return None
        valid, _reason = validate_resolution_for_instance(instance, ref)
        return deepcopy(dict(ref)) if valid else None

    # ---- Stage B professional CoC 7e methods ----

    def resolve_combined_roll(
        self,
        instance: Any,
        *,
        actor_uid: str,
        skill_keys: list[str],
        mode: str = "all",
        difficulty: str = "regular",
        roll_value: int | None = None,
        label: str = "",
    ) -> dict[str, Any]:
        from src.rulesets.coc7.rolls import resolve_combined_roll as _resolve

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return _resolve(
            instance, coc_state, actor_uid=actor_uid, skill_keys=skill_keys,
            mode=mode, difficulty=difficulty, roll_value=roll_value, label=label,
        )

    def resolve_group_luck(
        self,
        instance: Any,
        *,
        present_uids: list[str],
        difficulty: str = "regular",
        roll_value: int | None = None,
        label: str = "",
    ) -> dict[str, Any]:
        from src.rulesets.coc7.rolls import resolve_group_luck as _resolve

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return _resolve(
            instance, coc_state, present_uids=present_uids,
            difficulty=difficulty, roll_value=roll_value, label=label,
        )

    def apply_sanity_loss(
        self,
        instance: Any,
        *,
        actor_uid: str,
        raw_loss: int,
        source_key: str = "",
        source_max_loss: int | None = None,
        int_roll: int | None = None,
        bout_duration: int = 3,
        bout_mode: str = "realtime",
        symptom: str = "",
        phobia: str = "",
        mania: str = "",
        game_day: int | None = None,
    ) -> dict[str, Any]:
        from src.rulesets.coc7.sanity import apply_coc7_sanity_loss

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return apply_coc7_sanity_loss(
            instance, coc_state, actor_uid=actor_uid, raw_loss=raw_loss,
            source_key=source_key, source_max_loss=source_max_loss,
            int_roll=int_roll, bout_duration=bout_duration, bout_mode=bout_mode,
            symptom=symptom, phobia=phobia, mania=mania, game_day=game_day,
        )

    def advance_game_day(self, instance: Any, *, actor_uid: str, new_day: int) -> dict[str, Any]:
        from src.rulesets.coc7.sanity import advance_game_day as _advance

        if actor_uid not in (getattr(instance, "players", None) or {}):
            raise ValueError(f"unknown actor_uid: {actor_uid}")
        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        sheet = instance.get_character_sheet(actor_uid)
        return _advance(coc_state, actor_uid, sheet, new_day)

    def apply_psychotherapy(
        self,
        instance: Any,
        *,
        actor_uid: str,
        check_passed: bool,
        fumble: bool = False,
        gain_roll: int = 2,
        fumble_loss_roll: int = 3,
        clear_phobia: str = "",
        clear_mania: str = "",
    ) -> dict[str, Any]:
        from src.rulesets.coc7.sanity import apply_psychotherapy_recovery

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return apply_psychotherapy_recovery(
            instance, coc_state, actor_uid=actor_uid, check_passed=check_passed,
            fumble=fumble, gain_roll=gain_roll, fumble_loss_roll=fumble_loss_roll,
            clear_phobia=clear_phobia, clear_mania=clear_mania,
        )

    def evaluate_and_record_contact(
        self,
        instance: Any,
        *,
        actor_uid: str,
        domain: str,
        tier: str = "routine",
        preferred_skill: str = "persuade",
        check_succeeded: bool | None = None,
        contact_name: str = "",
        resolution_id: str = "",
    ) -> dict[str, Any]:
        from src.rulesets.coc7.contacts import adjudicate_contact_request, record_contact_outcome
        from src.rulesets.coc7.creation import _read_skill_value

        if actor_uid not in (getattr(instance, "players", None) or {}):
            raise ValueError(f"unknown actor_uid: {actor_uid}")
        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        sheet = instance.get_character_sheet(actor_uid)
        occ_id = str(sheet.get("occupation_id") or "")
        fallback_cr = int((sheet.get("derived") or {}).get("credit_rating", sheet.get("credit_rating", 0)) or 0)
        cr = _read_skill_value(sheet, "credit_rating", fallback_cr)
        adj = adjudicate_contact_request(
            occupation_id=occ_id, credit_rating=cr, domain=domain,
            tier=tier, preferred_skill=preferred_skill,
        )
        outcome = None
        if check_succeeded is not None:
            outcome = record_contact_outcome(
                coc_state, actor_uid=actor_uid, adjudication=adj,
                check_succeeded=bool(check_succeeded),
                branch_epoch=checks.branch_epoch(instance),
                resolution_id=resolution_id, contact_name=contact_name,
            )
        return {"adjudication": adj, "outcome": outcome}

    def evaluate_growth_check(
        self,
        instance: Any,
        *,
        actor_uid: str,
        check: Mapping[str, Any],
        excluded_skill_ids: list[str] | None = None,
        already_marked_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        from src.rulesets.coc7.growth import evaluate_skill_growth_eligibility

        if actor_uid not in (getattr(instance, "players", None) or {}):
            raise ValueError(f"unknown actor_uid: {actor_uid}")
        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        sheet = instance.get_character_sheet(actor_uid)
        ev = evaluate_skill_growth_eligibility(
            check, sheet,
            excluded_skill_ids=excluded_skill_ids or (),
            already_marked_ids=already_marked_ids or (),
        )
        entry = {
            "actor_uid": actor_uid,
            "check_id": str(check.get("check_id") or ""),
            **ev,
        }
        coc_state["growth_evaluations"].append(entry)
        return deepcopy(entry)

    def finale_preflight(self, instance: Any) -> list[str]:
        from src.localization.messages import t

        state = _read_coc7_state(instance) or {}
        if any((state.get(key) or {}).get("active") for key in ("combat", "chase")):
            return [t("rulesets.coc7.encounter_active", instance.language)]
        return []

    def settle_finale(self, instance: Any, receipt_id: str) -> dict[str, Any]:
        # The host owns skill rolls and private dossiers. Never copy them to a public receipt.
        blockers = self.finale_preflight(instance)
        if blockers:
            raise ValueError(blockers[0])
        return {"id": receipt_id, "runtime_id": self.runtime_id}

    def export_carryover(
        self,
        instance: Any,
        *,
        actor_uid: str,
        target_campaign_id: str = "",
    ) -> dict[str, Any]:
        from src.rulesets.coc7.growth import build_carryover_investigator

        coc_state = _read_coc7_state(instance) or {}
        return build_carryover_investigator(
            instance, coc_state, actor_uid, target_campaign_id=target_campaign_id,
        )

    # ---- Stage D Combat, Chase, and Mythos Tomes/Spells ----

    def start_combat(self, instance: Any, participants: list[Mapping[str, Any]]) -> dict[str, Any]:
        from src.rulesets.coc7.combat import start_combat as _start

        coc_state = _require_coc7_state(instance)
        encounter = coc_state.get("combat")
        if isinstance(encounter, Mapping) and encounter.get("active"):
            return {"ok": False, "reason": "encounter_already_active"}
        _ensure_before_round(coc_state)
        return _start(coc_state, [_with_sheet_hp(instance, actor) for actor in participants])

    def declare_melee(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.combat import declare_melee_attack

        return _combat_action(instance, declare_melee_attack, **kwargs)

    def defend_melee(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.combat import respond_melee_defense

        return _combat_action(instance, respond_melee_defense, **kwargs)

    def resolve_melee(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.combat import resolve_melee_exchange

        return _combat_action(instance, resolve_melee_exchange, **kwargs)

    def resolve_firearm(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.combat import resolve_firearm_attack

        return _combat_action(instance, resolve_firearm_attack, **kwargs)

    def clear_weapon_jam(self, instance: Any, *, actor_id: str) -> dict[str, Any]:
        from src.rulesets.coc7.combat import clear_weapon_jam as _clear

        return _combat_action(instance, _clear, actor_id=actor_id)

    def reload_weapon(self, instance: Any, *, actor_id: str) -> dict[str, Any]:
        from src.rulesets.coc7.combat import reload_weapon as _reload

        return _combat_action(instance, _reload, actor_id=actor_id)

    def pass_combat_turn(self, instance: Any, *, actor_id: str) -> dict[str, Any]:
        from src.rulesets.coc7.combat import pass_combat_turn as _pass

        return _combat_action(instance, _pass, actor_id=actor_id)

    def stabilize_combatant(
        self,
        instance: Any,
        *,
        target_id: str,
        check_passed: bool | None = None,
        actor_id: str | None = None,
        skill_value: int | None = None,
        roll_value: int | None = None,
    ) -> dict[str, Any]:
        from src.rulesets.coc7.combat import stabilize_dying

        return _combat_action(
            instance,
            stabilize_dying,
            target_id=target_id,
            check_passed=check_passed,
            actor_id=actor_id,
            skill_value=skill_value,
            roll_value=roll_value,
        )

    def finish_combat_encounter(self, instance: Any) -> dict[str, Any]:
        from src.rulesets.coc7.combat import finish_combat_encounter as _end

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return _end(coc_state)

    def start_chase(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.chase import start_chase as _start

        coc_state = _require_coc7_state(instance)
        encounter = coc_state.get("chase")
        if isinstance(encounter, Mapping) and encounter.get("active"):
            return {"ok": False, "reason": "encounter_already_active"}
        _ensure_before_round(coc_state)
        mode = str(kwargs.get("mode") or "on_foot")
        raw_participants = kwargs.get("participants") or []
        hydrated = [_with_chase_sheet_defaults(instance, actor, mode) for actor in raw_participants]
        return _start(coc_state, **{**kwargs, "participants": hydrated})

    def move_chase(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.chase import move_chase_participant

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        call_kwargs = dict(kwargs)
        actor_id = str(call_kwargs.get("actor_id") or "")
        if (
            call_kwargs.get("hazard_skill_value") is None
            and call_kwargs.get("hazard_skill_resolver") is None
            and actor_id in instance.players
        ):
            chase = coc_state.get("chase")
            actor = (chase.get("participants") or {}).get(actor_id) if isinstance(chase, Mapping) else None
            fallback_skill = int(actor.get("hazard_skill", 20)) if isinstance(actor, Mapping) else 20
            sheet = instance.get_character_sheet(actor_id)
            call_kwargs["hazard_skill_resolver"] = lambda skill_key: _sheet_skill(
                sheet,
                (str(skill_key),),
                fallback_skill,
            )
        return move_chase_participant(coc_state, **call_kwargs)

    def pass_chase_turn(self, instance: Any, *, actor_id: str) -> dict[str, Any]:
        from src.rulesets.coc7.chase import pass_chase_turn as _pass

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return _pass(coc_state, actor_id=actor_id)

    def end_chase(self, instance: Any) -> dict[str, Any]:
        from src.rulesets.coc7.chase import end_chase as _end

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return _end(coc_state)

    def study_tome(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.mythos import study_mythos_tome

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return study_mythos_tome(instance, coc_state, **kwargs)

    def cast_spell(self, instance: Any, **kwargs: Any) -> dict[str, Any]:
        from src.rulesets.coc7.mythos import cast_mythos_spell

        coc_state = _require_coc7_state(instance)
        _ensure_before_round(coc_state)
        return cast_mythos_spell(instance, coc_state, **kwargs)


# ---- Lifecycle hooks so rollback/abort/swipe cleanly rewind coc7 decisions & resolutions ----

def _settle_sanity(instance: Any, uid: str, sheet: dict, loss: int, *, rng: Any = None) -> None:
    from src.rulesets.coc7.sanity import apply_coc7_sanity_loss

    if loss <= 0 and sheet.get("sanity", 1) > 0:
        return
    state = _require_coc7_state(instance)
    _ensure_before_round(state)
    day = (getattr(instance, "world_state", {}).get("clock") or {}).get("day")
    apply_coc7_sanity_loss(
        instance, state, actor_uid=uid, raw_loss=max(0, loss), debited_sheet=sheet,
        game_day=day if type(day) is int else None,
        d100_fn=(lambda: rng.randint(1, 100)) if rng is not None else None,
    )


def _qualify_growth(instance: Any, check: dict, excluded: list, pending: list) -> bool:
    from src.engine.check_resolution import is_check_finalized

    if not is_check_finalized(check):
        return False
    uid = check["actor_uid"]
    state = _require_coc7_state(instance)
    previous = next((row for row in reversed(state["growth_evaluations"])
                     if row["actor_uid"] == uid and row["check_id"] == check["check_id"]), None)
    if previous is not None:
        return bool(previous["eligible"])
    marked = [m["skill_id"] for m in pending if m["actor_uid"] == uid]
    result = Coc7AdvancedRuntime().evaluate_growth_check(
        instance, actor_uid=uid, check=check, excluded_skill_ids=excluded, already_marked_ids=marked,
    )
    return bool(result["eligible"])


register_sanity_settler(COC7_RUNTIME_ID, _settle_sanity)
skill_growth.register_growth_filter(COC7_RUNTIME_ID, _qualify_growth)


def _on_coc7_round_begin(instance: Any) -> None:
    if ruleset_runtime.bound_runtime_id(instance) != COC7_RUNTIME_ID:
        return
    coc_state = _require_coc7_state(instance)
    coc_state["_before_round"] = _coc7_slice(coc_state)
    from src.rulesets.coc7.sanity import advance_bouts

    advance_bouts(instance, coc_state)


def _on_coc7_round_commit(instance: Any, entry: dict[str, Any], pre_snapshot: Any) -> None:
    del pre_snapshot
    if ruleset_runtime.bound_runtime_id(instance) != COC7_RUNTIME_ID:
        return
    coc_state = _require_coc7_state(instance)
    before = coc_state.get("_before_round")
    if not isinstance(before, dict):
        before = _coc7_slice(coc_state)
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_coc7_state"] = deepcopy(before)
    coc_state["_round_snapshots"][str(round_num)] = deepcopy(before)
    coc_state["_before_round"] = _coc7_slice(coc_state)


def _on_coc7_round_abort(instance: Any) -> bool:
    if ruleset_runtime.bound_runtime_id(instance) != COC7_RUNTIME_ID:
        return False
    coc_state = _require_coc7_state(instance)
    before = coc_state.get("_before_round")
    if isinstance(before, dict):
        _restore_coc7_slice(instance, coc_state, before)
        return True
    return False


def _on_coc7_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    if ruleset_runtime.bound_runtime_id(instance) != COC7_RUNTIME_ID:
        return
    coc_state = _require_coc7_state(instance)
    snap = None
    if isinstance(entry, Mapping) and isinstance(entry.get("pre_coc7_state"), Mapping):
        snap = entry["pre_coc7_state"]
    else:
        snap = coc_state.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        _restore_coc7_slice(instance, coc_state, snap)
        coc_state["_before_round"] = deepcopy(dict(snap))
    else:
        _restore_coc7_slice(instance, coc_state, {})
        coc_state["_before_round"] = _coc7_slice(coc_state)
    if source != module_hooks.REWIND_SOURCE_SWIPE:
        for key in list(coc_state.get("_round_snapshots", {}).keys()):
            try:
                if int(key) >= int(target_round):
                    coc_state["_round_snapshots"].pop(key, None)
            except ValueError:
                pass


def _project_coc7_combat_roster(instance: Any) -> list[dict[str, Any]]:
    from src.rulesets.coc7.llm_projection import project_coc7_combat_roster

    coc_state = _read_coc7_state(instance)
    return project_coc7_combat_roster(coc_state) if coc_state is not None else []


legacy_combat.register_combat_roster_projector(COC7_RUNTIME_ID, _project_coc7_combat_roster)

ruleset_runtime.register_round_lifecycle(
    _HOOK_OWNER, begin=_on_coc7_round_begin, commit=_on_coc7_round_commit,
    abort=_on_coc7_round_abort, rewind=_on_coc7_round_rewind,
)
