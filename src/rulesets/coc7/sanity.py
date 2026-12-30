"""Complete CoC 7e Sanity & Madness State Machine (Stage B).

Implements 02-Roadmap.md §4 requirements cleanly inside ``coc7:advanced``:
- Per-game-day cumulative SAN loss tracking (Indefinite Insanity at >= 1/5 day_start_san).
- Single-hit Temporary Insanity (>= 5 loss AND INT check succeeds).
- Bout of Madness tracking (real-time vs summary, duration, symptom, phobia/mania).
- Mythos-source habituation caps (repeated exposure to the same source caps out).
- Psychotherapy / Interlude recovery (1d3 gain up to 99 - Cthulhu Mythos; fumble -1d6).
- Strict separation of ``permanent_insanity`` (SAN == 0) from ``deceased`` (death).
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Callable, Mapping

from src.engine import dice_rng
from src.engine.modules import progression_state


def _default_actor_sanity(sheet: Mapping[str, Any], game_day: int = 1) -> dict[str, Any]:
    san = int(sheet.get("sanity", 50) if sheet.get("sanity") is not None else 50)
    return {
        "game_day": int(game_day),
        "day_start_san": san,
        "daily_loss": 0,
        "madness_state": "permanent_insanity" if san <= 0 else "sane",
        "permanent_insanity": san <= 0,
        "bout": None,
        "phobias": [],
        "manias": [],
        "mythos_habituation": {},
        "history": [],
        "therapy_history": [],
    }


def get_actor_sanity_state(
    coc_state: dict[str, Any],
    uid: str,
    sheet: Mapping[str, Any],
    *,
    game_day: int | None = None,
) -> dict[str, Any]:
    states = coc_state.setdefault("sanity_states", {})
    if not isinstance(states, dict):
        states = {}
        coc_state["sanity_states"] = states
    existing = states.get(uid)
    if not isinstance(existing, dict):
        existing = _default_actor_sanity(sheet, game_day=game_day if game_day is not None else 1)
        states[uid] = existing
    elif game_day is not None and int(game_day) > int(existing.get("game_day", 1)):
        advance_game_day(coc_state, uid, sheet, int(game_day))
    return existing


def advance_game_day(
    coc_state: dict[str, Any],
    uid: str,
    sheet: Mapping[str, Any],
    new_day: int,
) -> dict[str, Any]:
    """Advance an investigator's in-game day and reset their daily SAN loss counter."""
    state = get_actor_sanity_state(coc_state, uid, sheet)
    if int(new_day) <= int(state.get("game_day", 1)):
        return deepcopy(state)
    current_san = int(sheet.get("sanity", 50) if sheet.get("sanity") is not None else 50)
    state["game_day"] = int(new_day)
    state["day_start_san"] = current_san
    state["daily_loss"] = 0
    return deepcopy(state)


