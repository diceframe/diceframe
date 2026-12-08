"""重试身份与熵的分界：哪些字段说明"问了什么"，哪一个只说明"哪只手按的"。

这个模块只依赖 ``player_control``（它只依赖 ``game_state`` 这个枚举），不碰 runtime、
不碰 ruleset。它要同时被骰子模块（`dice_commit`）和规则集侧的身份计算
（`rulesets/events.py`、`rulesets/sequential_actions.py`、`rulesets/remote_adapter.py`）
引用；任何一条通往 runtime 的 import 边都会把它们连成环。

判据一句话：**身份回答"问了什么"。** `entropy` / `entropy_source` 回答的是"哪只手
按的"，所以任何重试身份（批次 id、计划摘要、收据载荷）都必须把它们剔除。剔不干净
不是数据错乱，是两种更糟的失败：

* 批次 id 变了 ⇒ 引擎判 `INTENT_ID_CONFLICT`，一次正常网络重试变成一次失败的行动；
* 计划摘要变了 ⇒ 重试不再命中收据，**重新掷骰**，玩家白得一次。
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.engine.player_control import is_human_controlled

#: 只描述熵来源的字段。加字段时问一句：它会不会因为"重试"而变？会，就别留。
ENTROPY_KEYS = frozenset({"entropy", "entropy_source"})

#: 服务端自掷：没有可指派的人（AI 托管席位、无 GM 的纯 NPC），或提交者没给熵。
DICE_SOURCE_SERVER = "server"

#: 这颗骰**欠一只手**：它属于另一个人，而那个人的熵不在这次提交里。
#:
#: 与 ``server`` 的区别是审计事实，不是措辞：``server`` 说"没人该掷它"，
#: ``deferred`` 说"有人该掷它，但我们这次替他掷了"。把后者写成前者，
#: 桌上就少了一条"这个数字本来不该由服务端产生"的记录。
DICE_SOURCE_DEFERRED = "deferred"


def strip_entropy(payload: object) -> object:
    """Return ``payload`` without its entropy fields; non-dicts pass through."""

    if not isinstance(payload, dict):
        return payload
    return {
        key: value for key, value in payload.items()
        if key not in ENTROPY_KEYS
    }


def rightful_roller(instance: Any, actor_id: object) -> str:
    """Who *should* have rolled this die, when that is a person we can name.

    返回 ``player:<uid>``，或 ``""``（没有可指派的人）。

    判据分两类，**不能混用**：

    * ``player:<uid>`` 的骰属于这个席位本人。席位被托管给 AI 时是 ``""``——
      那里确实没有人的手，但也不能推给 GM：AI 替谁托管，谁的那一掷就由服务端产生，
      与 GM 无关。
    * 其余角色（``enemy:`` / ``companion:`` / 未知）由主持这场游戏的人代掷。
      人类 GM 在桌边时，那颗骰欠的是他的手；没有人类 GM 时才是 ``""``。

    这条映射是"骰主权"唯一的口径来源：rng 层按它选流，事件层按它写标签。
    两处若各写一份，迟早一处改了另一处没改——那正是审计里最难发现的错。
    """

    if not isinstance(actor_id, str) or not actor_id:
        return ""
    players = getattr(instance, "players", None)
    if actor_id.startswith("player:"):
        uid = actor_id.removeprefix("player:")
        if isinstance(players, Mapping) and uid in players and is_human_controlled(instance, uid):
            return actor_id
        return ""
    gm_uid = str(getattr(instance, "gm_uid", "") or "")
    if gm_uid and is_human_controlled(instance, gm_uid):
        return f"player:{gm_uid}"
    return ""


def dice_for(instance: Any, rng: object, actor_id: str) -> object:
    """The stream that should roll ``actor_id``'s die.

    玩家的流只掷玩家自己的骰。一次 ``resolve_intent`` 里会出现别人的骰——你放雷鸣波，
    哥布林要豁免；那颗 d20 是 DM 的，不是你的手。让同一条流同时掷两边，等于把
    "玩家的骰属于玩家"这句承诺换成"玩家参与的每一步都属于玩家"，而后者会让审计
    把敌人的运气记在玩家账上。

    分流按 ``rightful_roller`` 判，不按 ``actor_id`` 直接比：人类 GM 操作哥布林攻击
    玩家时，那颗攻击骰在规则上属于 GM，而事件里的 ``actor_id`` 是那只哥布林。
    拿 actor_id 去比提交者，会把 GM 自己的骰判成别人的。

    参数不是承诺式流（普通 ``Random``、测试替身）时原样返回：分流是承诺式流的
    能力，没有这个能力的流不该被要求实现它。
    """

    scope = getattr(rng, "for_actor", None)
    if not callable(scope):
        return rng
    return scope(rightful_roller(instance, actor_id))


def provenance_fields(
    instance: Any, actor_id: object, *, owner: str, source: str, digest: str | None,
) -> dict[str, Any]:
    """The entropy label for one dice-bearing event.

    规则只有一条，写在这里而不是分散到各处的 ``if`` 里：

    * 该掷的人就是这份熵的主人 ⇒ ``source``（``gesture`` / ``timing``）；
    * 该掷的是另一个能指名的人 ⇒ ``deferred`` + ``entropy_owner``；
    * 没有可指名的人 ⇒ ``server``。

    ``owner`` 为空表示这次提交根本没有携带某人的熵（自动阶梯、中途加入），
    此时所有人的骰都只能是后两种。
    """

    rightful = rightful_roller(instance, actor_id)
    if not isinstance(actor_id, str) or not actor_id:
        # 事件没写 actor_id 时，那一下是为提交者自己掷的（``resource.changed`` 的
        # 伤害就是这种形态）。不能因为"没有 actor"就把它推给服务端。
        if owner:
            return {"entropy_source": source, "entropy_digest": digest}
        return {"entropy_source": DICE_SOURCE_SERVER, "entropy_digest": None}
    if not rightful:
        return {"entropy_source": DICE_SOURCE_SERVER, "entropy_digest": None}
    if owner and rightful == owner:
        return {"entropy_source": source, "entropy_digest": digest}
    return {
        "entropy_source": DICE_SOURCE_DEFERRED,
        "entropy_digest": None,
        "entropy_owner": rightful,
    }
