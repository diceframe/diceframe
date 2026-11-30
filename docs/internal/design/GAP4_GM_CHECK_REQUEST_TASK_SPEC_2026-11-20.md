# GAP-4 任务书：GM 发起检定要求（向玩家呈现“掷这个”）

> 对应 `GAP_REGISTER.md` 的 GAP-4。状态：**已交付**（A 片：`manual_rolls` 的 `check` 块 +
> 规则集结算 hook + 人类 GM 面板；B 片：全局 `request_ability_check` 工具，2026-11-25）。
> 交付细节、与本文的偏差、以及需要记住的两个坑见 §7。

## 1. 执行纪律与范围锁定

1. 只做“GM 向玩家发出一个检定要求，玩家用**自己角色的真实修正**掷并回填结果”这一条链路；不做完整技能检定系统。
2. 检定结果由服务端权威结算（掷骰 + 加值 + 与 DC 比较）；GM 填 DC 与说明，**不填结果**，客户端不能提交 total。
3. **以现有资源为基础**：扩展 `manual_rolls` 的 `purpose=check`，不新开并行系统；复用现有“待投掷 → 掷 → 完成”交互。
4. 不实现：对抗比较、群体豁免、优势/劣势来源、启发点重掷、GM 之外的角色发起。
5. **结算归规则集**：GM 发起的检定转发给运行时 `resolve_ability_check`；不在通用服务里写 D&D 数学，也不在 combat 里另抽 `_skill_check_events`。

### 1.1 两个发起者，同一能力（2026-11-21 追加）

发起检定的主体有两个，能力必须一致：

- **人类 GM**：现在就能做。入口已经存在（`manual_rolls.create` 是 GM-only），缺的是"接角色真实修正"而不是"新建入口"。
- **AI GM**：同一能力必须以 tool 形式给它，依赖 agent 规则作用域（Issue #827）。

现状核查（2026-11-21）：**玩家自己**已有一条通用检定管道（`check_request_for_action` →
`engine/checks.py::build_check_request` → `roll_check_request`），带技能/属性；GM 只能发裸公式掷骰；
AI GM 没有任何通道。所以本片的缺口是"GM 侧的发起接真实修正"，不是从零建检定系统。

切片：

- **A（已合）**：`manual_rolls` 支持 `ability`/`skill` + DC，结算交给**规则集运行时**；人类 GM UI 加下拉。
- **B（#827 已落地，可开工）**：AI GM 用 tool 发起，复用 A 的服务端结算路径。
  落点已定（§4.8）：**全局 `games` 域工具 `request_ability_check`**，不是规则集工具——G4 没有对应意图，
  工具直接调 `manual_rolls.create`，能力声明由 §4.7 的 hook 承担。

## 2. 官方英文关键原文（SRD 5.2）

Ability Check：`d20 + ability modifier`，加熟练（若熟练对应技能）与其它加值；DC 由 DM 设定（Typical Difficulty: Very Easy 5 / Easy 10 / Medium 15 / Hard 20 / Very Hard 25 / Nearly Impossible 30）。技能清单见 Ability Checks 条目。

## 3. 已核实的定点代码事实

| 事实 | 证据 |
|---|---|
| 已有“GM 发起 → 玩家掷 → 完成”的完整交互 | `frontend-v2/src/features/play/manual-rolls/ManualRollsPanel.vue`：composer（label/formula/purpose/target/comparison/visibility/targets）+ `pendingForActor` 待投掷列表 + `resolve()` |
| 手动掷骰是裸公式，不接角色修正 | 上面 composer 的 `formula`（如 `d20+2`）由 GM 手填；无技能/属性下拉 |
| 手动掷骰服务端已支持 check/contest/free 与 target/comparison | `src/webui/services/manual_rolls.py::create` / `resolve`（`target`、`comparison`、`purpose`） |
| 玩家发起的检定通道 DC 取全局难度，无 GM 指定 | `GAP_REGISTER.md` GAP-4 引 `game_controls.py::check_request_for_action` 只接受 `text`，DC 取 `game_config.difficulty` |
| 技能检定系统是占位符 | GAP_REGISTER GAP-2：`combat/resolution.py::_hide_events` 用 `DC = 10 + 存活敌人最高感知豁免` 冒充被动察觉 |
| 战斗内无通用技能检定原语 | GAP_REGISTER GAP-3：`INTENT_TYPES` 无 `ability_check`；`check.resolved/ability_check` 只在 dispel 等处内联 |
| 属性修正函数已存在 | `src/rulesets/dnd2024/character/builder.py::ability_modifier`（战斗层广泛使用） |
| 技能熟练存在于内容（背景/职业）与角色卡 | `templates/rulesets/dnd2024_srd/content/backgrounds/*.json`、`classes/*.json` 的 `skill` 熟练引用 |

