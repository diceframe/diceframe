"""Alert 的前半：先攻检定加熟练加值（SRD 5.2.1 p87）。

后半「与自愿盟友交换先攻」未实现——引擎没有「先攻已定、回合未开始」的窗口，
任务书 `ALERT_TASK_SPEC_2026-12-01.md` §2.2 记了原因。这里的用例只守前半，
外加一条"别的专长不该顺手加值"。
"""

from __future__ import annotations

from src.rulesets.dnd2024.character.derivation import feat_initiative_bonus
from src.rulesets.dnd2024.runtime import Dnd2024Runtime

LOCALE = "en"


def _bundle():
    return Dnd2024Runtime().load_bundle(LOCALE)


def test_alert_adds_the_proficiency_bonus() -> None:
    assert feat_initiative_bonus(_bundle(), ["feat:alert"], 3) == 3


def test_no_alert_means_no_bonus() -> None:
    assert feat_initiative_bonus(_bundle(), [], 3) == 0


def test_a_duplicated_ref_does_not_stack() -> None:
    # 同一专长拿两次是非法 build，但即使出现了也只该加一次：加值是
    # "有没有这个能力"，不是"有几份"。
    assert feat_initiative_bonus(_bundle(), ["feat:alert", "feat:alert"], 3) == 3


def test_another_feat_does_not_add_initiative() -> None:
    assert feat_initiative_bonus(_bundle(), ["feat:savage_attacker"], 3) == 0
