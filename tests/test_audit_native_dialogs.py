# -*- coding: utf-8 -*-
"""Tests for scripts/audit_native_dialogs.py ratchet."""

from __future__ import annotations

from pathlib import Path

from scripts.audit_native_dialogs import (
    BASELINE_PATH,
    ROOT,
    check_regressions,
    load_baseline,
    scan_native_dialogs,
)


def test_repo_native_dialogs_match_ratchet_baseline() -> None:
    current = scan_native_dialogs(ROOT)
    baseline = load_baseline(BASELINE_PATH)
    assert BASELINE_PATH.exists(), "native_dialogs_baseline.json must exist"
    assert check_regressions(current, baseline) == []
    # 收敛完成后库存应为零：时间线、角色中心、编辑器与小镇统一走 useConfirm。
    assert sum(current.values()) == 0


def test_new_native_confirm_in_component_is_rejected(tmp_path: Path) -> None:
    comp = tmp_path / "frontend-v2/src/components/SampleCard.vue"
    comp.parent.mkdir(parents=True)
    comp.write_text(
        "<script setup lang=\"ts\">\n"
        "function remove() { if (!window.confirm('Sure?')) return }\n"
        "</script>\n",
        encoding="utf-8",
    )
    themed = tmp_path / "frontend-v2/src/components/ThemedCard.vue"
    themed.write_text(
        "<script setup lang=\"ts\">\n"
        "// window.confirm mentioned in a comment only, not a call site\n"
        "const { confirm } = useConfirm()\n"
        "</script>\n",
        encoding="utf-8",
    )

    current = scan_native_dialogs(tmp_path)
    assert current == {"frontend-v2/src/components/SampleCard.vue": 1}
    regressions = check_regressions(current, {})
    assert len(regressions) == 1
    assert "SampleCard.vue" in regressions[0]