## 3.5 逐层现状（从数据到前端）

| 层 | 现状 | 本片要补 |
|---|---|---|
| 1 数据源 | 技能**已建模**：`content/skills/*.json` 各带 `ability_ref`；熟练来自背景/职业 ✅ | 无（skill→ability 映射已有） |
| 2 掷骰原语 | `dice_rng.roll` + `ability_modifier` ✅ | 无 |
| 3 检定结算原语 | `Dnd2024Runtime.resolve_ability_check`：读 `skill_values`，对 DC 判成败 ✅ A 片已合 | 无（combat 侧通用原语仍缺，见 §4.4） |
| 4 意图 | 无 `ability_check` / `gm_check_request` | **不新开意图**：B 片用全局工具直接调 `manual_rolls.create`（§4.8） |
| 5 校验 | `_validated_check`（ability/skill 二选一、DC 1–100）+ runtime 校验词表 ✅ | 无 |
| 6 结算 | `check.resolved` 在 `_reduce_event` 里**早退**（no-op），纯投影事件 ✅ 够用 | 无 |
| 7 投影 | `ManualRollsPanel` 的 pending → resolve 全有 ✅ | 无 |
| 8 服务 | `manual_rolls` 的 `check` 块 + `resolve_check` 转发 ✅ A 片已合 | `create_manual_roll` seam（B 片，§4.8） |
| 9 前端 | 属性/技能下拉（`checkOptions.ts`）✅ | 无 |
| 10 locale | manual-rolls 文案已有 ✅ | 少量新增 |

**根在第 3 层，A 片已补上**：`Dnd2024Runtime.resolve_ability_check` 就是那个「掷 → 加值 → 与 DC 比」的原语。
combat 内部的通用检定原语（GAP-3）仍然缺，但那属于「战斗内花动作掷技能」，与本片的「GM 向玩家要一次检定」是两条线（§4.4）。

## 4. 精确行为与数据契约

### 4.1 GM 填写什么

- **目标玩家**：一个到多个（复用 `target_uids`，每人独立结算）。
- **检定类型**：属性（str/dex/con/int/wis/cha）或**技能**（perception/stealth/sleight of hand…）。技能走 `content/skills/*.json` 的 `ability_ref` 映射到属性；是否加熟练由角色熟练决定。
- **DC**：整数 1–30，附“简单/普通/困难”等难度提示（纯展示）。
- **说明**：一段文字（“你面前有一把锁”），进玩家卡片标题。
- **比较方向**：默认“≥ DC 成功”；CoC 类规则“≤ 成功”由运行时比较逻辑决定（复用 manual_rolls 的 `comparison` 思路）。
- **可见性**：全队可见 / 仅目标可见。

### 4.2 玩家看到什么

- 收到一条**待处理的检定要求卡片**：说明 + 检定类型 + DC + 一个“掷”按钮（目标玩家才可见按钮）。
- 点“掷”→ 服务端用该角色真实修正掷 d20 → 回填“总值 / 自然骰 / 修正 / 成败”。
- **点一下即掷**（GM 已设 DC，玩家只确认“我要掷”），不弹全屏、不打断，落在既有 pending 列表里；GM 可撤销。
- **代投**：目标为 AI 席位时由 AI 自动掷；away 玩家由 GM 代投，卡片上标出。

### 4.3 服务端结算

- **扩展 `manual_rolls` 的 `purpose=check`**：把 `formula` 换成 `ability` / `skill`，其余字段（label / target / comparison / visibility / target_uids）复用。
- 结算：`d20 + ability_modifier(abilities[ability]) + (熟练该技能时 proficiency_bonus(level) : 0)`，与 `dc` 比较出 verdict；发 `check.resolved{kind: ability_check, ability?, skill?, source: gm, dc, total, natural, modifier, proficiency, success}`。
- **复用已有熟练加值**：`src/rulesets/dnd2024/character/primitives.py::proficiency_bonus(level)`（`2 + (level-1)//4`）已存在，不新造映射。
- **不做**：优势/劣势来源、启发点重掷（可选后续）。

