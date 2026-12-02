# S0-GEO2 任务书：区域成员判定改为单位级（相交即中）

| 项 | 值 |
|---|---|
| 性质 | 任务书（不含代码），接 `S0GEO1_AREA_EFFECTS_TASK_SPEC_2026-11-30.md` 步 1 |
| 日期 | 2026-12-01 |
| 前置结论 | `S0GEO1_AREA_COVERAGE_SURVEY_2026-12-01.md`（实测、参考实现调研、候选 A/B/C/D） |
| 上游 | #951（已合并，`c06144f`）建立了格级判定；#970（已关闭）只修了原点，没修判定对象 |
| 一句话 | **谁被影响由"单位是否与形状相交"决定，不由"格子是否被覆盖过半"决定** |

## 0. 决策记录

维护者已裁定，不再就本节重开讨论。

| 编号 | 决策 | 日期 |
|---|---|---|
| **D4** | **判定对象是单位，不是格。** "某格被覆盖过半"只是把几何翻译到网格时的一种操作单位，不是规则对象；用它来回答"谁受影响"会让多格单位自相矛盾（底座由等大整格拼成时，`any(格 ≥ 50%)` 是 `单位 ≥ 50%` 的严格超集）。 | 2026-12-01 |
| **D5** | **阈值取 A：相交即中。** 形状与单位底座有正面积相交即受影响，不设覆盖率门槛。理由：50% 与"碰到"都不天然正确，而 A 最简单、是 B/C/D 的超集（只加不漏，出错方向单一）、且不需要"半个格"这个常数。 | 2026-12-01 |
| **D6** | **单位区域 = footprint 矩形**（`footprint.w/h`，以格为单位）。本作没有长条形底盘，`w ≠ h` 不需要支持，但函数按矩形写，不假设正方形。 | 2026-12-01 |
| **D7** | **不做规则选项层。** 另一套口径（半格 / 相对覆盖率）本片不实现，也不留开关。选项层是独立工作量，已登记 **GAP-63** 并搁置。 | 2026-12-01 |
| **D8** | **原点仍由调用方给，本片不改它。** 几何不假设原点在格交点；`zone_origin_point` 维持"锚点格心"（现状）。吸附与否属输入层，等 targeting 意图那一片。 | 2026-12-01 |

D1（S0-GEO1）的"面积覆盖按半格判"由此被 D4 取代，D1 里关于"源点取格交点"的部分并入 D8（降级为输入约定，不是规则）。D2（任意角）、D3（只按平面算）不变。

**由此产生的两条实现约束：**

1. **判定路径上不再出现格枚举。** 一次求交即可，不需要 `covered_cells` 之类的中间集合。任何"先算格、再数格"的写法都是把 D4 又退回去了。
2. **阈值必须是面积量，且与棋盘无关。** `cell_size` 可配（`DEFAULT_CELL_SIZE_FT = 5`），所以 ε 写 ft²，不写格²。

## 1. 语义

```
命中(单位, 形状) ⟺ area(形状 ∩ 单位底座) > ε_area       ε_area = 1e-6 ft²
```

三条读法：

1. **只判单位，不判格。** 多格单位没有特殊分支——它的底座就是一个 2×2 / 3×3 / 4×4 的矩形，和 1×1 走同一条路径。
2. **ε 只处理"零面积相切"。** 形状的边缘正好压在底座边上时交面积为 0，语义上是"不重叠"，所以用 `>` 而不是 `>=`。**ε 不是阈值**：擦碰面积 1 ft² 是命中，0.01 ft² 也是命中——那正是 A。这一点必须写死在规格里，见 §7 风险 1。
3. **单位没有底座就不在区域里。** grid 战斗里取不到 `spatial_position` 的 actor 返回 `False`（现状语义，不改）。

> 为什么不是"覆盖率 ≥ 50%"：那是**相对**阈值，所需绝对面积随体型平方增长——Medium 12.5 ft²、Large 50、Huge 112.5、Gargantuan 200，同一个法术打超巨型要 16 倍覆盖。单位越大越难命中，单调性方向反了。详见调研笔记 §8.6。

