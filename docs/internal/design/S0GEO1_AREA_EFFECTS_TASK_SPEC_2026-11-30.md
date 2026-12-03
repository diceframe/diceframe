# S0-GEO1 任务书：区域与范围效应（Area / Zone / AoE）

| 项 | 值 |
|---|---|
| 切片编号 | S0-GEO1（独立于法术线，SP 系列的前置） |
| 目标 | 建立"区域"这一层抽象：形状与成员判定、区域实例、投影、按触发时点结算 |
| 上游依赖 | #909（FVTT 兼容 + 战术场景 M1–M3，**已合并** 2026-11-30T04:10）、ADR-0016（Accepted） |
| 状态 | **实施中**（2026-12-02）：步 1 完成（已由 S0-GEO2 取代）、步 2/2b 完成、步 3 大部分、**步 4 未做**。逐条状态与依据见 §8.22 |

## 0. 决策记录

维护者已裁定以下三条，作为本片的实现前提。不再就这三条重新讨论。

| 编号 | 决策 | 影响 | 日期 |
|---|---|---|---|
| **D1** | **面积覆盖按“半格”判**：某格被形状覆盖 ≥ 50% 即整格受影响。源点取格交点。 | 判定输入是“格-形状交面积”，不是点到点距离。格心法只能作明确标注的过渡实现，且必须有一条与半格口径对齐的用例。 | 2026-11-30 |
| **D2** | **锥与线取任意角**，不吸附到 8 个方向。 | `Area` 必须带 `direction_deg`（浮点）。锥的张角由“截面直径 = 距源点距离”推出，即半角 45°；线是绕源点旋转的矩形带。判定要支持**旋转**三角形/矩形与格的交面积，不能预生成 8 方向查找表。 | 2026-11-30 |
| **D3** | **先按平面算**。高度字段只存不判。 | `cylinder.height_ft` 与锥的“高”都不参与成员判定；`board` 目前没有层，也不加。多层棋盘另立一片。 | 2026-11-30 |

**已定（2026-11-30，维护者裁定）**：

| 编号 | 决策 | 落地方式 |
|---|---|---|
| **D4** | 瞬发 AoE 必须能选**地图上的位置**；召唤与传送同样需要。 | 施法意图新增可选 `area_origin`（`{x, y}` 浮点格坐标：格交点为整数，格心为 .5）与 `direction_deg`。**不复用 `target_cell`**：`target_cell` 是"把一个生物放进某格"（传送已在用，`spatial.teleport_target_cell`），区域要的是"一条边/一个中心落在格交点上"。两者差半格，混用就会重演 §8.2 的偏半格错误。缺省无 `area_origin` 时回落到旧的锚点行为。 |
| **D5** | 尊重原文：`cube` 的源点在**面上**。 | 区域加 `origin_mode: "center" | "face"`，缺省 `center`（保持既有行为）。`face` 时按 `direction_deg` 展开成 `[0, size] × [-size/2, size/2]` 的旋转矩形，源点即贴面那条边的中点。`thunderwave` 用 `face`。 |

**瞬时区域不落盘**：`duration` 是 Instantaneous 的区域法术（火球、雷鸣波、Faerie Fire、Sleep）声明 `settlements: [{at: "on_create", ...}]`，在施法那一刻结算一次，不创建 zone。这样"瞬时"与"持续"共用同一套声明与求值，区别只在有没有实例。

已由我按规则原文定下、可供否决的一条：

| 编号 | 决策 | 依据 |
|---|---|---|
| **D6** | 锥的半角取 **atan(0.5) ≈ 26.57°（总角 53°）**，不是 45°。 | 2024 术语：「锥状沿轴任意一点的截面直径等于该点到源点的距离」→ 半宽 = 距离/2。45° 会让 15 尺锥从 4 格涨到 10 格以上。参考实现 `@ttrpg/measurement` 用的是 45°，与规则原文不符，本片不采。 |

由此产生的两条实现约束：

1. **覆盖判定必须支持旋转**（D2）。sphere/cylinder/cube/emanation 仍可与格做轴对齐求交；cone/line 需要旋转多边形求交。这是本片唯一有实质数学难度的部分，单独一个函数、单独一组用例。
2. **不再追求“形状 → 预计算格表”**（D2）。每次按 `(origin, direction, size)` 现算，格数规模是几十格，性能不构成问题；预计算会让任意角变成 8 方向。

## 1. 调研结论（先于设计）

### 1.1 上游已经给了什么

`#909` 合并后，`src/rulesets/dnd2024/combat/spatial.py` 提供了二维几何的权威：

| 能力 | 签名/字段 | 备注 |
|---|---|---|
| 棋盘快照 | `board: {id, width, height, cell_size, distance_metric, walls[{x0,y0,x1,y1}], scene_revision?}` | `cell_size` 默认 5 尺；`distance_metric` 只接受 `"dnd2024"` |
| 位置 | `spatial_position[actor] = {x, y, footprint:{w,h}}` | 单位是**格**，不是尺；`anchor` 是 footprint 中心（float） |
| 距离 | `chebyshev` / `distance_ft` | **Chebyshev × cell_size**：对角也按 5 尺 |
| 阻挡 | `wall_blocks(board, start, end)` | 用 footprint 锚点连线与墙段求交 |
| 移动 | `move_cost_ft` / `check_move` | `target_cell` 字段归它所有 |
| 目标格 | `require_target_cell(payload)` | 目前只服务移动，不服务法术 |

战斗侧 `_distance` 已按模式分派（`engine.py:1228`）：

```python
def _distance(self, combat, first, second) -> int:
    if spatial.is_grid(combat):
        return spatial.distance_between(combat, first, second)
    return abs(self._position(combat, first) - self._position(combat, second))
```

### 1.2 上游没有覆盖什么（本次要补的）

**区域完全没有接二维。** 证据链：

- `zone.created` 只写 `origin: int`（`spell_resolution.py:554`），没有 `projection`、没有二维原点。
- `zone_covers(zone, origin: int, position: int)` = `abs(origin - position) <= radius`（`obscurement.py:103`）。
- `_position()` **不按模式分派**（`engine.py:1225`），永远读 1D 的 `combat["positions"]`。

**因此这是一个现存缺陷，不是待开发功能**：在 `grid` 战斗里，`fog_cloud` / `darkness` 的遮蔽判定拿 1D 坐标去比二维棋盘上的位置。`_distance` 修了，区域没修。

### 1.3 区域的消费者有四个，不是一个

| 消费者 | 位置 | 用途 |
|---|---|---|
| 遮蔽合并 | `environment.py:225` | zone → 逐角色遮蔽等级 |
| 第二次遮蔽路径 | `environment.py:274` | 同上（另一处读取） |
| 视图投影 | `view.py:398` | `resistance_from_owner` 的庇护区域 → 角色视图 |
| 庇护成员 | `resolution.py:1021` | `sanctuary` 用 `zone_members` 判谁在区域内 |

`zone_members(combat, zone, positions: dict[str, int], predicate)` 的签名假定了 1D。**这是迁移必须一并改掉的接口**，否则调用方要自己判断模式，分叉会立刻回来。

### 1.4 三种位置模式

ADR-0016 §2 写了 `theater` / `zone` / `grid` 三种。代码里只有 `POSITION_MODE_GRID`，**`zone` 模式没有任何实现**（`git grep POSITION_MODE_ZONE` 为空）。

本片结论：`zone` 模式按"已声明、未实现"处理，几何层只支持 `theater_1d` 与 `grid_2d`。遇到 `zone` 模式时区域相关能力 **fail closed**（不猜坐标），而不是退化成 1D。

### 1.5 两个度量不是一回事（关键设计点）

`distance_ft` 用 **Chebyshev**，这对移动是对的（2024 规则：每格 5 尺，对角同价）。但**用它做面积判定会明显放大**：

半径 20 尺（4 格）的球：

| 度量 | 覆盖格数 |
|---|---|
| Chebyshev ≤ 4 | **81**（9×9 方阵） |
| 格心欧氏 ≤ 20 尺 | **49** |

`@ttrpg/measurement` 的文档把同一结论写在 API 注释里：「`squareDisc` 用 Chebyshev 得方阵，`circleSquare` 用 Euclidean 得圆盘；5e 球体在方网格上用 `circleSquare`」。这是第三方独立验证，不是我一个人的读法。

再叠加 2024 DMG 的网格规则：**源点取格交点，某格被覆盖 ≥ 半格即整格受影响**。所以面积判定是“按格算覆盖比例”，不是“按格心算距离”。上面第二行只是说明两种度量差多少，不是实现口径。

> **移动度量（Chebyshev）与面积判定（覆盖比例）必须分开，各自只有一个实现。**

面积判定由 `spatial.py` 拥有（它拥有 `board` 与 `cell_size`），不写在区域模块里，避免第二套几何。

### 1.6 上游的模板能力仍是 PROPOSED

`docs/internal/FVTT_COMPAT_WORKPLAN.md:232`：「测量模板和范围效果预览……`PROPOSED`，M1 后期」。前端 `useGridCombat.ts` 里没有任何 template / aoe / area 字样。

本片因此**不依赖**前端模板层：几何与结算先由服务端确定，模板预览是后续的事。

### 1.7 顺带暴露的三条错账

`faerie_fire`（20 尺立方）、`sleep`（5 尺半径）、`thunderwave`（15 尺立方）都没有 `target_count`，而 `validation_spells.py:265` 默认 1 —— **现在只影响 1 个目标**。这不是"未实现"，是已实现但规则错。

### 1.8 语料实测：形状与尺寸分布

按形状短语扫全 339 条（`srd_spell_descriptions.json`），69 条含形状短语：

| 形状 | 出现次数 | 实见尺寸 |
|---|---|---|
| Sphere | 28 | 5 / 10 / 15 / 20 / 30 / 40 / 60 / 100 尺半径 |
| Cube | 27 | 1 / 5 / 10 / 15 / 20 / 30 / 40 / 150 尺边长 |
| Emanation | 12 | 10 / 15 / 30 / 60 尺 |
| Cone | 6 | 15 / 30 / 60 尺 |
| Cylinder | 3 | 半径 5/10/20 × 高 40 |
| Line | 2 | 长 100 / 60 × **宽 5** |

