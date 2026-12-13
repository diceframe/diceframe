"""dnd2024 规则选项目录：键、值域、默认值与生效范围。

这里只回答"有哪些选项、哪些值可以写进去"。语义（某个值在哪个结算点上改变
什么）留在各自的规则模块里——目录不认识 flanking 是什么，正如
``RulesetCapabilities`` 不认识 D&D。

三条声明对应同一条规则的正交维度：``mode`` 决定夹击怎么算成立，``payoff``
决定成立后给什么，``die`` 只被 ``bonus_die`` 读取。把它们做成三个键而不是一个
enum，是因为"成立条件"和"收益形态"会各自演化：收益从优势换成额外骰时，
成立条件不该跟着改版本。

声明放在代码里而不是 bundle 实体里，有两条硬理由（``bundle.py``）：每个实体
被强制要求 ``source_ref``，且 manifest 的 license 是 bundle 级 ``CC-BY-4.0``。
选项是我们自己的实现，不该被挂上一个并不存在的外部出处。
"""

from __future__ import annotations

from typing import TypedDict

FLANKING_MODE = "dnd2024.combat.flanking.mode"
FLANKING_PAYOFF = "dnd2024.combat.flanking.payoff"
FLANKING_DIE = "dnd2024.combat.flanking.die"
MOVEMENT_DIAGONAL = "dnd2024.combat.movement.diagonal"


class RulesOptionEntry(TypedDict):
    """A single option declaration.

    ``values`` is the full vocabulary the rule language defines; ``supported``
    is the subset this build accepts on write.  The two differ when a value is
    legal in principle but not implemented yet (``opposite_sides``: the state
    model cannot express the predicate at all, so writing it is refused rather
    than silently accepted and never applied).
    """

    key: str
    kind: str
    values: tuple[str | int, ...]
    default: str | int
    supported: tuple[str | int, ...]
    # 唯一取值 "own"：选项是本仓库自己的实现。字段存在的意义是让"想填一个
    # 外部出处"这件事显式地无处可填，而不是留一个自由字符串等着被填。
    origin: str
    affects_active_combat: bool
    label_key: str


CATALOG: tuple[RulesOptionEntry, ...] = (
    {
        "key": FLANKING_MODE,
        "kind": "choice",
        "values": ("off", "adjacent_ally", "opposite_sides"),
        "default": "off",
        # opposite_sides 需要二维坐标；非 grid 的位置只有标量距离，
        # 判定不出"分处两侧"，所以它只能作为非法值存在，而不是一个待实现的值。
        "supported": ("off", "adjacent_ally"),
        "origin": "own",
        "affects_active_combat": True,
        "label_key": "rules_option.flanking.mode",
    },
    {
        "key": FLANKING_PAYOFF,
        "kind": "choice",
        "values": ("advantage", "bonus_die"),
        "default": "advantage",
        # bonus_die 走的是 Bless 既有的"额外骰"通道（check_bonus_dice /
        # check_bonus_rolls），事件形状不变，所以它能和 advantage 一起开放。
        # advantage 是"这一掷掷两颗 d20 取高"，bonus_die 是"命中加值里多一颗骰"，
        # 后者在优势来源已经很多的环境里仍然有收益，这正是这条选项存在的理由。
        "supported": ("advantage", "bonus_die"),
        "origin": "own",
        "affects_active_combat": True,
        "label_key": "rules_option.flanking.payoff",
    },
    {
        "key": FLANKING_DIE,
        "kind": "int",
        "values": (4, 6, 8),
        "default": 4,
        # 面数本片就可写：值域校验要提前就位，而它只在 payoff=bonus_die 时被读。
        # 1d4 期望 2.5，低于优势的等效加值（约 +3.75~+5）；1d8 期望 4.5 已落在
        # 优势区间内，且额外骰与优势可叠加，会强于"直接给优势"。
        "supported": (4, 6, 8),
        "origin": "own",
        "affects_active_combat": True,
        "label_key": "rules_option.flanking.die",
    },
    {
        "key": MOVEMENT_DIAGONAL,
        "kind": "choice",
        "values": ("flat", "alternating", "steep"),
        "default": "flat",
        # 第一条改变数字而不是改变判定来源的选项：``flat`` 是 2024 内核（每格
        # 5 尺），``alternating`` 是 5e DMG 变体（5-10-5-10），``steep`` 每斜格
        # 10 尺。三条实现都是同一个纯函数的三档取值（``combat/diagonal.py``）。
        # 不叫 ``double``：那个词在 D&D 里先被读成 Dash，而选项值写进存档就是
        # 持久契约，改名要处理旧档。
        "supported": ("flat", "alternating", "steep"),
        "origin": "own",
        "affects_active_combat": True,
        "label_key": "rules_option.movement.diagonal",
    },
)

OPTIONS_BY_KEY: dict[str, RulesOptionEntry] = {entry["key"]: entry for entry in CATALOG}
