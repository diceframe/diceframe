# S0-GEO4 任务书：施法落点与施放前预览（GEO3 PR-2）

| 项 | 值 |
|---|---|
| 性质 | 任务书 + 实现，接 S0-GEO3 §3 的 PR-2 |
| 日期 | 2026-12-03 |
| 前置 | S0-GEO3（`area_origin` 校验与自源已进 main，`b0e8cabe`）；GEO1-D4/D5、GEO2-D4/D5/D8 |
| 上游依赖 | #1024（已合并 + `3786de9b` 修复）、#1037（合并后落下的两笔，跟进） |
| 一句话 | **玩家能把区域放在板上任意一点，并在确认之前看见"会罩住谁"——两件事都走服务端同一条几何** |

## 0. 决策

维护者没有对 GEO3 的 P1–P6 留下意见（只修了代码就合并），按 GEO3 §0.3 的约定，六条按默认
值执行。它们在这里重新编号为 G4-1…G4-6，并写清"为什么是这个默认"。

| 编号 | 原 | 决定 | 理由 |
|---|---|---|---|
| **G4-1** | P1 预览形态 | **不新增 REST 端点，改为意图上的 dry-run 标记**：`cast_spell` 带 `"preview": true` 时只 `resolve_intent`、不 `apply_batch`、不落盘、不扣资源，把 `event_batch` 原样返回 | 预览要回答的"会罩住谁"必须在**同一条**校验与几何上算（GEO2-D4）。新端点要么复制这条链，要么退化成第二个几何实现；dry-run 复用的是同一个 `resolve_intent`，多出来的只有一个分支。副作用是它顺带把"这次施放会被什么拒绝"也预览了 |
| **G4-2** | P2 落点交互 | **复用棋盘上的点格**（移动已在用同一套 `GridBoard` 点选），不引入拖拽 | 玩家已经会用"点一格去哪儿"；施法的点格只是把结果送进 `area_origin` 而不是 `target_cell`。拖拽要先有一套手势层，与移动的两套交互会长期并存 |
| **G4-3** | P3 落点粒度 | **任意浮点**（`.0` 格交点与 `.5` 格心都合法） | GEO1-D4 原文如此；只允许交点会让"把球放在两个敌人正中"做不到，而 5 尺球的差别正在半格上 |
| **G4-4** | P4 锚点回落 | **保留**"锚在第一个被选者" | 现网火球就是"点敌人"施放的；取消回落等于要求所有客户端同时升级，收益只是少一条分支 |
| **G4-5** | P5 AI 对等 | **AI 只能从服务端算好的候选里挑落点**，不给它画布坐标（§8）。候选 = 敌对目标格心 + 两两中点，每个候选预先标注命中敌/友；AI 的准则只有一条："命中敌对 ≥ 2 且不命中任何友方" | 原定"AI 也可以发 `area_origin`"只保证了**能发**，而实测（§8.1）证明"能发"等于"会自伤"：落在施法者脚下的火球是合法施放。几何只能有一处实现，所以候选也由服务端出，AI 只做选择 |
| **G4-6** | P6 theater | **隐藏放置入口**，并在卡片上说明"一维投影按距离判，不需要落点" | theater 没有二维坐标，硬塞点选会得到假精度；GEO3 的校验层已经拒绝 theater 下的 `area_origin`，UI 不该给出一个必然被拒的入口 |

**由此产生的两条实现约束**

1. **覆盖范围由前端画，成员名单由服务端给**。形状（球/立方/柱/锥/线）按 `shape` + `size_ft`
   + `origin` + `direction_deg` 画是纯展示；"谁在里面"一律来自 dry-run 的 `event_batch`
   （`check.resolved` 的 actor 集合），前端不重算 `area_intersects_position`。
2. **dry-run 不得产生任何落盘副作用**：不 `apply_batch`、不 `save_instance`、不扣槽/点，
   且 `version` 不变。这一条是验收的硬条件，不是注意事项。

## 1. 分三步，每步独立可合并

### 步 1：dry-run 预览（服务端）

- 意图新增 `"preview": true`（只对 `cast_spell` 有意义；其它类型收到即拒，不静默忽略）。
- 服务端在 `preview` 时：走完整校验 → `resolve_intent` → **返回 `event_batch` 但不应用**，
  响应里带 `"preview": true` 与 `version`（供客户端确认版本没漂；§7.4 从
  `expected_version` 改名，避免与入参同名）。
- 骰子用**一次性确定性 RNG**（同一载荷两次预览给出同一批骰面），否则预览与真正施放的结果
  天然不同，玩家会以为"预览骗人"。
- 验收：
  - 预览后 `state["version"]`、槽位、术法点、HP **全部不变**；
  - 同一意图连续预览两次，`event_batch` 逐字相同；
  - 预览一个会被拒绝的意图（射程外、贴面立方给落点）→ 返回同样的错误，**不扣任何东西**；
  - 非 `cast_spell` 带 `preview` → 明确拒绝。

### 步 2：面板点选落点（前端）

- 法术卡片在 grid 下多一个"选落点"入口：点一格 → 记 `area_origin`（格心 `.5`；按住 Shift
  取格交点 `.0`），提交时带上。
- 已选落点时，目标选择降级为"可选的 `chosen`"（睡眠术仍需选人；火球不需要）。
- 覆盖 overlay：按 `shape` 画圆/方框/柱/锥/线，`size_ft` 与 `direction_deg` 决定尺寸与朝向；
  范围外的格子不画。
- theater 下入口隐藏（G4-6），卡片上留一句说明。
- 验收：
  - grid：点格 → 提交的意图带 `area_origin`，且**不发** `target_id`（除非该法术是 `chosen`）；
  - 落点为空时不显示"确认"可用；
  - theater：入口不存在，`area_origin` 不出现在任何提交里。

### 步 3：预览结果回显（前端）

- 选中落点后（防抖）发一次 dry-run，拿到 `event_batch` → 在棋盘上把**会被影响的 token**
  高亮，并把"预期伤害/豁免"列进卡片的摘要行。
  （**落地时改了后半句**：摘要行只列名单 + "伤害与豁免在真正施放时掷骰"。预览的骰面是为
  稳定而定的种，摆出来就是让覆盖层说谎，且与本片 §1 约束 1 冲突。见 §7.5 第 1 条。）
- 玩家改落点/改法术 → 旧预览作废（按意图指纹去重，不做并发竞态）。
- 验收：**预览点名的 actor 集合 == 真正施放后点名的 actor 集合**（同一条用例断言两个
  集合相等，不允许各自算）。不是"逐条事件相等"：预览的骰按载荷定种，真施放另掷，
  所以伤害/豁免的数字本来就不同（§7.1 第 2 条）。

## 2. 与既有代码的接口

| 需要 | 现在在哪 | 本片怎么用 |
|---|---|---|
| 落点校验 | `spatial.require_area_placement`（GEO3 已进 main） | 复用它，不新增 |
| 成员判定 | `spatial.area_intersects_position` | 只在服务端；前端不调 |
| 意图解析 | `engine.resolve_intent` | dry-run 走它，之后不 `apply_batch` |
| 提交与事务 | `ruleset_transactions` / `ruleset_gameplay` | `preview` 在事务之前分流，不进写事务 |
| 棋盘点选 | `hud/useGridCombat`、`GridBoard.vue` | 复用；移动的点选已经在用 |
| 区域投影给前端 | `view.py` 的 `affecting_zones` | 持续区域已经这么做；预览是它的"施法前"版本 |

