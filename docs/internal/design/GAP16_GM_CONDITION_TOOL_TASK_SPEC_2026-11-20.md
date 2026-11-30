# GAP-16 任务书：GM 裁定原语 —— 施加 / 移除状态效果

> 对应 `GAP_REGISTER.md` 的 GAP-16。状态：**已交付**（A 片：`gm_condition` 意图 + 校验 + 事件 +
> `ConditionAdjudicator.vue`，2026-11-24 合并；B 片：`set_condition` 规则集工具，2026-11-25）。
> 交付细节、与本文的偏差、以及两个只在门禁/真机路径才现形的缺陷见 §7。

## 1. 执行纪律与范围锁定

1. 只做“GM 施加 / 移除状态”这一条裁定原语；不做状态语义本身（语义由内容表 + `condition_flags` 解释）。
2. 意图必须走服务端权威：生成 `condition.applied` / `condition.removed` 事件，复用现有 reducer，不新开写路径。
3. GM 施加前**必须看到该状态的定义**（显示名 + 一段人类可读描述 + 它会带来什么机械效果）。没有定义的状态不允许在 GM 选择器里出现。
4. 不实现：状态的自动到期规则改动、战斗外持久化语义改动、任何 GM 之外的写入者、跨规则条件语义。
5. 状态 id 是内容表事实，不是前端写死的字符串。

## 2. 官方英文关键原文（SRD 5.2）

15 个 canonical 状态（`rules glossary` “Condition”）：Blinded、Charmed、Deafened、Exhausted（1–6 级）、Frightened、Grappled、Incapacitated、Invisible、Paralyzed、Petrified、Poisoned、Prone、Restrained、Stunned、Unconscious。每个都有一段规则定义；Exhaustion 是带等级的特殊态。

## 3. 已核实的定点代码事实

| 事实 | 证据 |
|---|---|
| 条件目录在战斗内容包里，21 条，混杂了引擎内部标记 | `templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json` 顶层键 `conditions`；样例含 `blessed` / `next_attack_advantage` / `dodging` / `faerie_fire` / `staggered` / `reckless` / `hamstrung` |
| 15 个 SRD 状态缺 7 个：blinded / deafened / exhausted / grappled / petrified / poisoned / restrained | 上面同一文件里这些 id 无命中 |
| 条件条目只有机械 flag，无描述/显示名/页码 | 例如 `prone -> {"attack_modes":[{"side":"actor","mode":"disadvantage"}]}`；`stunned -> {..., "implies_incapacitated":true, "auto_fail_saves":["str","dex"]}` |
| 机械语义由单一解释器聚合 | `src/rulesets/dnd2024/combat/check_modes.py::condition_flags(registry, conditions)` 返回 `incapacitated / speed_zero / speed_halved / auto_fail_saves / crit_on_hit_within_5` |
| 条件写入 / 移除的事件已存在，reducer 已处理 | `src/rulesets/dnd2024/combat/reducer.py` 的 `condition.applied` / `condition.removed` 分支；`condition.applied` 把除 `type/target_id/condition` 外的所有字段写进记录 |
| 条件的当前记录形状 = 事件的其余字段（source / duration / feature_id / expires…） | `reducer.py` 上述分支：`conditions[id] = {key: value for key,value in event.items() if key not in {...}}` |
| 战斗意图白名单里没有任何条件写入意图 | `src/rulesets/dnd2024/combat/primitives.py::INTENT_TYPES` 无 `apply_condition` / `remove_condition` / `gm_condition` |
| GM 指令解析只做数值修正 + 复活 | `src/webui/services/game_master.py::_parse_gm_resource_change` / `_parse_gm_revive_command` |
| actor view 已把 `conditions` 投影给 GM | `src/rulesets/dnd2024/combat/view.py`（`"conditions": deepcopy(...)`） |
| 条件显示名在 locale 里不存在 | `templates/rulesets/dnd2024_srd/locales/` 下 grep `poisoned` / `blinded` 无命中 |

## 3.5 逐层现状（从数据到前端）

