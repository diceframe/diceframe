# S0-GEO6 转向区域的顶点任务书（2026-12-06）

> 一句话：锥与线的顶点从「施法者 footprint 中心」改成「footprint 边界上的八个点之一」
> （4 个边中点 + 4 个角），并且只保留那些**不与自己格子相交**的方向；默认顶点由方向推导，
> `area_origin` 从禁止变可选覆盖。

## 1. 问题

现状（`targeting.area_candidates` 的 turns 分支、`spatial.zone_origin_point`）把锥与线的顶点
固定在 **footprint 的中心**：1×1 生物落在格心 `(x+.5, y+.5)`，2×2 落在格交点 `(x+1, y+1)`。

后果是一条规则被两次兑现：

- 几何上锥**必然**与施法者自己的格子相交（格心朝正东 = 12.5%，格角 = 25%，都远超
  `_AREA_TOUCH_EPSILON_FT2 = 1e-6`，S0-GEO2 §2.4 的实测数）；
- 结算上靠 `subject: "others"` 把施法者从对象里剔掉（`area_settlement._subjects`），安全判定里
  再把施法者从「友军」里剔一次（`targeting.area_candidates` 的 `judged_allies`）。

于是同一条规则在三个地方各写一遍，而且**每加一个形状、每加一个尺寸都要重证一次**：
覆盖比例随 footprint 与方向变化，豁免的必要性跟着变。这是「再保留、再解决一次」的结构。

## 2. 决策

### D1 顶点 ∈ footprint 边界上的 8 个点

锥与线的顶点取施法者 footprint 边界上的 **8 个点**：4 个边中点 + 4 个角。

- 1×1：边中点 `(x+.5, y) (x, y+.5) (x+1, y+.5) (x+.5, y+1)`，角 `(x, y) (x+1, y) (x, y+1) (x+1, y+1)`；
- 2×2 / 3×3 同理，边中点取每条边的中点。

不再使用 footprint 中心。两个理由，第二个是实测才发现的：

1. **中心不是格交点**（对 1×1）。2×2 的中心恰好是交点（合规），1×1 的不是（不合规），
   现行口径在两种尺寸上是分裂的。统一到边界后，「施法者格子被覆盖多少」不再随尺寸变化。
2. **只给四角会让锥的中轴偏离格心半格**。朝正东时，东侧两个角里没有一个是「从格心看正东」
   的方向——从西侧角朝东会穿过自己的格子，只有东侧角可用，于是锥整体偏北或偏南 2.5 尺。
   边中点没有这个问题：东边的中点朝东，中轴正好过格心。
   推导因此取**方位最近**的不自交点，而不是枚举序第一个：正轴落边中点、对角落角，等距
   （22.5° 这类）时才由表序（边中点在前）裁决。只按枚举序会让斜向停在侧边中点，
   全角度平均偏 26.3°、最远 63°（§9.1）。

### D2 方向只保留不自交的那些

一个 `(顶点, 方向)` 组合合法，当且仅当

```
_polygon_rect_area(_rotated_shape(area, shape, ox, oy), 施法者 footprint) <= _AREA_TOUCH_EPSILON_FT2
```

用几何判，不写方向号表。这样 2×2、不同 footprint、不同尺寸自动对，不需要第二份表。

自交的量随顶点走，不是三个方向一刀切：15 尺锥在角上扫 3 个方向（6.25 / 16.67 / 6.25 ft²），
在边中点上扫 5 个（1.56 / 7.29 / 12.5 / 7.29 / 1.56）。线更窄：角上扫 5 个、中点上扫 7 个。
**8 点 × 8 向 = 64 个配对里，锥合法 32 个**：4 个角各 5 个（20），4 个边中点各 3 个（12）；
线合法 16 个（边中点各 1、角各 3）。

禁掉的不是能力：任何想打的方向都能找到一个「远端点」出发的等价表达（敌人贴西边 →
选西侧的点朝西）。

### D3 默认顶点由方向推导，`area_origin` 可选覆盖