### 4.4 与 GAP-3 的关系

- 原判断是"本片 = GAP-3 落地"。2026-11-21 复核后修正：**通用检定管道已存在**（`engine/checks.py`：`build_check_request` / `roll_check_request`，玩家行动 → 意图词表 → 技能/属性 → 掷骰），本片不必重造。
- 但那条管道只服务"玩家自己发起"，且**修正在规则侧**。所以本片做的是：`manual_rolls` 把 GM 发起的检定**转发给规则集运行时**结算（§4.7），而不是在通用服务里写 D&D 数学。
- combat 侧仍缺可复用原语（GAP-3 仍成立），但那属于战斗内技能检定，与本片的"GM 向玩家要一次检定"是两条线；本片不碰 combat 的 `_skill_check_events`。

### 4.5 复用与不重复

- 呈现层复用 `ManualRollsPanel` 的 pending 列表与卡片，不新造组件；仅把“GM 填公式”替换为“GM 填属性 + DC”。

### 4.6 已定决策（2026-11-20）

| # | 决策 | 结论 |
|---|---|---|
| 1 | 承载方式 | **扩展 manual_rolls 的 `purpose=check`**（把 formula 换成 ability/skill），不新开意图/并行系统 |
| 2 | GAP-3 | **不并入**（2026-11-21 修正初稿）：通用检定管道已存在，本片只做 GM 侧发起；combat 内的 `_skill_check_events` 仍缺，另片（与第 11 条一致） |
| 3 | 技能 | **做技能**：复用 `content/skills` 的 `ability_ref` + 已有的 `proficiency_bonus(level)` |
| 4 | 多目标 | 首版支持，复用 `target_uids`，每人独立结算 |
| 5 | 玩家交互 | 点一下即掷（GM 已设 DC） |
| 6 | 代投 | AI 席位自动掷，away 玩家由 GM 代投 |
| 7 | AI 上下文 | 结果进 AI 上下文，只进数值事实 |
| 8 | 结果驱动状态 | 不做（`check.resolved` 保持 no-op，属冒险条件系统，另片） |
| 9 | 双发起者 | 人类 GM 与 AI GM 能力一致；A 片做人类 GM（已合），B 片做 AI GM 工具（#827 已落地） |
| 10 | 结算归属 | 数学在规则集运行时（`resolve_ability_check`），通用服务只转发 |
| 11 | 复用既有管道 | 不再新抽 `_skill_check_events` 到 combat；GM 发起走 manual_rolls + runtime hook |
| 12 | 工具落点（2026-11-25 定） | **全局 `games` 域 `request_ability_check`**，不是规则集工具。判据：工具体里没有一行只有 dnd2024 成立——差异全在 `resolve_ability_check` 后面。见 §4.8 |
| 13 | 工具的词表 | `ability` / `skill` 不进 schema 的 enum，合法集合由 runtime 现答；否则等于在 `games` 域里塞 dnd2024 的技能表 |
| 14 | 工具的权限 | GM-only 在 handler 里判，但**不能用 `gm_instance`**：它的第一道与门读 `viewer.is_gm`，而那个 viewer 由 `owner_authenticated=True` 构造，任何已认证 owner 都是 `kind="gm"`，实际永远放行（GAP-44）。B 片用 `is_game_gm(game, owner)` 直接判 |

### 4.7 运行时结算契约（2026-11-21 追加）

通用服务不认 D&D：`manual_rolls` 只负责"存请求 / 转发 / 存结果"，数学在规则集。

- 请求形状：`manual_rolls` 的 `check` 块 `{ability?, skill?, dc}`；`purpose` 必为 `check`；`ability` 与 `skill` 至少一个。
- 结算 hook（可选能力，规则集不实现就没有这个能力）：
  `runtime.resolve_ability_check(instance, uid, check) -> {rolls, natural, modifier, ability, skill, total, dc, success}`
  ——`manual_rolls.resolve` 只硬性要求 `total`，并用返回的 `success` 作结论；它**不拿 `total` 与 `dc` 重算**。
  方向（≥ 还是 ≤）归规则集，服务层不判。
- D&D 实现：`skill` → 直接读角色卡派生的 `ruleset_character.proficiencies.skill_values[skill]`
  （派生时已含属性、熟练与专精，运行时**不再重算** `proficiency_bonus`）；只给 `ability` 时退回 `ability_modifier(abilities[ability])`。
