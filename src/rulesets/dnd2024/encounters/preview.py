"""S5: what an encounter costs, asked before the fight exists.

Two questions live at the same door and are deliberately answered apart:

* **would it start** -- asked of ``combat.start`` itself, by running its real
  validator on a forked aggregate. A preview that re-implemented the door would
  be a second copy of the door, and the copy is the one that goes stale.
* **what does it cost** -- asked of :class:`EncounterPricing`, which never
  decides anything.

They must stay separate because they disagree on purpose. A designer's preset is
never refused at runtime (S4 §3), yet it can be priced far past the party's
whole budget -- the GM still deserves the number. And a roster can be perfectly
affordable and still refused, because the story forbids an encounter. A price is
not a permission, and a permission is not a price.

The declared ``difficulty`` label is reported *beside* the computed tier and is
never mapped onto it. The two vocabularies are different on purpose (presets say
``standard`` / ``lethal``; the budget says ``moderate`` / ``beyond``), and a
translation table would put a guess exactly where the label stopped being
trustworthy -- which is the problem S2 set out to fix.

Nothing here writes: the validator runs on a fork, no event ledger entry is
minted, no revision moves, and the returned payload is plain data.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from src.engine.staged_transaction import fork_domain_state

from .budget import EncounterBudgetError, Verdict
from .gate import EncounterPricing

#: The only intent this module will dry-run. See ``preview_encounter_start``.
PREVIEWABLE_INTENT = "combat.start"
#: The spend tiers the table treats as overwhelming. ``blocked`` is the hard
#: refusal; these two are the top of the price scale. The warning shown to
#: players and the constraint handed to the GM narrator both read this one
#: predicate rather than inventing a second threshold.
HIGH_RISK_TIERS = frozenset({"high", "beyond"})


def is_high_risk_difficulty(difficulty: str, *, blocked: bool = False) -> bool:
    """Whether a priced roster has crossed from ordinary into overwhelming."""

    return bool(blocked) or str(difficulty or "") in HIGH_RISK_TIERS


@dataclass(frozen=True)
class EncounterPreview:
    """The number a roster costs, plus the names that could not be priced."""

    source: str
    declared_difficulty: str
    verdict: Verdict | None
    unpriced: tuple[str, ...] = ()
    roster: tuple[dict[str, Any], ...] = ()

    @property
    def priced(self) -> bool:
        # ``verdict is None`` 是"没有结论"，与"结论是便宜"必须能分开读。
        return self.verdict is not None

    @property
    def blocked(self) -> bool:
        return bool(self.verdict is not None and self.verdict.blocked)

    @property
    def difficulty(self) -> str:
        return "" if self.verdict is None else self.verdict.difficulty

    @property
    def xp(self) -> int:
        return 0 if self.verdict is None else self.verdict.xp

    @property
    def high_risk(self) -> bool:
        """Overwhelming or blocked; an unpriced roster is not called either way."""

        return self.verdict is not None and is_high_risk_difficulty(
            self.difficulty, blocked=self.blocked,
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "declared_difficulty": self.declared_difficulty,
            "difficulty": self.difficulty,
            "xp": self.xp,
            "thresholds": dict(self.verdict.thresholds) if self.verdict else {},
            "blocked": self.blocked,
            "reasons": list(self.verdict.reasons) if self.verdict else [],
            "unpriced": list(self.unpriced),
            "roster": [dict(item) for item in self.roster],
        }


def preview_roster(
    pricing: EncounterPricing,
    roster: Sequence[Mapping[str, Any]],
    *,
    source: str,
    declared_difficulty: str = "",
) -> EncounterPreview:
    """Price one candidate roster. Never raises for "cannot be priced"."""

    result = pricing.price(list(roster))
    return EncounterPreview(
        source=source,
        declared_difficulty=str(declared_difficulty or ""),
        verdict=result.verdict,
        unpriced=result.unpriced,
        roster=tuple(_summarise(entry) for entry in roster if isinstance(entry, Mapping)),
    )


def preview_encounter_start(
    runtime: Any,
    instance: Any,
    intent: Mapping[str, Any],
    requester_id: str,
    *,
    requester_is_gm: bool = False,
) -> dict[str, Any]:
    """Dry-run one ``combat.start`` and report both answers.

    ``runtime`` is the ruleset runtime this call belongs to; it is typed loosely
    because importing it here would close a cycle (the runtime already imports
    this package).

    Three things make this a dry run rather than a second opinion:

    * the intent goes through the same preparation the write path uses, so a
      client cannot preview as someone else and GM-only fields are stripped
      here exactly as they are there;
    * the verdict comes from the runtime's own ``validate_intent`` -- a preview
      that says "it would start" therefore cannot disagree with the door that
      later refuses it;
    * nothing is committed: the validator runs on a forked aggregate, so even a
      validator that initialises state leaves the live table untouched.

    Authority: only ``combat.start`` is previewable, and its permission (GM
    only) lives inside the validator. This is deliberately *not* a generic
    "would my action work" oracle -- such a channel would have to re-run the web
    layer's seat admission first, and this must never become the place where
    that question gets asked by accident.

    A non-GM caller gets ``would_start=False`` ("only the GM can start combat"),
    and whether it also gets a price depends on where the roster comes from: a
    roster carried in the intent is priced anyway, while a preset is not,
    because the preset catalog is GM-projected and the projection withholds it.
    That is the viewer gate doing the work structurally instead of by
    remembering to check.

    The GM flag is not the caller's to assert on its own. The door authorises
    a GM act on one fact, ``submitted_by == gm_uid``, so a caller that claims
    the role under another id is read as a non-GM here: the roster and the
    price of a preset are GM-only, and this function must not be the place
    where a flag hands them out. Seat admission itself still belongs to the
    web layer that calls this.
    """

    if requester_is_gm and (
        not requester_id or requester_id != str(getattr(instance, "gm_uid", "") or "")
    ):
        requester_is_gm = False
    prepared = runtime.prepare_intent_submission(
        deepcopy(dict(intent)), requester_id, requester_is_gm, instance,
    )
    if not isinstance(prepared, dict):
        raise ValueError("runtime returned an invalid prepared intent")
    if str(prepared.get("type") or "") != PREVIEWABLE_INTENT:
        raise ValueError(f"only {PREVIEWABLE_INTENT} can be previewed")
    prepared["submitted_by"] = requester_id

    staged = fork_domain_state(instance)
    validation = runtime.validate_intent(staged, prepared)
    ok = bool(validation.get("ok"))
    payload: dict[str, Any] = {
        "ok": ok,
        "would_start": ok,
        "code": str(validation.get("code") or ""),
        "error": str(validation.get("error") or ""),
        "preview": None,
        "pricing_error": "",
    }

    roster, source, declared = _candidate_roster(
        runtime, staged, prepared, requester_id, requester_is_gm,
    )
    if not roster:
        return payload
    locale = str(getattr(instance, "language", "") or "")
    try:
        content_loader = getattr(runtime, "_content_bundle", None)
        bundle = (
            content_loader(locale, staged)
            if callable(content_loader)
            else runtime.load_bundle(locale)
        )
        pricing = EncounterPricing.for_instance(staged, bundle)
        payload["preview"] = preview_roster(
            pricing, roster, source=source, declared_difficulty=declared,
        ).as_dict()
    except EncounterBudgetError as exc:
        # "算不出价"本身就是要报告的事实，不是一个 500：预算表缺失，或者这份
        # roster 的形状定价层读不了（空队伍、count 为 0）。校验层已经因为同一件
        # 事拒了这次 start（见 ``validation_encounter._validate_encounter_budget``），
        # 这里只是把它如实带回去，不再抛第二次。
        payload["preview"] = None
        payload["pricing_error"] = str(exc)
    return payload


def _candidate_roster(
    runtime: Any,
    instance: Any,
    prepared: Mapping[str, Any],
    requester_id: str,
    requester_is_gm: bool,
) -> tuple[list[Mapping[str, Any]], str, str]:
    """The roster this start would field, and where it came from.

    A preset's roster is read from the *expanded* catalog entry, i.e. the same
    objects ``combat.start`` resolves -- not re-expanded here. Two expansions of
    one preset is how a preview ends up pricing a creature the fight never sees.
    """

    preset_id = str(prepared.get("encounter_preset_id") or "")
    if not preset_id:
        enemies = prepared.get("enemies")
        return (
            [entry for entry in enemies if isinstance(entry, Mapping)]
            if isinstance(enemies, list) else [],
            "roster",
            "",
        )
    view = runtime.gameplay_view(instance, requester_id, requester_is_gm)
    presets = view.get("encounter_presets") if isinstance(view, Mapping) else None
    for preset in presets or []:
        if not isinstance(preset, Mapping) or str(preset.get("id") or "") != preset_id:
            continue
        enemies = preset.get("enemies")
        return (
            [entry for entry in enemies if isinstance(entry, Mapping)]
            if isinstance(enemies, list) else [],
            "preset",
            str(preset.get("difficulty") or ""),
        )
    return [], "preset", ""


def _summarise(entry: Mapping[str, Any]) -> dict[str, Any]:
    count = entry.get("count", 1)
    return {
        "name": str(
            entry.get("name") or entry.get("creature_id") or entry.get("id") or "?"
        ),
        "cr": str(entry.get("cr") or ""),
        "count": 1 if isinstance(count, bool) or not isinstance(count, int) else max(1, count),
    }


__all__ = [
    "HIGH_RISK_TIERS",
    "PREVIEWABLE_INTENT",
    "EncounterPreview",
    "is_high_risk_difficulty",
    "preview_encounter_start",
    "preview_roster",
]