- **不带 `area_origin`**（玩家侧现状）：服务器用 `apex.turn_origin(area, position, direction)`
  在 8 个点里挑**方位最接近瞄准方向**的那个（不自交是前提）。纯几何、不偷看敌人，所以同一局面
  每次推导出同一个点；等距时按 `footprint_apexes` 的顺序取第一个，让确定性来自表而不是循环。
  「最近方位」而非「第一个不自交」是实测定的：后者在锥上平均偏轴 26.3°、最远 63°（斜向 45°
  会落在侧边中点，锥轴偏 45°），前者平均 11.2°、上限 22°（就是八点方位格的量化上限）。
- **带 `area_origin`**：按 D2 校验；不合法就拒绝，不静默改。

玩家侧的方向是**连续角度**（`aimDegrees` 两点算 `atan2`），不是 AI 的 8 档；所以把顶点从
中心挪到边界，玩家侧不需要任何新交互 —— 他点哪，锥朝哪，顶点自动落在不易自伤的那个点。
`AIM_DIRECTIONS` 的 8 档只属于 AI 候选表。

## 3. 行为差异

| 场景 | 现在 | 本片 |
|---|---|---|
| 玩家点方向放锥（不带 area_origin） | 顶点格心，自己格子被盖 12.5%，靠 `subject` 剔 | 顶点边界，自己格子 0 ft² |
| AI 锥候选 | 8 个（同一顶点，8 角度） | 32 个（64 配对里合法的那些），带 `area_origin` |
| intent 带 `area_origin` 的锥 | 接受任意点 | 只接受 footprint 的 8 个顶点，且不自交 |
| 2×2 施法者的锥 | 顶点在中心（交点） | 顶点在边界（中点或角） |
| 1D theater | `abs(pos-origin) <= reach`，源点必在区内，靠 `subject` | **不变** |

theater 分支一个字节不改：它没有二维方向，禁无可禁，`subject: "others"` 在那里仍是必需路径。
本片只让 **grid** 下的它从「必需」降级为「守卫」——测试断言施法者不在成员里，候选表约束被
绕过时这条断言会红。

## 4. 契约

| 位置 | 改动 |
|---|---|
| `combat/apex.py` | **新增模块**：转向区域顶点全家（判据、8 个顶点、自交判定、推导、显式顶点校验） |
| `apex.needs_point_apex` | 「顶点是一个点」的判据（锥/线；贴面立方不算）——原名 `needs_corner_apex`，改名是因为它接受边中点 |
| `apex.footprint_apexes` | 8 个顶点，边中点先、角后（顺序只作等距时的 tie-break） |
| `apex.turn_origin` | 给定方向与 footprint，返回**方位最近**的不自交顶点 |
| `apex.turn_is_clear` | `(顶点, 方向)` 是否与源 footprint 相交 |
| `apex.TIE_EPSILON_RAD` | 1e-9 rad：等距时的判据，让平局由表序而非 1 ULP 决定（§9.3） |
| `spatial.require_area_placement` | 签名不变；锥/线的点名顶点由 `validation_spells` 随后调 `apex.require_turned_apex`（模块级导入，依赖单向） |
| `area_settlement.area_from_intent` | 回落从 `zone_origin_point`（格心）改成派生顶点；方向只取一次（payload 优先、声明回落），顶点推导复用同一个值 |
| `targeting.area_candidates` | turns 分支枚举 (8 顶点 × 8 向) 并过滤，`AreaCandidate` 逐候选带 origin |
| `targeting.placement_fields` | 锥/线返回 `direction_deg` **加** `area_origin`；贴面立方仍只给角度；`area` 改为**必填**（漏传会让锥静默丢掉顶点） |
| `targeting.AreaCandidate` docstring | 「apex 是施法者、origin 对 8 个候选相同」这句作废 |
| `hud/battleView.turnedApex` | **新增**：同一准则的前端镜像（`footprintApexes` / 裁剪面积 / 最近方位） |
| `hud/useGridCombat` | 覆盖层从 `turnedApex` 出发，不再从格心 |
| `hud/spellPayload` | 注释订正：锥/线的 `area_origin` 现在是合法字段，面板只是不发 |
| `view.area_aim` | 不改（仍是 `angle`） |

`area_origin` 是**已有** intent 字段（`spatial.has_placement_input`），不是新协议。`validation_spells`
对「非区域模式收到几何字段」的拒绝保持原样。