| 层 | 现状 | 本片要补 |
|---|---|---|
| 1 数据源 | 21 条 `conditions` 混杂内部标记与玩家状态；缺 7 个 SRD 状态 | 分层 + 补 7 状态 + 定义字段 |
| 2 语义 | `condition_flags()` 只聚合 5 种 flag；`catalog.py` 另有校验用 key 白名单（`cannot_attack_source` / `cannot_approach_source` / `speed_modifier` / `initiative_advantage`）**未进解释器**，在别处 ad-hoc 读 | 至少给“定义展示”一个单一事实源；执行路径不动 |
| 3 意图 | `INTENT_TYPES` 无条件写入意图 | `gm_condition` |
| 4 校验 | 无 | 目标 / 白名单 / action / 幂等 |
| 5 结算 | 无 | 意图 → `condition.applied` / `condition.removed` |
| 6 reducer | 两类事件**已处理** ✅ | 无 |
| 7 投影 | actor view 已投影 `conditions`（当前**全公开**，无 GM-only 区分）✅ | 无 |
| 8 服务 | `game_master.py` 只解析数值修正 + 复活 | 条件解析入口 |
| 9 前端 | GmToolbar 无状态选择器 | 选择器 + 选中即展开定义 |
| 10 locale | 条件无显示名 / 描述 | 全部 |

**根在第 1、2 层**：不是缺意图，而是条件目录没有把“玩家可见状态”与“引擎内部标记”分开、语义散在三处。意图与 reducer 反倒是现成的。

## 4. 精确行为与数据契约

### 4.1 数据：状态元数据单一结构化源，效应与状态隔离

**方向（已定）**：状态效果属于规则书的一部分。它的元数据——**名称、描述文本、功能（机械效果）**——必须结构化收集到一处，供各处（GM 选择器、战斗面板、AI 助理查规则、内容审核）调用，不允许散落。

1. **单一结构化条件源**：`conditions` 目录里每条 = `{ id, name(走 locale), description(走 locale), source_ref(页码), effects(声明式机械 flag) }`。提供**一个统一读取入口**（如 `condition_definition(id)` / 把散落的 `condition_flags`、`catalog` 校验白名单、ad-hoc 读取收敛到 `condition_effects()`），各处只调这个入口拿名称/描述/效果。
   - “功能函数”在本仓的既有范式下是**声明式 flag**（`attack_modes` / `auto_fail_saves` / `implies_incapacitated` / `speed_zero` / `cannot_attack_source`…），由唯一解释器消费，**不写每条件的 Python 函数**。
2. **效应与状态隔离，且效应归入统一目录**：现有 21 条里由法术 / 职业特性 / 魔法物品制造的**类状态效应**（`blessed` / `faerie_fire` / `stoneskinned` / `blurred` / `dodging` / `poison_resistant` / `slowed_10` / `next_attack_advantage` / `next_attack_disadvantage` / `staggered` / `reckless` / `hamstrung` / `rage` …）**迁出 `conditions`**。
   - **归到一个 `effects` 目录管理**，抽象出**统一字段结构**（`id` / `kind` / 声明式机械 flag / 指向来源的引用），不按 spell / feature / item 各自散落——否则每个来源会长出不同的数据结构。
   - **描述文本不复制**：effect 的 `source_ref` 指向来源，展示时**引用来源的描述文本**。
   - **来源留在各自表里**（`spell_catalogs` / `class_feature_catalogs` / `items`）。
     反查**不写反向指针**：同一个关系在两处各存一份，只会在改名时漂移；改由
     `effects_for_source(source_ref)` 从效应目录派生，永远与 `source_ref` 一致。
   - 实现落地名：内容段用 `condition_effects`（顶层 `effects` 是 bundle 保留的
     实体效果数组，不能撞名）；效应条目必填 `source_ref`（`spell:` / `feature:` /
     `mastery:` / `action:`，逐个核实过来源）。
   - GM 选择器只认 `conditions`，绝不认 `effects`。