## 3. 不做

- 拖拽落点、键盘落点（G4-2 只做点格）。
- 锥/线法术数据（仍等第一个消费者；几何与落点已就位）。
- 遮蔽区（`fog_cloud` / `darkness`）的落点：那条路仍不把 intent 交给几何，继续显式拒绝。
- 落点的服务端吸附（G4-3 接受任意浮点，不吸附）。
- AI 的战术个性：G4-5 只给一条"命中 ≥ 2 且不伤友军"的准则。不做"悍不畏死"的 profile 开关、
  不做预判落点（把球放在敌人移动方向前方）、不做全局最优搜索（§8.6 说明这是临时方案）。

## 4. 回归基线

- 后端：`tests/rulesets` + `tests/architecture` 当前全绿；本片不得引入新失败。
- 前端：`vue-tsc`、`eslint --max-warnings 0`、`vitest` 全绿。
- 体积：`resolution.py` 已顶到棘轮（1962/1962），本片不得再往里加行。

## 5. 独立于本片的已知缺口（登记，不混进来）

| 项 | 状态 |
|---|---|
| `Careful Spell` 三方不一致 | 结算认、校验拒、`metamagic._saves` 不认区域豁免。放行要同时改三处 + 改写两条"被拒"用例；单独一片 |
| GEO1 步 4 可移动区域 | 未做（`anchor: move_action`、`flaming_sphere`/`moonbeam` 无数据） |
| `caster_turn_start` | 保留词，装载即拒 |
| 摇醒动作 / 精灵免睡 | 缺动作面与数据模型 |
| `shatter` | 未入库 |

## 6. 风险

| 风险 | 触发方式 | 守住的办法 |
|---|---|---|
| dry-run 泄漏副作用 | 有人为了"顺手"在预览里 `apply` | 验收第一条就是"版本/资源全不变" |
| 预览与结算不一致 | 前端自己算成员 | G4-1 的约束 1；步 3 的验收是集合相等 |
| 预览被当成"免费试错" | 反复预览直到掷出好骰 | 预览用确定性 RNG，同一意图结果固定；真正施放仍走真骰 |
| 点选与移动打架 | 两套点格状态同时激活 | 面板里二者互斥：进入落点模式时清掉移动选择 |

## 7. 执行记录

### 7.1 步 1 落地（2026-12-03）

| 文件 | 改动 |
|---|---|
| `webui/services/ruleset_gameplay.py` | `submit_intent` 在写事务之前分流 `preview`；`_preview_cast` 在 `fork_domain_state` 的副本上 `resolve_intent`，只回传 `event_batch`；`_preview_seed` 按机械字段定种 |
| `tests/rulesets/test_dnd2024_geo_settlement.py` | 3 条：预览可见"谁在圈里"且不写盘、两次预览逐字相同、被拒的预览不留痕迹 |
| `tests/test_ai_combat_choices.py` | 1 条：非 `cast_spell` 带 `preview` → `PREVIEW_UNSUPPORTED`，状态不变 |

**两处与任务书不同的实现选择**

1. **副本用 `fork_domain_state`，不是快照-恢复**。§1 写的是"不 apply 即可"，但 `resolve_intent`
   会 `initialize_state`（首次解析会写初始战斗状态），所以"不 apply"不足以保证零副作用。
   用与 `StagedGameTransaction` 同一个克隆原语，把保证变成结构性的：被解析的对象**从来不是**
   活的那个聚合。
2. **骰子按载荷定种，且明确"数字不作数"**。两次预览必须一致（否则覆盖层像在骗人），但真施放
   仍掷真骰；所以步 3 的前端只允许用预览里的 **actor 集合**，不能用里面的伤害数字。这条写进
   §1 约束 1，并由步 3 的"集合相等"验收兜住。

**门禁**：`pytest tests` → 12973 passed / 2 failed；两条都在本机基线里
（`test_runtime_dependencies` 的启动装包、`test_launcher_lifecycle` 在 6 worker 下的进程竞态——
单跑 6 passed）。`ruff`、`mypy(155)`、`audit_architecture` 全绿；
`ruleset_gameplay.py` 1213 → 1277 行，未触发棘轮（>1500 才记）。

**未决**：`preview` 还没有进前端类型与 API 文档；步 2/3 落地时一起补。

### 7.2 步 2 落地（2026-12-03）

| 文件 | 改动 |
|---|---|
| `combat/hud/battleView.ts` | 新增 `GridPoint` / `AreaOverlay` / `UNTURNED_AREA_SHAPES` / `areaOverlay()`：模板在"格"这一单位里算（`size_ft / cell_size`），与引擎同一口径 |
| `combat/hud/useGridCombat.ts` | 落点状态：`placingOrigin`、`originPoint`、`placeable`、`overlay`、`beginPlacement`、`chooseOrigin(cell, intersection)`、`clearPlacement`；进入落点时清掉移动目的地 |
| `combat/hud/GridBoard.vue` | `placement` 层把整块板变成落点目标（`data-place-cell`，与移动的 `data-cell` 不共用），画模板与落点十字；Shift 取格交点 |
| `combat/hud/Battlefield.vue` | 转发 `placement` / `pickCell`；选完点后层仍保留，模板留在屏幕上 |
| `combat/hud/SpellPlacement.vue`（新） | 落点那一行（按钮 / 读数 / 三条提示）单独成组件——面板本来就在体积棘轮上，见 §7.3 |
| `Dnd2024CombatPanel.vue` | 卡片里的"选落点"入口与提示；`stageSpell` 在 `area` + 有落点时发 `area_origin` 且不发 `target_id`（`chosen_subject` 例外）；换法术或离开卡面即清落点 |
| `combatCopy.ts` / `api/types.ts` | 中英文案；`chosen_subject` 字段 |
| `view.py` | 投影 `chosen_subject`（`_area_takes_chosen_targets`，§8.7 起改名并搬到 `targeting.takes_chosen_targets`） |

**四处与任务书不同的实现选择**

1. **落点入口只给"不转的形状"。** 贴面立方（雷鸣波）的源点在你身上，服务端明确拒绝落点；
   锥与线既要落点又要 `direction_deg`，而"点一格再定方向"的交互还不存在（§3 也已把锥/线
   数据列为不做）。所以 `UNTURNED_AREA_SHAPES` 只含 sphere / cube / cylinder / emanation：
   宁可没有入口，也不给一个必然被拒的入口。
2. **"落点为空时确认不可用"没有照做**，这是本片唯一一处"验收条目按字面不成立"的地方。
   它与 G4-4 直接冲突：G4-4 决定保留"锚在第一个被选者"，而那个回落恰恰要在没有落点时
   生效。所以 grid 上没落点的火球仍可确认（球落在点中那只怪的脚下），一旦选了落点就不再
   发目标。
3. **`chosen_subject` 由服务端说**。睡眠术与火球都是球，区别只在结算规则写了 `subject: chosen`。
   前端凭形状分不出来，按法术名硬编码就是第二份规则；所以投影多一个字段，面板据此决定
   "落点之后还要不要点名"（`metamagic`/`chosen` 的求交仍在服务端）。
4. **落点层按格渲染，不按像素反算。** 一格一个 `rect`，点击只回答"哪一格"，`.5` / `.0` 的
   偏移由 hook 施加——G4-3 是放置规则，不是视图规则。代价是 `width × height` 个矩形，收益是
   测试与无障碍标签都落在具体格上，不需要 jsdom 有真实布局。

