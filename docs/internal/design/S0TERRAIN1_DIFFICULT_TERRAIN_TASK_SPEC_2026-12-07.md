# S0-TERRAIN1 任务书：困难地形

日期：2026-12-07。基线：`6f07dfe4e`（S0-SP6 head，栈在 #1053 上）。

## 1. 归属判据（本片最重要的规则）

困难地形**不是区域事实，是边权**。

区域回答的是"谁在里面"（`zone_contains`），有成员、有周期结算、有受益者；困难地形回答的是"这条路贵多少"，没有成员、不结算、不挑人。把它塞进区域结算层，就会继承"进区域时触发一次"的语义——而原文说的是**每走一尺付一尺**。

但它**需要区域的几何**：法术造出来的困难地形必须随法术到期而消失，这与 zone 的生命周期完全一致。所以：**几何借区域的，计价在移动层。** 这是本片唯一的归属判断，其余都由此推出。

## 2. 开工前实测（不按印象估）

| 事实 | 依据 |
|---|---|
| 移动意图没有"用哪种速度"的字段 | `move` 意图只有 `target_cell`（grid）或 `distance`（theater），见 `primitives.INTENT` 与 `availability` 的候选 |
| 预算是**一个数**，来自 `max(walk, fly)` | `statblock.movement_budget`；`_fresh_economy` 把它写进 `economy.movement` |
| 因此"哪种速度"在快照里已经丢了 | `combat` 状态只存 `speed` 整数；`enemies` 里存 `speeds`，玩家侧没有 |
| 移动成本只算起终点直线，**没有路径采样** | `spatial.move_cost_ft` = `distance_ft` = `chebyshev * cell_size`；`spatial.py` 里没有 `cells_between` |
| 区域判定只接受"位置"（带 footprint），没有"格子是否在区域内" | `spatial.area_intersects_position(board, area, position)`；`obscurement.zone_contains` 是它唯一调用者 |
| 区域字段是顶格键，且**非 area 模式不经过归一化** | `_validate_area_effect` 用 `SPELL_EFFECT_KEYS` 拒未知键；注释明写"area 分支在归一之前就 return，这条纪律只能在这里守" |
| `grease` 已声明为 `area` + cube 10 + `duration_rounds: 10`，但**只结算了 prone** | 数据 `srd_combat_core.json`；原文第一句是 "turns it into Difficult Terrain" |

## 3. 设计决定（含被否的方案）

### 3.1 不需要高度轴，需要"预算由哪种速度出资"

否掉的方案：给 `airborne` 状态、给 `positions` 加 z 轴。理由不是"麻烦"，是**它与仓库既有立场冲突**——`movement_budget` 的 docstring 已经把结论写死了：

> Flight counts as another kind of walking: ... it just means faster legs.

既然飞行在这个模型里就是"腿更快"，那么"是否被地形拖慢"的判据只能是**这笔预算由哪种速度出资**。这一条可以纯推导，不需要新状态：

```python
def movement_mode(speeds) -> str:
    return "fly" if fly > walk else "walk"
```

并有恒等式可以钉：`movement_budget(speeds) == speeds[movement_mode(speeds)]`（fly 不大于 walk 时取 walk）。**预算与地形价必须同源**：不能拿飞行速度的预算、按步行的价格收费，也不能反过来。

否掉的方案 B：给 move 意图加 `mode` 字段。它确实更贴近原文（"你可以选择走"），但代价是移动 intent 契约扩张、候选生成器要跟着产 `mode`、以及和 `max(walk, fly)` 的预算不变式打架（声明 walk 却按 fly 预算扣费）。本片不做，理由与代价写进 §6。

### 3.2 路径采样是新模块，不进 `spatial.py`

`spatial.py` 1290 行。困难地形要"经过哪些格子"，这会往它身上再加一层；而它的 docstring 明确自己是**叶子模块**（不 import 战斗包内任何东西，否则 move/占据与 reducer 成环）。