3. **补 7 个 SRD 状态**：`blinded` / `deafened` / `exhausted` / `grappled` / `petrified` / `poisoned` / `restrained`（flag 只写既有解释器能消费的那几种，不新增解释器）。
4. 由此，“GM 可施加”不再需要单独白名单键——干净的 `conditions` 目录**本身就是**白名单。
5. 描述/名称走 locale（canonical 只留 id 与 flag），与仓库“canonical identity 与 locale 分离”一致。
6. **时长策略**：每个状态声明 `gm_duration: "required" | "optional"`（缺省 `optional`）。首批 `required`：`stunned` / `blinded` / `prone`；其余 `optional`。这是内容事实，不是前端开关——工具与 UI 都读它。

### 4.2 意图

- 新增意图 `gm_condition`：`{actor_id, target_id, condition, action: "apply"|"remove", source: "gm", duration?, rounds?, note?}`。
- `apply`：校验 `condition` 在 `conditions` 目录内 → 发一条 `condition.applied`（`source="gm"`）。**重复施加 = 刷新记录**（更新 `source` / `duration` / 到期，不报错、不叠加）——RAW 没有同类叠加，“再中毒一次”是高频话术。
- `remove`：**施加严格、移除宽松**——移除是清理动作，允许摘掉任意状态（含来源绑定的效应，如 `blur`），否则“我解除你的隐形”做不到。
- `exhausted` 特例：`action=apply` 携带 `level`（1–6）。（若 Exhaustion 后置，本条删除。）

#### 4.2.1 时长（本轮新增）

状态不是永久的：GM 说“他目盲到你的下个回合开始”，和“他中毒了”是两件事。所以 `apply` 必须能带时长。

- **时长闭集**（不发明新语义，全部映射到已有到期机制）：

  | `duration` | 含义 | 到期执行者 |
  |---|---|---|
  | `until_removed`（默认） | 持久，只能被显式移除 / 被治愈 | 无（GM 或来源负责） |
  | `target_turn_start` | 到**目标**的下个回合开始 | `reducer._expire_conditions` 既有分支 |
  | `combat` | 到战斗结束 | 战斗收尾既有清理 |
  | `rounds` | N 轮后到期，必须同时给 `rounds`（1–100） | **新增**：写入 `expires_round`，回合推进时到期 |

- `rounds` 的实现：事件带 `expires_round = 当前回合 + N`；`_expire_conditions` 在回合推进时删除 `expires_round` 已过的条件。**不改** `duration` 的既有解释，只多一个到期原因。
- **哪些状态必须给时长**：内容条目新增 `gm_duration: "required" | "optional"`（默认 `optional`）。首批把 `stunned` / `blinded` / `prone` 标 `required`——它们几乎总是“到某回合结束”，让 GM 不填时长就施加上去，等于隐式做成永久。其余默认 `optional`（可省略 = `until_removed`）。
- 校验：`duration` 不在闭集 → 拒绝；`duration="rounds"` 但缺 `rounds` 或越界 → 拒绝；`gm_duration="required"` 的状态缺时长 → 拒绝，并把可选的时长集合回给调用方。

### 4.3 裁决入口（GM 侧 UI，次要入口）

> 主路径是 §4.5 的 AI GM 工具；这一节只服务“有人类 GM 在场”的少数对局。

- 战斗面板里的选择器：下拉列出 `conditions` 目录（显示 locale 名）；**选中即展开该状态的描述与机械效果摘要**。
- **必须同时给时长控件**：`gm_duration="required"` 的状态，时长不选就不允许提交；`optional` 的状态默认“持久（直到被移除）”，可改成“到目标下回合开始 / 到战斗结束 / N 轮”。
- 目标 = 单个行动者（玩家 / 同伴 / 敌人），复用现有目标选择。

### 4.4 审计与可见性

- 发审计事件 `gm_condition` 或复用 `condition.applied/removed` 自带的 `source="gm"`；GM 指令日志记录 who / what / 前后状态。
- **可见性（已定）：全部可见**——GM 施加的状态走既有 `conditions` 投影，玩家立刻看到，不引入“揭示”动作。私有状态 / 揭示登记为新缺口，本片不做。

### 4.5 AI GM 的接入方式（规则集作用域工具）

