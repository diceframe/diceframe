# S0-SP4 任务书：时长语义（GAP-55）

| 项 | 值 |
|---|---|
| 切片编号 | S0-SP4（接 S0-SP3） |
| 缺口 | GAP-55：`1_minute` 这类时长不会自然到期 |
| 验收载体 | `blindness_deafness` 在时长耗尽时真的结束，而不只靠重复豁免 |
| 框架 | EFFECT1 v2 的 `lifetime` 维度（`tier` / `duration` / `ends_on` / `rounds` / `open_ended`） |
| 状态 | 已执行（2026-11-29），见 §7 偏差 |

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
- **B：解释器侧统一** —— 让 `as_condition_text()` 与 `TURNS_SCOPED_DURATIONS` **共用一张表**，
  两套拼写都认。

**选 B**（见 §4 的两个实测理由）。

## 4. 开工前实测（2026-11-29，推翻了两条原判断）

### 4.1 A 会改事件字面，不只是改数据

`charm_person` 的 `condition_duration` 是 `1_hour`，而**事件里现在写的也是 `1_hour`**
（`test_dnd2024_aura_devotion.py:309` 断言 `applied["duration"] == "1_hour"`）。
A 方案只改 `1_minute` 会让 `1_minute` 与 `1_hour` 变成两种拼写，事件契约更乱；
全改则 `1_hour → one_hour` 当场打破既有断言与客户端读取。**A 不是"改数据"，是改事件契约。**

### 4.2 共用一张表必须真的只有一张

`spells/duration.py` 的 `_from_code()` 已经**自己解析** `1_minute` / `1_hour`，
交给 reducer 的也是原样码。所以仓库里现在有**两张独立的时长解析表**，
GAP-55 描述的症状（`1_minute` 不递减）正是"解析成功但记账表不认"的断点。
B 方案若只在 `as_condition_text()` 与 `TURNS_SCOPED_DURATIONS` 之间传话，会留下第三张表。

做法：把 `primitives.py` 里唯一一张**码 → 轮数**的表作为权威，`duration.py` 的
`_from_code()` 改为委托它（不再自带 minute/hour 分支）。

### 4.3 时长码必须跟着轮数一起发

`conditions.py` 的到期分支读 `value["duration"] in TURNS_SCOPED_DURATIONS`，
**没有 `turns_remaining` 就落到"减到 0 移除"**。所以"让 `1_minute` 进集合"却不发计数器，
会让条件在自己的回合结束时立刻消失——比现在的"永不到期"更糟。
`martial_actions.py:522` 已经示范了正确配对（`duration == one_minute → turns_remaining = 10`）。

## 5. 做法（最终）

1. `primitives.py` 新增 `duration_turns(code) -> int | None`：一张表同时认
   `one_minute` / `1_minute` / `10_minute` / `one_hour` / `1_hour` 与
   `n_round` / `n_minutes` / `n_hours` 数字形态；认不出（`concentration`、`caster_turn_end`）返回 `None`。
   `TURNS_SCOPED_DURATIONS` 保留，并注明它是那张表的"按回合推进"子集。
2. `spells/duration.py` 的 `_from_code()` 委托 `duration_turns()`，删除自带的
   hour / minute 解析分支，避免第三张表。
3. `spell_resolution.py`：条件施加时按 v2 的 `lifetime` 判——长度在轮里可表、**无专注**时为
   `expiring`，除 `duration` 外同时写 `turns_remaining`（`duration` 同时换成集合认得的码）。
4. 条件对象形态（SP2 的 `{choices, picked}`）在施加点解析成条件码，不再 `str(dict)`。

### 5.1 谁是"维护者"（这一段是独立审查逼出来的，不要按直觉改）

教训最先写在这里，因为 SP4 初版就是错的。

**维护者只有专注。`save_repeat` 不是维护者。** 义务上是两件不同的事：

| 事实 | 谁结束它 | 要不要计数器 |
|---|---|---|
| 专注 | 施法者（断专注 / 主动结束） | 不要 |
| `save_repeat` | 目标每次"额外的一次挣脱机会" | **要**——寿命仍由时长定 |

Blindness/Deafness 原文是"1 分钟；目标每个回合结束时可以再掷一次豁免"。10 次全失败时条件
**由时长结束**，不是永远挂着。所以计数器与 `save_repeat` 必须并存，这两个键同时出现在一条
`condition.applied` 上是正确形态，不是冗余。