## 2. 契约

### 2.1 新增

```python
# src/rulesets/dnd2024/combat/spatial.py
def area_intersects_position(
    board: Mapping[str, Any], area: Mapping[str, Any], position: Mapping[str, Any],
) -> bool:
    """形状与这个 token 的底座是否有正面积相交（阈值 > 1e-6 ft²）。"""
```

内部：

| 形状 | 求交 |
|---|---|
| `sphere` / `cylinder` / `emanation` | `_circle_rect_area(cx, cy, size_ft, x0, y0, x1, y1)`（已有，经蒙特卡洛核对） |
| `cube` | 矩形 ∩ 矩形（一次夹逼，`max(0, min(x1) - max(x0)) * max(0, min(y1) - max(y0))`） |

`area` 入参与 `area_covered_cells` 完全一致（`shape` / `size_ft` / `origin_point`），**唯一区别是 `origin_point` 允许任意浮点**，不再要求格交点。`size_ft` 对 sphere 是**半径**（沿用 `_disc_cells` 的既有换算：`radius = size_ft`，单位英尺）。

### 2.2 删除

| 符号 | 理由 |
|---|---|
| `area_covered_cells` | 判定路径不再需要格集合；唯一调用方是 `area_contains_position` |
| `area_contains_position` | 被 `area_intersects_position` 取代（**不并存**：两套口径同时存在，测试只会测到其中一套） |
| `_box_cells` / `_disc_cells` | 同上 |
| `_HALF_CELL` / `_AREA_EPSILON` | 随格枚举一起消失；ε 改为 `ft²` 量纲的 `_AREA_TOUCH_EPSILON_FT2 = 1e-6` |

保留 `_circle_rect_area` / `_circle_integral`——它们是新路径的核。

> 显示用途（在棋盘上高亮区域盖住哪些格）目前没有消费者，不预留。将来要做，那是"格心在形状内"的**渲染**语义，与本判定无关，**不许复用同一个函数**。

### 2.3 消费方

| 位置 | 改动 |
|---|---|
| `obscurement.zone_contains`（`obscurement.py:129`） | 调用点（`:153`）改为 `area_intersects_position`；其余逻辑不动 |
| `obscurement.zone_members`（`:159`） | 不改。它按投影从 `spatial_position` / `positions` 取花名册，本来就不会漏人 |
| `environment.obscurement_row` / `_zone_cover_level` | 不改代码，成员集合变大时行为随之变 |
| `view._actor_view` → `resistance_from_owner` | 同上 |
| `resolution` 的 Land's Aid / Sanctuary | 同上 |

`zone_contains` 的 theater 分支（`abs(position - origin) <= reach`）**一个字节都不改**。

### 2.4 "原点不包含在区域内"

2024 规则里锥与线的 point of origin 不包含在区域中。**A 口径下这条不再自动成立**：15 尺锥的顶点放在格心时，施法者自己那格被盖 12.5%（3.1 ft²），放在格角是 25%（6.25 ft²）——半格口径够不到 12.5 ft²，A 一碰就中。

所以 A 需要一条显式规则，且必须解释成"**含原点的那个单位**不含在内"（把"点"提升为"点所在的空间"），否则这条规则在 A 下是测度零、没有作用。

本片不实现（cone / line 仍在 `AREA_SHAPES_RESERVED`），**在这里登记，避免锥上线时漏掉**。锥/线那一片必须带这条规则和 `includes_origin` 字段的用例。

## 3. 行为差异

A 是现行口径（格级 OR）的**超集**：只新增命中，不新增漏判。所以回归风险方向单一——区域成员集合只增不减。

| 场景 | 现行（格级 OR） | 本片（A） |
|---|---|---|
| Medium 被刮到一角（覆盖 20% 的格） | 不中 | **中** |
| 2×2 被刮掉一个角格的一半（单位覆盖 12.5%） | 中 | **中** ← 见 §7 风险 1 |
| 5 尺半径球点格心（1 格） | 1 人 | **4 人**（相交的 4 个底座） |
| 5 尺立方体摆在格交点（旧：0 格） | **0 人** | 与底座相交者全部命中 |
| 4×4 被 5 尺立方擦到（单位覆盖 6%） | 中 | 中 |
| theater 区域 | 按 reach | **完全相同** |