**门禁**：`vitest` → 290 files / 2150 passed（抽出组件后全量重跑仍全绿）；`vue-tsc` 通过；
`eslint --max-warnings 0` 通过；后端 `ruff`、`mypy(156)`、`tests/architecture`（202 passed）通过。
全量 `pytest tests` 见 §7.3。

**未决**：模板的"范围外不画"没做——棋盘视口的边界本身就是裁剪；锥/线的朝向交互仍缺；
"会罩住谁"已由步 3 接上（§7.5），落点不再只有模板。

### 7.4 独立审核（2026-12-04）

步 1/2 各由一名独立审阅者只读复核（不进对话上下文，只看仓库与任务书），逐条核实后
改了下面这些。**"我自己的用例全绿"再次不够**：S1 是审核者用一个带反击窗口的哥布林
复现出来的，本片 40 条用例一条都没红。

**步 1（服务端预览）**

| 结论 | 事实 | 改法 |
|---|---|---|
| **S1 越权/泄露** | `_preview_cast` 把 `resolve_intent` 的原始 `event_batch` 直接回给客户端，绕过了写路径必过的 `_viewer_result` → `project_intent_result`（dnd2024 = `visibility.public_intent_result`）。非 GM 预览能看到被摘掉的 `dnd2024.decision.pending`（含 `assigned_to`、`threat_actor_ids`、完整施法意图）与 `enemies` 数据块 | 预览同样过 `_viewer_result(runtime, instance, {...}, requester_id, requester_is_gm)`；`_preview_cast` 因此要 requester 两个参数 |
| **S2 门禁不一致** | 预览分支在 `preflight()` 之前，跳过了 `_intent_write_error`（`STRUCTURED_INTENT_POLICY` = 座位存在 + **不在判定中**）。判定窗口期间预览成功、真实施放被拒 | 预览分支先跑 `_intent_write_error`，拒绝时带 `preview: true`。`require_writable` / `run_writable` 那几道是"能不能写"，只读预览跳过不产生偏差（已核实 `_intent_write_error` 之后没有别的只读语义门） |
| **S2 与写入不是同一意图** | 写路径在规划阶段跑 `prepare_intent_submission`（非 GM 一律把 `actor_id` 归一成 `player:<自己>`），预览没跑 → 客户端省略 `actor_id` 时预览报"不是你的回合"，真实施放却会接受 | 在 `submit_intent` 的预览分支里做同一次归一（`prepare_intent_submission`），`_preview_cast` 只负责"隔离副本 + 解析 + 投影" |
| **S3 远程运行时阻塞事件循环** | `RemoteRulesetRuntimeAdapter.resolve_intent` 是同步 IPC，写路径用 `asyncio.to_thread`；预览直接调，会卡住 loop。fork 也没持 `instance._lock`，与 `_response_for_live_instance` / `available_actions` 的既有约定不一致 | 远程分支：锁内 fork + `asyncio.to_thread` 解析；本地分支不加锁（从 fork 到 resolve 无 `await`） |
| **S3 异常文本外泄** | `except Exception as exc` 把 `str(exc)` 回给客户端，既可能泄露内部细节，又把编程错误伪装成"预览不可用" | 记 `logger.exception`，客户端只收到一句固定文案 |
| **S3 字段名误导** | 回传的 `expected_version` 是"当前 version"，与入参同名，客户端容易当"我该发的期望版本"复用 | 改名 `version`，并补 `result.applied = false`（同一 handler 的其它响应靠它区分"这次写成了"） |
| **S3 `chosen_subject` 口径偏窄** | 只看 `subject == "chosen"`，且不看 `at`。`designated` 同样读 `zone.target_id`（`area_settlement._subjects`），未来的 homebrew 会"点了不生效"；`holder_turn_start: chosen` 也会被误判成施放时要点名 | 限定 `at` 缺省或 `on_create`，并把 `designated` 一并算进来（当前 SRD 数据只有 1 条 `chosen`，行为不变） |

**步 2（前端落点）**

| 结论 | 事实 | 改法 |
|---|---|---|
| **S2 拖拽误设落点** | `onPlaceClick` 没有 `onCellClick` 那段 `Date.now() - lastDragEnd < 250` 抑制：中键/放大后平移棋盘，松手带出的 click 会把球放到手滑的那一格，并把选择器关掉 | 照抄同一段卫语句 |
| **S3 无障碍不对等** | 移动格有 `role` / `tabindex` / `@keydown.enter`，落点格没有——同一块棋盘上两套操作方式 | 落点格补同样的三件（Enter 取格心，Shift+Enter 取交点）。棋盘本身 `role="img"` 把子元素对 AT 屏蔽的问题仍在，属棋盘级改造，不在本片 |
| **S3 模板会画放不下的形状** | `areaOverlay` 对任何非 `cube` 的形状都返回圆，包括它自己注释里排除的锥与线 | 先查 `UNTURNED_AREA_SHAPES`，不在里面返回 `null` |
| **S3 回合切换留脏** | `reset()` 只清 `selectedCell`；落点靠面板的 `watch(selectedSpellRef)`/`watch(dockMode)` 兜底，兜不到"同一法术跨回合" | `reset()` 里一并 `clearPlacement()` |
| **S3 提示文案会说谎** | `theater` 用 `!grid.isGrid` 判断，于是"grid 局但服务端没给棋盘"也会显示"一维战场按距离判定" | 改用 `combat.position_mode === 'theater'` |
| **S3 类型重复** | `Battlefield` / `GridBoard` 各写一份内联的 `{ armed; origin; overlay }` | `battleView.ts` 导出 `PlacementState`，两处共用 |
| **射程拒绝只有英文** | 服务端 `AREA_ORIGIN_OUT_OF_RANGE` 的文案是英文，`friendlyCombatError` 没有对应项，中文玩家看到一句英文 | 加两条 zh 映射（射程 / 出界）。**没有加前端射程预判**：那会是第二套距离实现，而 `spatial.distance_to_cell` 才是权威 |

**没有改的三条，理由**

1. **预览返回体不复用写路径的信封**（不返回 `gameplay`/`available_actions`）。预览不改变状态，给一份"游戏视图"会让客户端以为它变了；步 3 只需要 `preview` + 事件批次 + `version`。
2. **`cast_spell` 仍写死在通用 service 里**。同一函数里已有 `sequential_action` 的先例；改成 capability 要新增协议方法，收益不抵一次跨 ruleset 的契约变更。
3. **`preview` 还没进前端类型与 API 文档**。步 3 接前端时一起补，避免现在写一份没人用的契约。

**新增/改写的用例**

- `test_the_preview_names_the_same_creatures_as_the_real_cast`：预览与真实施放给出同一集合（步 3 的验收，钉住"同一条链"）。
- `test_the_preview_is_projected_for_the_viewer`：用最小运行时代理证明预览走投影、且带的是真实观看者（S1 的回归网）。
- 既有三条预览用例改用新签名，并断言 `version` 与 `applied: false`。
- `GridBoard`：拖拽松手不落点；模板半径从格子宽度换算（不再写死 160）；模板在选点后留在屏幕上。
- 面板：换法术清掉落点。
- `CombatSupport.test.ts`（新）：射程 / 出界两条中文映射 + 非中文不翻译。
- `BattleView.test.ts`：锥与线不返回模板。