所以：`combat/terrain.py` 新模块，import `spatial`（叶子）与 `primitives.actor_kind`。区域几何复用 `spatial.area_geometry` + `spatial.area_intersects_position`，**不写第二套几何判定**。

路径取"对角线优先"的直线格步（chebyshev 步数 = 距离格数），起点格不计费、终点格计费。原文没规定走法，选最接近直尺的那条，并写进 docstring——这是一处**选择**，不是推导出来的唯一答案。

### 3.3 困难地形是 zone 的顶格键 `difficult_terrain`

与 `level` / `half_cover` / `beneficiaries` 同形。落点四处：

1. `SPELL_EFFECT_KEYS` 增加 `difficult_terrain`（payload 组）；
2. `_obscuring_zone_event` 把它写进 `zone.created`；
3. `_reduce_zone_created` 存进 zone（`bool`）；
4. **装载期拒绝非区域模式上的声明**——`normalize_spell_effect` 会把未知用途的 payload 键当效应项吞掉，声明了没人读正是 #905 的形态。

### 3.4 报价与扣费必须同源

现状：`validation` 用 `check_move` 判预算，`resolution._movement_events` 用 `move_cost_ft` 出事件，`pending_movement._move_event` 又算一遍。**三处各算一次，加进地形后必然有一处忘了加**，表现为"门禁放行 20 尺、事件记 10 尺"。

做法：唯一计价函数 `terrain.move_cost_ft(...)`，三处都调它；`spatial.move_cost_ft` 保持纯距离（它是几何，不是规则）。

### 3.5 强制位移不计地形

`pending_movement._move_event` 有 `forced=True` 分支且显式传 `movement_cost=0`。困难地形收的是"移动者的速度预算"，被推过去的人没有花预算。判据：`forced` 或调用方已给 `movement_cost` 时不加。

## 4. 验收

`tests/rulesets/test_dnd2024_difficult_terrain.py`（目标 10 条以内，不按条数记功）：

1. 平地 30 尺 = 30（基线，防止把地形价加到所有移动上）。
2. 完全穿过 `grease` 的 10 尺立方：2 格泥地 → +10（30 尺路变成 40）。
3. 只擦过一格：+5，不是"进了区域就翻倍"。
4. 飞行单位（bat：walk 5 / fly 30）穿过同一片：**不加价**，且预算仍是 30。
5. 加价后超出剩余预算 → `GRID_MOVE_EXCEEDS_SPEED`（拒绝，不是静默少走）。
6. `position.changed.movement_cost` 等于门禁收的那个数（报价 = 扣费）。
7. 区域到期后同一段路恢复原价。
8. theater（非 grid）不加价——这是已知限制，用例把"限制"钉住而不是让它在别处偶然成立。
9. 装载期：非 area 模式上声明 `difficult_terrain` → `CombatCatalogError`。
10. 恒等式：`movement_budget(speeds) == speeds[movement_mode(speeds)]`，bat 与 wolf 各一。

门禁照项目口径：`ruff` / `mypy` / `pytest tests/rulesets` 全轮。

## 5. 顺带点亮的法术

`grease` 加一行 `difficult_terrain: true`：它已经是一个持续 10 轮的 `area` 区，缺的就是地形那半句。**只有它**——`entangle` / `web` 仍未声明（还缺挣脱检定收窄、区域绑定的 restrained），`sleet_storm` 缺持续冰面与每回合伤害，`spike_growth` 缺"每 5 尺 1d4"。

## 6. 不做（写进执行报告）

