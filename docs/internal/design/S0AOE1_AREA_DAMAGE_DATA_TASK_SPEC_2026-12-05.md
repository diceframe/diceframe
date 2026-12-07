# S0-AOE1 区域纯伤害法术填量（第一批）任务书

> 维护者内部文档。承接 S0-GEO5（锥与线可声明 / 可瞄 / 阶梯有方向可选）。
> 目标：把「一次性、单次豁免、成功半伤」的区域伤害法术按环级从低到高填进装运数据。
> 本片**不加引擎能力**（除两处登记接缝），只加数据与数据侧守卫。

## 0. 前提与已核实的结论

- 区域几何（球 / 立方 / 柱 / 锥 / 线）自 S0-GEO1 步 3 起就在 `spatial` 里，S0-GEO5 放开了
  `cone` / `line` 的**声明**能力与朝向入口。所以本片的数据不需要新的几何机制。
- `spell_formula_node` 已经处理三件事，数据只需写对字段：
  - 升环：`upcast_damage` + `slot_level - spell_level`，且**要求升环骰面与基础骰面相同**
    （`upcast dice sides must match the base formula`）；
  - 戏法升级：环级 0 时按角色等级 ×1/×2/×3/×4（5/11/17 级），不读 `upcast_damage`；
  - 区域结算与施放走**同一个** `damage_node_for`，不会出现"区域路径不升环"。
- `AREA_SETTLEMENT_PAYLOADS = {damage, condition, push}`：本片只用 `damage`（`sunburst` 额外用 `condition`）。
- 已经核实的 SRD 5.2 数字（**逐条读描述文本**，不凭记忆；`circle_of_death` 是 8d8 而非旧版 8d6）：
  `srd_spell_descriptions.json` 为准。

## 1. 本片范围（7 条，环级 2 → 8）

| 环 | 法术 | 形状 | 尺寸 | 豁免 | 伤害 | 升环 | 射程 |
|---|---|---|---|---|---|---|---|
| 2 | `shatter` | sphere | 10 | con | 3d8 thunder | +1d8 | 60 ft |
| 3 | `lightning_bolt` | line | 100 × 5 | dex | 8d6 lightning | +1d6 | Self（长度即射程） |
| 5 | `cone_of_cold` | cone | 60 | con | 8d8 cold | +1d8 | Self |
| 5 | `flame_strike` | cylinder | 10 | dex | 5d6 fire **+** 5d6 radiant | +1d6（两者都加） | 60 ft |
| 6 | `circle_of_death` | sphere | 60 | con | 8d8 necrotic | +2d8 | 150 ft |
| 6 | `freezing_sphere` | sphere | 60 | con | 10d6 cold | +1d6 | 300 ft |
| 8 | `sunburst` | sphere | 60 | con | 12d6 radiant（失败另加 blinded） | 无（固定 12d6） | 150 ft |

`flame_strike` 的两个伤害类型写成**同一结算里的两个 `damage` 项**：一次豁免、两项各掷
（`shared_roll: true`，区域内的怪共享同一组骰）。升环骰"两者都 +1d6"恰好等于
"每个 item 各自加同一个 `upcast_damage`"，所以顶格一个值就够。

`sunburst` 的 blinded 只在**失败**时给（成功只有半伤）：条件项默认就是失败分支，
时长按"目标自己回合末再豁免"写 `upkeep.repeat_save`，与 `sleep` 同一形状。

**次要条款不在本片**：本片是纯伤害数据片，只表达"一次性、单次豁免、成功半伤"。
以下描述里的附加效果有意不建模：`shatter` 对构装体的豁免劣势、`sunburst` 驱散区域
内法术造成的魔法黑暗、`freezing_sphere` 的延迟掷球形态与冻结水面（含受困/挣脱）。
它们需要新的条件或跨回合状态，属于后续独立切片，而不是这里可以顺手塞进 `damage`
或 `condition` 的东西。

## 2. 不在本片（逐条写理由，不埋脚注）