### 7.3 全量与基线对账（2026-12-03）

`pytest tests` → **13033 passed / 6 failed**。六条逐条对过，只有第一条是本片的：

| 失败 | 是不是本片引入 |
|---|---|
| `test_known_size_hotspots_do_not_grow` | **是**。`Dnd2024CombatPanel.vue` 1770 → 1876，越过棘轮的 100 行缓冲。修法不是抬基座，而是把落点那一行抽成 `hud/SpellPlacement.vue`：现在 1852 行，回到缓冲内。重跑 `tests/architecture` → **202 passed** |
| `test_updater::test_safe_extract_writes_and_cleans_paths_beyond_max_path` | 否。本机既有：E: 上的 safe-delete 走回收站时报 `OSError: [Errno 53]` |
| `test_local_tts_runtime` × 2 | 否。环境：共享 venv 里没有 pip（`No module named pip`），TTS 运行时装包直接抛错 |
| `test_docker_runtime_v1_upgrade` | 否。本机 docker 基线 |
| `test_runtime_dependencies::test_startup_installs_requirements_when_pydantic_ai_is_missing` | 否。本机基线（启动装包） |

**这一条值得单说**：体积棘轮是本片唯一一个"只有跑门禁才会现形"的缺陷。功能、类型、接口
测试全绿，面板多 106 行照样越线——和 §7.1 记的"`fork_domain_state` 而不是不 apply"是同一
类教训：**先看有没有既有的约束（棘轮、公共入口、语义族），再决定代码往哪写**。

**这一轮的门禁（2026-12-04）**

- 后端 `pytest tests` → **13037 passed / 4 failed / 12 skipped**。四条全是本机基线，和
  §7.3 同一批：`test_updater` 的 MAX_PATH（E: 上的回收站 shim 报 `Errno 53`）、
  `test_local_tts_runtime` ×2（共享 venv 没有 pip，`No module named pip`）、
  `test_runtime_dependencies` 的启动装包。§7.3 记过的体积棘轮与 docker 两条这轮没红
  （前者已被 `SpellPlacement.vue` 修掉；docker 这轮被 skip）。
- `ruff` / `mypy(156)` 通过；`tests/architecture` 含在上面那轮里，202 条全过。
- 前端 `vitest` → **291 files / 2158 passed**；`vue-tsc`、`eslint --max-warnings 0` 通过。

**这一轮唯一的教训**：预览这条链的"只读"是它唯一显眼的地方，于是所有**读**语义的边界
（观看者投影、座位、actor 归一）都被"反正不写盘"这句话盖住了。审核者不是靠读文案发现的，
是靠"如果我是另一个玩家，我能从这条响应里多知道什么"问出来的。以后加只读通道先问这一句。

### 7.5 步 3 落地（2026-12-04）

| 文件 | 改动 |
|---|---|
| `combat/view.py` | `preview_affected()`：从事件批次里读"被点名的生物"，`_NAMED_TARGET_EVENTS` 一张表 + 豁免/伤害两条特例 |
| `combat/runtime.py` | `project_intent_result` 在 `preview` 标记下补 `affected`；**在投影之后**算 |
| `webui/services/ruleset_gameplay.py` | `_preview_cast` 把 `preview: True` 交给投影，取回后摘掉标记 |
| `combat/hud/spellPayload.ts`（新） | `buildCastPayload()`：staged 意图与 dry-run **共用**的载荷构造 |
| `combat/hud/useSpellPreview.ts`（新） | 防抖 250ms、序号去重、版本核对；只读 `result.affected` |
| `combat/hud/SpellPlacement.vue` | 摘要行（"会罩住：…"）/ 空名单 / 拒绝原因三种状态 |
| `combat/hud/GridBoard.vue`、`Battlefield.vue` | `previewAffected` → 金色虚线环，与"已在区域内"的蓝色实线环区分 |
| `combat/Dnd2024CombatPanel.vue` | `spellCastPayload` 计算属性 + 预览接线；`stageSpell` 缩成 4 行 |
| `api/types.ts`、`api/rulesets.ts`、`dnd2024/api.ts` | `RulesetIntentPreviewResponse`、`previewRulesetCast` |
| `combatCopy.ts` | 四条中英文案（含 `placeListSep`，中英分隔符不同） |

**与任务书不同的实现选择**

1. **"预期伤害/豁免列进摘要行"没有照做。** 任务书 §1 步 3 这么写，但它与 §7.1 的
   "前端只允许用预览里的 actor 集合，不能用里面的伤害数字"直接冲突。按 §7.1 执行：摘要行
   只列名单，并明写"伤害与豁免在真正施放时掷骰"。预览的骰面是为稳定而定的种，真施放另掷，
   把那些数字摆出来就是让覆盖层说谎。
2. **名单由服务端算，前端不认事件类型。** 新增 `result.affected`（只在预览上，写路径不带）。
   放在前端就要在前端复述"哪些事件算点到名"，那是第二份结算语义；而 `dnd2024` 的面板虽然
   属于同一个 ruleset，事件词汇一旦新增（本片已经遇到 `condition.applied` 与 `resource.changed`
   两种形态），第二份定义一定先漏。
3. **名单在投影之后算。** 先算再投影，会把"这位观看者本来看不到的那些事件"里的人名带出来，
   与 §7.4 的 S1 是同一种漏：预览不多说一个字，是**从它自己收到的那批事件**里读。
4. **没有落点就不发预览。** 步 3 写的是"选中落点后（防抖）发一次"，而且这顺带让"换法术 →
   清落点 → 预览作废"变成结构性的：`spellCastPayload` 在没有落点时就是 `null`，不需要另写
   一套失效逻辑。（**已被 §7.7 推翻**：G4-4 的回落也是一次可发的施放，步 4 起"有落点，或能
   选落点且点了目标"就问。）
5. **去重靠序号，不用 AbortController。** §1 明确"按意图指纹去重，不做并发竞态"：在途的旧
   答案回来时序号已经变了，直接丢；同时核对 `version`——预览是对副本算的，这局在两次询问
   之间动过，那份名单就不再代表现在的局面。
6. **预览的拒绝原因直接显示在卡上。** 步 3 没要求，但这是 G4-1 的副作用第一次有用：射程外/
   出界的落点在被点下的那一刻就说，而不是等到确认之后由提交报错。文案复用 `friendlyCombatError`
   （§7.4 已补的那两条中文），没有新增前端射程判断。
7. **`GridBoard` 1466 → 1483 行**，仍在 1500 以下（不是被跟踪的热点）；面板 1852 → **1865**，
   棘轮上界 1870，剩 5 行。

**门禁（2026-12-04，本条独立一轮）**

- 后端 `pytest tests` → 见 §7.6；本片新增 3 条用例：名单与真实施放一致、写路径不带名单、
  延迟结算的区域在施放时报空名单。
- `ruff` / `mypy(156)` 通过；`tests/architecture` 含在全量里。
- 前端 `vitest` → 见 §7.6；新增 `SpellPreview.test.ts`（7 条：防抖、移动即撤、乱序丢弃、
  版本漂移、拒绝原因、无可预览、写入中不发）、`SpellPayload.test.ts`（6 条）、
  `GridBoard.test.ts` +2（只圈名单里的人、与已结算环区分）、面板 +5（圈人、空名单、
  版本漂移、拒绝原因、换法术清环）。