> **本节结论于 2026-11-25 反转。** 初稿写的是「用运行时作用域，不新增工具」，理由是
> 「工具全局注册，新增 `apply_condition` 会让 CoC 的 GM 也看见它」。那条理由的前提是
> **当时还没有规则集作用域机制**。#827 / #834（`feat/ruleset-scoped-agent-tools`）落地后，
> 规则集可以声明自己的工具，域为 `ruleset-<slug>`，只对本局的 **agent 会话**可见
> （会话 owner 是这局的 GM 或玩家）。人类不论 GM 还是 PC 都走 UI，不消费工具层——
> 所以「玩家可见」这个说法本身是错的，只有「玩家的助手会话可见」。
> `permits()` 对 `ruleset-*` 域豁免 `grant.domains`。**前提消失，结论反转：本片新增一个
> 规则集工具。** 保留的仍是第 12 条——系统提示词不分叉。

**主路径不是人类 GM。** 多数对局由 AI GM 主导：没有人在界面上点确认，所以“接到 GM 身上”指 AI GM 能发现并执行它。

**为什么工具优于「往 `available_intents` 里塞一条，让模型自己拼意图」**（后者技术上可行，但差在边界）：

| | `submit_ruleset_intent` | 专用工具 |
|---|---|---|
| 参数 schema | `{"type":"object","properties":{},"additionalProperties":true}`——无类型、无 enum | `action: enum[apply, remove]`、`duration: enum[...]`，闭合集合**调用前**就摆在模型面前 |
| 发现 | 需要模型先读 `available_actions`，再自己拼一个字典；字段名靠猜 | `instructions` 直接写明 id 从哪个视图字段取 |
| 失败反馈 | 运行时抛一句校验错误 | handler 在提交前判，把「现在能填什么」回给模型（`set_cover` 的做法） |

**正确做法：照 `set_cover` 的样板新增一个规则集工具。**

- **落点**：`src/webui/services/assistant_ruleset_tools.py::dnd2024_tools()`，与 `set_cover` 同一个返回元组。域 / source 由 `ruleset_domain()` / `ruleset_source_name()` 生成，装配点 `webui/api.py` 已有，**不需要新管线**。
- **`runtime_id → 构造器` 的表必须放组合根**：`scripts/architecture_fitness.py` 把 `src/webui/services` 列为通用目录，在那里出现 `core:dnd2024` 字面量、或 import `src.rulesets.dnd2024`，都算破坏边界。表落在 `api.py::_ruleset_tool_builders()`，与 `_agent_ruleset_runtime_ids()` 相邻；`tests/test_ruleset_agent_scope.py` 断言两张表的键集合相等。
- **前置：先补按 runtime 分派。** 原来 `ruleset_tools(deps, runtime_id)` 只在算域名时用到 `runtime_id`，工具内容无条件返回 `set_cover`——对任何 runtime 都一样。今天不出事只因为 `_agent_ruleset_runtime_ids()` 只列了 `core:dnd2024`；一旦列入 `core:legacy`，legacy 会话就会拿到 D&D 的工具（而 legacy 一个域覆盖全部非 D&D 规则，漏出去就是全域泄漏）。`test_another_ruleset_session_never_offers_set_cover` 用的是**空作用域**，测的是「没作用域→没工具」，不是「作用域不对→没工具」，所以这条缺陷它测不出来。本片先把分派表补上（落在 `api.py`，见上一条），再挂 `set_condition`。
- **工具名 `set_condition`**：`{game_key, run_id, target_id, condition, action: "apply"|"remove", duration?}`。单一入口带 action，与 `gm_condition` 意图一一对应，不拆 apply/remove 两个工具。
- **`instructions` 指向已有投影**：GM 视图已经带 `condition_catalog`（14 条，含 `name` / `summary` / 机械 flag，见 `engine.py::gameplay_view`），目标取自 `gameplay.combat.actors`。两者都能从 `get_ruleset_available_actions` 读到，**不新增发现通道**。
- **handler 内部仍提交 `gm_condition`**：`intent_id` 与 `expected_version` 服务端现填，guard 用规则状态摘要——校验、事件、状态变更全在同一条权威管线，工具层不碰规则。
- **失败前置**：`condition` 不在 `gm_appliable_conditions()` → 回 14 条清单；`duration` 不在 `GM_CONDITION_DURATIONS` → 回闭集；战斗未进行 → 明确 `COMBAT_NOT_ACTIVE`。三条都在提交意图之前判，失败调用不留事件。
- **不改 `available_intents`**：初稿要求 GM 的 `available_intents` 返回 `gm_condition`，那是为了给「无工具」方案做发现。有工具后目录由视图投影承担，这条取消——也省掉了初稿预估的「`tests/rulesets` 23 个文件同步」的账单。
- **自动执行不靠新机制**：`mutation=True` + guard，`mode=routine` 要确认、`mode=task` 直接执行，沿用既有授权模型。

