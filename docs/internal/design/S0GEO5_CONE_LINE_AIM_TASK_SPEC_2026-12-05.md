# S0-GEO5：锥与线的朝向（aim）

日期：2026-12-05
前置：#1038（S0-GEO4，分支 `feat/dnd2024-geo4-placement`，未合并）之上叠加。
分支：`feat/dnd2024-geo5-cone-aim`

## 0. 为什么有这一片，以及我上一轮的错判

GEO1/GEO3/GEO4 三份任务书都把"锥与线的朝向"写在"不做"里。GEO4 收尾时我照着任务书把
它列为**阻断项**，理由抄的是 GEO1 那句"锥与线需要旋转求交（S0-GEO1 步 3）"。那句话已经
过期：`spatial.py` 早已实现 `_rotated_shape`（锥=53°三角形、线=旋转矩形），并且有
`test_a_fifteen_foot_cone_is_a_53_degree_triangle` / `test_a_line_of_width_five_reaches_two_columns`
盯着。**维护者追问"到底难在哪、FVTT 不是有参考实现吗"之后实测，才发现阻断根本不成立。**

FVTT 那类项目提供的参考实现是**人拖模板**：`MeasuredTemplate` 有 `direction`/`angle`，玩家拖
到哪就朝哪，安全性靠人看。那部分我们也有了（几何 + `direction_deg` + 意图校验）。它们**没有**
解决的是"没有手的 AI 朝哪边"——FVTT 里 AOE 是 DM 放的。所以本片的真正工作量不在几何，在
三个接缝。

**顺带纠正上一片的一处事实错误**：GEO4 §9.2 与 PR 正文写过"贴面立方今天根本没有入口（落点
没有、按目标又被校验拒）"。**这是错的**：面板有 `facingDegrees()`，把"点一个生物"翻译成
`direction_deg`，`buildCastPayload` 对 `origin_mode: face` 只发角度不发目标，
`Dnd2024CombatPanel.test.ts:401` 就在断言 `direction_deg: 45`。真正丢掉贴面立方的只有
**AI 托管清单**（`area_placements` 返回 `[]`）。本片一并把这两处记录更正。

## 1. 现状盘点（实测，不是推断）

| 能力 | 位置 | 用例 |
|---|---|---|
| 锥/线求交（含旋转、53° 半角） | `spatial._rotated_shape` / `CONE_HALF_ANGLE` | `test_dnd2024_geo_area.py:137,161,175,199` |
| 意图读朝向、缺朝向报错 | `spatial.area_placement` / `INVALID_AREA_DIRECTION` | 同上 |
| 写路径要求朝向 | `validation_spells.py:366-384`（本地算 `turns`） | `test_a_cone_originates_from_the_caster_not_from_its_first_target` |
| 结算原点在施法者 | `area_settlement._anchor_actor` | 同上 |
| 贴面立方的玩家入口 | `Dnd2024CombatPanel.facingDegrees` → `direction_deg` | `Dnd2024CombatPanel.test.ts:401,410,434` |
| 区域数据装载 | `catalog._validate_area_effect` | `test_dnd2024_combat_catalog*` |

结论：**服务端能算、能校验、能结算；玩家能瞄贴面立方。** 缺的是下面三处。

## 2. 三处缺口

### G1 内容写不进来

`catalog.AREA_SHAPES = {sphere, cube, cylinder, emanation}`，注释仍是"锥与线需要旋转求交
（S0-GEO1 步 3）"。写 `shape: cone` 会在装载期报 `combat area shape is invalid`。
并且当前校验对**所有**形状都要求正整数 `size_ft`，而线在几何里读的是 `length_ft` +
`width_ft`（`spatial._rotated_shape` 的 line 分支），所以就算放开白名单，线仍然装不进来。

`effect_items.SPELL_EFFECT_KEYS` 也没有登记 `direction_deg` / `length_ft` / `width_ft`
（注释写着"等第一条锥形法术进来时再加"——现在就是那个时候）。

### G2 玩家没有"瞄准"入口