| 法术 | 为什么不做 |
|---|---|
| `burning_hands`（1 环，锥 15） | 它今天被声明成 `saving_throw`（单体）。改成锥是**修正既有声明**，会让 20+ 个把它当"泛用豁免伤害法术"的测试同时失效（metamagic / font_of_magic / hold_person / fighting_style / counterspell…）。这需要逐个把夹具换成另一条单体法术——是独立一片的事，混进来会把 7 条数据的 PR 变成 30 个文件的 PR |
| `acid_splash`（戏法，球 5） | 同上：今天是 `saving_throw`。戏法升级路径已经可用，但同样要先迁测试 |
| `ice_storm`（4 环，柱 20） | 2d10 钝击 + 4d6 寒冷，升环**只加钝击**（+1d10）。今天 `upcast_damage` 是区域级单值，逐 item 应用；冷项骰面 d6 ≠ d10 会直接被 `spell_formula_node` 拒。要它得先做"逐 item 升环骰"，那是一项新键（`damage` 闭集 + 非区域路径），不夹在数据片里 |
| `meteor_swarm`（9 环，四球 40） | 一次施放四个区域，`area_placements` 的"一个候选 = 一处落点"表达不了；且"同时落在两球里只算一次"是额外去重规则 |
| `fire_storm`（7 环，十个 10 尺立方） | 同上（多区域） |
| `delayed_blast_fireball` / `incendiary_cloud` / `cloudkill` / `insect_plague` | 持续区域 + 每回合重结算，属"持续区域/墙"桶，不在"一次性纯伤害"这一档 |
| `vitriolic_sphere`（4 环） | 失败后再吃 5d4（下回合末），是两段结算 |
| `prismatic_spray` / `fear` / `hypnotic_pattern` / `sleeting` 等 | 不是纯伤害：多类型随机分支 / 条件 / 困难地形 |

按 `SPELL_GAP_MATRIX.md` 的几何 AoE 桶（22 条），本片吃掉其中 5 条；
`fireball` / `thunderwave` / `grease` / `stinking_cloud` / `faerie_fire` / `sleep` 已在此前落地。

## 3. 两处数据侧守卫必须同时改（否则第一条线数据进来就红）

1. `tests/rulesets/test_dnd2024_effect_items.py` 的 `UNAUTHORED_GEOMETRY_KEYS`：GEO5 留的
   过期豁免（`direction_deg` / `length_ft` / `width_ft`）。本片 `lightning_bolt` 一旦用了
   `length_ft` / `width_ft`，它们就从"没人用"变成"有人用"，豁免必须同步收窄到只剩
   `direction_deg`——**这正是 GEO5 写下的那句"第一条锥或线数据进来时删掉"**。
2. 同文件的 `_item_covers`：`length_ft` / `width_ft` 不在"字段 → item 位置"映射里。
   `AREA_ORDER = (*AREA_GEOMETRY_KEYS, "settlements")` 说明它们由 `area` 载荷接住，
   映射要补上这两条，否则 `test_every_shipped_spell_effect_accounts_for_every_key` 报
   "既不在 casting 也不在任何 item 里"。

## 4. 验收

新增 `tests/rulesets/test_dnd2024_aoe_damage_spells.py`，对每条法术至少三条：

1. **装载**：`Dnd2024CombatCatalog.from_bundle` 通过（真 bundle，不是手造 dict）；
2. **几何**：谁在范围内、谁不在。线要证明"沿线命中、垂直方向不命中"；锥要证明
   "顶点在施法者身上、60 尺末端仍命中、反方向不命中"；柱要证明"半径内命中、半径外不命中"；
3. **结算**：失败全额、成功半伤、`shared_roll` 只掷一次；升环用**真实 slot_level** 断言骰数
   （例如 `shatter` 用 6 环 = 3d8 + 4d8 = 7d8，不是"多几点"）。

另加两条横向断言：

- 每条法术的 `mode` / `shape` / 尺寸能与 `spatial.needs_direction` 对上（锥线要角度，其余不要）；
- 每条法术在托管席位上真的出现（走 `hosted_intent_choices`，证明 AI 能看见新数据）——
  防空点：数据加了但没人能选。

## 5. 顺序

1. 数据（7 条）+ 两处守卫；
2. 新测试文件，逐条跑绿；
3. `pytest tests/rulesets`、`tests/architecture`、`ruff`、`mypy`；
4. 全量 `pytest tests`（`-n 6 --dist loadfile`，`TEMP` 指 E 盘）；
5. 前端不动（`area_aim` 由服务端投影，锥线自动变成 `angle`；本片没加新交互）。
   唯一要看的：`vitest` 是否仍绿（数据变化理论上不影响前端）。

## 6. 体积

只加数据与一个测试文件，不碰 `availability.py` / `runtime.py` / `api.py` 这三个卡死的文件。
`test_dnd2024_effect_items.py` 只改两个常量/映射，行数基本不变。

## 7. 执行记录

（落地后填）

### 8.1 落地了什么

`templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json` 新增 7 条
`spell_effects`：`shatter` / `lightning_bolt` / `flame_strike` / `cone_of_cold` /
`circle_of_death` / `freezing_sphere` / `sunburst`。装运法术效果 56 → 63，
`scripts/spell_coverage.py` 从 56 条（17%）到 63 条（19%），4-5 环从 5 条到 8 条、
6-9 环从 3 条到 6 条。

