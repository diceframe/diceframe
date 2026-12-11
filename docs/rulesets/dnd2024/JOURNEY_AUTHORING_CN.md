# 旅程内容：模组作者与 Agent 的最小契约（D&D 2024）

本页只讲一件事：**怎样让一段旅程在 diceframe 里真的跑起来**——地图说得出「去哪、多远、
路上会遇见什么」，引擎能认领那张表，并且有人能证明它真的被掷到了。

它不解释规则集内部实现，也不需要读者读 `src/`。参考实现是仓库里的
`plugins/examples/starter-adventure`，可以直接复制改成自己的。

> 适用版本：内容 schema `content_schema_version: 2`，地图 `schema_version: 1`。

---

## 1. 最小可用集

一个能跑旅程的 content-pack 至少要有这些文件：

```text
my-module/                            # 目录名必须等于 plugin.json 的 "id"
  plugin.json                        # 声明 ruleset_catalogs
  config.schema.json                 # manifest 要求存在；空 {"type":"object","properties":{}} 即可
  packs/dnd2024/harbor-events.json   # 一张事件表（kind: event_table）
  maps/definitions/harbor-route.json # 节点、边、journey 声明
  maps/locations/*.json              # 每个节点的地图条目（connected_to 必须与 edges 一致）
```

前两行是最容易漏的两条：少了 `config.schema.json`，manifest 校验会在读内容之前就失败；
目录名与 `id` 不一致，报的也是 manifest 错，看起来跟内容无关。

`plugin.json` 相关片段：

```json
{
  "plugin_type": "content-pack",
  "content_profile": "adventure-module",
  "ruleset_catalogs": ["packs/dnd2024"],
  "contributes": {
    "map_definitions": ["maps/definitions/*.json"],
    "map_locations": ["maps/locations/*.json"]
  }
}
```

少了 `ruleset_catalogs`，事件表就装不进来；地图指向它的那一行会在校验时变成
`journey_ref_unresolved`。

---

## 2. 地图：只声明两件事