关键细节（不是从规则书推的，是从语料读的）：

- **Line 有宽**：`lightning_bolt` = "100-foot-long, 5-foot-wide Line"。
- **Cylinder 有高**：`moonbeam` = "5-foot-radius, 40-foot-high Cylinder"。
- **同一个法术可能两种写法**：`darkness` 同时出现 "15-foot-radius Sphere" 与 "15-foot Emanation"（放在物件上时跟随物件）。
- **Cube 的源点在面上**，不是中心；语料里 5 尺立方出现 9 次，是最常见的一个。

### 1.9 2024 规则原文（六种形状的源点与包含规则）

来源：2024《玩家手册》术语汇编「效应区域」，经灰机 wiki 译文核对。

| 形状 | 参数 | 源点在哪 | **源点默认是否算在区域内** |
|---|---|---|---|
| Cone | 最大高度；**截面直径 = 距源点距离** | 源点出发，方向由创造者选 | 否（可例外） |
| Cube | 边长 | 立方的**任意一个面上** | 否（可例外） |
| Cylinder | 底面半径 + 高 | 顶面中心或底面中心 | **是** |
| Emanation | 扩散距离 | **没有源点**；源头是生物或物件，且**跟随源头移动**（除非瞬发或写明固定） | 否（可例外） |
| Line | 长度 + 宽度 | 源点出发，沿直线 | 否（可例外） |
| Sphere | 半径 | 球心 | **是** |

另有两条通用规则，本片必须显式处理：

1. **视线判定只认“全身掩护”**："只有提供全身掩护的障碍物能够阻挡这些直线"。所以**不能用 `wall_blocks`（任何墙段）当视线原语**——它服务移动，语义不同。
2. **源点会被障碍物推回**：若创造者在看不见的点放区域、且与那点之间有合适障碍物，源点改到障碍物靠创造者的一侧。

### 1.10 参考实现对照

| 来源 | 形状词汇 | 字段 | 可借鉴 | 不足 |
|---|---|---|---|---|
| **Foundry VTT** `MeasuredTemplate` | `circle` / `cone` / `rect` / `ray` | `t, x, y, distance, direction, angle, width` | 字段极简，`ray` 有 `width` | 无“源点是否包含”，无视线 |
| **FVTT v14 Regions** | `rectangle / circle / ellipse / cone / ring / line / emanation / polygon / token`，带 `gridBased` | 像素或格单位自选 | **`emanation` 是独立形状**（base + radius），与 2024 术语一致 | 仍在演进（v14 吸收 MeasuredTemplate） |
| **`@ttrpg/measurement`**（MIT，纯函数） | `cubeSquare / circleSquare / lineSquare / coneSquare`（+ hex） | 返回**格集合** | 明确写了“Chebyshev 得方阵、Euclidean 得圆盘；5e 球体用 Euclidean”；锥按 `half-width = distance` | 只到格集合，不含触发时点 |
| **`@ttrpg-engine/spatial`**（MIT，3D） | `sphere / cone / cuboid / cube / plane / wall` | `containsPoint`、`intersectShape`、`raycast`、`los`、`selectTargets(area, tokens, {obstacles})` | **API 形状最接近我们要的**：形状值 + 选目标 + 障碍 | 3D 且独立于我们的 board |
| **`@diegesis/canvas-plugin-templates`** | `circle / cone / ray` | `x, y, direction, distance, width`，**单位是格** | 与 FVTT 同构，`CONE_ANGLE = 60°` | 无 emanation / cube |
| **Owlbear Rodeo（枭熊）** | 核心 SDK **没有** AoE 模板；`Shape` item 只有 RECTANGLE/CIRCLE/TRIANGLE/HEXAGON | — | 只有“简单”这一个优点 | 它的 `Ranges` 扩展也只支持圆/方；**不适合当几何参考** |

结论：**词汇对齐 FVTT v14 Regions**（它同时有 emanation、line 带 width、cone 带 angle），**成员判定借 `@ttrpg/measurement` 的 Euclidean 结论**，**API 形状借 `@ttrpg-engine/spatial` 的 `select_targets(area, tokens, obstacles)`**。枭熊这条线确认不可用。

## 2. 抽象

### 2.1 四层，各回答一个问题

| 层 | 回答 | 是否有状态 | 是否要 rng |
|---|---|---|---|
| **Area**（形状） | 给定一个点，在不在里面？ | 否 | 否 |
| **Instance**（实例） | 它现在在哪、活多久、谁在维持？ | 是（`combat["zones"]`） | 否 |
| **Projection**（投影） | 这个角色因此承受什么环境事实？ | 否（派生） | 否 |
| **Settlement**（结算） | 什么时候、对谁、做什么？ | 否（产出事件） | **是** |

### 2.2 Area

六种形状，字段按「形状 + 参数 + 源点」三件事写，不按 FVTT 的 `distance/width` 混用：

```python
Area = {
  "shape": "sphere" | "cube" | "cylinder" | "cone" | "line" | "emanation",
  "size_ft": int,            # sphere 半径 / cube 边长 / cone 长度 / emanation 扩散距离
  "length_ft": int,          # 仅 line
  "width_ft": int,           # 仅 line（语料实见 5 尺）
  "radius_ft": int,          # 仅 cylinder
  "height_ft": int,          # 仅 cylinder（1D/2D 模型下不参与判定，见 §5）
  "projection": "theater_1d" | "grid_2d",
  "origin": int,             # theater_1d
  "origin_point": {"x": float, "y": float},   # grid_2d：**格交点**，不是格心
  "direction_deg": float,    # 仅 cone / line（D2：任意角，不吸附 8 方向）
  "includes_origin": bool,   # 缺省按 §1.9 表；`e.g. "除非创造者选择"`
}
```

判定签名：

```python
def contains(area, point_ft: float) -> bool          # theater_1d：区间
def covered_cells(area, board) -> set[tuple[int, int]]  # grid_2d：返回被覆盖的格
```

`covered_cells` 返回**格集合**而不是逐点布尔，理由有两个：

1. 与参考实现一致（`@ttrpg/measurement` 的四个函数都返回 cell set）；
2. 网格判定是"**覆盖 ≥ 半格即算命中**"（2024 DMG），逐格算一次覆盖比例，比逐角色反复求点更省，也更容易测。

覆盖比例算法（D1 半格；D2 任意角）：

| 形状 | 判定 |
|---|---|
| sphere / cylinder | 格与圆的交面积 ≥ 格面积一半（判别式算圆-矩形交） |
| cube | 格与轴对齐矩形的交面积 ≥ 一半（立方按规则不外旋） |
| cone | 顶点在格交点、**按 `direction_deg` 旋转**、半角 45°（截面直径 = 距离）的三角形；格与三角形交面积 ≥ 一半 |
| line | 源点出发、宽 `width_ft`、**按 `direction_deg` 旋转**的矩形带；格与带交面积 ≥ 一半 |
| emanation | 同 sphere，中心改为"源头所在格的锚点"，且**随源头移动** |

旋转求交是本片唯一有实质数学难度的部分：cone 用三角形-矩形裁剪，line 用四边形-矩形裁剪。两者合成一个函数（旋转多边形 ∩ 格），单独一组用例。

> 口径已由 D1 定死：按半格覆盖判。**不保留“格心在形状内”的近似分支**——两套口径同时存在，测试就只能测到近似那套，而规则正确的那套永远没人跑。

网格原点：**格交点**（2024 DMG）。`spatial.py` 现有 `_anchor` 给的是格心，两者差 0.5 格，换算要显式写在一处，不要在调用点各加各的。

生物占多格时，判定按 **任一占据格 ∈ covered_cells**；theater 下没有对应概念，按点处理并写明。


### 2.3 Instance（区域实例）

在现有 `combat["zones"][zone_id]` 上加字段，**不改旧值**（与 ADR-0016 §3 的加法方案一致）：

| 新字段 | 取值 | 说明 |
|---|---|---|
| `projection` | `theater_1d` / `grid_2d` | 缺省 `theater_1d`，旧存档照旧 |
| `origin_cell` | `{x,y}` | 仅 `grid_2d` |
| `anchor` | `fixed` / `follows_caster` / `self_driven` / `move_action` | 移动策略，见 §2.5 |
| `settlements` | 数组，见 §2.4 | 空数组 = 只有投影，不结算（现有 `fog_cloud`/`darkness` 就是这种） |

### 2.4 Settlement（结算声明）

```json
{"at": "on_create" | "enter" | "holder_turn_start" | "holder_turn_end"
        | "caster_turn_start",
 "subject": "all" | "others" | "seen_by_caster" | "designated",
 "optional": true,
 "effect": {"save": "dex", "damage": "2d6", "damage_type": "fire",
            "half_on_success": true, "condition": "prone", "duration": "..."},
 "first_time_on_turn": true}
```

- **`subject` 不是几何**。`phantasmal_force` 的"只有目标看得见"是 `designated` + 感知，不写进 Area。一旦写进去，几何就不再是纯函数。
- `others` 对应 `spirit_guardians` 的 "any other creature"。
- `seen_by_caster` 必须走既有 `effective_obscurement`，不许在区域层自己算"能不能看见"，否则会冒出第二套可见性。
- `first_time_on_turn` 的去重键：`(zone_id, actor_id, combat["round"])`。回合号已存在（`engine.py:156`）。
- 结算在 **resolution**（有 rng），`reducer` 只落状态。与 S0-SP5 的 `tick` 同骨架；区别是 SP5 的 tick 挂在条件上，这里挂在区域上。

### 2.5 anchor 与移动

| 取值 | 语义 | 代表 |
|---|---|---|
| `fixed` | 原点不动 | `grease`、`stinking_cloud` |
| `follows_caster` | 每次投影时原点取施法者位置 | `spirit_guardians` |
| `self_driven` | 施法者回合开始时按固定规则位移（如远离 10 尺） | `cloudkill` |
| `move_action` | 由意图移动，走 `zone.moved` | `flaming_sphere`、`moonbeam` |

移动**只改原点、不刷新时长**（`zone.moved` 现有语义，保持）。

### 2.6 墙与视线（本片只做“记录”，不做墙类法术）