新增 `tests/rulesets/test_dnd2024_aoe_damage_spells.py`（38 条）：逐条声明对照规则文本、
逐条"能被选中"（`area_placements`）、几何四例（线的轴向/背后/长度、锥的端点、
柱的半径）、结算四例（共享掷骰、成功半伤、火焰击双类型一次豁免、六条升环骰数）、
日爆的 blinded 只在失败且带重复豁免、以及"投影与几何共用同一个判据"。

### 8.2 只有跑起来才发现的四件事

1. **锥与线会烧到施法者自己**。第一次用 `subject: "all"` 跑 `cone_of_cold`，豁免名单里
   第一个是 `companion:mira`——锥的顶点在他脚下，几何上他自己的格子总与锥相交。
   规则说 "originating from you" 不含源点那个生物，所以数据要写 `subject: "others"`
   （与 `thunderwave` 同一写法）。**这一条与 S0-GEO5 的顶点豁免是同一件事的两半**：
   那边把它从"安全判定"的友军里剔掉，这边必须把它从"结算对象"里剔掉；只做一半，
   要么八个方向全 unsafe，要么每放一次锥自己先挨一发。
2. **`area_placements` 返回 `[]` 有两种完全不同的原因**：敌对目标少于两个（§8.3 的
   "为一只怪花一个法术位不如挥武器"），以及大半径的球把施法者圈进去了。用例里
   一开始两条都撞上：半径 60 尺的球若施法者只站 30 尺外，**每一处落点都不安全**。
   这不是数据缺口，是设计；写用例时必须把施法者退到"射程内、半径外"。
3. **`area_anchor` 对球与柱投影是 `target` 而不是 `self`**。`anchored_on_target` 判的是
   "源点在被点名的生物 vs 施法者"，球没有落点时回落到 `picked[0]`（GEO1-D4 保留的
   旧行为）。只有锥/线才是 `self`。断言按判据写，不按"我觉得它在施法者身上"写。
4. **GEO5 留下的两处过期豁免按承诺收窄了**：`UNAUTHORED_GEOMETRY_KEYS` 从三个键减到
   `direction_deg`（`length_ft` / `width_ft` 随 `lightning_bolt` 变成"有人用"），
   `_item_covers` 补上 `length_ft` / `width_ft` → `area`（`AREA_ORDER` 就是
   `AREA_GEOMETRY_KEYS + settlements`，映射漏了就会报"既不在 casting 也不在任何 item 里"）。
   **这两处不改，第一条线数据一进来就红**——这正是上一版把豁免写成"会过期"的用处。

### 8.3 已知偏差：一维战场上锥与线是对称的

`obscurement.zone_contains` 的一维分支是 `abs(position - origin) <= reach`：一条数轴
上没有朝向，所以 15 尺锥在 theater 里等于"前 15 尺和后 15 尺都算"。锥与线在
S0-GEO5 之前根本声明不进来，这条路径此前没有数据。

本片**不改它、也不用例钉住它**：1D 模型没有 facing，"向前"没有定义，硬加一个
（用 `positions` 的相对符号）就是把语义编进数据。写进这里是为了：下一个人看到
"线在一维里也打身后"时，先知道这是已知的，而不是新引入的；将来给 1D 加朝向时，
不必先删一条把偏差当成正确行为的用例。

### 8.4 门禁

| 命令 | 结果 |
|---|---|
| `ruff check src/ tests/` | 干净 |
| `mypy` | 157 文件干净 |
| `pytest tests/rulesets/test_dnd2024_aoe_damage_spells.py` | 38 passed |
| 受影响 8 个文件（effect_items / area_declarations / geo_settlement / geo_targeting / ai_area_targeting / geo_area / ai_combat_choices / 本片新文件） | 273 passed |
| `pytest tests/architecture` | 202 passed（没碰体积热点） |
| `pytest tests -n 6 --dist loadfile` | 见 §8.5 |
| `vitest run`（前端，本片没动前端） | 295 files / 2198 passed |

### 8.5 全量

`pytest tests -q -n 6 --dist loadfile` → **13146 passed / 4 failed / 12 skipped**（26m08s）。
四条失败全是本机环境，与 dnd2024 无关：

| 失败 | 原因 |
|---|---|
| `test_updater::test_safe_extract_writes_and_cleans_paths_beyond_max_path` | E 盘 `\\?\` 长路径报 `Errno 53`，Linux CI 不复现 |
| `test_local_tts_runtime` × 2 | 共享 venv 没有 pip |
| `test_runtime_dependencies::test_startup_installs_requirements_when_pydantic_ai_is_missing` | 同一条 pip 缺失 |

数值说明：上一轮基线是 13086，重放到 `88a0b23a` 时 main 侧 #1035（TTS）与 #1040
（onboarding）带进 22 条用例，本片 38 条，合计 13146。前端 295 files / 2198 passed。
