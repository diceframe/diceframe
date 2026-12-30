"""Rule-neutral Authorable Interactive Puzzles (Stage D, 02-Roadmap.md §4).

Declarative puzzle templates executed strictly on the server with ZERO arbitrary code
execution from content packs:
- Kinds: ``code_lock``, ``ordering``, ``matching``, ``clue_synthesis``.
- Non-GM projections NEVER include the authoritative ``solution``.
- Tracks attempt limits, locks out when exhausted, and grants rewards idempotently ONCE
  (world flags and/or authorized investigation evidence facets).
"""
from __future__ import annotations

import re
import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping

from src.engine import module_hooks
from src.engine.module_state import (
    ModuleStateError,
    ModuleStateSpec,
    get_module_state,
    register_module_state,
)
import src.engine.modules.progression_state as progression_state

MODULE_NAME = "puzzles"
SCHEMA_VERSION = 1
VALID_KINDS: frozenset[str] = frozenset({"code_lock", "ordering", "matching", "clue_synthesis"})
_FACT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")
_MAX_WORLD_FACTS = 512


def _set_world_flag(instance: Any, key: str) -> bool:
    """Write a canonical boolean fact into ``instance.world_state`` without circular imports."""
    ws = getattr(instance, "world_state", None)
    if not isinstance(ws, dict):
        return True
    if not _FACT_KEY_RE.fullmatch(key):
        return False
    facts = ws.get("facts")
    if not isinstance(facts, dict):
        facts = {}
        ws["facts"] = facts
    if key not in facts and len(facts) >= _MAX_WORLD_FACTS:
        return False
    previous = facts.get(key)
    visibility = str(previous["visibility"]) if isinstance(previous, Mapping) and previous.get("visibility") in ("public", "gm") else "public"
    try:
        revision = int(ws.get("revision") or 0) + 1
    except (TypeError, ValueError):
        revision = 1
    ws["revision"] = revision
    facts[key] = {
        "value": True,
        "visibility": visibility,
        "source_round": progression_state.round_value(instance),
        "updated_revision": revision,
    }
    ws["facts"] = {k: facts[k] for k in sorted(facts)}
    return True


def fresh() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "puzzles": {},
        "granted_rewards": {},
        "_before_round": None,
        "_round_snapshots": {},
    }


