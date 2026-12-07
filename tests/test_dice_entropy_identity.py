"""熵与"重试身份"的分界。

这一层的失效方式最阴：平时全绿，只有网络重试、或者玩家反复预览时才炸。
所以每条都要能反过来注入错误实现时变红——"把 entropy 加回身份"必须被抓住。
"""

from __future__ import annotations

from typing import Any

from src.engine.dice_commit import CommittedRng
from src.engine.dice_identity import ENTROPY_KEYS, strip_entropy
from src.rulesets import sequential_actions
from src.rulesets.events import stable_batch_id
from src.rulesets.remote_adapter import RemoteRulesetRuntimeAdapter
from src.rulesets.contracts import RulesetCapabilities
from src.webui.services.ruleset_gameplay import _preview_seed

ENTROPY_A = "9f3a" * 16
ENTROPY_B = "cd12" * 16


def _attack(entropy: str | None = None, source: str = "gesture") -> dict[str, Any]:
    intent: dict[str, Any] = {
        "intent_id": "attack-1", "type": "attack", "expected_version": 3,
        "actor_id": "player:u_1", "target_id": "enemy:goblin-1",
    }
    if entropy is not None:
        intent["entropy"] = entropy
        intent["entropy_source"] = source
    return intent


def test_strip_entropy_keeps_everything_else() -> None:
    stripped = strip_entropy(_attack(ENTROPY_A))
    assert stripped == {
        "intent_id": "attack-1", "type": "attack", "expected_version": 3,
        "actor_id": "player:u_1", "target_id": "enemy:goblin-1",
    }
    assert strip_entropy("not-a-dict") == "not-a-dict"
    assert ENTROPY_KEYS == {"entropy", "entropy_source"}


def test_batch_id_ignores_entropy() -> None:
    """R-10a 换一手势不能换批次身份：否则正常重试会被判 INTENT_ID_CONFLICT。"""

    base = stable_batch_id(_attack(), 3)
    assert stable_batch_id(_attack(ENTROPY_A), 3) == base
    assert stable_batch_id(_attack(ENTROPY_B, "timing"), 3) == base
    # 反证：机械字段变了必须是另一个身份，否则"同 id 不同请求"就混过去了。
    other = _attack(ENTROPY_A)
    other["target_id"] = "enemy:goblin-2"
    assert stable_batch_id(other, 3) != base
    assert stable_batch_id(_attack(), 4) != base


def test_sequential_plan_digest_ignores_entropy() -> None:
    """R-10b 计划摘要是重试收据的键：含熵就会重掷，玩家白得一次。"""

    plan: dict[str, Any] = {
        "intent_id": "plan-1", "mode": "checks",
        "steps": [{"step_id": "s1", "order": 1, "ability": "athletics", "dc": 12}],
    }
    with_entropy = {**plan, "entropy": ENTROPY_A, "entropy_source": "gesture"}
    assert sequential_actions._plan_digest(with_entropy) == sequential_actions._plan_digest(plan)
    changed = {**plan, "steps": [{"step_id": "s1", "order": 1, "ability": "stealth", "dc": 12}]}
    assert sequential_actions._plan_digest(changed) != sequential_actions._plan_digest(plan)


def test_preview_seed_ignores_entropy() -> None:
    """R-11 预览种子只取机械字段：否则"预览到 20 再提交"就成立。"""

    base = _preview_seed(_attack())
    assert _preview_seed(_attack(ENTROPY_A)) == base
    assert _preview_seed(_attack(ENTROPY_B, "timing")) == base


def test_remote_receipt_replays_across_different_entropy(tmp_path: Any) -> None:
    """R-10c 远程 runtime：同 intent_id、不同熵的第二次提交必须命中收据。

    收据身份含熵的后果不是"多算一次"，而是 ``RuntimeProbeLedger`` 直接抛
    ``request_id was reused with a different payload``——一次正常重试变成一次失败的行动。
    """

    calls: list[dict[str, Any]] = []

    def transport(request: dict[str, Any]) -> dict[str, Any]:
        calls.append(request)
        return {
            "request_id": request["request_id"], "ok": True,
            "result": {"ok": True, "event_batch": {"batch_id": "b1", "events": []}},
        }

    ledger = tmp_path / "ledger.json"
    first = RemoteRulesetRuntimeAdapter(
        "external:demo", 1, RulesetCapabilities(), transport, ledger_path=ledger,
    )
    instance = {"game_key": ["web", "room-a", "alice"], "run_id": "run-a"}
    # 用真的 CommittedRng：它的 getstate 形态本身就是 §2.3 那条 P0 的答案，
    # 而它的 state 与 intent 都变了——收据仍然必须命中。
    first.resolve_intent(instance, _attack(ENTROPY_A), _rng(ENTROPY_A))

    second = RemoteRulesetRuntimeAdapter(
        "external:demo", 1, RulesetCapabilities(), transport, ledger_path=ledger,
    )
    replayed = second.resolve_intent(instance, _attack(ENTROPY_B), _rng(ENTROPY_B))

    assert len(calls) == 1, "第二次必须命中收据，不能再发一次 IPC"
    assert replayed["event_batch"]["batch_id"] == "b1"


def _rng(entropy_hex: str) -> CommittedRng:
    return CommittedRng(
        seed=b"s" * 32,
        entropy=bytes.fromhex(entropy_hex),
        stream="run-a:attack-1:player:u_1",
    )
