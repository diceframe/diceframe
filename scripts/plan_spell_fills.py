"""Turn the spell gap ledger into a fill queue instead of a hunt.

One spell at a time is how this line has run so far: read the coverage report,
eyeball a bucket, pick a couple of ids, read their prose, judge each by hand.
That works for five spells and does not scale to the ~258 still missing.  This
script is the batch front-end for that work:

* **Lane** every unresolved spell from the ledger (already shipped) and the
  proposal generator (already shipped) -- not from a new opinion.  Each spell
  lands in exactly one lane: ``narrative``, ``primitive:<missing>`` (what the
  ledger says the bucket still lacks) or, when the ledger says nothing is
  missing, ``ready`` / ``review``.
* **Flag** the prose clauses a proposal does *not* cover yet: area geometry,
  repeat saves, upcast targets, creature-type gates, menus, movement, summons,
  action economy.  A flag is a hint to read the sentence -- not a verdict that
  the spell is impossible.
* **Draft** a candidate ``spell_effects`` row when the parsed fields fit one
  mode's shape and the catalog metadata (range, concentration, duration) can
  be read mechanically.  The draft is a reviewed starting point: it is never
  written to the catalog here, and ``apply_spell_fill_batch.py`` is the only
  writer.

The lane split is deliberately strict.  ``ready`` means: the ledger names no
missing primitive, the proposal resolves to one mode, the shape's required keys
are present, the metadata parsed, and no uncovered flag remains.  Everything
else that the ledger says is data-only is ``review`` with reasons -- a short
list a person can read in one sitting.  The tool proposes; the reviewer decides
and the applier writes.

Usage::

    python scripts/plan_spell_fills.py                  # lanes and counts
    python scripts/plan_spell_fills.py --lane review    # ids in one lane
    python scripts/plan_spell_fills.py --spell bane     # one worksheet card
    python scripts/plan_spell_fills.py --json           # full machine output
    python scripts/plan_spell_fills.py --manifest ready # drafts as a batch
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES  # noqa: E402

CONTENT = ROOT / "templates/rulesets/dnd2024_srd/content"
SPELL_CATALOG = CONTENT / "spell_catalogs/srd_spells.json"
DESCRIPTIONS = CONTENT / "spell_catalogs/srd_spell_descriptions.json"
GAP_LEDGER = CONTENT / "spell_catalogs/spell_gap.json"
PROPOSALS = CONTENT / "spell_catalogs/spell_effect_proposals.json"
COMBAT_CATALOG = CONTENT / "combat_catalogs/srd_combat_core.json"

#: 固定键序，与 ``propose_spell_effects.py`` 的字段序和同 mode 兄弟条目保持
#: 一致：草稿是人审对象，稳定的顺序比字母序省眼。
_KEY_ORDER = (
    "mode", "save", "damage", "upcast_damage", "damage_type", "half_on_success",
    "healing", "upcast_healing", "add_spell_ability", "temp_hp", "upcast_flat",
    "range_kind", "range", "target_count", "target_scope", "upcast_target_count",
    "condition", "condition_duration", "concentration", "duration_rounds",
    "ends_on_damage", "save_repeat", "save_repeat_at", "target_creature_types",
)

#: 目录里的固定时长写法 → ``condition_duration`` 词（见 ``timeunits.py``）。
_CONDITION_DURATIONS = {
    "1 round": "1_round",
    "1 minute": "1_minute",
    "10 minutes": "10_minute",
    "1 hour": "1_hour",
    "8 hours": "8_hour",
    "24 hours": "24_hour",
}

#: 一条残余机制检查：名字、原文模式、草稿里能"认领"它的键（或 ``mode=<x>``）。
#: 命中且没有被草稿认领 → 进 ``flags``，草稿就不算 ready。
_RESIDUAL_CHECKS: tuple[tuple[str, re.Pattern[str], tuple[str, ...]], ...] = (
    ("damage_dice", re.compile(r"\b\d+d\d+(?:\s*\+\s*\d+)?\s+[A-Za-z]+\s+damage"), ("damage",)),
    (
        "half_on_success",
        re.compile(r"half as much damage on a successful|Successful Save:\s*Half as much"),
        ("half_on_success",),
    ),
    ("healing", re.compile(r"regains? .*Hit Points?|restore up to", re.IGNORECASE), ("healing",)),
    ("temp_hit_points", re.compile(r"Temporary Hit Points"), ("temp_hp",)),
    (
        "upcast",
        re.compile(r"for each (?:spell )?slot level above"),
        ("upcast_damage", "upcast_healing", "upcast_flat"),
    ),
    (
        "upcast_targets",
        re.compile(r"(?:one|an) additional (?:Beast|creature|target|object)|target one additional"),
        ("upcast_target_count",),
    ),
    (
        "area_geometry",
        re.compile(r"\b(?:cone|sphere|cube|cylinder|line|wall|emanation|radius|circle)\b", re.IGNORECASE),
        ("mode=area", "mode=obscuring_zone"),
    ),
    (
        "repeat_save",
        re.compile(r"repeats? the (?:saving throw|save)|at the end of each of its turns|end of each of its turns"),
        ("save_repeat",),
    ),
    (
        "creature_type_gate",
        re.compile(
            r"\b(?:Humanoid|Beast|Fiend|Undead|Celestial|Fey|Dragon|Giant|Plant|Ooze|Construct"
            r"|Elemental|Aberration|Monstrosity)s?\b",
        ),
        ("target_creature_types",),
    ),
    (
        "ends_on_damage",
        re.compile(r"deals? damage to the target|target takes damage|one of your allies deals damage"),
        ("ends_on_damage",),
    ),
    (
        "summon_or_conjure",
        re.compile(r"\b(?:conjure|summon|stat block|appears|appear in|spectral|duplicate of you)\b", re.IGNORECASE),
        ("mode=summon",),
    ),
    (
        "movement_or_speed",
        re.compile(r"\b(?:Speed|teleport|flying|fly|climb|swim|levitat|falls?|difficult terrain)\b"),
        ("mode=teleport",),
    ),
    (
        "action_economy",
        re.compile(
            r"\b(?:Bonus Action|Magic Action|Reaction|takes? the \w+ action|can take a|can make an? additional)\b",
        ),
        ("cast_dash",),
    ),
    (
        "attack_roll",
        re.compile(r"\b(?:attack roll|spell attack|attack against)\b"),
        ("mode=spell_attack",),
    ),
    (
        "option_menu",
        re.compile(r"•|Choose one of the following|one of the following (?:effects|options)|Choose one:"),
        ("options",),
    ),
    ("hit_point_max", re.compile(r"Hit Point maximum"), ("hp_max",)),
    (
        "revive",
        re.compile(r"\b(?:returns? to life|comes back to life|reviv|dead body|corpse)\b", re.IGNORECASE),
        ("mode=revive",),
    ),
    (
        "dispel_or_remove",
        re.compile(r"\b(?:dispel|removes? (?:the )?(?:curse|condition)|removes_conditions)\b", re.IGNORECASE),
        ("removes_conditions",),
    ),
    (
        "restriction_clause",
        re.compile(r"\b(?:can't|cannot|unless|must succeed|instead)\b", re.IGNORECASE),
        (),
    ),
)


@dataclass(frozen=True)
class Card:
    """One unresolved spell's fill worksheet."""

    spell_id: str
    level: int
    bucket: str
    primitives: tuple[str, ...]
    lane: str
    proposal: dict[str, Any] | None
    candidate_modes: tuple[str, ...]
    draft: dict[str, Any] | None
    reasons: tuple[str, ...]
    flags: tuple[str, ...]

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.spell_id,
            "level": self.level,
            "bucket": self.bucket,
            "primitives": list(self.primitives),
            "lane": self.lane,
            "proposal": self.proposal,
            "candidate_modes": list(self.candidate_modes),
            "draft": self.draft,
            "reasons": list(self.reasons),
            "flags": list(self.flags),
        }


