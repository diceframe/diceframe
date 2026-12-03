# S2：遭遇难度预算（XP 表 + 判定器 + 内容审计）

> 任务书。2026-12-03。基线：`main`（MM9/MM10 已合，MM11A 在 #1031）。
> 前序设计见 `docs/internal/design/S0MM11A_STATBLOCK_TEXT_TASK_SPEC_2026-12-02.md`。

## 1. 问题

`difficulty` 是**写的标签**，不是算出来的结论：

```jsonc
// presets/encounters/srd_training_encounters.json
{"id": "goblin_patrol", "difficulty": "standard", "enemies": [...]}
```

全仓没有任何代码把"这支队伍 + 这组怪"换算成难度（grep `xp_budget` / `adjusted_xp` 零命中）。
后果有三层：

1. 模组声明的难度可以撒谎，且没人发现；
2. 临时遭遇的平衡校验用的是 HP/AC 代理（`director/temporary_encounter.py:226`），
   不同怪物之间**不可比**——十只哥布林与一头熊可能总血量相同，威胁差得远；
3. 纯 AI GM 没有人兜底，也就没有第二双眼睛发现"这一战会团灭"。

## 2. 事实（可复核）

| 事实 | 位置 |
|---|---|
| 遭遇实体只有 `difficulty` 标签，无预算字段 | `content/contracts.py:234` |
| 怪物目录已带 `xp`（goblin-warrior = 50） | `monster_catalogs/srd_monsters.json` |
| 预设遭遇的敌人**没有** `xp` 字段，只有 `cr` | `presets/encounters/srd_training_encounters.json` |
| 预设遭遇的实体 kind 是 `encounter_catalog`，不是 `encounter_profile` | 同上（信封字段） |
| 模板里目前**没有任何** `encounter_profile` 实体（契约有，数据无） | `grep -r encounter_profile templates/` 零命中 |
| 临时遭遇的平衡是 HP/AC/攻击加值代理 | `director/temporary_encounter.py:226-263` |
| 内容实体由 bundle 按 `kind` 自由归集，**无中心注册表** | `rulesets/bundle.py:283-330` |
| `automation_level` 闭集 = `deterministic / guided / reference` | `rulesets/bundle.py:18` |
| 角色卡目前只允许**单职业**（`len(class_levels) != 1` 即拒绝） | `character/builder.py:887` |
| 等级读取现有写法只取第一个 class_level | `advancement_access.py:20-27` |

## 3. 数据：新增一个内容实体

`templates/rulesets/dnd2024_srd/content/encounter_rules/srd_encounter_budget.json`

```jsonc
{
  "schema_version": 1,
  "kind": "encounter_budget",
  "id": "srd_encounter_budget",
  "source_ref": "srd-5.2.1:encounter-building",
  "automation_level": "deterministic",
  "per_character": [
    {"level": 1,  "low": 50,   "moderate": 75,   "high": 100},
    {"level": 2,  "low": 100,  "moderate": 150,  "high": 200},
    ...  /* 1..20，见 §4 */
  ],
  "cr_to_xp": {"0": 10, "1/8": 25, "1/4": 50, "1/2": 100, "1": 200,
               "2": 450, "3": 700, "4": 1100, "5": 1800, "6": 2300, ... /* 到 30 */},
  "guards": {
    "hard": {"multiple_of_high": 2, "cr_above_party_max": 5},
    "warn": {"enemies_per_character": 2, "cr_above_party_average": 3}
  },
  "zero_cr_xp": 10
}
```

规则：

- **只认主来源**。若某个非主内容包声明了 `encounter_budget`，加载即报错——难度门槛是
  安全网，不允许被模块放宽（与"模块不能改规则"同一条原则）。
- `per_character` 必须恰好 20 行、等级 1..20 各一行；`low < moderate < high`；逐级不减。
- `cr_to_xp` 覆盖 0、1/8、1/4、1/2 与 1..30，值是正整数；用于给**只有 CR 的敌人**
  （预设内联敌人）定价。