初版写的是"无专注**且无** `save_repeat`"，而且读的是 `applied.get("save_repeat")`——
那个键在十余行后才写入，判断**永远是假**，所以守卫是死代码。它没炸是因为死代码的方向恰好
等于"写计数器"。若有人按注释去"修好"守卫，`blindness_deafness` 就没有计数器，验收第 2 条
会从第 10 回合变成第 15 回合（实测）而仍"看起来通过"一半。**所以现在读的是内容
（`effect.get("concentration")`），不是事件字典里后写的键。**

### 5.2 `duration` 会换码，这是刻意的

`TURNS_SCOPED_DURATIONS` 不认识 `1_minute`，这一支必须认得它才能递减，所以带计数器时
`duration` 换成 `one_minute`。**换的是拼写，不是长度**（`duration_turns` 两边都是 10）。
不另起 `duration_text` 保留原文：公共事件 feed 的字段白名单里没有它，写进去只会被静默丢弃
（`runtime._recent_combat_events`），那正是本仓最反对的"有数据没人读"。
已 `grep` 确认 `src` / `frontend-v2/src` / `docs/rulesets` 无读取方按字面比较这个码。

## 6. 验收

1. 施放 `blindness_deafness` 失败 → `blinded` 带 `duration: "one_minute"`（换码后的写法）**且**
   `turns_remaining: 10`，同时仍有 `save_repeat`；
2. 推 10 个目标自己的回合（重复豁免全部失败）→ 条件消失，且**没有** `condition.removed`
   （到期是直接 `pop`，见 GAP-60）；
3. `1_hour` / `10_minute` 解析成 600 / 100 轮（只是解析，不给它们写计数器，见 GAP-62）；
4. 既有 `one_minute` 拼写与既有 `1_hour` 事件字面不变；
5. 有专注的法术（`ray_of_enfeeblement`）不写 `turns_remaining`，`duration` 保持 `1_minute`。

## 7. 偏差（执行时记录）

- §6.2 的"原因写时长而不是豁免"无法断言：`condition.removed` 不带 reason 不是问题所在——
  **到期这条路径根本不发事件**（登记为 GAP-60）。断言改为"重复豁免已掷且失败的前提下，
  第 10 个目标回合之后条件表里没有它，且全程没有 `condition.removed`"。
- **借 SP2 的便**：`condition: {choices, picked}` 的乱码在 SP2（`f7f2f5d1`）就已解对，
  SP4 对该行零改动，只是补了断言把它钉住。初版 commit message 说"Also fixes …"属虚报，
  已在后续提交里更正说明。
- **时长到期不发 `condition.removed`**：`conditions._expire_conditions` 直接 `pop`。
  断言落在"条件下一次还在不在"，并额外断言"没有 `condition.removed`"——后者防别人把
  直接 pop 改成发事件而无人察觉。
- **§5.2 的委托一开始写错了，是既有用例挡住的**：第一版 `_from_code` 把所有长度码都折成
  "轮 + 整十才有分钟"，于是 `"Concentration, up to 1 hour"` 这种散文的 `hours` 从 1 变成 0，
  fog_cloud 的总时长从 600 轮变成 10 轮。`test_dnd2024_metamagic.py` 两条用例当场红。
  这正说明"共用一张表"必须**保持原换算**（小时优先、整十轮才有分钟），而不是顺手简化。
- **`_from_code` 的分钟/小时分支现在也给 `rounds` 填值**（旧行为是 0）。今日无可见影响
  （区域走 `duration_rounds` + 上限），但 `zone.created.rounds_left = ….rounds or 10`
  会让将来"10 分钟且无 `duration_rounds`"的区域从 10 轮变 100 轮。属潜在契约变化，记在此。
- **只给一分钟加了记账标记**：`1_hour` / `10_minute` 在 `TURNS_SCOPED_DURATION_MARKS` 里
  没有对应项，所以 `charm_person` 这类长条件不进按回合推进的分支。**独立审查指出这比
  "短战斗里正确"严重**：它们既不到期、`combat.ended` 也不清，会跨战斗永久留存。
  已按实情重写 GAP-62。

## 8. 不做

- 不改 `lifetime.tier` 的判定逻辑（v2 已有）；
- 不碰 `maintained` 档（专注与重复豁免是另一条线，只用它当"不写计数器"的判据）；
- 不做"战斗外时间流逝"（`expires_at_minute` 属场景时钟）；
- 不改区域（`zone.created.rounds_left`）的记账——那是另一条路径，本片只动条件施加。