- **视线原语不是 `wall_blocks`。** 2024 规则：「只有提供**全身掩护**的障碍物能够阻挡」源点与目标之间的直线。`spatial.wall_blocks` 是移动原语（任何墙段都挡），用它做视线会把“半身掩体”误判成“看不见”。
  本片的口径：`settlement.requires_line_of_effect` 走**掩护等级**（`environment._cover_record` 的“全身掩护”结果），不直接问墙段；`spatial` 若要提供视线，应另立 `total_cover_blocks()`，不是复用 `wall_blocks`。
- `theater_1d`：没有墙，也没有掩护几何。声明了 `requires_line_of_effect` 的区域在该模式下**显式忽略**，代码注释与文档都写明——不假装支持，也不静默当作通过。
- **墙类法术（`wall_of_fire` / `wall_of_stone` / `prismatic_wall` / `forcecage`）本片不做**，按决定单拎一片。因此 `line` 形状只服务 `lightning_bolt` 这类“粗线”，**不引入 `side`（选一面）与分层**——那是墙的语义，混进来会让 `line` 变成两种东西。
- **源点被障碍推回**（§1.9 第 2 条）：本片只记录，不实现。它属于“目标放置”规则，与几何判定分开。

## 3. 与上游的分工

- 距离、棋盘、墙、占据格、移动预算 **全部归 `spatial.py`**。区域层只调用，不复制。
- 需要新增的只有**面积覆盖判定**（形状 → 格集合），加在 `spatial.py` 里，与 `chebyshev` 并列，各自有测试。形状词汇对齐 FVTT v14 Regions（`sphere / cube / cylinder / cone / line / emanation`），但字段按 §2.2 拆分，不照搬 `distance/width` 的混用。
- ADR-0016 §4：规则集不 import 场景模块。`spatial.py` 在 ruleset 内，`board` 作为显式输入随 combat 快照进入，合规。

## 4. 迁移路径（四步，每步独立可合并）

### 步 1：把区域判定改成按模式分派（纯修缺陷）——**已完成，已被 S0-GEO2 取代**

- `zone_covers` → `Area.contains / contains_cell`，`projection` 缺省 `theater_1d`。
- `zone_members` 签名从"传 1D 位置字典"改为"传 combat + 模式"，改掉 4 个消费者。
- **本步只实现轴对齐形状**：`sphere` / `cube` / `cylinder` / `emanation`（圆-矩形、矩形-矩形求交）。`cone` / `line` 的 `covered_cells` 显式抛 `NotImplemented`（fail closed），留到步 3 与旋转求交一起做——现在没有一条已实现的区域法术用锥或线，先造它只会得到没人跑的分支。
- 验收：
  1. `grid` 下 `fog_cloud` 遮蔽按二维位置判定（新增用例：格上两角色，一内一外）；
  2. `theater` 下所有既有行为逐字不变（现有 40 + 16 + 37 条有关测试全绿）；
  3. 视图 `view.py` 的庇护区域在两种模式各一条用例；
  4. `cone` / `line` 在 grid 下请求覆盖时抛错，而不是返回空集合（空集合会被误读成“没人受影响”）。

### 步 2：结算层 + 两条固定区域——**已完成**（见 §8.7）

- `settlements` 声明、`trigger`/`subject`/`first_time_on_turn`；`grease`（enter/end → prone）、`stinking_cloud`（start → poisoned）。
- 验收：两模式下各一条端到端；同一回合多次进入只结算一次；`optional`/`others` 各一条。

### 步 3：瞬发 AoE + 修三条错账——**大部分完成**（见 §8.22）

- `on_create` 一次性结算，不落盘实例；`fireball`（sphere）✅、`shatter`（sphere，构造物劣势暂不做）❌ ——
  `shatter` 既不在法表也不在效果表，本条实际只落地了 `fireball`（另有三条由下面的"三条错账"补上）。
- 修 `faerie_fire` / `sleep` / `thunderwave`：改为按区域取全体目标，`target_count` 不再参与这三个。
- 验收：命中集合与豁免逐目标独立；theater 下按区间取。
  - ~~墙后目标不结算（grid）~~：**已由 S0-GEO2 §6 取代**——障碍与掩体归 GAP-1，该片明确不碰，本片不再追。`wall_blocks` 只服务于移动/位移/传送。
  - 本条原还点名 `shatter`，但它**不在法表、也不在效果表**里（见 §8.22）；要做得先补法术条目，不属于"转换"。

### 步 4：可移动区域——**未做**（见 §8.22）

- `anchor: move_action` / `self_driven`，接 `zone.moved`；`flaming_sphere` 收尾。
- 验收：移动消耗附赠动作、移动后不刷新时长、回合内移动只结算一次。

## 5. 不做

- `zone` 位置模式（ADR 声明了，代码没有；本片 fail closed）。
- 前端测量模板与预览（上游 workplan 里仍是 PROPOSED）。
- 幻象物件的**交互**（`phantasmal_force` 的桥、坠落）；只做伤害与 Study 终结。
- 高度（40 尺圆柱在 1D/2D 模型里没有意义，显式丢弃；`height_ft` 只存不判）。
- 把 `silence` 的"声音不能穿过"做成区域结算：区域只携带布尔事实，传播规则归消费者。
- 光环迁移（`_projected_auras` 收敛到区域实例）：收益最小、要动 37 条灵光测试，另开一片。
- **墙类法术与"选一面"**（`wall_of_fire` 等）：按决定单拎一片。`line` 只做 `lightning_bolt` 那种粗线，不带 `side`。
- **源点被障碍推回**：只记录规则，不实现。
- **椭圆 / 环 / 多边形 / token 形状**：FVTT v14 有，但语料里一条都没有，不提前造。

## 6. 回归基线

| 测试 | 条数 | 与本片的关系 |
|---|---|---|
| `test_dnd2024_obscurement_levels.py` | 40 | 步 1 必须逐字不变（theater） |
| `test_dnd2024_land_active.py` | 16 | `zone_members` 签名变更 |
| `test_dnd2024_paladin_auras.py` | 37 | 光环走 `_distance`，不应受影响 |
| `test_dnd2024_grid_combat.py` / `_sync.py` | — | 步 1 的二维用例加在这里 |
| `test_dnd2024_metamagic.py` / `spell_grants.py` | — | 提到 zone 的既有用例 |

## 7. 风险

1. **度量分叉**：面积覆盖必须只有一处实现，否则火球的"半径"和遮蔽的"半径"会给出不同答案。
2. **签名变更面**：`zone_members` 有 4 个消费者，其中 `view.py` 是给前端的投影；改错会让前端拿到错误的"是否在区域内"。
3. **去重键**：`first_time_on_turn` 依赖 `combat["round"]` 的推进时机，回合中途加入的实例要能正确算第一次。
4. **fail closed**：`zone` 模式与缺 `board` 的 grid 快照都必须拒绝，不猜。
5. **旋转求交的边界**（D2 的代价）：面积恰好 50% 的格按"≥"计入；`direction_deg` 为 90° 的整数倍时旋转三角形退化、不应产生与轴对齐不同的结果——这两条都要有用例，否则"任意角"会悄悄变成"近似 8 方向"。
6. **格交点与格心的换算**：`spatial._anchor` 返回格心，区域原点要求格交点，差 0.5 格。换算必须只在一处，否则不同形状会各自偏半格。

## 8. 执行记录

### 8.1 步 1（2026-11-30，已实现，未推送）

| 项 | 结果 |
|---|---|
| 二维覆盖 | `spatial.area_covered_cells` / `area_contains_position`，解析求交，半格口径 |
| 投影分派 | `zone_contains(combat, zone, actor)` / `zone_members(combat, zone, predicate)`；`zone_covers` 退役 |
| 四个消费者 | 遮蔽、半掩护、角色视图的庇护、Land's Aid 全部改完 |
| 区域创建 | grid 下 `zone.created` 带 `projection: grid_2d` 与 `origin_point`；reducer 落键（缺省不写） |
| 形状 | 球/柱/光环 = 圆盘；立方 = 居中方形；锥与线抛 `AREA_SHAPE_UNSUPPORTED` |

**实测格数**（20 尺、5 尺格、源点在格交点）：Chebyshev 81、格心欧氏 49、**半格 52**；5 尺球恰好 4 格；20 尺立方 16 格。

### 8.2 途中抓到的两个错误

1. **象限积分漏了符号**：`q(x, y)` 若把负坐标裁成 0，四个象限里只有 +x/+y 会被算进去，20 尺球只剩 13 格（应是 52）。修法是取正象限面积的奇延拓（`q(-x, y) = -q(x, y)`），这样四角相减才对任意矩形成立。
2. **`spatial` 与 `obscurement` 的导入方向**：`obscurement` 原本不依赖 `spatial`。新增依赖后架构守卫仍通过，但这是新的耦合边，记录在此。

### 8.3 已知限制（步 1 交付时存在）

- **区域原点取“锚点所在格”**：`zone.created` 在 grid 下用锚点（第一个目标或施法者）的格心，而不是任意点。任意点放置要 targeting 意图，尚未存在；拿不到格就不写 `origin_point`，成员判定随后抛 `MISSING_AREA_ORIGIN`，不退回 1D。
- **Land's Aid 仍按 theater 语义**（不给 `projection` 时走 1D）：它在 grid 下同样没有放置坐标，改变行为需要先有 targeting。
- **立方不看面朝向**：居中处理，与 theater 的 `± size/2` 一致。
- **高度不参与**（D3）。

### 8.4 步 2（2026-11-30，已实现，本地未推送）

| 项 | 结果 |
|---|---|
| 结算声明 | `spell_effects` 新增 `mode: "area"`，带 `shape` / `size_ft` / `settlements` |
| 结算执行 | `combat/area_settlement.py`，在 resolution 的回合边界求值 |
| 记账 | `dnd2024.zone.settled` → `zone["settled"][actor] = round`，去重键是 (zone, actor, round) |
| 首批法术 | `stinking_cloud`（`holder_turn_start`，CON 豁免，失败则 `poisoned` 到 `target_turn_end`） |
| 两种模式 | theater 与 grid 各一条端到端用例 |