def apply_coc7_sanity_loss(
    instance: Any,
    coc_state: dict[str, Any],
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
    d100_fn: Callable[[], int] | None = None,
    debited_sheet: dict | None = None,
) -> dict[str, Any]:
    """Apply authoritative CoC 7e SAN loss with habituation, daily threshold, and bout state."""
    if actor_uid not in (getattr(instance, "players", None) or {}):
        raise ValueError(f"unknown actor_uid: {actor_uid}")
    if int(raw_loss) < 0:
        raise ValueError("raw_loss must be non-negative")

    sheet = deepcopy(instance.get_character_sheet(actor_uid)) if debited_sheet is None else debited_sheet
    if debited_sheet is not None:
        # The caller owns this draft, including unrelated edits and the resource ledger.
        # Reconstruct only the before-value for the daily threshold and history.
        sheet = {**debited_sheet, "sanity": int(debited_sheet["sanity"]) + raw_loss}
    state = get_actor_sanity_state(coc_state, actor_uid, sheet, game_day=game_day)

    clean_source = str(source_key or "").strip().casefold()
    requested = int(raw_loss)
    effective_loss = requested
    habituated_capped = False
    if clean_source and source_max_loss is not None and int(source_max_loss) >= 0:
        hab = state.setdefault("mythos_habituation", {})
        already = int(hab.get(clean_source, 0) or 0)
        remaining_cap = max(0, int(source_max_loss) - already)
        if effective_loss > remaining_cap:
            effective_loss = remaining_cap
            habituated_capped = True
        hab[clean_source] = already + effective_loss

    before_san = int(sheet.get("sanity", 50) if sheet.get("sanity") is not None else 50)
    after_san = max(0, before_san - effective_loss)
    sheet["sanity"] = after_san

    state["daily_loss"] = int(state.get("daily_loss", 0) or 0) + effective_loss
    day_start = max(1, int(state.get("day_start_san", before_san) or before_san))
    indefinite_threshold = max(1, day_start // 5)

    triggered = "none"
    from src.rulesets.coc7.creation import read_attribute

    raw_int = read_attribute(sheet.get("attributes"), "INT", 50)
    int_value = int(50 if isinstance(raw_int, bool) or raw_int is None else (raw_int or 50))
    int_check_used: dict[str, Any] | None = None

    if after_san <= 0:
        # Strict CoC 7e separation: SAN == 0 is permanent_insanity, NEVER sets deceased=True!
        state["madness_state"] = "permanent_insanity"
        state["permanent_insanity"] = True
        state["bout"] = {
            "active": True,
            "kind": "permanent",
            "mode": bout_mode,
            "duration_rounds": 0,
            "remaining_rounds": 0,
            "symptom": str(symptom or "permanent_insanity"),
        }
        sheet["permanent_insanity"] = True
        triggered = "permanent_insanity"
    elif state["daily_loss"] >= indefinite_threshold and effective_loss > 0:
        state["madness_state"] = "indefinite_insanity"
        triggered = "indefinite_insanity"
        state["bout"] = {
            "active": True,
            "kind": "indefinite",
            "mode": bout_mode,
            "duration_rounds": max(1, int(bout_duration)),
            "remaining_rounds": max(1, int(bout_duration)),
            "symptom": str(symptom or "indefinite_bout"),
        }
    elif effective_loss >= 5:
        if int_roll is not None:
            rolled_int = int(int_roll)
        elif d100_fn is not None:
            rolled_int = int(d100_fn())
        else:
            rolled_int = int(dice_rng.roll_die(100))
        int_passed = rolled_int <= int_value
        int_check_used = {"roll": rolled_int, "threshold": int_value, "passed": int_passed}
        if int_passed:
            if state["madness_state"] == "sane":
                state["madness_state"] = "temporary_insanity"
            triggered = "temporary_insanity"
            state["bout"] = {
                "active": True,
                "kind": "temporary",
                "mode": bout_mode,
                "duration_rounds": max(1, int(bout_duration)),
                "remaining_rounds": max(1, int(bout_duration)),
                "symptom": str(symptom or "temporary_bout"),
            }

    if triggered in {"temporary_insanity", "indefinite_insanity", "permanent_insanity"}:
        if phobia and phobia not in state["phobias"]:
            state["phobias"].append(str(phobia))
        if mania and mania not in state["manias"]:
            state["manias"].append(str(mania))

    # Sync non-lethal madness summary onto sheet without touching `deceased`.
    sheet["madness_state"] = state["madness_state"]
    if debited_sheet is None:
        instance.set_character_sheet(actor_uid, sheet)
    else:
        debited_sheet.update(sheet)

    event = {
        "event_id": f"san_{uuid.uuid4().hex[:12]}",
        "actor_uid": actor_uid,
        "round": progression_state.round_value(instance),
        "game_day": state["game_day"],
        "source_key": clean_source,
        "requested_loss": requested,
        "effective_loss": effective_loss,
        "habituated_capped": habituated_capped,
        "before_san": before_san,
        "after_san": after_san,
        "daily_loss": state["daily_loss"],
        "indefinite_threshold": indefinite_threshold,
        "int_check": int_check_used,
        "triggered": triggered,
        "madness_state": state["madness_state"],
        "permanent_insanity": bool(state["permanent_insanity"]),
        "deceased": bool(sheet.get("deceased", False)),
        "at": datetime.now(timezone.utc).isoformat(),
    }
    state.setdefault("history", []).append(event)
    if triggered != "none":
        from src.engine.modules import perception
        from src.localization.messages import t

        state["bout"]["started_round"] = progression_state.round_value(instance)
        previous = state.pop("bout_overlay", "")
        if previous:
            perception.resolve_overlay(instance, previous)
        overlay = perception.add_personal_overlay(
            instance, actor_uid=actor_uid, source_reason=event["event_id"],
            distorted_text=symptom or t("rulesets.coc7.bout", getattr(instance, "language", "")),
        )
        state["bout_overlay"] = overlay["overlay_id"]
    return {
        "event": deepcopy(event),
        "state": deepcopy(state),
        "recommend_perception_overlay": triggered in {"temporary_insanity", "indefinite_insanity", "permanent_insanity"},
    }


def apply_psychotherapy_recovery(
    instance: Any,
    coc_state: dict[str, Any],
    *,
    actor_uid: str,
    check_passed: bool,
    fumble: bool = False,
    gain_roll: int = 2,
    fumble_loss_roll: int = 3,
    clear_phobia: str = "",
    clear_mania: str = "",
) -> dict[str, Any]:
    """Resolve interlude/psychotherapy SAN recovery capped at 99 - Cthulhu Mythos."""
    if actor_uid not in (getattr(instance, "players", None) or {}):
        raise ValueError(f"unknown actor_uid: {actor_uid}")

    sheet = deepcopy(instance.get_character_sheet(actor_uid))
    state = get_actor_sanity_state(coc_state, actor_uid, sheet)
    if state.get("permanent_insanity"):
        return {
            "ok": False,
            "reason": "permanent_insanity_cannot_recover",
            "state": deepcopy(state),
        }

    mythos = 0
    for row in sheet.get("skills") or ():
        if isinstance(row, Mapping) and str(row.get("key") or row.get("id") or "").casefold() == "cthulhu_mythos":
            mythos = int(row.get("value", 0) or 0)
            break
    san_cap = max(0, 99 - mythos)
    before_san = int(sheet.get("sanity", 50) if sheet.get("sanity") is not None else 50)

    delta = 0
    cleared_indefinite = False
    if fumble:
        delta = -max(1, min(6, int(fumble_loss_roll)))
        after_san = max(0, before_san + delta)
        if after_san <= 0:
            state["permanent_insanity"] = True
            state["madness_state"] = "permanent_insanity"
            state["bout"] = {
                "active": True,
                "kind": "permanent",
                "mode": "summary",
                "duration_rounds": 0,
                "remaining_rounds": 0,
                "symptom": "permanent_insanity",
            }
            sheet["permanent_insanity"] = True
    elif check_passed:
        delta = max(1, min(3, int(gain_roll)))
        after_san = min(san_cap, before_san + delta)
        if state.get("madness_state") == "indefinite_insanity":
            state["madness_state"] = "sane"
            state["bout"] = None
            overlay = state.pop("bout_overlay", "")
            if overlay:
                from src.engine.modules import perception

                perception.resolve_overlay(instance, overlay)
            cleared_indefinite = True
        if clear_phobia and clear_phobia in state.get("phobias", []):
            state["phobias"].remove(clear_phobia)
        if clear_mania and clear_mania in state.get("manias", []):
            state["manias"].remove(clear_mania)
    else:
        after_san = before_san

    sheet["sanity"] = after_san
    sheet["madness_state"] = state["madness_state"]
    instance.set_character_sheet(actor_uid, sheet)

    receipt = {
        "therapy_id": f"thp_{uuid.uuid4().hex[:12]}",
        "actor_uid": actor_uid,
        "check_passed": bool(check_passed),
        "fumble": bool(fumble),
        "before_san": before_san,
        "after_san": after_san,
        "san_cap": san_cap,
        "delta": after_san - before_san,
        "cleared_indefinite": cleared_indefinite,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    state.setdefault("therapy_history", []).append(receipt)
    return {"ok": True, "receipt": deepcopy(receipt), "state": deepcopy(state)}


def project_sanity_for_viewer(
    coc_state: Mapping[str, Any],
    instance: Any,
    viewer_uid: str,
    *,
    viewer_is_gm: bool = False,
) -> dict[str, Any]:
    """Viewer-scoped projection: seats only see their own sanity details; GM sees all."""
    raw_states = coc_state.get("sanity_states")
    states = raw_states if isinstance(raw_states, Mapping) else {}
    players = getattr(instance, "players", None) or {}

    def _entry_for(uid: str) -> dict[str, Any]:
        sheet = instance.get_character_sheet(uid) if uid in players else {}
        st = states.get(uid) if isinstance(states.get(uid), Mapping) else _default_actor_sanity(sheet)
        san = int(sheet.get("sanity", st.get("day_start_san", 50)) if sheet.get("sanity") is not None else 50)
        day_start = max(1, int(st.get("day_start_san", san) or san))
        return {
            "actor_uid": uid,
            "sanity": san,
            "max_sanity": int(sheet.get("max_sanity", 99) or 99),
            "game_day": int(st.get("game_day", 1) or 1),
            "day_start_san": day_start,
            "daily_loss": int(st.get("daily_loss", 0) or 0),
            "indefinite_threshold": max(1, day_start // 5),
            "madness_state": str(st.get("madness_state") or "sane"),
            "permanent_insanity": bool(st.get("permanent_insanity", False)),
            "deceased": bool(sheet.get("deceased", False)),
            "bout": deepcopy(st.get("bout")),
            "phobias": list(st.get("phobias") or []),
            "manias": list(st.get("manias") or []),
            "mythos_habituation": dict(st.get("mythos_habituation") or {}),
        }

    if viewer_is_gm:
        return {uid: _entry_for(uid) for uid in players}
    if viewer_uid and viewer_uid in players:
        return {viewer_uid: _entry_for(viewer_uid)}
    return {}


def advance_bouts(instance: Any, coc_state: dict) -> None:
    from src.engine.modules import perception

    day = (getattr(instance, "world_state", {}).get("clock") or {}).get("day")
    for uid, state in coc_state.get("sanity_states", {}).items():
        if uid not in instance.players:
            continue
        sheet = instance.get_character_sheet(uid)
        if type(day) is int and day > state.get("game_day", 1):
            advance_game_day(coc_state, uid, sheet, day)
        bout = state.get("bout") or {}
        if not bout.get("active") or bout.get("kind") == "permanent":
            continue
        turn = progression_state.round_value(instance)
        if bout.get("started_round") == turn or bout.get("last_tick") == turn:
            continue
        bout["last_tick"] = turn
        bout["remaining_rounds"] = max(0, int(bout.get("remaining_rounds", 0)) - 1)
        if not bout["remaining_rounds"]:
            bout["active"] = False
            overlay = state.pop("bout_overlay", "")
            if overlay:
                perception.resolve_overlay(instance, overlay)