- `zero_cr_xp` 单独一条：目录里 CR 0 的 `xp` 就是 0，照着算会让"十条狗"变成零预算。

## 4. 预算表（每角色 XP 上限）

| 级 | 低 | 中 | 高 | | 级 | 低 | 中 | 高 |
|---|---|---|---|---|---|---|---|---|
| 1 | 50 | 75 | 100 | | 11 | 1900 | 2900 | 4100 |
| 2 | 100 | 150 | 200 | | 12 | 2200 | 3700 | 4700 |
| 3 | 150 | 225 | 400 | | 13 | 2600 | 4200 | 5400 |
| 4 | 250 | 375 | 500 | | 14 | 2900 | 4900 | 6200 |
| 5 | 500 | 750 | 1100 | | 15 | 3300 | 5400 | 7800 |
| 6 | 600 | 1000 | 1400 | | 16 | 3800 | 6100 | 9800 |
| 7 | 750 | 1300 | 1700 | | 17 | 4500 | 7200 | 11700 |
| 8 | 1000 | 1700 | 2100 | | 18 | 5000 | 8700 | 14200 |
| 9 | 1300 | 2000 | 2600 | | 19 | 5500 | 10700 | 17200 |
| 10 | 1600 | 2300 | 3100 | | 20 | 6400 | 13200 | 22000 |

来源标注 `source_ref`；两个独立第三方来源数字一致，仓库内没有 SRD 正文可对，
所以用一条**结构性用例**守住它（单调性、每级三档比例合理、与 CR→XP 的增长同向）。

## 5. 算法

模块：`src/rulesets/dnd2024/encounters/budget.py`（新 package，`encounters/` 是
"遭遇级规则"的 owning module，不塞进 `combat/`——它不参与回合内结算）。

```python
@dataclass(frozen=True)
class Party:
    levels: tuple[int, ...]          # 每个角色一个等级

def party_budget(table, party, tier) -> int      # Σ table[level][tier]
def roster_xp(roster, catalog, table) -> int     # Σ count × creature_xp
def difficulty_of(roster, party, table, catalog) -> Difficulty
def verdict_of(...) -> Verdict                    # ok / warn / refuse + reasons
```

判定：

```
xp = roster_xp(...)
if   xp <= budget(low):      "low"
elif xp <= budget(moderate): "moderate"
elif xp <= budget(high):     "high"
else:                        "beyond"
```

`verdict_of` 在难度之外再给硬/软结论（见 §6），并返回 `reasons: list[str]`
供界面与日志直接展示（不许让调用方自己拼文案）。

`creature_xp(creature)`：优先用目录里的 `xp`；为 0（CR 0）时用 `zero_cr_xp`；
没有 `xp` 字段时用 `cr_to_xp[cr]`；三者都拿不到 → **fail closed**（抛错，不猜）。

队伍等级：`party_levels(instance)` 汇总每个角色的 `class_levels`（求和，夹到 1..20）。
今天只允许单职业，但**求和**是防御性写法——多职业一旦放开，这里不能悄悄取第一个
（现有 `advancement_access._level` 就是取第一个，属于隐患，本片不改它，只在新模块里
用正确口径，并加一条注释说明差异）。

## 6. 阈值与"不合理"

| 判据 | 类型 | 说明 |
|---|---|---|
| 总 XP > `multiple_of_high` × 高档预算 | **拒绝** | 不是难，是团灭 |
| 单只 CR > 队伍最高等级 + `cr_above_party_max` | **拒绝** | 一个法术就清场 |
| 敌人数 > `enemies_per_character` × 人数 | 警告 | 行动经济碾压（规则书明确提醒） |
| 单只 CR > 队伍平均等级 + `cr_above_party_average` | 警告 | 单怪失衡 |

阈值来自数据文件，不写死在代码里；但**数据文件只认主来源**（§3），所以"可配置"
不等于"可被模块放宽"。

## 7. 本片交付范围