**与计划的偏差**：§4 步 2 原写 `grease` + `stinking_cloud`。实际只做了 `stinking_cloud`——`grease` 的两条触发都含 `enter`（"进入区域或在其内结束回合"），而 `enter` 还没有调用点。按"不实现就不接受声明"的原则，`enter` 在装载期被拒绝，`grease` 顺延到步 2b。

**只开两个触发**：`holder_turn_start` / `holder_turn_end`。`enter` / `caster_turn_start` / `on_create` 在装载期抛错，不是被静默忽略。

### 8.5 步 2 途中修掉的三个问题

1. **开场第一个 turn-start 的 `combat` 是 `None`**：`_turn_start_events(instance, None, first, rng)` 在战斗状态建立前就跑了，结算扫描直接解引用崩。改为提前返回（那时场上不可能有区域）。
2. **`zone.settled` 没注册**：reducer 缺少该事件分支，apply_batch 抛 `unsupported event type`。补了分支并落盘记账——丢事件会让同一回合重复结算。
3. **区域需要一个锚点目标**：校验层要求 1 个目标（`target_count` 缺省 1，`fog_cloud` 也是这么做的）。所以区域暂时以"某个生物所在格"为锚点，与 §8.3 的已知限制同源。

### 8.6 仍未做（步 2 之后）

- `enter` 触发与 `grease`（步 2b）：需要移动结算处的"进入前/后成员差集"。
- `caster_turn_start` / `on_create`。
- 结算里的**伤害**（当前只支持豁免 + 条件）；`cloudkill`/`spirit_guardians` 需要它。

### 8.7 步 2b（2026-11-30，已实现，本地未推送）

| 项 | 结果 |
|---|---|
| `enter` 触发 | 移动结算处比较"移动前/移动后"的成员关系，只结算新进入的区域 |
| 首批法术 | `grease`（10 尺立方，DEX 豁免，失败则 `prone` / `until_stand`） |
| 结算声明 | 两条：`enter` 与 `holder_turn_end` |
| 两种模式 | theater 用 `distance`，grid 用 `target_cell` + 占据格 |

**进入检测落在 `area_settlement.entered_zone_events`**，不在 resolution 里。原因不是审美：放在移动分支里会把 `resolution.py` 顶过体积棘轮（1893 行 vs 基线 1773，超出 100 行缓冲）。按本仓规矩是抽走而不是抬基线，而且"这次移动跨过了哪些区域"本来就属于结算层。

**一个真实缺陷**：第一版对进入者复用了区域的成员表，于是**已经站在油腻里**的生物会因为别人走进来而被再掷一次豁免。进入是移动者一个人的状态变化，现在只结算移动者本人。

**去重口径**：`enter` 与 `holder_turn_end` 共用 `(zone, actor, round)` 记账。对 `grease` 这条意味着"同一回合内走进来又结束回合"只掷一次；相邻法术的原文是 "first time on a turn"，口径一致。这是简化，记录在此。

### 8.8 步 3 进度（2026-11-30，未完成）

已完成：

| 项 | 状态 |
|---|---|
| 锥 / 线几何（53°、任意角、Sutherland–Hodgman） | ✅ 13 条几何用例 |
| `cube` 贴面模式（`origin_mode: face` + `direction_deg`） | ✅ 语义用例：贴面立方不覆盖源点身后 |
| 校验层：区域法术不再要求 1..N 个生物目标 | ✅ |
| 瞬时区域结算入口 `settle_area_on_create` | ✅（尚未接线） |

未完成，原因与做法：

1. **接线 `spell_resolution` 的区域分支**：把 `_area_from_intent`（从 `area_origin` / `direction_deg` 造 zone-like dict）与瞬时/持续分流放进 `area_settlement`，`spell_resolution` 只留一行调用。直接写进 `spell_resolution.py` 会把它从 1489 推到 1500 以上，触发体积棘轮——必须抽，不能抬。
2. **伤害结算**：`_settle_one` 目前只支持"豁免 + 条件"。`thunderwave` 需要 2d8 半伤 + 推 10 尺，`fireball` 同理。这是 `settlements.effect` 的第二种载荷。
3. **`subject: chosen`**：`sleep` 的 "of your choice" 复用 `target_ids` 作为被选中者（与区域成员求交），需要在 `_subjects` 里加一支。
4. **三条法术的数据**：`faerie_fire`（立方 20、全体）、`sleep`（球 5、chosen）、`thunderwave`（贴面立方 15、伤害 + 推）。

**教训记录**：这一片我先写了接线再发现棘轮，只能回滚到可编译状态。顺序应当是"先决定落点，再决定放在哪一层"——与 §8.2 的象限积分同类：都是先动手后验证。

### 8.9 步 3 收尾时的事实盘点（2026-11-30，全部逐行核对代码，不引用记忆）

步 3 的三个子步做完、`thunderwave`/`sleep` 回退之后，现状与原先的说法有多处不符。下面每条都标了依据，凡没有依据的一律不写。

#### A. 结算伤害是一条独立的、未经裁决的伤害通道

旧说法是"结算少了强化链"。核对后这是**一条通道缺了整条裁决链**，不是少一个环节。

| # | 事实 | 依据 |
|---|---|---|
| A1 | **成功豁免的目标吃不到半伤**。`_settle_one` 在 `check["success"]` 时直接 `return events`，`_damage_events` 里的 `if check.get("success"): amount //= 2` 是**死代码**。`fireball` 的 `half_on_success: true` 因此完全无效——成功豁免 = 零伤害，而不是半伤。 | `area_settlement.py:147-150`、`:338-339` |
| A2 | **结算伤害不走 `_resist_damage`**。全仓 15 处伤害发射点里，`hit_resolution`（4）、`spell_resolution`（3）、`divine_actions`（2）、`attack_riders`、`reaction_spells`、`resolution`（2）都调了，`area_settlement` 没调。所以抗性 / 免疫 / 易伤 / statblock 三档 / Fiendish Resilience / Nature's Ward 全部不生效，事件也不带 `resisted` / `resistance`。 | `grep -c "_resist_damage(" src/rulesets/dnd2024/combat/*.py` = 15；`area_settlement.py:319-347` |
| A3 | **结算伤害自建骰子求值**：只认 `\d+d\d+`，不认 `spell_formula_node`（升环、施法属性加成），不调 `_damage_roll`（Empowered 重掷）、`_maybe_overchannel`（Overchannel 取满）、`_relentless_rage_marker`。模块 docstring 说"不在 reducer 里掷骰，避免第二个骰子求值器"——但它在**自己这里**造了第二个。 | `area_settlement.py:316-347` |
| A4 | **Empowered Spell 在区域法术上会扣点、报"已应用"、然后什么都不做**。`_metamagic_events` 在 `spell_resolution.py:715`，area 分支在 `:771`——扣点与 `metamagic.applied` 都发生在分流之前，而重掷在 `_damage_roll` 里，area 路径根本不进。Transmuted Spell 是唯一真生效的（它改写 `effect["damage_type"]`，`_damage_events` 恰好读同一字段）。 | `spell_resolution.py:677-691`、`:715`、`:771-777` |
| A5 | **Overchannel 在区域法术上是硬拒绝**，不是静默失效：校验层要求 `effect["mode"] in {spell_attack, saving_throw, automatic_damage}` 且顶层有 `damage`，area 模式两条都不满足。这解释了步 3 的 11 条红灯里的 `INVALID_INTENT: this spell does not deal damage`。 | `validation_spells.py:366-369` |

A1 / A2 是**真缺陷**（规则算错），A3 / A4 是**通道重复**，A5 是**已知的拒绝**（fail closed，可以接受但必须记）。

#### B. 表达力缺口，且与本次改动无关

| # | 事实 | 依据 |
|---|---|---|
| B1 | **"第二次豁免失败 → 昏迷"两种模式都表达不了**。`sleep` 现在 `save_repeat: wis` + `condition: incapacitated`；`_save_repeat_events` 只在**成功**时发 `condition.removed`，**失败什么都不做**。所以"成功即醒"有，"再来一次失败就昏迷"从来没有过。旧模式同样做不到——之前的说法（"旧模式能表达"）是错的。 | `saving_throws.py:554`、`:592-597` |
| B2 | `sleep` 的 RAW 是"第二次失败 → Unconscious"，引擎没有 `unconscious` 这个可结算条件，也没有"失败累计"的计数器。要做得先有这两样之一。 | SRD `sleep`；`conditions` 注册表 |

#### C. 结算丢字段（本次改动造成）

| # | 事实 | 依据 |
|---|---|---|
| C1 | 结算发的 `condition.applied` 不带 `save_repeat` 快照，而施法路径**会带**（写入 `{"ability", "dc"}`，`saving_throws.py:398/412` 读的就是这个键）。后果是**不可表达**而不是静默丢失：`AREA_EFFECT_KEYS` 白名单里没有 `save_repeat`，所以带它的结算声明在装载期就被拒。两条都得补——白名单与发射点。补完之后仍然没有消费方（目录里没有区域法术用它），是 `sleep` 的前置件。 | `area_settlement.py:153-158` vs `spell_resolution.py:1381-1385`；`catalog.py:363-366` |

#### D. 已实现但零消费方

| # | 事实 | 依据 |
|---|---|---|
| D1 | **锥 / 线几何没有任何法术消费**。目录里 4 个 area 法术全是 `sphere` 或 `cube`（`fireball`/`stinking_cloud` 球，`grease`/`faerie_fire` 立方）。`cone`/`line` 只有 13 条几何用例。 | 目录普查：51 个 `spell_effects`，4 个 `mode: area` |
| D2 | **`subject: "chosen"` 没有任何法术消费**。4 个法术全是 `subject: "all"`。该分支只被测试覆盖。 | 同上 |
| D3 | **`on_create` 结算路径零用例**。`settle_area_on_create` 只由 `cast_area_events` 调用；`on_create` 法术只有 `fireball` 与 `faerie_fire`，两者都没有区域结算用例（`faerie_fire` 在测试里出现，但全是 `condition_effects.faerie_fire` 那条攻击加成，不是这个法术）。 | `grep -rn "settle_area_on_create\|cast_area_events" src/ tests/` |
| D4 | **`test_an_instantaneous_area_settles_once_and_leaves_no_zone` 名不副实**。它用 `sleep` 证明"瞬时区域不落盘"，但 `sleep` 已回退成 `saving_throw`，这条用例现在走旧路径也能过。名字与 docstring 声称的语义已无对应用例。 | `tests/rulesets/test_dnd2024_geo_settlement.py:367-378`；`sleep` 目录定义 `mode: saving_throw` |
| D5 | **旋转几何在"存"和"读"两头都断了**。`apply_area_fields` 把 `length_ft` / `width_ft` / `origin_mode` / `direction_deg` 写进 `zone.created`，但 reducer 的落盘白名单里没有这四个（存的时候丢了）；`obscurement.zone_contains` 取成员时只重建 `{shape, size_ft, origin_point}` 三个键（读的时候也丢了）。两处都修好之前，任何锥/线/贴面立方的区域一入库就换形状——现状是抛 `MISSING_AREA_DIRECTION`，属于 fail closed，但只要默认朝向被补上就会变成静默算错。 | `reducer.py:1027-1065`、`obscurement.py:148-153`、`area_settlement.py:302-313` |

