"""CoC 7e Mythos Tomes & Spellcasting Mechanics (Stage D).

Pure mechanical resolution and costs (zero copyrighted lore or spell texts):
- Tome initial reading vs full study weeks, Cthulhu Mythos gain, SAN cost, spell unlock.
- Spellcasting: verifies known spell, deducts MP (optional HP overflow burn),
  applies SAN cost via Stage B ``apply_coc7_sanity_loss`` (triggering daily threshold
  & madness automatically), and logs casting outcome.
"""
from __future__ import annotations

import uuid
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from src.rulesets.coc7.sanity import apply_coc7_sanity_loss


def _upsert_mythos_skill(sheet: dict[str, Any], gain: int) -> int:
    skills = sheet.setdefault("skills", [])
    for row in skills:
        if isinstance(row, dict) and str(row.get("key") or row.get("id") or "").casefold() == "cthulhu_mythos":
            cur = int(row.get("value", 0) or 0)
            nxt = min(99, cur + max(0, int(gain)))
            row["value"] = nxt
            sheet["max_sanity"] = max(0, 99 - nxt)
            sheet["sanity"] = min(int(sheet.get("sanity", 0) or 0), sheet["max_sanity"])
            return nxt
    nxt = min(99, max(0, int(gain)))
    skills.append({"id": "cthulhu_mythos", "key": "cthulhu_mythos", "name": "Cthulhu Mythos", "value": nxt})
    sheet["max_sanity"] = max(0, 99 - nxt)
    sheet["sanity"] = min(int(sheet.get("sanity", 0) or 0), sheet["max_sanity"])
    return nxt


def study_mythos_tome(
    instance: Any,
    coc_state: dict[str, Any],
    *,
    actor_uid: str,
    tome_id: str,
    stage: str = "initial",
    san_loss: int = 2,
    mythos_gain: int = 2,
    study_weeks: int = 4,
    unlocked_spells: Sequence[str] = (),
    int_roll: int | None = None,
) -> dict[str, Any]:
    """Resolve initial reading or full study of a Mythos tome (idempotent per tome+stage)."""
    if actor_uid not in (getattr(instance, "players", None) or {}):
        raise ValueError(f"unknown actor_uid: {actor_uid}")
    clean_tome = str(tome_id or "").strip()
    clean_stage = str(stage or "initial").strip().casefold()
    if not clean_tome or clean_stage not in {"initial", "full"}:
        raise ValueError("valid tome_id and stage ('initial'|'full') are required")

    mythos_bucket = coc_state.setdefault("mythos", {"studied": {}, "known_spells": {}, "casts": []})
    actor_studied = mythos_bucket.setdefault("studied", {}).setdefault(actor_uid, {})
    tome_key = f"{clean_tome}:{clean_stage}"
    if tome_key in actor_studied:
        return {"ok": True, "already_studied": True, "receipt": deepcopy(actor_studied[tome_key])}

    # 1) Apply Cthulhu Mythos skill gain & recalculate max_sanity (99 - Mythos).
    sheet = deepcopy(instance.get_character_sheet(actor_uid))
    new_mythos = _upsert_mythos_skill(sheet, int(mythos_gain))
    instance.set_character_sheet(actor_uid, sheet)

    # 2) Apply SAN cost through Stage B authoritative sanity state machine.
    san_res = apply_coc7_sanity_loss(
        instance,
        coc_state,
        actor_uid=actor_uid,
        raw_loss=max(0, int(san_loss)),
        source_key=f"tome:{clean_tome}",
        int_roll=int_roll,
    )

    # 3) Unlock spells on full study.
    learned: list[str] = []
    if clean_stage == "full":
        known = mythos_bucket.setdefault("known_spells", {}).setdefault(actor_uid, [])
        for sp in unlocked_spells:
            sid = str(sp or "").strip()
            if sid and sid not in known:
                known.append(sid)
                learned.append(sid)

    receipt = {
        "study_id": f"tome_{uuid.uuid4().hex[:10]}",
        "actor_uid": actor_uid,
        "tome_id": clean_tome,
        "stage": clean_stage,
        "study_weeks": int(study_weeks) if clean_stage == "full" else 0,
        "mythos_after": new_mythos,
        "san_event": san_res["event"],
        "learned_spells": learned,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    actor_studied[tome_key] = receipt
    return {"ok": True, "already_studied": False, "receipt": deepcopy(receipt)}


def cast_mythos_spell(
    instance: Any,
    coc_state: dict[str, Any],
    *,
    actor_uid: str,
    spell_id: str,
    mp_cost: int = 3,
    san_cost: int = 2,
    allow_hp_burn: bool = False,
    int_roll: int | None = None,
) -> dict[str, Any]:
    """Cast a known Mythos spell deducting MP (optional HP burn) and SAN via Stage B sanity engine."""
    if actor_uid not in (getattr(instance, "players", None) or {}):
        raise ValueError(f"unknown actor_uid: {actor_uid}")
    sid = str(spell_id or "").strip()
    if not sid:
        raise ValueError("spell_id is required")

    mythos_bucket = coc_state.setdefault("mythos", {"studied": {}, "known_spells": {}, "casts": []})
    known = mythos_bucket.setdefault("known_spells", {}).get(actor_uid, [])
    if sid not in known:
        return {"ok": False, "reason": "spell_not_known"}

    sheet = deepcopy(instance.get_character_sheet(actor_uid))
    cur_mp = int(sheet.get("mp", 0) or 0)
    cur_hp = int(sheet.get("hp", 0) or 0)
    req_mp = max(0, int(mp_cost))
    hp_burned = 0

    if cur_mp >= req_mp:
        sheet["mp"] = cur_mp - req_mp
    else:
        shortfall = req_mp - cur_mp
        if not allow_hp_burn or cur_hp <= shortfall:
            return {"ok": False, "reason": "insufficient_mp", "mp": cur_mp, "required_mp": req_mp}
        sheet["mp"] = 0
        sheet["hp"] = cur_hp - shortfall
        hp_burned = shortfall

    instance.set_character_sheet(actor_uid, sheet)
    san_res = apply_coc7_sanity_loss(
        instance,
        coc_state,
        actor_uid=actor_uid,
        raw_loss=max(0, int(san_cost)),
        source_key=f"spell:{sid}",
        int_roll=int_roll,
    )

    cast_record = {
        "cast_id": f"cst_{uuid.uuid4().hex[:10]}",
        "actor_uid": actor_uid,
        "spell_id": sid,
        "mp_spent": req_mp - hp_burned,
        "hp_burned": hp_burned,
        "san_event": san_res["event"],
        "at": datetime.now(timezone.utc).isoformat(),
    }
    mythos_bucket.setdefault("casts", []).append(cast_record)
    return {"ok": True, "cast": deepcopy(cast_record)}
