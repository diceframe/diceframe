"""The spell-coverage report is the only source of truth for fill-in progress.

``scripts/spell_coverage.py`` turns two catalogs plus a shipped ledger into
numbers, so it can lie in four ways: the ledger is missing, a bucket is declared
without saying what it lacks, a spell points at a bucket that does not exist, or
the ledger drifts away from the catalog.  Every one of those must raise instead
of quietly reporting "nothing missing" — a coverage tool that under-reports is
worse than no tool, because the slice plan reads it before every slice.

The ledger used to be a maintainer-internal markdown file, so CI skipped these
tests and the numbers existed on one machine.  It now ships as
``content/spell_catalogs/spell_gap.json``; these tests pin that file.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import scripts.spell_coverage as spell_coverage


def test_the_shipped_ledger_and_catalogs_produce_a_report() -> None:
    report = spell_coverage.build_report()

    assert report["totals"]["spells"] >= 300
    # 棘轮：实现条数低于基线时 ``--check`` 会红，这里先红同一个事实。
    assert report["totals"]["with_effects"] >= spell_coverage.BASELINE_EFFECTS
    # 反向漂移：`spell_effects` 里有目录没有的 id，说明有人改了 id 却只改了一处。
    assert report["totals"]["effects_not_in_catalog"] == []


def test_every_undeclared_spell_has_a_bucket() -> None:
    """漏一条，那一条就永远不会出现在排期里。"""

    report = spell_coverage.build_report()

    assert report["unclassified"] == []


def test_every_spell_in_the_ledger_still_lacks_an_effect() -> None:
    """落地一条法术要同时销账。

    账本说 `fireball` 缺 `two_stage` 而它早就落地了，覆盖率不会算错（已实现的
    不进缺口），但「它缺什么」从此说谎。这里**直接**对账本与 `spell_effects`
    求交，不读报告里的同名字段——读报告字段就是拿被测代码的结论证明它自己。
    """

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    effects = spell_coverage._load_effects()  # noqa: SLF001

    assert sorted(set(ledger.bucket_of) & effects) == []


def _ledger(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": 1,
        "kind": "spell_gap",
        "id": "srd_spell_gap",
        "source_ref": "srd-5.2.1",
        "automation_level": "reference",
        "buckets": {
            "direct_fill": {"label": "直填", "missing_primitives": []},
            "zone": {"label": "持续区域", "missing_primitives": ["two_stage"]},
        },
        "spells": {"acid_splash": "direct_fill", "fireball": "zone"},
        "overrides": {"fireball": ["two_stage"]},
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        (_ledger(buckets={}), "declares no buckets"),
        (_ledger(spells=None), "has no spells map"),
        (_ledger(overrides=[]), "overrides must be an object"),
        (
            _ledger(buckets={"direct_fill": "直填", "zone": {"missing_primitives": ["two_stage"]}}),
            "bucket 'direct_fill' must be an object",
        ),
        (
            _ledger(
                buckets={
                    "direct_fill": {"label": "直填", "missing_primitives": []},
                    "zone": {"label": "区域"},
                },
            ),
            "missing_primitives must be a string array",
        ),
        (
            _ledger(
                buckets={
                    "direct_fill": {"label": "直填", "missing_primitives": []},
                    "zone": {"label": "区域", "missing_primitives": ["telekinesis"]},
                },
            ),
            "unknown primitive",
        ),
        (_ledger(spells={"acid_splash": "nope"}), "undeclared bucket"),
        (_ledger(overrides={"grease": ["two_stage"]}), "does not classify"),
        (
            _ledger(
                buckets={
                    "direct_fill": {"label": "直填", "missing_primitives": []},
                    "zone": {"label": "区域", "missing_primitives": []},
                },
                overrides={},
            ),
            "declares no primitive for any bucket",
        ),
    ],
)
def test_a_ledger_it_cannot_vouch_for_is_refused(
    payload: dict[str, object], message: str,
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """每一条都是「静默放行会更贵」的失败模式：

    一个桶不声明缺什么，整片就都成了「只缺数字」；法术指向不存在的桶，
    那一条就从排期里消失；原语拼错一个字母，统计表里少一行而没人发现。
    """

    path = tmp_path / "spell_gap.json"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(spell_coverage, "GAP_LEDGER", path)

    with pytest.raises(SystemExit, match=message):
        spell_coverage._load_gap()  # noqa: SLF001 - the loader is the unit here


def test_a_missing_ledger_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A checkout without the ledger is not a checkout with zero gaps."""

    monkeypatch.setattr(spell_coverage, "GAP_LEDGER", tmp_path / "missing.json")

    with pytest.raises(SystemExit, match="is missing"):
        spell_coverage._load_gap()  # noqa: SLF001


def test_a_ledger_that_is_not_json_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "spell_gap.json"
    path.write_text("{not json", encoding="utf-8")
    monkeypatch.setattr(spell_coverage, "GAP_LEDGER", path)

    with pytest.raises(SystemExit, match="not valid JSON"):
        spell_coverage._load_gap()  # noqa: SLF001


def test_a_ledger_whose_root_is_not_an_object_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    path = tmp_path / "spell_gap.json"
    path.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(spell_coverage, "GAP_LEDGER", path)

    with pytest.raises(SystemExit, match="must be an object"):
        spell_coverage._load_gap()  # noqa: SLF001


