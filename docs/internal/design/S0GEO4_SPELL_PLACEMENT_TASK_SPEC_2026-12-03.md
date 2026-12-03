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
| **G4-5** | P5 AI 对等 | **AI 与玩家同权**：`AutomaticIntentRuntime` 也可以发 `area_origin`，dry-run 只服务于 UI | 不定就会出现"玩家能放空地、AI 只会打人身上"。同一意图、同一校验，AI 要不要用由它的策略决定，引擎不设第二套 |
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
  响应里带 `"preview": true` 与 `expected_version`（供客户端确认版本没漂）。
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
- 玩家改落点/改法术 → 旧预览作废（按意图指纹去重，不做并发竞态）。
- 验收：**预览集合 == 真正施放后的事件集合**（同一条用例断言两个集合相等，不允许各自算）。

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
- AI 策略改进（G4-5 只保证"可以发"，不保证"会发"）。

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

（随 PR 补：偏差、未决、只看门禁才现形的缺陷。）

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
| `view.py` | 投影 `chosen_subject`（`_area_takes_chosen_targets`） |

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
预览（步 3）还没接，因此落点上的"会罩住谁"目前只有模板、没有名单。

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