- 缺 hook 的规则集：`manual_rolls` 明确拒绝"该规则不支持技能/属性检定"，不静默退化成裸公式。

### 4.8 AI GM 工具的落点（2026-11-25 定稿：全局 `games` 域）

**与 G16 不同构：G4 没有对应意图。** 人类 GM 的路径是 `webui/services/manual_rolls.py::create` —— 一个全局服务，写的是 `engine/modules/checks.py` 的 `manual_roll_requests` 状态，规则集只提供数学（§4.7 的 hook）。`submit_ruleset_intent` 走的是运行时 `prepare_intent_submission` → 意图词表 → 事件重放，**manual_rolls 不在这条管线上**。所以 G16 那种「工具只把参数翻成意图」的写法在这里不成立，工具必须直接调服务。

#### 判据

> **工具的实现体里，有没有一行是只有某个规则集才成立的？**

| | 工具要实现什么 | 有规则集专属的一行吗 | 落点 |
|---|---|---|---|
| G16 `set_condition` | 把字段交给 `gm_condition` 意图 | **有**。该意图只有 dnd2024 注册，CoC 里没有东西可提交 | 规则集域 `ruleset-<slug>` |
| G4 `request_ability_check` | 把 `{game_key, run_id, ability\|skill, dc, target_uids, label, visibility}` 交给 `manual_rolls.create` | **没有**。掷什么骰、加什么、怎么判，全在 §4.7 的 hook 后面 | **全局 `games` 域** |

#### 结论

- **落 `games` 域**，`effect="write"`，`mutation=True` + guard（run_id + 回合 + 目标集合），沿用 `submit_ruleset_intent` 那一套授权模型（`mode=routine` 要确认，`mode=task` 直接执行）。
- **GM-only 在 handler 里判，但不用 `gm_instance`**。那一道门的第一分支读的是「全见投影」：`viewer_for` 以 `owner_authenticated=True` 构造，`resolve_viewer` 对任何非空 uid 都返回 `kind="gm"`，所以 `not viewer.is_gm` 恒为 False，与门永远放行（GAP-44 的证据）。新工具直接 `is_game_gm(game, owner)`，前置回 `GM_ONLY`。工具清单对玩家可见、调用被拒——这是既有形态，不是本片引入的。
- **新 seam**：`GameplayToolDependencies.create_manual_roll`（转发 `manual_rolls.create`）+ `check_options`（问规则集：这个角色能做哪些属性/技能检定）。装配在 `api.py`，不经 `RulesetToolDependencies`。

#### 被否掉的替代方案

**规则集工具（`RulesetToolDependencies.create_manual_roll`）**：CoC 落地时要在自己的域里再抄一份**逐行相同**的 adapter——工具体里没有一行随规则集变化，抄的是纯重复。规则集域应该是「这个规则集提供了某个能力」的声明，而 G4 的能力声明已经由 §4.7 的 hook 表达了（缺 hook 就拒绝）。两处声明同一件事，只会在新增规则集时漂移。

#### 三条约束

1. **词表不进 schema。** `ability` / `skill` 是自由字符串。把 6 属性 / 18 技能写进 schema，等于在 `games` 域里给 CoC 看 D&D 的技能表——比不提供工具更糟。
   但「合法集合由 runtime 现答」必须**在创建时就问**，不能等结算：`resolve_ability_check` 抛 `unknown skill: X` 的时刻是**玩家点「掷」**，那时待掷请求已经建好，玩家会看到一张掷不动的卡，GM 还得手动撤销。所以 B 片新增一个只读 hook `ability_check_options(instance, uid) -> {abilities, skills}`，工具在 `create` 之前用它校验并把清单回给模型。技能的集合直接取角色卡派生的 `proficiencies.skill_values` 的键——正是结算查的那张表，两边不会漂移。
2. **不造 `gm_check_request` 意图。** 代价是把「创建请求 + 持久化 + 可见性」整段搬进运行时，属于为统一而统一。
3. **已知代价，本片不治**：legacy 会话、玩家会话、未绑定对局的 play 页会话都会看见这个工具，调用被 handler 拒。fail closed，不是越权；治它需要「按 viewer 裁剪工具表」，那是 GAP-44 的范围，不塞进本片。