第二行和第五行是**有意保留**的：A 的语义就是"碰到就中"，不是"被大半身子盖住"。上一轮把 12.5% / 3.1% 当成缺陷，是判定对象之外的误判（调研笔记 §1.2 修正块）。

## 4. 迁移与兼容

- **旧存档**：现存存档全部是 theater 模式，`grid_2d` 是本轮新引入的，没有"旧局里已有 grid 区域"要迁。
- **进行中的 grid 战斗**：区域成员是查询时算的、不落事件，升级后按新语义重算。这是特性不是事故，因为 grid 区域本身尚未发布。
- **事件流**：本片不新增、不改任何事件字段。

## 5. 测试计划

`tests/rulesets/test_dnd2024_geo_area.py` 现有 9 条里,5 条直接断言格集合，随函数一起删除；其余改写。新增用例必须能回答"为什么是 A"，而不是只回答"新函数返回了什么"。

| # | 用例 | 钉住什么 |
|---|---|---|
| 1 | Medium 与 20 尺球只有 5% 底座相交 → 命中 | A 的语义本身（不是 50%） |
| 2 | 4×4 与 5 尺立方相交 6% → 命中 | 单调性：大体型不能更难命中 |
| 3 | 形状边缘与底座边**重合**（交面积 0）→ 不命中 | ε 只处理相切 |
| 4 | 5 尺立方摆在格交点、Medium 站旁边 → 命中 | 旧口径"真实区域影响零人"的怪例消失 |
| 5 | 2×2 只有角格被刮 12.5% → 命中，**用例名直说这是意图** | 防止下一轮当成 bug 修 |
| 6 | 同一区域下 Large 的花名册包含它，且 `zone_members` 顺序稳定 | 与 `zone_members` 的接线 |
| 7 | theater 区域对同一批 actor 的判定与改动前逐字相同 | 零回归 |
| 8 | grid 战斗中取不到 `spatial_position` 的 actor → `False`，不抛 | 语义 3 |
| 9 | 走施法路径（`fog_cloud`）造 grid 区域后，Large 单位在成员里 | 端到端，不只测纯函数 |

纯函数用例用 `board` 常量与格坐标（1 格 = 5 尺），断言落在布尔与成员集合上，不落在视图字段上。

## 6. 不做

| 项 | 归属 |
|---|---|
| 规则选项层（另一套口径可选） | **GAP-63**，搁置 |
| cone / line 的几何与"原点不包含" | 下一片；本片只登记规则（§2.4） |
| 掩体 / 实体障碍与区域的交互 | **GAP-1**（无视线模型）已有缺口；本片不碰，也不假装它不存在 |
| 立方体原点在面上（现状是中心，2024 PHB 是"任一面上的任一点"） | 已知偏差，需要 `direction` 字段，随 cone/line 一起 |
| 高度 / 多层棋盘 | S0-GEO1 D3 不变 |
| 玩家自由放置区域（targeting 意图） | 另立；本片不动 `zone_origin_point` |
| 棋盘上高亮"盖住了哪些格" | 渲染语义，未出现需求，不预留 |

## 7. 风险

1. **"12.5% 也算命中"会再次被当成 bug。** 上一轮整个调研就起因于此。对策：§3 表格、§5 第 5 条用例名、以及调研笔记 §1.2 的修正块，三处都写明这是 A 的**定义**，不是瑕疵。要改的是口径（GAP-63），不是实现。
2. **行为变更面比代码变更面大。** 只动一个函数，但所有 grid 区域的成员集合都会变大（含 Land's Aid、Sanctuary、fog 类）。grid 区域尚未发布，无外部影响；本地回归里任何"成员数"断言都要重新核对，不能只改期望值。
3. **浮点方向。** ε 与 `>` 的组合让"相切"稳定判为不命中；`_circle_rect_area` 已在 28 组蒙特卡洛与 180 组对称性上核对过（最大绝对误差 0.0357 格²，纯采样噪声）。
4. **性能是净收益。** 现在是"每个 actor 枚举约 52 格"，改后是"每个 actor 一次求交"。