- `vue-tsc`、`eslint --max-warnings 0` 通过。

**只有跑门禁才现形的两处**

1. **信封字段**：预览请求少了 `intent_id` 会被服务端判成 `INVALID_INTENT`、少了
   `expected_version` 判成"must be an integer"——界面上永远只有一句"这次会被拒绝"，而
   40 条前端用例一条不红（它们 mock 掉的就是那个调用）。现在前端补齐两个字段，并加了一条
   `submit_intent` 级用例钉住"预览的载荷 = 提交的载荷 + `preview`"。
2. **耦合基线**：`view.py` 里的 `event.get("kind") == "saving_throw"` 被
   `test_combat_feature_coupling_matches_shrink_only_baseline` 判成新增的 kind 分支。
   解法不是登记债务，而是问这个分支为什么在：一批事件里的检定都是对**这一次施放**的反应，
   掷骰的人就是被够到的人，按类型过滤什么也没买到。删掉后门禁通过（`0397d1e5`）。

**未决**：锥与线的朝向交互仍缺（因此它们仍无落点入口）；预览没有 WebSocket 失效通知——
这局被别人推动时靠 `version` 核对，名单会清空而不会重算（要等下一次载荷变化）。

### 7.6 步 3 的门禁与基线对账（2026-12-04）

- 后端 `pytest tests`（`-n 5 --dist loadfile`，冻结代码后整轮）→ **13040 passed / 5 failed /
  12 skipped**，2173s。上一轮基线是 13037 passed / 4 failed，本片新增 3 条用例，数目对得上。
- 5 条失败逐条对过，全是本机既有基线，没有一条是本片的：

| 失败 | 是否本片引入 |
|---|---|
| `test_updater::test_safe_extract_writes_and_cleans_paths_beyond_max_path` | 否。E: 上的回收站 shim 报 `Errno 53` |
| `test_local_tts_runtime` × 2 | 否。共享 venv 里没有 pip（`No module named pip`） |
| `test_runtime_dependencies::test_startup_installs_requirements_when_pydantic_ai_is_missing` | 否。启动装包，本机基线 |
| `test_plugin_security::test_process_environment_does_not_inherit_unrelated_host_secrets` | 否。xdist 环境串扰，**单跑通过**（已验证） |

- `tests/architecture` → 202 passed（跑到过一次耦合基线失败，见 §7.5 的"只有跑门禁才现形"第 2 条）。
- 前端 `vitest` → **293 files / 2178 tests passed**（上一轮 291 / 2158；新增 2 个文件 20 条用例）。
- `vue-tsc`、`eslint --max-warnings 0`、`ruff`、`mypy(156)` 全过。
- 体积：面板 **1865** 行（棘轮上界 1870），`GridBoard.vue` 1483（1500 以下）。

**教训（与 §7.4 同一条，换了形状）**：本轮我先跑全量、再改 `view.py`，等于把那一轮作废；
第二次又在跑起来之后再提交同一个文件。两次都是"边跑边改"。全量回归只有在**代码冻结之后**
才有意义——改完再跑，而不是跑着再改。

### 7.7 步 4 落地：G4-4 的回落（2026-12-04）

G4-4 的决定是**保留**"锚在第一个被选者"，所以这一步不是加一条新规则，而是让这条已有规则
**可验收、可看见、可预览**。三件事各自都小，合起来才是"保留"：

| 文件 | 改动 |
|---|---|
| `combat/area_settlement.py` | `_anchor_actor` 的判据抽成公开的 `anchored_on_target(area)`；`_anchor_actor` 只留"落到谁" |
| `combat/view.py` | 法术行多一个 `area_anchor: 'target' | 'self'`（读同一个判据） |
| `combat/hud/spellPayload.ts` | `fallbackAnchorName()`：读 `area_anchor`，不重推形状表 |
| `combat/hud/SpellPlacement.vue` | 一行"没选落点：区域以「X」为中心"；预览摘要的显示门槛从"有落点"改为"有落点或锚点" |
| `combat/Dnd2024CombatPanel.vue` | 预览门槛：`grid.originPoint \|\| (grid.canPlace && 点了目标)`；`anchor-name` 传下去 |
| `api/types.ts`、`combatCopy.ts` | `area_anchor` 类型；中英各一句 |

**四处值得写下来的判断**

1. **`area_anchor` 由服务端说，前端不按形状推。** 前端有 `shape` 与 `origin_mode`，从这两样
   凑出"以谁为源"是**可以**的——但那就是 `_anchor_actor` 的第二份实现，而新增一种自源形状
   （`origin_mode: self` 的球）时第二份一定先漏。这与 §7.2 第 3 条（`chosen_subject` 由服务端
   投影）是同一条理由，所以字段也走同一个位置。
2. **预览门槛从"有落点"放宽到"有落点或点了目标"。** 步 3 用"没有落点就没有区域可看"关掉了
   回落路径的预览；G4-4 落地后这句话不成立了——点一只怪施火球**就是**一次完整施放，同样
   该看见会罩住谁。"两者都没有"仍不问：那时球在施法者脚下（见未决）。
3. **锚点那句话只在**没有落点**时出现，且只对 `area_anchor === 'target'` 出现。** 贴面立方、
   锥、线都以施法者为源，卡片说"以某只怪为中心"就是谎；`self` 时这句不显示（贴面立方的朝向
   行已经解释了它怎么放）。
4. **`grid.canPlace` 兼作开关。** 它是"棋盘 + 我的回合 + 不转的形状"，也正好是"这条回落会不会
   真的发生"：一维战场没有二维原点可谈，卡片在那边的说法是 §7.2 的 theater 那一条。

**验收（§1 约束 1 的落点）**

- `test_the_fallback_hits_exactly_what_a_point_on_that_cell_hits`：只给 `target_id` 的施放，与
  "把球心放在那只怪所在格的格心"的施放，`_touched()` 逐条相同。两条路各自算几何时，差别就
  藏在格心 `.5` 与格交点 `.0` 这半格里。
- `test_a_cast_without_a_point_anchors_on_the_creature_it_names`：能区分"锚在目标"与"锚在施法者"
  ——(5,5) 的哥布林在施法者脚下那颗球之外，一次豁免都不会掷。
- 投影用例补三个值：火球/睡眠术 `target`，雷鸣波（贴面立方）`self`。
- 前端：`SpellPayload.test.ts` +5（第一个被选者、有落点、自源形状、非棋盘/非我回合、没点名）、
  面板 +1（无落点也预览、锚点那句在场、选落点后消失）；"换法术"那条从"没有答案"改成
  "换了一条问题"——步 4 之后没落点也有答案。

**未决 / 风险**

- **没落点也没目标时球在施法者脚下——归并到 G4-5，不是 UI 缺口。** 引擎的回落链是
  "目标 → 施法者"，实测以 `target_ids=[]` 施放火球会被接受，`check.resolved` 的 actor 是施法者
  本人（§8.1）。但面板**走不到**这条路径：步 2 引入的 `spellNeedsTargets` 在无落点时要求必须有
  目标，所以 UI 不需要多一行文案。真正的暴露面是 AI、旧客户端、直接调 `/intents` 的脚本——
  正好由 §8 的候选表处理：球在自己脚下的候选会因"命中友方（自己）"被淘汰。
