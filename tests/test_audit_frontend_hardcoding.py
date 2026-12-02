# -*- coding: utf-8 -*-
"""Tests for scripts/audit_frontend_hardcoding.py ratchet."""

from __future__ import annotations

from pathlib import Path

from scripts.audit_frontend_hardcoding import (
    BASELINE_PATH,
    ROOT,
    check_regressions,
    load_baseline,
    scan_frontend_hardcoding,
)


def test_repo_frontend_hardcoding_matches_ratchet_baseline() -> None:
    current = scan_frontend_hardcoding(ROOT)
    baseline = load_baseline(BASELINE_PATH)
    assert baseline, "frontend_hardcoding_baseline.json must exist and be non-empty"
    assert check_regressions(current, baseline) == []


def test_new_inline_zh_ternary_in_component_is_rejected(tmp_path: Path) -> None:
    comp = tmp_path / "frontend-v2/src/components/SampleCard.vue"
    comp.parent.mkdir(parents=True)
    comp.write_text(
        "<template><button>{{ zh ? '确定' : 'OK' }}</button></template>\n",
        encoding="utf-8",
    )
    copy_file = tmp_path / "frontend-v2/src/features/demo/copy.ts"
    copy_file.parent.mkdir(parents=True)
    copy_file.write_text(
        "export const copy = (zh: boolean) => ({ ok: zh ? '确定' : 'OK' })\n",
        encoding="utf-8",
    )

    current = scan_frontend_hardcoding(tmp_path)
    assert current == {"frontend-v2/src/components/SampleCard.vue": 1}
    regressions = check_regressions(current, {})
    assert len(regressions) == 1
    assert "SampleCard.vue" in regressions[0]