D4 是最危险的一条：它不是"少了个测试"，是**一个看起来在守护 area 语义的测试，实际守护的是旧语义**。绿色因此是假的。

#### E. 交付状态

| # | 事实 |
|---|---|
| E1 | 13 个本地提交未推送；`origin/main` 已含 #951（MERGED 2026-11-30T16:00:57Z），分支需先 fetch + rebase。 |
| E2 | `spell_resolution.py` = 1498 行 / 棘轮 1500。任何往它加行的改动都必须先抽。 |
| E3 | `thunderwave` / `sleep` 回退为单目标。这是**回退不是回归**：它们从未在多目标语义下正确工作过。 |

#### 处理顺序（按"能独立验证"排）

1. **A1 + A2**：结算伤害补半伤与裁决。都在 `area_settlement.py` 内，不碰 `spell_resolution`，可独立验证（火球对火抗目标、成功豁免半伤两条用例）。
2. **C1**：结算 `condition.applied` 带 `save_repeat`；给 `AREA_EFFECT_KEYS` 加 `save_repeat` 并在调度处传入 `dc`。
3. **A3 + A4**：让结算伤害复用施法路径的骰子与强化。**前置是 E2**——要么先把 formula 求值抽成 `area_settlement` 能调的公共函数，要么把 `_damage_roll` 一族搬到独立模块。A4 至少要变成"明确拒绝"，不能继续"扣点却无效"。
4. **D4**：把那条用例改成真的用 `fireball`（`on_create` + 伤害 + 不落盘），名字才配得上。
5. **B1/B2**：`sleep` 的二次失败 → Unconscious 需要先有可结算的 `unconscious` 与失败计数器，属独立切片，不混进转换。
6. **E1**：以上落地后再 rebase 推送。

### 8.10 按 §8.9 清单落地的第一批（2026-12-01）

只做 §8.9 里"能独立验证"的前三条中**不涉及骰式抽离**的部分。

| 项 | 改动 | 用例 |
|---|---|---|
| A1 半伤 | `_settle_one` 不再在 `check["success"]` 时整段 return；豁免只否定条件与推动，伤害照走，`half_on_success` 在 `_damage_events` 里生效 | `test_a_successful_save_takes_half_the_fireball`（成功豁免 8d6 → 24，不是 0） |
| A2 裁决 | `_damage_events` 改为调 `engine._resist_damage`，并补 `resisted` / `resistance` / `relentless` 三个字段；Evasion 接管"成功 0 / 失败半伤"两条分支，与施法路径同序（掷骰 → 豁免修正 → 抗性） | `test_resistance_halves_settlement_damage` |
| A4 超魔 | `_validate_metamagic` 增加区域分支：`empowered_spell` / `heightened_spell` / `careful_spell` 直接拒绝（与既有 `triggered_damage` 同一条理由）；Transmuted 仍允许，因为它改写的是结算会读的那个字段 | `test_an_area_spell_refuses_the_options_settlement_cannot_honour` |
| C1 重复豁免 | `condition.applied` 补 `save_repeat = {ability, dc}`；`AREA_EFFECT_KEYS` 加入 `save_repeat` 并在装载期校验能力名 | `test_a_settlement_condition_carries_its_repeat_save_snapshot` |
| D4 假绿用例 | `test_an_instantaneous_area_settles_once_and_leaves_no_zone` 改用 `fireball`（唯一的"瞬时 + 伤害"结算），名字与语义重新对应 | 同上文件 |
| D5 旋转几何断链 | 新 `spatial.AREA_GEOMETRY_KEYS` + `spatial.area_geometry(zone)` 作为"区域有哪些形状字段"的唯一答案；reducer 落盘这四个字段，`obscurement.zone_contains` 用它重建面积映射 | `test_a_rotated_zone_keeps_its_geometry_once_it_is_stored`（入库后锥仍有方向、线仍有长宽，且能算出成员） |
| C1 收尾 | 目录里还没有区域法术用 `save_repeat`，它是 `sleep` 的前置件；不装作已有消费方 | —— |

**仍未做**：A3（结算伤害的骰式与强化链，需要先把 `spell_formula_node` / `_damage_roll` 抽成结算能调的公共入口，否则 `spell_resolution` 会顶破棘轮）、B1/B2（`sleep` 的二次失败 → Unconscious，缺可结算的 `unconscious` 与失败累计）、E1（rebase 推送）。

### 8.11 rebase 到当前 main（2026-12-01）

17 个提交重放到 `origin/main`，只撞 2 处冲突，都是同一件事：**`reducer.py` 被 #978 拆成了
`reducer_common/conditions/economy/health/resources/spatial/turn`**。本片对 `reducer.py` 的两次
改动（步 2 的 `settlements` / `save_dc` 落盘与 `dnd2024.zone.settled` 记账、步 3 的旋转几何四字段）
现在都在 `reducer_spatial.py` 里，作为 `_reduce_zone_created` 的一部分与 `_reduce_zone_settled`。

机械性核对（不是"看起来对"）：

| 检查 | 结果 |
|---|---|
| 逐提交对比改动的文件集合（旧 tip vs 新 tip） | 17 条全部一致，只有 2 条把 `reducer.py` 换成 `reducer_spatial.py` |
| 本片新增/独有文件的字节对比（`area_settlement` / `obscurement` / `spatial` / `validation_spells` / 两个 geo 用例） | 与 rebase 前**完全相同** |
| 目录 JSON 里四条区域法术 | `fireball` / `grease` / `stinking_cloud` / `faerie_fire` 全部保留，键值未变 |
| ruff / mypy | 干净（153 个文件） |
| `tests/architecture` | 174 passed |
| geo + metamagic | 58 passed |

**但 rebase 暴露了一个不是合并错误的真问题**：main 在分支在飞期间落了 S0-EFFECT1 的效果项词汇
（`effect_items.normalize_spell_effect` + 闭集 `SPELL_EFFECT_KEYS` + `validate_effect_item`），
并加了守卫「装运的每条 `spell_effects` 只能用已登记的键」。本片的区域声明用的是另一套词：

- `shape` / `size_ft` / `settlements` 三个键**不在** `SPELL_EFFECT_KEYS` 里；
- `settlements[].effect` 的字段名也与效果项不同：`duration` vs `condition_duration`、`push_ft` vs `push`。

于是 `tests/rulesets/test_dnd2024_effect_items.py` 有 4 条红：`only_use_declared_keys`（报
`unplaced: ['settlements','shape','size_ft']`）、`accounts_for_every_key`（`normalize_spell_effect`
抛 `unknown field(s): settlements`）、`produced_spell_item_is_a_legal_v2_item`、`no_spell_ends_up_without_an_effect`。

这不是"两套词并存但互不影响"——守卫是对的，本片的数据确实在一个 main 不认识的词里。两条解法：

| 方案 | 做法 | 代价 |
|---|---|---|
| **B. 登记** | 把三个键登记进词汇（区域作为 `zone` 项的扩展，或新开 `area` casting 分区），守卫按"已登记"通过；结算仍读原始声明 | 小；但 `duration`/`push_ft` 的改名不还，A3 之后仍要再改一次 |
| **C. 就是 A3** | `settlements[].effect` 走同一套载荷 → 效果项，结算改读效果项并经 `damage_node_for` + `_damage_roll` | 大；直接拿到升环 / 强化链 / 超魔，且消掉第二套词；碰 `spell_resolution`（棘轮 1583/1608） |

B 是 C 的严格子集，做 B 不做废功。选哪个是"要不要现在付 A3 的账"的范围决定，交维护者定。
在定之前**没有**去改 main 刚加的守卫用例来放自己一马——那是把 fail-closed 换成 fail-open。

### 8.12 选 B：把区域登记进 v2 词汇（2026-12-01，维护者定）

B 的实质是"承认区域是一类载荷，但不在这一片里改写结算的读法"。落地成五项：

| 改动 | 位置 |
|---|---|
| `shape` / `size_ft` / `settlements` 进 `SPELL_PAYLOAD_FIELDS`（因此进 `SPELL_EFFECT_KEYS`） | `effect_items.py` |
| `AREA_ORDER = (*spatial.AREA_GEOMETRY_KEYS, "settlements")`，`PAYLOAD_FIELDS["area"] = AREA_FIELDS` | 同上 |
| `normalize_spell_effect` 在 `mode == "area"` 时产出一个 `{"area": {...}}` 项（`_stamp` 照旧附 `lifetime`/`upkeep`），`settlements` 原样保留 | 同上 |
| `_check_payload("area")` 只查"有 shape、`settlements` 非空列表"；触发词 / 豁免属性 / 效果白名单仍只由 `catalog._validate_area_effect` 在装载期校验 | 同上 |
| `_validate_area_effect` 新增顶格未知键拒绝，用的是**同一份** `SPELL_EFFECT_KEYS` | `catalog.py` |

最后一项是登记之后才看出来的不对称：**区域法术在施放路径上不经过 `normalize_spell_effect`**
（`spell_resolution` 的 area 分支在归一之前就 `return`），而"未登记的键一律拒绝"这条纪律
原本只由归一执行。不补的话，一个拼错的顶格键（`settlementz`）装载期通过、结算时被无视——
正是 #905 的形态。归一那条纪律对其它模式仍是施放期才执行（不在本片范围内扩大成全量装载期
校验：那会改变所有法术的装载行为，属于另一个决定）。