### 4.6 已定决策（2026-11-20）

| # | 决策 | 结论 |
|---|---|---|
| 1 | 状态元数据 | 名称 + 描述 + 功能三者**结构化收集到单一源**，统一入口供各处调用，不散落 |
| 2 | 类状态效应 | 归入**统一效应目录**（实现名为 `condition_effects`，单一字段结构）；描述引用来源、不复制；来源留各自表，反查由 `effects_for_source()` **派生**而非存反向指针（避免漂移）；GM 只认真状态 |
| 3 | 语义单一事实源 | 收敛散落读取到一个 `condition_effects()`；本仓范式 = 声明式 flag + 唯一解释器，不写每条件函数 |
| 4 | 重复施加 | **刷新记录**（更新 source / 时长），不报错、不叠加 |
| 5 | 移除范围 | 施加严格、**移除宽松**（可摘任意状态含来源效应） |
| 6 | 可见性 | **全部可见**，不引入揭示；私有状态登记为新缺口 |
| 7 | 描述存放 | 走 locale（canonical 只留 id + flag） |
| 8 | Exhaustion | 带等级特殊态，**后置**单独切片（先做 14 个无等级状态） |
| 9 | 主路径 | **AI GM 为主**：能力必须让 AI 能发现并执行；人类 GM 控件降为次要入口 |
| 10 | 隔离方式 | **新增一个规则集工具 `set_condition`**（域 `ruleset-core-dnd2024`，只对本局可见）。初稿的「不新增工具、走 `available_intents`」已反转，理由见 §4.5 |
| 11 | 时长 | `apply` 可带 `duration`，取值为引擎现有的 4 个标记（`combat` / `actor_turn_start` / `target_turn_start` / `target_turn_end`）；不给 = 直到被移除。**`rounds` 与 `gm_duration="required"` 未交付**，见 §7 |
| 12 | 提示词 | 系统提示词全局共有一段，**不按规则集新增分叉**；发现能力靠 `get_ruleset_available_actions` 的运行时返回（本条不随第 10 条反转） |

## 5. 改动文件白名单

- `templates/rulesets/dnd2024_srd/content/combat_catalogs/srd_combat_core.json`（迁出效应条目、补 7 状态；`conditions` 收敛为真状态）
- 新增统一 `effects` 目录（单一字段结构：id / kind / 机械 flag / `source_ref`），13 条效应迁入
- 来源侧（`spell_catalogs` / `class_feature_catalogs` / `items`）各自加 `effect_ref` 反向指针
- `templates/rulesets/dnd2024_srd/locales/{en,zh-CN,...}/combat_catalogs/srd_combat_core.json`（状态显示名 + 描述）
- `src/rulesets/dnd2024/combat/check_modes.py`（收敛散落语义到 `condition_effects()`；保留 `condition_flags` 为兼容壳）
- `src/rulesets/dnd2024/combat/primitives.py`（`INTENT_TYPES` 增 `gm_condition`）
- `src/rulesets/dnd2024/combat/validation.py`（校验 condition 在真状态目录、目标存在、action 合法）
- `src/rulesets/dnd2024/combat/engine.py`（`resolve_intent` 把 `gm_condition` 转成 `condition.applied/removed` 事件）
- `src/webui/services/game_master.py`（GM 指令解析或独立入口）
- `src/rulesets/dnd2024/combat/engine.py`（`expires_round` 到期分支；`gm_duration` 校验。**不动 `available_intents`**——见 §4.5）
- `src/webui/services/assistant_ruleset_tools.py`（新增 `set_condition`，与 `set_cover` 同元组返回）
- `tests/test_ruleset_agent_scope.py`（工具可见性：D&D 局可见、非 D&D 局不可见、调用层复核）
- `templates/.../srd_combat_core.json`（每个状态加 `gm_duration`）
- `frontend-v2/src/components/play/GmToolbar.vue` + 新增状态选择器组件（次要入口）
- `tests/rulesets/test_dnd2024_gm_condition.py`（新增）