`useGridCombat.placeable` 要求 `UNTURNED_AREA_SHAPES.has(shape)`，锥/线直接不 arm；
`battleView.areaOverlay` 对它们返回 `null`（画不出模板）；面板的 `spellNeedsTargets` 对
非 face 的区域法术要求落点，而落点发的是 `area_origin`，服务端会说"缺 `direction_deg`"。

### G3 AI 没有朝向候选

`area_candidates` 对 `not anchored_on_target(area)` 直接返回 `[]`——锥/线/贴面立方因此连
一个候选都没有；`area_placements` 同判据返回 `None`（"没有落点自由度"），托管清单就把
雷鸣波整个丢掉。这不是"暂时不用"，是**枚举阶段就消失**。

## 3. 决定

### D1 「会转」只有一个判据

新增 `spatial.needs_direction(area) -> bool`：`origin_mode == face` 或 `shape in {cone, line}`。
消费者：`validation_spells`（删掉本地 `turns` 表达式）、`view`（投影 `area_aim`）、
`targeting`（候选分族）、`availability`（能不能放）。前端**不推**这张表，只读投影。

`needs_direction` 与 `anchored_on_target` 是**两个不同的问题**，不合并：
- `anchored_on_target` = 源点在"被点名的生物"还是施法者（决定 `_anchor_actor` 与 `area_anchor`）；
- `needs_direction` = 选了源点之后还要不要一个角。
  `origin_mode: self` 的球是"源点在施法者、不需要角"——两者都为假，因此仍然没有落点自由度。

### D2 内容层按形状校验尺寸

- `AREA_SHAPES` 加 `cone` / `line`；
- `cone` / `cube` / `sphere` / `cylinder` / `emanation`：`size_ft` 正整数（现状）；
- `line`：`length_ft` 与 `width_ft` 正整数，`size_ft` 不再要求；
- `SPELL_EFFECT_KEYS` 登记三个几何键。

装运数据**本片不改**：放开的是"能不能写"，不是"写了什么"。加数据是下一片的事。

### D3 玩家输入 = 瞄准（不给"拖拽")

两种输入都归一到 `direction_deg`：

1. **点棋盘**（复用现有落点点击）：点格心/交点 → 从施法者锚点到该点的角度。棋盘上任何
   一格都能点，因此可以朝空地放——这是拖拽之外唯一的自由度来源。
2. **点一个生物**（沿用 `facingDegrees`）：贴面立方今天就是这么用的，保留。

载荷：转向型法术只发 `direction_deg`，**不发** `area_origin`（源点由几何定义在施法者身上，
发点位会让服务端多一次"这个点合法吗"的判断，而它本来不该有自由度）。`subject: chosen` 的
转向法术仍可点名（`takes_chosen_targets` 不变）。

### D4 模板只画，不算

`AreaOverlay` 增加 `polygon`（点数组，格子坐标）。锥画 53° 三角形，线画旋转矩形，
贴面立方画从施法者边出发的矩形。前端仍然**不判断谁在圈里**（§0 约束 1）。

### D5 AI：8 个罗盘方向

转向型法术的候选 = 施法者锚点 × `(0,45,90,135,180,225,270,315)`，每个方向用**同一个**
`spatial.area_intersects_position` 判定，产出 `AreaCandidate(direction_deg=…)`。
门槛不变：`allies == 0 且 hostiles ≥ 2`。排序键 `(not safe, -hits, distance, x, y, deg)`——
`safe` 仍在收益之前（§8.7 判断 1 的理由不变）。

8 档而不是 16/自由角：锥的判定是"多边形与足迹的**正重叠面积**"，16 档会带来大量等价候选，且让
"同一局面必选同一点"的确定性变脆。需要更细是实测之后的事（登记为未决）。

### D6 `area_placements` 的门槛换成"能不能放"

判据从 `anchored_on_target(effect)` 改为 `anchored_on_target(effect) or needs_direction(effect)`：

| 形状 | 有落点自由度 | `area_placements` |
|---|---|---|
| 球/立方/圆柱（居中） | 点 | 点族候选 |
| 锥/线/贴面立方 | 角 | 角族候选（`direction_deg`） |
| `origin_mode: self` 的球 | 无 | `None`（照旧按目标） |
| `subject: chosen` | 无（点名） | `None`（照旧按目标） |

