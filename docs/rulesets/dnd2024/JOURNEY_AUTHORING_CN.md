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
| 不写 `journey` | 完全走旧行为：内置 `srd_wilderness_encounters` + 它唯一的环境（`forest`） |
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
        {"roll": [1, 40], "id": "gulls_over_the_wall", "premise": "Gulls wheel inland.",
         "present": [{"creature": "seagull", "dice": "2d6"}]},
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

- **d100，全覆盖。** 每个环境/档位下，1–100 每一格都必须落在某一行里，不能重叠、不能留空。
  缺一格就是「掷到这一格什么都没有」——而这一格没人写过。
- **`tiers` 与环境的档位必须互相覆盖。** 声明了 `5-10` 却没有对应行，或者写了 `5-10` 的行
  但没有任何等级带能选中它，都会被拒绝（那种行合法，却永远掷不到）。
- **一行要么给决定，要么给线索。** 两者都没有的，是质地，不进表：风、雨、
  「今天走得更慢」都由每一段的叙述承担，空路由 `gate` 决定要不要发生，不占格子。
  给决定的例子是渡口没了、绞架挂着人、一支商队；给线索的是断掉的足迹、远处的烟、
  一直跟着你们的那只猫头鹰。
- **一行就是一次遭遇的开场。** `present` 说「谁在这里」，不是说「敌人是谁」：
  两只鹿和两只狼同形，敌意由桌面决定。空 `present` 也是合法的一行——一座还有余温的空营、
  一个没人收的绞架，都算场景，掷到它队伍一样停下。
- **`premise` 是一小段，不是一句。** 开场 + 两三条看得见的路 + 各自要付什么，
  用散文写（「Athletics DC 13 拉绳过河，装备全湿」这类），不新增 `checks` 字段：
  真正的检定由 GM 在场景里按需发起。上面的示例为省篇幅只写了一句。
- **`minutes` 是场景的代价，不是路上的小插曲。** 0–1440，在 `travel.resume`
  时才结算，停点当场不扣时钟。
- **`outcomes` 只允许 `road.*` 命名空间的 `set_fact` / `remove_fact`。** 写时钟会被拒绝：
  `advance_time` 会绕过到期结算。
- **`tiers` 为空表示全档通用**（神社、绞架、冰洞），不必在四个档位各抄一遍；
  一行也可以同时声明多个档位。
- **`when`（可选）是覆盖，不是加权。** 同格后者胜；`{"time": "night"}` 只在
  系统知道这一段的起始时刻时才参与，不知道就落回无条件行。因此每一格必须有无条件行。
- **`again`（可选）是这一格的第二次**：`{"premise": ..., "present": [...]}`。
- `id` 只能是 `[a-z][a-z0-9_]{0,59}`，且全表唯一。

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
| `journey_ref_kind_invalid` | 引用指向了别的内容类型 | 指向事件表（`kind: event_table`）；现在只有这一种表 |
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

## 6. 这套结构表达不了什么

| 想写的东西 | 现状 | 建议 |
|---|---|---|
| 「2 只狼伏击」 | 事件行不许点名生物 | 写成遭遇内容（encounter）；路上事件只描述发生了什么 |
| 发物品 / 给经验 | 事件行只能写 `road.*` 事实 | 交给奖励闭环，或写成 GM note |
| 改时间流逝本身 | 只能写 `minutes`，不能写 `advance_time` | 用 `minutes`，让时钟自己走 |
| 一段路走几天 | 由 `edges` 的 `miles` + 台阶决定 | 调 `miles`，不要在事件里补时长 |
| 季节性的路（冬季封路） | `surface` 只有 road / trail / water / trackless | 用运行时 fact 表达，等 `surface` 扩展 |

写不进去的东西不是失败：**把它作为 GM note 保留，比塞进一个表达不了它的字段里要好。**

---

## 7. 交付之前

1. `validate_content_module.py` 退出码 0；
2. `preview_journey.py` 至少跑通一段，并确认报告里的 `table.ref` 是你那张表（不是
   `srd_wilderness_encounters`）；
3. 列出假设、损失、未决项——尤其是「这一段原本在模组里怎么写的，我没能保留哪一部分」；
4. 交草稿，不直接覆盖既有作者内容。

校验只能保证**形状与接线**，保证不了内容好不好：节奏、信息量、选择是否有意义，
仍然要人看一遍。
