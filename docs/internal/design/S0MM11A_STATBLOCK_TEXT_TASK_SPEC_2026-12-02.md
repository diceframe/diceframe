# S0-MM11A：stat block 原文入库，并给"只声明"的特质一个位置

> 任务书。2026-12-02。基线：`main`（MM9/MM10 全部已合，#1017 在评审）。

## 1. 问题

目录里**没有任何一句原文**：特质只存 `{id, params}`，动作只存结构化字段，攻击只存骰式。
于是 GM Agent 拿到的是 `[{"id": "flyby"}]` —— 它不知道那是什么，也无从转述或手工裁决。

这挡住两件事：

1. 已确认要把 18 只的 `Hold Breath` / `Illumination` / `Web Walker` / `Sunlight Sensitivity`
   作为"只声明不结算"入库——只存 id 的话，账本显示"已入库"，实际谁都读不到；
2. 更一般地，任何"叙述这只怪做了什么"的场景都缺素材。

## 2. 事实（四处，都可复核）

- 导入器：`map_traits` 只写 `{id}`；`map_attacks` / `map_actions` / `map_reactions` 都不写
  `description`（契约里 `description` 字段是**允许**的，但全库 0 条填过）。
- 加载校验：`validation.py:575` 对特质行做 `set(row) - {"id","params"}`，多余字段直接拒。
- 视图：`view.py:142` 原样深拷贝 `traits`，字段进就进、不进就不进。
- 消费方：`src/` 里除战斗包与测试外没有任何地方读 `traits`；前端 grep `flyby` 零命中。
  AI 侧的工具只列 `actor_id` / `name` / `kind`，不含 stat block。

## 3. 契约

**每一行都能被读**：

| 段 | 新增字段 |
|---|---|
| `attacks[]` | `description`（这条攻击的原文） |
| `actions[]` | `name`、`description`（原文） |
| `reactions[]` | `name`、`description` |
| `traits[]` | `name`（印刷名）、`text`（原文）、`settles`（见 §4） |

约束：
- 这些字段是**SRD 英文原文**，属内容事实，不是界面文案；展示层仍走 locale（id → 译名）。
- 文本只读，不参与任何判定：引擎的每一条规则仍只读结构化字段。

## 4. "只声明"的特质

新增四个 id，`settles: false`：

```
hold_breath          (params: minutes —— "can hold its breath for 15 minutes")
illumination         (无参数)
sunlight_sensitivity (无参数)
web_walker           (无参数)
```

- 事实来源是 `primitives.PASSIVE_TRAITS`（闭集），行的 `settles` 必须与之**一致**，
  不一致由加载校验拒绝——两处各写一遍必然漂移，所以用校验把它们铐在一起。
- 这四个 id 不出现在任何结算路径里；将来做环境模型（光照、水深、开口）时，
  把它们从 `PASSIVE_TRAITS` 移到会结算的一侧，并补机制与用例。
- 提供一个查询接口 `passive_traits()`，让"等环境模型"的清单可被程序读出，
  而不是靠人记。

## 5. 导入器

- `map_attacks` / `map_actions` / `map_reactions` / `map_traits` 统一附带原文；
- 四个新特质按名字映射，`hold_breath` 从原文读分钟数；
- 缺口账本相应下降（18 只里能落几条落几条，其余仍挂在别的缺口上）。

## 6. 验收

- 每一只已入库的怪，其 `attacks` / `actions` / `traits` 每行都带原文（全目录不变量用例）；
- 四个新特质入库、`settles: false`，且**没有任何结算路径读它们**（用例：用带 `hold_breath`
  的怪跑一次完整攻击，事件流与不带该特质时逐字相同）；
- `settles` 与 `PASSIVE_TRAITS` 不一致时加载被拒；
- `passive_traits()` 返回这四个；
- 视图投影里能读到 `text` / `description`（GM 与前端各一条）；
- 目录体积与条数的变化如实记录。

## 7. 不做

- 不给 `senses` / `languages` / 速度等字段补原文（它们本来就是结构化事实，没有散文）；
- 不做 GM prompt 的接线：本片保证"数据可读、投影带着"；把 stat block 原文塞进
  哪一段 prompt 是消费方的设计，另开。
- 不碰 Regeneration / Death Burst / Fire Aura 这类**有机制**但尚未实现的特质——
  它们要各自的结算原语，不是"只声明"。