**前端改了，而且是必须改**：覆盖层的职责是「这一下会打到谁」，而顶点换了之后，从格心画与从
边中点结算差 3 格（正轴）/ 5 格（斜向）。`battleView.ts` 已经在镜像 `spatial._rotated_shape`
的公式，顶点准则是同一类镜像，不是新抽象。

## 5. 测试计划

新建 `tests/rulesets/test_dnd2024_turned_apex.py`：

1. **组合数**：15 尺锥，1×1 施法者，64 个配对里 32 个合法；按角/边中点分开断言（各 20 / 12），
   防止「此消彼长」照样绿。
2. **自交的量**：被筛掉的 32 个配对面积取值集合恰好是 `{1.56, 6.25, 7.29, 12.5, 16.67}`
   （几何真值 25/16、25/4、875/120、25/2、50/3），不是「都 > 0」的同义反复。
   另有一条直白的：西北角朝 0°/45°/90° 三个配对必须在候选表里缺席，而它们真的盖住了自己那格。
3. **推导**：`turn_origin` 在正轴方向返回该侧边中点、在斜向返回对应角（逐方向钉住，不只数总数）；
   全 360 度的顶点方位偏离瞄准不超过 22.5°；**等距**（22.5° / 112.5° / 292.5° / 337.5°）
   两侧对称地取表序第一个；同一输入两次结果相同。
4. **2×2 与 3×3**：推导也落在外边界，自交仍为 0；3×3 的顶点必须在 `x ∈ {3, 4.5, 6}` 的外框上。
5. **玩家路径**：只给 `direction_deg` 施放锥，施法者既不在豁免名单里也不掉血；**并且**
   结算用的 `origin_point` 是 footprint 顶点、不是格心、与自身格相交为 0（只看掉血会被
   `subject: others` 兜住，几何坏了也绿）。
6. **拒绝**：`area_origin` 给格心 / 板子另一端 / 自交方向的角 → 三种都拒绝，文案可 grep；
   合法的西侧点被接受。
7. **投影**：`placement_fields` 对锥写 `area_origin`、对贴面立方不写。
8. **theater**：不产生候选（推导路径不被激活；1D 的 `subject` 由既有用例守）。

迁移：

- `tests/rulesets/test_dnd2024_ai_area_targeting.py`：三条断言「intent/placement 里没有
  `area_origin`」的用例反过来，并加一条「施法者不在任何候选的 allies 里」的守卫。
- `tests/rulesets/test_dnd2024_aoe_damage_spells.py`：`test_every_new_area_spell_can_be_placed`
  对锥/线要求 `area_origin` 同时存在。
- `tests/rulesets/test_dnd2024_geo_targeting.py`：`test_a_turned_shape_offers_angles_instead_of_points`
  改名并改成 32 个、顶点在 `footprint_apexes` 内。
- `tests/test_ai_combat_choices.py` 的托管锥用例：断言「候选里出现多个顶点」。

前端（`frontend-v2/tests/SpellAim.test.ts`）：

- 正轴 → 该侧边中点，斜向 → 对应角（与服务端同一张答案表）；
- 每 15° 一次共 24 个角度：顶点必在 footprint 边界上，方位偏离 ≤ 22.5°；
- 贴面立方仍返回格心；theater（无 `coord.y`）返回 `null`。

## 6. 未决

1. **贴面立方（thunderwave）不在本片**。它的顶点应在「方向侧那条边的中点」，但玩家侧方向是
   连续角度：斜 45° 时立方会切进自己格子。要禁自交就得把方向量化到 4 个垂直方向，那会
   改变「点哪算哪」的交互，需要单独决策（量化 / 拒绝 / 允许自伤）。登记在此。
2. **前端是否要显式选角**。方向连续 + 最近方位推导已经覆盖了「贴墙、偏侧」的需求，显式选角
   是半格微调。本片把协议打通（`area_origin` 可传）并让覆盖层画在推导出的顶点上，但不做 UI。
   若实测发现需要贴墙偏移，再加。
3. **`AIM_DIRECTIONS` 的 8 档是否够**。边上我上一轮提过 22.5°，本片不动。

## 7. 风险