def test_a_landed_spell_still_in_the_ledger_is_reported_as_unsettled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """A landed spell left in the ledger lies about what it still lacks.

    The coverage totals stay right (a landed spell never appears among the
    gaps), so without this reporting branch nothing except the direct
    intersection test would notice the stale row.
    """

    path = tmp_path / "spell_gap.json"
    path.write_text(
        json.dumps(_ledger(spells={"fireball": "zone"}), ensure_ascii=False),
        encoding="utf-8",
    )
    monkeypatch.setattr(spell_coverage, "GAP_LEDGER", path)

    report = spell_coverage.build_report()

    assert report["unsettled"] == ["fireball"]
    assert all(
        "fireball" not in ids
        for buckets in report["missing"].values()
        for ids in buckets.values()
    )
    spell_coverage.print_report(report)
    assert "未销账（已有机械效果但账本还记着）：fireball" in capsys.readouterr().out


def test_the_primitive_vocabulary_is_closed() -> None:
    """账本里出现的每个原语都必须在这份闭集里，且闭集里不许有重复。"""

    assert len(set(spell_coverage.GAP_PRIMITIVES)) == len(spell_coverage.GAP_PRIMITIVES)

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    used = {primitive for values in ledger.defaults.values() for primitive in values}
    for values in ledger.overrides.values():
        used.update(values)

    assert used <= set(spell_coverage.GAP_PRIMITIVES)


def test_the_gap_ledger_does_not_claim_a_repaid_primitive() -> None:
    """P5 landed damage-type resistance; the counter bucket still waited on it.

    Every spell in `counter` except `counterspell` (which overrides) inherits
    the bucket default, so one stale default put `damage_type_resist` on ten
    spells that never relied on it.
    """

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    assert ledger.defaults["counter"] == ("dispel",)
    counter_spells = [
        spell_id for spell_id, bucket in ledger.bucket_of.items()
        if bucket == "counter"
    ]
    assert counter_spells
    assert all(
        "damage_type_resist" not in ledger.primitives(spell_id)
        for spell_id in counter_spells
    )


def test_guardian_of_faith_is_not_filed_as_a_direct_fill() -> None:
    """The spectral guardian occupies a space and has a 60-damage pool.

    Nothing about it is "fill in the numbers": it is a placed, invulnerable
    entity that damages enemies entering its reach on a turn -- the same shape
    as Faithful Hound, which already sits in `summon`.
    """

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    assert ledger.bucket_of["guardian_of_faith"] == "summon"
    assert ledger.primitives("guardian_of_faith") == ("summon",)


def test_the_zone_bucket_no_longer_waits_on_the_repaid_zone_cells_primitive() -> None:
    """S0-SP zone_cells S1-S5 landed the zone subsystem; the claim is now stale.

    Every zone spell must say which next capability it actually waits on, and
    `zone_cells` (repaid) must not linger in the vocabulary or in any override.
    """

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    assert "zone_cells" not in spell_coverage.GAP_PRIMITIVES
    assert ledger.defaults["zone"] == ("zone_barrier",)
    zone_spells = [
        spell_id for spell_id, bucket in ledger.bucket_of.items()
        if bucket == "zone"
    ]
    assert zone_spells
    assert all(ledger.primitives(spell_id) for spell_id in zone_spells)
    assert all(
        "zone_cells" not in values
        for values in ledger.overrides.values()
    )
    assert all(
        "zone_cells" not in ledger.primitives(spell_id)
        for spell_id in ledger.bucket_of
    )


def test_hallucinatory_terrain_is_filed_as_a_narrative_spell() -> None:
    """It only changes how terrain looks and smells; a Study check sees through it.

    Nothing in it moves a number, so it belongs with the out-of-combat tools --
    not with the zone bucket waiting on a zone capability.
    """

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    assert ledger.bucket_of["hallucinatory_terrain"] == "narrative"
    assert ledger.primitives("hallucinatory_terrain") == ("narrative",)


def test_the_zone_bucket_names_the_real_gap_for_each_spell() -> None:
    """The bucket default is only the majority claim; exceptions say what they lack."""

    ledger = spell_coverage._load_gap()  # noqa: SLF001
    pinned = {
        "antilife_shell": ("zone_barrier",),
        "antimagic_field": ("magic_suppression",),
        "aura_of_life": ("aura_payload",),
        "blade_barrier": ("zone_barrier", "zone_topology"),
        "daylight": ("light_zone",),
        "forcecage": ("zone_barrier", "zone_topology"),
        "gust_of_wind": ("zone_environment", "zone_retarget", "zone_step"),
        "holy_aura": ("attack_sources", "aura_payload"),
        "ice_storm": ("per_item_upcast",),
        "prismatic_wall": (
            "light_zone", "zone_destructible", "zone_script", "zone_topology",
        ),
        "resilient_sphere": ("zone_barrier",),
        "silence": ("aura_payload", "zone_barrier"),
        "spike_growth": ("movement_triggered_damage",),
        "storm_of_vengeance": ("zone_script",),
        "tsunami": ("ability_check", "zone_script"),
        "wall_of_force": ("zone_barrier", "zone_topology"),
        "wall_of_ice": ("zone_barrier", "zone_destructible", "zone_topology"),
        "wall_of_stone": ("zone_barrier", "zone_destructible", "zone_topology"),
        "wall_of_thorns": ("zone_barrier", "zone_step", "zone_topology"),
        "wind_wall": ("zone_barrier", "zone_topology"),
        "glyph_of_warding": ("trigger_model",),
        "symbol": ("trigger_model",),
    }
    for spell_id, primitives in pinned.items():
        assert ledger.primitives(spell_id) == primitives, spell_id