- **多选时锚是"槽位 1"**，而槽位 1 由 `syncSpellTargets` 预填成第一个合法目标——玩家不点也会
  锚在那只身上。现在卡片会说出是谁，但"为什么是它"仍取决于选择顺序；改顺序交互属于 §3 的
  "不做"。
- 锥与线仍无落点入口（`UNTURNED_AREA_SHAPES` 不含它们），所以它们的 `area_anchor` 目前只影响
  卡片文案的有无，不影响任何可点的路径。
- 预览多了"开卡面即问一次"：面板测试里"换法术"那条因此改了断言（见上）。这一条不影响请求
  次数之外的任何契约，但如果以后有人按"每次施放只问一次"写断言，会先撞上它。

## 8. G4-5 重新定义：AI 落点从候选表里挑

### 8.1 为什么改定义

原决定写的是"AI 与玩家同权：`AutomaticIntentRuntime` 也可以发 `area_origin`"。它只回答了
"能不能发"，没回答"发哪个点"。实测（2026-12-04，`targets=[]` 的火球）：

```
accepted, events: [... 'dnd2024.spell.cast', 'check.resolved', 'resource.changed']
saves: ['player:gm']
```

服务端接受，原点回落到施法者，**施法者自己吃自己的 8d6**。所以"同权"若照字面落地，AI 得到的
第一个能力就是自伤式 AOE，而且这是合法施放，校验不会拦。几何必须只有一处实现，所以也不能让
AI 自己算坐标——那会变成 `area_intersects_position` 的第二份实现，新增形状时先漏，漏的表现是
"AI 以为安全、实际炸了友军"。

结论：AI 拿到的不是画布，是**服务端算好并标注过的候选表**。

### 8.2 三层

| 层 | 位置 | 职责 |
|---|---|---|
| 候选生成 | 新文件 `combat/targeting.py` | 枚举候选原点，用**现有** `spatial.area_intersects_position` 算命中，标注 `hostiles` / `allies` / `neutrals`，排序 |
| 选择准则 | 同上（纯函数） | 取第一个 `allies 为空 且 hostiles ≥ 2` 的候选；没有就返回 `None` |
| 意图 | `availability.py` / `hosted_choices.py` | 只把选中候选写成 `cast_spell` + `area_origin`（必要时 + `target_ids`），仍走 `validate → resolve → apply` |

候选两档，按代价从低到高：

1. **每个敌对目标所在格的格心**（`.5`）——覆盖"两只怪相邻"，也是玩家最常做的；
2. **任意两个敌对目标连线的中点**（吸附到 `.0` / `.5`）——覆盖"隔一格、中间空着"，便宜且收益高。

排序键：`(allies 非空, -len(hostiles), 距离, 坐标)`。第一项是布尔，用来把"会伤友军"整体压到
后面；坐标垫底保证同一局面每次选出同一个点（确定性阶梯要求可复现）。

### 8.3 四条参数（本轮定死）

| 项 | 决定 | 理由 |
|---|---|---|
| 门槛 | `hostiles ≥ 2` | 不只是省环位：它让"AI 何时放 AOE"可预测、可断言。单目标仍走武器攻击 |
| 自伤 | `allies == 0` 硬约束，**第一版不给开关** | 开关一旦存在就要按怪物 profile 配置，配错一份就是一次爆炸；个性属于后续 |
| 敌我同一套 | 是。盟友与 AI 托管 PC 共用候选表，治疗仍在前一档 | 不做两套战术个性 |
| 预判 | 不做 | 需要 AI 预测移动，收益不确定 |

### 8.4 验收

- **不伤友军**：友军贴身包围 + 火球 → 不施放，落到武器攻击（不是 `end_turn` 空过）。
- **收益**：两个相邻敌人 → 一次命中两个，`area_origin` 是格心。
- **门槛**：单个敌人 → 武器攻击，不花环位。
- **同链**：AI 用某落点施放的结果，与玩家在同一坐标施放逐条相同（禁第二套几何的老断言）。
- **候选为空不空转**：`area_candidates` 返回空时，阶梯必须落到下一档；直接返回 `None` 会让
  `advance_automatic_intents` 抛 `ValueError` 并回滚整轮。
- **LLM 席位清单**：`hosted_intent_choices` 的 `cast_spell` 选项里出现的是候选落点，且不存在
  `allies` 非空的候选（枚举阶段就过滤，交给模型挑选的空间里没有坏选项）。

### 8.5 落地顺序与体积

1. `targeting.py` + 候选函数 + 纯几何用例（**不改变任何 AI 行为**，先看候选表对不对）；
2. 接确定性阶梯（`availability.py` 加一档调度；体积棘轮按"基线 + 100 行缓冲"算，
   该文件当时 1458 行、尚未登记为热点，越过 1500 才会进基线）；
3. 改 `hosted_intent_choices` 的 `cast_spell` 循环：从"枚举目标"改成"枚举候选落点"。

新文件必须加进 `pyproject.toml` 的 mypy `files` 清单（逐文件列出，不写就不检查）。

### 8.6 这是临时方案

需求方明确"这也只是个临时方案"，记在这里以免后人把它当终态：

- 候选表把"落点"压缩成有限几档，覆盖的是**玩家最常做的两种放法**，不是全部。绕后、封路、
  逼走位这些放法它一个都做不出来。
- 准则 `hostiles ≥ 2 且 allies == 0` 是**可解释性优先**的选择，不是最优策略。真正需要的是
  AI 具备目标评估能力（每个候选的预期收益/风险），那需要伤害期望、豁免分布与行动经济一起
  参与评分——那是另一片，且要先有可复现的 AI 对局基线。
- 因此本片只承诺"AI 不会用愚蠢的方式放 AOE"，不承诺"AI 放得聪明"。前者可以断言，后者现在
  还不能。

### 8.7 落地记录（2026-12-04）

| 文件 | 改动 |
|---|---|
| `combat/targeting.py`（新） | `area_candidates`（两档候选 + 命中分类 + 排序）、`area_sides`（按 side 分敌我，施法者必为友方）、`choose_area_candidate`（`hostiles ≥ 2 且 allies == 0`）、`takes_chosen_targets`（从 `view.py` 搬来） |
| `combat/availability.py` | 阶梯新增一档：盟友在治疗之后、敌人在武器攻击之前；`_area_spell_options` / `_safe_area_candidates` / `area_placements` |
| `combat/view.py` | `chosen_subject` 改读 `targeting.takes_chosen_targets`（判据只剩一份） |
| `combat/hosted_choices.py` | `cast_spell` 枚举从"目标 × 环阶"改为"候选落点 × 环阶"；**没有**落点自由度的法术（非区域 / 点名型 / 自源形状）仍退回按目标，`[]`（有自由度但没有安全点）时一个选项都不给 |

**一条与需求原文的偏差（必须先看这一条）**

需求说的是"AI 敌人/盟友"，但**敌人今天没有法术通道**：`view` 给 enemy 的视图恒为
`spell_refs: []`、`slots: {}`，statblock 里也没有可读的法术字段。也就是说，这一档今天真正的
消费者是 **companion 与 AI 托管 PC**；敌人一旦获得 statblock 法术通道，会从同一个
`_automatic_area_spell` 走同一套候选，不需要第二套代码。这不是省略，是前置条件不存在——
`tests/test_ai_combat_choices.py` 等 63 条既有用例全过，也正是因为敌人路径完全没变。

**两处判断**