## 4. 分层改动

| 文件 | 改动 |
|---|---|
| `combat/spatial.py` | 新增 `needs_direction(area)`（唯一判据） |
| `combat/catalog.py` | `AREA_SHAPES` 加锥/线；按形状校验尺寸 |
| `combat/effect_items.py` | `SPELL_EFFECT_KEYS` 登记 `direction_deg` / `length_ft` / `width_ft` |
| `combat/validation_spells.py` | 删本地 `turns`，改问 `spatial.needs_direction` |
| `combat/view.py` | 投影 `area_aim: 'point' \| 'angle'`（来自 `needs_direction`） |
| `combat/targeting.py` | `AreaCandidate.direction_deg`；`area_candidates` 分两族（点族 / 角族） |
| `combat/availability.py` | `_area_spell_options` / `area_placements` 门槛换成 D6；意图按族发键 |
| `combat/hosted_choices.py` | 落点选项带上 `direction_deg`（`**placement` 已通用，需核对键名） |
| `frontend…/hud/spellAim.ts`（新） | `aimDegrees(from, to)` / `aimPointDegrees(from, point)`，从面板搬出 |
| `frontend…/hud/spellPayload.ts` | `buildCastPayload` 区分"点"与"角"，角型不发 `area_origin` |
| `frontend…/hud/battleView.ts` | `AreaOverlay` 加 `polygon`；`areaOverlay` 支持转向三形状 |
| `frontend…/hud/GridBoard.vue` | 渲染 `polygon` 覆盖层 |
| `frontend…/hud/useGridCombat.ts` | `placeable` 读 `area_aim`；`overlay` 传方向与施法者锚点 |
| `frontend…/hud/SpellPlacement.vue` | 瞄准提示文案；点面从"落点"改为"朝向" |
| `frontend…/Dnd2024CombatPanel.vue` | 用 `spellAim`，删本地 `facingDegrees`（面板只剩 3 行余量，必须净减） |

## 5. 验收

- **声明**：一条 `shape: cone` / `shape: line` 的区域效果装载通过；`line` 缺 `width_ft` 装载失败；`cone` 缺 `size_ft` 装载失败。
- **写路径**：锥在棋盘上不带 `direction_deg` 被拒（文案说缺什么），带上就结算；顶点在施法者身上。
- **玩家**：选中锥法术 → 棋盘上点一格 → 得到 `direction_deg`，服务端接受；预览金环罩住的人与真实施放逐条相同（沿用 GEO4 的同链断言）。
- **AI**：两个哥布林在锥的 8 方向之一里 → 一次施放命中两个；锥指向队友 → 不施放，落到下一档；`area_placements` 对锥返回非空且每个候选 `allies` 为空。
- **托管清单**：`cast_spell` 选项里出现锥（带 `direction_deg`），且不存在罩住自己的方向。
- **模板**：锥画三角形、线画旋转矩形；前端仍不判断成员（`grep` 无第二套命中实现）。
- **判据唯一**：`grep -rn "face" src/rulesets/dnd2024/combat/` 里"要不要朝向"只剩 `spatial.needs_direction` 一处。

## 6. 不做

- 装运数据不加锥/线法术（本片只放开声明能力）。
- 不做拖拽定角、不做 16 档/自由角（D5 的"8 档"是 v1 决定，登记未决）。
- 不做"朝向也参与 AI 评估"（仍只看命中数与安全，不排序"哪个方向更好"）。
- 不做锥/线的射程预判（前端仍不预判，服务端 dry-run 说话）。

## 7. 顺序与体积

1. `spatial.needs_direction` + `catalog`/`effect_items` 放开 + 用例（不改变任何玩家/AI 行为）；
2. `view.area_aim` + `validation` 收口（仍不改行为）；
3. 前端：`spellAim.ts` + `spellPayload` + `useGridCombat`/`GridBoard` + 文案；
4. AI：`targeting` 角族 + `availability` 门槛 + `hosted_choices`；
5. 文档：本文件 §8 执行记录、GEO4 §9.2 更正。