- **不给 move 意图加 `mode`**：本片的模式来自预算出资方。代价是"能飞但选择走"表达不出来；反过来，一个 walk 30 / fly 60 的单位在泥地里按飞行计价。这是与 `movement_budget` 同一个假设的必然结果，不是新缺陷。
- **玩家侧没有 `speeds`**：`combat` 只存 `speed` 整数，玩家角色卡不投影 `speeds`。所以玩家一律按 walk 计价——对绝大多数角色正确，对有飞行速度的玩家角色偏贵。登记为限制。
- **AI 候选不按地形报价**：`availability` 的 `automatic_move_target` 用 `min(movement, needed)` 生成落点，不考虑泥地。AI 可能收到一条自己走不完的候选，然后被门禁拒绝。本片不修（它属于"候选与门禁同价"的另一片），但要有一条用例把这个拒绝行为钉住。
- **非格点战场不加价**：一维投影下没有"经过哪些格子"。这不是遗漏，是投影限制；用例 8 即是它的记录。

## 7. 风险

- `check_move` 是 `spatial` 里被多处调用的函数，加参数要确认所有调用点（`validation` 唯一调用者，`pending_movement` 不用它）。
- `area_intersects_position` 接受"位置"，合成一个 1×1 footprint 的假位置去问格子，是对该函数的**非原意使用**。若它内部假设了 footprint 与 cell_size 的关系，格子 ≤ footprint 的情形可能被 `_AREA_TOUCH_EPSILON_FT2` 判成"仅接触"。用例 2/3 正是在验这条边界：擦边的一格必须算数。

## 8. 执行记录（2026-12-07）

### 8.1 实际交付

| 文件 | 内容 |
|---|---|
| `combat/terrain.py`（新，约 190 行） | `grid_path_cells` / `cell_is_difficult` / `difficult_terrain_extra_ft` / `move_cost_ft` / `movement_mode_of` |
| `combat/statblock.py` | `movement_mode(speeds)`，与 `movement_budget` 相邻——两者必须同源 |
| `combat/obscurement.py` | 抽出 `_zone_area`（生物与格子共用同一份几何组装）+ 新增 `zone_contains_cell`（可带 footprint） |
| `combat/spatial.py` | `check_move` 增加 `extra_ft`；声明了 `charge_ft` 的位移不付地形价 |
| `combat/validation.py` | 门禁侧计算 `ground_ft` 并传入 |
| `combat/resolution.py` | 事件侧的 `movement_cost` 用同一函数，且在授权覆盖**之前**计入 |
| `combat/pending_movement.py` | 暂存移动同样计价；`forced=True` 不加 |
| `combat/effect_items.py` / `catalog.py` / `spell_resolution.py` / `reducer_spatial.py` | 声明键、装载期守卫、`zone.created` 载荷、状态字段 |
| `templates/.../srd_combat_core.json` | `grease` 加 `difficult_terrain: true` |
| `tests/rulesets/test_dnd2024_difficult_terrain.py`（新） | 14 条 |
| `tests/rulesets/test_dnd2024_geo_settlement.py` | 3 条格点入圈/出圈用例改用 `_room_to_walk` |
| `docs/ARCHITECTURE_CN/EN.md` | 记录 `combat/terrain.py` 的职责边界 |

### 8.2 独立审核发现、并且修掉的两条

**（1）装载期守卫漏了"瞬时区域不落 zone"这一支。** `cast_area_events` 对含 `at: on_create`
结算的区域走"结算一次、不建 zone"的分支。于是给 `fireball` 这类法术声明 `difficult_terrain`
会在装载期通过、施放时**没有任何区域**，地形价被静默丢弃——正是本片想关掉的 #905 形态。
修法：守卫在"必须是 `area`"之外，再要求"这块地真的会留下来"（有结算且没有 `on_create`）。

**（2）大体型单位按锚点格采样，等于让身体从泥地旁边擦过去。** `position_of` 给的是 token
左上角，2×2 的身体可以一路贴着泥地走、锚点格始终是干的，于是少收。修法：`zone_contains_cell`
接受 footprint，`difficult_terrain_extra_ft` 用移动者自己的 size 去问每一格。用例
`test_a_large_mover_pays_for_its_body_not_its_anchor` 把 35 与 30 的差别钉住（锚点采样只会得 30）。