## 6. 编号测试矩阵

| # | 断言 |
|---|---|
| 1 | apply 一个真状态 → 目标 `conditions` 出现该 id，`source="gm"`，事件可重放 |
| 2 | remove 一个已存在状态 → 消失；重放一致 |
| 3 | apply 来源绑定效应 id（如 `blessed`）→ 拒绝 |
| 4 | 重复 apply 同状态 → 记录被刷新（source / 时长更新），不叠加、不报错 |
| 5 | 目标不存在 / 非战斗目标 → 拒绝 |
| 6 | `blinded` / `poisoned` / `restrained` 施加后，`condition_effects()` 给出正确聚合 |
| 7 | GM 选择器返回的候选 = 恰好 14 个 SRD 状态，不含任何来源绑定效应 |
| 8 | 每条候选都带非空显示名与描述（locale 命中） |
| 9 | 移除一个来源绑定效应（如 `blur`）→ 成功摘掉 |
| 10 | `condition_effects(id)` 是唯一语义入口：改 flag 后各读点结果一致 |
| 11 | 交叉引用完整：每个 `effects` 条目的 `source_ref` 都能解析到来源，来源的 `effect_ref` 指回来 |
| 12 | `duration` 不在闭集 → 引擎拒绝；工具 schema 的 enum 与引擎的标记集合相等（`test_the_tool_enum_matches_the_engine_marker_set`） |
| 13 | ~~`gm_duration="required"` 缺时长 → 拒绝~~ **未交付**（内容表没有该字段，见 §7） |
| 14 | ~~`duration="rounds"` + `rounds=2` → 第 3 回合消失~~ **未交付**（引擎无 `expires_round`，见 §7） |
| 15 | 该局的 GM 会话能看到 `set_condition` 工具；非 D&D 对局的会话**看不到**（域过滤 + 调用层复核） |
| 16 | 工具 schema 的 `action` 是 `apply`/`remove` 闭集，`duration` 是 `GM_CONDITION_DURATIONS` 闭集 |
| 17 | 非法 `condition` → handler 在提交意图前拒绝，错误里回 14 条清单供模型纠正，且不产生任何事件 |
| 18 | 移除来源绑定效应（如 `blur`）不需要时长参数，且成功 |

## 7. 交付状态（2026-11-25）

### 7.1 B 片实际交付

| 项 | 落点 |
|---|---|
| 工具 `set_condition` | `src/webui/services/assistant_ruleset_tools.py::dnd2024_tools()`：schema 带 `action` / `duration` enum，`condition` 走目录校验，handler 只翻成 `gm_condition` 意图 |
| 分派表 | `src/webui/api.py::_ruleset_tool_builders()`（`{"core:dnd2024": dnd2024_tools}`）+ `WebAPI._ruleset_agent_tools()`；未登记的 runtime 返回 `()` |
| 目录 seam | `RulesetToolDependencies.condition_catalog` → `WebAPI._ruleset_condition_catalog()`，与人类面板同读 `gameplay_view.combat.condition_catalog` |
| 测试 | `tests/rulesets/test_dnd2024_gm_condition_tool.py`（真实引擎，9 条）+ `tests/test_ruleset_agent_scope.py`（工具层与目录 seam，本文件共 35 条） |

### 7.2 与本文的偏差