体积：`Dnd2024CombatPanel.vue` 1867/1870 —— 第 3 步**必须净减**（`facingDegrees` 搬走 ~24 行，
换进 ~10 行调用）。`availability.py` 1601/1691，仍有 90 行。

## 8. 执行记录

落地日 2026-12-05。叠在 #1038 的 `9c3c2973` 上，仍是 `feat/dnd2024-geo5-cone-aim`。

### 8.1 门禁

| 门 | 结果 |
|---|---|
| `ruff check src/ tests/` | All checks passed |
| `mypy`（`pyproject.toml` 的逐文件清单） | Success: no issues found in **157** source files |
| `pytest tests/architecture` | **202 passed**（体积棘轮、依赖债、审计守卫全过） |
| `pytest tests`（`-n 6 --dist loadfile`） | **13080 passed / 6 failed / 12 skipped**；6 条里 2 条是本片的错（已修+复跑）、4 条是环境，逐条见 §8.6 |
| **`vue-tsc -b --force`** | 干净（无输出） |
| `eslint .` | 干净（无输出） |
| `vitest run` | **294 files / 2196 passed**（单独跑）。与后端全量并行时出现过 2 条负载型假红，见 §8.4 |

### 8.2 验收对照（§5 逐条）

| 验收条 | 落在哪 |
|---|---|
| 锥/线装载通过；线缺 `width_ft` 失败；锥缺 `size_ft` 失败 | `tests/rulesets/test_dnd2024_area_declarations.py`（7 passed） |
| 棋盘上锥不带 `direction_deg` 被拒且版本不变；带上就结算；顶点在施法者 | `test_dnd2024_geo_settlement.py` 四条（`_as_turning`） |
| 玩家点一格得到角度、服务端接受 | `Dnd2024GridCombatPanel.test.ts`「aims a cone by clicking a cell…」（`direction_deg: 0`、无 `area_origin`/`target_ids`）+ 预览同角度 |
| AI：一次命中两个；指向队友则不施放 | `test_dnd2024_ai_area_targeting.py`（阶梯 + 真结算 `check.resolved` 名单） |
| 托管清单里出现锥（带 `direction_deg`） | `tests/test_ai_combat_choices.py::test_a_hosted_seat_is_offered_the_cone_it_can_aim`（**真席位**，不是只验 `area_placements`） |
| 模板：锥三角形、线矩形，前端不判成员 | `SpellAim.test.ts` + `GridBoard.test.ts::draws a turned template as a polygon in cells` |
| 判据唯一 | `grep origin_mode` 后，"要不要朝向"只剩 `spatial.needs_direction`；`validation_spells` 里另外两处 `face` 是"贴面立方不接受落点/目标"，不是朝向问题 |

### 8.3 与任务书的偏差

1. **`spellAim.ts` 只出 `aimDegrees(from, to)`**，没有任务书 §4 列的 `aimPointDegrees`。
   两个输入的归一化结果都是 `GridPoint`（token → `tokenAnchor`，点格 → 格点半点），
   拆成两个函数等于把同一段 `atan2` 写两遍，而"第二份会先漏"正是本片要避免的。
2. **`hosted_choices.py` 只改注释**。核对结论：`add()` 把 `**placement` 合进候选字典，
   `validate_intent` 走真校验，`direction_deg` 原样通过——一行新代码都不需要。
3. **面板 1863 行**（基线 1770，上界 1870）。任务书写的"1867"是 GEO4 收尾数字，
   删掉 `facingDegrees`（24 行）、换进 `spellAimDegrees`（10 行）后落在这里。
4. **托管清单那条验收用了真席位**。任务书只写"核对键名"，但键名对了不等于席位看得见：
   `hosted_intent_choices` 只服务 AI 接管的**玩家**席位，用同伴测等于测另一条路。
   所以补了一条用法师预设 + `player:ai1` 的用例。

### 8.4 只有跑门禁才现形的缺陷