## 5. 改动文件白名单

- `src/webui/services/manual_rolls.py`（`check` 块 + 转发 `resolve_check`，不写规则数学）
- `src/webui/api.py`（装配 `resolve_check` → `runtime.resolve_ability_check`）
- `src/rulesets/dnd2024/runtime.py`（`resolve_ability_check`：读 `proficiencies.skill_values`，未知技能/属性拒绝）
- `frontend-v2/src/features/play/manual-rolls/ManualRollsPanel.vue`（属性/技能下拉、DC、提交 `check`）
- `frontend-v2/src/features/play/manual-rolls/checkOptions.ts`（新增：6 属性 + 18 技能的显示名）
- `frontend-v2/src/features/play/manual-rolls/types.ts`、`useManualRolls.ts`（`check` 类型与透传）
- `tests/rulesets/test_dnd2024_gm_check_request.py`（新增）
- `frontend-v2/tests/manualRolls.test.ts`（新增 2 条）

**B 片（AI GM 工具）另加**（落点已定，见 §4.8）：

- `src/webui/services/assistant_gameplay_tools.py`（新增 `request_ability_check`，域 `games`，handler 用 `is_game_gm` 判 GM，转发 `create_manual_roll`）
- `src/webui/api.py`（`GameplayToolDependencies.create_manual_roll=...` / `check_options=...`）
- `src/rulesets/dnd2024/runtime.py`（新增 `ability_check_options`：属性 + 可由该角色检定的技能）
- `tests/test_assistant_gameplay_tools.py`（工具层：域、schema 无词表、GM 之外被拒、错 id 回清单且不建请求、无 hook 时拒绝）
- `tests/rulesets/test_dnd2024_gm_check_request.py`（同一条 `create`/`resolve` 的端到端，含词表一致性）

## 6. 编号测试矩阵

| # | 断言 |
|---|---|
| 1 | GM 发起属性检定 → 目标玩家收到 pending，其它玩家（若 party 可见）只读、不可掷 |
| 2 | 目标玩家掷属性 → 结果 = `d20 + 属性修正`，与 DC 比较出成败 |
| 3 | 目标玩家掷技能 → 熟练时结果 = `d20 + 属性修正 + PB`；不熟练时不含 PB |
| 4 | DC 非法（<1 / >100 / 非整数）→ 拒绝（服务契约 1–100；D&D 的 5–30 只是典型值） |
| 5 | ability/skill 非法（不在 6 属性 / 技能表内）→ 拒绝 |
| 6 | 目标不存在 / 非玩家 → 拒绝 |
| 7 | 客户端伪造 total / 掷骰结果 → 服务端忽略，重新权威结算 |
| 8 | 重放同一请求 → 结果一致，不重复掷骰 |
| 9 | CoC 类“≤ DC 成功”的比较方向按运行时规则正确（若实现） |
| 10 | 多目标：每人独立结算，结果各自回填 |
| 11 | 技能检定加熟练 PB；不熟练不加；熟练加值来自角色卡派生的 `proficiencies.skill_values` |
| 12 | 规则集没有 `resolve_ability_check` → 明确拒绝，不退化成裸公式 |
| 13 | CoC 等 d100 规则不受影响（不实现 hook 即可） |
| 14 | 工具落全局 `games` 域：D&D 与其它规则集的会话都能看见它（不被 `ruleset-*` 作用域过滤） |
| 15 | GM 之外调用 → 被拒，且不留下任何 `manual_roll_requests` |
| 16 | runtime 没有 `resolve_ability_check` → 创建期就拒绝（`check_options` 回 `None`），文案与人类路径一致，不退化成裸公式 |
| 17 | 工具走的是同一条 `manual_rolls.create`：产出的是待掷请求（pending），不是当场结算 |
| 18 | `ability` / `skill` 非法 → 错误由 runtime 给出（`unknown skill: X` / `ability must be one of ...`）；工具 schema 里没有 enum 词表 |

## 7. 交付状态（2026-11-25）

### 7.1 B 片实际交付