1. **排序把 `safe` 放在收益之前**：键是 `(not safe, -hits, distance, x, y)`。写集成用例时
   先按"米拉站在 (2,2) 应该选最近的格心"断言，实测选的是更远的 `(6.5, 5.5)`——因为
   `(5.5, 5.5)` 那个圈把她自己罩住了。测试写错，代码是对的，这正好是这条排序键存在的理由：
   先排除自伤，再谈命中数。
2. **`takes_chosen_targets` 搬到 `targeting` 而不是复制**：view 用它决定要不要点名，AI 用它
   决定"这个法术有没有落点自由度"。两份实现会在"哪些法术属于这一类"上先分叉，而分叉的表现
   是卡片要求点名、AI 却在给它找落点。
3. **选中的候选在返回前过一遍 `_validate`**：候选表只知道几何，不知道行动预算与射程。只剩
   `attacks_remaining` 时施法会被拒，而**一个被拒的自动意图会让整轮自动化回滚**
   （`advance_automatic_intents` 抛 `ValueError`）。这条是我自己写完才想起来的：第一版直接
   `return intent`，`test_no_action_means_no_aoe_even_with_attacks_left` 就是为它补的。
4. **托管席位在"没有安全落点"时不退回按目标施法**（`area_placements` 返回 `[]` 而非 `None`）。
   第一版写的是"空清单 → 退回枚举目标"，那等于把安全判定绕过去：目标会让原点回落到锚点，
   圈照样罩住旁边的队友，而且这条路不经过 `choose_area_candidate`。现在三种返回值各有含义：
   `None` = 这个法术没有落点自由度（非区域 / `subject: chosen` / 锥线 / theater），照旧按目标；
   `[]` = 有落点自由度但没有安全点，**一个选项都不给**；非空 = 只在这些点里挑。

**门禁**

- `tests/rulesets/test_dnd2024_geo_targeting.py`：7 passed（候选、两档、自伤淘汰、门槛、theater/
  face/锥线、混合体型吸附、确定性顺序）。
- `tests/rulesets/test_dnd2024_ai_area_targeting.py`：7 passed（同伴在两敌之间放火球、结算只
  命中两敌、同伴站在圈里则不施放且落到下一档、宿主选项清单里没有罩住自己的点、无安全点则清单
  为空、没有 action 时不吃 AOE、睡眠术返回 `None` 而不是空清单）。
- 行数：`availability.py` 1556 → 1591（当时 1590 行，末行无换行），登记为已知热点；
  棘轮口径是"记录值 + 100 行缓冲"（`FILE_SIZE_SLACK_LINES`），所以上界是 **1691**，
  不是 1600。**下一片动它之前仍应先拆**——这里写下的"只剩 10 行"是当时按错误口径算的，
  见 §9。

**两处只有跑架构门禁才现形的东西**

- `availability.py` 从 1458 涨到 **1591，首次越过 1500 行的热点阈值**。它此前不在
  `file_size_baseline.py` 里，所以 1556 行时也不报；越过阈值才报"new hotspot"。已登记 1591
  并注明"拆自动阶梯是后续片"——这一片只把 `targeting`（候选与选择）抽了出去，阶梯本体仍留在
  原处。
- 新模块落进了 dnd2024 combat 包那个**既有**的大 SCC（`combat/__init__` 聚合所有子模块）。
  环 allowlist 要把 `combat.targeting` 加进那个集合。它同时触发 "import cycle" 与
  "stale import cycle allowlist entry" 两条报错，读起来像"新写了循环依赖"，其实只是成员表
  需要跟着改。

**未决**

- `hosted_intent_choices` 没有端到端用例：它要求一张"AI 托管且带 3 环区域法术"的角色卡，而
  现有 preset 都不带。已覆盖的是它的数据源 `area_placements` 与枚举逻辑本身；缺的是"模型真的
  从那批选项里挑中一个 `area_origin` 并能结算"的那一条。
- `hosted_intent_choices` 的 `limit=48` 现在可能被落点选项吃掉：一个法术最多产生
  `N + N(N-1)/2` 个候选，敌人数一多，排在前面的法术就会把配额用尽，后面的选项根本没机会出现。
  第一版接受（选项越往后越不可能被选中），但这是一条会随敌人数量恶化的上限。
- 敌人法术通道（statblock → `spell_refs`/`slots`）仍是缺口，属 S0-MM 系列，不在本片。

## 9. 独立全量审核（2026-12-05）

三名只读审阅者并行：**后端几何与预览**、**前端落点与预览**、**测试/文档/门禁**。范围是
整片 17 个提交、37 个文件（+3503/−74），不是最后三个提交。审核前门禁全绿：
`ruff` / `mypy(157)` / `audit_architecture` / `tests/architecture`（202）/ 相关后端用例 /
`vitest` 62 / `vue-tsc -b --force`。**全绿仍然漏了七条**，下面按改与不改分开记。

### 9.1 改掉的

| 结论 | 事实 | 改法 |
|---|---|---|
| **S1 远程预览写收据** | `RemoteRulesetRuntimeAdapter.resolve_intent` 用客户端 `intent_id` 当 `request_id` 写 receipt，并落 `ledger_path`。预览走同一条：一次真实施放只要复用同一个 id 就命中收据，**重放预览在副本上定种算出来的批次**（那些骰不是这局的）；dry run 还往磁盘写账 | 新增 `preview_intent`（`receipt=False`）+ `RuntimeProbeClient.call_sync(receipt=)`：不查账、不记账、一次性 id。用例 `test_a_remote_preview_leaves_no_receipt_and_no_ledger_entry` |
| **S2 自源形状被当成"有自由度"** | `_area_spell_options` / `area_placements` 只排除锥/线，漏了 `origin_mode: face`（雷鸣波）。`area_candidates` 对 face 返回 `[]`，于是 `area_placements` 返回 `[]`——契约上读作"有落点自由度但没有安全点"，实际是"根本没有落点自由度"。**今天的可观察后果为零**（贴面立方带 `target_ids` 会被 `validation_spells` 拒，托管清单本来也给不出它），但三态被读错一次，下个消费者就会把"该点名"读成"没得选" | 判据改成 `anchored_on_target`（唯一一份），face/self/锥/线一律 `None`。用例 `test_a_face_cube_reports_no_placement_freedom` |
| **S2 判据其实有两份** | `targeting` 自建 `_SHAPES_NEEDING_A_DIRECTION` / `_SELF_ORIGIN_MODES`，与 `anchored_on_target` 同义——§8.7 第 2 条写的是"判据只剩一份" | 删表改 import；`anchored_on_target` 参数放宽到 `Mapping`，让 `Mapping` 形态的 `effect` 也能直接问 |
| **S2 尸体永久否决落点** | `area_sides` 把所有同侧生物都算友方，包括已经 `dead` 的：一个死在圈里的同伴会让每个覆盖它的候选永久 unsafe，整场战斗不再放 AOE，且没有报错。**注意**：审阅者的第一版建议是"排除 `hp == 0`"，那是错的——0 HP 的同伴还在死亡豁免里，圈够到他就是一次失败，必须继续算友方。正确的判据是 `dead` 条件 | 只排除 `is_dead`；0 HP 的濒死同伴仍算友方。用例 `test_a_dead_body_is_on_neither_side_but_a_downed_ally_still_counts`、`test_a_downed_ally_in_the_template_still_cancels_the_cast`、`test_a_dead_body_in_the_template_does_not_cancel_the_cast` |
| **S2 预览会把施法者圈进去** | `check.resolved{kind: attack}` 的 `actor_id` 是**攻击者**，`target_id` 才是防御者；`_affected_actor` 对所有检定都读 `actor_id` | 改成"有 `target_id` 就用它，否则 `actor_id`"——按字段问，不按 kind 分支（分支会被耦合基线判成新的 kind 判据）。用例 `test_an_attack_check_names_the_defender_not_the_attacker` |
| **S2 版本快照在 await 之后** | 返回的 `version` 是 `await _viewer_result` 之后才从活实例读的；这局在这期间推进一版，客户端的漂移校验就被绕过 | fork 时快照（远程分支在锁内），返回快照值 |
| **S2 前端在途答案复活金环** | `useSpellPreview` 的序号只在"排新请求"时自增；`payload → null` / `enabled → false` 的早退不递增，在途答案回来时仍算最新 → 卡面已关/正在写入，金色环照样画回来 | 每次 watch 触发即 `++sequence`。用例 +2（关卡面、写入中） |
| **S3 缺格位炸掉整轮** | `spatial.position_of` 缺格位抛 `SpatialError`，从 `_safe_area_candidates` 穿出，`_validate` 的 try 兜不住，`next_automatic_intent` 一路抛到自动化 | `_safe_area_candidates` 兜住 `SpatialError` → `[]`（这一档跳过），`logger.warning` 留痕 |