1. **`until_removed` 不是一个标记**。引擎用「没有 `duration` 字段」表达它，所以工具 schema 的 enum 只有 4 个真实标记，缺省即持久。
2. **`rounds` 未交付**。§4.2.1 计划的 `expires_round` 分支没有实现，`GM_CONDITION_DURATIONS` 至今是 4 个标记。
3. **`gm_duration="required"` 未交付**。内容表没有该字段，`ConditionAdjudicator.vue` 也没有时长控件（A 片遗留），因此工具不强制时长。
4. **`available_intents` 不含 `gm_condition`**（也不含 `combat.set_cover`）。§4.5 已说明：有工具后目录由视图投影承担。
5. **分派表在 `api.py` 而不是工具模块**：架构守卫禁止在 `src/webui/services` 里出现具体 runtime 字面量。
6. **GM 判定只认 `gm_uid`**（`is_game_gm(game, owner)` 的默认 `owner_authenticated=False`）。共享管理员账号 / 多 GM 不在本片：规则集域的可见性本来就要求「是本局成员」，先按严格口径对齐；产品模型由 GAP-44 的切片统一决定。

### 7.3 两个只在真机路径才现形的缺陷（本片一并修）

1. **`_ruleset_state()` 读错了槽**（#834 引入）。模块槽是 `{schema_version, binding, state, event_ledger}`，原实现把槽当状态，`slot["combat"]` 永远不存在 → `set_cover` 在真实对局里恒返回 `COMBAT_NOT_ACTIVE`。单元测试用 `SimpleNamespace(modules={"ruleset_runtime": {...state...}})` 手搓成「槽即状态」，所以一直绿。改为走 `ruleset_runtime.state(game)`，测试改用 `ruleset_runtime.replace_state()` 播种。
2. **规则集工具用「全见投影」当 GM 授权**（#834 引入）。`viewer_for` 以 `owner_authenticated=True` 构造，`resolve_viewer` 对任何非空 uid 都返回 `kind="gm"`，于是 `set_cover` 传出的 `is_gm` 恒为 `True`；`ruleset_gameplay._context` 又据此把 `effective_requester` 改写成 GM，校验里的 `submitted_by != gm_uid` 也拦不住。改为 `is_game_gm(game, owner)`，并给两个工具都补了 `GM_ONLY` 前置拒绝（原来玩家调用 `set_cover` 会连目标清单一起拿到）。同一根因的其余面（`games` 域 11 处 `gm_instance`）已登记 GAP-44。

### 7.4 未做（按本文范围）

- `gm_duration` / `rounds` / 时长控件（A 片遗留，应另开切片）
- 私有状态与「揭示」动作（本文 §4.4 明确不做）
- 系统提示词按规则集分叉（§4.6 第 12 条仍成立）
- `target_turn_end` 在目标自己回合施加时的 `expires_after` 修正（已登记 GAP-45）

### 7.5 独立审核后修正（同片）

| # | 问题 | 改法 |
|---|---|---|
| 1 | `set_condition` 提交时硬编码 `is_gm=True`，规则集侧的 `submitted_by != gm_uid` 变成死代码 | 改为 `is_game_gm(game, owner)`，前置门只是"早一步说清楚"，不是唯一的一道 |
| 2 | 直接调用 handler 时，空 `condition` / 非法 `action` 要等整次事务回滚才报错 | handler 前置 `INVALID_ARGUMENTS`；schema 给 `condition` 加 `minLength: 1` |
| 3 | `instructions` 把"错 id 回清单"写成通例，且 `combat.actors` 含同伴 | 限定为 `apply`；明确"只有玩家与敌人能带 GM 裁定的状态" |
| 4 | `_ruleset_condition_catalog()` 零覆盖（读错投影键或传错 `viewer_is_gm` 时全绿） | 新增 3 条：读 GM 投影、无投影 / 解析失败、投影抛异常 |
| 5 | 分派表只断言了输出，没断言"输出来自查表"；duration enum 的断言是同义反复 | 用 monkeypatch 清空表，同一 runtime 必须变空；enum 写死字面量，与引擎一致的锚留在 ruleset 侧用例 |
