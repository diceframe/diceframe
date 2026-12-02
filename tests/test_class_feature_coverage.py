"""Guards for the class-feature coverage survey.

The survey is a *computation*, so it can regress like any other code: a catalog
rename, a changed ``handled_by`` value or a deleted parameter reader silently
turns a wired feature into a "gap".  These tests pin the shape of the answer
and the ratchet, not the current list -- implementing a gap must not break the
suite, losing one must.
"""

from __future__ import annotations

from scripts.class_feature_coverage import BASELINE_WIRED, main, survey


def test_every_class_reports_a_mechanism_count() -> None:
    data = survey()
    classes = data["classes"]
    assert classes, "the feature catalog should declare at least one class"
    for name, entry in classes.items():
        assert entry["total"] > 0, name
        assert 0 <= entry["wired"] <= entry["total"], name
        assert entry["wired"] + len(entry["gaps"]) == entry["total"], name


def test_every_gap_says_what_is_missing() -> None:
    data = survey()
    gaps = [gap for entry in data["classes"].values() for gap in entry["gaps"]]
    assert gaps, "a survey that finds nothing is a survey that stopped working"
    for gap in gaps:
        assert gap["detail"], gap["id"]
        assert gap["level"] >= 1, gap["id"]


def test_pool_demand_comes_from_the_progression_track() -> None:
    data = survey()
    curves = {
        pool: entry["demand_curve"]
        for pool, entry in data["pools"].items()
        if entry["demand_curve"]
    }
    assert curves, "a counted pool should carry its per-level curve"
    for pool, entry in data["pools"].items():
        curve = entry["demand_curve"]
        if curve:
            assert entry["demand_max"] == max(curve), pool
        assert entry["selectable"] <= len(entry["options"]), pool


def test_the_coverage_ratchet_holds() -> None:
    assert BASELINE_WIRED > 0
    assert main(["--check"]) == 0


def test_json_output_is_stable(capsys) -> None:
    assert main(["--json"]) == 0
    payload = capsys.readouterr().out
    assert payload.lstrip().startswith("{")
    for key in ("classes", "pools", "subclasses"):
        assert f'"{key}"' in payload