1. **`vue-tsc` 报三处 TS2322，vitest 与 eslint 全绿**。给 `SpellPayload.test.ts` 的
   `THUNDERWAVE` 夹具补 `area_aim: 'angle'` 之后，对象字面量把联合类型放宽成 `string`。
   `tests/**/*.ts` 在 typecheck 范围内，而本地 `vue-tsc -b` 还信任 `.tsbuildinfo`——
   必须 `--force`。修法是给夹具加 `as const`。这是"vitest 全绿 + eslint 绿 ≠ 类型过"的
   第三次复现。
2. **两条 vitest 红是负载型假红**：`mapLayout.test.ts` 的性能阈值（844ms > 800ms，用例
   自带注释写明"单文件跑约 100ms 内"）与 `useTheme.test.ts` 的 15000ms 超时。当时后端
   全量 `-n 6` 在同机跑。单独跑这两个文件 29 passed；收尾再单独跑全量 **294 files /
   2196 passed**。**前后端全量不要同时跑**——否则真红会混在假红里看不见。
3. **`test_the_angle_options_are_intents_the_server_accepts` 先死在信封上**。第一版只拼
   `type`/`actor_id`/`spell_ref`/`slot_level`，`_validate` 先拒 `intent_id`；补了还会撞
   `expected_version`。于是按真实提交补齐三件套（`intent_id`/`expected_version`/
   `submitted_by`）——这条用例守的是"角度能不能被接受"，不该在信封上先死一次。
4. **走 `runtime.hosted_intent_choices` 时自定义的锥声明不生效**。`_combat_engine` 每次
   新建引擎、目录从 bundle 重读（`runtime.py:598`），改 `engine.catalog` 影响不到它，
   于是锥掉进"按目标枚举"分支、用例假绿。托管那条因此直接调模块函数并传入手里的引擎
   （runtime 上是纯委托，`runtime.py:1301`）。这不是产品缺陷，但"改了目录却没生效"
   这种假绿值得记一笔。

### 8.5 未决与已知脆弱点

- **8 档罗盘是 v1 决定**（D5）。锥用例的几何实测过一遍：施法者锚点 `(3.5,4.5)`、
  哥布林格心 `(5.5,5.5)` 与 `(6.5,5.5)`，其中一个的**格心**恰好落在 `atan2(1,2) =
  atan(0.5) = 26.565°` 的半角线上。但成员判定是"多边形 ∩ 足迹的**正面积**"
  （`_polygon_rect_area > _AREA_TOUCH_EPSILON_FT2`，epsilon 1e-6），量到的重叠是
  **12.5 ft² 与 3.65 ft²**（足迹 25 ft²）——不是擦边，浮点差一位翻不动它。
  这条记在这里是因为"格心在边上"很容易被误当作脆弱点，下次别再重算一遍。
- **装运数据里还没有锥/线**，本片全部锥用例都是把 `burning_hands` 的声明改写出来的。
  加数据是下一片。
- **前端仍不预判成员**：模板只画（`areaOverlay` 生成 `polygon`），`GridBoard` 只渲染。
- **会转 + `subject: chosen` 的组合仍然没有选项**：`_area_spell_options` 与
  `area_placements` 都对 `takes_chosen_targets` 直接跳过，于是锥/线只能"照放"或干脆
  不出现。"又一个角度又点名几个人"在今天没有表达面（要么 `direction_deg`、要么
  `target_ids`，两者一起发会被 `validation_spells` 按 face 立方那条拒）。装运数据里
  没有这种法术，登记为未决。
- `hosted_choices` 的 `limit=48` 与"落点选项吃满配额"仍是 GEO4 就登记的未决，本片多了
  8 个方向只会让它更快到顶。

### 8.6 全量回归，以及它抓到的两条（我自己的错）

`pytest tests -n 6 --dist loadfile`：**13080 passed / 6 failed / 12 skipped**（44 分钟）。
6 条里前两条是本片引入的，后四条是环境：