1. **体积棘轮**。`spatial.py` 落地时到过 1529 行（越过 1500 热点线就是新热点，直接被门禁判红），所以顶点全家抽到 `combat/apex.py`（282 行），`spatial.py` 回到 1280 行。其余：`targeting.py` 388 行、`area_settlement.py` 940 行；
   `availability.py` 的登记值要先看，新逻辑优先放 `spatial` 的小函数，不要塞进
   `area_settlement`。
2. **同一个几何两份判**。候选表过滤与 intent 校验都必须调 `turn_is_clear`，不能一处调、一处
   自己推一遍。
3. **2×2 失去中心顶点**。中心也是交点、也合规，为口径统一牺牲掉。记明账，不偷偷保留。
4. **托管清单的假绿**。`runtime.hosted_intent_choices` 每次新建引擎，测自定义数据要直接调
   `hosted_choices.hosted_intent_choices(engine, ...)`（GEO5 踩过）。

## 8. 门禁

- `ruff check src/`、`mypy`（注意新文件要进 `pyproject.toml` 的 mypy 文件清单）；
- 受影响文件 pytest + `tests/architecture`；
- 后端全量（`-n 6 --dist loadfile`，basetemp 指向 E:），与交付基线 13167 passed / 8 failed 对照
  （8 条全是本机环境：TTS×3、venv 无 pip×1、docker v1 升级×2、子进程起不来×2）；
- 前端 `vue-tsc -b --force` + `vitest run`；
- 交付前 `git status` 确认工作区没有串入别的切片。

## 9. 落地时才发现的偏差（明账）

1. **顶点从「四角」扩到「边中点 + 四角」，且推导从「第一个不自交」改成「方位最近」**。
   任务书原文是四角 + 禁 3 向；实测两件事推翻了它：四角朝正东只能从东侧角出发，锥轴偏
   半格；而「第一个不自交」按边中点先、角后枚举时，斜向 45° 会停在侧边中点，锥轴偏 45°。
   全 360° 实测：前者（四角）正轴可用但斜向偏，后者（首点）平均偏 26.3°、最远 63°；
   最近方位 11.2° / 22°。代价是候选从 20 增到 32 个原始配对——但 `area_placements` 有
   「至少罩住一个敌对」的过滤，实测两哥布林局面只给出 6 条，托管载荷没爆。
2. **前端必须改，任务书说「不改」是错的**。覆盖层从格心画、服务端从边中点结算，正轴差 3 格、
   斜向差 5 格；`preview 必须与结算一致` 是 S0-GEO4 就定下的契约，所以加了
   `battleView.turnedApex`（同一准则的镜像，`coveredCells` 裁剪面积 + 最近方位）。
3. **`subject: others` 仍是围栏**：锥化后它在 grid 下从「必需」降为「守卫」，但 theater 仍靠它；
   本片没有删数据里的那一条。

### 9.1 独立审核之后补的（2026-12-06 第二轮）

四个子审阅者（几何核 / 契约与结算 / 测试与前端）各自跑过之后，下面这几条被改成明账：

4. **等距裁决不对称**。`turn_origin` 原先用 `min(..., key=)`，裸 `<` 让 22.5° 与 337.5° 各由
   1 ULP 决定——前者选角、后者选中点。前端镜像用的是 1e-9 容差、保留表序先者，于是同一局面
   预览与服务端差半格。现在两侧都显式取 `TIE_EPSILON_RAD`，并由
   `test_the_apex_choice_is_the_same_on_both_sides_of_an_exact_tie` 与前端同名用例对照。
5. **方向的单一来源**。`area_from_intent` 把 payload 的 `direction` 传给顶点推导，而
   `area["direction_deg"]` 允许回落到声明上的默认值；两者不同时会出现「区域朝 A、顶点按 B 挑」。
   现在只取一次（`chosen_direction`），两处共用。
6. **几个名字与早退**。`needs_corner_apex` → `needs_point_apex`（它接受边中点，旧名会误导下一
   个改这块的人）；`placement_fields` 的 `area` 改必填（漏传时锥会静默丢掉候选刚选的顶点，
   服务端另行推导，命中集合可能不同）；`require_turned_apex` 在「只给角度」时也解析一次施法者
   格位，否则畸形局面会在结算阶段抛 `MISSING_AREA_ORIGIN`（500）而不是意图错误（400）。
