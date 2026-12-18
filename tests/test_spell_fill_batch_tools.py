"""The batch fill tools must group honestly and never write without a review.

``plan_spell_fills.py`` turns the gap ledger into lanes and draft cards;
``apply_spell_fill_batch.py`` is the only writer.  These tests pin the three
properties the batch workflow depends on:

* every unsettled ledger spell appears in exactly one lane, and ``ready`` is
  strictly narrower than ``review`` (no silent "looks fine");
* every draft obeys its mode's shape table, because a draft that the loader
  would refuse is worse than no draft;
* the applier is fail-closed: a bad manifest is rejected before any file write,
  and ``--check`` never touches a byte.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.apply_spell_fill_batch as batch
import scripts.plan_spell_fills as plan
from scripts.spell_coverage import _load_effects  # noqa: PLC2701

from src.rulesets.dnd2024.combat.spell_shapes import SPELL_MODE_SHAPES


def _catalog() -> dict:
    return plan._read(plan.COMBAT_CATALOG)  # noqa: SLF001


def test_plan_puts_every_unsettled_spell_in_exactly_one_lane() -> None:
    result = plan.build_plan()
    cards = result["cards"]

    ledger = plan._read(plan.GAP_LEDGER)  # noqa: SLF001
    settled = set(_load_effects())
    expected = set(ledger["spells"]) - settled
    assert set(cards) == expected

    seen: list[str] = []
    for lane, ids in result["lanes"].items():
        for spell_id in ids:
            assert cards[spell_id].lane == lane
            seen.append(spell_id)
    assert sorted(seen) == sorted(expected)


def test_ready_is_strictly_narrower_than_review() -> None:
    cards = plan.build_plan()["cards"]

    for card in cards.values():
        if card.lane == "ready":
            assert card.draft is not None
            assert card.reasons == ()
            assert card.flags == ()
        elif card.lane == "review":
            assert card.reasons, f"{card.spell_id} in review without a reason"
        elif card.lane == "narrative":
            assert card.primitives == ("narrative",)
        else:
            assert card.lane.startswith("primitive:")
            assert card.lane[len("primitive:"):] == "+".join(card.primitives)
            assert card.primitives


def test_every_draft_satisfies_its_mode_shape() -> None:
    cards = plan.build_plan()["cards"]

    drafts = [card for card in cards.values() if card.draft is not None]
    assert drafts, "expected at least one draft for the gap ledger as shipped"
    for card in drafts:
        draft = card.draft
        assert isinstance(draft, dict)
        shape = SPELL_MODE_SHAPES[draft["mode"]]
        assert set(draft) <= shape.keys, f"{card.spell_id}: {set(draft) - shape.keys}"
        assert shape.required <= set(draft), f"{card.spell_id}: missing {shape.required - set(draft)}"


def test_card_text_names_ledger_proposal_draft_and_prose() -> None:
    result = plan.build_plan()
    card = next(card for card in result["cards"].values() if card.draft is not None)

    text = plan._card_text(card, "some prose")  # noqa: SLF001

    assert card.spell_id in text
    assert "lane:" in text
    assert "草稿：" in text
    assert "原文：some prose" in text


def test_manifest_selects_drafts_for_the_applier() -> None:
    result = plan.build_plan()
    draft_ids = sorted(sid for sid, card in result["cards"].items() if card.draft is not None)
    assert draft_ids

    payload = plan._manifest(result, ",".join(draft_ids[:1]))  # noqa: SLF001

    assert list(payload["spell_effects"]) == [draft_ids[0]]
    entries = batch.validate_manifest(
        payload,
        spells={entry["id"]: entry for entry in plan._read(plan.SPELL_CATALOG)["spells"]},
        effects=_catalog()["spell_effects"],
        ledger=plan._read(plan.GAP_LEDGER),
    )
    assert list(entries) == [draft_ids[0]]


def test_insert_effects_appends_rows_without_reformatting_the_catalog() -> None:
    original = batch._read_raw(ROOT / batch.COMBAT_CATALOG)  # noqa: SLF001
    before = json.loads(original)["spell_effects"]

    updated = batch.insert_effects(
        original,
        {
            "zz_test_one": {"mode": "saving_throw", "save": "wis", "range_kind": "feet", "range": 30},
            "zz_test_two": {"mode": "stabilize", "range_kind": "feet", "range": 15},
        },
    )

    parsed = json.loads(updated)["spell_effects"]
    assert list(parsed)[: len(before)] == list(before)
    assert parsed["zz_test_one"] == {
        "mode": "saving_throw", "save": "wis", "range_kind": "feet", "range": 30,
    }
    assert parsed["zz_test_two"] == {"mode": "stabilize", "range_kind": "feet", "range": 15}
    # Existing rows stay byte-for-byte, apart from the comma the old last row needs.
    old_last = list(before)[-1]
    assert f'"{old_last}":' in updated
    # Newline style of the file is preserved.
    if "\r\n" in original:
        assert "\r\n" in updated


def test_ledger_without_removes_spell_and_override_without_touching_the_source() -> None:
    ledger: dict[str, Any] = {
        "buckets": {"control": {"missing_primitives": ["condition_gate"]}},
        "spells": {"alpha": "control", "beta": "control"},
        "overrides": {"alpha": ["escape_check"], "beta": ["two_stage"]},
    }

    updated = batch.ledger_without(ledger, {"alpha"})

    assert updated["spells"] == {"beta": "control"}
    assert updated["overrides"] == {"beta": ["two_stage"]}
    assert "alpha" in ledger["spells"]
    assert "alpha" in ledger["overrides"]


def test_ledger_without_drops_empty_overrides_map() -> None:
    ledger = {"spells": {"alpha": "control"}, "overrides": {"alpha": ["escape_check"]}}

    assert "overrides" not in batch.ledger_without(ledger, {"alpha"})


def test_bump_baseline_and_count_assert_require_exactly_one_match() -> None:
    assert batch.bump_baseline("BASELINE_EFFECTS = 80\n", 81) == "BASELINE_EFFECTS = 81\n"
    assert batch.bump_count_assert("assert len(catalog.spell_effects) == 80\n", 81) == (
        "assert len(catalog.spell_effects) == 81\n"
    )
    with pytest.raises(ValueError):
        batch.bump_baseline("BASELINE_EFFECTS = 80\nBASELINE_EFFECTS = 81\n", 82)
    with pytest.raises(ValueError):
        batch.bump_count_assert("no assertion here\n", 81)


def _real_inputs() -> tuple[dict, dict, dict]:
    spells = plan._read(plan.SPELL_CATALOG)["spells"]
    catalog = _catalog()
    ledger = plan._read(plan.GAP_LEDGER)
    return (
        {entry["id"]: entry for entry in spells},
        catalog["spell_effects"],
        ledger,
    )


def test_validate_manifest_rejects_bad_entries_before_any_write() -> None:
    spells, effects, ledger = _real_inputs()
    gap_id = next(sid for sid in ledger["spells"] if sid not in effects)

    with pytest.raises(ValueError, match="non-empty"):
        batch.validate_manifest({"spell_effects": {}}, spells=spells, effects=effects, ledger=ledger)
    with pytest.raises(ValueError, match="unknown spell id"):
        batch.validate_manifest(
            {"spell_effects": {"zz_not_a_spell": {"mode": "stabilize", "range_kind": "feet", "range": 15}}},
            spells=spells, effects=effects, ledger=ledger,
        )
    settled = next(iter(effects))
    with pytest.raises(ValueError, match="already has"):
        batch.validate_manifest(
            {"spell_effects": {settled: {"mode": "stabilize", "range_kind": "feet", "range": 15}}},
            spells=spells, effects=effects, ledger=ledger,
        )
    with pytest.raises(ValueError, match="unknown mode"):
        batch.validate_manifest(
            {"spell_effects": {gap_id: {"mode": "zz_not_a_mode"}}},
            spells=spells, effects=effects, ledger=ledger,
        )
    with pytest.raises(ValueError, match="not in saving_throw shape"):
        batch.validate_manifest(
            {"spell_effects": {gap_id: {"mode": "saving_throw", "save": "wis", "healing": "1d8"}}},
            spells=spells, effects=effects, ledger=ledger,
        )
    with pytest.raises(ValueError, match="requires save"):
        batch.validate_manifest(
            {"spell_effects": {gap_id: {"mode": "saving_throw", "range_kind": "feet", "range": 30}}},
            spells=spells, effects=effects, ledger=ledger,
        )


def test_apply_check_mode_leaves_every_file_untouched() -> None:
    spells, effects, ledger = _real_inputs()
    gap_id = next(sid for sid in ledger["spells"] if sid not in effects)
    manifest = {
        "spell_effects": {
            gap_id: {"mode": "saving_throw", "save": "wis", "range_kind": "feet", "range": 30},
        },
    }
    tracked = [
        ROOT / batch.COMBAT_CATALOG,
        ROOT / batch.GAP_LEDGER,
        ROOT / batch.COVERAGE_SCRIPT,
        ROOT / batch.STATE_CARRIERS,
        ROOT / batch.PROPOSALS,
    ]
    before = {path: path.read_bytes() for path in tracked}

    summary = batch.apply_manifest(manifest, root=ROOT, write=False)

    assert summary["spells"] == [gap_id]
    assert summary["added"] == 1
    assert summary["after"] == summary["before"] + 1
    for path in tracked:
        assert path.read_bytes() == before[path]


def test_cli_check_reports_a_good_manifest_and_rejects_a_bad_one(tmp_path: Path) -> None:
    spells, effects, ledger = _real_inputs()
    gap_id = next(sid for sid in ledger["spells"] if sid not in effects)
    good = tmp_path / "good.json"
    good.write_text(
        json.dumps(
            {"spell_effects": {gap_id: {"mode": "stabilize", "range_kind": "feet", "range": 15}}},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/apply_spell_fill_batch.py"), str(good), "--check"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert f"checked 1 spell(s): {gap_id}" in result.stdout

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"spell_effects": {"zz_nope": {"mode": "stabilize"}}}), encoding="utf-8")
    rejected = subprocess.run(
        [sys.executable, str(ROOT / "scripts/apply_spell_fill_batch.py"), str(bad), "--check"],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
    )
    assert rejected.returncode != 0
    assert "batch rejected" in rejected.stderr