def ensure(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return fresh()
    if type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        return dict(raw)
    out = dict(raw)
    for k in ("puzzles", "granted_rewards", "_round_snapshots"):
        if not isinstance(out.get(k), dict):
            out[k] = {}
    return out


def _require_v1(raw: Any) -> dict[str, Any]:
    if raw is None:
        return fresh()
    if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int or raw["schema_version"] != SCHEMA_VERSION:
        raise ModuleStateError("unsupported puzzles schema")
    return ensure(raw)


def require_writable(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is not None:
        _require_v1(raw)


def _slice(slot: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "puzzles": deepcopy(slot.get("puzzles") or {}),
        "granted_rewards": deepcopy(slot.get("granted_rewards") or {}),
    }


def _ensure_before_round(slot: dict[str, Any]) -> None:
    if slot.get("_before_round") is None:
        slot["_before_round"] = _slice(slot)


def register_puzzle(instance: Any, spec: Mapping[str, Any]) -> dict[str, Any]:
    """Register a declarative interactive puzzle with server-side solution & reward."""
    require_writable(instance)
    if not isinstance(spec, Mapping):
        raise ValueError("puzzle spec must be an object")
    kind = str(spec.get("kind") or "").strip().casefold()
    if kind not in VALID_KINDS:
        raise ValueError(f"unsupported puzzle kind: {kind!r}")
    title = str(spec.get("title") or "").strip()
    if not title or "solution" not in spec:
        raise ValueError("puzzle requires title and solution")

    solution = spec["solution"]
    if kind == "code_lock" and (type(solution) not in (str, int) or not str(solution).strip()):
        raise ValueError("invalid lock code")
    if kind in ("ordering", "clue_synthesis") and (
        not isinstance(solution, list) or not solution or any(not str(x).strip() for x in solution)
    ):
        raise ValueError("invalid solution list")
    if kind == "matching" and (not isinstance(solution, Mapping) or not solution):
        raise ValueError("invalid matching solution")
    pid = str(spec.get("puzzle_id") or "").strip() or f"puz_{uuid.uuid4().hex[:12]}"
    max_attempts = max(0, int(spec.get("max_attempts", 3)))
    puzzle = {
        "puzzle_id": pid,
        "kind": kind,
        "title": title,
        "prompt": str(spec.get("prompt") or "").strip(),
        "options": deepcopy(spec.get("options") or []),
        "solution": deepcopy(spec["solution"]),
        "max_attempts": max_attempts,
        "attempts_used": 0,
        "status": "active",
        "solved_by": "",
        "reward": deepcopy(spec.get("reward") or {}),
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    if pid in slot["puzzles"] or pid in slot["granted_rewards"]:
        raise ValueError("duplicate puzzle_id")
    slot["puzzles"][pid] = puzzle
    return deepcopy(puzzle)


def _check_solution(puzzle: Mapping[str, Any], answer: Any, instance: Any, actor_uid: str) -> bool:
    kind = str(puzzle.get("kind") or "")
    sol = puzzle.get("solution")
    if kind == "code_lock":
        return type(answer) in (str, int) and str(answer).strip().casefold() == str(sol).strip().casefold()
    if kind == "ordering":
        if not isinstance(answer, list) or not isinstance(sol, list):
            return False
        return [str(x).strip() for x in answer] == [str(x).strip() for x in sol]
    if kind == "matching":
        if not isinstance(answer, Mapping) or not isinstance(sol, Mapping):
            return False
        return {str(k).strip(): str(v).strip() for k, v in answer.items()} == {
            str(k).strip(): str(v).strip() for k, v in sol.items()
        }
    if kind == "clue_synthesis":
        if not isinstance(answer, list) or not isinstance(sol, list):
            return False
        # Verify the actor actually holds authorization for every cited evidence item!
        import src.engine.modules.investigation as investigation

        proj = investigation.project_for_viewer(instance, actor_uid, viewer_is_gm=False, include_notes=False)
        authorized_ids = {str(item.get("item_id") or "") for item in (proj.get("items") or [])}
        submitted = {str(x).strip() for x in answer if str(x).strip()}
        required = {str(x).strip() for x in sol if str(x).strip()}
        return submitted == required and submitted.issubset(authorized_ids)
    return False


def submit_attempt(
    instance: Any,
    *,
    puzzle_id: str,
    actor_uid: str,
    answer: Any,
) -> dict[str, Any]:
    """Validate one puzzle attempt on the server and grant its reward at most once."""
    require_writable(instance)
    if actor_uid not in (getattr(instance, "players", None) or {}):
        raise ValueError(f"unknown actor_uid: {actor_uid}")

    slot = get_module_state(instance, MODULE_NAME)
    _ensure_before_round(slot)
    pid = str(puzzle_id or "").strip()
    puzzle = (slot.get("puzzles") or {}).get(pid)
    if not isinstance(puzzle, dict):
        return {"ok": False, "reason": "puzzle_not_found"}

    if puzzle.get("status") == "solved":
        return {
            "ok": True,
            "solved": True,
            "already_solved": True,
            "reward_granted": False,
        }
    if puzzle.get("status") == "locked":
        return {"ok": False, "solved": False, "reason": "puzzle_locked"}

    correct = _check_solution(puzzle, answer, instance, actor_uid)
    if not correct:
        puzzle["attempts_used"] += 1
        max_att = int(puzzle.get("max_attempts", 0))
        if max_att > 0 and puzzle["attempts_used"] >= max_att:
            puzzle["status"] = "locked"
        return {
            "ok": True,
            "solved": False,
            "already_solved": False,
            "status": puzzle["status"],
            "attempts_used": puzzle["attempts_used"],
            "attempts_remaining": max(0, max_att - puzzle["attempts_used"]) if max_att > 0 else None,
        }

    reward_receipt = None
    if pid not in slot["granted_rewards"]:
        reward = puzzle.get("reward") if isinstance(puzzle.get("reward"), Mapping) else {}
        reward_receipt = {
            "puzzle_id": pid,
            "actor_uid": actor_uid,
            "flag": str(reward.get("flag") or ""),
            "evidence_grant": None,
            "granted_at": datetime.now(timezone.utc).isoformat(),
        }
        ev_item = str(reward.get("grant_item_id") or "").strip()
        ev_facet = str(reward.get("grant_facet_id") or "").strip()
        if bool(ev_item) != bool(ev_facet):
            return {"ok": False, "solved": False, "reward_granted": False, "reason": "reward_unavailable"}
        flag = str(reward.get("flag") or "").strip()
        if flag and isinstance(getattr(instance, "world_state", None), dict) and not _FACT_KEY_RE.fullmatch(flag):
            return {"ok": False, "solved": False, "reward_granted": False, "reason": "reward_unavailable"}
        if ev_item and ev_facet:
            import src.engine.modules.investigation as investigation

            reward_receipt["evidence_grant"] = investigation.grant_evidence_facet(
                instance,
                item_id=ev_item,
                facet_id=ev_facet,
                recipient_uid=actor_uid,
                source_action_id=f"puzzle:{pid}",
            )
            if not reward_receipt["evidence_grant"].get("ok"):
                return {"ok": False, "solved": False, "reward_granted": False, "reason": "reward_unavailable"}
        if flag and not _set_world_flag(instance, flag):
            return {"ok": False, "solved": False, "reward_granted": False, "reason": "reward_unavailable"}
        slot["granted_rewards"][pid] = reward_receipt

    puzzle["attempts_used"] += 1
    puzzle["status"] = "solved"
    puzzle["solved_by"] = actor_uid

    return {
        "ok": True,
        "solved": True,
        "already_solved": False,
        "status": "solved",
        "reward_granted": reward_receipt is not None,
        "reward": deepcopy(reward_receipt),
    }


def project_for_viewer(instance: Any, *, viewer_is_gm: bool = False) -> dict[str, Any]:
    """Return puzzles to viewer; NEVER include ``solution`` for non-GM clients."""
    raw = instance.modules.get(MODULE_NAME)
    slot = _require_v1(raw)
    items: list[dict[str, Any]] = []
    for p in (slot.get("puzzles") or {}).values():
        if not isinstance(p, Mapping):
            continue
        view = {
            "puzzle_id": p["puzzle_id"],
            "kind": p["kind"],
            "title": p["title"],
            "prompt": p.get("prompt", ""),
            "options": deepcopy(p.get("options") or []),
            "max_attempts": int(p.get("max_attempts", 0)),
            "attempts_used": int(p.get("attempts_used", 0)),
            "status": str(p.get("status") or "active"),
            "solved_by": str(p.get("solved_by") or ""),
        }
        if viewer_is_gm:
            view["solution"] = deepcopy(p.get("solution"))
            view["reward"] = deepcopy(p.get("reward") or {})
        items.append(view)
    return {"schema_version": SCHEMA_VERSION, "puzzles": items}


def _on_round_begin(instance: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_commit(instance: Any, entry: dict[str, Any], _pre: Any) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    before = slot.get("_before_round") if isinstance(slot.get("_before_round"), dict) else _slice(slot)
    if before == _slice(slot) and before == _slice(fresh()):
        return
    round_num = int(entry.get("round", progression_state.round_value(instance)) or 0)
    entry["pre_puzzles"] = deepcopy(before)
    slot["_round_snapshots"][str(round_num)] = deepcopy(before)
    slot["_before_round"] = _slice(slot)
    instance.modules[MODULE_NAME] = slot


def _on_round_abort(instance: Any) -> bool:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return False
    slot = _require_v1(raw)
    before = slot.get("_before_round")
    if isinstance(before, dict):
        slot["puzzles"] = deepcopy(before.get("puzzles") or {})
        slot["granted_rewards"] = deepcopy(before.get("granted_rewards") or {})
        instance.modules[MODULE_NAME] = slot
        return True
    return False


def _on_round_rewind(instance: Any, entry: Any, target_round: int, source: str) -> None:
    raw = instance.modules.get(MODULE_NAME)
    if raw is None:
        return
    slot = _require_v1(raw)
    snap = entry.get("pre_puzzles") if isinstance(entry, Mapping) and isinstance(entry.get("pre_puzzles"), Mapping) else slot.get("_round_snapshots", {}).get(str(target_round))
    if isinstance(snap, Mapping):
        slot["puzzles"] = deepcopy(snap.get("puzzles") or {})
        slot["granted_rewards"] = deepcopy(snap.get("granted_rewards") or {})
        slot["_before_round"] = deepcopy(dict(snap))
    else:
        slot["puzzles"] = {}
        slot["granted_rewards"] = {}
        slot["_before_round"] = _slice(slot)
    if source != module_hooks.REWIND_SOURCE_SWIPE:
        for key in list(slot.get("_round_snapshots", {}).keys()):
            try:
                if int(key) >= int(target_round):
                    slot["_round_snapshots"].pop(key, None)
            except ValueError:
                pass
    instance.modules[MODULE_NAME] = slot


def _on_instance_reset(instance: Any) -> None:
    require_writable(instance)
    instance.modules[MODULE_NAME] = fresh()


register_module_state(ModuleStateSpec(MODULE_NAME, SCHEMA_VERSION, fresh, ensure))
module_hooks.register(module_hooks.AUTHORITATIVE_WRITE_ALLOWED, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.ROUND_PROCESSING_BEGIN, MODULE_NAME, _on_round_begin)
module_hooks.register(module_hooks.ROUND_COMMIT, MODULE_NAME, _on_round_commit)
module_hooks.register(module_hooks.ROUND_ABORT, MODULE_NAME, _on_round_abort)
module_hooks.register(module_hooks.ROUND_REWIND_RESTORE, MODULE_NAME, _on_round_rewind)
module_hooks.register(module_hooks.ROUND_RECOVERY_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_NEW_RUN_PREFLIGHT, MODULE_NAME, require_writable)
module_hooks.register(module_hooks.INSTANCE_RESET, MODULE_NAME, _on_instance_reset)
