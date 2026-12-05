# S6：野外遭遇表（表结构 + 采样器）

> 任务书 + 执行记录。2026-12-03。基线：`main` + S2（本地未推）。
> 前序：`S2_ENCOUNTER_BUDGET_TASK_SPEC_2026-12-03.md`。

## 1. 为什么是"表"，不是"角色"

最初的方案是给 179 只怪打 `role`（前排/远程/控制）和 `biome`，再由采样器按职能配齐。
这个方案被否掉了，理由成立：

- `role` 是 4e 的战斗职能抽象。拿它约束随机遭遇，等于要求**每场遭遇都像被设计过**——
  狼群永远得配个远程，这本身就是另一种刷怪感；
- 随机遭遇只需要**叙事上合理**：它们住这、它们会一起出现、它们以几只为单位行动。

而这些正是**官方随机遭遇表**（DMG，按环境 × 等级档 × d100）已经在做的事：
"2d4 wolves"、"1d4 gnoll warriors and 2d4 hyenas"——数量与搭配是设计师定的，
一次遭遇 = 表里的一行。

由此，`role` 派生、`habitats` 标注、`group` 形态、`associates` 关系**四项全部取消**，
换成一张表。

## 2. 版权边界（这条决定了内容怎么写）

| 东西 | 状态 |
|---|---|
| XP 预算表（S2） | **在 SRD 5.2.1 里**（Combat Encounters 章节），CC-BY-4.0，可随仓库发布 |
| DMG 的随机遭遇表 | **不在 SRD 里**，不复制 |
| 表的结构（环境 × 档位 × d100 × 条目） | 数学与格式，不受保护 |
| 具体的"选哪些怪、怎么配、行位怎么切" | 可能构成汇编，**我们独立编写** |
| 怪物本身（名字/CR/特质/原文） | SRD，CC-BY，可再分发 |

所以本片的数据 `source_ref` 写 `homebrew:composed-from-srd-monsters`，
并在实体里留一条 `note` 明说"不是任何出版方表格的复制"。
`legal/ATTRIBUTION.md`（"本作品含 SRD 5.2.1 材料"）因此仍然成立。

## 3. 数据

`templates/rulesets/dnd2024_srd/content/encounter_rules/srd_wilderness_tables.json`

```jsonc
{
  "kind": "encounter_table", "id": "srd_wilderness_tables",
  "source_ref": "homebrew:composed-from-srd-monsters",
  "tiers": [{"id": "1-4", "levels": [1, 4]}],
  "environments": {
    "forest": {"1-4": [
      {"roll": [6, 12], "premise": "A carcass has dragged them out of the treeline.",
       "entries": [{"creature": "wolf", "dice": "2d4"}]},
      {"roll": [78, 83], "premise": "Goblins and their wolves, hunting the same trail.",
       "entries": [{"creature": "goblin-warrior", "dice": "2d4"},
                   {"creature": "wolf", "dice": "1d3"}]}
    ]}
  }
}
```

规则：

- 每个 (环境, 档位) 必须**完整覆盖 1–100 且不重叠**——缺一格就是"掷到这一格什么都没有"；
- 每行必须有 `premise`（为什么它们在这里）。空串等于没有，校验拒绝；
- `dice` 支持 `NdM`、`NdM+K` 与固定只数（`1`，印刷表就写 "1 giant hyena"）；
- 表里出现的 creature id 必须在怪物目录里（有用例守着：写了目录没有的怪，永远掷不出来）。

## 4. 采样器语义

`sample_encounter(...)`：

1. d100 选行；
2. 掷该行每项的骰 → roster；
3. **用预算裁剪**：超过队伍高档预算就从 XP 最大的一项减 1，减到 1 为止；
   都只剩 1 还超，就从行末往前丢掉"and"从句；只剩一只仍超 → 如实返回 `blocked`。

关键：**预算是上限，不是配比依据**。采样器只会**减**，永远不会为了"打得好看"加一只怪。

## 5. 本片交付范围

**做**：数据表（forest / 1–4，18 行）、解析与校验、掷骰、采样器、11 条用例。

**不做**：
- 其它环境与档位（hill / underdark / 5–10 …）——目录目前只到 CR 5，5–10 档没素材；
- 反刷怪的前兆/非战斗出口/后果延续（那是 S9，需要遭遇实体与战斗状态配合）；
- 生成时机与触发（纯 AIGM 下"该打了"的判定，S9）。

## 6. 一个已知的粗糙处

档位带宽 1–4 太粗：4×3 级队伍（低档 600）掷出来的每一行都落在 `low`。
这不是 bug，是"一张表覆盖四级"的固有代价——官方表也是这么分的。
当前的处理是**如实报告** `verdict.difficulty`，由调用方决定要不要换更高档；
等目录扩到 CR 8+ 再补 5–10 档，档位就能变细。

## 7. 验证

- 表：覆盖完整、无重叠、premise 非空、creature 都在目录里（4 条）；
- 掷骰：`2d4`、`1d4+1`、固定只数、非法记法（4 条）；
- 采样：正常出 roster、按预算裁剪但不少于 1、单只超预算如实 blocked、未知环境报错（4 条）；
- 全量 `pytest tests/architecture tests/rulesets`、ruff、mypy、两个 audit 脚本。