### 9.2 没改的，理由

| 结论 | 为什么不改 |
|---|---|
| 远程运行时没有 `project_intent_result`，`_viewer_result` 原样返回 → 非 GM 预览可能拿到 GM-only 批次 | **不是本片引入**：写路径走的是同一个 `_viewer_result`，远程写路径今天也这样。预览不该比写路径更严；补它要给远程协议加一个 operation，单独一片 |
| `[]` 还表示"敌对不足 2" | 是 §8.3 的门槛，不是缺陷；docstring 原文只说"没有安全落点"，已补。托管席位因此拿不到"打单体"的区域选项——这是"敌我同一套"的直接后果，要改先改决策 |
| `dnd2024.position.changed` / `condition.removed` / 非 hp 的 `resource.changed` 不进名单 | 被推动的生物已被同批的豁免事件点名；另两种不是"被这次施放够到"。加进去只会更宽，不会更准 |
| `hosted_choices` 的 `limit=48` 可能被落点选项吃满 | §8.7 已登记未决；改配额要先有端到端用例 |
| 落点层一次渲染 100 个 `tabindex="0"` 格，且父 `svg role="img"` 会屏蔽子元素 | 棋盘级无障碍改造，§7.4 已登记"不在本片" |
| **贴面立方（雷鸣波）在托管清单里连一个选项都没有**：`area_placements` 返回 `[]`（契约上读作"有落点自由度但没有安全点"），托管席位于是看不到它 | 本片只修三态判据（S2），没把朝向做成候选：`area_candidates` 的角族、`availability` 的门槛、`hosted_choices` 的键名是 S0-GEO5 的事。**注意原文写"贴面立方今天没有任何可用入口"是错的**——玩家侧一直在（见 §9.3） |
| `PREVIEW_UNSUPPORTED` 等错误码没有中文映射 | 从 UI 当前不可达（预览只对落点型法术发起，服务端对它们是接受的）；漏译先记着 |

### 9.3 文档的事实错误（顺带改掉）

- §8.5 与 §8.7 都写"棘轮上限 1600 / 只剩 10 行"：真实口径是**记录值 + 100 行**
  （`FILE_SIZE_SLACK_LINES`），`availability.py` 登记 1591 → 上界 1691。
- §8.7 表里"无安全落点时退回按目标"与同节判断 4（`[]` 时一个选项都不给）自相矛盾——表行是第一版遗留。
- §1 步 3 的验收写"事件集合相等"，实际用例（也只能）比"被点名的 actor 集合"：骰面本就不同。
- `area_placements` 的 docstring 原写"`[]` = 没有安全落点"，漏了"敌对不足 2"。
- 面板 `1867/1870` 这条是对的：基线 1770 + 100 缓冲，仍只剩 3 行。
- **§9.2 原写"贴面立方（雷鸣波）今天没有任何可用入口"，这是错的。** 玩家侧一直在：
  `Dnd2024CombatPanel.facingDegrees()` 把"点一个生物"翻成 `direction_deg`，
  `buildCastPayload` 对 `origin_mode: face` 只发角度不发目标，`Dnd2024CombatPanel.test.ts:401`
  就在断言 `direction_deg: 45`。丢它的只有**托管清单**（`area_placements` 返回 `[]`）。
  真正写"没有任何入口"会让下一个人以为要重造一条路，所以随 S0-GEO5 一并更正
  （`S0GEO5_CONE_LINE_AIM_TASK_SPEC_2026-12-05.md` §0）。

### 9.4 补的回归网（§8.4 缺的那两条 + 一条没网的 S2）

- `test_the_ai_placement_resolves_exactly_like_a_player_at_the_same_point`：AI 的落点与玩家在同一坐标逐条相同（"同链"原来只由"命中两个哥布林"间接证明）。
- 拒绝路径从 `type != "cast_spell"` 收紧为具体动作（`attack` / `dodge`）：原断言在"回落成 move/dodge/end_turn"时照样绿。
- `test_a_preview_goes_through_the_seat_gate_like_a_write`：§7.4 的 S2 修法（判定窗口拒绝）原来没有用例，回归时不会红。

### 9.5 门禁（这一轮，2026-12-05）

- `ruff check`（改动文件逐个）→ All checks passed；`mypy` → **157 files, no issues**。
- `scripts/audit_architecture.py` → 845 modules / 3698 local imports，OK；`tests/architecture` → **202 passed**（339s）。
- `tests/rulesets/test_dnd2024_geo_targeting.py` + `test_dnd2024_ai_area_targeting.py` → 19 passed；
  `tests/test_ai_combat_choices.py` → 30 passed；`tests/test_remote_ruleset_adapter.py` → 32 passed；
  `geo_settlement` 的预览/名单子集 → 8 passed。
- 前端 `tests/SpellPreview.test.ts` → 9 passed；`vue-tsc -b --force` 通过。

### 9.6 两条教训

1. **"判据只剩一份"是句容易写、难做到的话。** §8.7 写下它的时候，`targeting.py` 里正摆着
   第二份形状表；两名审阅者各自独立指到同一处。以后在任务书写"只有一个实现"时，应同时
   写出**唯一那份的路径**，否则它只是一句愿望。
2. **门禁全绿不等于路径都被走过。** 这一轮漏的七条里，六条是"某条路径不在任何人写的用例里"
   （远程预览、face 法术、尸体友军、攻击检定、早退作废、版本快照），一条是"文档里的数字没人
   复核"。审核的价值不在多跑一遍测试，而在跑那些**没有用例覆盖的路径**。
3. **审阅意见本身也要过一遍规则。** "0 HP 的同伴不该算友方"听起来很顺（打不着了嘛），但
   它会让 AI 心安理得地把火球丢在濒死的队友身上。正确的线是 `dead` 条件，不是 `hp`。三名
   审阅者给的是**线索**不是判决：每条都要落到"玩家看到这一幕会怎么说"。已在 §9.1 那一行
   里把这个反例写下来，免得下一个人再"顺手优化"一次。
