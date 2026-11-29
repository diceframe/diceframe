# S0-SP4 任务书：时长语义（GAP-55）

| 项 | 值 |
|---|---|
| 切片编号 | S0-SP4（接 S0-SP3） |
| 缺口 | GAP-55：`1_minute` 这类时长不会自然到期 |
| 验收载体 | `blindness_deafness` 在时长耗尽时真的结束，而不只靠重复豁免 |
| 框架 | EFFECT1 v2 的 `lifetime` 维度（`tier` / `duration` / `ends_on` / `rounds` / `open_ended`） |
| 状态 | 待执行 |

## 1. 问题

`primitives.TURNS_SCOPED_DURATIONS` 认的是 `one_minute`，而 `spell_effects` 的数据写的是
`1_minute` / `1_hour` / `10_minute`。`conditions.py` 按前者递减 `turns_remaining`，所以后者
**永不递减**。

后果：`blindness_deafness` 没有专注，只要目标持续豁免失败，`blinded` 就一直挂着，直到战斗结束。

## 2. 判据用 v2 的，不自造

EFFECT1 v2 把寿命分成三档，判据落在 `lifetime.tier`：

| tier | 含义 | 引擎要记 |
|---|---|---|
| `instant` | 没有到期点、没有维护者 | 不记状态 |
| `expiring` | 有到期点、没有维护者 | 条件 + 到期点 |
| `maintained` | 有维护者（专注 / 每回合重掷） | 效果实例 + 维护者 + 终止条件 |

`blindness_deafness` 是 `expiring`（有 `1_minute`、无专注），所以"到期点必须存在"是契约要求。

## 3. 做法

**不新增语义，只统一词汇**。两条路，选一条并写清理由：

- **A：数据侧统一** —— 把目录里的 `1_minute` 改成 `one_minute`（与 `TURNS_SCOPED_DURATIONS` 对齐）。
  成本是改数据，风险是外部内容也写 `1_minute` 时又不认。
- **B：解释器侧统一** —— 让 `as_condition_text()` 与 `TURNS_SCOPED_DURATIONS` **共用一张表**，
  两套拼写都认（`1_minute` 与 `one_minute` 是同一个事实的两种写法）。

**建议 B**，理由：`1_hour` / `10_minute` 有同样的问题，改数据只是把问题挪到下一个写错的人身上；
而"同一件事两套拼写"正是 EFFECT1 要消灭的东西，共用表是它的解法。

## 4. 验收

1. 施放 `blindness_deafness` 失败 → `blinded` 带 `turns_remaining`（10 轮，对应 1 分钟）；
2. 推 10 轮（不靠重复豁免成功）→ 条件自然结束，事件是 `condition.removed` 且原因写时长而不是豁免；
3. `1_hour` / `10_minute` 同样有 `turns_remaining`（这条是回归，不是新功能）；
4. 既有 `one_minute` 拼写不变（不能为了统一把旧数据改坏）。

## 5. 不做

- 不改 `lifetime.tier` 的判定逻辑（v2 已有）；
- 不碰 `maintained` 档（专注与重复豁免是另一条线）；
- 不做"战斗外时间流逝"（`expires_at_minute` 属场景时钟）。

## 6. 停止条件

- 需要给条件加**第二套**剩余时间字段才能同时表达"轮"与"分钟" → 停，先定"战斗内时长只用轮"这条；
- `as_condition_text()` 的返回值被超过两处按字面比较 → 停，先统一读取方。