**与 §8.11 的两处偏差，都是核对后改的**：

1. **不是新开 `area` casting 分区**。`shape` / `size_ft` / `settlements` 不是"什么时候能用、对谁"
   （`procedure` / `targeting`），而是"造成什么"。放 casting 还有第二个后果：
   `test_no_spell_ends_up_without_an_effect` 会继续红——区域法术的 `items` 依旧是空列表。
2. **没有把区域塞进 `zone` 载荷**。`ZONE_FIELDS` 的校验要求 `obscurement` 或 `radius_ft`，
   区域法术两者都没有；凑进去就得放宽那条校验，而 `zone` 的既有消费者（遮蔽判定）从此
   要自己分辨"这是雾还是火球"。两个意思一个载荷 = 下一次读错的地方。

**键序**：`AREA_ORDER` 是有序元组，`AREA_FIELDS` 由它派生。用 `frozenset` 直接构造字典会让
载荷键序随 `PYTHONHASHSEED` 变，而这个仓库把键序当契约（`test_dnd2024_effect_event_key_order.py`
就是为此存在的）。

**B 买到什么**：装运数据不再违规（4 条红转绿）；每条区域法术在 v2 里有一个可校验的效应形状；
几何子键拼错（`size_ftt`）在装载期即失败，而不是被读的一方忽略。
**B 没买到什么**：`settlements[].effect` 仍是自己的一套词（`duration` / `push_ft`），结算仍读目录
原文，所以**升环、强化链、超魔一件都没接上**（A3 还在）。`area` 载荷目前没有任何运行时消费者
——这是 B 的定义，不是遗漏；`spell_resolution` 的 area 分支在归一之前就 return 了，登记不改变
任何一条运行时路径。

新增用例（`tests/rulesets/test_dnd2024_effect_items.py`）：

- `test_an_area_spell_normalises_into_one_area_item`：`fireball` 的载荷逐字相等——证明归一没有
  改写 `settlements`；
- `test_an_area_spells_settlement_condition_is_not_a_condition_item`：`grease` 的 `prone` 留在
  结算里，没有被提成顶格的 `condition` 项（提上去会让区域里的目标在进入前先被打上倒地）；
- `test_an_area_item_rejects_geometry_it_does_not_know`：拼错的几何键 / 缺 shape / 空 settlements 三拒。

`tests/rulesets/test_dnd2024_geo_settlement.py` 另加 `test_an_area_key_the_vocabulary_does_not_know_is_refused`：
在 `_validate_area_effect` 上直接喂一条带 `settlementz` 的声明，断言装载期就拒。

`test_the_v2_field_set_is_the_two_layers_and_nothing_else` 里加了 `area`——那条守卫的用意就是
逼人在这里显式声明新载荷，改它属于按规矩办事，不是放水。

**顺带核对到的文档陈化（不是本片造成，未改）**：`S0SP_EFFECT_ALIGNMENT_CONTRACT_2026-11-28.md:178-179`
写 `SPELL_CASTING_FIELDS` 20 个键、`SPELL_EFFECT_KEYS` 41 个键；登记前实测是 casting 10、总计 42，
登记后总计 45。两份内部设计文档记的是各自切片的当时状态，本片不在其中改数字；代码与测试注释里
的"N 个键"已删掉（数字必然陈化，守卫比的是集合）。

验证：`tests/rulesets/test_dnd2024_effect_items.py` 46 passed；ruff 干净；mypy 153 文件干净。

### 8.13 C1：结算的效果项改用 v2 词汇（2026-12-01，`88d0a543`）

`settlements[].effect` 原本是自成一套的词：`{save, condition, damage, damage_type,
half_on_success, push_ft, save_repeat}` 挤在一个扁平 dict 里，只有 `area_settlement`
读它，只有 `catalog.AREA_EFFECT_KEYS` 校验它。这是"一个效应落在谁身上"的第二种拼法，
而代价在每一个后续特性上兑现：升环骰、强化、超魔、`condition.applied` 的渲染都挂在
效果项上，区域要为每一项再写一条分支。

落地成四项：

| 改动 | 位置 |
|---|---|
| 结算声明 `effect_items`（列表），每项交给 `validate_effect_item` | `catalog._validate_area_effect` |
| 只允许能真渲染的三个载荷：`damage` / `condition` / `push`，其余装载期拒绝 | 同上（`AREA_SETTLEMENT_PAYLOADS`） |
| 删掉 `AREA_EFFECT_KEYS` 与扁平 dict 的读法；`rule_effects` 要求列表 | `catalog.py` / `area_settlement.py` |
| 四条区域法术改写成 `effect_items` | `srd_combat_core.json` |

两个形状上的决定：

1. **豁免留在结算层，不下放到 item 的 `gate`**。一次结算只有一次掷骰，它回答的是
   "这几件事一起过没过"，不是"这件事过没过"——`thunderwave` 的 8d8 与 10 尺推动共用它。
2. **扁平 dict 用自己的报错拒绝，且排在校验 `save` 之前**。旧形状里只有 `condition` /
   `damage` / `push_ft` 被真读过，其余字段是"声明了但没人读"；按一半字段静默结算是
   v2 校验存在的理由要挡的那件事。报错先说形状，否则读的人会去改一个其实没问题的豁免属性。

键名用 `effect_items` 而不是继续叫 `effect`：`bundle` 把该子树交给专属校验器
（`manifest.delegated_subtrees`），因为 v2 的 `condition.code` 里有 `code` 这个在
`_FORBIDDEN_EXECUTION_KEYS` 上的字面键。换个名字塞不进去不是绕过黑名单，是绕过它存在的
理由。

### 8.14 C2：结算伤害走同一条节点与增强链（2026-12-01）

`_damage_events` 原来的本地 `NdM` 求值器（`re.compile(r"(\d+)d(\d+)")` + `randint`）
删除，改为与施法路径同一套：

| 步骤 | 调用 |
|---|---|
| 造树（骰面 + 升环 + 戏法随级） | `spell_damage.damage_node_for` |
| Overchannel 取满 | `engine._maybe_overchannel(intent, node)` |
| 掷骰 + Empowered 重掷最低骰 | `engine._damage_roll(node, plan, rng)` |
| 豁免半伤 / Evasion / 抗性（一次） | `engine._evasion_applies` + `engine._resist_damage` |

**为此必须让区域自己记住三个数**：`slot_level`（`zone.created` 里本来就有，但
`_reduce_zone_created` 没落盘——事件里有、区域里没有，正是"下一回合结算时不知道自己
几环放的"那类 bug）、`spell_level`、`upcast_damage`。三个都是**这次施放**的事实，
随快照走；不在结算时回读目录，否则改一次目录会让旧区域换成新数字。`fireball` 顺带补上
`upcast_damage: "1d6"`（SRD：3 环以上每环 +1d6），否则"升环骰接通"这条无数据可证。

**途中改掉的三个问题**：

1. ~~**每人各掷一次伤害是错的**~~ → **这条初版写错了，见 §8.19**。原实现按目标循环掷骰**本身
   符合缺省语义**（每个目标各掷），错的是它没有区分——`fireball` 要的是共享掷骰，
   而"共享"必须由载荷声明（`S0SP_EFFECT_ALIGNMENT_CONTRACT` §3 的 `shared_roll`，
   缺省 false），不是区域自带的属性。C2 当时把结算写成"无条件只掷一次"，等于替内容
   作者做了决定；C5 已按契约改成看 `shared_roll`。"一个 Empowered 点数换多次重掷"
   这个问题是真的，靠 `_EmpoweredSpent` 在一次施放里只放行一次来修。
2. **Overchannel 在区域上原本整段被拒**（`validation_spells` 的
   `mode not in {spell_attack, saving_throw, automatic_damage}` → "this spell does not
   deal damage"）。区域的伤害在 settlement 里，所以既要求 `settlement_damage(effect)`
   非空，也要求 `area_settles_at_cast(effect)`：之后才触发的区域掷的不是"这一次施放"
   的那一掷，取满无从谈起。
3. **Empowered 从"区域一律拒绝"里放出来，仅限瞬时区域**。结算拿不到计划时接受它就是
   "扣了点、什么也没改"；瞬时区域跑在施放里面，`cast_area_events` 把 intent 与
   plan 一并交给结算，所以它真会发生。Heightened / Careful 仍拒，理由与点数无关：
   意图命名的是区域的锚点，不是圈里每一个生物。**注意**：装运数据里区域法术把豁免写在
   settlement 上，`metamagic.plan` 更早就以"不强制豁免"拒了这两个选项，所以区域那一段
   守的是"区域同时声明了顶层 `save`"这种合法写法；用例因此只断言"拒绝发生在扣点之前"。

**声明过的限制**：之后才触发的结算拿不到 intent/plan（`SettlementCast` 为 `None`），
所以那些触发掷的是plain骰子。装运数据里没有"持久 + 伤害"的区域，等有第一条时再决定是
把超魔决定快照进区域、还是干脆拒绝（前者会让"付过的点"跟区域一起活过施放）。

**RNG 顺序变了**：伤害先掷（一次），再逐人掷豁免，所以 `_fireball` 夹具的骰序从
`[save] + [d6]*8` 改成 `[d6]*8 + [save]`。这不是"随手对齐"——顺序变了就要在夹具里写明，
否则下一个人会以为事件流里少了一次掷骰。

新增用例（`tests/rulesets/test_dnd2024_geo_settlement.py`）：

- `test_an_upcast_fireball_rolls_the_extra_die`：4 环 = 9d6 / 54，盯"事件里有、区域里没有"；
- `test_one_damage_roll_is_shared_by_everyone_in_the_area`：圈里两人读到同一组骰子，
  失败 48、成功 24；
- `tests/rulesets/test_dnd2024_metamagic.py` 两条改写：
  `test_an_area_spell_honours_the_options_it_settles_with`（Empowered 只重掷一次、
  重掷的是最低那颗）、`test_an_area_spell_refuses_the_options_that_need_a_named_target`
  （拒绝发生在扣点之前）。

