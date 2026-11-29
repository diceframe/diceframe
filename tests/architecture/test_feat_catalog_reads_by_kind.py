"""The feat pool is one kind, read by enumeration -- never by a catalog id.

Before FD3, feats lived in two kinds and every consumer had to name the one
catalog entity (``srd_advancement_feats``) to see the second half of the pool.
That is why a new catalog needed a code change to be noticed at all.  These
guards keep the shape from coming back: no source file may mention the old
kind or entity id, and the pool must be enumerable without one.
"""

from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src"

# 只匹配带引号的真实用法：模块文档里用反引号提到旧概念是在记录历史，不构成依赖。
RETIRED_LITERALS = (
    '"advancement_feat_catalog"', "'advancement_feat_catalog'",
    '"srd_advancement_feats"', "'srd_advancement_feats'",
)


def _sources() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def test_no_source_mentions_the_retired_catalog_kind() -> None:
    offenders: list[str] = []
    for path in _sources():
        text = path.read_text(encoding="utf-8")
        for literal in RETIRED_LITERALS:
            if literal in text:
                offenders.append(f"{path.relative_to(SRC.parent)}: {literal}")
    assert not offenders, "feat pool still reaches for the retired catalog:\n" + "\n".join(
        offenders
    )


def test_the_pool_is_enumerable_as_one_kind() -> None:
    """Reading feats must go through ``bundle.list("feat")``, not ``get``."""

    text = (SRC / "rulesets/dnd2024/features/catalog.py").read_text(encoding="utf-8")
    assert 'bundle.list("feat")' in text
    assert "bundle.get(" not in text
