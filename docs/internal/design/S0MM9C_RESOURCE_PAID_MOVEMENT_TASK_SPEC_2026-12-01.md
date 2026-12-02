# S0-MM9C：消耗动作资源的位移

> 任务书。2026-12-01。基线：`main`（PR #977 之后）。前置：MM9A 的 `cost` 字段。

## 1. 问题

一批 stat block 把"移动"挂在一个动作上：附赠动作换一段位移，并且这段位移往往带修饰——
不引发借机攻击、可以穿过某些生物、只能朝某个目标走、消耗的是"跳跃预算"而不是速度预算。

引擎现在只有一种移动：`move` 意图，花 `economy["movement"]`。附赠动作换来的位移没有
落点，所以这类动作整条记缺口（CR ≤ 5 目录里 ~15 处 `(Bonus Action)` 提及属于此类）。

## 2. 事实

### 2.1 已有的两块积木

**一次性"不引发借机攻击"的移动额度已经存在**：

```python
# resolution.py:903
covered = self._covered_by_move_allowance(combat, actor_id, distance, economy)
if adjacent_hostiles and not disengaged and not covered:
    ... 打开 opportunity_attack 窗口
```

`_covered_by_move_allowance`（`resolution.py:925`）读 `economy["move_allowance"]`：

```python
{"amount": <int>, "target_id": <str, 可空>}
```

- `amount` 是这次移动的**英尺上限**，超出就退回普通移动（照样引发借机攻击）；
- `target_id` 非空时还要求"朝它走"（方向一致），否则不算被覆盖；
- 该额度是**一次性**的：用掉即消失。

这条机制是玩家特性（暴击后移动 / Forceful Blow 跟步 / 诡诈打击撤步）建的，形状与
怪物卡的 `Charge` / `Trampling Charge` 完全一致。

**移动本身**：一维模式校验 `abs(distance) ≤ economy.movement`（`validation.py:1369`）；
网格模式走 `spatial.check_move`，被 `occupied_cells` 阻挡。

### 2.2 数据形状（CR ≤ 5）

| 例 | 原文要点 | 需要的修饰 |
|---|---|---|
| `Leap`（Bulette / Lamia / Half-Dragon） | "jumps up to 30 feet **by spending 10 feet of movement**" | 位移 30，**只扣 10 尺速度** |
| `Trampling Charge`（Centaur） | "moves up to its Speed **without provoking Opportunity Attacks**" 且可穿过 Medium 空间 | 不引发借机 + 穿人 |
| `Charge`（Troll / Xorn） | "moves up to **half its Speed** straight toward an enemy" | 半速 + 朝目标 |
| `Bubble Dash`（Giant Seahorse） | 水下、半速、不引发借机 | 限定环境 + 修饰 |
| `Rampage`（Gnoll / Giant Hyena） | 造成伤害**之后**可移动半速 | 触发式，不是动作 |
| `Prowl`（Weretiger） | 整速移动、不引发借机、**只在 Tiger/Hybrid 形态** | 形态前置（MM9B） |
| `Vanish`（Will-o'-Wisp） | 获得 Invisible 直到…… | 不是位移，属状态 |

三类里 `Rampage` 是触发式（不是"花资源换位移"），`Vanish` 是状态，都不在本片。

### 2.3 穿人

网格模式下 `spatial.check_move` 用 `occupied_cells` 判阻塞；一维模式根本没有占据概念，
所以"可以穿过 Medium 生物的空间"只在网格里有意义。需要的是"这次移动忽略某些尺寸的占据"。

## 3. 契约

新动作 kind：

```json
{
  "id": "move-0", "kind": "grant_move", "cost": "bonus_action",
  "distance": {"kind": "speed", "multiplier": 1},
  "provokes": false,
  "through": {"size_at_most": "medium"},
  "toward": "target"          // 可空；"target" = 必须朝当前目标
}
```

- `distance` 三种写法：
  - `{"kind": "speed", "multiplier": 1|0.5}` —— 按当前速度的整/半；
  - `{"kind": "fixed", "feet": 30}` —— 固定英尺（Leap 的 30 尺）；
  - `{"kind": "speed_minus", "feet": 10}` —— 不吃这套，Leap 用下面的 `cost_feet`；