验证：`test_dnd2024_geo_settlement.py` 20 passed、`test_dnd2024_effect_items.py` 44 passed、
`test_dnd2024_metamagic.py` 30 passed；ruff 干净；mypy 153 文件干净。

### 8.15 C3：结算落下的状态走同一个渲染器（2026-12-01，`8def62ac`）

`_settle_one` 自己拼 `condition.applied`：五个键 + `source_actor_id` + 一份
`save_repeat`。那是 **rider** 的形状，不是法术落地的形状。于是同一条 `poisoned`
"由法术落下"和"由区域落下"在存档里是两种事件，而区域那版缺 `dispel_magic` 读的两把
钥匙——解除魔法对区域落下的状态无效，且看不出是缺字段。

改成 `render_effect` + `EffectSource`，与施法路径同一份：

| 键 | 来源 |
|---|---|
| `source_spell_ref` / `source_spell_level` | 区域快照（`zone.spell_ref` / `slot_level`，无槽时退回法术自身环阶） |
| `concentration_owner` | **区域的**专注标记（`EffectSource.concentration_owner` 新增字段） |
| `duration` | item 自己的 `lifetime`，不是法术持续时长 |
| `save_repeat` | item 的 `upkeep.repeat_save` + 区域 DC |
| push | 同一个渲染器，`source_rider: "push"` + `away_from`/`feet`/`distance` |

**`EffectSource.concentration_owner` 是一个新字段**，不是第二套写法：item 级的
`upkeep.concentration` 仍是默认（"这个法术要专注"），区域把专注记在**区域**上、结算的
每一项都不重复写，所以只能由发射点声明。二者落到同一个键
（`source.concentration_owner or (actor if upkeep.concentration else "")`）。

**没有 `spell_ref` 的区域直接拒绝**，不按 rider 形状静默落地：非法术区域（地形、特性）
需要自己的来源形状，那是另一个决定，不是这里填个空串。

**键序由本发射点声明**：`ORDER_SPELL`。基线用例
`test_a_settlement_condition_uses_the_cast_order` 用 `list(event)` 断言——dict 相等
对键序重排无声通过，这正是 S0-EFFECT1 丢掉旧顺序的方式。

`_push_events` 删除，棋盘拒绝移进 `_push_direction`，行为不变。

**接上 `concentration_owner` 之后必须显式拒绝 `lifetime.ends_on`**。`spell_resolution`
读 `ends_on` 的方式是"结束那个人的整段专注"，于是区域一旦写上它，圈里**任何一个人**
踩中触发条件都会把施法者的专注一次拔掉，连带清掉同一专注下的其他状态。装运数据里没有
这样的区域（唯一的 `ends_on` 用法是 `invisibility`，它是 buff），所以这条拒绝挡的是
"一旦有人这么写"：真要支持，得先决定"区域里某个人的状态到期该不该替施法者断专注"，
那是设计问题，不是接线问题。用例 `test_a_settlement_refuses_ends_on`。

### 8.16 C4：超魔分两条拒绝路径，各自说出真实理由（2026-12-01，`207a6b53`）

C2 之后区域那一段报的 `metamagic cannot modify an area spell` 对 Heightened/Careful
已经不成立——结算**看得见**计划，Empowered 就是靠这一点放行的。留着旧文案，下一个人会去
查一个不存在的接线缺口。

拆成两条事实：

1. **不在施放里结算的区域**（之后才触发）：Empowered / Heightened / Careful 全拒，
   理由是区域里存的是战场事实，不是"这次施放付了哪些点"。
2. **在施放里结算、但选项要点名生物**：Heightened / Careful 仍拒，文案
   `metamagic cannot pick a creature inside an area`。理由既不是点数也不是计划：意图
   命名的是区域锚点，圈里有谁是结算算出来的；替玩家挑"这一个劣势"是引擎在替他做决定，
   而且玩家**没有可以照办的说法**——不是能力缺口，是不可表达的指令。

放行它们的前提是意图能指名区域内的生物，那是 targeting 的问题，不是超魔的。

### 8.17 C 段验证口径

| 轮次 | 范围 | 结果 |
|---|---|---|
| C2 | `-k "zone or settlement or spell or metamagic or area or effect_item"` | 418 passed |
| C3 | 上式再加 `key_order or condition` | 597 passed |
| C4 | `test_dnd2024_metamagic.py -k "area or named_target"` | 3 passed |
| C5 | `tests/rulesets` + `tests/architecture` 全量 | 见 §8.18 |
| 静态 | `ruff check src/`、`python -m mypy` | 干净 / 153 文件 |

venv 已对齐上游 3.11.15（CPython），xdist 3.8.0 + pytest-split 0.11.0 就位，切片一律
`-n 6 --dist loadfile`，`--basetemp` 用从未创建过的新目录名。

### 8.18 C5 全量回归（2026-12-02，`-n 6 --dist loadfile`）

`pytest tests` → **12438 passed / 4 failed / 12 skipped**（44m32s）。4 条全在 `tests/`
根目录，且都是既有的本机（Windows）失效，与本次改动无关：

| 用例 | 性质 |
|---|---|
| `test_updater.py::test_safe_extract_…beyond_max_path` | Windows MAX_PATH，串行也失败 |
| `test_runtime_dependencies.py::test_startup_installs_requirements_when_pydantic_ai_is_missing` | Windows 依赖安装路径，串行也失败 |
| `test_docker_runtime_v1_upgrade.py::test_old_launcher_…` | docker，Linux CI 不复现 |
| `test_plugin_security.py::test_process_environment_…host_secrets` | **串行单跑通过**，xdist 环境串扰 |

`tests/rulesets` 与 `tests/architecture` 无失败。ruff `check src/ tests/` 干净；`mypy`
153 文件干净。

**口径提醒**：判定"有没有新增失败"要拿 base 提交跑同一批文件对照。这 4 条在
2026-11-28 基线上就以同样的形态存在（当时记为 11 failed / 3 errors，多出来的 docker
launcher 6 条这次被 skip 掉了）。

### 8.19 `shared_roll`：两种掷法都在词汇里（2026-12-02，纠正 §8.14 第 1 条）

**§8.14 第 1 条是错的**，这里更正，不改写历史。

`S0SP_EFFECT_ALIGNMENT_CONTRACT_2026-11-28.md` §3 早就定了这件事：

| 语义 | 例子 | 掷几次 |
|---|---|---|
| **独立**（缺省） | `magic_missile` 的每一发、每次单独应用 | 每个目标各掷一组 |
| **共享** | `fireball`（"each creature … takes 8d6"） | 全场只掷一组 |

规则：`shared_roll` **缺省 false**；`true` 时"同一次来源结算对多个目标"只掷一次；
**豁免永远逐目标**；`half_on_success` 的"半"从共享那组骰算；只管"同一次应用对多个
目标"，多发光束/多发飞弹是多次应用，不在它管的范围。放置位置是 `damage` 载荷而不是
应用点，因为这是规则事实——放应用点会让同一份内容在不同调用方行为不同，内容作者无从表达。
该文档 §8 自己记着"`DAMAGE_FIELDS` 没有 `shared_roll`，§3 仍是待扩"，也就是**语义定过、
字段没进词汇**。

C2 的初版把结算写成"一个结算声明掷一次"并把它当成区域的固有属性，还写死进用例
（`test_one_damage_roll_is_shared_by_everyone_in_the_area`）。那句注释"按人掷会让站在一起
变成运气不同"是把**共享那一支的规则**当成了全部：`magic_missile` 的每一发本来就各掷。
现在改回契约：

| 改动 | 位置 |
|---|---|
| `DAMAGE_FIELDS` 加 `shared_roll`，只接受布尔 | `effect_items.py` |
| `damage_is_shared(item)`：缺省 false，显式 true 才共享 | 同上 |
| 结算按 `shared_roll` 决定"循环前掷一次缓存"还是"每个目标各掷一次" | `area_settlement._roll_shared` / `_roll_one` |
| Empowered 在一次施放里只放行一次（`_EmpoweredSpent` 贯穿所有掷骰） | 同上 |
| `fireball` 声明 `shared_roll: true` | `srd_combat_core.json` |

**RNG 顺序因此有两种**：共享的伤害先掷（一次），然后逐人豁免；各掷的是"每个人先豁免、
再掷自己那组"。用例把两种都钉住：

- `test_shared_roll_takes_the_dice_once_for_everyone_in_the_area`（火球，两人同一组 8d6）；
- `test_absent_shared_roll_each_creature_rolls_its_own`（不声明 → `[[2,3],[5,5]]`）；
- `test_shared_roll_is_a_damage_payload_field_that_defaults_to_false` /
  `test_shared_roll_must_be_a_boolean`（词汇层）。

**仍未接的一处**：施法路径的 `saving_throw` 分支仍在逐目标循环里掷骰，即只实现缺省那一支，
且不读 `shared_roll`。装运数据里没有"非区域、多目标、共享伤害"的法术，所以现在读不到；
真要写，得先把那次掷骰提到循环外——那是下一次改动，不是这次的静默假设。

### 8.20 rebase 到 #1003，以及雷鸣波转成区域（2026-12-02）

**rebase**：28 个提交重放到 `0006ab80`（#1003），落后 0。只有一处冲突——
`resolution.py` 的移动事件收尾：main 侧给事件加了 `move_allowance`，本分支在同一个
`append` 之后接 `entered_zone_events`。取 main 的字典内容 + 保留本分支的后续调用。
rebase 后 `ruff` / `mypy`（155 文件，main 新增 2 个）干净，受影响切片 191 passed。

**雷鸣波**：当初回退的两个理由之一（"伤害进结算就绕过 Overchannel/超魔链"）已被 C2 消掉，
所以重做，这次是区域：

```json
"thunderwave": {"mode": "area", "shape": "cube", "size_ft": 15,
  "origin_mode": "face", "range": 15, "upcast_damage": "1d8",
  "settlements": [{"at": "on_create", "subject": "others", "save": "con",
    "effect_items": [
      {"damage": {"dice": "2d8", "type": "thunder",
                  "half_on_success": true, "shared_roll": true}},
      {"push": {"feet": 10}}]}]}
```

`upcast_damage` 是补的：2024 原文每高 1 环 +1d8，之前的数据里没有，等于"升环骰接通"
这条无数据可证。