| 失败 | 归因 | 处理 |
|---|---|---|
| `test_dnd2024_geo_settlement.py::test_a_shape_without_rotation_support_is_refused` | 靶子是 `shape="cone"`，而这条用例的**前提**在 S0-GEO1 步 3 就不成立了（锥早就会算），本片把声明也放开后就必然红 | 改名 `test_a_shape_the_geometry_does_not_know_is_refused`，靶子换成 `shape="beam"`。原文的"锥需要旋转求交所以装载期拒绝"是那份过期结论的又一处残留 |
| `test_dnd2024_effect_items.py::test_the_shipped_spell_effects_only_use_declared_keys` | 我把三个几何键登记进了 `SPELL_EFFECT_KEYS`，而装运数据里没有一条锥/线，全集守卫当场报"declared-but-unused" | 见下面"两次都错的判断" |
| `test_updater.py::test_safe_extract_..._beyond_max_path` | `OSError: [Errno 53] 找不到网络路径`（`\\?\E:\pytest-tmp\...`），E 盘长路径的既有环境问题 | 既有基线，不在本片范围 |
| `test_local_tts_runtime.py` × 2 | `LocalTtsRuntimeError: 当前 Python 环境没有可用的 pip`（共享 venv 无 pip） | 既有环境，同上 |
| `test_runtime_dependencies.py::test_startup_installs_requirements_...` | 同一条 pip 缺失 | 既有环境，同上 |

**两次都错的判断**（值得单独记，因为两次都"看起来很有道理"）：

1. 第一次：登记三个键，然后想"`direction_deg` 不是声明字段，是意图字段"，把它从白名单
   里**删掉**。
2. 删掉之后 `test_the_declaration_may_carry_a_direction` 立刻红——因为
   **`area_settlement.py:653` 真的会读声明上的 `direction_deg`**：意图给了朝向就用意图的，
   没给就用声明里的默认朝向（陷阱/固定朝向的区域需要这个）。
3. 于是改回去：三个键都登记，并在全集守卫上开一个**会过期**的豁免
   `UNAUTHORED_GEOMETRY_KEYS`，注明"第一条锥/线数据进来时删掉它"。

教训：判"一个字段有没有人读"不能靠记忆里的调用链，得 `grep` 到读它的那一行。
`grep -rn direction_deg src/rulesets/dnd2024/combat/` 里 `area_settlement.py:652` 就在那儿，
我第一轮没看它。


### 8.7 叠到 Eoeoy 的两处修复之上（2026-12-05 18:27）

本片原本基于 `9c3c2973`；写完后 #1038 上又多了两条维护者提交 `67d458b4` / `86e29349`，
本片因此重放到 `86e29349`。它们都落在本片动过的同一批文件上，其中一条是**语义冲突**，
不是文本冲突：

| 他的改动 | 与本片的关系 | 解冲突时保留什么 |
|---|---|---|
| `67d458b4` 非 GM 预览只拿名单，不拿批次（批次里有每只怪的豁免加值与法术 DC，预览免费可重复，等于零成本侦察） | 与本片无交集（本片没动 `_preview_cast`） | — |
| `86e29349` 阶梯逐个落点试到第一个合法为止（`ranked_area_candidates`），并让 `area_placements` 不再摆"谁也罩不住"的点 | 阶梯的意图构造在他的循环里写死 `"area_origin": dict(chosen.origin)`；本片要求会转的形状发 `direction_deg` | **保留他的循环，用 `**placement_fields(chosen)` 取代 `area_origin`**。写死 `area_origin` 会让锥拿到一个没有朝向的意图，`validation_spells` 必然拒——候选再多也白搭 |

另外把 `_area_spell_options` 的 docstring 改了：它原先写"锥、线、贴面立方都由
`anchored_on_target` 一次判掉"，而代码早已是 `anchored_on_target or needs_direction`，
本片正好是让后一半真正生效的那一步，两句话不能同时留着。

`availability.py` 体积记录随之从 1608 起算（他的基线），本片解得 1617，仍在
"记录值 + 100" 之内，没动 `file_size_baseline.py`。

复跑：受影响 8 个文件 253 passed；`tests/architecture` 202 passed；`ruff` / `mypy` 干净；
全量见 §8.8。