| 项 | 落点 |
|---|---|
| 工具 `request_ability_check` | `src/webui/services/assistant_gameplay_tools.py`：域 `games`，schema 无词表，handler 依次做 GM → 目标 → 词表 → 转发 `create` |
| GM 判定 | `is_game_gm(game, owner)`，**没有用 `gm_instance`**（理由见 §7.2 第 1 条） |
| 词表 | `Dnd2024Runtime.ability_check_options()`：6 属性 + 角色卡派生的 `proficiencies.skill_values` 的键；工具在 `create` 之前校验，错 id 回清单 |
| seam | `GameplayToolDependencies.create_manual_roll`（转发 `manual_rolls.create`）/ `check_options`，装配在 `api.py` |
| 测试 | `tests/test_assistant_gameplay_tools.py`（12 条新增：域与 schema、待掷请求、GM 之外、错 id 回清单、参数二选一、不支持检定、无词表降级、角色卡未就绪、目标清单、旧 run、守卫）+ `tests/rulesets/test_dnd2024_gm_check_request.py`（5 条新增，含真实 `create`/`resolve` 的端到端与裸属性检定） |

### 7.2 与本文的偏差

1. **没有用 `gm_instance`**（§4.8 原文要求）。它先看 `viewer.is_gm`，而 `viewer_for` 以 `owner_authenticated=True` 构造、`resolve_viewer` 对任何非空 uid 都返回 `kind="gm"`——那道与门恒放行。新工具直接 `is_game_gm(game, owner)`。同一根因的其余 11 处仍待治（GAP-44）。
2. **新增 `ability_check_options` hook**。本文只写"合法集合由 runtime 现答"，但 `resolve_ability_check` 的拒绝发生在**玩家点掷**，那时请求已建好、玩家看到一张掷不动的卡。所以校验前移到 `create` 之前。
3. **`check_options` 是三态，不是"有没有词表"两态**：`None` = 本规则不支持检定（`resolve_ability_check` 不存在，工具拒绝）；`{}` = 能检定但没声明词表（跳过预检，交给服务/结算）；否则按它校验。用两态会有一条真实的坏路径：legacy / freeform 这两个 hook 都没有，而组合根上的 `resolve_check` 永远是同一个 callable（`_resolve_ruleset_check` 没 hook 时抛错），`manual_rolls.create` 的那道 `resolve_check is None` 守卫恒不成立——放过去就会留一条玩家点"掷"才炸的待掷请求。这也正是只实现 A 片结算 hook 的规则集不该失去 AI 通道的反面。
4. **DC 上限取服务契约的 100**（§4.1 的 30 是 D&D 典型难度）：工具在 `games` 域，不该把 D&D 的难度上界写死。schema 只写 1–100。
5. **`operation_id` 每次新生成**（与 `set_cover` 同形）。模型的重复调用会得到第二条待掷请求，而不是幂等复用旧的——"再掷一次"本身就是合法裁定。

### 7.3 一处已知缺口，本片不治

词表校验只在工具层。别的调用者（目前只有人类 UI 的属性/技能下拉）直接调 `manual_rolls.create` 时仍不校验词表；把校验放进 `create` 要给 `ManualRollDependencies` 加同一个 hook，属于改 A 片的共享服务，另开切片。

### 7.4 未做（按本文范围）

- 对抗比较、群体豁免、优势/劣势来源、启发点重掷
- 结果驱动状态（`check.resolved` 保持 no-op）
- 按 viewer 裁剪工具表（GAP-44）

### 7.5 独立审核后修正（同片）

| # | 问题 | 改法 |
|---|---|---|
| 1 | `check_options` 用 `None` 同时表达"不支持检定"和"没有词表"，于是 legacy / freeform 对局会建出一条永远 pending、玩家点掷才炸的请求 | 改成三态（`None` / `{}` / 词表）；不支持检定在创建期就拒绝 |
| 2 | `instructions` 里写了 `str/dex/con/int/wis/cha`、`perception/stealth/sleight_of_hand` 和 5–30 的难度梯——`games` 域工具又把 D&D 词表泄漏给别的规则集 | 全部删掉，改成"合法 id 由本局规则集决定，错一次会带清单回来" |
| 3 | 角色卡没建好时 hook 抛错，`request_check` 不捕获 → 整轮 agent 变成 `recovery_required` | 逐目标 try/except，回 `CHECK_OPTIONS_UNAVAILABLE` + `target_uid` |
| 4 | `target_uids` 的 `maxItems: 8` 比人类面板更严（面板不设上限） | 去掉上限，只留 `minItems: 1` |
| 5 | `UNKNOWN_ABILITY` 不带 `target_uid`（`UNKNOWN_SKILL` 带） | 补上 |