```json
{
  "journey": {
    "environment": "coastal_road",
    "event_table_ref": "event_table:harbor_road_events"
  }
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `environment` | 声明了 `event_table_ref` 时必填 | 这一段路属于哪种地貌。是 **canonical 键**（`coastal_road`），不是显示名（`"海岸大道"` 会被拒绝） |
| `event_table_ref` | 否 | `event_table:<id>`，或 `{"source": "module:my-module", "kind": "event_table", "id": "..."}` |

三种合法写法，后果不同：

| 写法 | 结果 |
|---|---|
| 不写 `journey` | 完全走旧行为：内置 `srd_wilderness_events` + 它唯一的环境（`forest`） |
| 只写 `environment` | 显式选择**内置表**的某个环境；内置表没有这个环境就是错误 |
| 两项都写 | 使用你声明的那张表，且只采这个环境 |

**引用失败不会回退到内置表。** 这是有意的：一个指错表的地图如果悄悄用了 SRD 的森林表，
作者会以为自己的内容生效了一整场，而玩家看到的每一次路上事件都来自别处。

`connected_to`（在 `maps/locations/*.json` 里）与 `edges` 必须描述同一张图；两者不一致
会直接报错，不会自动补齐。

---

## 3. 事件表：`kind: event_table`

```json
{
  "kind": "event_table",
  "event_id": "harbor_road_events",
  "name": "Road out of Lantern Harbor",
  "source_ref": "module:my-module",
  "tiers": [{"id": "1-4", "levels": [1, 4]}],
  "environments": {
    "coastal_road": {
      "1-4": [
        {"roll": [1, 40], "id": "gulls_over_the_wall", "premise": "Gulls wheel inland."},
        {"roll": [41, 70], "id": "cart_in_the_ditch", "premise": "A salt cart is stuck.",
         "minutes": 180,
         "outcomes": [{"type": "world_op", "op": {
           "op": "set_fact", "key": "road.cart_in_the_ditch", "value": true}}]},
        {"roll": [71, 100], "id": "fog_bell", "premise": "A bell on a rope, silent for years.",
         "outcomes": [{"type": "world_op", "op": {
           "op": "set_fact", "key": "road.fog_bell_seen", "value": true}}]}
      ]
    }
  }
}
```

硬要求：

- **d100，每格都要有兜底。** 1–100 每个值至少要有一条**不带 `when`** 的行。
  允许重叠，但重叠的行里必须至少有一条带 `when`：两条无条件行压在同一格上，
  后一条处处胜出，前一条永远掷不到——那是作者写错了，装载期会拒绝。
  缺一格就是「掷到这一格什么都没有」——而这一格没人写过。
- **`tiers` 与环境的档位必须互相覆盖。** 声明了 `5-10` 却没有对应行，或者写了 `5-10` 的行
  但没有任何等级带能选中它，都会被拒绝（那种行合法，却永远掷不到）。
- **行只能写三样东西**：`premise`（叙述）、`minutes`（0–1440，耽误的时间）、
  `outcomes`（只允许 `road.*` 命名空间的 `set_fact` / `remove_fact`）。
- **行里不许点名生物。** 一张路边表不该决定多久打一次架；「2 只狼」请写进遭遇内容，
  而不是事件行。
- `id` 只能是 `[a-z][a-z0-9_]{0,59}`。

### 3.1 让表自己管节奏（可选）

默认情况下，一段路先由**闸门**掷「这一段有没有遭遇」，安静的一段再掷这张表。
这是两个问题，所以是两次掷骰。

如果你想让这张表**自己决定**「这一段有没有事」，声明一个周期，并给出一行无事档：

```json
{
  "kind": "event_table",
  "event_id": "graywall_road",
  "period_minutes": 480,
  "environments": {
    "coastal_road": {
      "1-4": [
        {"roll": [1, 20], "id": "patrol", "premise": "A patrol blocks the road."},
        {"roll": [21, 50], "id": "caravan", "premise": "A caravan going the other way."},
        {"roll": [51, 100], "id": "nothing", "premise": ""}
      ]
    }
  }
}
```

- `period_minutes`：1–1440。表声明的是一段路的节奏，超过一天没有意义（段以午夜为界）。
- `"id": "nothing"`：**无事档**。它可以说空 `premise`（「什么也没发生」不需要编一句），
  但不许有 `minutes`，也不许有 `outcomes`——那是自相矛盾的行。
- 两者都成立时，闸门**不再掷概率**，只保留守卫：战斗中、有待批请求、终点保护仍然会拦；
  每一段只掷这张表一次。
- 只声明 `period_minutes` 却没有 `nothing` 行，会在装载期被拒绝：让位的前提少一半，
  闸门照旧掷，你写的「4-6 无事」实际概率会被再乘一次。

不声明 `period_minutes` 时，行为与以前完全一样——无事档只是表里一行安静的叙述。

### 3.2 只在夜里：行级 `when`

一行可以声明它只在某个时段成立：

```json
{"roll": [1, 100], "id": "quiet_road", "premise": "The road is empty."},
{"roll": [1, 40], "id": "wolves_in_the_dark", "premise": "Eyes at the edge of the firelight.",
 "when": {"time": "night"}}
```

三条规则，只有三条：

1. **`when` 是覆盖，不是加权。** 掷到 1–40 时，夜里取夜行那条，白天/不知道时刻取兜底那条。
   想让两条各占一半，请用不同的 `roll` 区间——压在同一个数上不会平分概率。
2. **同一格的后声明者胜。** 多条条件同时成立时，写作顺序就是覆盖顺序（后者赢）。
3. **不知道时刻就不猜。** 调用方算不出昼夜时（例如没有时钟的预览），条件行一律不参与，
   回复兜底。装载期会保证每个 d100 值都有一条兜底行，所以这个退路永远有答案。

合法键只有 `time: "day" | "night"`。写 `weather` 或 `season` 会在装载期被拒绝，
不会静默失效——天气与季节还没有生产者，写了也永远不匹配。

昼夜按**这一段路的起点时刻**判定：06:00–18:00 是 `day`，其余是 `night`。
路表事件没有自己的时刻（它耽误的时间已经折进 `minutes`），假装知道它落在段内哪一刻更假。

---

## 4. 两个命令

```bash
# 这样行不行
python scripts/validate_content_module.py my-module

# 这样会发生什么（不写任何存档）
python scripts/preview_journey.py my-module --from pier --to beacon --levels 3,3,3 --seed 0
python scripts/preview_journey.py my-module --from pier --to beacon --at 22:00 --json
```

`validate_content_module.py` 退出码 1 表示有错误。报告里的 `issues` 数组是给 Agent 读的：

```json
{
  "code": "journey_environment_not_covered",
  "path": "maps/definitions/harbor-route.json:journey.environment",
  "expected": "an environment present in event_table:harbor_road_events (module:my-module)",
  "actual": "deep_forest",
  "fix": "declare a covered environment, or add this landscape to that table"
}
```

| code | 含义 | 怎么修 |
|---|---|---|
| `journey_ref_invalid` | 引用不是 `event_table:<id>`，也不是带 `kind=event_table` 的对象 | 改引用形状 |
| `journey_ref_kind_invalid` | 引用指向了别的内容类型 | 指向事件表；遭遇表回答的是另一个问题 |
| `journey_ref_unresolved` | 这个来源里没有这张表 | 补表，或改引用 |
| `journey_table_invalid` | 表存在但过不了契约 | 先看 `errors` 里那条具体行 |
| `journey_environment_not_covered` | 表没有你声明的环境 | 改环境，或给表加这个地貌 |

正常情况下，一张坏表在 catalog 装载阶段就先失败了，`journey_table_invalid` 很少出现——
它兜的是「目录里拿得到记录、重新装配成表时却过不去」这种漂移。

与表有关的拒绝码只有三类，都退出 1，都把原因写成一句话：
`catalog_invalid`（模块自己装不上，比如某张表 d100 有洞）、
`event_table_unresolved`（引用指不到表）、
`event_table_environment_missing`（表没有你要的环境）。

`preview_journey.py` 输出路线、时长、段数、**选中的表与来源**、每段的掷段结果、
以及 `gaps`（例如 `no_applicable_tier`：没有等级带覆盖这支队伍，路上事件永远掷不到）。

报告里的两个计数不是一回事：`rolled` 是真正掷过表的段数，`triggered` 是被遭遇闸门先
拦下、**该段根本没有掷表**的段数。`triggered` 高的时候，事件看起来偏少是正常的——换个
`--seed` 再看，而不是马上去怀疑表没被选中。

同一 `--seed` 必定得到同一份报告；换 seed 只改变骰子，不改变路线与计价。

---

## 5. 从印刷表到 d100

模组里印的常常是 d8 / d12 / d20 表。diceframe 的事件表是 d100，**转换方式由 GM 决定**：

- 不许自动补格来凑满 100；
- 不许为了对齐而改变相对概率；
- 说不清楚的，就把它当成 GM note 留在模组里，不要写进事件表。

Agent 在这件事上的正确动作是**停下来问**，不是猜一个映射然后交付。

---

## 6. 停在路上

一次 `travel` 是**从 A 到 B 的完整旅程**，不是一次连续行军：

- 旅程时间 = 行军时间 + 营地。每走满 8 小时插一次 16 小时营地，最后一段走完不再插。
  所以 48 小时的路是 6 天，不是 2 天；
- 营地不打断旅程。玩家不能在中途发起长休、也不在中途做选择——想休息就自己拆成两程；
- 营地**承载一次长休**（见 §6.1）：16 小时里的后 8 小时就是那次长休。但营地本身
  不是恢复量，恢复仍然只由休息引擎给出；长休里的选择（猎人选项、地形、free cast、
  形态、准备法术）一律不替玩家做。

路上出了事（随机遭遇），旅程停在那一刻：

- 时钟停在事发那一分钟——**含此前路上已经耽误的时间**（一张烂泥路事件花掉的
  两小时也在里面），所以 `halted.at` 可能比「事发在第几分钟」更靠后；
- 位置写在**最后经过的节点**上。服务端不会为了「在半路」造一个临时地点——
  地图只承认内容里声明过的地方；
- 没走完的那一段记为 `halted`：`at_ref`（站在哪个节点）、`remaining_minutes`
  （还剩多久）、`edge`（`from` / `to` / `walked_miles` / `walked_minutes`，
  即这条路上已经走了多少）。`edge` 不是新地点，是进度；
- **续行就是一次新的旅行**，但它会接着上次的进度：从 `at_ref` 出发去 `to` 那条路时，
  已经走过的英里会被扣掉。停在 beacon→mill 的 4.5 英里处，剩下的 7.5 英里
  （150 分钟）才是要付的价，不是整条 12 英里（240 分钟）；
- 换一条路则没有折扣：从 beacon 去 pier 付全额。那 4.5 英里既不计费也不退，
  因为位置模型只有节点，你确实回到了路口；
- 重新按旅行日掷骰。同一天拆成两程会各掷一次，这是正确的，不是重复。

---

## 6.1 营地里的那次长休

2024 的一天是 8 小时行军 + 16 小时营地，营地里必然包含那次 8 小时长休，所以
旅程替队伍把它提出来——不需要玩家逐营地点一次休息。

- **完成判据只有一句**：营地走完 = 长休完成。长休是营地**后半段**（先扎营、吃饭、
  守夜，最后 8 小时睡觉，睡醒即拔营），所以停在营地中间就不算睡完，一律不恢复；
- **每个走完的营地各结算一次，不合并**：力竭 `max(0, -1)` 不幂等，5 个营地要减 5 级。
  其余字段（HP、生命骰、法术位、充能）幂等，逐次结算只是多一点事件；
- **筛营地用纯走路分钟**（`halted.walked_minutes`），不是回执的 `minutes`：后者含
  路上事件耽误的时间，拿它筛会把停点往后推、多算营地；
- **一人失败不影响其他人**：死亡、仍未苏醒、卡不完整各自记进 `skipped`（带原因），
  旅程照常走完；
- 回执里 `journey.camps.windows` 是每个营地的窗口与「走完了吗」，
  `journey.camps.settled` 是真正落账的长休，`journey.camps.skipped` 是没成的人。

**昏迷队友什么时候醒**：`stable` 的生物 1d4 小时后恢复 1 点生命值，这个骰在
**变成 stable 那一刻**掷（骰面记在事件的 `wake_roll`，到期时刻记在
`conditions.stable.wakes_at`）。1d4 最多 4 小时 < 营地前半段 8 小时，所以进营地
时已经 stable 的队友**一定在长休开始前醒来**，这次长休对他有效。战斗里不推进
时钟，所以他不会在战斗中途醒——这与规则一致。

已知局限：营地恢复写的是 sheet（不进事件账本），所以从 `dnd2024.travel.completed`
重放不会复原这次恢复；本字段出现之前的旧存档里，`stable` 没有起点，不会自己醒。

---

## 7. 这套结构表达不了什么

| 想写的东西 | 现状 | 建议 |
|---|---|---|
| 「2 只狼伏击」 | 事件行不许点名生物 | 写成遭遇内容（encounter）；路上事件只描述发生了什么 |
| 发物品 / 给经验 | 事件行只能写 `road.*` 事实 | 交给奖励闭环，或写成 GM note |
| 改时间流逝本身 | 只能写 `minutes`，不能写 `advance_time` | 用 `minutes`，让时钟自己走 |
| 一段路走几天 | 由 `edges` 的 `miles` + 台阶决定 | 调 `miles`，不要在事件里补时长 |
| 季节性的路（冬季封路） | `surface` 只有 road / trail / water / trackless | 用运行时 fact 表达，等 `surface` 扩展 |
| 「只在夜里发生」 | 行级 `when: {"time": "night"}`，是覆盖不是加权 | 直接写 `when`；同一格只为夜里写一条，其余交给兜底行 |

写不进去的东西不是失败：**把它作为 GM note 保留，比塞进一个表达不了它的字段里要好。**

---

## 8. 交付之前

1. `validate_content_module.py` 退出码 0；
2. `preview_journey.py` 至少跑通一段，并确认报告里的 `table.ref` 是你那张表（不是
   `srd_wilderness_events`）；
3. 列出假设、损失、未决项——尤其是「这一段原本在模组里怎么写的，我没能保留哪一部分」；
4. 交草稿，不直接覆盖既有作者内容。

校验只能保证**形状与接线**，保证不了内容好不好：节奏、信息量、选择是否有意义，
仍然要人看一遍。