- `cost_feet`（可选）：这次位移**实际扣多少速度**。缺省等于位移量。Leap 是
  `distance.fixed = 30` + `cost_feet = 10`；
- `provokes`：false 时把这次移动包进 `move_allowance`（复用现有机制，不新建）；
- `through.size_at_most`：网格里忽略这个尺寸及更小的占据；
- `toward`：`"target"` 时要求朝当前目标方向。

`cost` 必须为 `bonus_action` 或 `action`；不允许 `reaction`。

## 4. 结算

一条意图 `move` 增加可选字段 `action_id`：

```json
{"type": "move", "actor_id": "enemy:centaur-1", "distance": 30, "action_id": "move-0"}
```

- 校验：`action_id` 解析到 `grant_move`，位移在声明允许的范围内（`distance` ≤ 声明的量），
  必要时方向朝目标；
- 结算：
  1. 先花 `cost` 对应的池（`action.spent`）；
  2. 若 `provokes == false`，写 `economy["move_allowance"] = {amount, target_id}`，
     让这次移动跳过借机窗口——**复用 `_covered_by_move_allowance`，不改它的语义**；
  3. 再走正常移动结算（`_movement_events`），速度按 `cost_feet` 扣；
- 顺序很重要：额度必须在移动结算**之前**落进 economy，否则窗口已经打开。

## 5. 校验与投影

- `grant_move` 的可用性：池有、形态前置（若声明了 `forms`）满足；
- 投影里带 `distance` 的**已解析数值**（"40 尺"而不是"speed × 1"），界面不该自己乘；
- 位移超出声明量 → 拒绝，不夹到上限。

## 6. 导入器

- `action_type == "BONUS_ACTION"` 且文本匹配 `moves up to (its Speed|half its Speed|N feet)`
  且带 `without provoking` → `grant_move`；
- `jumps up to N feet by spending M feet of movement` → `grant_move` + `cost_feet: M`；
- 带 `toward an enemy` / `straight toward` → `toward: "target"`；
- 带 `through the spaces of …` → `through.size_at_most`；
- 解析不出的仍记缺口，原因写 `(Bonus Action: movement)`。

## 7. 验收

- `centaur-trooper` 进目录（唯一的"只差一个附赠动作"的位移型）；
- `weretiger` 在 MM9B 之后仍差 `Prowl`，本片完成后进库；
- 一次 `grant_move` 移动不打开借机窗口，同一回合第二次普通移动**会**打开（额度是一次性的）；
- `Leap` 的 30 尺位移只扣 10 尺速度，剩余速度仍是原值减 10；
- 网格里 `through` 允许穿过 Medium 生物，但对 Large 仍然阻塞；
- 附赠动作已花时该动作不可用（MM9A 的门）。

## 7.1 实现时的偏差（2026-12-01）

- **`through` 没有进入契约。** 位置模型是一维整数或单个格子，没有"途经哪些格"，
  所以"可以穿过 Medium 生物的空间"写进来只能是个不生效的字段。Centaur 的
  Trampling Charge 因此整条不解析。
- **Rampage / Bubble Dash 也不是"花资源换位移"**：前者是"造成伤害之后"的钩子，
  后者是"While underwater"的环境限定。两者都被导入器显式拒绝，缺口理由保留。
- **收益只有 1 只（Weretiger）**，不是 spec 预估的 2 只。它同时需要
  `only_in_forms`（MM9B §9.1 留下的那条），本片一并做了：形态简称（`Hybrid`）
  在导入期对齐到声明里的 `tiger-humanoid-hybrid`，运行期不做模糊匹配。

## 8. 不做

- 触发式移动（Rampage：造成伤害后触发）——它不是"花资源换位移"，需要伤害后钩子；
- 环境限定位移（`Bubble Dash` 的"水下"）——环境模型还没有；
- 传送（Blink Dog / Dryad / Phase Spider）：那是位置跳变，不是位移，另开片；
- `Vanish` 这类"位移 + 上状态"的组合：状态部分属效果项，先只做位移；
- 反应移动（`Nimble Escape` 的 `takes the Disengage action` 属预算转换，不是位移）。