**途中修掉的四个真问题**（都不在原计划里）：

1. **Overchannel 在区域上不记账**。区域分支在 `_spell_events` 的收尾之前 `return`，
   于是"使用次数没涨、自伤没掷、专注检定没发"，而取满照旧生效——正是"接受但不记账"。
   把那段收尾抽成 `_overchannel_cost_events`，两个调用点都用它。
2. **`_push_direction` 在棋盘上拒绝**，说"需要目的格"。目的格早就有
   （`spatial.forced_target_cell`：离源 N 尺、逐步前进、遇墙或占位即停）。那条拒绝挡的是
   一个不存在的问题，删掉；一维才需要方向，棋盘读 `feet` + `away_from`。
3. **贴面立方的锚点跟着 `target_ids[0]` 走**，多传一个目标就把波浪挪到别人脚下。
   现在 `origin_mode: face` 一律以施法者为源（`_anchor_actor`），意图层另外拒绝
   "带目标的贴面立方"；棋盘上缺 `direction_deg` 在扣槽前就报。
4. **一维立方一律按 `size // 2` 取到达距离**，贴面立方因此只够 7 尺。贴面立方的源在面上，
   应取整条边（`origin_mode: face` → `size`）。居中立方（`grease`）不变。

**词汇**：`SPELL_PAYLOAD_FIELDS` 增加 `origin_mode`（`direction_deg` / `length_ft` /
`width_ft` 暂不加——装运数据里还没有锥/线，登记了就是"声明了没人用"，全集守卫会报）。
「每种键都要有归宿」那条守卫改为也统计 `settlements[].effect_items[]`：那里的 `push`
是真正的读者，只数顶层会让它变成"声明了没人用"。

**用例**：新增 8 条（`test_dnd2024_geo_settlement.py`）——伤害+推挤、成功半伤且不推、
升环 +1d8、拒绝带目标、棋盘只覆盖朝向一侧、棋盘写明方向、棋盘推挤落格。改写 10 条
既有用例：它们原先把雷鸣波当单目标法术用（传目标、豁免先掷），现在改成"无目标施放 +
受术者在立方内 + 先掷伤害后掷豁免"。

### 8.21 睡眠术：升级链、受伤即醒、专注快照（2026-12-02）

睡眠术从 `saving_throw` 转成区域（5 尺球、`subject: chosen`、瞬时），并补上当初
回退时丢掉的两件事。原文（`srd_spell_descriptions.json:2556`）：

> 你选择的、位于范围内某点为中心 5 尺半径球内的每个生物做感知豁免，失败则失能到
> **其下个回合结束**，此时**重复该豁免**；**第二次失败则昏迷**，直到法术结束。
> 受到伤害、或 5 尺内有人用动作摇醒它，则对它的效果结束。

**新增的唯一抽象**：`upkeep.repeat_fail` —— 重复豁免**失败**时落什么，形状是效果
项列表。它和 `save_repeat` 同级、同消费者（`_save_repeat_events`）、同一个渲染器。
升级后的状态因此自带来源、期限与键序，解除魔法与断专注都还认得它。

三条与它配套的修正（都不是新概念，是同一个规则被写在一处、别处没有）：

1. **升级项按自己的期限算**。初版把父条件的 `duration` 传给升级项，于是昏迷继承
   `target_turn_end`，在同一个回合末被清掉——"升级了个寂寞"。现在每项走
   `duration_of(item)`。
2. **即时区域的专注快照**。`_settlement_source` 读 `zone["concentration"]`，而
   `area_from_intent` 只带环阶，于是睡眠术的条件拿到空的 `concentration_owner`，
   断专注之后它还挂着。现在瞬时区域也把这一位带上。
3. **失能打断专注移进条件清扫**。它原本写在 `saving_throw` 的单目标路径里，
   区域结算不经那里，于是"圈里有人正专注 → 被睡眠 → 专注没断"。规则属于"获得
   失能"这件事，现在在 `_incapacitation_cleanup_events` 里，一次批处理覆盖施法、
   区域、rider 与 GM 裁定；原先那段重复实现删掉。

另外：`Empowered` 在区域上的门槛从"瞬时区域"收紧为"瞬时区域**且**有伤害骰"。
睡眠术没有伤害，放行它等于付点却什么也没改。

`lifetime.ends_on_damage` 让效果项能声明"受到伤害就结束"。消费方早就有了
（`reducer_health.end_damage_conditions`，Turn Undead 的使用者），缺的只是让
v2 效果项写进这个标志；升起后的昏迷也带它，否则醒来只对第一阶段有效。

**仍缺**：摇醒动作（2026 及以后的动作面，见 §8.22 与交接清单）；精灵/免疫力竭
自动成功（没有"免疫力竭"数据模型）；1 分钟上限对瞬时区域的条件是否到期由
concentration 承担，本轮未单独验证。

### 8.22 完成度盘点（2026-12-02，逐条对着代码核）

本片横跨三周、被 S0-GEO2 取代过一次判定模型，§4 的"四步"与 §8.6 的"仍未做"都成了历史快照。
下面按当前 `main`（`fdc8add6`）+ 本分支的实际状态重列一遍，每条给出依据文件，避免下一轮
从记忆里推断。

| 项 | 状态 | 依据 |
|---|---|---|
| 步 1 区域判定按模式分派 | ✅ 完成，**已被 S0-GEO2 取代** | `spatial.area_intersects_position` 取代了 `covered_cells`（#1004） |
| 步 2 结算层 + 两条固定区域 | ✅ | `grease`（`enter` + `holder_turn_end`）、`stinking_cloud`（`holder_turn_start`），见 §8.7 |
| 步 2b 进入检测 | ✅ | `area_settlement.entered_zone_events`，只结算移动者本人 |
| 步 3 瞬发 AoE（不落盘实例） | ✅ | `on_create`：`fireball`、`sleep`、`thunderwave`、`faerie_fire` |
| 步 3 三条错账（`target_count` 默认 1） | ✅ | 三条全部转区域，不再走单目标路径 |
| 步 3 结算伤害（原 A3） | ✅ | `area_settlement._damage_events` + `spell_damage.damage_node_for`（C2） |
| 步 3 锥 / 线几何 | ✅ 能力就位，**无数据** | `_rotated_shape` + `_polygon_rect_area`；无一条已发布法术使用 |
| 步 3 验收"墙后目标不结算" | ❌ 由 GEO2 划出 | `wall_blocks` 只用于移动/位移/传送；GEO2 §6 把障碍与掩体归 GAP-1 |
| 步 3 验收 `shatter` | ❌ 无法执行 | `shatter` 不在 `spells` 也不在 `spell_effects` 里；要做得先补法术条目 |
| **步 4 可移动区域** | ❌ **未做** | 数据里 `"anchor"` 出现 0 次；`flaming_sphere`/`moonbeam` 无效果数据；`dnd2024.zone.moved` 只有 Nature's Sanctuary 在用 |
| `caster_turn_start` 触发 | ❌ 刻意未做 | `settlement_declarations.RESERVED_TRIGGERS`，装载期拒绝（fail closed）；`moonbeam` 那类需要它 |

**结论**：本片"区域"这层抽象已经成立且在用（6 条区域法术、3 种触发时点），但**步 4 整段没开始**，
`caster_turn_start` 仍是保留词。二者都不是"差一点"，是独立的一片活：可移动区域要先定
`anchor` 的声明形状（`move_action` / `self_driven`）与"移动后不刷新时长"的口径，`caster_turn_start`
要先有第一条需要它的法术。

**下游影响**：S0-GEO3（targeting/落点）只接步 3 的产物，与步 4 无耦合；GEO3 任务书 §4 已把
"可移动区域"排除在外。谁先做这两片，取决于有没有法术需要它们——按本仓口径，等消费者。

### 8.23 维护者复核找到的四个缺陷（2026-12-03，`3786de9b`）

PR #1024 上维护者直接在分支上补了一个修复提交，纠正了本片四处实现错误。记在这里，
因为它们的共同点是**我的用例全绿、规则却是错的**——每一条都不是"少写一个分支"。

| 编号 | 我写成什么样 | 原文/正确行为 | 为什么没被测出来 |
|---|---|---|---|
| **N01 作用域** | `holder_turn_start` / `holder_turn_end` 结算**区域内所有成员** | 触发点是"谁的回合边界"，候选集就是**那个持有者**；`subject` 只能在其上收窄，不能放大 | 我的用例都是"一个持有者 + 一个陌生人"，两者都该被结算，于是错的口径恰好给出对的答案 |
| **N02 去重** | `(zone, actor, round)` 三元组 | 轮与边界是两个维度；同一轮里 `enter` 与 `holder_turn_end` 是两次不同的结算 | 我在 §8.7 把"同一回合只结算一次"当成刻意简化写了进去，等于把缺陷写成了设计 |
| **N03 区域豁免** | 结算伤害绕过了 Evasion，抗性顺序也不对 | Evasion 改写的是"成功半伤"这件事本身（成功 0、**失败半伤**）；抗性只在最后应用一次 | 我测的是普通目标，没有游荡者/武僧；`Careful Spell` 我也一律拒绝，理由（"没法指认生物"）是错的——`MetamagicPlan.parameter()` 就带着被选者 |
| **N04 移动入口** | 只在 `_movement_events`（直接移动）挂进入结算 | 强制位移、拖拽、借机攻击结算/阻止位移都走同一条"位置变化"路径；被借机攻击**打断**的移动不该结算 | 我只测了"走进去"，没测"被推着进去"和"走到一半被打断" |

他同时加了 77 条用例（作用域、每回合边界、伤害、移动进入、重放、旧存档快照），
并新增 `pending_movement.py` 承接"被打断的移动由它自己的所有者恢复"。

**由此留下的一处不一致（未决）**：`area_settlement` 现在会读 `careful_spell` 并让被选者
自动成功，但 `validation_spells` 仍然对区域拒绝 `careful_spell`——所以这条路径在真实
意图下**走不到**，`_careful_targets` 在生产路径上是死代码。两条出路：放行校验（删掉
拒绝表里的 `careful_spell`，补一条走意图的用例），或撤回结算那半。`heightened_spell`
维持拒绝，但理由要改成"结算还没有施加劣势"，而不是"没法指认生物"。
