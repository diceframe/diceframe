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
| 不写 `journey` | 内置 `srd_wilderness_encounters` 的 `default` 环境（common 层） |
| 只写 `environment` | 显式选择地貌：合成 `default`（common）+ 同名地形（biome，如有）；内置表有 `default` 层兜底，任何地貌都能成立，`forest` 额外写林地特有的行 |
| 两项都写 | 使用你声明的那张表，且只采这个环境；你必须在这块地貌里写出自己的行 |

**引用失败不会回退到内置表。** 这是有意的：一个指错表的地图如果悄悄用了 SRD 的森林表，
作者会以为自己的内容生效了一整场，而玩家看到的每一次路上事件都来自别处。声明了引用时，
`environment` 必须出现在**你自己那张表**的 `environments` 里——模组层不覆盖这个声明就不采。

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

- **单层可以不满；合成后必须铺满 d100。** 三层按 `default`（内核 common 层）→ 同名地形
  （内核 biome 层）→ 你这张表（module 层）合成一张表；**同格后者胜**。所以你可以只写
  5–10 条特色行，没写的格由内核 `default` 层填；但合成后 1–100 每一格都必须落在某一行里，
  且每格有一个无条件的兜底行。内核没有的档位（例如 `5-10`）你自己不写满就会被拒绝。
  同一张表里两条无 `when` 的行占据同一格仍算作者错误（跨层的覆盖才合法）。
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
  系统知道这一段的起始时刻时才参与，不知道就落回无条件行。因此合成后的每一格必须有
  无条件行。模组层带 `when` 的行只接手它声明的那个时辰，下层无条件行仍作该格兜底。
- **`again`（可选）是这一格的第二次**：`{"premise": ..., "present": [...]}`。
  数据源是 `journey.seen`（已打开过的随机行 id，随存档累积，打开场景即记录）；
  再次掷到同一行时换用 `again` 的 `premise` / `present`，`id`、`minutes`、
  `outcomes` 与 `when` 仍取行本身。预设 Adventure 场景不计入，预览同样读取
  `seen` 但不写入。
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
| `journey_table_incomplete` | 和内核 common/biome 合成后 d100 仍有空格（常见于模组自加了一档却没写满） | 补上空格，或补满你声明而内核没有的那一档 |

正常情况下，一张坏表在 catalog 装载阶段就先失败了，`journey_table_invalid` 很少出现——
它兜的是「目录里拿得到记录、重新装配成表时却过不去」这种漂移。单层表可以只写一部分格，
所以「有洞」本身不再是 catalog 错误；洞填不满时由 `journey_table_incomplete` 说清是哪一格。

与表有关的拒绝码有四类，都退出 1，都把原因写成一句话：
`catalog_invalid`（模块自己装不上，比如行形状坏或同层两道无条件行重叠）、
`event_table_unresolved`（引用指不到表）、
`event_table_environment_missing`（表没有你要的环境）、
`event_table_incomplete`（合成后仍盖不满抽骰空间）。

`preview_journey.py` 输出路线、时长、段数、**选中的表与来源**、每段的掷段结果、
合成后的最终表（`composed`：每行来自 `common` / `biome` / `module` 哪一层、占了哪段 d100，
作者能直接看出自己那几行挤掉了哪一格），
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

第 3 节允许你只写特色行、把其余格留给内核 `default` 层；那是「不写」而不是「硬补」，
和把一张 d8 表拉伸成 100 格不是一回事。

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

路上出了事（随机遭遇，或模组排定的场景），旅程停在那一刻：

- 时钟停在事发那一分钟——**含此前路上已经耽误的时间**（一张烂泥路事件花掉的
  两小时也在里面），所以 `halt.at` 可能比「事发在第几分钟」更靠后；
- 位置写在**最后经过的节点**上。服务端不会为了「在半路」造一个临时地点——
  地图只承认内容里声明过的地方；
- 没走完的那一段记为 `halt`：`at_ref`（站在哪个节点）、`walked_minutes`（纯走路
  走到第几分钟，见 §6.1）、`remaining_minutes`（还剩多久）、`edge`（`from` / `to` /
  `walked_miles` / `walked_minutes`，即这条路上已经走了多少）。`edge` 不是新地点，
  是进度；
- **续行就是一次新的旅行**，但它会接着上次的进度：从 `at_ref` 出发去 `to` 那条路时，
  已经走过的英里会被扣掉。停在 beacon→mill 的 4.5 英里处，剩下的 7.5 英里
  （150 分钟）才是要付的价，不是整条 12 英里（240 分钟）；
- **停点只结算走路，场景的耗时留给走出它的那一程**：表里那一行的 `minutes`
  （例如冲毁的浅滩 240 分钟）不进停点时的时钟，而是记进旅程快照
  （`journey.scene_minutes`），下一次旅行动身时先补扣，再走剩下的路。这两笔分开算，
  是因为合进 `travel.minutes` 就等于把「站着不动」报成「走得更慢」，而那个数
  是英里数的价。快照里记不记，决定这段时间是存在还是**永久消失**；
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
- **筛营地用纯走路分钟**（`halt.walked_minutes`），不是回执的 `minutes`：后者含
  路上事件耽误的时间，拿它筛会把停点往后推、多算营地。`at` 回答「时钟到哪」，
  `walked_minutes` 回答「走到哪」，两者只在有路上事件时不同；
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

写不进去的东西不是失败：**把它作为 GM note 保留，比塞进一个表达不了它的字段里要好。**

---

## 8. 交付之前

1. `validate_content_module.py` 退出码 0；
2. `preview_journey.py` 至少跑通一段，并确认报告里的 `table.ref` 是你那张表（不是
   `srd_wilderness_encounters`）；
3. 列出假设、损失、未决项——尤其是「这一段原本在模组里怎么写的，我没能保留哪一部分」；
4. 交草稿，不直接覆盖既有作者内容。

校验只能保证**形状与接线**，保证不了内容好不好：节奏、信息量、选择是否有意义，
仍然要人看一遍。