**做**：

1. 内容实体 + 加载与校验（`kind: "encounter_budget"`，只认主来源）；
2. `encounters/budget.py`：`party_budget` / `roster_xp` / `difficulty_of` / `verdict_of`；
3. **内容审计**：`scripts/audit_encounters.py`，覆盖今天**实际存在**的两类来源：
   - `kind: "encounter_catalog"`（`presets/encounters/srd_training_encounters.json`，
     2 个预设、敌人内联、只有 `cr` 没有 `xp`）；
   - 模块内容包里的 `kind: "encounter_profile"`（按 `{ref, count}` 引用怪物 profile；
     今天模板里 0 条，但契约存在，审计要能跑空集而不是崩）。

   打印实算难度与声明难度的差异；不符即非零退出（CI 可用）。
4. 用例：表结构、判定边界、混合等级、CR 0 兜底、缺 XP fail closed、两个既有预设计算正确。

**不做**（留给后续）：

- 不接 `combat.start` 硬门（S4）；
- 不替换 `temporary_encounter` 的 HP/AC 代理（S4）；
- 不改 `difficulty` 标签的语义与存储（S4 才让它与实算比对）；
- 不做采样器与生成器（S6+）；
- 不动 `advancement_access._level`（只在注释里点名差异）。

## 8. 验收

- 表：20 行、等级连续、`low < moderate < high` 且逐级不减（用例）；
- `party_budget`：单角色、四人同等级、混合等级（3/3/3/5）各一条断言；
- `difficulty_of`：每档边界值（等于上限 → 属该档；上限 +1 → 升档）各一条；
- 硬判据：2× 高档拒绝、单只 CR 超 +5 拒绝，各一条；
- CR 0：十条狗不是零预算（用 `zero_cr_xp`）；
- 缺 XP：目录里没有 `xp`、`cr_to_xp` 也没有 → 抛错而不是当 0；
- 审计脚本：对当前两个预设输出与 `difficulty` 标签一致的结论（若不一致，如实打印差异，
  并在任务书里记一条"标签与实算不符"的后续动作）；
- 全量 `pytest tests/architecture tests/rulesets`、ruff、mypy、两个 audit 脚本不变差。

## 9. 风险

- **表可能记错**：仓库无 SRD 正文，只能靠结构性用例 + `source_ref` 标注；若后续拿到
  SRD PDF，第一件事是逐格核对。
- **`cr_to_xp` 与目录 `xp` 可能不一致**：用例要覆盖"同一 CR，目录 xp 与表值相符"，
  不符即报错（两者同源，漂移说明导入器或表有误）。
- **审计会对既有预设报差异**：这是本片想要的结果，但不许为了"绿"去改预设的标签；
  差异要么修数据，要么在任务书里登记为已知偏差。

## 10. 执行记录（2026-12-03）

**审计首跑即抓到一处真问题，已修数据、未改标签语义**：

```
Encounter audit for 4 x level 3        （修前）
  goblin_patrol   standard  low   50   mismatch
  crypt_pair      standard  low  100   mismatch
```

两只"训练遭遇"在 4×3 级队伍的预算（中档 900）下各只花 50 / 100 XP，
慢说 moderate，连 low 档（600）都不到——在任何等级都会判 low。
`difficulty` 标签写错了，改成 `low`。审计复跑 `--strict` 通过。

**实现中的两处判断**（写在这里，免得后人重推）：

1. `_roster_creatures` **只把 `creature_id` 当初目录键**。预设敌人自带 `id`
   却是**实例 id**（`goblin-warrior-1`），拿它查目录会静默查空或查错。
2. 审计脚本同时接受两种难度词表：内容侧 `story/standard/challenging/lethal`
   与预算侧 `low/moderate/high/beyond`，映射写在脚本里（`expected_tier`）。

**验证**：`pytest tests/architecture tests/rulesets` 4061 passed / 0 failed；
ruff、mypy（157 files）通过；两个 audit 脚本不变差。
