"""Lorebook GM-secret reveal gate and anti-spoiler guard (Layers 2 & 3).

Layer 1 lives in ``context_builder.py`` (audience-separated Lorebook sections
and disclosure discipline). This module owns:

- Layer 2 (reveal gate): parsing optional ``extensions.diceframe_spoiler`` on
  GM-only entries so sealed secrets stay out of LLM context (or downgrade to a
  safe ``public_summary``) until configured round/clue conditions are met.
- Layer 3 (output guard): checking generated public narration against active
  ``sealed_terms`` so premature spoilers can be caught and rewritten before
  reaching players.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from src.engine import module_hooks, progression
from src.knowledge.visibility import classify_audience

SPOILER_EXTENSION_KEY = "diceframe_spoiler"
SPOILER_ISSUE_PREFIX = "spoiler:leaked_term:"


@dataclass(frozen=True)
class SpoilerPolicy:
    sealed: bool = False
    reveal_after_round: int = 0
    required_clues: tuple[str, ...] = ()
    public_summary: str = ""
    sealed_terms: tuple[str, ...] = ()

    @property
    def active(self) -> bool:
        return bool(
            self.sealed
            or self.reveal_after_round > 0
            or self.required_clues
            or self.public_summary
            or self.sealed_terms
        )


def _as_dict(raw: object) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            decoded = json.loads(text)
        except (ValueError, TypeError):
            return {}
        return decoded if isinstance(decoded, dict) else {}
    return {}


def _clean_string_list(raw: object, *, limit: int = 24) -> tuple[str, ...]:
    if isinstance(raw, str):
        items = [part.strip() for part in raw.replace("，", ",").split(",")]
    elif isinstance(raw, (list, tuple, set)):
        items = [str(item or "").strip() for item in raw]
    else:
        return ()
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if not item:
            continue
        key = item.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= limit:
            break
    return tuple(out)


def parse_spoiler_policy(entry: object) -> SpoilerPolicy:
    """Extract normalized ``diceframe_spoiler`` metadata from a lorebook entry."""
    if not isinstance(entry, dict):
        return SpoilerPolicy()
    extensions = _as_dict(entry.get("extensions")) or _as_dict(entry.get("extensions_json"))
    raw = _as_dict(extensions.get(SPOILER_EXTENSION_KEY))
    if not raw:
        return SpoilerPolicy()
    try:
        reveal_after = max(0, int(raw.get("reveal_after_round") or 0))
    except (TypeError, ValueError):
        reveal_after = 0
    return SpoilerPolicy(
        sealed=bool(raw.get("sealed", False)),
        reveal_after_round=reveal_after,
        required_clues=_clean_string_list(raw.get("required_clues")),
        public_summary=str(raw.get("public_summary") or "").strip()[:1200],
        sealed_terms=_clean_string_list(raw.get("sealed_terms")),
    )


def _known_party_evidence_text(instance: Any, actions_text: str = "") -> str:
    """Collect authoritative party facts/items/clues that may unlock a sealed entry.

    Player input (`actions_text`) is intentionally excluded: player speech is an
    action attempt, not established world truth, so mentioning a clue name in an
    action cannot bypass spoiler gates.
    """
    _ = actions_text
    chunks: list[str] = [str(getattr(instance, "scene", "") or "")]
    players = getattr(instance, "players", None)
    if isinstance(players, dict):
        for pdata in players.values():
            if not isinstance(pdata, dict):
                continue
            sheet = pdata.get("character_sheet")
            if not isinstance(sheet, dict):
                continue
            for field in ("key_items", "inventory"):
                vals = sheet.get(field)
                if isinstance(vals, list):
                    chunks.extend(str(item or "") for item in vals[:40])
    try:
        confirmed = module_hooks.read_value(instance, module_hooks.CONFIRMED_ITEMS) or []
        if isinstance(confirmed, list):
            chunks.extend(str(item or "") for item in confirmed[-40:])
    except Exception:
        pass
    try:
        ws = module_hooks.read_value(instance, module_hooks.WORLD_STATE)
        if isinstance(ws, dict):
            facts = ws.get("facts")
            if isinstance(facts, dict):
                for key, fact in facts.items():
                    if isinstance(fact, dict) and str(fact.get("visibility") or "public") == "public":
                        chunks.append(str(key))
                        chunks.append(str(fact.get("value") or ""))
    except Exception:
        pass
    log = getattr(instance, "log", None)
    if isinstance(log, list):
        for entry in log:
            if isinstance(entry, dict):
                gm_resp = str(entry.get("gm_response") or "")
                if gm_resp:
                    chunks.append(gm_resp)
                changes = entry.get("state_changes")
                if isinstance(changes, list):
                    chunks.extend(str(item or "") for item in changes if item)
    return "\n".join(part for part in chunks if part).casefold()


def evaluate_spoiler_gate(
    entry: dict[str, Any],
    instance: Any,
    actions_text: str = "",
    *,
    evidence_haystack: str | None = None,
) -> tuple[bool, dict[str, Any] | None, tuple[str, ...]]:
    """Evaluate whether a GM-only entry is unlocked for this round.

    Returns ``(unlocked, projected_entry_or_none, active_sealed_terms)``.
    Public and character-scoped entries are unaffected.
    """
    if classify_audience(entry) != "gm":
        return True, entry, ()
    policy = parse_spoiler_policy(entry)
    if not policy.active:
        return True, entry, ()

    current_round = 0
    try:
        current_round = int(progression.current_round(instance) or 0)
    except Exception:
        current_round = int(getattr(instance, "round_number", 0) or 0)

    round_ok = policy.reveal_after_round <= 0 or current_round >= policy.reveal_after_round
    clues_ok = True
    if policy.required_clues:
        haystack = (
            evidence_haystack
            if evidence_haystack is not None
            else _known_party_evidence_text(instance, actions_text)
        )
        clues_ok = all(clue.casefold() in haystack for clue in policy.required_clues)

    has_unlock_condition = policy.reveal_after_round > 0 or bool(policy.required_clues)
    if policy.sealed:
        unlocked = has_unlock_condition and round_ok and clues_ok
    else:
        unlocked = round_ok and clues_ok

    if unlocked:
        return True, entry, ()

    if policy.public_summary:
        surface = dict(entry)
        surface["content"] = policy.public_summary
        surface["_spoiler_surface_only"] = True
        return False, surface, policy.sealed_terms
    return False, None, policy.sealed_terms


def apply_gm_spoiler_gates(
    entries: Sequence[dict[str, Any]],
    instance: Any,
    actions_text: str = "",
) -> tuple[list[dict[str, Any]], list[str]]:
    """Filter/downgrade sealed GM entries and collect active ``sealed_terms``."""
    haystack: str | None = None
    kept: list[dict[str, Any]] = []
    sealed_terms: list[str] = []
    seen_terms: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        policy = parse_spoiler_policy(entry)
        if policy.required_clues and haystack is None:
            haystack = _known_party_evidence_text(instance, actions_text)
        _unlocked, projected, terms = evaluate_spoiler_gate(
            entry, instance, actions_text, evidence_haystack=haystack,
        )
        if projected is not None:
            kept.append(projected)
        for term in terms:
            key = term.casefold()
            if key not in seen_terms:
                seen_terms.add(key)
                sealed_terms.append(term)
    return kept, sealed_terms


def detect_spoiler_leaks(
    narration: str,
    sealed_terms: Iterable[str],
    *,
    allowed_context: str = "",
) -> list[str]:
    """Return issue codes for sealed terms that leaked into public narration.

    Terms already explicitly mentioned by the player in ``allowed_context``
    are exempted so the GM can naturally react to player speech without looping.
    """
    text = str(narration or "").strip()
    if not text:
        return []
    lower_text = text.casefold()
    lower_allowed = str(allowed_context or "").casefold()
    issues: list[str] = []
    for raw_term in sealed_terms:
        term = str(raw_term or "").strip()
        if len(term) < 2:
            continue
        needle = term.casefold()
        if needle in lower_allowed:
            continue
        if needle in lower_text:
            issues.append(f"{SPOILER_ISSUE_PREFIX}{term}")
            if len(issues) >= 4:
                break
    return issues