## 8. 验收

1. `ruff check src/`
2. `mypy`（按 `pyproject.toml` 的 files 清单）
3. 全量 `pytest`（basetemp 与非系统盘临时目录按 `docs/ENGINEERING_RULES.md` §15.3）
4. `tests/architecture` 的体积棘轮：`spatial.py` 会变短，只卡上限，基座不需要重设
5. 执行记录（`## 9`）按惯例写：偏差、未决、只看门禁才现形的缺陷

## 9. 执行记录

### 9.1 落地范围（2026-12-01）

| 文件 | 改动 |
|---|---|
| `combat/spatial.py` | 新增 `area_intersects_position` / `_footprint_rect` / `_rect_rect_area`；删除 `area_covered_cells` / `area_contains_position` / `_box_cells` / `_disc_cells` / `_HALF_CELL` / `_AREA_EPSILON`；新增 `_AREA_TOUCH_EPSILON_FT2 = 1e-6` |
| `combat/obscurement.py` | `zone_contains` 的 grid 分支改调新函数；新增 `zone_applies_to`（包含 + `beneficiaries`）与 `affecting_zones` |
| `combat/view.py` | `_actor_view` 增加 `view["zones"]` |
| `tests/rulesets/test_dnd2024_geo_area.py` | 9 条 → 17 条（含 5 条格集合用例删除后的替代） |
| 前端 4 个文件 | `RulesetCombatTarget.zones` / `BattleToken.zoneIds` / 网格令牌的 `zone-affected` 环 / 两条用例 |

### 9.2 与任务书的偏差

1. **净行数不是"减 90 行"。** 删除约 71 行（含常量），新增约 68 行，`spatial.py` 833 → 830（净 −3）。此前估的"约 90 行出"是按旧函数体长度算的，实际被新增的求交函数吃掉了。真正的收益在判定路径（每 actor 约 52 次格子求交 → 1 次），不在行数。
2. **§5 第 9 条改成"区域事件 → actor 视图"，没有走施法整链。** 施法 → 建区 → 判定的链路已有覆盖（`test_dnd2024_obscurement_levels.py` / `test_dnd2024_land_active.py` 全绿），本片新增的只有"判定结果进视图"这一段，所以直接钉那一段。
3. **相切用例改用任意浮点原点**（`{x: -2.4, y: 5.74}`，r=37）。圆整半径下 `_circle_rect_area` 的相切残差全是 0 或负数，证明不了 ε 承重；换成 D8 允许的任意点后残差是 **+2.8e-14**，`> 0` 会误判命中。这条同时把 D8 的"原点可以是任意点"钉住了。

### 9.3 未决

- `affecting_zones` 挂在 `_actor_view` 上，攻击结算、可用性判断等 mechanics 路径也会各算一遍（zone 数 0–3，`position_of` 是字典取值）。zone 数量增长后应把它移到纯投影侧，别让它变成判定路径的固定开销。
- 前端的环只是"有可见标记"，颜色/形状未定，也不进 i18n——按维护者要求"方式不重要且后面可能改"。

### 9.4 只看门禁才现形的缺陷

1. **`zone_applies_to` 自己又写了一份阵营推导。** 初版用 `actor_id.startswith(("player:", "companion:"))` 判 side，而 `primitives.py` 早就有 `actor_side(actor_kind(...))`，注释原话是「敌我判断必须基于 side，而不是 kind」。问题不在于结果错（两者对现存的三种前缀一致），而在于**我一边在 docstring 里写"免得视图再实现第四遍"，一边造了第三份**。已改为调 `actor_side`。行为差异只在未知前缀：从 `"enemy"` 变成 `""`，两者都不等于 `"party"`，`beneficiaries` 判定不变。这一条是逐行复核 diff 时发现的，用例和 ruff/mypy 都不会报。
2. **相切用例在圆整半径下证明不了 ε 承重**（见 §9.2 第 3 条）。原计划用 5/10/15/20 尺半径测，实测残差全是 0 或负数；换成任意浮点原点才拿到 +2.8e-14。如果不先量一遍就写用例，这条会是**假绿**。