### 8.3 审核澄清的一处非缺陷

`resolution` 里"授权位移覆盖整段路的价"这条注释容易被读成"还要额外加地形"。实际行为是
`move_grant_cost_feet` 一旦有声明 `cost_feet` 就整段替换（跳跃不经过地面，也就不该被泥地
加价），与 `check_move` 里 `charge_ft` 的豁免一致。两处同一语义，注释已按此写清。

### 8.4 偏差与未决

- **不给 move 意图加 `mode`**（§3.1 否掉的方案 B）仍是本片的边界：能飞却选择走，表达不出来。
- **GAP-69**：玩家角色的 `speeds` 没有进战斗状态，玩家一律按步行计价。
- **GAP-70**：AI 的移动候选仍按直线距离报价，泥地里可能收到一条自己走不完的候选——门禁会
  显式拒绝（不是静默少走），用例 5 把"拒绝"钉住。
- **一维战场不计价**：没有"经过哪些格子"可言，用例 `test_a_theatre_board_has_no_path_to_price`
  把这个限制钉住而不是让它在别处偶然成立。
- **`green-flame blade` 式的"沿路触发"不在本片**：地形只收钱，不触发任何结算。

### 8.5 门禁（本机实数）

以下数字是 `44b3658e6`（维护者评审修正之前）的实测；`47a237cec` 之后的现状见 §8.7 末段。

- `ruff check src/ tests/ scripts/` 干净。
- `mypy` 172 files 干净（`terrain.py` 已加入 `pyproject.toml` 的逐文件清单）。
- `tests/rulesets/test_dnd2024_difficult_terrain.py` — 14 passed。
- `tests/rulesets/test_dnd2024_geo_settlement.py -k "cube or board or grease"` — 12 passed。
- `tests/rulesets` 全轮 — 4192 passed（39m11s，`-n 6 --dist loadfile`）。
- `tests/architecture` — 202 passed（审计 861 modules / 3760 local imports）。

### 8.6 只有跑门禁才现形的两条

前一轮（§8.2）是子代理审核抓到的，这两条不是：功能用例、整轮 `tests/rulesets`、CI 的三个后端
分片全绿，`tests/architecture` 一跑就红。

**（3）`terrain` 落进了 combat 的已知导入环。** 审计把 `from . import spatial` 解析成一条指向
**包**的边，而 `combat/__init__` 又把每个子模块都导入一遍，于是任何写 `from . import x` 的子模块
都落进同一个 SCC；`terrain` 另外还直接问 `obscurement`"这一格在不在区域里"。报错是两条：
`import cycle: [... terrain ...]` 加上 `stale import cycle allowlist entry (shrink baseline!)`。

> **这一条的处理判断是错的，已由 §8.7 更正。** 当时把成员写进基线并记明理由，理由是"定价发生在
> 移动管线内部，所以它不该在管线旁边"。真正的成因是**假边**：把 `obscurement` 的
> `from . import spatial` 换成叶子 import 之后，`obscurement` 与 `terrain` 一起离开了环，连带 11 个
> "唯一回边经过 `obscurement`"的模块，**29 → 16**。基线不该被加长，该被缩短。

**（4）`resolution.py` 以 1964 行越过体积棘轮。** 基线记 1862、松弛 100，上限 1962；本片加 8 行
就跨线。这不是"更新基线"——main 上它已经 1950 行，本栈的 #1049–#1057 又加了 6 行，余量本来就
只剩 12 行。处理：把 `if grid:` 里那段注释移进 `terrain.difficult_terrain_extra_ft` 的 docstring
（"加价计在授权覆盖之前"本来就是定价函数的语义，不该只在调用点说一遍），调用压成一行，
落回 1959 行。**下一片只要再动 `resolution.py`，必须先抽取**，余量只剩 3 行。

### 8.7 维护者评审修正（EOEOY，`47a237cec`）