def _read(path: Path) -> Any:
    if not path.is_file():
        raise SystemExit(f"missing content file: {path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SystemExit(f"{path} is not valid JSON: {exc}") from exc


def _spells() -> dict[str, dict[str, Any]]:
    data = _read(SPELL_CATALOG)
    entries = data.get("spells") if isinstance(data, dict) else None
    if not isinstance(entries, list) or not entries:
        raise SystemExit(f"{SPELL_CATALOG} declares no spells")
    return {str(entry["id"]): entry for entry in entries}


def _descriptions() -> dict[str, str]:
    data = _read(DESCRIPTIONS)
    raw = data.get("spells") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raise SystemExit(f"{DESCRIPTIONS} has no spells map")
    texts: dict[str, str] = {}
    for spell_id, entry in raw.items():
        if not isinstance(entry, dict):
            continue
        parts: list[str] = []
        for key in ("desc", "higher_level"):
            value = entry.get(key)
            if isinstance(value, list):
                parts.extend(str(part) for part in value)
            elif value:
                parts.append(str(value))
        texts[str(spell_id)] = re.sub(r"\s+", " ", " ".join(parts)).strip()
    return texts


def _effects() -> dict[str, dict[str, Any]]:
    data = _read(COMBAT_CATALOG)
    effects = data.get("spell_effects") if isinstance(data, dict) else None
    if not isinstance(effects, dict):
        raise SystemExit(f"{COMBAT_CATALOG} has no spell_effects map")
    return effects


def _ledger() -> dict[str, Any]:
    data = _read(GAP_LEDGER)
    if not isinstance(data, dict):
        raise SystemExit(f"{GAP_LEDGER} must be an object")
    if not isinstance(data.get("buckets"), dict) or not isinstance(data.get("spells"), dict):
        raise SystemExit(f"{GAP_LEDGER} needs buckets and spells maps")
    return data


def _proposals() -> dict[str, dict[str, Any]]:
    data = _read(PROPOSALS)
    raw = data.get("proposals") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        raise SystemExit(f"{PROPOSALS} has no proposals map")
    return raw


def _primitives(ledger: dict[str, Any], spell_id: str, bucket: str) -> tuple[str, ...]:
    overrides = ledger.get("overrides") or {}
    override = overrides.get(spell_id)
    if isinstance(override, list):
        return tuple(str(value) for value in override)
    entry = ledger["buckets"].get(bucket) or {}
    default = entry.get("missing_primitives") or []
    return tuple(str(value) for value in default)


def _parse_range(entry: dict[str, Any]) -> tuple[str, int] | None:
    text = str(entry.get("range") or "").strip()
    if text == "Self":
        return ("self", 5)
    if text == "Touch":
        return ("touch", 5)
    match = re.fullmatch(r"(\d+) feet", text)
    if match is not None:
        return ("feet", int(match.group(1)))
    return None


def _duration_mapping(entry: dict[str, Any]) -> tuple[str | None, bool]:
    """``(condition_duration, unmapped)`` from the catalog's duration column."""

    text = str(entry.get("duration") or "").strip()
    if text == "Instantaneous":
        return (None, False)
    if bool(entry.get("concentration")):
        return ("concentration", False)
    mapped = _CONDITION_DURATIONS.get(text)
    return (mapped, mapped is None)


def _pick_mode(proposal: dict[str, Any]) -> str | None:
    """The one mode a proposal unambiguously resolves to, or ``None``."""

    modes = [str(mode) for mode in proposal.get("modes") or [] if str(mode) in SPELL_MODE_SHAPES]
    if len(modes) == 1:
        return modes[0]
    fields = proposal.get("fields") or {}
    for key, mode in (
        ("save", "saving_throw"),
        ("healing", "healing"),
        ("temp_hp", "temp_hp"),
    ):
        if key in fields and mode in modes:
            return mode
    if proposal.get("resolution") == "attack" and "spell_attack" in modes:
        return "spell_attack"
    return None


def _covered(names: tuple[str, ...], draft: dict[str, Any]) -> bool:
    for name in names:
        if name.startswith("mode="):
            if draft.get("mode") == name[len("mode="):]:
                return True
        elif name in draft:
            return True
    return False


def _flags(text: str, draft: dict[str, Any] | None) -> tuple[str, ...]:
    if not text:
        return ()
    covered = draft or {}
    return tuple(
        name
        for name, pattern, keys in _RESIDUAL_CHECKS
        if pattern.search(text) is not None and not _covered(keys, covered)
    )


def _draft(
    entry: dict[str, Any], proposal: dict[str, Any], mode: str,
) -> tuple[dict[str, Any] | None, list[str]]:
    """A candidate row from proposal + catalog metadata, plus blocking reasons."""

    shape = SPELL_MODE_SHAPES[mode]
    reasons: list[str] = []
    draft: dict[str, Any] = {"mode": mode}
    for key, value in (proposal.get("fields") or {}).items():
        if key in shape.keys:
            draft[key] = value

    rng = _parse_range(entry)
    if rng is None:
        reasons.append(f"range-unparsed:{entry.get('range')}")
    else:
        draft["range_kind"], draft["range"] = rng

    if "condition" in draft:
        duration, unmapped = _duration_mapping(entry)
        if bool(entry.get("concentration")):
            if "concentration" in shape.keys:
                draft["concentration"] = True
            else:
                reasons.append("concentration-not-carried")
        if duration is not None and "condition_duration" in shape.keys:
            draft["condition_duration"] = duration
        elif unmapped:
            reasons.append(f"duration-unmapped:{entry.get('duration')}")
        elif duration is not None:
            reasons.append("condition-duration-not-carried")

    missing = sorted(shape.required - set(draft))
    if missing:
        reasons.append("missing-required:" + ",".join(missing))
    unsupported = sorted(set(draft) - shape.keys)
    if unsupported:
        reasons.append("outside-shape:" + ",".join(unsupported))
    ordered = {key: draft[key] for key in _KEY_ORDER if key in draft}
    return (ordered if not reasons else None), reasons


def build_plan() -> dict[str, Any]:
    spells = _spells()
    texts = _descriptions()
    effects = _effects()
    ledger = _ledger()
    proposals = _proposals()

    cards: dict[str, Card] = {}
    lanes: dict[str, list[str]] = {}
    for spell_id, bucket in sorted(ledger["spells"].items()):
        if spell_id in effects:
            continue
        if spell_id not in spells:
            raise SystemExit(f"spell gap ledger names {spell_id!r}, not in the spell catalog")
        entry = spells[spell_id]
        primitives = _primitives(ledger, spell_id, str(bucket))
        proposal = proposals.get(spell_id)
        reasons: list[str] = []
        candidate_modes: tuple[str, ...] = ()
        draft: dict[str, Any] | None = None
        mode: str | None = None
        if proposal is None:
            reasons.append("no-proposal")
        else:
            candidate_modes = tuple(str(m) for m in proposal.get("modes") or [])
            mode = _pick_mode(proposal)
            if mode is None:
                reasons.append(
                    "no-mode" if not candidate_modes else "ambiguous-mode:" + ",".join(candidate_modes),
                )
            else:
                draft, draft_reasons = _draft(entry, proposal, mode)
                reasons.extend(draft_reasons)
        flags = _flags(texts.get(spell_id, ""), draft)
        if draft is not None and flags:
            reasons.extend(flags)

        if primitives in ((), ("narrative",)):
            lane = "narrative" if primitives == ("narrative",) else ("ready" if draft is not None and not reasons else "review")
        else:
            lane = "primitive:" + "+".join(primitives)
        cards[spell_id] = Card(
            spell_id=spell_id,
            level=int(entry.get("level") or 0),
            bucket=str(bucket),
            primitives=primitives,
            lane=lane,
            proposal=proposal,
            candidate_modes=candidate_modes,
            draft=draft,
            reasons=tuple(reasons),
            flags=flags,
        )
        lanes.setdefault(lane, []).append(spell_id)

    for ids in lanes.values():
        ids.sort(key=lambda sid: (cards[sid].level, sid))
    return {
        "totals": {
            "spells": len(spells),
            "settled": len(effects),
            "missing": len(cards),
        },
        "lanes": dict(sorted(lanes.items(), key=lambda kv: (kv[0] not in ("ready", "review"), kv[0]))),
        "cards": cards,
    }


def _card_text(card: Card, text: str) -> str:
    lines = [
        f"== {card.spell_id}  (L{card.level}, ledger: {card.bucket}, lane: {card.lane})",
        "   缺什么：" + (", ".join(card.primitives) if card.primitives else "（账本说无）"),
    ]
    if card.proposal is None:
        lines.append("   提案：无（散文里没有可机械解析的字段）")
    else:
        lines.append(f"   提案：resolution={card.proposal.get('resolution')} fields={json.dumps(card.proposal.get('fields'), ensure_ascii=False)}")
        lines.append(f"   候选 mode：{list(card.candidate_modes) or '（无）'}")
    lines.append("   草稿：" + (json.dumps(card.draft, ensure_ascii=False) if card.draft else "（无，原因见下）"))
    if card.reasons:
        lines.append("   待核：" + ", ".join(card.reasons))
    lines.append("   原文：" + (text or "（无原文）"))
    return "\n".join(lines)


def _print_summary(plan: dict[str, Any]) -> None:
    totals = plan["totals"]
    cards: dict[str, Card] = plan["cards"]
    lanes: dict[str, list[str]] = plan["lanes"]
    print(f"法术缺口 {totals['missing']} 条（目录 {totals['spells']}，已落地 {totals['settled']}）")
    ready = lanes.get("ready", [])
    review = lanes.get("review", [])
    narrative = lanes.get("narrative", [])
    primitives = {lane: ids for lane, ids in lanes.items() if lane.startswith("primitive:")}
    print(f"  ready       {len(ready)}   （账本无原语 + 提案/形状/元数据全过，可出草稿）")
    print(f"  review      {len(review)}   （账本无原语，但还有待核原因）")
    print(f"  narrative   {len(narrative)}")
    print(f"  primitive   {sum(len(ids) for ids in primitives.values())}   （{len(primitives)} 个原语组合）")
    if ready:
        print("\n== ready ==")
        for spell_id in ready:
            card = cards[spell_id]
            print(f"  {spell_id} (L{card.level}): {json.dumps(card.draft, ensure_ascii=False)}")
    if review:
        print("\n== review（账本无原语，逐条待核原因）==")
        for spell_id in review:
            card = cards[spell_id]
            print(f"  {spell_id} (L{card.level}): " + ", ".join(card.reasons))
    if narrative:
        print("\n== narrative（不做机械）==")
        print("  " + ", ".join(narrative))
    if primitives:
        print("\n== primitive（按缺的原语分组）==")
        for lane, ids in sorted(primitives.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            print(f"  {lane[len('primitive:'):]}（{len(ids)}）")
            print("    " + ", ".join(f"{sid}(L{cards[sid].level})" for sid in ids))


def _manifest(plan: dict[str, Any], selector: str) -> dict[str, Any]:
    cards: dict[str, Card] = plan["cards"]
    lanes: dict[str, list[str]] = plan["lanes"]
    if selector in lanes:
        ids = list(lanes[selector])
    else:
        ids = [part.strip() for part in selector.split(",") if part.strip()]
    missing = [sid for sid in ids if sid not in cards]
    if missing:
        raise SystemExit("not an unresolved ledger spell: " + ", ".join(missing))
    drafts = {sid: cards[sid].draft for sid in ids if cards[sid].draft is not None}
    if not drafts:
        raise SystemExit(f"no draft available in {selector!r}; review those spells with --spell")
    return {"spell_effects": drafts}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="机器可读的完整队列")
    parser.add_argument("--lane", metavar="LANE", help="只列出某条 lane 的法术 id")
    parser.add_argument("--spell", metavar="ID", help="打印一条法术的填量卡")
    parser.add_argument(
        "--manifest", metavar="LANE|ID,ID",
        help="把该 lane / 这些 id 的草稿打印成 apply_spell_fill_batch.py 可吃的清单 JSON",
    )
    args = parser.parse_args(argv)

    plan = build_plan()
    cards: dict[str, Card] = plan["cards"]

    if args.spell:
        card = cards.get(args.spell)
        if card is None:
            raise SystemExit(
                f"not an unresolved ledger spell: {args.spell} "
                "(already settled or unknown)",
            )
        print(_card_text(card, _descriptions().get(args.spell, "")))
        return 0

    if args.lane:
        ids = plan["lanes"].get(args.lane)
        if ids is None:
            known = ", ".join(plan["lanes"])
            raise SystemExit(f"unknown lane {args.lane!r}; known: {known}")
        for spell_id in ids:
            card = cards[spell_id]
            suffix = ("  " + ", ".join(card.reasons)) if card.reasons else ""
            print(f"{spell_id} L{card.level}{suffix}")
        return 0

    if args.manifest:
        print(json.dumps(_manifest(plan, args.manifest), ensure_ascii=False, indent=2))
        return 0

    if args.json:
        payload = {
            "totals": plan["totals"],
            "lanes": plan["lanes"],
            "spells": {sid: card.as_json() for sid, card in cards.items()},
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    _print_summary(plan)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