### 9.5 门禁结果

环境：`E:/Github/diceframe/.venv/Scripts/python.exe`，**Python 3.11.15**（2026-12-01 21:46 由另一会话对齐上游重建），`ruff 0.17.6`、`mypy 1.20.2`、`pytest-xdist 3.8.0`。

- `ruff check src/` → All checks passed
- `mypy` → Success: no issues found in 153 source files
- 全量 `pytest tests -n 4 --dist loadfile` → **2 failed, 12355 passed, 12 skipped**（60m16s）
  - 2 条 = `test_updater.py::test_safe_extract_writes_and_cleans_paths_beyond_max_path`、`test_runtime_dependencies.py::test_startup_installs_requirements_when_pydantic_ai_is_missing`；在 `7fae6e2e` 的纯文档树上跑同一批 node id，**同样 2 failed**，故为本机环境基线，非本改动引入
- 前端：`vitest`（GridBoard / BattleView）17 passed；`eslint` 干净

**环境造成的两轮废数据**（记录下来，免得下次重踩）：

| 轮次 | 环境 | 结果 | 判定 |
|---|---|---|---|
| 1 | 3.13 → 中途被换成 3.11 | 10 failed + 3 errors | 10+3 全部在 base 上复现（`Docker update requires cp311, running cp313`），环境基线 |
| 2 | 重建中途 | 19 failed + 3 errors | **作废**：多出的 9 条 `KeyError: 'WEBP'` 是 worker 解释器在跑动中被换掉（worker 头写着 `Python 3.13.14`），串行复跑两边各 15 passed |
| 3 | 3.11.15，跑前跑后指纹一致 | **2 failed + 12355 passed** | 有效（rebase 前） |

教训：共享 venv 会被别的会话重建，**长跑前后必须 `ls -ld .venv/Lib` 记指纹**；判"有没有新增失败"必须拿 base 在同一解释器上跑同一批 node id，不能拿上一轮的数字当基线。

### 9.6 rebase 到 `40fc652b` 之后的门禁

冲突两个，都是真的：`GAP-63` 被 Alert 那条线占用（选项层改号 **GAP-64**，四处引用点同步改），`GridBoard.vue` 被另一条线改成了 `tokenItems` / `item.box` / portrait 结构（zone 环按新结构重写，没有把旧模板塞回去）。

| 项 | 结果 |
|---|---|
| `pytest tests -n 4` | **2 failed, 12674 passed, 12 skipped**（57m36s）——失败集合与 9.5 完全相同；用例数 12355 → 12674，差额来自 rebase 带进的其它 PR |
| `ruff check src/` | All checks passed |
| `mypy` | 153 files, no issues |
| `vitest run`（**全量 276 文件**） | **2055 passed**，4m31s |
| `vue-tsc -b` | 只剩 `driver.js` 缺失（既有环境缺口，`package.json:29` 有声明、四个工作树的 `node_modules` 都没有；装上后该错误消失） |

两件只在门禁里现形的事：

1. **`BattleToken#zoneIds` 写成必填，漏了第三处手工夹具。** `vue-tsc` 报 `TacticalVisuals.test.ts` 缺 `zoneIds`；`vitest` 跑同一份代码是绿的（`undefined` 走 `v-if` 就是假）。**前端三道门禁一道都不能省**：runtime 绿不等于类型对。
2. **`useTheme.test.ts` 的 15s 超时是负载敏感的。** 与后端全量并行时挂（10.4s vs 15s 上限），机器空下来单独跑就过。前端全量与后端全量不要同时跑。

`driver.js` 的安装方式记一笔：**npm 走代理只认环境变量 `https_proxy`**，`--proxy=` 参数会失败（`npm error type: 'system'`）。