本片合入前，维护者在分支头上叠了一笔 `fix(dnd2024): guard off-board terrain path sampling,
fly-tie/form speeds, grant_move cost, and false SCC edge`（7 files，+239/−53）。它改对了四处、
推翻了我上面 §8.6（3）的判断，同时自己带进来两条红。记在这里，因为"新增用例全绿"在这条链上
第二次没兑现。

**改对的四处（都是"用例全绿但语义没接上"）**

1. **平手算飞。** `movement_mode` 原来是 `fly > walk`；走 30 / 飞 30 的 mephit 因此按步行付泥地价。
   现在是 `fly > 0 and fly >= walk`——能飞的不走泥地，而预算两种算法都是 30，价格不该跟着"哪种算法"
   变。用例 `test_a_creature_whose_fly_speed_equals_walk_is_priced_as_flying`。
2. **形态的脚。** `movement_mode_of` 只读 `enemy["speeds"]`，没读 `form["speeds"]`。`view` 的投影
   是"形态盖过原形"，我按原形的腿计价，飞行形态被当成步行。
3. **越界坐标会变成一亿格路径。** `difficult_terrain_extra_ft` 无泥地、非 grid、坏 board、目标格
   越界时都先返回 0；`validation` 也先 `fits_board` 再采样。他证明这一条的方式值得抄：用例把
   `grid_path_cells` 换成直接 `AssertionError` 的桩，断言"压根没采样"，而不是断言结果。
4. **额度校验的两处口径。** `resolution` 的 `_covered_by_move_allowance` 要覆盖**实际付的价**
   （地形算在内）；`validation` 里没有 `cost_feet` 的 grant 按 `moved + ground_ft` 校验——原来
   15 尺额度走 15 尺泥地（实付 30）会被放行。

**SCC 的更正（§8.6（3））**

`from . import spatial` 是一条假边：审计把 `from base import alias` 同时记成 `base` 与
`base.alias`，所以它指向**包根**，而 `combat/__init__` 导入每个子模块。`obscurement` 自己在环里
也只有这一个原因——我停在"`terrain` 要问 `obscurement`，所以必然在环里"，没有往下查一层。
换成 `from .spatial import SpatialError, area_geometry, area_intersects_position, position_of`
之后：`obscurement`、`terrain` 出环，`check_modes` / `environment` / `saving_throws` /
`attack_resolution` / `check_windows` / `conditions` / `hit_resolution` / `reaction_spells` /
`validation_attack` / `validation_choices` / `validation_forms` 一起出环，基线 **29 → 16**。

**它自己带进来的两条红（在途，不是本片的结论）**

- `tests/rulesets/test_dnd2024_attack_state.py::test_forceful_follow_move_refuses_the_wrong_direction_and_extra_distance`
  由绿转红：`44b3658e6` 上该文件 33 passed，`47a237cec` 上 1 failed。根因是把 `move_cost`
  （无符号）当成 `_covered_by_move_allowance` 的第三个参数传进去，而那个参数是**带符号的
  `distance`**，函数用它的符号判方向（`(distance > 0) == (toward > 0)`）。theater 上没有 grid，
  `move_cost = abs(distance)`，符号丢失，朝反方向的位移被判成"朝向目标"→ 不开借机窗口。
  和 #1049 的 "a line in theater reaches its length, not zero" 是同一个盲点：用例只跑棋盘。
- `validation.py` 在 **merge ref** 上是 1729 行，上限 1619+100=1719：main 的 1700 加本栈 +29。
  本片自己贡献 11（1689 → 1700），他这一笔贡献 18（1700 → 1718），main 此后又长了 11。分支本地
  是 1718（只差 1 行），合到 main 上就超。要么从 `validation.py` 抽一段出去，要么这条 PR 上不了。
- `resolution.py` 现在是 1960 行（上限 1962）：他的 `covered` 重排净加 1 行，余量从 3 剩 2。
