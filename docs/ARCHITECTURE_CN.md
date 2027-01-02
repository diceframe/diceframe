# DiceFrame 系统架构文档（开发者版）

> **文档性质：Current Architecture / System Architecture**
>
> 本文描述当前检出源码中可验证的系统架构，包含下述上游 `main` 基线及本地整合实现。它不是路线图、需求清单、PR 汇总，也不是“以后应该怎样”的设计稿；本地实现不代表已经合并或发布到上游。
>
> **上游核验基线**
>
> - 仓库：`diceframe/diceframe`
> - 分支：`main`
> - Commit：`dbc4b80af77015032007d4e0daa961af13c484d0`
> - Release：`3.0.0-beta.2`
> - 上游 GameInstance persisted schema：`46`；当前本地 writer 写入 `48`（45 为本局配置拆分，46 为剧情/成长/结团读写隔离，46→47 为恢复权威的旧读者隔离栏，47→48 为好感度回滚快照的旧读者隔离栏）。上游基线与本地工作区版本必须分开描述。
> - 本地状态归属：`game_config` 为内核配置，`room_access` 与经济账本属于必要内核；`narration_preferences` 和 `check_presentation` 经 hooks 提供可选投影和新 run 偏好继承。44→45 迁移移动旧桌面字段与 `economy.reward_policy`，不换算金额、不改写事务账本；保留不透明扩展字段，拒绝未知或混杂结构。见 [ADR-0007](adr/0007-runtime-state-ownership.md)。
> - R9-b：`scene` 权威状态存于 `modules.narrative_notes.scene`，该槽升到 v2；39→40 迁移删除旧顶层键，值原样保留。reset 照旧清空；写 scene 的事务（开局、回合处理、swipe、规则批次与 Director 自动化、ruleset 事务回滚、reset）经 `module_hooks.preflight(..., NARRATIVE_VIEW)` 对叙事拥有模块预检。列表、详情、大厅（含密码遮挡）、SSE、recap 与 LLM 视图的 `scene` 不变。
> - R9-a：`adventure_progress` 与 `play_mode` 权威状态存于 `modules.adventure_runtime` 的 `progress`、`play_mode`；38→39 迁移删除旧顶层键。Adventure 身份仍只在顶层 `adventure_binding`。读档时空或未知的 play_mode 仍按绑定推导；原地 reset 清空 progress、保留 play_mode；新 run（reset/restart/种子）沿用 play_mode 并重新初始化 v2 进度，写入均经模块 owner 并先做预检。
> - R8-e：`ruleset_runtime`、`ruleset_state`、`event_ledger` 权威状态存于 `modules.ruleset_runtime` 的 `binding`、`state`、`event_ledger`；33→34 迁移删除旧顶层键。reset 保留 binding、重建 state、清 ledger；编码继续丢弃无 binding 的 state/ledger，但不修改内存。创建普通或种子游戏时，`versioned_state` runtime 通过 `VersionedStateRuntime.game_binding` 在成长策略配置及角色加入前绑定；绑定失败回滚创建。休息、成长及规则事件批次拒绝无绑定或 runtime id 不匹配的写入；叙事战斗信号在此情况下返回 False 并记录警告。旧未绑定存档不自动绑定，schema 与存档形状不变。
> - R8-d：`combat_active`、`combat_enemies`、`combat_state`、`initiative_order`、`initiative_current` 曾存于 `modules.legacy_combat`（32→33 迁移删除旧顶层键）。41→42 起槽位 schema 2 只存 `combat_enemies`，42→43 删除整个 `modules.legacy_combat` 槽位（`combat_enemies` 退役，不猜测迁入 NPC；通用 hp_based 战斗目标只用玩家 uid 与 `npc:<id>`）；四个回合字段改为只读派生视图：规则通过 `legacy_combat.register_combat_projector(runtime_id, projector)` 注册投影器（D&D 2024 投影自身 `ruleset_state["combat"]`），没有正式遭遇权威的规则返回中立值（`"none"`/`False`/`[]`/`0`）。迁移只丢弃旧副本，不重新解释。模块只修复非法类型，不过滤合法列表内容。
> - R8-c2：`round_start_snapshot`、`round_entity_snapshot`、`death_save_outcomes` 存于 `modules.round_safety`；旧 GameInstance 属性入口已退役，读写使用所属模块，31→32 迁移删除旧顶层键。reset 只清两个快照，继续保留死亡豁免缓存。
> - R8-c1：`last_check`、`last_checks`、`round_checks_prepared`、`manual_roll_requests` 存于 `modules.checks`；旧 GameInstance 属性入口已退役，读写使用所属模块，30→31 迁移删除旧顶层键。reset 继续保留手动骰请求。
> - R8-a：统计字段 `total_llm_calls`、`total_tokens`、`started_at`、`last_activity` 存于 `modules.session_stats`；旧 GameInstance 属性入口已退役，读写使用所属模块，29→30 迁移删除旧顶层键。
> - R10：`modules.resource_recovery`（schema 1）是当前 writer 的必需权威槽，保存一次性恢复资格、回执、消费范围、操作幂等与命令主体；角色表仍拥有 SAN/Luck 当前值，`WorldState` 拥有逻辑时钟，`StagedGameTransaction` 负责原子发布。`src/rulesets/resource_recovery.py` 只提供显式 v1 固定策略（`coc_light` / `coc7e_style` 与 Luck `check`/`off`）；缺少 policy 声明时功能关闭，已声明但结构错误、未来或不支持的 policy 则 fail closed 并报告校验错误。服务端保存 policy snapshot、run、seed 与 principal，旧正向 SAN/Luck narrator tags 在已声明策略下拒绝；0 SAN / 永久疯狂不能通过普通恢复复活。HTTP 恢复路由按成员与 GM 身份授权，P2P 只转发 `recovery.read`、`recovery.request`、`recovery.claim` 语义操作。已结算回执禁止 swipe/rewind 穿越；46→47 reader fence 校验当前与历史槽位，导入时拒绝待处理资格跨 run 转移，不创建历史资格。
> - R11：本地世界 identity 自动升级在 `common_factory` 冷启动构建最前执行（`reuse` 路径不执行）。它支持旧资料册 SQLite v4 与 canonical v5～v12 的 world/book/binding 结构，以及本地 writer 已知范围内的存档 schema。每个旧 identity 通过稳定哈希映射为 ASCII canonical world ID，同名世界仍保持区分；`templates`、全部 `saves/state*.json` 和已知 JSON payload 中的 world/book 引用会重绑定，但展示标题、entry ID、`game_key`、`memory_namespace` 与聊天/日志文本保持不变。SQLite receipt 与持久 journal 支持进程中断后的 roll-forward；用户改动、目标冲突、非法或未来 schema 会 fail closed 且不覆盖原数据。新的 AI 世界生成同样使用 ASCII ID，并为 `world:` 主资料册前缀预留长度预算，同时给生成条目加世界前缀。
> - 当前 Lorebook SQLite schema（`PRAGMA user_version`）：`12`
> - 文档核验日期：2026-10-18
>
> **明确不计入当前架构的内容**
>
> - 未进入当前检出源码的 PR / feature branch；
> - 本地工作区草稿；
> - 只有设计说明、但当前检出源码没有实现的能力。
>
> 上述内容可以作为未来架构输入，但不得在本文件中写成“现状”。


---

# 0. 开发者快速入口

这一章是给“第一次进仓库、准备改代码”的开发者看的。

原文后面的完整架构章节全部保留；这里不替代它们，只提供**功能入口、主要文件和权威边界**。

## 0.1 先记住三个问题

接任何 issue / PR 前，先问：

```text
1. 这个功能的最终 authority 在哪里？
2. 用户请求从哪里进入，经过哪些 service / runtime？
3. 我现在要改的是表现层、应用编排，还是权威状态？
```

DiceFrame 最容易出问题的改法不是“代码写错”，而是：

```text
在错误的层写了一份正确逻辑
```

例如：

```text
前端自己计算 D&D 规则
LLM 文本直接修改 HP
AI 托管复制一份角色
WorldState 和 memory 各记一份“当前世界”
service 之间互相 import 形成环
```

这些都可能短期能跑，但会产生第二套 authority。

---

## 0.2 功能 → 第一入口 → 核心 Owner

| 我要改什么 | 第一入口 | 继续追到哪里 | 最终 Authority / Owner |
|---|---|---|---|
| 玩家提交行动 | `src/webui/services/turns.py` | `GameInstance` → `RoundProcessor` | `GameInstance` / Ruleset |
| 多人行动 barrier | `turns.py` | `GameInstance.human_actions_ready()` / `try_advance()` | `GameInstance` |
| AI GM 回合 | `src/commands/round_processor.py` | Check Planner / Prompt / State Applier | Server + Ruleset |
| 检定规划 | `src/commands/check_planner.py` | normalize / dice / rules | Server RNG / Rules |
| AI 托管 PC（探索） | `src/commands/ai_player.py` | `turns.py` | Player Control + canonical action queue |
| 玩家控制权 | `src/webui/services/game_controls.py` | `src/engine/player_control.py` | `players[uid].control` |
| 暂离 / AI 临时接管 | `game_controls.py` | away policy / control revision | Player Control |
| AI 托管 PC（D&D 战斗） | `src/rulesets/automation.py` | `src/rulesets/dnd2024/combat/` | D&D Runtime |
| 当前世界事实 | `src/engine/world_state.py` | world ops | `GameInstance.world_state` |
| 地点 / 路线是否合法 | `src/engine/world_legality.py` | planner requirement / RoundProcessor | WorldState |
| 世界时间 / 定时事件 | `src/engine/world_events.py` | `world_state.scheduled_events` | WorldState |
| 长期记忆 | `src/memory/delta.py` | `src/engine/memory_outbox.py` | MemoryStore |
| D&D 2024 Runtime | `src/rulesets/dnd2024/runtime.py` | 各 domain | D&D Runtime |
| CoC 7e 进阶 | `src/rulesets/coc7/runtime.py` | `Coc7AdvancedRuntime` | `coc7:advanced` v1 |
| D&D 战斗 | `src/rulesets/dnd2024/combat/` | validate / resolve / reducer | D&D Combat State |
| D&D Campaign / Session 0 | `src/rulesets/dnd2024/campaign/` | EventBatch / reducer | D&D Ruleset State |
| D&D 角色 | `src/rulesets/dnd2024/character/` | ruleset character lifecycle | `ruleset_character` |
| D&D 休息 | `src/webui/services/ruleset_rest.py` | D&D resting domain | D&D Runtime |
| 旅程（赶路 / 路上事件） | `src/webui/services/ruleset_travel.py` | `src/rulesets/dnd2024/exploration/`（`travel` / `travel_options` / `event_tables`） | D&D Ruleset State（`state["journey"]`）+ WorldState 时钟 |
| 恢复 / 休整、治疗、剧情奖励、幕间 Luck | `src/webui/services/resource_recovery.py` | `src/engine/modules/resource_recovery.py`、`src/rulesets/resource_recovery.py`、`src/webui/services/recovery_projection.py` | 角色资源、WorldState 时钟与一次性恢复 ledger |
| D&D 升级 | `src/webui/services/ruleset_advancement.py` | progression / character reconciliation | D&D Runtime |
| Ruleset capability | `src/rulesets/contracts.py` | `registry.py` | Runtime capability contract |
| 通用战斗扩展 | `src/webui/services/combat_extension.py` | `src/engine/combat_*` | Generic combat primitives |
| 经济 / 支付 | `src/engine/economy.py` | proposal / settlement / outbox | Economy |
| 货币模型 | `src/engine/currency/` | frontend currency utility | CurrencySpec |
| 存档 encode/decode | `src/engine/game_state_codec.py` | migrations | GamePersistedState |
| 存档迁移 | `src/migrations/instance.py` | schema sequence | Migration layer |
| reset / restart | lifecycle service | aggregate replacement / run_id | GameInstance |
| rollback / swipe | lifecycle / GameHandler | authority lock / snapshots | GameInstance |
| 世界书内容 | `src/lorebook/store.py` | locale view / CRUD / canonical entries | LorebookStore |
| 世界书检索 | `src/lorebook/retrieval.py` | KeywordMatcher / optional EmbeddingClient / context projection | LoreRetriever（检索编排；不拥有 mechanics authority） |
| 世界模板 | `src/content/` / worlds service | Content V2 | World Content |
| Adventure Bundle | `src/adventures/` | ruleset adventure binding | Adventure package |
| 插件 | `src/plugin_host/host.py` | descriptors / capabilities | PluginHost |
| Bot | `src/bots/bridge_core/` / `src/bots/onebot/` | DiceFrame HTTP & SSE API | Server API |
| Web 登录 / Access / 首次设密 | `src/webui/access_control.py` / `src/webui/first_run_setup.py` | middleware / session / loopback setup | Web Access |
| 手机扫码登录 | `src/webui/pairing.py` | routes / device token | Access Control |
| WebUI 启动 / 地址横幅 / 浏览器拉起 | `web_server.py` / `src/webui/startup_presentation.py` | composition / application / bootstrap | Composition Root |
| 前端 UI Bundle 热更新 | `src/webui/ui_bundles.py` | `static-v3/` / `data/ui-bundles/` | UI Bundle service |
| 配置热重载 | `src/webui/config_controller.py` | RuntimeConfig / composition | ConfigStore |
| 阶段一结构化状态提案校验与物品句柄结算 | `src/engine/state_mutation_legality.py`（策略/回执）+ `src/commands/state_mutation_settlement.py`（结算） | `RoundProcessor` / `NPC_ADMISSION` / `PlotTracker` | Server + WorldState |
| D&D 2024 优势/被动检定与惊喜先攻 | `src/rulesets/dnd2024/checks.py` / `surprise.py` | `runtime.py` / `combat/` | D&D Runtime |
| 前端开房（V3 默认） | `frontend-v3/src/pages/create/CreatePage.vue` | API / server validation | Server |
| 前端游玩主页面（V3 默认） | `frontend-v3/src/pages/play/PlayPage.vue` | play / dossier / workbench / tactical-scene | Projection only |
| D&D 建卡与战斗前端（V3 默认） | `frontend-v3/src/features/rulesets/` | gameplay projection / builder API | Server projection |
| 图片生成 | `src/imagegen/` | generated image service / assets | Image service |
| TTS / ASR | `src/tts/` / `src/asr/` | webui services | Media service |
| 更新器 | updater service | launcher / docker launcher | Deployment boundary |

---

## 0.3 开发者的查代码顺序

遇到一个功能问题，不建议只全文搜索按钮文字。

推荐：

```text
UI / Bot 入口
↓
HTTP route
↓
WebAPI delegate
↓
WebUI service
↓
GameInstance / Engine / Ruleset Runtime
↓
Persistence / Migration
↓
对应 tests
```

如果中途已经找到“最终 authority”，就不要再向表现层复制一份逻辑。

---

## 0.4 常见请求的真实链路

### 普通玩家行动

```text
ActionComposer / Bot
↓
HTTP action route
↓
turns.submit_action
↓
validate actor / run / state
↓
GameInstance.add_action
↓
save action
↓
多人 barrier
↓
AI-hosted seat 补行动（若需要）
↓
try_advance
↓
RoundProcessor.process_round
↓
Check Planner
↓
server normalize / rules / dice
↓
PromptComposer
↓
LLM GM
↓
stale fence
↓
state/economy/deferred effect gate
↓
authoritative save
↓
memory outbox
↓
SSE / Bot projection
```

### 玩家控制权切换

```text
Web / Bot 控制请求
↓
GameControlService
↓
control_change_block
↓
players[uid].control
↓
revision++
↓
save
↓
human → ai 时 resume_after_control_change
↓
复用原 turns progression
```

### WorldState 合法性

```text
玩家自然语言行动
↓
Check Planner 提出 world_requirements
↓
world_legality 使用权威 WorldState
↓
未知事实：不猜、不阻断
已证明冲突：结构化拒绝 / 可信裁定
↓
合法 move 才写回 canonical location
```

### D&D 权威战斗

```text
Intent
↓
D&D validation
↓
resolution
↓
EventBatch
↓
combat reducer
↓
canonical combat state
↓
projection
↓
LLM 只负责叙述已确认结果
```

---

## 0.5 “文件在哪”和“谁说了算”不是同一个问题

例如：

```text
frontend-v2/src/features/play/PlayView.vue
```

可能是按钮所在位置，但它不是战斗 authority。

同理：

```text
src/commands/ai_player.py
```

负责产生 AI 玩家行动文本，但不拥有角色 HP、装备、世界位置，也不决定骰子结果。

开发者应该区分：

```text
入口文件
编排文件
状态 Owner
规则 Authority
持久化 Owner
```

---

## 0.6 当前 main 最近新增的架构级能力

从原始文档 2026-09-16 的历史基线到当前 2026-09-18 `main`，已经合入以下**架构级**能力：

```text
WorldState v1
├─ 权威 facts
├─ public / gm 可见性
├─ 逻辑世界时钟
├─ scheduled events
├─ 简单地点/路线合法性
└─ world ops 原子写入口

Player Control
├─ human
├─ ai
├─ unclaimed
├─ revision
├─ temporary
├─ resume_mode
└─ away_control_policy

AI-hosted PC
├─ 探索轮自动补行动
├─ human readiness gate
├─ 控制权变化后即时 resume
├─ control revision stale guard
├─ 角色卡 persona 约束
└─ D&D 战斗 deterministic automatic intent

D&D Class Feature Runtime v1
├─ src/rulesets/dnd2024/features/
├─ class_feature_catalog 参数化
├─ class resource 投影与 resize policy
├─ 装备前提 / capability 投影
└─ 继续复用既有 combat / rest / advancement authority

Hybrid Lore Retrieval
├─ 所有标准 Ruleset 共用同一 LoreRetriever
├─ action + scene + canonical location + present NPC 锚点
├─ KeywordMatcher + optional semantic retrieval
├─ 复用 MemoryStore.embedding_client
├─ lorebook_embeddings 派生缓存
├─ 无 embedding / embedding failure 自动 lexical fallback
└─ WorldState / Ruleset authority 高于 Lorebook

Access / UX supporting architecture
├─ owner device token
├─ one-time pairing code
├─ 手机扫码登录
├─ 创建游戏逐角色 control mode
└─ QR 共享入口
```

这些内容在后文增加了开发者专章。

---

## 0.7 当前明确**没有**的能力

不要在开发中误以为以下东西已经存在：

```text
通用 Entity Registry
通用 Relation Graph
完整 Long-running Process Engine
地图拓扑 / Pathfinding
统一 Confirmed Event → World Memory Manager
跨 Ruleset 的通用 Class Feature Runtime（当前只有 D&D 2024 专属 `features/` runtime）
```

WorldState v1 已经有 facts / clock / scheduled events，但这不等于 Entity / Relation / Process 已完成。

---


## 1. 文档目标

DiceFrame 已经不是“一个调用 LLM 的跑团页面”，而是一个包含以下能力的自托管 TRPG 系统：

- 多人/单人游戏运行时；
- 世界、规则、角色、冒险内容系统；
- 权威 WorldState（facts / 可见性 / 逻辑时钟 / 定时事件 / 简单行动合法性）；
- Player Control 与 AI 托管 PC（human / ai / unclaimed）；
- LLM GM、结构化检定、长期记忆；
- 通用 Hybrid Lore Retrieval（场景锚点 + 关键词 + 可选语义检索）；
- 权威 D&D 2024 runtime 与 Class Feature Runtime v1；
- legacy CoC / Freeform 等兼容规则路径；
- 权威战斗与通用战斗 primitives；
- 经济结算、回滚和跨存储 outbox；
- 插件宿主与渠道 Bot；
- Web 前端、SSE、玩家分享入口；
- 图像、TTS、ASR 等附属媒体服务；
- Source / Windows Portable / Docker 三种部署与更新路径。

因此，架构文档的核心任务不是罗列功能，而是回答：

1. **哪个模块拥有哪类状态与权威？**
2. **请求从客户端进入后经过哪些层？**
3. **LLM 能决定什么，不能决定什么？**
4. **多人并发、重开、回滚、结算时如何避免旧写入污染新状态？**
5. **legacy 与新 Ruleset Runtime 如何共存？**
6. **规则、世界、冒险、插件内容如何区分 identity、locale 与 mechanics？**
7. **外部副作用如何在崩溃、重试、rollback 后保持一致性？**
8. **新增能力应该扩展哪个边界，而不是把逻辑继续塞进一个大文件？**

本文以这些问题为主线。

---

# 2. 架构总览

## 2.1 系统上下文

```mermaid
flowchart LR
    GM[GM / Owner]
    P[Players]
    BOT[Channel Bot / Plugin]
    HUB[DiceFrame Hub]
    LLM[LLM / Embedding / Image / Speech Providers]

    subgraph DF[DiceFrame Server]
        WEB[WebUI / HTTP / SSE]
        APP[Application Services]
        CORE[Game / Rules / Runtime Core]
        PLUG[Plugin Host]
        STORE[(Saves / SQLite / Assets)]
    end

    GM --> WEB
    P --> WEB
    BOT --> PLUG
    PLUG --> WEB

    WEB --> APP
    APP --> CORE
    CORE --> STORE
    APP --> STORE

    APP --> LLM
    CORE --> LLM
    PLUG --> HUB
```

DiceFrame 的关键边界是：

- **浏览器、Bot、插件、LLM 都不是最终游戏状态权威。**
- `GameInstance`、规则 runtime、服务端 reducer / resolver 才是机械与持久状态权威。
- LLM 主要承担：
  - 叙事；
  - 语义理解；
  - 候选结构化计划；
  - 低可信 proposal。
- 任何会修改：
  - HP；
  - 余额；
  - 法术位；
  - 状态；
  - 战斗顺序；
  - campaign facts；
  - persisted identity；
  - 玩家权限；
  - 规则 mechanics  
  的操作，都必须回到服务端合法化、验证和持久化路径。

---

## 2.2 分层与依赖方向

当前应用的核心依赖方向可以概括为：

```text
Frontend / Bot / Plugin Client
          │
          ▼
     HTTP Routes / SSE
          │
          ▼
         WebAPI
          │
          ▼
   WebUI Application Services
          │
          ├─────────────┐
          ▼             ▼
      GameHandler    Ruleset Runtime
          │             │
          ▼             ▼
      Generic Engine / Rules / Content
          │
          ├───────────────┬───────────────┐
          ▼               ▼               ▼
       Saves          Lorebook DB       Memory DB
```

`tests/architecture/test_dependencies.py` 用 AST 级 import 分析保护真实依赖方向。当前明确保护：

- `engine / generation / lorebook / memory / rules`
  - 不得依赖 `webui`；
  - 不得依赖具体 `dnd2024` runtime；
  - 不得随意依赖 legacy compat；
- `rulesets`
  - 不得依赖 `webui / compat`；
- `dnd2024/combat`
  - 不得依赖 `campaign / webui`；
- `adventures`
  - 不得依赖具体 ruleset / webui / compat；
- `web_transport`
  - 不得反向依赖游戏、规则或 WebUI 业务；
- 游戏/规则/AI 层
  - 不得感知 TLS、证书或具体 transport。

这是当前最重要的“硬架构边界”之一。

`tests/architecture/test_game_instance_facades.py` 记录模块状态的门面债：R7–R9 把字段搬进 `src/engine/modules` 后，`GameInstance` 上仍为每个字段保留兼容 property，`src/` 中经 `instance.<field>` 读写它们的调用按“文件 + property”计入只减不增的基线。门面集合由 AST 自动识别（body 引用 `src.engine.modules` 的 property），数量也只减不增；调用方改走模块 API 时，同一 PR 下调或删除对应基线条目。

`tests/architecture/test_module_pluggability.py` 记录核心流程对能力模块的点名调用（#515，母方案 §7.1“删除任一模块，跑团仍可运行”）。建局、回合、快照、存档、投影、上下文等核心流程文件中对能力模块 API 的引用，按“文件 + 模块”计入只减不增的基线；`src/engine/modules` 下除 `KERNEL_MODULES`（`adventure_runtime_state`、`checks`、`content_binding`、`progression_state`、`round_safety`、`ruleset_runtime`、`session_stats`）外都算能力模块，新模块自动纳入。模块改走生命周期钩子后，同一 PR 下调或删除对应条目。运行时一侧由 `scripts/audit_module_pluggability.py` 测量（逐个桩掉模块能力 API 跑主流程测试，报告新增失败与第一处命中的调用方），只做报告，不进 CI。

能力模块经 `src/engine/module_hooks.py` 接入核心流程：核心只调用固定的钩子点（`round.reset`、`round.processing.begin`、`instance.reset.preflight`、`instance.reset`、`round.recovery.preflight`、`round.abort`、`round.rewind.begin`、`round.rewind.restore`、`round.commit`、`module.state.record`、`module.state.read`），不点名模块；没有模块注册的钩子点是空操作，读取返回空值。`module.state.record` / `module.state.read` 按 kind（如 `quick_actions`、`health_events`）读写模块持有的数据，由拥有该 kind 的模块应答。钩子点是封闭集合，注册未知钩子点直接报错；只有 `src/engine/modules` 下的模块可以注册（架构守卫）。目前已迁到钩子上的有 `world_reports`（越权标注、世界合法性、世界事件三类回合报告）和 `round_presentation`（快捷行动、回合回顾、token 预算提升、待结算战斗结果、GM 私密指令）、`lorebook_runtime`（世界书条目的 sticky / cooldown / delay 计时器，每轮在 `round.processing.begin` 推进）、`health`（GM 可见的降级事件与组件状态，`engine.health` 经 `health_events` / `health_status` 模块状态读写）、`check_reveals`（检定揭示记录）、`player_control_state`（离开托管策略，缺省为 `pause`）、`private_channels`（私聊记录与桌边交流）、`seat_activity`（席位“已行动”锁，经 `seat.preflight` / `seat.acted` / `seat.forgotten` / `seat.has_acted` 接入；缺失时没有席位被锁，即 #480 之前的行为）、`legacy_combat`（只读战斗回合视图，经 `module_hooks.combat_view` 读取；缺失时一律是中立视图）、`combat_extension_state`（通用战斗扩展载荷与按回合快照；快照代码由 `round_snapshots` 移入模块，经回合提交 / 中止 / 回退钩子参与，日志条目字段不变）、`media`（冒险头图引用与地图背景，经 `scene_image` / `map_background` 模块状态读写；存档包导入用的 `payload_container` 属于存储契约，保留直接调用）、`mechanics_state`（`src/engine/modules/mechanics_state.py`，不依赖 `src/plugin_host`，为内容机制的惰性 `modules["mechanics"]` 槽提供生命周期保护——该槽按贡献保存私有状态、幂等动作记录 `actions` 与单动作预算 `budget.actions`，顶层保留跨贡献回合预算 `__round_budget__` 与回合前镜像 `__round_before__`；仅在运行机制后物化，旧存档缺槽即空状态；注册 `round.processing.begin`、`round.commit`（把 `__round_before__` 移入日志条目 `mechanics_state` 字段）、`round.abort`、`round.rewind.restore` 与 `instance.reset` 五个 `module_hooks` 钩子，确保中止、回退与重开不残留）；删除它们后跑团照常，只是缺少对应的展示与报告，接口保持原形状（空列表或 `null`）。

---

`resource_recovery` 在这里是 authority 例外：当前 writer 要求其槽和生命周期钩子始终存在，并在规则未声明恢复策略时仍保持可读、可校验、可回退。规则边界上的功能是可选的，authority 模块不是。缺少 policy 字段时功能关闭，但不能卸载模块或丢失 authority 槽；已声明但结构错误、未来或不支持的 policy 则 fail closed 并报告校验错误。Luck 恢复只有显式的 `check` / `off` 设置。

建局组现已按 [ADR0007](adr/0007-runtime-state-ownership.md) 拆分：`room_access`、事务账本 `economy_state` 与 `game_config` 属于内核；`narrative_notes`、`narration_preferences`、`check_presentation` 通过读写与预检钩子接入。新 run 先预检全部源槽位，再创建候选，偏好由拥有模块深拷贝；原地 reset 保留偏好。禁用可选拥有模块时读取中立值、忽略对应写入，并保留不透明存储。

新对局默认的应用配置契约由 `src/game_preferences.py` 校验，存于 `config.json.game_defaults`。
`src/engine/game_preferences.py` 通过模块钩子与 `LiveAdvancementPolicyRuntime` 组合拥有模块；
默认值在新建时复制，显式开局选择优先，加载与导入存档不读取当前默认。`check_policy` v1
拥有 `push_enabled`，旧存档缺槽时仍默认开启；经钩子读写及继承，不新增 GameInstance 字段。
`round_presentation` v1 同时拥有 `quick_actions_enabled` 显示偏好，缺字段默认为开启；
经状态读写、预检与新 run 继承钩子接入，原地 reset 清理本轮建议但保留显示偏好。
历史迁移输出保持原样，由模块规范化补齐默认；公开游戏投影向客户端提供开关，设置变更沿现有 SSE 刷新链同步。
该字段仅提供建议区的初始显示状态，不控制生成或覆盖玩家的个人选择。
前端 `features/play/preferences/useQuickActionVisibility.ts` 拥有当前设备的个人显示偏好，
按 canonical game key 与 actor ID 存入 localStorage，不带 run／round；不写服务器偏好，个人选择优先于本局默认。
前端从原始偏好响应判断新版字段是否受支持；旧进程未加载字段时禁用默认开关并提示重启，保存其他默认时不注入该字段。
关闭未完成的孤注一掷由检定域处理，不重掷、不改变幸运选择，持久化后沿唯一回合推进链继续。
`src/webui/services/game_preferences.py` 用权威写入门、状态锁和 staged transaction 保存本局偏好，
拒绝生成中修改与未知拥有模块版本，保存失败回滚；后续叙事失败不回滚已经保存的偏好。
`/api/games/{game_key}/preferences` 为 GM-only；配置访问保护时全局默认只向服务端 owner 提供，公开配置也不下发
默认值中的自定义叙事指令。前端设置的独立“游戏”页、GM 规则页和默认管理入口分别归属 feature 组件。

叙事 HP 通过可选 `NarrativeHealthRuntime` 契约委托给规则集：通用玩家更新只传入有界的净变化并接收实际接受的变化。D&D 在非战斗阶段通过版本化 EventBatch 更新 canonical HP；死亡角色要求明确复活，战斗中的叙事 HP 不重复结算。拒绝时修复旧展示投影并提供 GM 提示；回合快照同时保护角色、规则状态与账本。重投影复用 `merge_live_character_projection`，不恢复建卡初始背包和余额。

## 2.3 Authority Model：谁有权决定什么

| 参与者 / 层 | 可以做 | 不可以直接做 |
|---|---|---|
| 浏览器前端 | 提交 intent、行动文本、选择、确认、显示 projection | 提交可信伤害、余额、权限结论、战斗结果 |
| Bot / Channel Adapter | 代表合法 actor 调用 HTTP API | 绕过 actor / game / room 权限 |
| LLM GM | 叙事、生成候选 tags / check plans / proposals | 直接成为 persisted mechanics authority |
| Check Planner LLM | 提出“需要什么检定”的候选 | 最终决定合法 actor、数值、骰子结果 |
| Ruleset Runtime | 解释规则、验证 intent、resolve、apply event | 反向控制 WebUI / transport |
| GameInstance | 单局权威状态与生命周期 | 感知 HTTP、TLS、Vue 等表现层 |
| Economy Engine | 余额、proposal、transaction、rollback | 让模型文本直接扣钱 |
| Memory Store | 长期记忆外部存储 | 在权威 settlement 前自行写入 |
| Plugin | 声明 contribution / capability / RPC | 绕过 host 权限直接变成核心 authority |
| Web Transport | HTTP/HTTPS、listener、cert、endpoint | 感知游戏规则 |

---

# 3. 仓库与模块地图

## 3.1 后端主要目录

当前 `src/` 的重要架构域如下：

```text
src/
├─ adventures/          独立 Adventure Bundle loader / graph contracts
├─ asr/                 语音识别能力
├─ bots/                Bot bridge 平台无关核心（bridge_core/）与 OneBot v11/v12 传输驱动（onebot/）
├─ commands/            回合编排、检定、LLM、state apply 等应用/领域 orchestration
├─ compat/              旧格式兼容边界
├─ content/             Content V2、GM style 等内容语义
├─ db/                  DB 辅助
├─ docker_launcher/     Managed Docker 安装提交与回滚边界
├─ engine/              GameInstance、骰子、经济、战斗 primitives、持久化 projection
├─ generation/          内容生成
├─ imagegen/            图像生成 backend / asset contracts
├─ knowledge/           助手/知识能力
├─ launcher/            Windows Portable launcher
├─ llm/                 LLM client / context / parser / tools
├─ lorebook/            世界书存储、关键词匹配、Hybrid retrieval、embedding 派生缓存
├─ memory/              长期记忆存储、检索、delta
├─ migrations/          Persisted schema migration
├─ net/                 公网下载 / 镜像轮换与统一超时策略（MirrorManager）
├─ plugin_host/         插件宿主、进程、descriptor、capability
├─ plugin_sdk/          插件 SDK
├─ rules/               Legacy / generic RuleSystem 与 bundle loader
├─ rulesets/            版本化 Ruleset Runtime
├─ tts/                 TTS 能力
├─ web_transport/       HTTP/HTTPS / TLS / listener / endpoint
└─ webui/               aiohttp application、routes、services、WebAPI
```

需要特别注意：

- `src/commands/` 不是 HTTP 层；
- `src/webui/services/` 才是 Web 应用服务层；
- `src/engine/` 不应继续吸入具体 D&D 语义；
- `src/rulesets/dnd2024/` 是 D&D 专属规则权威；
- `src/compat/` 是“旧世界进入新模型”的边界，不是新代码默认依赖层。

---

## 3.2 Web 后端结构

```text
src/webui/
├─ application.py       aiohttp app + middleware + route composition
├─ bootstrap.py         startup / recovery / plugin / background jobs / cleanup
├─ composition.py       runtime composition root
├─ runtime_config.py    配置加载与持久化
├─ access_control.py    owner / player-share / bot / SSE auth
├─ api.py               WebAPI delegation facade
├─ routes/              HTTP 层
└─ services/            应用服务层
```

当前 `services/` 已经按功能域拆分，包括但不限于：

- `turns.py`
- `game_lifecycle.py`
- `game_queries.py`
- `game_master.py`
- `game_controls.py`
- `ruleset_gameplay.py`
- `ruleset_characters.py`
- `ruleset_advancement.py`
- `ruleset_rest.py`
- `combat_extension.py`
- `characters.py`
- `character_cards.py`
- `manual_rolls.py`
- `generated_images.py`
- `memory.py`
- `plugins.py`
- `worlds.py`
- `rules.py`
- `adventures.py`
- `updater.py`
- `security.py`
- `speech.py`
- `asr.py`

架构意图是：**route 负责 HTTP shape，service 负责用例，WebAPI 负责委托/组合，核心负责权威 mechanics。**

---

## 3.3 前端结构

当前默认前端位于 `frontend-v3/`（构建输出至 `static-v3/`，由根路径 `/` 托管，并支持经 `src/webui/ui_bundles.py` 与 [ADR-0018](adr/0018-frontend-bundle-hot-update.md) 签名的前端热更新包）。旧版 `frontend-v2/`（输出 `static-v2/`）已作为冻结兼容快照保留在 `/legacy/`，不再承接新功能开发。

`frontend-v3/` 采用 Vue 3 + TypeScript + Tailwind CSS + `reka-ui` 原语架构，并维护独立五语目录（禁止耦合 `@v2-i18n`）：

```text
frontend-v3/src/
├─ api/                 后端 API client 与共享类型（含可空 P2P 拦截点）
├─ components/          基于 reka-ui 的通用 UI 原语（DfModal/DfSwitch/DfPopover/DfTabs 等）
├─ composables/         带完整清理生命周期的副作用与跨页复用逻辑
├─ features/            跨页领域模块（create / rulesets / tactical-scene / creator / df-agent 等）
├─ i18n/locales/        独立五语 JSON 目录（zh-CN / en / ja / de / ru）
├─ layout/              全局 AppShell（左侧三分组导航 + 顶栏工具）
├─ pages/               路由级页面（overview / create / play / join / characters / lorebook / library / modules / rules / creator / memory / logs / plugins / settings / town / peer）
├─ peer/                实验性 WebRTC 玩家直连协议与房主桥接
├─ stores/              Pinia 应用状态
├─ styles/              设计 token 与基础样式
├─ router/              路由守卫与未保存表单防护
├─ App.vue
└─ main.ts
```

详见 [frontend-v3/README.md](../frontend-v3/README.md) 与 [FRONTEND_V3_COLLABORATION_SPEC.md](FRONTEND_V3_COLLABORATION_SPEC.md)。

前端的规则：

- 不复制后端 Content V2 逻辑；
- 不根据“名字像 D&D”推断规则能力；
- 对专业规则能力使用后端 `ruleset capabilities / available_intents`；
- 不把按钮是否显示当成权限检查；
- UI capability gating 只是体验层，服务端仍需重新校验。

> **冻结兼容层注记（`frontend-v2/` `/legacy/`）**：下文保留的 `frontend-v2/` 路径说明（如 `useRulesetGameplay.ts`、`useGame.ts`、`FriendJoinPanel.vue`、`styles/index.css`）描述 `/legacy/` 冻结快照的既有内部结构；新功能与前端缺陷修复一律在 `frontend-v3/` 实现并通过 `cd frontend-v3 && npm run check` 门禁。

规则 gameplay 投影由 `features/play/useRulesetGameplay.ts` 管理，复用 available-actions 同时同步声明式 panels 与动作目录。取数只要求后端声明 `authoritative_intents`，不依赖 `deterministic_combat` 或顺序/组合动作能力；战斗工具仍单独按战斗能力展示。game、viewer、GM 视角或 runtime 切换会立即清空投影并使旧请求失效；回合、规则状态信号与可见页面轮询负责刷新。

游玩状态同步由 `composables/useGame.ts` 管理。由于 [Cloudflare Quick Tunnels 不支持 SSE](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/#limitations)，`.trycloudflare.com` 玩家页每 2 秒通过原有 API 获取当前局快照，已有刷新未完成时跳过。本机和自定义域名沿用 SSE；P2P 优先使用原有订阅。轮询复用既有权限过滤、入口关闭处理和连接清理。

首页“加入好友”由 `features/peer/FriendJoinPanel.vue` 提供，`joinInvitation.ts` 在本地识别普通邀请链接与 `DFP2-` 直连码，不探测远端或消费凭据。普通链接保留原站点、部署路径、后端参数与席位凭据，经玩家明确点击后打开；直连码交给现有 P2P 流程，连接前仍需隐私同意。Hub 的入口开关只控制实验性直连，不隐藏普通链接加入。游玩邀请弹窗提供独立的官方联机文档链接，不携带游戏或邀请凭据。

全局样式通过 `frontend-v2/src/styles/index.css` 单一入口加载：共享基础与控件归
`shared.css`，应用和二级导航归 `navigation.css`，各页面的布局、状态与媒体查询归
`pages/<feature>.css`。组件内样式继续由所属功能维护；tokens、Tailwind 和 Markdown
保持各自边界。旧 `styles.css` / `styles/v2.css` 及多轮覆盖补丁表已退役，修改页面时
直接编辑所属样式，不再追加同页覆盖层。组织规则与外观对照方法见
[样式说明](../frontend-v2/src/styles/README.md)。

内容与管理栏目共用导航停靠契约；顶栏移出、二级导航接替及页面内菜单间距的约束与验收见 [工程规则 §14.1](ENGINEERING_RULES.md#141-navigation-layout-contract)。

剧本导入的 AI 整理由 `src/webui/services/adventure_ai_import.py` 拥有。`POST /api/adventures/script/ai` 在 owner 与 token 用量确认后，复用主模型生成服务，分段整理资料并返回 NDJSON 工作进度；客户端断开时取消当前模型调用。输出只允许剧情与参考资料，保持原冒险身份、规则绑定与 GM 可见范围，经原生 Adventure owner 校验后交给前端预览。采用草稿和发布保存仍是分开的操作，保存继续走已有 review/commit 契约。

---

# 4. 启动与 Composition Root

## 4.1 为什么拆 `web_server / composition / application / bootstrap`

DiceFrame 当前启动过程已经从“大型入口脚本”拆出四类 owner：

| 模块 | Owner |
|---|---|
| `web_server.py` | 环境入口、listener 实际启动 |
| `runtime_config.py` | 配置来源与写盘 |
| `composition.py` | runtime dependency graph |
| `application.py` | aiohttp app / middleware / routes |
| `bootstrap.py` | startup / recover / plugin / background jobs / cleanup |

这样做的核心价值不是“文件更短”，而是避免以下问题：

- import 一个模块就发生配置迁移写盘；
- listener 与游戏业务互相引用；
- runtime hot reload 只换一半依赖；
- route 构造业务对象；
- 测试启动逻辑必须真的开端口。

---

## 4.2 启动序列

```mermaid
sequenceDiagram
    participant WS as web_server.py
    participant RC as RuntimeConfig/ConfigStore
    participant CP as composition.py
    participant APP as application.py
    participant BS as bootstrap.py
    participant CF as common_factory.py
    participant PH as PluginHost
    participant REG as GameRegistry

    WS->>RC: load config / secrets / env
    WS->>CP: build composition state
    CP->>APP: create_app(dependencies)
    APP-->>WS: aiohttp Application
    WS->>WS: build listener plan
    WS->>WS: start HTTP/HTTPS listeners

    APP->>BS: on_startup()
    BS->>BS: sync built-in rules/worlds/adventures
    BS->>CF: build_subsystems()
    CF-->>BS: TRPGSubsystems
    BS->>PH: discover plugins
    BS->>CP: make_api(...)
    CP-->>BS: WebAPI
    BS->>REG: recover_all()
    BS->>WebAPI: recover economy outboxes
    BS->>PH: start_enabled()
    BS->>BS: start periodic save / embedding / docs / cert renewal
```

---

## 4.3 `TRPGSubsystems`

`src/common_factory.py` 定义当前核心 subsystem bundle：

```text
TRPGSubsystems
├─ registry            GameRegistry
├─ llm_client          LLMClient
├─ lorebook_store      LorebookStore
├─ lorebook_matcher
├─ memory_store        MemoryStore
├─ ruleset_registry    RulesetRuntimeRegistry
└─ handler             GameHandler
```

这是一条非常重要的 composition seam。

WebUI runtime reload 时，可以：

- 保留现有 registry；
- 保留 lorebook/memory；
- 重建 LLM client / provider 配置；
- 在候选 runtime 完整构造成功后切换。

它避免了“热重载模型配置时游戏实例被清空”。

`HubClient` 的生命周期由应用启动与关闭管理。模型运行时或仅 API 层重建时，配置控制器显式传入应用已持有的 Hub 客户端，保留直连信令和市场访问；保存模型、语音或生成预算不会将 Hub 重置为未启用。

需要注意，`EmbeddingClient` 当前不是 `TRPGSubsystems` 的顶层字段。`common_factory.py` 在候选 runtime 完整构造后把新客户端切到：

```text
MemoryStore.embedding_client
```

`GameHandler.lore_retriever` 再通过惰性 provider 复用这一**同一个**客户端。因此长期记忆和世界书语义检索共享：

```text
embedding_enabled
embedding_provider_ref
embedding_model
embedding_max_input
```

而不是各自维护第二套配置或第二个客户端。`LoreRetriever` 也不是新的状态 authority，它只是 `GameHandler` 内的检索编排组件。

---

# 5. Web Transport 与 Listener 拓扑

## 5.1 Transport 不是业务层

`src/web_transport/` 专门管理：

- HTTP / HTTPS；
- self-signed / Let's Encrypt 等证书；
- endpoint；
- listener topology；
- graceful lifecycle。

业务模块不得 import 它。

---

## 5.2 ListenerPlan

每个监听器由：

```text
ListenerPlan
- host
- port
- tls
```

描述。

例如一个实例可以同时有：

```text
0.0.0.0:8000  HTTP
0.0.0.0:8443  HTTPS
[::]:8000      HTTP
[::]:8443      HTTPS
```

每个 site 独立启动：

- 某个 host bind 失败，不自动判定其它 listener 失败；
- 失败必须记录；
- 不能因为 IPv6 失败就把 IPv4 正常 listener 一起当成失败。

---

## 5.3 内部插件 API 地址

插件通过 `TRPG_API_BASE` 调用 DiceFrame 自身 HTTP API。

问题在于：

- 外部主 listener 可能是 self-signed HTTPS；
- 插件普通 aiohttp client 未必信任该证书；
- 服务可能只监听 IPv6；
- 某个计划中的 listener 可能实际 bind 失败。

因此内部地址选择分两步：

```text
计划阶段：
internal_api_listener(plan)
    ↓
优先 HTTP
    ↓
同 scheme 下优先 loopback → wildcard → concrete host

启动后：
resolve_internal_listener(plan, started)
    ↓
验证原选择真的启动成功
    ↓
失败则从 started 重新选 fallback + warning
```

如果启动后的实际内部 base URL 与插件启动时的值不同：

```text
web_server
  └─ update PluginHost.base_env["TRPG_API_BASE"]
       └─ restart_api_consumers()
```

只重启：

- 已运行；
- 声明使用 `diceframe.http`

的插件，而不是全量重启所有插件。

---

# 6. aiohttp Application 与 HTTP 边界

## 6.1 Middleware 顺序

`create_app()` 当前组合的主要 middleware/response hook 包括：

```text
CORS
  ↓
Session
  ↓
Abuse Guard
  ↓
Authentication / Access Control
  ↓
Error Code Normalization
  ↓
Response Security Headers
```

同时 application 持有：

- `SessionManager`
- `AbuseGuard`
- `LoginAuditStore`
- `ConnectionPool`
- `SseTicketStore`
- runtime control
- web transport
- security transport service

这些都属于 Web application state，不进入 GameInstance。

---

## 6.2 Route ownership

HTTP routes 按 domain 注册，例如：

- games
- auth
- bot
- plugins
- security
- hub
- system
- updater
- speech / ASR
- generated images
- worlds
- rules
- adventures
- character cards
- avatars
- scene images
- maps
- generation
- SSE
- memory

原则：

```text
request parsing
    ↓
identity / auth extraction
    ↓
call WebAPI
    ↓
service / core
    ↓
serialize response
```

Route 不应自己：

- 结算经济；
- 决定 D&D 伤害；
- 操作 migration；
- 直接拼一套新的 LLM pipeline。

---

# 7. WebAPI 与 Service 架构

## 7.1 WebAPI 的定位

`src/webui/api.py` 仍然是一个很大的 facade，但架构上它的角色是：

- 统一暴露 JSON-safe application API；
- 组装 service dependencies；
- 将复杂用例委托到 `src/webui/services/*`；
- 把共享 registry/lorebook/memory/ruleset registry/handler 注入 service。

它不应该继续吸收具体业务实现。

---

## 7.2 Service 间调用

当前原则是：

> **WebUI service 不直接 import 另一个 service 来完成跨域 orchestration。**

跨域调用使用：

- dependency dataclass；
- callable；
- protocol；
- composition root 注入。

这样可以防止：

```text
characters -> turns -> payments -> characters -> ...
```

形成隐式循环。

---

## 7.3 典型依赖注入

以角色服务为例，WebAPI 构造：

```text
CharacterDependencies
├─ games
│  ├─ get_instance
│  ├─ parse_game_key
│  └─ save_instance
├─ rules
│  ├─ load_rule_by_id
│  ├─ load_rule_for_game
│  └─ ruleset_registry
├─ assets
│  ├─ lorebook
│  ├─ world template loader
│  ├─ avatar resolver
│  └─ generated image resolver
└─ economy hooks
   ├─ commit deferred effects
   ├─ schedule deferred scene image
   ├─ apply memory
   └─ reverse memory
```

Service 只拿它真正需要的 capability，而不是拿整个 `WebAPI` 当 service locator。

---

# 8. GameHandler：游戏编排层

`src/commands/game_handler.py` 是核心游戏编排 facade。

它组合：

```text
GameHandler
├─ CombatResolver            legacy/generic combat path
├─ DiceResolver
├─ PuzzleProcessor
├─ PromptComposer
├─ LoreRetriever             shared by round / swipe / KP Q&A
├─ GameFactory
├─ StateUpdateApplier
├─ ProgressionResolver
├─ RoundProcessor
├─ SwipeGenerator
├─ GameLifecycle
├─ StoryRecapGenerator
└─ KPQuestionResponder
```

## 8.1 为什么它不是 Aggregate Root

`GameHandler` 不拥有单局状态。

单局状态归 `GameInstance`。

GameHandler 的职责更接近：

> **Application / Domain Orchestrator**

它负责把：

- LLM；
- rules；
- lore retrieval / projection；
- memory；
- combat；
- state applier；
- lifecycle

串成完整流程。

---

## 8.2 安全入口与内部入口

一个关键架构事实：

- `process_round()` 是受保护入口；
- `_process_round_impl()` / `process_round_impl()` 只是内部实现 seam。

内部实现不保证：

- 获取正确 process lock；
- failure rollback；
- stale-run guard；
- failure persistence。

因此外部 transport / service 不应绕过安全入口直接调用内部 round implementation。

---

# 9. GameInstance：单局 Aggregate Root

## 9.1 核心职责

`GameInstance` 是当前单局游戏的权威 Aggregate Root。

它拥有：

- 游戏 identity；
- run identity；
- 玩家与 NPC；
- round state；
- action queues；
- legacy combat state；
- ruleset binding / state；
- adventure binding；
- economy；
- checks；
- manual rolls；
- narrative state；
- private/public logs；
- media references；
- rollback snapshots；
- health/degraded state；
- runtime concurrency locks。

---

## 9.2 GameState

当前状态机：

```mermaid
stateDiagram-v2
    [*] --> CREATED

    CREATED --> WAITING
    WAITING --> ACTIVE_ACTION

    ACTIVE_ACTION --> ACTIVE_JUDGMENT: 玩家行动完成 / 强制推进
    ACTIVE_JUDGMENT --> ACTIVE_ACTION: 判定 + 叙事提交成功
    ACTIVE_JUDGMENT --> ACTIVE_ACTION: abort_round_processing

    ACTIVE_ACTION --> PUZZLE
    PUZZLE --> ACTIVE_ACTION

    ACTIVE_ACTION --> PAUSED
    ACTIVE_JUDGMENT --> PAUSED
    PAUSED --> ACTIVE_ACTION

    CREATED --> ENDED
    WAITING --> ENDED
    ACTIVE_ACTION --> ENDED
    ACTIVE_JUDGMENT --> ENDED
    PUZZLE --> ENDED
```

这里需要区分两个概念：

### Judgment Abort

本轮已经进入判定，但处理失败：

```text
ACTIVE_JUDGMENT
    ↓
abort_round_processing
    ↓
恢复本轮进入判定前快照
    ↓
ACTIVE_ACTION
```

它不是“回滚一个已经完成的历史回合”。

### Historical Rollback / Swipe

对已经提交过的回合进行历史改写：

```text
authoritative history
    ↓
restore target snapshot
    ↓
cut discarded branch
    ↓
regenerate / apply new branch
    ↓
persist
```

这两个生命周期不能混在一起。

---

# 10. 单局并发模型

## 10.1 三层锁

GameInstance 当前的锁顺序：

```text
_authority_lock
      ↓
_process_lock
      ↓
_lock
```

含义大致是：

### `_authority_lock`

保护：

- 历史 rewrite；
- aggregate replacement；
- 高级 authority gate。

### `_process_lock`

保护：

- process_round；
- generate_swipe；
- 同局不能同时跑两条完整叙事处理流水线。

### `_lock`

保护：

- 较细粒度 state mutation；
- 行动队列/状态切换等 aggregate 内部操作。

顺序固定的目的，是降低死锁和逆序获取风险。

---

## 10.2 `run_id`

`game_key` 表示：

> “这是哪一局槽位”。

`run_id` 表示：

> “这个槽位现在是哪一次运行”。

例如：

```text
game_key = web:roomA:default

run_1    ---- restart ----> run_2
            same game_key
```

旧请求可能还持有 `run_1`。

因此 mutation path 必须检查：

```text
request.expected_run_id == current_instance.run_id
```

否则拒绝 stale write。

---

## 10.3 Aggregate Replacement

重开/重置不是直接在旧对象上逐字段清空。

正确语义是：

```text
Old GameInstance
     │
     ├─ lock authority
     │
     ├─ construct candidate
     │
     ├─ initialize candidate
     │
     └─ atomic registry replacement
                    ↓
             New GameInstance
```

这样，等待锁的旧 writer 恢复执行后仍然指向旧 object / old run，可以被 stale fence 拦截。

## 10.4 R5-c 推进边界决定

**c2：做。** `GameInstance.finish_judgment` 在同一段 `_lock` 内先校验
progression 可写性与 economy 模块，再依次调用同步的
`round_recovery.finish_judgment_locked` 和 `turn_state.start_round_locked`。
日志提交和下一轮开启之间没有 `await`，也不调用会重新取锁的公开 `start_round`。
已排队的状态锁 writer 因此只能在二者完成后观察到新日志、下一回合号与
`ACTIVE_ACTION`；等待锁时取消完成任务不会提交日志，提交后排队的取消者也不能
把它留在“日志已提交但仍在判定”的中间状态。这是状态锁内原子边界，不是整条
LLM 流水线的回滚事务；既有日志、快照、pending actions、检查/计时器和 SSE
投影语义继续由原 owner 负责。

基线特征测试在第 3 轮先排队 `finish_judgment`，再排队状态锁 writer；后者实际
读到了第 3 轮新日志与 `ACTIVE_JUDGMENT`，随后才开启第 4 轮。修复覆盖真实
WebAPI → GameHandler → RoundProcessor 流水线，以及等待取消、排队写入、未知
progression mode/schema 和 economy/combat module schema 的拒绝前不变性。

公开 `start_round(expected_run_id=...)` 保留锁内 run 检查，过期 token 在模块校验
前直接返回；`finish_judgment` 沿用无 token 的内部提交契约，run / registry identity
围栏仍由既有调用流水线负责。c2 不新增围栏参数，也不声称防住任意绕过 authority
或流水线围栏的直接写入。

其余决定（本次仅记录）：

- **c3：保持。** 权威意图经 `progression.advance_for_public_timeline` 推进公共
  日志时间线，使其编号连续；它不表示经过叙事状态机，不改成普通叙事开轮。
- **c4：不删。** `GameState.PUZZLE` 当前没有运行时进入路径，但它仍是持久化
  枚举值；删除需要迁移而没有本次收益，仅在枚举旁注明保留原因。
- **c5：保持 legacy/imported `game_time` 原值。** “永远为空”不成立：构造、codec
  与导入都可保留非空文本，reset 才清空。当前没有批准的显示格式或 locale 与逻辑
  时钟联动规则，不能据此派生覆盖、删除或迁移已有文本。WorldState 的 day/minute
  时钟继续独立拥有时间推进；两处既有上下文读取保持原样。
- **c6：不改。** lorebook 延迟门继续使用现有回合 tick；第二种推进模式及内容轨道
  的时钟适配另行设计，本次不涉及 R6。

---

# 11. 持久化架构

## 11.1 Save Projection

持久化 projection 的 owner 是：

```text
src/engine/game_state_codec.py
```

而不是把序列化逻辑继续堆在 `GameInstance.to_dict()`。

流程：

```mermaid
flowchart LR
    GI[GameInstance] --> ENC[GameStateCodec.encode]
    ENC --> SAVE[Persisted Game State]

    SAVE --> MIG[normalize / migrate]
    MIG --> DEC[GameStateCodec.decode]
    DEC --> GI2[GameInstance]
```

---

## 11.2 Persisted 主要状态

当前 codec 覆盖的主要类别：

| 类别 | 示例 |
|---|---|
| identity | game_key, run_id, memory_namespace |
| binding | world_id, rule_id, ruleset_runtime, adventure_binding |
| runtime state | ruleset_state, event_ledger |
| world state | world_state: facts / clock / scheduled_events / revision |
| player control | players[uid].control / away_control_policy |
| game lifecycle | state, round_number |
| participants | players, npcs, ready/away |
| actions | action_queue, pending_actions |
| legacy combat | combat_active, enemies, initiative |
| generic combat extension | combat_extension, round snapshots |
| narrative | scene, game_time, log, summary, key_facts |
| presentation prefs | language, difficulty, narrative_perspective, gm_style_override |
| economy | proposals / transactions / effects / outbox |
| checks | last_check, last_checks, manual_roll_requests |
| rollback safety | round_start_snapshot, round_entity_snapshot, death save outcomes |
| access | GM, player access, bot bind, room credentials |
| media | scene_image, map_background |
| health | health_events, health_status |
| private channels | private_log, table_talk |

不是所有 runtime-only 对象都会序列化，例如：

- asyncio locks；
- active tasks；
- timer task handles；
- transient in-flight context。

---

## 11.3 Persisted Schema Migration

当前：

```text
CURRENT_INSTANCE_SCHEMA_VERSION = 15
```

迁移必须顺序执行：

```text
v1 → v2 → v3 → ... → v15
```

而不是：

```text
if old_version:
    guess latest shape
```

当前重要 migration 历史：

| 版本 | 关键变化 |
|---|---|
| 1→2 | `run_id`、memory namespace、economy 基础形态 |
| 2→3 | durable external-effect outbox |
| 4→5 | 曾引入 purchase request/order |
| 5→6 | 清理已废弃 narration-priced purchase state |
| 6→7 | 收敛为 payer-confirmed proposals |
| 7→8 | 淘汰 transfer / fee / all_contributors surface |
| 8→9 | persisted manual roll requests |
| 9→10 | 明确 `play_mode` |
| 10→11 | manual roll purpose / target / comparison |
| 11→12 | Currency V2；内置 CoC dollar→cent |
| 12→13 | WorldState core；为旧存档创建显式空世界状态容器 |
| 13→14 | Player Control contract；旧席位无猜测地默认 `human` |
| 14→15 | `away_control_policy`；旧存档默认 `pause`，不静默交给 AI |

迁移实现：

- 先 `deepcopy`；
- 不修改 caller 原对象；
- 不支持的未来版本直接拒绝；
- 不确定的金额语义不猜。

---

## 11.4 Import 与 Identity Rebind

导入一个 save 不是“继续使用原 run identity”。

导入路径会：

```text
old game_key
old run_id
old memory namespace
       │
       ▼
rebind_imported_game_state_payload
       │
       ├─ new local game_key
       ├─ new run_id
       ├─ new memory namespace
       └─ rebind economy run_id
```

外部 memory store 本身不在存档包内，所以：

- 未投递 pending payload 可以转到新 namespace；
- 已投递 receipt 不伪装成新局已投递。

---

# 12. 完整玩家行动 / 回合流水线

这是 DiceFrame 最核心的运行链路。

```mermaid
sequenceDiagram
    participant P as Player
    participant R as HTTP Route
    participant T as turns.py
    participant GI as GameInstance
    participant CP as Check Planner
    participant DR as Dice / Rules
    participant RP as RoundProcessor
    participant LR as LoreRetriever
    participant PC as PromptComposer
    participant L as LLM
    participant AP as State Applier
    participant E as Economy
    participant S as Save
    participant M as Memory Outbox
    participant SSE as SSE / Clients

    P->>R: POST /action
    R->>T: submit_action
    T->>GI: validate actor/run/state
    T->>GI: persist action immediately

    alt multiplayer still waiting
        T-->>P: waiting
    else ready to adjudicate
        T->>GI: ACTIVE_JUDGMENT
        T->>RP: process_round()

        RP->>CP: plan structured checks
        CP-->>RP: candidate checks
        RP->>DR: server normalize / roll / validate

        alt luck decision pending
            RP-->>T: RoundNotProcessed(luck_pending)
        else checks complete
            RP->>LR: action + scene + location + present NPC
            LR->>LR: keyword + optional semantic + visibility + merge/rank
            LR-->>RP: matched lore entries
            RP->>PC: compose prompt + authoritative context
            PC->>L: GM request / stream
            L-->>RP: narration + protocol tags

            RP->>RP: stale run/economy/instance fence
            RP->>E: proposals / deferred effect gate
            RP->>AP: apply permitted state updates
            RP->>S: authoritative save
            S-->>RP: success

            RP->>M: drain committed memory effects
            RP-->>SSE: broadcast committed result
        end
    end
```

---

## 12.1 为什么行动先持久化

多人局中，一个玩家行动后可能需要等其他玩家。

如果 action 只存在 HTTP handler 的局部变量里：

```text
player A submits
server crash
player B submits later
```

A 的行动会丢失。

因此 Web/Bot action flow 在等待 barrier 前就把行动写入 GameInstance / save。

---

## 12.2 Multiplayer Barrier

多人不是“谁说一句就让 LLM 回一次”。

基本语义：

```text
current alive/present participants
       ↓
collect actions
       ↓
all required actors ready
       ↓
one judgment phase
       ↓
checks + one GM narrative
```

这保证：

- 同一 round 的多人行动可以一起判定；
- 不把先发消息的人变成隐性 initiative authority；
- GM prompt 可以看到完整本轮声明。

---


# 12A. Player Control 与 AI 托管 PC

这一节是 2026-09-17 合入 `main` 的重要架构变化。

## 12A.1 控制器不是角色

权威记录：

```text
players[uid].control
```

当前控制模式：

```text
human
ai
unclaimed
```

并包含：

```text
revision
temporary
resume_mode
```

它回答的是：

> **“谁在玩这个角色？”**

而不是：

> “这个角色是什么？”

角色本体仍然只有一份：

```text
GameInstance.players[uid]
character_sheet
ruleset_character
player:<uid> combat actor
```

切换控制器不会复制：

```text
HP
装备
状态
法术位
世界位置
战斗 actor
```

因此绝对不要为了 AI 托管创建：

```text
companion:<same-character>
```

否则会产生双份状态。

### 开发入口

```text
src/engine/player_control.py
src/webui/services/game_controls.py
src/engine/game_instance.py
src/engine/game_state_codec.py
src/migrations/instance.py
```

---

## 12A.2 `human`

真人负责该席位。

真人身份仍由现有 Web session / share / Bot 映射识别。

Player Control 不建立第二套账号体系。

---

## 12A.3 `ai`

服务器负责为该 PC 产生行动。

角色仍然是：

```text
player:<uid>
```

探索行动与权威 D&D 战斗使用不同生成通道，但最后都回到既有 authority。

---

## 12A.4 `unclaimed`

席位存在，但当前没有真人，也不由服务器 AI 玩。

它不应：

```text
阻塞真人 ready barrier
自动产生探索行动
```

是否进入具体权威战斗由战斗参与者规则决定，而不是 control record 自己偷偷加 actor。

GM 席位（创建时的第一个角色）不能是 `unclaimed`：它绑定房主会话、从不签发分享凭证，没有人能认领它。创建阶段若第一个角色解析为 `unclaimed`（逐卡选择或房间默认），服务端以 `GM_SEAT_UNCLAIMED` 拒绝整次创建；GM 席位只允许 `human` 或 `ai`（`GM_SEAT_CONTROL_MODES`）。

---

## 12A.5 控制变更安全边界

控制权变更不是任意时刻都允许。

服务端通过：

```text
control_change_block
```

检查当前阶段与是否存在在飞处理。

典型安全窗口：

```text
ACTIVE_ACTION
且没有正在执行的完整处理流程
```

否则：

```text
CONTROL_CHANGE_BUSY
```

并让调用方稍后重试。

---

## 12A.6 `control.revision`

每次控制权变化都推进 revision。

AI 行动请求发出前捕获：

```text
run_id
round
uid
control.revision
phase
```

LLM 返回后全部复核。

例如 AI 正在思考时玩家认领角色：

```text
ai → human
revision changed
↓
旧 AI 输出丢弃
```

这避免旧 controller 的结果污染新 controller。

---

# 12B. AI 托管探索行动

入口：

```text
src/commands/ai_player.py
```

探索 AI 玩家只生成：

```text
普通行动文本
```

它不直接生成可信：

```text
DC
攻击命中
伤害
骰子结果
世界事实
余额变化
```

流程：

```text
human_actions_ready()
↓
AI 为仍缺行动的 ai seat 生成行动
↓
GameInstance.add_action
↓
与真人动作进入同一 Check Planner / WorldState / RoundProcessor
```

---

## 12B.1 Human Gate

AI 并不是“看到自己没行动就立刻抢跑”。

AI 补行动发生在真人闸门满足后。

示例：

```text
A 已行动
B 仍是真人且未行动
C 是 AI
```

此时：

```text
human_actions_ready() == false
```

C 不应提前生成并推动回合。

只有需要等待的真人全部就绪后，才补 AI seats。

---

## 12B.2 每席位隔离

AI 玩家 prompt 只允许使用该角色可见的信息：

```text
自己的角色卡
公开剧情
自己的私密感知
明确对该角色可见的信息
本轮已声明行动
```

不应读取：

```text
GM 私密事实
gm_directives
别人的 private_log
未来剧情
```

---

## 12B.3 Persona

AI 托管是：

> **扮演这个角色。**

不是：

> “替真人计算全局战术最优解”。

System prompt 要优先遵循：

```text
身份 / 背景
性格
价值观
目标 / 动机
关系
个人经历
已知线索
当前身体 / 资源状态
```

角色卡仍是唯一 persona 来源。

不要新增第二份：

```text
ai_persona
```

去和 character sheet 漂移。

---

# 12C. 控制权变化后的即时 Resume

`human → ai` 写入成功后，系统不要求真人再额外发一条消息才能“叫醒”回合。

入口：

```text
GameControlService.set_player_control
        ↓
turns.resume_after_control_change
```

它复用已有 progression：

```text
检查 phase
↓
检查 human gate
↓
fill AI actions
↓
try_advance
↓
prepare checks / process round
```

禁止通过前端提交：

```text
空行动
假行动
```

来触发。

---

# 12D. AI 托管的 D&D 权威战斗

探索 AI 和 D&D 战斗 AI 不是同一类输出。

权威战斗中：

```text
AI-hosted PC
↓
AutomaticIntentRuntime
↓
structured intent
↓
validate
↓
resolve
↓
apply EventBatch
```

入口：

```text
src/rulesets/automation.py
src/rulesets/dnd2024/combat/
```

当前自动阶梯是确定性的规则逻辑，不使用 LLM 战术。

典型行为：

```text
治疗濒危
↓
攻击最近敌对
↓
合法移动
↓
Dodge
↓
End Turn
```

当当前 combat actor 正好被交给 AI：

```text
ruleset_gameplay.resume_authoritative_combat
```

复用同一 automatic-intent loop，直到：

```text
轮到真人
战斗结束
没有自动意图
```

不要另写第二套 AI combat loop。

---



# 12E. 行动闸门

真人自由文本、AI 席位提交和结构化意图的服务层准入共用 `src/engine/action_gate.py`。策略是检查函数的有序元组；顺序是契约，返回第一个非空拒绝码。共用检查实现不意味着三条路径的策略已经对齐，R4-a 收口检查，R4-b b1 对齐 AI 结构化意图门、b2 增加可选真人 run guard 后保留以下差异：

| 检查项 | 真人自由文本 `turns.submit_action` | AI 席位 `GameInstance.commit_ai_player_action` | 结构化意图 `ruleset_gameplay.submit_intent` |
|---|---|---|---|
| 席位存在 | `PLAYER_NOT_IN_GAME`，403 | `seat_removed` | 非 GM 为 `PLAYER_NOT_IN_GAME`；GM 绕过成员检查 |
| 控制权 | `submission_block` → `PLAYER_AI_CONTROLLED` / `PLAYER_UNCLAIMED`，409 | 必须仍为 ai 且 revision 一致，否则 `control_changed` | gate 不查；具体规则运行时校验 actor 控制权 |
| 结构化意图门 | 权威意图且不支持叙事回合或战斗 active → `STRUCTURED_INTENT_REQUIRED`，409 | 同一能力条件 → `STRUCTURED_INTENT_REQUIRED`；生成前预检、加锁提交时重算 | 本身就是 intent 路径，由规则运行时校验 |
| 死亡 | `is_dead` → `ACTOR_DECEASED`，403；入队仍有 deceased 兜底 | gate 不查；生成端跳过非存活席位，入队仍有 deceased 兜底 | 服务层不查；具体规则运行时按战斗 actor 状态校验 |
| 经济阻塞 | 先 await outbox 重试，再查经济；`ECONOMY_DECISION_PENDING`，409 | gate 不查；推进处仍有经济 barrier（R4-b b3 决定不加） | 无；权威 intent 的结算归规则运行时，不新增叙事 barrier |
| 阶段 | gate 仅拒绝 `ACTIVE_JUDGMENT`，`ROUND_PROCESSING`，409；原有暂停恢复与入队阶段规则保留 | `ACTIVE_ACTION`，否则 `phase_changed` | R5-c1：仅拒绝 `ACTIVE_JUDGMENT`，`ROUND_PROCESSING`，HTTP 409；在状态锁内检查 |
| run 一致 | 非空 `expected_run_id` 启用共享 `check_run_unchanged` 与 registry identity fence；过期返回 `STALE_RUN`，409 | `run_changed` | 无通用 run 检查；保留现有 runtime / version 验证 |
| 回合一致 | 无客户端 expected round 输入 | `round_changed` | 具体规则运行时的 `expected_version` 乐观并发 |
| 真人闸门 | 不适用，真人正在提交自身行动 | 有活跃真人且未交齐 → `human_gate_changed`；全 AI 桌无需等待真人 | 不适用，按权威战斗 actor 顺序 |
| 同源重复 | gate 外保留原有单人行动上限 / 多人修订上限 | `duplicate` | 具体规则运行时的 intent identity / `INTENT_ID_CONFLICT` |

真人完整策略顺序为：成员 → 控制权 → 结构化意图 → 死亡 → 经济 → 判定中。`HUMAN_FREE_TEXT_PRE_RETRY_POLICY` 与 `HUMAN_FREE_TEXT_POST_RETRY_POLICY` 拼成 `HUMAN_FREE_TEXT_POLICY`；服务层只在前段通过后，在原位置 `await _retry_external_economy_effects`，再执行后段。重试可能投递外部记忆并写入回执，不能放进同步 bool 回调；gate 的 `economy_blocked` 仅作同步、只读、懒求值查询。重试期间不重复前段检查，异常仍按原路径传播。

按 R4-a 的显式优先级例外，真人路径的规则加载 / runtime resolve 在成员和控制权检查之前；若两类拒绝同时成立，先返回 `RULESET_RUNTIME_UNAVAILABLE`。其他拒绝顺序、HTTP 状态、文案及 payload 字段保留；死亡和判定中响应新增 `error_code`。非成员仍返回原有 error-only 403（gate 内部码为 `PLAYER_NOT_IN_GAME`）：既有特征测试明确保护该响应无 `error_code`，因此没有照搬指南增加该字段。游戏不存在和策略之外的行动上限响应不变。

AI 的 stale 策略依次检查 run → round → seat → control → phase，完整策略再接真人闸门、同源去重、结构化意图门。`commit_ai_player_action` 继续在原有 `authoritative_write` 与 `_lock` 内先检查写入资格 / process lock，再同步评估完整策略并入队。为保留既有锁边界特征测试所用的 public facade，aggregate 先调用 `ai_player_action_stale_reason`（经 turn_state 委托 stale 策略），通过后执行 `AI_SEAT_COMMIT_POLICY` 的真人闸门 / 去重 / 结构化意图后段；两段拼成 `AI_SEAT_POLICY`，之间没有 await。gate 不获取锁、不写状态、不替代 aggregate authority。结构化意图的共享 `_context` 保留认证、GM effective identity、成员与规则运行时绑定检查；写入策略见下方 R5-c1。

R4-b b1 **决定：做**。特征测试以真实 D&D `combat.start` / EventBatch 激活战斗，再走 `turns._fill_ai_player_actions` → `GameHandler` → `commands.ai_player` → `commit_ai_player_action`；R4-a 基线上，真人已交齐的混合桌与全 AI 桌都会把自由文本入队，原有 `_ai_fill_gate_open` 只查真人 / 骰子就绪，不能拦住权威战斗。

服务层通过 `TurnDependencies` 当前规则与 runtime capabilities 提供同步、只读的 `requires_structured_intent` 查询，经 handler 和命令层原样传入 aggregate。命令层生成前按 AI 策略预检，初始受阻时不调用模型；最终提交在原有 authority / state 双锁内、旧拒绝检查之后重新读取当前 runtime、能力与 `ruleset_state.combat.status`，检查与入队间没有 await。因此生成中或等待锁期间开始战斗，旧结果也不会入队。engine 不解析 runtime，也不包含 D&D 分支。未知 / 不兼容 runtime，或已有 runtime binding 却无法加载规则时，查询返回拒绝，自由文本 fail closed（AI outcome 为 `STRUCTURED_INTENT_REQUIRED`，不新增 HTTP 响应）。无 binding 且无规则保留旧叙事路径；直接命令 / aggregate 调用省略参数或传 `False` / `None` 仍保持旧契约，需要动态保护的调用方必须传查询，不能缓存生成前的 bool。注入的 fill 实现必须接收并转发该关键字参数。

R4-b b3 **决定：不加经济 gate**。`try_advance` 已在推进边界阻止未结算经济事务，AI 行动只是在排队；提前拒绝可能让全 AI 且付款方也是 AI 的桌子无法继续处理。R4-b b4 的结构化意图阶段限制已由下方 R5-c1 实施。b2 真人 run 检查见下文。

R4-b2 决定实施可选真人 run guard：`turns.submit_action(..., expected_run_id: str = "")`；省略与空字符串完全保留旧路径，WebAPI 原有 `**kwargs` 委托即可转发，route / client 暂不传。非空时的刻意新顺序是：游戏 / runtime → 成员 / 控制权 / 结构化意图 / 死亡 → run → authority 准入与 run 复核 → outbox retry → run 复核 → 经济 / 阶段 → 行动上限 / 恢复 / 入队。因此原先的前置权限与错误优先级保留，stale 优先于 retry、经济、阶段和行动上限；stale 响应为 `{"ok": false, "error_code": "STALE_RUN", "error": "对局已重开，请刷新后重试"}`，HTTP 409，不投影成员、行动或经济数据。

只有带非空 token 的提交持有现有、task-reentrant `authoritative_write`，覆盖 retry、恢复、入队、保存及后续推进；等待 authority 后同时核对 run 和 registry 对象 identity，防止旧对象在 reset/restart replacement 后仍保留相同 run_id。`start_round`、`resume`、`add_action` 的新增可选 `expected_run_id` 在各自状态锁内委托共享检查；`add_action` 保留 bool 契约，stale 返回 False。服务在 await 返回后复核，过期时不继续恢复、入队或保存；推进 helper 在 AI 补行动、`try_advance`、检定准备及处理返回后也复核，禁止过期结果继续下一步或自动结算奖励，奖励循环每次结算前复核。注入 processor 抛错且 run 已变时，不对新 run 执行兜底回滚 / 保存。无 token 时不新增 authority 范围，也不向既有调用方传新关键字。

生产 `GameHandler.process_round` → `RoundProcessor.process_round` 直接 await，沿用提交任务；AI 填充也是逐席位直接 await，aggregate commit 在同任务重入 authority。processor 获取 process → state 锁，不创建并等待一个需要重新获取 authority 的子任务；摘要、场景图与幸运计时任务只后台调度，不在持有 authority 时等待其完成。自定义适配器不得持有父任务 authority 又等待一个需要 authority 的子任务；task-reentrant 不代表子任务继承锁。

保证范围是现有遵守 authority gate 的生产 reset/restart/rewrite：它们不能在带 token 的提交中途换 run。持锁时间包含 outbox、AI 和叙事等待，可能延后同局其他 authority writer。低层 `rotate_run_identity()` / `reset()` 本身并非统一 authority transaction；状态锁内的 guard 与 await 后复核能拒绝提交继续写入，但不能回滚任意注入 callback 内已经发生的外部投递或写入，也不承诺对绕过 authority 的任意并发 mutator 提供全局事务隔离。统一这些低层生命周期及所有 callback 的事务契约不在 b2 范围内；不把本次 run guard 宣称为全引擎原子事务。AI b1 策略未变；结构化意图阶段策略见 R5-c1。

R5-c1 **决定：做**。在 R5b `d1d64927` 上，真实 `RoundProcessor.process_round_impl` 停在 fake LLM await，同时经真实服务提交 D&D `combat.start`，无 token 和非空 run token 两种叙事提交都接受了该意图：回合从 3 变成 5，意图与叙事日志都编号 4。run / 经济围栏不能隔离这类同 run 写入。

`STRUCTURED_INTENT_POLICY` 现在按成员 → `check_not_judging` 检查。GM 只绕过成员检查，不绕过判定阶段；不新增死亡、控制权、经济或其他阶段限制。`submit_intent` 在实际 `_lock` 内、绑定迁移及任何事务写入之前重新评估策略；持锁覆盖绑定保存 await、事件应用、公开时间线与自动意图阶梯，所以排队期间转入判定也会拒绝。冒险 `adventure.node.complete` 同样受保护，但其 GM-only 授权仍先于阶段拒绝。拒绝使用服务 `code=ROUND_PROCESSING`，由 HTTP route 映射为 409，且不写状态、日志、资源、保存或记忆。共享 `_context` 只查成员，available-actions 与临时遭遇提案保持原契约（包括既有绑定兼容处理）。

控制权保存后的 `resume_authoritative_combat` 也在状态锁内、绑定处理与自动阶梯之前复核 `check_not_judging`，返回原 resume 契约的 `error_code=ROUND_PROCESSING`、`handled=True`、`resumed=False`；已经成功保存的控制权切换仍成功，拒绝只阻止后续战斗推进。普通 intent 附带的自动阶梯与其主事务共用状态锁。这里不改变 runtime 内部意图机制或叙事处理器自身的 director automation；不合并 `finish_judgment` / `start_round` 的两段锁（c2），不改 `game_time`。R4 membership-only 测试显式更新为 c1 契约，保留非成员优先和 GM 仅绕过成员的覆盖。

R4-a / R4-b b1 / R4-b2 未改变 persisted 形状；R5-c1 沿用 R5b 的实例 schema **21**，无需新增迁移。AST 守卫禁止 action gate 导入 webui / commands / rulesets，并禁止 engine 新增 commands 依赖；唯一既存例外是 `economy.py` 中导入 `commands.state_items.normalized_reward_entries` 的局部调用，待后续经济效果职责收口。

---

# 12F. 参与者视图

R6-a 的只读身份由 `src/engine/participant_view.py` 的 `Viewer` / `resolve_viewer` 统一解析，HTTP 适配位于 `src/webui/viewer.py`。`Viewer.kind` 为 `gm`、`seat` 或 `outsider`；解析顺序是：

1. `player_preview` 为真时，本局成员返回 `seat(user_id)`，非成员返回 `outsider(user_id)`；预览永远不是 GM。
2. `user_id` 为空且 owner 已登录时返回 `gm(gm_uid)`。
3. `user_id == gm_uid` 时返回 GM。
4. owner 已登录时返回 `gm(user_id)`。
5. `user_id` 在本局玩家中时返回席位；否则返回 outsider。

只有分享白名单内的路由会设置 `player_preview`。P2P 读请求使用 owner 凭据并携带 `user`、`share=1`、`delegate=1`，仍必须投影为玩家视图。Bot 不设置 owner 身份，按本局 GM / 成员判断。写路由沿用原有 `is_game_gm`；本节不扩大分享白名单或写权限。

| 编号 | 原泄露位置 | 内容与受影响者 | 处理 |
|---|---|---|---|
| L1 | `api_private_log` | P2P 玩家、owner 预览收到全部玩家私聊 | R6-a1 使用统一观看者 |
| L2 | `api_log` | 同上，错误启用 `include_internal`，下发 GM 指令 | R6-a1 使用统一观看者 |
| L3 | `api_detail` | 同上，错误下发 `gm_style_override` | R6-a1 使用统一观看者 |
| L4 | P2P `bridge.ts` 的 `game.detail` | 对端玩家收到房主 GM 详情 | R6-a1 使用玩家详情投影 |
| L5（撤回） | `api_combat_action` | 不是泄露：该路由不在分享白名单，仍以 owner 本人执行；P2P 不转发战斗操作 | 战斗功能缺口不在 R6 范围 |
| L6 | `services/logs.get_log` | 所有玩家收到世界、玩家与战斗快照，包含 GM 事实 | R6-a2 非 GM 日志白名单投影 |
| L7 | `services/characters.list_characters`（`GET /characters`） | 任何成员收到本局 NPC 原始记录（HP、阵营等级、AI 附加字段）与世界书全部 NPC 条目（含未登场者的名字、关系与完整描述） | R6-a3 非 GM 返回空 `npcs`；服务函数强制显式传入 `viewer_is_gm` |
| L8 | 控制权切换后的 `resume_after_control_change` | 空观看者收到其它席位的私密经济提案 | R6-a4 空观看者仅见公开提案；推进不猜测观看者席位 |

经济提案与手动骰的私密记录统一由 `src/engine/visibility_rules.py` 的纯谓词投影。提案对 GM、付款方、旧版 `uid`、收款方与任一出资人可见；手动骰对 GM、发起者与目标可见。两者的公开记录均对所有人可见，手动骰缺省可见性按公开处理；空观看者仅能看到公开记录。对局详情、回合结果、经济阻塞、SSE 签名、掷骰列表与 AI 上下文共用这些规则；GM 的叙事经济上下文仍只读取公开提案，防止私下交易进入公开叙述。

`get_log(include_internal=False)` 先保留既有 GM 指令过滤，再仅返回公开字段：`round`、`actions`、`player_actions`、`gm_response`、`state_changes`、`check_results`、`swipes`、`current_swipe`、`timestamp`、`story_recaps`、`scene_image`。快照、`pre_world_state`、`pre_adventure_progress`、`tags_summary` 及未知新字段默认不公开；新增公开字段必须显式加入 `PUBLIC_LOG_FIELDS`。`actions` 及列表形式的 `player_actions` 在过滤 GM 指令后，再按 `PUBLIC_ACTION_FIELDS` 仅投影 `user_id`、`text`；历史日志 UI 从文本解析骰子展示，并从玩家列表取得角色名，不需要 live-action 的修订或待掷骰字段。ActionRecord 的内部字段与未知新字段默认不公开；`player_actions` 的用户到文本映射保持原样。`swipes` 由叙事字符串构成，`check_results` 由独立的检定结果构造，不透传 ActionRecord。GM 日志保留原有完整响应与叙事清洗，投影不修改存档或原始日志。R6-a 不新增持久化字段，沿用实例 schema **21**；世界书内容投影另属 R6-b。

---

### 分享身份与 GM 席位

`WebAccessControl` 在分享身份进入路由前加固 GM 席位边界：非 owner 的分享请求不能使用该局 GM 身份，拒绝时返回 HTTP 403 与 `GM_SEAT_REQUIRES_OWNER`。GM 使用分享入口时须先登录 owner 或完成扫码配对；owner 预览、P2P 委托和 bot 认证保持原有规则。`POST /players` 不再将调用者会话改绑到 GM 席位；新会话 uid 由服务端独立随机生成，已有会话 uid 保持不变。本次不改变持久化形状，实例 schema 仍为 **21**。未配置访问密码的部署没有 owner 边界，不属于本次加固范围。

---

# 13. Check Planner 与服务端判定

## 13.1 Planner 的定位

`src/commands/check_planner.py` 使用模型理解：

- 哪个行动需要检定；
- 谁是 actor；
- target / opponent；
- intent 类型；
- 可能关联的技能/物品/NPC；
- economy purchase intent 等。

但它输出的是 **candidate plan**。

最终必须经过：

```text
normalize_check_specs
    ↓
server actor resolution
    ↓
rule/dice validation
    ↓
server RNG
    ↓
CheckResult
```

---

单人房主启用「亲自掷骰」时，系统先验证并保存本轮叙事检定请求，再进入等待状态。
房主用本轮确认标识掷骰。服务端保存结果后通知游玩页，幸运等后续选择完成后才续写。
可选择只掷自己的骰子或连 AI 席位一起代掷。未启用的旧存档及多人房间沿用现有的自动结算和揭示。
这项偏好适用于叙事检定。战斗运行时仍负责自己的动作与检定节奏。

## 13.2 Actor Resolution

当前 planner 支持明确 actor：

```text
player:<uid>
companion:<id>
```

以及精确玩家/队友名称匹配。

规则：

- 唯一匹配：可用；
- 多个同名：拒绝；
- 不存在：拒绝；
- 普通 narrative NPC 不能因为名字“像队友”就变机械 actor。

---

## 13.3 Context 不是 Authority

Planner 可以看到压缩后的：

- inventory；
- equipment；
- NPC；
- relationships；
- recent purchases；
- companions；
- recent narration。

这些只是帮助语义理解。

例如：

> Planner 看到“背包里有撬棍”，不代表它有权直接把撬棍数量改成 0。

真正 mutation 仍走 state applier / ruleset runtime。

---

## 13.4 Skill `effect`

角色技能支持：

```json
{
  "name": "调查",
  "value": 60,
  "effect": "擅长从凌乱现场识别不自然的缺口"
}
```

`effect` 当前是：

> **描述性 metadata，不是 mechanics。**

Planner 只有在：

- 玩家行动文本明确命中技能；
- 或客户端明确 selected_skill

时才附带 effect。

它不能改变：

- 技能数值；
- DC；
- advantage/disadvantage；
- 骰子；
- damage；
- HP；
- status；
- resource；
- inventory。

未来若某个技能需要真正的机械效果，应进入 ruleset runtime / rule catalog，不应扩大 `effect` 自由文本的 authority。

---

# 14. Manual Roll 子系统

手动骰不是简单前端随机数。

当前 owner：

```text
src/webui/services/manual_rolls.py
```

请求持久化到：

```text
GameInstance.manual_roll_requests
```

每个请求包含：

- request id；
- `operation_id` 幂等 identity；
- `run_id`；
- round；
- created_by；
- targets；
- formula；
- purpose；
- target/comparison；
- visibility；
- results。

---

## 14.1 Purpose

当前：

```text
free
check
contest
```

### free

普通独立骰。

默认不注入之后的 AI GM 上下文。

只有 API 明确传 JSON boolean：

```json
true
```

才会进入 AI context。

字符串 `"true"` 或数字 `1` 不算。

### check

有 target/comparison，服务端产生 success/failure。

### contest

完成所有目标后服务端比较 totals，形成 winner/loss。

`check / contest` 结果强制进入后续 AI context，因为它们已经成为权威桌面事件。

---

# 15. LLM 子系统

## 15.1 模块边界

```text
src/llm/
├─ client.py
├─ context_builder.py
├─ parser.py
├─ protocol.py
├─ structured_context.py
├─ tools.py
├─ turn_context.py
└─ turn_policy.py
```

LLMClient 负责 provider-facing 能力。

官方 OpenAI 的 GPT-6.2 Astra 和 Sol 通过 `src/llm/openai_responses.py` 请求 Responses API。这个适配器转换消息、工具和流式事件。回合历史和工具执行仍由 DF 管理。

Prompt / turn orchestration 则主要在：

```text
src/commands/
├─ prompt_composer.py
├─ round_llm.py
├─ round_processor.py
└─ ...
```

---

## 15.2 PromptComposer

`PromptComposer` 是 GM prompt 的集中 owner。

最终 prompt 由以下层次组成：

```text
base GM system prompt
    +
current rule appendix
    +
difficulty instructions
    +
resource protocol appendix
    +
effective GM narration style
    +
plot tracker
    +
multiplayer authority scope
    +
narrative perspective
    +
ruleset advancement instructions
    +
language instruction
```

一个非常关键的规则：

> `instance.rule_id` 是已经开局后的权威规则选择。

World template 的 `default_rule` 只负责创建页默认值，运行时不能把玩家选定的规则悄悄换回世界默认规则。

---

## 15.3 Runtime LLM Projection

专业 ruleset 可以通过：

```text
runtime.build_llm_view(instance)
```

向 generic LLM context 增加 authoritative projection。

因此正确关系是：

```text
Generic game context
      +
Ruleset authoritative read-only view
      +
WorldState / Hybrid Lore projection
      +
Memory
      +
Current actions/checks
      ↓
LLM
```

而不是让 context_builder 自己 import D&D 并计算 D&D 状态。

玩家在高级角色中心写的人物资料（`ruleset_character.profile`）也只能由该规则投影：D&D 2024 在 `build_llm_view` 的 `sheet.narrative_profile` 里给出有界摘要（`src/rulesets/dnd2024/narrative_profile.py`，按字段与总量双重截断，`notes` 不外传），开局叙事通过可选 `NarrativeProfileRuntime` 取同一份摘录。资料是呈现文本，`hp` / 资源 / 等级仍只来自 canonical 机制字段；generic engine 不读也不修 profile。

---

### TurnContextPlan 与 legacy 等价包装

`src/llm/turn_context.py` 定义面向单个 AI 消费者的 `TurnContextPlan` / `TurnContextSection` / `TurnContextTrace` 与唯一渲染出口 `render_turn_context_plan(plan)`。每个区块显式携带 `kind`、`trust`（`authored_source | authoritative | derived_memory | runtime_guidance | untrusted_player`）、`requirement`（`required | optional`）、`consumer`、`budget_chars`、`provenance`、`overflow` 与段间分隔符；未知枚举、跨消费者区块或重复 id 在渲染前 fail closed。R3a-1 只把现有主叙事 legacy 装配包成 `recipe="legacy", consumer="main_narrative"` 的计划：`context_builder.build_context()` 仍按既有顺序、预算与收缩逻辑产出各段，再经同一渲染器拼接，输出与旧实现逐字节一致；player-safe Q&A 不使用这套计划。GM-only context trace 保留全部既有字段，并追加 `turn_context`（各节实际文本、预算、信任/必需性/溢出策略、`omitted_reason` 与 `omitted` 省略记录）；`omitted` 记录被 Lorebook 预算裁掉的条目与超窗收缩为空的段落。计划与 trace 仅保存在内存中，不新增存档字段；`build_player_safe_context()` 仍不写 GM trace。R3a-2 的 structured recipe 只在已绑定 bundle manifest 显式声明 `context_recipe: structured` 时启用（`AdventureSceneContext.turn_context_view()` 解析并返回 R1 `project_scene_sources()` 投影；旧包、旧存档、Plan v1、自由跑团与缺省 `legacy` 均继续走 legacy，不叠加两套配方）。`src/llm/structured_context.py` 以 `recipe="structured", consumer="main_narrative"` 装配显式白名单：场景控制、基础场面与在场资源、R1 inline `module_source`、全部合法 active 的 `resolution`、权威状态/世界块、玩家发言、可信指令与结尾提醒为必需区块；简短回顾、reference 索引、队伍背景/pins、历史为可选区块，按剩余空间整块取舍并记入 `omitted`。structured 不装配 Lorebook、plot tracker、legacy key facts/confirmed、旧 scene referenced_entities 与重复的 World 正文副本；必需区块精确总长超过窗口时抛 `TurnContextBudgetError`（`failure_reason=context_budget_exceeded`，含 `increase_context_window` / `manual_gm_review` / `narrow_scene_focus` 恢复选项），回合回滚且不调用模型。`src/llm/turn_policy.py` 提供 `economy | standard | enhanced` 服务端执行档位、provisional work profile、按结构化状态归类的工作类型与 provider 能力发现；档位只记录/限制工作数量与时机，不改变投影、规则、权限或秘密边界，不静默升档；未声明可靠工具调用的 provider 只支持自动内联资料，能力限制写入 trace 并通过 `provider_capability_notice()` 供开局说明，不能以自由文本冒充工具循环。

## 15.4 Player-safe Q&A

面向玩家的 GM/KP 问答与完整 GM context 是分开的。

普通主持回合通过 `src/llm/private_perceptions.py` 读取近期角色感知，按角色 ID 和回合标明归属。
角色提及旧线索时，主持上下文优先收录该角色私录中与本轮行动文字匹配的观察。重生成旧轮时使用该轮保存的行动。
该区块适用于所有世界和规则，不要求绑定冒险；它只提供历史观察，不修改背包或世界状态。
区块最多占上下文窗口的 5%，上限为 3000 字符。预算不足时按完整记录取舍，最终收缩时整块移除。

感知来源使用完整的有效历史，不受公开对话的最近回合数限制；历史重生成则服从 `history_override`。
现有感知记录只有回合号，无法对应 swipe 版本，因此改写过的回合暂不注入。
主持提示要求保留观察中的不确定性，并按角色隔离私密知识。

`build_player_safe_context()` 用受限上下文，避免：

- GM 私密 directives；
- hidden facts；
- 不应对该玩家公开的内容

从完整 GM prompt 中泄漏。

桌外问答并没有第二套世界书检索。`KPQuestionResponder` 复用 `GameHandler.lore_retriever`，但以玩家视角运行：

```text
viewer_is_gm = false
mutate_timers = false
```

候选 Lore 在语义排序前就先做 `visible_to` 过滤，避免隐藏条目仅因为向量相似而进入 player-safe candidate set；计时状态使用副本，因此桌外提问不会推进 sticky / cooldown / delay。玩家安全投影继续保留：

```text
type
tier
unreliable
name
content
```

但不输出内部 canonical lore entry ID，避免 `npc_traitor_mary`、`clue_real_murderer_john` 这类 ID 本身泄漏幕后信息。GM 完整上下文仍可保留 canonical ID 用于诊断和一致性。

---

### 15.4.1 当前冒险场景与目标

Adventure v2 的当前剧情上下文由 `src/adventures/scene_context.py` 拥有。WebAPI
组合层向 GameHandler / PromptComposer 注入应用持有的来源解析器；领域投影核对
包来源、版本、digest 和世界绑定，读取模块的只读 `progress_snapshot()`，不创建
缺失槽位、不生成计划、不推进节点。普通回合、开场、恢复叙事与玩家问答复用这条接缝。

GM 视图包含当前节点、相关目标及一跳后继候选；候选不等于已解锁。玩家和 AI
席位只获得当前公开节点、已知节点相关目标及完成状态，不携带 canonical ID、
NPC/遭遇引用、transition 条件或 outcome。公开但尚未激活/完成的节点不会因
`visibility=public` 自动进入模型上下文。个人和队伍问答原有的私密知识隔离继续生效。
对局 Adventure 查询同时提供 `adventure.scene_objectives`，与模型使用相同投影。

上下文拼接为该块分配最多窗口的 10%、上限 4096 字符，并优先保留目标、裁剪描述；
开场/恢复的专门叙事请求同样限制该块最多 4096 字符。不增加额外模型调用。
历史 swipe 通过模块所属的回滚钩子恢复该轮 `pre_adventure_progress`；缺少该进度或角色快照的 v2 历史
拒绝重新生成，避免把当前分支的未来目标带回过去。包解析失败时玩家获得空投影，GM
获得不可用提示；正常的绑定/运行准入仍由既有权威路径负责。

v1 经可选 `CurrentSceneRuntime` 由绑定的规则运行时提供当前步骤；D&D 适配器读取副本，
不向玩家暴露未来步骤。无绑定的自由对局使用下述运行计划；失效的冒险绑定不会回退到自由计划。

### 15.4.1.1 通用剧情包

`src/adventures/compatibility.py` 拥有冒险兼容准入。graph v2 可声明独立的
`core:adventure >= 1` 叙事 profile；它不是角色规则注册。legacy adapter 与
D&D 均通过 `adventure_formats` 声明 v2，CoC/自定义规则不依赖显示名称分支。
`narrative_validation.py` 在 loader 边界拒绝未来 profile、v1、规则专属 gate、
机械遭遇/奖励与伪装成 reference 的机械字段；受限的外部纯文本来源记录可保留。
具体规则包继续匹配原 runtime/version/format，旧包、绑定、digest 和 migration 不变。
目录、建局、绑定与 D&D 加载复用同一兼容判定；模组安装仅在 Adventure 要求内识别
通用 profile，插件 `requires` 仍须解析真实规则运行时。隐式规则内容目录的默认 owner
没有随新冒险默认值改变。显式 user 目录尚不存在时也保留其 owner，避免写入内置模板。

仅已知的 `adventure.node.complete` 和 `adventure.choice.request` 在通用应用服务执行，
不要求规则具备战斗意图能力；仍检查成员、GM/actor、阶段、绑定与持锁保存，失败或取消
恢复世界、进度和经济。其它旧规则结构化意图不放开。前端创建页与内容库复用兼容 helper。
见 [ADR-0009](adr/0009-universal-adventures.md) 与[作者契约](adventures/UNIVERSAL_ADVENTURES.md)。

### 15.4.1.2 源文库与块级来源证明

规则中立的源文库是 graph v2 包内的只读实体：`content/source_sections/<id>.json` 与
`content/source_blocks/<id>.json`，经 `AdventureBundleLoader` 加载并在 bundle 边界校验。
节点与场景/NPC/遭遇目录资源通过冻结四字段 `source_refs`（`ref`、`role`、
`conditions?`、`usage_hint?`）引用源块或章节；`role` 限于 `narration`、`gm_guidance`、
`resolution`、`reference`，`reference` 必须带 GM 专用 `usage_hint`。运行时
`SceneProjection` 按焦点、场景与条件规则把引用投影给服务端 GM；玩家视图剥离源文、
章节路径与内部 ref。

每个 `source_block` 以 `provenance.kind` 区分来源，三类块共用同一实体与投影：
`authored`（作者原创，必须正整数 `revision`，不得携带物理 `evidence`）、`extracted`
（导入抽取，有序非空六字段证据，`revision` 可省略）与 `adapted`（翻译/改编，必须
`revision`、`relation: translation | adaptation` 与原始证据）。编译产物携带
`text_sha256`（精确 UTF-8 文本摘要，作者不手填）。旧版无 `provenance` 但具完整合法
证据的 bundle 按 extracted 兼容读取且不写回；无证据旧块拒绝加载，不能洗成原创。
缺失或未知来源一律 fail closed。

场景锚点（R1-5）与进度分离：`progress["scene_anchor_ref"]` 是 GM 显式场景选择
（`scene:<id>`，只由服务端命令 `set_scene_anchor`/`clear_scene_anchor` 写入，AI 模型
无写通道；旧档缺键等同未设置，非法存档值 fail closed）。每轮投影按「GM 显式锚点 →
合法显式焦点节点的场景 → 调用方注入的权威位置 `position_scene_ref`」确定基础场景；
都无则 `scene_status = "unresolved"`，不沿用失效或指向别处的旧焦点。基础场景实体
决定 `current_scene` 与其在场资源（场景自身及 `npc_refs`）；只有与锚点场景匹配的
active 节点成为剧情覆盖候选——显式焦点兼容则优先，恰一个候选自动覆盖，零个为自由
场景，多个候选只列出 `plot_candidate_node_ids` 而不自动合并。GM 显式锚点与合法显式
焦点指向不同场景时记录 `scene_anchor_conflict`，保留基础场面并暂停剧情覆盖。基础层
与覆盖层资源的 `source_refs` 同受 role 路由、条件四态与组合预算约束（超窗 fail
closed），投影只读、不推进 activation。

源文库编译与交付闸门（R2-2）：导入器 `df-import` 把 Plan 的 `source_library` 确定性编译成上述源实体（`automation_level: "reference"`、`source_ref: "module:<plugin_id>"`），原样复制 `provenance` 并现场计算 `text_sha256`；`index_only` 记录只允许被 `reference` 角色引用，`dropped` 记录不写入包且不得被任何节点、交叉引用或父节引用。纯 `authored` 原创计划可省略 `source` 声明；`source_library` 与 `world.book.entries` 互斥，source-backed 包不写 `content/lorebooks`、manifest `lorebooks` 贡献或 `primary_lorebook_ref`（写 `starter_lorebook: []`），legacy Book 包输出不变。节点 `source_refs` 透传到 `adventure.json`。doctor 重算期望实体并双向比对（缺失、多余、篡改均阻断），再做静态预算检查（内联块 ≤1200 字符、每节点 resolution ≤1、index_only 仅 reference）与可选的工作区证据重验；公开报告只含路径、码与计数，不回显正文、标题或内部 ref。

共享源文读取与 Assistant 迁移（R3b-1）：`src/adventures/source_reading.py` 的 `AdventureSourceReader` 提供规则中立的只读语义：目录（仅标题/路径/块计数，不含正文）、精确块读取（完整正文，不做 600 字预览截断）、章节按完整块分页续读（`cursor` 必须属于当前章节，永不返回半块）、显式关系（父/子章节、`see_also` 出边与显式反向引用）及限定章节子树的有界检索（只返回逻辑块 ref/名称/路径，不返回片段正文）。`src/adventures/source_reading.py` 的 `AdventureSourceService` 在任何解析/读取前强制严格 GM 身份、当前 `run_id`、已绑定冒险与 `binding_matches`；成功响应统一携带 `run_id`、冒险身份（`adventure_id`/`version`/`content_digest`）与请求 ref。Assistant 的 `query_module_knowledge` 不再以 600 字裁剪输出 `source_block`/`source_section`，源文读取改由新工具 `read_adventure_source` 调用同一 GM 服务；玩家安全路径与玩家 API 不暴露该服务。

主叙事只读源文查阅（R3b-2）：仅 `context_recipe: structured` 且 `context_trace` 已有结构化执行信息时，`AdventureSceneContext.turn_context_view` 附带只读 `AdventureSourceReader`，`round_processor` 依投影 `sources.references` 生成白名单交给 `call_llm_with_tag_retry`，在流式/非流式生成前运行 `src/commands/source_lookup.py` 的有界只读循环。循环要求显式同意（`TRPG_SOURCE_LOOKUP_CONSENT` 默认开启、显式 `0` 关闭）、provider 同时声明 `tool_calls` 与 `on_demand_source_reading` 且 `call_tools` 可用；请求数上限为 `min(max_tool_calls, max(1, max_model_calls - 1))`，累计读取不超过 `max_source_reads`；每个 ref 必须精确属于当前投影 references，越界记 `rejected_refs`；块返回完整正文，章节返回首页完整块并在未读完时标注 `next_cursor`；读取失败/调用异常只降级本轮并记明状态。查阅结果仅以本地化临时区块追加到本轮 user context，不写存档、不推进进度、不公开或写入世界状态；GM-only `context_trace.source_lookup` 记录状态、档位、工作类型、每次调用 token/工具调用/错误、读取与拒绝/失败明细，`execution` 合并 `source_lookup_status` 与 `tool_calls`。`src/llm/source_lookup.py` 只提供本地化的提示、工具 schema 与原文区块渲染。

其他 AI 消费者源文投影（R3b-3）：`src/llm/consumer_context.py` 从同一 `SceneProjection` 按消费者生成只读 `TurnContextPlan` 与数据载荷。`check_planner` 仅取 `inline` 中 roles 含 `gm_guidance`/`resolution` 与 `sources.resolution` 的完整块正文（`adjudication_sources`，排除 `narration` 朗读、reference 目录、回顾与历史），由 `round_checks` 从 `PromptComposer.turn_context_view` 取 structured 投影传入 `plan_round_checks`/`_planner_context`；legacy 不追加该字段。`completion` 消费者获得全部合法 active 节点的 resolution（含非聚焦 active）与可选本局状态，供仍承担完成评估的主叙事与后续独立评估器使用。`quality_review` 通过 `build_quality_review_plan`/`quality_review_payload` 获得候选对应源文（完整块与 roles）和公开/秘密边界（`public_refs` 为 `narration`，`gm_only_refs` 含 `gm_guidance`/`resolution`/`reference`）；`review_narrative_semantics` 仅在 structured 投影存在时把这些字段放入复审 packet，并新增 `secret_leak`/`contradicted_source_text` 问题码，复审仍 fail-open 仅作提示。各消费者区块互不混装，legacy 路径保持原样。

NPC 显式角色视图与对白隔离（R3b-5）：`actor_view` 与 `source_refs` 同级，只允许声明在 `npc` 目录资源上，含 `knowledge_refs`（角色规划可知）与 `dialogue_refs`（对白写手可表达）两个裸源文目标 ref 白名单；目标必须已在包内且属于该 NPC 自身 `source_refs`，不复制正文、不改变四字段闭集、不引入 `is_lie`。未声明 `actor_view` 的旧 NPC 不给角色消费者推导任何白名单（fail closed），GM 投影与 legacy 行为不变。`src/adventures/actor_view.py` 提供 `gm` / `actor_planning` / `dialogue_writer` 三消费者投影及 `restrict_projection_for_dialogue`：对声明角色视图的在场 NPC 从 `sources.inline`/`resolution`/`references` 与工具查阅白名单中剥离 GM-only 条目，只补入当前条件适用的 `dialogue_refs`。`AdventureSceneContext.turn_context_view` 同时给出裁定用 `projection` 与对白写手用 `dialogue_projection`；主叙事最终序列化上下文和 R3b-2 查阅 `read_scope` 只消费后者，质量复审消费 `adjudication_projection`，人类 GM 只读 `AdventureSourceReader.relations("npc:<id>")` 可同时看到真相、动机、知识、可说与揭穿条件。条件未知或求值失败一律排除并留痕，不自动公开或揭穿；本局新知由 run state 表达，静态块不变。Plan `adventure.npc_entities[].actor_view` 经 `plan_check_v2`/`v2_source`/`v2_build` 透传，「失落灯塔」守塔人样例已声明该视图。

制作工作台源文创作与批量引用（R4-1）：`src/webui/services/adventure_workbench.py` 的 profile descriptor 增规则中立 `source_authoring` 段（`src/content_modules/source_authoring.py`），声明三类 provenance（`authored` 无 evidence、`extracted` 要求有序 R1 六字段 char 级 evidence、`adapted` 保留原始 evidence 与改编关系）、章节/逻辑块/引用键集、`actor_view` 白名单键与批量上限；共享引用标注 `pending-r1-6`，只按 R1-6 契约校验与展示，不做全局搜索或隐式回退。空白创作入口 `source: "blank_authored"` 由 profile adapter 的 `blank_authored_template` 生成最小纯 authored Plan v2（无 PDF、无 `source`/`world.book`），`normalize_plan_v2` 不再为纯 authored 计划注入空 `source`，CLI `plan-check` 与网页 review 对同一草稿一致。纯展开/差异算法在 `src/content_modules/source_ref_batch.py`：以 `(ref, role)` 为编辑身份，已有条目保序原位更新、新增追加、删除仅精确移除同身份；`source-refs/preview` 返回候选 digest、引用块名称/章节路径、逐节点 insert/update/delete/unchanged、排除目标与全部 issues，不写盘；`source-refs/apply` 重查 `base_digest`（陈旧 409），按当前节点 ID 重定位下标并为实际变化节点生成单个完整 `source_refs` 替换 op，经 `apply_plan_patch` 一次原子提交，>100 实际变化或单节点 >16 条整批拒绝，敏感 role 不默认整章扩散。`actor-view` 路由独立维护 NPC `knowledge_refs`/`dialogue_refs`，目标须属于该 NPC 自身 `source_refs`；任何成功 patch 清旧 review/install 结果并需重新审核，修订历史与审计日志不进入 Plan、编译产物或公开 report。

完整战斗审计与已有裁定 UI（R5b-2）：`combatAuditModel.ts` 对服务端权威 `recent_combat_events` 做纯筛选（类别/角色/文本）与时间正序回放，UI 不保存第二份战斗状态；`CombatRecentEvents.vue` 同时支持浮层与常规视图。`CombatAdjudicationControls.vue` 仅向 GM 呈现已有权威裁定命令 `combat.set_cover` / `combat.set_obscurement` / `combat.set_door` / `combat.set_surface`，枚举与目标严格来自服务端战斗投影（门只取 `board.walls` 中 `door` 墙），提交附 `expected_version`，非法或缺目标禁用、过期版本由服务端 fail closed；条件裁定、财宝与 quick controls 保留不变，不补造缺失的 roster/先攻/资源命令。

战斗选中单位档案与遭遇上下文（R5b-1）：GM-only `gameplay.combat.stat_blocks[actor_id]` 与战斗实例 `actor_id` 严格同键，玩家载荷仍无 `stat_blocks` 整条键。模板档案绑定只在 `combat.enemies[enemy_id]` 显式声明 `ref`/`template_id`/`profile_id` 且带 `npc:`/`monster:` 身份时映射到 R5a-3 `/gm/actor`，绝不按名称猜测；缺失绑定 fail closed。V3 `combatActorContext.ts` 与 `CombatEncounterContextPanel.vue` 同屏呈现 stat block 原文（特质/攻击/动作/反应）、遭遇战术与特殊触发、关联源文、战后 resolution 只读摘要，并提供打开统一档案抽屉的入口；实时 HP/AC/conditions 始终来自 `combat.actors`，模板文本不覆盖实时值，不建立第二份战斗状态，不改战斗结算。

统一 NPC/怪物档案（R5a-3）：`AdventureGmWorkbenchService.actor_dossier` 在同一 GM/绑定/run_id 门内从不可变模板与 run state 派生四视图（`roleplay` 同时给出 GM 真相 `truth`、角色可知 `knowledge`、可说对白 `dialogue` 与 `exposure` 使用提示；`mechanics` 只读模板 statblock，无则明确空；`run` 给出本局已知/已揭示/活动与关闭节点；`source` 给出 `source_refs`、`actor_view`、provenance/evidence 与 see-also），旧 NPC 无角色视图时 fail closed，实例读操作不回写模板。GM-only GET `/api/games/{game_key}/gm/actor?ref=...` 对玩家/匿名 403、越界 404、陈旧 run/绑定变更 409，玩家无秘密卡面。V3 `useActorDossier` 以单一活动身份供四处入口共用，`ActorDossierDrawer.vue` 用四视图 DfTabs 呈现扮演/机制/本局/来源，经 `resolveRulesetUi(runtimeId, ruleId)?.actorDossierPanel` 消费规则集只读机制卡（DND 卡在 `features/rulesets/dnd2024/ActorDossierMechanicsCard.vue` 注册），不改 `CharacterFullDossierModal`。

人类 GM 当前场面与源文读取投影（R5a-1）：`src/webui/services/adventure_gm_workbench.py` 的 `AdventureGmWorkbenchService` 通过显式 `GmSceneWorkbenchDependencies`（由 `WebAPI.gm_scene_workbench()` 在组合根装配）消费与 AI 主叙事同一 `AdventureSceneContext.turn_context_view` 投影与 `AdventureSourceService`；`current_scene` 的 `scene_view`/`projection`/`dialogue_projection`/`actor_view_boundary` 与 AI 同源，进度取自同一 `adventure_runtime_state.progress_snapshot`，`ai_audit` 只白名单输出 `recipe`/`consumer`/`execution.tier`/`source_lookup_status` 与 token 计数，不暴露模型凭证。四只 GM-only 只读 GET 路由（`/api/games/{game_key}/gm/{scene,source,relations,search}`）不穿透 `_api.*`、不改存档；深链为裸目标 ref（`source_block:`/`source_section:`/`scene:`/`npc:`/`handout:`/`node:`），块全文不截断，章节按完整块分页且游标必须属于当前章节，检索只返回 ref/名称/路径候选。共享来源标 `pending-r1-6`，缺包或绑定变更返回 `available=false` 与具体 `reason`，不混读别的冒险资料；写操作仍走 R1-5/R3b-4 命令，旧 adventure projection 路由不变。

包内共享库与存档内容闭包（R1-6）：content-pack 在 `plugin.json` 显式声明 `shared_libraries`（`library_id/version/path/digest`），目录存在不自动加载，`path` 不得越界或穿符号链接；冒险包在 `manifest.json` 声明实际使用的 `shared_dependencies`。`src/adventures/shared_libraries.py` 校验 `library.json` 实体规范 sha256 后组合只读视图（深拷贝，不写回 `bundle.entities`），本地裸 `kind:id` 只查本冒险、绝不回退共享，显式共享 ContentRef（`source: "shared_library:<id>"`）须已声明且 digest 一致；跨包/未声明/未声明即引用的实体一律 fail closed。有共享依赖的 `AdventureResolution.binding()` 附加 `content_closure`（含 `adventure_digest` 与库 `id/version/digest` 清单），`GameInstance.bind_adventure` 与 `binding_matches` 校验该闭包；闭包不一致或缺失时 `game_adventure_projection` 返回 `available=false` 与具体 `closure_reasons`（`missing_library` / `version_changed` / `digest_changed` / `dependency_missing` / `adventure_changed`），新绑定拒绝在损坏闭包上创建。无共享依赖的旧包/旧绑定不新增该键，行为逐字节不变。共享实体只是作者模板，对局写入只落本局 world state 与进度，不影响其他对局或模板。

自由行动后果与节点失败/关闭（R3b-4）：`src/adventures/progress.py` 新增与 `completed_nodes` 严格分离的 `closed_nodes` 与可审计 `node_closures`（history 追加 `node_closed`）；旧存档缺字段读作空列表，损坏形状 fail closed，不写 `completed_nodes`/`selected_choices`/`ending_node_id`。节点可选 `on_close`，沿用 `validate_outcome` 闭集但禁止 `item_reward`/`currency_reward`（`validate_close_outcome`），从不执行 `on_complete` 或 transition。GM-only 受审命令 `adventure.node.close`（`outcome=failed|closed` + 理由，单事务 `on_close` world ops/reveals + `close_node` + 全量 before-image 回滚，相同裁定幂等、不同裁定 fail closed）与 `adventure.free_action.apply`（`src/adventures/free_actions.py` 有界 `set_fact` 提案经唯一 `apply_world_ops` 落盘，不触碰 progress）经 `adventure_commands.execute` / `adventure_runtime` / Assistant GM 工具接线；模型不能直写失败状态或任意 world state，自由场景事实跨轮保留且恢复主线不抹除。

### 15.4.2 自由计划、幕间成长与结团

`modules.run_story`（schema 1）拥有当前 run 的轻量计划、revision、当前场景、
已揭示/完成场景、推进事件、NPC 拒绝告警和停滞计数。GM 手写或请求 AI 原创草稿，
经显式采用才生效；历史局不会自动生成主线。计划最多 24 个场景，保存来源、主题、
队伍目标、guided/sandbox 和 strict/open NPC 策略。采用本身不发布 Adventure，
不改写世界资料、奖励或绑定冒险的进度。GM 可经 `story_adventure` 服务显式复制到
独立的通用冒险草稿；`story_draft` 仅接收校验后的计划字段，复制起点与排他候选分支，
场景/目标默认 GM-only。转场条件和提示留作描述，公开前须人工移走私密提示。
不复制日志、NPC 状态、角色、世界、凭据或源 run 标识。草稿走既有 review/digest/commit，
不自动发布、不回写本局；接口核验 GM、当前 run/revision，预览不广播本局变更。

当前公开场景/目标进入玩家安全上下文；GM 另有出口条件、相邻候选和渐进提示。
模型的 `plot_update.story_transition` 只是候选（format_version 1、run_id、revision、
from_id、to_id、evidence_rounds）。GM 确认后，领域层验证当前 run/revision、相邻引用
及真实已提交日志轮次；叙事正文不能直接推进。严格策略在 NPC 状态应用边界拒绝
未采用的新实体并留下告警，背景文字仍需 GM 审阅。停滞提示建议替代入口/代价，
不改变既有骰值。GM 工作台提供同源的实际上下文块和 4096 字符预算诊断。

`modules.skill_growth`（schema 1）拥有成功技能检定勾选、幕间回执及内部随机预留。
规则必须声明 `growth_system=skill_improvement` 和受支持的 version 1 策略；内置
轻量 CoC 声明 d100 高于技能或达到 96 时增长 d10、上限 99。属性检定、失败、
幸运支出转成功、显式不可成长和排除的技能不打勾。同角色同技能仅保留一次待成长，
使用稳定技能行 ID；歧义名称不猜测合并。旧 `SKILL_GROWTH` 标签没有权威。
幕间/结团在隔离事务中校验所有目标，再投骰、更新角色并保存回执；再次提交同一
回执返回原结果。服务先持久化随机预留，失败/取消后的重试按原 check identity
重现结果，不重掷、不重复增长。历史成长不追扣，旧日志不补猜勾选。

`modules.run_finale`（schema 1）拥有准备工作、不可变结团档案与独立角色交付 outbox。
准备仅允许空闲的 ACTIVE_ACTION/PAUSED；行动、战斗、手动骰、幸运/Push、经济提案、
外部效果 outbox 及 runtime 的待办必须先处理。准备保存工作 ID、来源 fingerprint、
全 run 公开日志和权限过滤后的当前场景；原 GameState 保持不变，但禁止写入。
尾声/团录可手写，AI 可选；长团按全程公开日志分段归纳，不受增量概览最近十轮限制。
取材白名单在调用模型前排除私密问答、GM 条件、隐藏快照和未来节点。AI 不填写私有补充。
生成以 NDJSON 显示真实阶段，需 token 同意，支持取消、断线取消及 600 秒超时。
模型草稿不自动保存为材料或结算；完成后仍须保存、审阅和明确确认。

材料有乐观 revision，多 GM 窗口不能提交旧审阅。提交将支持的规则结算、角色快照、
回执与 ENDED 一起持久化；失败恢复原状态。可选 `RunFinaleRuntime` 拥有特定规则审计；
D&D 仅核查既有升级/奖励，额外 XP/战利品为零；CoC 使用上述幕间成长。系统不猜测
SAN 或金钱奖励。准备可取消，正式结算不可取消。重启保留冻结/结束状态，不调度活动回合。

结团写屏障和成长回执属于必要内核，UI/hook 移除不撤销其权限或历史重写限制。
HTTP `run_write_admission` 与实例 authority/state gates 覆盖 Web、同路由 Bot 和直连请求；
结团服务持有管理写权限。只读 SSE 订阅票据、恢复 GM 身份、签发/认领席位凭据（管理写入，仍串行）与删除房主的记忆条目在冻结/结束档案上仍可用。
较慢的模型/媒体路由（KP 问答、剧情概览、语音合成与识别、生图与分镜分析）在入口检查可写性，但等待期间不持有 run authority；最终提交步骤自行进入 `authoritative_write()` 并复核 run。
reset/restart 不覆盖冻结/结束档案。
普通同步领域 setter 仍由受信任的事务调用，并非外部写入口。成长结算之后不能回滚/swipe
穿越已结算轮次；未结算勾选和计划经所属快照恢复。

`RunStoryService` 使用显式依赖组合计划、幕间、结团、导出与带入；route 保持薄层。
前端位于 `features/play/run-story/`，由 GM 工作台场景页和只读游玩页组合。
成功修改通过不含私有数据的 `run_story_changed` 通知刷新各端；同一回合内的计划、
准备状态和材料 revision 变化也会重新读取角色对应投影。
各 owner 经 `gm.workspace.revisions` 提供失效标记，由通用 hook 汇成仅 GM 可见的
不透明 `gm_workspace_revision`；它也进入 GM 的 SSE 游标，补齐同回合修改、首次订阅
和重连的读取间隙。玩家游标不含该标记。面板仅随相关版本刷新，延迟旧读不能覆盖
已保存材料的确认状态；公开材料读取期间先显示已知的冻结状态。
玩家只能导出公开团录及自己的角色；GM 完整存档 ZIP 另含尾声、团录、私有补充、
来源、回执、角色 JSON 和 SHA-256 清单，凭据继续经 room_access 清洗。
角色带入在独立 game/run 中保留结算后的完整角色快照，经 runtime 初始化后逐项核对；
新邀请、计划、NPC 与秘密不继承。原档案的交付 outbox 让失败重试复用同一新局身份；
资料册 owner 为新局物化 canonical 选择。普通角色卡库导入仍遵循建卡字段契约，
不能与完整快照带入视为同一种操作。

实例迁移 45→46 仅设剧情/成长/结团读者隔离；46→47 仅设恢复权威读者隔离；47→48 仅设好感度回滚快照读者隔离，不猜历史计划、成长、恢复或好感度分数。未来/不支持的模块版本拒绝
写入；已存储的非对象模块及损坏模块容器在默认槽初始化前被拒绝，不能被静默清空后重新获得写权限。
准备中的存档跨 run 导入被拒绝，先取消再导入。已结团存档导入后仍只读，
回执保留原 run 来源；自由计划和历史计划快照在导入边界重绑新 run。
这不实现 #446 的完整 CoC Adventure runtime，也不保证任意模型正文永不编造。
决策见 [ADR-0008](adr/0008-run-plans-and-finales.md)，操作见[剧情与结团](zh/run-story-and-finale.md)。

### 15.4.2.1 资源恢复与幕间

`modules.resource_recovery`（schema 1）是恢复资格、回执、消费范围和命令幂等的唯一权威；
角色表继续拥有 SAN/Luck 当前值，`WorldState` 继续拥有逻辑时钟，服务通过
`StagedGameTransaction` 与现有角色有界余额更新原子发布。它不创建第二套角色余额、时钟或休息系统。

恢复是规则声明的固定 MVP 策略，不是通用 DSL。完整的 `resource_recovery` v1 策略才会启用功能；
`coc_light` 允许经 GM 批准的过夜 SAN 恢复与治疗，`coc7e_style` 使用精神分析的 30 天治疗且过夜不恢复 SAN。
两者都可明确选择 Luck `check` 或 `off`。缺少 policy 字段时功能关闭且投影不支持；已声明但不完整、结构错误、未来或不支持的 policy
则 fail closed 并报告校验错误。服务端不猜测规则、不强行写入角色。这里是 CoC 风格的轻量服务契约，不声称实现完整官方 CoC 规则。

玩家从角色栏的恢复/休整面板申请过夜休息或治疗；GM 批准后服务端按逻辑时钟推进所需时长并结算。
服务端会比较申请以来已经经过的 elapsed time，只推进剩余差值，不会在每次批准或重试时额外推进整段时长。
治疗使用规则声明的 `psychoanalysis`（轻量策略也可声明 `psychology`）技能。GM 可发放 SAN/Luck 剧情奖励，
由角色玩家领取；GM 在真实已完成幕间后开放 Luck 恢复，服务端掷 d100，只有结果高于当前 Luck 才给 1d10，
失败也消耗该幕间机会。0 SAN、永久疯狂、死亡、昏迷、离席或战斗中的角色不能用普通恢复复活或结算。

叙事输出中的旧正向 SAN/Luck 标签在策略已声明时一律不是恢复授权并被拒绝；恢复只能经过这条有 policy snapshot、
server seed、run/principal、操作幂等和一次性消费 ledger 的服务路径。Web route 按成员与 GM 权限保护；P2P
只提供 `recovery.read`、`recovery.request`、`recovery.claim`，GM 管理动作仍走服务端授权。
结算 receipt 会阻止 swipe/rewind 穿越已结算轮次；46→47 reader fence 校验当前与历史模块槽，导入新 run 时拒绝
待处理资格跨 run 转移，并且不会从旧日志推断资格、资源或奖励。

---

## 15.5 Reasoning 防泄漏

模型 provider 有时把 reasoning 混进 content：

```text
<think>...</think>
```

DiceFrame 当前做双边界过滤：

### 非流式

`src/llm/client.py`

- 完整 think block；
- 孤立 closing tag；
- 未闭合 reasoning

都会被清理。

### 流式

`src/commands/round_llm.py`

需要处理：

```text
chunk1 = "<thi"
chunk2 = "nk>..."
```

因此 filtering 是 stateful 的，未闭合 think 不能在最终 flush 时被吐给玩家。

---

## 15.6 推理强度

`src/llm/reasoning.py` 是推理强度（reasoning effort）契约的 owner：档位、按 API 格式的合法性，以及各格式的请求参数。

每个聊天路由一个配置键，随「模型配置」保存，保存后重建模型运行时：

```text
llm_provider_ref        → model_reasoning_effort
fallback1_provider_ref  → fallback1_reasoning_effort
fallback2_provider_ref  → fallback2_reasoning_effort
check_provider_ref      → check_model_reasoning_effort
```

档位是**显式用户设置**，随该路由的所有请求原样发送（叙事、流式、工具调用）；端点拒绝即报错。不做模型名启发式，也不协商撤掉。未设置时各路径保持既有默认，只有这些自动默认值会由 `OpenAIChatTransport` 协商：

| 请求路径 | 未设置 | 显式档位 |
| --- | --- | --- |
| OpenAI Chat · 叙事 / 流式 | 不发送（官方 DeepSeek 端点：`thinking.type = disabled`） | `reasoning_effort` |
| OpenAI Chat · 工具调用 | `reasoning_effort = none`（官方 DeepSeek 端点：`thinking.type = disabled`） | `reasoning_effort` |
| OpenAI Responses | `reasoning.effort = medium` | `reasoning.effort` |
| Anthropic Messages | 不发送 | `output_config.effort`，不改 `thinking` |

- OpenAI 格式接受 `none / minimal / low / medium / high / xhigh / max`；Anthropic 原生格式只有 `low … max`，保存时明确拒绝 `none / minimal`。
- 预设之外的值是服务商自定义标识：匹配 `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` 即原样透传，由端点判定。`off` 是保留字，未设置以空值表达。
- Anthropic 的 effort 独立于 `thinking` 生效，客户端不发送 `thinking`：部分模型拒绝 `disabled` 或 `adaptive`。
- 磁盘上的非法档位在加载时降为未设置并告警；配置 API 对非法值明确报错。
- `anthropic-version` 保持 `2023-06-01`：`2026-10-21` 起任何携带 `temperature` / `top_p` / `top_k` 的请求都会被拒绝，改用该版本头属于独立的契约变更。

AI 玩家席位（`src/webui/services/ai_seats.py`）和连接测试自行构造请求，不在这些键的作用范围内。

### 15.6.1 提示词缓存（Prompt Caching）

提示词缓存同样是自动默认值，不是设置项，由 `src/llm/client.py` 负责：`LLMClient` 发出的每条 Anthropic Messages 请求（叙事、流式、工具调用）在系统提示词达到 1024 字符（`_ANTHROPIC_CACHE_MIN_CHARS`）后带一个临时 `cache_control` 断点（此时 `system` 是文本块数组而非纯字符串），工具 schema 序列化后达到同一长度时，最后一个工具 schema 上也带一个。缓存写入与缓存读取的输入 token 都计入已计费输入，命中缓存的请求同样上报其输入。

断点能否被识别由端点决定，`_anthropic_post` 只对明确的拒绝做协商：

- 带断点的请求被 `400` / `422` 拒绝时，去掉断点重发一次。
- 只有重发不再被拒，才把该供应商记为不支持提示词缓存；其它原因的拒绝（例如输出预算超过模型上限）不会永久关闭缓存。
- 其它状态码照常走既有重试；不带断点的请求从不重发。

连接测试自行构造请求，不带断点。

---

# 16. LLM 返回后的 Stale Fence

调用 LLM 是长耗时操作。

在这几秒/几十秒中可能发生：

- 玩家结算；
- GM rollback；
- restart；
- reset；
- 新 proposal；
- instance replacement。

因此响应回来时不能直接 apply。

RoundProcessor 会重新比较：

```text
registry current instance identity
run_id
economy fingerprint
```

如果旧 request 已经过期：

```text
LLM response
    ↓
stale fence
    ↓
discard
```

而不是覆盖新状态。

---

# 17. Economy 架构

## 17.1 基本原则

模型文本不能：

```text
“你花了 20 金币”
```

然后系统就：

```python
gold -= 20
```

权威路径是：

```text
Narrative / Planner
      ↓
proposal
      ↓
server validation
      ↓
payer / GM decision
      ↓
transaction
      ↓
balance mutation
```

---

## 17.2 Currency V2

规则定义货币：

```text
CurrencySpec
├─ base_unit
├─ display_unit
└─ positive integer rates
```

例如 CoC：

```text
base_unit = cent
display_unit = dollar
```

engine 内只处理 canonical integer：

```text
$12.34
  ↓ parse
1234
  ↓ engine
1234 cents
  ↓ format
$12.34
```

业务层禁止散落：

```python
amount * 100
amount / 100
float(amount)
```

`CurrencySpec` 的默认来源可以是规则或世界模板，但新局会把解析后的货币
上下文快照到 `game_config`。同一局后续读取余额、解析报价、构造提示词和生成
前端 `rule_meta` 都使用该快照。旧存档没有快照时继续使用存档原有规则路径，
世界模板后续修改不会自动重解释旧余额。重开同一局时优先复制原局快照。

---

## 17.3 Unknown Price != Free

如果已经识别：

> “我要买这瓶药”。

但价格单位不能 canonicalize：

系统不会：

- 收错钱；
- 也不会免费发货。

而是记录本轮：

```text
round_unpriced_purchase_intents
```

并阻断相关物品 grant。具体商品只阻断匹配的授予，`报纸`、`商品`、`物品`
这类泛称会标记为歧义，在服务端无法确认具体商品时阻断该付款人的同轮物品
授予；明确的 `FREE_GRANT` 才能放行。

---

## 17.4 FREE_GRANT

只有叙事明确表示它真的免费/赠与/奖励时，可以产生瞬时：

```text
FREE_GRANT
```

它：

- 不扣钱；
- 不加钱；
- 不自己发物品；
- 不产生 proposal；
- 不持久化；
- 只作为 item grant gate 的授权凭据。

而且：

> 有真实 pending paid proposal 时，FREE_GRANT 不能绕过付款。

---

# 18. Narrative Commit Barrier

Economy 在 DiceFrame 中不仅是“记账”。

它还承担：

> **同一模型回复的权威提交屏障。**

假设模型一条回复同时生成：

```text
NPC 给玩家一把剑
玩家支付 100
任务进入下一阶段
记忆写入“已成交”
场景切换
```

如果先应用：

```text
剑到账
任务推进
记忆写入
```

然后付款被拒绝，就产生不一致。

所以当前模型是：

```mermaid
flowchart TD
    LLM[LLM response]
    PARSE[Parse candidate effects]
    PROP[Create proposal]
    DEFER[Persist deferred effect group]
    DEC{Decision}
    COMMIT[Commit shared effects]
    DROP[Discard shared effects]

    LLM --> PARSE
    PARSE --> PROP
    PARSE --> DEFER
    PROP --> DEC
    DEC -->|accepted| COMMIT
    DEC -->|declined / insufficient / cancelled| DROP
```

只要当前 run 还有：

- pending proposal；
- pending effect group；
- memory delivery；
- memory reversal；

下一段权威 narration 就被 barrier 阻断。

---

# 19. Memory Outbox 与跨存储一致性

Game state save 和 memory SQLite 是两个存储域。

不能做到一个真正跨两个系统的数据库 transaction。

DiceFrame 采用 durable outbox。

```mermaid
sequenceDiagram
    participant G as Game Save
    participant O as economy.external_effects_outbox
    participant M as Memory Store

    G->>O: persist pending memory_delta
    G->>G: authoritative save succeeds

    O->>M: idempotent delivery
    M-->>O: applied
    O->>G: mark delivered
    G->>G: persist receipt

    Note over O,M: crash before receipt? retry by delivery identity
```

---

## 19.1 Outbox Owner

Outbox 数据存放在：

```text
economy.external_effects_outbox
```

原因：

- 它必须跟 economy rollback window 一起持久化；
- effect group 与 settlement 有明确 identity。

但：

> delivery state machine 属于 memory domain，而不是 economy ledger。

---

## 19.2 Rollback Reversal

已写进 memory 的状态在历史 rollback 时不能放着不管。

流程：

```text
delivered
   ↓ historical rollback
reversal_pending
   ↓
reverse memory delta
   ↓
reversed
```

若 reverse 成功但 receipt 未保存：

- 下次恢复继续；
- 利用 identity 保持幂等。

---

# 20. Item / Equipment 状态协议

旧版单值字段无法表达：

> 同一回合获得 3 件物品、穿一件、用一件。

当前结构化状态使用：

```text
item_gains[]
equipment_ops[]
item_uses[]
```

例如：

```json
{
  "item_gains": [
    {"name": "皮甲", "category": "equipment", "qty": 1},
    {"name": "治疗药", "category": "consumable", "qty": 2}
  ],
  "equipment_ops": [
    {"op": "equip", "name": "皮甲", "slot": "body"}
  ],
  "item_uses": [
    {"name": "治疗药"}
  ]
}
```

旧：

```text
equip_gain
weapon_gain
...
```

只作为 compatibility fallback。

---

# 21. Ruleset Runtime 总架构

## 21.1 为什么存在 Ruleset Runtime

Legacy `RuleSystem` 能处理大量自定义：

- d20 / d100；
- 技能；
- 资源；
- 通用 combat model；
- prompt appendix。

但完整 D&D 需要：

- canonical class/spell identity；
- slot；
- concentration；
- conditions；
- advancement；
- Session 0；
- adventure encounter binding；
- authoritative event ledger；
- deterministic combat。

这些不能继续塞进 generic `RuleSystem`。

所以引入：

```text
src/rulesets/
```

---

## 21.2 Registry

当前 default registry：

```text
RulesetRuntimeRegistry
├─ LegacyRulesetAdapter
├─ Dnd2024Runtime
└─ Coc7AdvancedRuntime
```

规则 template 的 binding：

```json
{
  "runtime": {
    "id": "core:dnd2024",
    "minimum_version": 1
  }
}
```

缺 `runtime`：

```text
core:legacy
```

不是通过：

- rule name；
- display language；
- “dice_system == d20”；
- `rule_id` 前缀

猜测 runtime。

---

## 21.3 Runtime 主协议

`RulesetRuntime` 当前主协议仍较宽，包含：

```text
describe_experience
builder_choices
validate_character
derive_character
finalize_character
normalize_character_submission

available_intents
validate_intent
resolve_intent
apply_event_batch

gameplay_view
build_llm_view
project_legacy_character

migrate_state
```

这表示当前架构已经把规则 runtime 抽出，但协议还不是“最终最小接口”。

---

## 21.4 Optional Capability Protocols

为了避免所有 runtime 都实现越来越多方法，额外能力通过可选 Protocol 暴露，例如：

- `VersionedStateRuntime`（`versioned_state=True` 必须实现；游戏与角色卡共享绑定 identity）
- `AuthoritativeIntentHooks`
- `NarrativeStatePolicyRuntime`
- `NarrativeCombatSignalRuntime`
- `NarrativeCheckPolicyRuntime`
- `NarrativeAdvancementRuntime`
- `NarrativeDirectorRuntime`
- `NarrativeDirectorAutomationRuntime`
- `NarrativeDirectorPlanningRuntime`
- `TemporaryEncounterPlannerRuntime`
- `AutomaticIntentRuntime`
- `GameDetailProjectionRuntime`
- `NarrativeProfileRuntime`（把玩家在高级角色中心写的人物资料以有界叙事摘要交给旁白；资料本身只存在于该规则自己的 canonical 角色里，所以只有该规则能决定哪些字段是旁白素材、截断多紧。`build_llm_view` 的 `narrative_profile` 与开局叙事共用同一份摘录；`notes` 标注为“仅供自己记录”，不出角色卡，返回值只能是呈现文本，不能是机制）
- `PlayerJoinRuntime`
- `CharacterRevivalRuntime`
- `LiveAdvancementPolicyRuntime`
- `LiveAdvancementTransactionRuntime`
- `AdventureBindingMigrationRuntime`
- `RunLifecycleRuntime`
- `PublicTimelineProjectionRuntime`

远端 adapter 必须通过独立的 `RulesetCapabilities.automatic_intents=True` 显式声明支持可选 `next_automatic_intent` RPC；默认关闭，不能从 `authoritative_intents`、`deterministic_combat` 或 adapter 方法存在性推断。未声明时 adapter 返回 `None`，不发送该 RPC，普通 intent 仍可正常提交。声明后只有成功的 `null` 响应表示自动阶梯结束；远端拒绝、传输错误或非法响应必须传播，由既有权威事务拒绝并回滚，不能当作“不支持”吞掉。内置 runtime 仍通过可选 Protocol 接入，D&D 同时声明该 capability 以保持元数据准确。

远端 `apply_event_batch` 的重放契约：同一批次重试命中宿主持久收据时，adapter 直接返回 `{"applied": false, "replayed": true}`（连同当前 state / ledger），不重发 RPC、不重复投影公共时间线或记忆；`applied: true` 仅表示首次应用。旧存档中缺少宿主应用收据的账本行按未知历史 fail closed，不会静默重放。

正确扩展方式通常是：

```text
新增一个明确 optional capability
```

而不是把 D&D 特例写进：

```text
engine
WebAPI generic method
frontend generic component
```

---

### 外部 Runtime 应用与传输边界

远端 event bridge 的宿主应用回执保存在现有 `ruleset_runtime.event_ledger`
的 `_host_remote_apply_v1` 命名空间，绑定 batch payload、runtime/version 与 game/run。
角色卡单独写回也必须建立回执；相同 batch 重放只返回结果，不再次写入旧 post-image；
同 ID 不同 payload 或缺失可验证回执的历史 batch 明确拒绝。child 只收到去除宿主
回执的账本投影；state/ledger 写回必须保留历史并新增恰好一个对应 batch。
回执、规则状态及角色卡沿既有事务和 round before-image 一起保存、回滚，
不另建持久模块槽。兼容与缓存 pre-image 校验见
[RULESET_REMOTE_EVENT_BRIDGE.md](RULESET_REMOTE_EVENT_BRIDGE.md)。

stdio stderr 在读取阶段限制未完成行的字节前缀（1600 bytes），超长部分丢弃直到换行；
日志最多 64 行、每行 400 字符，达到预算后仍继续 drain，不累积完整行。
stdout reader 固定绑定子进程代次的 stream/response queue，旧进程迟到的 EOF
不能污染重启后的 RPC。

### Runtime 叙事检定准备

`dice_system=none` 且声明 `narrative_checks` 的规则通过可选
`NarrativeCheckResolverRuntime.resolve_narrative_checks` 结算自由文本检定。
回合准备在 detached aggregate 上规划，阻塞 RPC 在线程中只访问该快照；完成后
经 authority → state 锁发布 staged transaction，并检查 registry 对象、run、阶段、
完整输入及运行期检定 generation。abort/reset 递增 generation，防止同轮重试的
ABA；取消中的线程可继续完成，但不能回调发布 live 状态。已提交到行动上的 runtime
结果与原 check identity 在叙事失败重试时复用，不随新 planner UUID 重骰。
提示及重生成按 `planner_source=runtime` 使用通用格式，保留真实骰制、分骰和结果。
这是现有存档形状上的恢复/并发边界修复，不新增持久 schema。

---

# 22. Generic Combat Extension

通用战斗扩展的目标不是实现“一个万能 TRPG 规则”。

它只提供足够稳定的 primitives：

```text
Combat Contracts
       ↓
Formula DSL
Resource Pools
Effect Engine
Schedulers
       ↓
Ruleset Adapter
       ↓
Concrete Ruleset
```

---

## 22.1 Formula DSL

不是 `eval()`。

公式是受限 JSON AST。

约束：

- node whitelist；
- depth limit；
- node count limit；
- dice-node limit；
- bounded result；
- unknown reference fail closed；
- deterministic roller injectable。

因此具体 D&D damage：

```text
1d8 + STR
```

可以被 D&D adapter 翻成 generic AST，但：

- spell slot；
- concentration；
- save semantics；
- class feature；

仍由 D&D runtime 拥有。

---

## 22.2 Resource Pools

Generic pool 负责：

- current / max；
- atomic multi-pool spend；
- clamp restore/set。

如果一次 action 需要：

```text
2 Mana
1 Action Point
```

任意一个不足：

```text
whole cost fails
```

不能扣掉 Mana 后才发现 Action Point 不足。

---

## 22.3 Scheduler

当前通用 scheduler primitives 支持：

- round robin；
- initiative；
- threshold / ATB。

但只有 ruleset capability 显式声明后才启用。

generic engine 不通过“看到 speed 字段”自动猜启用 ATB。

---

# 23. Ruleset Bundle v1

Ruleset Bundle 用于第一方高级规则内容快照。

它与 Plugin Content V2 是不同概念。

```text
templates/rulesets/<directory_id>/
```

Bundle 绑定：

- `bundle_id`
- `runtime_id`
- rules version
- content version
- locale
- owned files

Canonical entity 具有：

```text
kind:id
source_ref
automation_level
```

---

## 23.1 Locale 与 Mechanics 分离

Bundle locale 只能改展示。

不允许 locale：

```text
把 Fireball 伤害从 8d6 改成 20d6
```

以下内容会让 bundle 整体拒绝：

- 任意代码执行 key；
- unknown effect primitive；
- duplicate IDs；
- broken internal refs；
- ownership path escape；
- locale mechanics override。

---

# 24. Adventure Bundle v1

## 24.1 四种输入

高级玩法不是“一个世界包全包”。

当前逻辑是：

```text
Ruleset Runtime  → mechanics
Worldbook        → setting + lore
Adventure Bundle → story graph + scene + NPC + encounters
Coach            → local presentation/help
```

四者是独立输入。

没有 Adventure Bundle：

```text
standard free play
```

不能偷偷启用固定教程。

---

## 24.2 Immutable Binding

开局时保存：

```text
adventure_id
version
format
content_digest
world_id
```

重启时必须重新验证。

如果：

- 文件丢了；
- content 改了；
- fixed-world 不匹配；

则 fail closed。

不能静默载入“同名但已经不同”的冒险。

---

## 24.3 Adventure 与 Worldbook

Adventure step 可以决定：

> “现在剧情走到哪一个节点”。

但不能替代玩家选择的 Worldbook。

所以 LLM context 仍然同时有：

```text
actual selected world
+
matched lore
+
current adventure step
```

冒险结束：

```text
same world → free play
```

不是进入“教程完成，游戏结束”。

---

# 25. D&D 2024 Runtime

## 25.1 顶层组成

当前 `src/rulesets/dnd2024/` 已明显按 domain 拆分：

```text
dnd2024/
├─ character/
├─ campaign/
├─ combat/
├─ director/
├─ exploration/
├─ features/
├─ play/
├─ progression/
├─ resting/
├─ spells/
├─ advancement_access.py
├─ adventure_migrations.py
└─ runtime.py
```

`Dnd2024Runtime` 是 composition boundary，而不是把全部实现放进一个文件。

当前：

```text
runtime_id = core:dnd2024
runtime_version = 1
```

capabilities 包括：

- professional character builder；
- rules-aware lifecycle；
- authoritative intents；
- deterministic combat；
- class feature runtime v1；
- versioned state；
- Session 0；
- coach；
- narrative turns；
- Adventure graph format。

---

## 25.2 角色权威

高级 D&D 角色的机械权威：

```text
ruleset_character
```

Legacy 顶层字段：

```text
hp
class
race
level
attributes
skills
...
```

主要用于：

- 通用 UI；
- legacy compatibility；
- generic projections。

不能反过来随便覆盖 canonical ruleset character。

---

## 25.3 Character Lifecycle

专业角色流程：

```mermaid
flowchart LR
    D[Draft]
    V[Validate]
    DER[Derive Canonical]
    F[Finalize]
    C[Ruleset Character]
    P[Legacy Projection]

    D --> V --> DER --> F --> C
    C --> P
```

共享角色卡、加入游戏、编辑、升级、休息都要经过 rules-aware lifecycle。

资料编辑不能直接覆盖：

- abilities；
- HP；
- AC；
- progression history；
- runtime/content/state version。

机械变化需要基于 canonical choices/history 重新验证。

经典（非 rules-aware）规则的通用角色卡写入口 `PUT /api/games/{game}/character/{uid}` 同样区分权威（`src/webui/character_sheet_authority.py`）：

- 本局 GM 或以自身身份操作的 owner：可改全部可编辑字段；
- 席位玩家、代表玩家席位的 Bot、经主机 `delegate=1` 转发的 P2P 访客：只可改资料字段（名字、种族、背景、identity、头像），以及在引擎授予的 `level_up_points` 内只增不减地分配属性；
- HP、等级、XP、金币/货币、resources、progression、属性、技能、职业、装备/物品/关键物品与规则特殊数值（理智、幸运等）属于引擎 / GM 权威，玩家侧请求改动时整体拒绝：`403 FIELD_REQUIRES_GM`（附 `fields`），不做部分写入；
- 采用角色卡走 `POST .../adopt-card`，服务端按 `card_id` 从角色卡库读取并应用，请求体不携带机械数值。

---

## 25.4 Class Feature Runtime v1

当前职业特性边界：

```text
src/rulesets/dnd2024/features/
├─ models.py
├─ resolver.py
├─ combat.py
├─ equipment.py
└─ resources.py
```

这个边界只回答：

> **“这个角色当前拥有什么职业特性、资源和可用 combat capability？”**

它不是第二套角色系统，也不是第二套战斗引擎。

获得职业特性的 authority 仍然是 progression / character lifecycle。关系是：

```text
canonical class + class level + progression history
        ↓
progression_catalog
        ↓
获得哪些 feature
        ↓
class_feature_catalog
        ↓
parameterize / label / capability projection
```

`class_feature_catalog` 不负责重新决定角色等级，也不能绕过 progression history 自行“授予”特性。

当前 class feature runtime 负责投影的主要内容包括：

```text
已获得 feature ID
feature 标量参数
class resource current / max
当前 combat capability
装备前提是否满足
```

职业资源继续写在既有：

```text
ruleset_character.resources.class
```

创建、升级、休息恢复继续走原有 character / advancement / resting authority。不会为职业特性新增：

```text
第二套 resource table
第二套 action economy
第二套 attack resolver
```

Combat 侧只消费已经投影出来的 capability ID、动作/资源成本、目标要求以及底层 canonical action；generic engine 和前端都不根据“职业名字”自行推断 mechanics。

装备前提由：

```text
src/rulesets/dnd2024/features/equipment.py
```

读取 canonical `equipment.items`（逐实例投影，按 base ref 去重；`equipment.item_refs` 仅保留为旧读者的兼容视图）与 combat catalog 的武器档案，例如：

```text
weapon category
ranged / melee
Light 等 canonical property
```

装备发生变化时，经既有 reconciliation 重新投影 capability。也就是说，职业特性是否可用由 D&D runtime 回答，而不是前端按钮或自由文本回答。

升级造成 class resource 最大值变化时，行为由 rest catalog 的显式：

```text
resize_policy
```

控制。当前默认：

```text
preserve_spent
```

表示保留已经消耗的资源语义；需要时也可声明：

```text
preserve_current
```

保留合法 current 并夹取溢出。禁止在代码里按具体 class / resource ID 写隐式分支。

这套 feature runtime 当前是 **D&D 2024 专属 domain boundary**。它并不意味着已经存在跨 Ruleset 的通用 Class Feature Runtime；如果其它专业规则未来有自己的职业/天赋系统，应先证明存在真正共享的 primitive，再决定是否上提。

---

# 26. D&D Campaign / Session 0

D&D campaign state 与 combat state 都进入：

```text
GameInstance.ruleset_state
```

并通过 versioned event batches 演进。

---

## 26.1 Session 0 Consent

每次 Session 0 修订：

```text
invalidate old consent
```

只有所有当前成员再次接受：

```text
GM can lock
```

这避免：

> GM 改了设定，但系统还拿旧的“已同意”状态当新版本 consent。

---

## 26.2 Campaign Facts

以下事实不会由 LLM 一句话直接成为 campaign authority：

- tasks；
- clues；
- facts；
- important items；
- relationships。

流程是：

```text
AI / player narrative
      ↓
pending proposal
      ↓
GM authoritative intent
      ↓
confirmed / rejected
```

---

# 27. D&D Combat

## 27.1 事件与 Reducer

战斗不是靠 LLM 自由文本更新 HP。

流程：

```text
Intent
  ↓
validate
  ↓
resolve
  ↓
EventBatch
  ↓
combat reducer
  ↓
ruleset_state
```

敌方自动行动也走同一套：

```text
validate → resolve → events → reducer
```

而不是“AI 说怪物打了 8 点，所以扣 8”。

命中后触发的统一窗口由 `combat/hit_triggers.py` 负责（`hit_trigger` 决策，候选在
`combat/hit_trigger_candidates.py` 由特性声明与 `Window.ON_HIT` 法术共同提供）：窗内可依次
选多个触发（声明式特性触发或 `divine_smite` 这类真正是法术的触发），每次选择后重算剩余
候选与有效成本，直到 `done` 才原子提交。攻击检定与基础伤害骰只掷一次，目标、重击与基础
伤害均来自服务端；提交时在同一 EventBatch 内落地伤害、附赠动作及法术位/职业次数，并按本次
攻击的总伤害只做一次专注检定。`combat/triggered_spells.py` 保留法术触发的成本/结算片段。
真人决策不会由自动回合代替。
`paladins_smite` 的二级授予、固定一次免费使用及长休恢复由 feature/rest catalogs 声明；
资料册或 LLM 不授予此能力。已准备法术的战斗投影会报告不可用原因，不再因暂时无合法施法动作而消失。
怪物与 NPC 档案可选 `creature_type` 使用 canonical 类型；遭遇实例保留该字段，至圣斩对
`fiend` / `undead` 的附加伤害不依赖名称或翻译。

职业能力通过 `cost.resources` 声明固定资源成本：`{"id": "rages", "amount": 1}`
消耗职业资源，`{"spell_slot": 5}` 则消耗权威职业法术位表中一格指定环阶的法术位，
不使用临时槽。校验、可用行动投影和扣费都读取这份声明。恢复次数的能力必须在这里
声明价格；法术位扣费使用 `exchange: true`，不占用本回合的施法额度。
`requires` 声明与成本、效果类型无关的前提。例如 `["active_long_effect:dragon_wings"]`
要求施作者身上有未过期的效果；行动投影与权威校验共用同一份按世界时钟过滤的角色视图。

新增职业能力效果由 `features/kinds.py` 注册。目录加载时拒绝未知 kind；
战斗流程统一校验、支付一次声明成本，再按声明顺序派发各效果。同一批次内的连击
使用已扣费、已应用前序事件的隔离状态；战斗结束后不再派发后续效果。处理器可以补充
展示资料，不能改写成本或权威判定。反应和决策窗口不使用此注册表。
引导神力能力（如神圣火花、驱散亡灵、呵斥敌人）与圣疗的目标校验及事件生成
由 `combat/divine_actions.py` 负责，生命领域的法术治疗增益也由此模块结算。
通用前提和声明成本仍由职业能力流程处理。
`combat/ongoing_effects.py` 负责职业持续效果，包括跨遭遇的长时效果、回合增益与神圣武器绑定；
它复用战斗的豁免、伤害与状态权威。
`combat/support_actions.py` 负责诗人激励授予与职业法术位兑换。注册适配器传入所选目标
或法术位环阶，合法性仍由战斗方法根据权威状态判定。
`combat/martial_actions.py` 负责能力授予的连击、自疗与移动，以及武僧命中效果；
`combat/stealth_actions.py` 供普通躲藏与能力躲藏共用前提和结算。
`combat/apex.py` 负责会转向的区域从哪里张开：施法者 footprint 边界上的八个点（边中点与角）、
用裁剪面积判断一个 `(顶点, 方向)` 配对是否张得开到自己格子、施法没有点名顶点时按方位最近的
推导，以及对点名顶点的校验。它单向依赖 `combat/spatial.py` 的几何基元；反向导入会成
`apex ↔ spatial` 环——架构审计把函数内的导入也算一条依赖边。

`combat/terrain.py` 只回答一件事：这条路贵多少。困难地形是区域落地的一份场地事实
（`zones[].difficult_terrain`），但**计价在移动层**——它按经过的格子逐格收钱，不产生
事件、不挑成员、不按回合结算，所以它不是结算声明。地图没有垂直轴，"飞行"在
`statblock.movement_budget` 里就是"腿更快"，因此价格与预算必须由同一种速度出资：
`statblock.movement_mode` 从同一份 `speeds` 推出这笔预算由走还是飞付款，地形价只落在走的那一侧。

`combat/action_economy.py` 抽出行动经济的成本/支付契约（现在仍读 `combat["economy"]` 与 `combat["reactions"]`，不改存档字段）；`combat/trigger_windows.py` 与 `combat/trigger_window_flow.py` 承载通用触发窗口（当前注册 `after_damage`，`kind: trigger_window`）：窗口挂起伤害事件、收集带显式成本（`CapabilityCost` 语汇，仅触发语境允许反应槽）的 offers，由同一核心处理校验、支付、公开投影与结算分发。它与 GAP-43 的主动动作框架（`FeatureCapability` / `KIND_HANDLERS`）只共享成本语汇，不共用类型、注册表或生命周期；各领域结算仍留在法术与特性模块。

`combat/engine.py` 本身只保留意图入口（校验、结算、批次应用）、投影入口、遭遇预设，
以及回合、经济与位置的小工具；它自己的三块规则面拆成同级 mixin：
`combat/availability.py` 回答“这个 actor 现在能做什么”——意图、形态、物品激活，
以及自动行动替谁选什么；`combat/conditions.py` 负责状态的投影、免疫与到期；
`combat/environment.py` 负责掩护、遮蔽与灵光投影。三者都是 `__slots__ = ()` 的 mixin，
不持有自己的实例状态；掩护、遮蔽与灵光由无状态纯空间查询（`query_cover_record`、
`query_obscurement_row`、`query_effective_obscurement`、灵光投影）计算。投影先取不含
掩护/遮蔽/资料的 `_base_actor_view` 机械快照，再对其做一次纯查询并写入结果，因此不存在
`cover -> actor_view -> cover` 回调环，也不需要递归深度之类的引擎字段（如旧 `_cover_depth`）。

攻击附加选项在 `features/attack_declarations.py` 注册。新意图使用
`attack_declarations` ID 数组，可选 `sacred_weapon`、`light_extra_attack`、
`brutal_strike`、`stunning_strike`、`quivering_palm` 和 `hurl_through_hell`。
注册表校验 ID 和入口，但不改变各选项的规则时机；例如神圣武器影响本次掷骰，
震慑打击在命中后扣 Focus。旧布尔字段只作为兼容输入，不得与 ID 数组混用。
命中触发窗口的提交与命中结算继续从暂存伤害的 `attack_hit_triggers` 读取声明；该字段不进入
最终伤害事件或非 GM 的决策投影。

---

## 27.2 Encounter Access

剧情 encounter 和 sandbox encounter 需要明确区分。

优先级：

```text
bound story encounter
       >
explicit sandbox
       >
unprepared
```

如果 Adventure 当前节点声明了战斗但没有有效 canonical preset：

```text
unprepared
```

不会偷偷用 generic training encounter 顶上。

---

## 27.3 Campaign / Combat 解耦

Campaign engine 不 import combat engine。

Combat engine 也不 import campaign。

Runtime composition root 先从剧情状态投影：

```text
EncounterAccess
```

然后注入 combat。

这样避免：

```text
campaign <-> combat
```

双向依赖。

---

# 28. D&D AI Companions

AI 队友不是只存在 prompt 文本里的 NPC。

Canonical companion state 位于：

```text
ruleset_state.party.companions[*].ruleset_character
```

它们不塞入：

```text
instance.players
```

因为 `players` 仍代表真正玩家身份/权限。

---

## 28.1 Actor Identity

统一 actor ref：

```text
player:<uid>
companion:<id>
enemy:<id>
```

这解决：

- 谁能控制谁；
- 检定是谁做；
- initiative 上是谁；
- spell slot 属于谁；
- conditions 应用给谁。

---

## 28.2 自动行动

Companion 自动回合是：

```text
server-owned automatic intent
    ↓
normal validation
    ↓
normal resolution
    ↓
normal reducer
```

玩家不能提交“伪造的 companion intent”绕过 ownership。

---

# 29. D&D Delegated Checks

玩家可以声明：

> “让队友去推门”。

Planner 会尝试解析：

```text
actor_ref = companion:...
```

后续检定使用 companion canonical sheet。

这和“用玩家自身力量检定，然后叙事里说是队友推的”不同。

如果队友 identity 歧义：

```text
fail closed
```

而不是随便找一个。

---

# 30. D&D Exploration Spellcasting

战斗外施法不是第二套 spell system。

入口：

```text
exploration.cast_spell
```

前端只有在：

```text
available_intents
```

返回该 intent 时才显示。

探索与战斗通过 `spells/casting.py` 共用 effective known/prepared、始终准备授予、免费来源优先级、资源事件和 canonical 消费；战斗动作经济仍由 combat 拥有。无限槽优先于有限次数，`slot_level=0` 选择合法免费来源，显式正环阶消耗付费法术位：同环阶优先使用 Font 临时槽，再使用普通槽，一次施法只扣一个来源且不消耗免费次数；Font 槽保持独立投影，不并入普通槽或免费来源。探索继续拒绝非探索安全的确定性效果。

法术精通长休研究通过 runtime 声明的 `free_cast` 休息选项接入正式 service → runtime → resting 链路，队伍提交前进行非变更校验；短休不能替换法术。

它与 combat 共用：

- canonical spell known/prepared；
- spell slots；
- conditions；
- concentration；
- actor identity。

---

## 30.1 Exploration 可做什么

确定性：

- heal；
- buff；
- resource spend；

由服务端 resolve。

如果是：

> 必须针对 hostile combat target 的 damage spell

则在 exploration context 拒绝。

如果法术是合法已知法术、资源可合法扣除，但效果是 narrative / 非确定数值：

```text
consume legal resource
    ↓
narrative resolution
```

LLM 可以讲故事，但不能自己重写 numerical mechanics。

---

# 31. D&D Director 与临时遭遇

## 31.1 Director

Director 是规则 runtime 的可选层：

```text
current campaign state
      ↓
read-only proposal
      ↓
assist / manual / auto policy
```

它不等于让 LLM直接写 campaign state。

---

## 31.2 Temporary Encounter Proposal

自由剧情中，如果没有正式 Adventure encounter，AI 可以帮助生成临时遭遇候选。

关键点：

```text
plan_temporary_encounter
```

是：

> **只读 proposal。**

它：

- 不直接写 combat state；
- 不自动开战；
- 可以给 GM 预览/编辑；
- 最终仍经过 `combat.start` 的 authoritative validation。

正式绑定的 Adventure encounter access 优先，temporary proposal 不能伪造剧情 encounter identity。

---

# 32. 单一叙事时间线原则

即使 D&D 有：

- campaign 工具；
- combat 工具；
- adventure；
- companions；
- spells；

DiceFrame 仍保持：

```text
ONE public timeline
ONE action composer
ONE round loop
```

DND5E 工具是同一 Play 页的结构化工具 surface。

不是：

```text
剧情聊天室 A
+
战斗聊天室 B
+
AI 队友聊天室 C
```

这样可避免：

- 历史分叉；
- context 不一致；
- 多个“谁才是最新 scene”的 authority。

---


# 32A. WorldState：当前世界真相

这是 2026-09-17 合入 `main` 的另一条核心 authority。

入口：

```text
src/engine/world_state.py
src/engine/world_legality.py
src/engine/world_events.py
src/llm/world_prompt.py
```

`GameInstance.world_state` 是：

> **当前世界真相的唯一权威容器。**

它仍然属于 GameInstance Aggregate，不是第二个独立 aggregate，也没有独立数据库。

---

## 32A.1 当前结构

第一版：

```text
world_state
├─ schema_version
├─ revision
├─ clock
├─ facts
└─ scheduled_events
```

### `facts`

使用 canonical key。

示例：

```text
actor:p1.location
location:old_bridge.passable
ritual:clearing.status
npc:mayor.alive
```

不要把本地化 display name 当 identity。

每个 fact 还携带：

```text
visibility
source_round
updated_revision
```

visibility：

```text
public
gm
```

---

## 32A.2 唯一写入口

```text
apply_world_ops(instance, ops)
```

原则：

```text
整批 op 先校验
↓
全部合法
↓
原子提交
```

以下情况 fail closed：

```text
未知 op
未知字段
非法 canonical key
非法 scalar
坏 schema
未来 schema
损坏 scheduled event op
```

LLM 不应直接：

```text
instance.world_state["facts"][...]=...
```

---

## 32A.3 WorldState 和其它容器的边界

当前世界真相不要写进：

```text
ruleset_state
key_facts
lorebook_timed_state
memory
```

这些容器可以提供信息，但不能成为 WorldState 的替代 authority。

---

# 32B. WorldState 可见性

读取入口：

```text
project_visible_state(...)
```

原则：

```text
World truth
≠
Player-visible truth
```

GM-only facts 只能进入 GM 可见上下文。

普通玩家 projection 只得到：

```text
public
```

内容。

不要为了“让 AI 更聪明”把完整 world_state 无筛选塞给玩家问答或 AI 玩家。

---

# 32C. 世界行动合法性

入口：

```text
src/engine/world_legality.py
```

LLM / Planner 只提出：

```text
world_requirements
```

例如：

```text
act at location
move to destination
via location ids
```

最终 legality 由 server 使用权威 facts 判定。

---

## 32C.1 保守 fail-open on unknown，fail-closed on proven contradiction

如果世界明确记录：

```text
location:old_bridge.passable = false
```

玩家声明路线经过它，可以阻断。

如果：

```text
WorldState 空
地点不存在
角色位置未知
```

不能凭常识瞎补并阻断。

也就是说：

```text
未知 ≠ false
```

这一点对 AI 跑团非常重要。

---

## 32C.2 合法移动写回

当移动经过权威合法性确认后，server 才能写：

```text
actor:<uid>.location = ...
```

不是让 GM 文本里一句“你来到了教堂”直接改 canonical location。

---

# 32D. 逻辑世界时间与定时事件

入口：

```text
src/engine/world_events.py
```

世界时间只经：

```text
advance_world_time(+N)
```

推进。

流程：

```text
当前 logical clock
↓
推进到新时间
↓
按 (day, minute, event_id) 稳定排序
↓
结算所有到期 scheduled_events
↓
applied / failed
```

没有：

```text
后台实时 tick
独立世界 scheduler 进程
```

所以：

```text
页面刷新
重复保存
进程重启
```

不会自动把同一事件结算两次。

---

## 32D.1 Process 目前做到哪

当前能很好表达：

```text
20 分钟后毒发
14:00 仪式完成
明早城门关闭
两小时后援军到达
```

但还没有 first-class：

```text
Process {
  id
  participants
  progress
  state
  transitions
  end_condition
}
```

因此：

```text
NPC 正在从 A 前往 B
搜捕进度 63%
火势持续扩散
长期阵营战争逐步升级
```

还不是通用 Process Engine。

开发者不要因为已有 `scheduled_events` 就把 Entity / Relation / Process 写成“已完成”。

---

# 32E. Entity / Relation / Process 的未来扩展边界

未来如果要做：

```text
Entity
Relation
Long-running Process
```

应该继续以：

```text
GameInstance.world_state
```

作为当前世界 authority 的基础演进。

不要新增：

```text
WorldState2
EntityStateDB
LLMWorldTruth
```

这种并列 authority。

---



# 33. Lorebook / World / Memory

## 33.1 World 与 Lorebook

Lorebook 是 prompt knowledge/retrieval，不是当前事实 authority。当前事实由
`WorldState` 持有，历史由 `Memory` 持有，规则解释与裁定由 Ruleset Runtime 持有。
持久化 ownership 为：

```text
worlds                 世界 identity / compatibility
lorebooks              canonical book settings
lorebook_bindings      scope / role bindings
lorebook_entries       book entries
lorebook_embeddings    derived semantic cache
```

外部资料统一走：

```text
External Lore → Adapter → Draft/Preview → Canonical Store
→ Binding Resolver → Activation/Keyword/Semantic → Visibility → Budget → Prompt Projection
```

当前导入产品链为：

```text
LorebookView
→ POST /api/lorebooks/import/preview
→ 用户确认
→ POST /api/lorebooks/import
→ GET/POST /api/lorebooks/{book_id}/entries
→ GET /api/lorebooks/{book_id}/export
→ LorebookStore
```

Book 与 Binding 的生命周期也由同一产品链负责：`/api/lorebooks` 的 POST/PUT/DELETE
和 `/api/lorebooks/{book_id}/bindings`、`/api/lorebook-bindings/{binding_id}` 提供
显式 CRUD；导出统一使用 `lorebook_v3` serializer，
并在 DiceFrame 备份场景附带 native backup。前端 Golden 覆盖导入预览/确认、Book
切换、Activation Inspector、GM 与玩家安全视角以及导出请求契约。

`lorebook_bindings.scope_kind` 的 canonical 范围只有 `global`、`world`、`game`、
`character`；旧的 `viewer` / `actor` 名称不属于新 contract。Resolver 按 binding
order 合并当前运行时上下文中的多本书。外部导入条目使用按 book 作用域生成的
内部 canonical ID，外部 `uid` / `id` 只保存于 provenance，不会跨书覆盖条目。
重复创建 book ID 不使用 SQLite `REPLACE` 级联删除既有 binding 或 entries。

内容库打开资料册以 canonical `book.id` 为目标，只有已加载的世界才进入链接的
`world` 参数。历史 Book 的 world binding 可以指向已不存在的世界；此时按 Book
独立浏览、编辑和导出，并提示关联世界不可用。旧链接同时指定失效 world 和有效
book 时仍可打开该 Book；只指定失效 world 时继续拒绝。该浏览不会创建世界或重写
binding，也不会继承当前游戏的世界。条目 `world_id` 仅投影实际存在的 primary
world binding，关联世界缺失时为 NULL，canonical `book_id` ownership 与主册删除
保护保持有效。

Owner-only `GET /api/lorebooks/usage?game_key=...&viewer=...` 提供只读使用统计。
`services/lorebook_usage.py` 使用显式 store/instance 依赖；资料库启用数按 Book
的 `enabled` 统计（含未绑定 Book），本局名单使用运行时 `resolve_active_books`
以及当前 GM/队伍/角色视角，遵守显式选书、binding 启停与去重语义。计数单位是
资料册，条目数量另列；选中的资料来源不表示本轮所有条目已触发。响应只包含
Book identity、名称、启用状态、范围与条目数量，不包含条目正文。未选择对局与
无法确认对局分别返回 `none` / `unavailable`、`count: null`，不伪装为零本。
资料册页并列显示“资料库已启用”与“本局使用”，可展开名单；浏览其它世界不会
改变本局统计所用的运行时世界，启停或绑定修改后重新读取统计。

开局后 GM 工作台 → 场景 → 本局资料册读取 owner-only
`GET /api/games/{game_key}/lorebooks`。`services/game_lorebooks.py` 使用显式
store/get_game/catalog/save 依赖，最多替换 16 本本局可编辑来源，保留角色来源与其它
作用域；同步更新 canonical game bindings 和 `content_binding.book_refs` / 显式选书标记。
计划与确认经过 Agent 服务端审批链，读取和手动计划不需要模型。判定/回合处理中
拒绝修改；等待锁后重查 guard，保存跨 await 后检查 run/round/phase/actors/bindings，
不确定的结果保留 prepared 日志，不覆盖新状态或盲目重放。portable refs 和选书状态
经真实存档保存，重启继续生效。

`lorebook/operations.py` 由 owning store 保存 owner 私有 `lorebook_operations`。
`services/content_recovery.py` 将资料条目编辑/启停/有限归档与 before/after 快照在
同一 SQLite 事务提交；恢复保留 canonical IDs、可见性与来源，拒绝碰撞和后续版本
冲突。`content_metadata_recovery.py` 为世界简介/角色叙事采用 prepared → owning
文件写入 → applied 的日志，避免声称跨库文件原子性。模型和客户端只获得操作元数据，
不获得恢复快照。内容 → 资料册 → 内容撤销 / 回收站执行有审批的撤销/恢复，仅支持
接入后已记录的内容操作，不回退规则、角色 mechanics、已确认剧情或存档回合。
Agent 不提供永久清空，归档仅限 10 个明确自建条目或不超过 10 条的未引用非主册；
插件、内置来源与整本主册受保护。插件具名工具进入 Agent 需明确声明
`agent_effect=read_only/mutation/destructive`；动态具名适配器对三类原生插件调用均要求具体人工确认，
未知声明不注册。旧通用插件入口仍只接受 read_only。该声明不构成原生插件进程沙箱，
插件副作用不提供通用撤销。上述行为描述即公开权威边界。

v4 → v5 → v6 migration 保留 worlds 与 entry ids，并为每个 world 创建 deterministic
`world:<id>` primary book；`list_entries(world_id)` 是该 primary book 的兼容 façade。

启动时内置世界初始化包含零条目世界（如 `freeform_sandbox`），建立世界 identity、
空的 primary Book 与 primary binding；不伪造资料条目，重复初始化保留用户条目。
世界画廊“编辑资料册”仅直接打开已经存在的本地世界；内容包世界或尚未落地的
模板通过显式“创建副本并编辑资料册”调用已有 clone 边界后进入副本。
浏览目录不自动导入内容包、不把浏览目标写成当前存档的世界。

World core 负责：

- world identity；
- default/recommended rules；
- setting；
- starter scene；
- starter lore entry identities；
- deterministic lore metadata。

世界页的“预览 / 编辑世界”展示完整世界背景与默认开场，简要介绍单独编辑。
世界画廊与资料册页“世界操作 → 新建世界 / 编辑世界”共用 World feature 的
`WorldDefinitionEditor`，新建和编辑均提供名称、内容语言、简介、完整背景与默认开场。
`POST /api/worlds` 在创建边界一次保存独立的背景与开场，显式空值保持为空；
旧客户端省略这两项时仍沿用由简介初始化的行为。资料册入口在当前页面展开完整表单；
克隆后切换浏览目标并编辑副本，不修改当前存档的世界或运行时内容。
`GET /api/worlds/{world_id}/definition` 是 owner-only 的有界投影，只返回名称、
简介、背景、开场、语言与来源/可编辑状态，不返回原始模板或资料册条目。
读取用户世界使用 authored canonical 文本，内置/插件世界允许只读 locale 文本；
GET 不物化或写入模板。内置/插件世界需先克隆为“我的世界”才可修改。
`PUT /api/worlds/{world_id}` 独立更新 `world_setting` 与 `starter_scene`，
省略时保留、空字符串清空；编辑简介不再覆盖完整背景。更新保留 canonical
identity、规则、资料册条目、封面与 GM 风格。新默认值用于之后创建的对局，
既有对局继续使用已加载的运行时内容。

World core 中会固定 entry 的 canonical 语义，例如：

```text
id
type
tier
unreliable
sync_on_enter
triggers_recursive
visible_to
is_constant
match_mode
sticky
cooldown
delay
order
probability
group
group_weight
connected_to
```

Locale 只负责：

```text
name
keywords
content
```

等 display / language text。共享 `lorebook.db` 保存 canonical/core 条目，每局根据：

```text
instance.language
```

物化只读 locale view。语言切换不得新增、删除或重命名 canonical lore identity。

---

## 33.2 Hybrid Lore Retrieval

当前所有走标准叙事管线的 Ruleset 共用：

```text
src/lorebook/retrieval.py
LoreRetriever
```

它不是某个 D&D / CoC / Freeform 的专用实现。正常回合、历史 swipe 和桌外 GM/KP 问答都走同一个 retriever，只在：

```text
viewer scope
timer mutation policy
```

上有所不同。

第一版检索输入不是只看本轮玩家原句，而是：

```text
当前 actions_text
+
instance.scene
+
WorldState 中的 canonical location
+
当前 scene 实际出现的 NPC
```

默认**不扫描多轮历史**，避免旧关键词反复激活 sticky / cooldown / delay。

为了避免结构标签污染关键词检索，retriever 构造两份 query：

```text
lexical_query
  = 只有 action / scene / location / NPC 的实际值
  → KeywordMatcher

semantic_query
  = 带 [action] / [scene] / [location] / [present_npcs] 标签
  → EmbeddingClient
```

因此英文 Lore 的关键词如果恰好是 `scene`、`location`、`action`，不会仅因为 query 标签本身而每轮误命中。

既有 `KeywordMatcher` 仍然是基础检索，继续拥有：

```text
keyword / regex
any / all / not_any / not_all
constant
recursive trigger
sticky
cooldown
delay
probability
group / group_weight
tier / order
```

语义检索只是可选增强，不替代这些语义。

Lorebook v2 还实现 secondary keys 与 ST-style selective logic、大小写/整词控制、
entry 级正则、带深度与 non-recursable guard 的内容递归扫描，以及多组名的 group
competition。这些 mechanics 仍由 `KeywordMatcher` 持有，通用 retriever 只负责
加载、编排和投影。

这里有三个互不派生的概念，必须分别保存：legacy DiceFrame `match_mode` 管 primary
匹配；canonical `selective`（CCv3/ST 的布尔）决定 `secondary_keys` 是否参与 gate；
`selective_logic` 决定 secondary keys 如何组合。`selective=false` 保留 keys 作为
数据但不做过滤。primary 不命中时 secondary 永不参与判定。ST/CCv3 的正则是
JavaScript，而 DiceFrame 执行 Python `re`：只有安全子集执行，不兼容的 pattern
原样保留并给出 preview warning，绝不经第二个 runtime 求值。

运行时 resolver 会按 global/world/game/character binding 合并多本书，并把 book
settings（scan depth、recursive scanning、token budget、vector default）附加到
本轮候选。Book 自身的 `enabled` 是 runtime 决定而非展示标签：停用的 Book 直接
不进入候选，其 retrieval setting 变更也会 bump `revision`，因此同一秒内的连续修改
不会被缓存吃掉。条目归属遵循 canonical invariant：主世界书 `world:<id>` 的条目带
`world_id`，独立 Book 的条目为 NULL，跨 Book 移动时同步重建该投影。`off` 不产生语义候选，`hybrid` 与关键词并行，`vector_only` 仅由语义
候选进入；所有候选仍须通过 visibility、timer、group 与 budget。每轮 dry-run
ActivationTrace 保存在运行时实例并可由 `POST /api/lorebooks/activation-preview`
查询；玩家视角对隐藏条目 fail-closed，不暴露其 id、名称或原因。

Legacy world projection 默认保留旧 fuzzy 行为；`lorebook_v3`、SillyTavern 与 native
Book 默认关闭 fuzzy，只有 Book settings 明确启用时才打开。fuzzy fallback 仍受
entry 的 secondary、大小写、整词和正则边界约束，不得绕过新 matcher contract。

---

## 33.3 Embedding 与派生缓存

世界书语义检索复用长期记忆已经使用的：

```text
MemoryStore.embedding_client
```

`GameHandler` 通过惰性 provider 把同一个客户端提供给 `LoreRetriever`，因此不存在第二套：

```text
LoreEmbeddingClient
LoreEmbeddingProvider
LoreEmbeddingSettings
```

配置仍然是统一的：

```text
embedding_enabled
embedding_provider_ref
embedding_model
embedding_max_input
```

未配置 embedding，或 provider / query / batch 调用失败时：

```text
semantic skipped
        ↓
scene/location/NPC anchors + KeywordMatcher continue
        ↓
round continues
```

Embedding failure **不得**让正常回合失败。非数字、空向量、`NaN`、`Inf`、维度不一致等坏数据同样 fail-soft。

世界书 entry 向量缓存在 `lorebook.db`：

```text
lorebook_embeddings
```

当前 Lorebook SQLite `user_version = 10`。`vector_activation` 是 `off`、`hybrid`、`vector_only` 三态文本字段；v6 会把旧 v5 布尔值安全转换为 `off`/`hybrid`，并保留 `book_id` 与条目数据。v7 增加 `lorebooks.revision`（条目与 retrieval setting 变更计数，用于失效 matcher 缓存），v8 增加 `lorebook_entries.selective`（`secondary_keys` 是否参与 gate，默认 `1` 保持既有行为），v9 增加 `lorebook_entries.regex_executable`（该条目的正则是否允许执行，默认 `1`；JS 正则无法安全映射到 Python 时由 adapter 置 `false`，Matcher 便永不执行）。v10 增加 owner 私有操作日志 lorebook_operations，保留内容和绑定原值；快照属于恢复数据，不是 embedding 缓存。缓存键：

```text
(entry_id, language, embedding_profile)
```

并保存：

```text
content_hash
embedding
updated_at
```

`embedding_profile` 绑定模型 / endpoint identity / max input，不包含 API key；`content_hash` 对真正送去 embedding 的：

```text
name
type
keywords
content
```

计算。内容变化、语言变化、模型/端点变化都会自然 cache miss 并 lazy batch 重建。

这张表是：

> **纯派生缓存，不是世界知识 authority。**

整表删除后系统仍能重新构建；条目、世界或插件内容删除时同步清理相关 cache row。

当前没有引入：

```text
FAISS
Chroma
Qdrant
Milvus
pgvector
```

世界书规模下仍使用 SQLite + Python cosine similarity。

---

## 33.4 Hybrid Merge / Visibility / Timer 边界

当 embedding 可用时，Keyword 与 semantic 可以在同一轮都提供候选。

最终结果按 canonical entry ID 去重，并稳定排序：

```text
tier
↓
order
↓
source priority
↓
semantic score
↓
id
```

`core / background / archived` 与 entry `order` 始终高于“它是 keyword 还是 semantic 命中”；source priority 只在同 tier + 同 order 时作 tie-break，避免低优先级条目先吃掉 Lore budget。

Pure semantic hit 只是：

> **“可能相关的已有条目”**

不是：

> “当前世界刚刚发生了这件事”。

因此 semantic hit：

```text
不写 WorldState
不写 Memory
不改 Ruleset state
不触发 scheduled event
不决定战斗 / 检定 / 经济结果
```

玩家视角检索在 semantic rank **之前**就先做 `visible_to` 过滤，防止 GM-only 条目因为向量相似而进入 player-safe candidate set。

现有 `lorebook_timed_state` 的 sticky / cooldown / delay 仍由 KeywordMatcher 语义控制。Pure semantic candidate 不偷偷推进 timer；桌外问答使用计时状态副本，不改变真实 timer。

`GameStateCodec` 在 save/load boundary 将旧的 `status/remaining` 计时器规范化为
独立的 `sticky_remaining`、`cooldown_remaining`、`delay_remaining` 计数器；读取旧
存档不要求数据库降级。`GameInstance.update_lorebook_timed_state()` 同时兼容两种
形状，后续保存会收敛到 canonical representation。

---

## 33.5 Lore Prompt Projection 与 Authority

GM 上下文中的 Lore 不再只是弱语义的：

```text
【世界观知识】
[type] name: content
```

当前投影使用：

```text
【当前相关世界设定】

[id=...][type=...][tier=...][unreliable?]
name:
content
```

并明确告诉模型：

```text
WorldState / 系统裁定 / Ruleset Runtime
        >
Lorebook explicit canon
        >
history / memory
        >
LLM improvisation
```

这里的 `>` 是 authority / current-truth precedence，不是“Lorebook 必须照剧本演”。

具体约束是：

```text
Lorebook 只约束它明确声明的事实
未声明部分属于开放空间，可以合理即兴
Lorebook 不是剧情脚本，不要求玩家按预定路线行动
玩家/系统造成的后续变化以当前 WorldState 为准
unreliable 是传闻 / NPC 认知 / 主观陈述，不自动升级为客观事实
```

例如 Lorebook 说旧桥初始可通行，但游戏过程中 WorldState 已经记录：

```text
location:old_bridge.passable = false
```

则当前事实以 WorldState 为准。

这保证增强世界书的目标是：

```text
减少遗忘 / 设定冲突
```

而不是：

```text
降低玩家自由度
```

GM 完整上下文可以保留 canonical Lore entry ID 作为一致性和诊断线索；player-safe Q&A 不输出内部 ID，只保留：

```text
type
tier
unreliable
name
content
```

避免内部命名本身剧透。

Lore 仍受既有 token/char budget。`context_builder` 会记录最终注入和因预算裁掉的 entry ID；结合 retriever 的 keyword / semantic / final debug 信息，可以区分：

```text
没有召回
召回但被 budget 裁掉
召回并注入但模型没有遵循
```

---

## 33.6 Long-term Memory

Memory 与 Lorebook 不是同一东西。

### Lorebook

偏“世界固有设定 / 规则化世界知识”。

### Memory

偏“这局实际发生了什么”。

Memory 可能带：

- embedding；
- delta；
- namespace；
- economy outbox delivery。

Hybrid Lore Retrieval 复用同一个 `EmbeddingClient`，并不意味着两个存储合并：Lorebook 仍在 `lorebook.db`，长期记忆仍在 `memory.db`，authority 与生命周期不变。

---

### 当前 Confirmed Event → World Memory 的真实程度

当前 `main` 已有：

```text
普通 memory_delta → MemoryStore
durable memory outbox
rollback reversal
D&D 部分权威 EventBatch → memory projection
```

但尚未有一个通用的：

```text
所有 Confirmed Event
↓
统一长期价值筛选
↓
World Memory
```

管理器。

因此不要把：

```text
confirmed_items
```

和：

```text
MemoryStore 长期记忆
```

当成同一个概念。

前者更接近“已经确认、需要在当前/后续上下文避免反复讨论的事项”；后者是独立长期存储与召回系统。

## 33.7 Namespace

长期记忆按：

```text
memory_namespace
```

隔离。

重开/重置会旋转 namespace。


# 34. Content V2

## 34.1 Canonical Identity

例如：

```text
fighter
longsword
athletics
npc_innkeeper
```

是 identity。

```text
战士
Fighter
ファイター
```

是 display。

不能把翻译名拿去做：

- save key；
- rules reference；
- internal joins。

---

## 34.2 Compatibility Pipeline

```text
Legacy / V1
      ↓
Compatibility Adapter
      ↓
Canonical Current Model
      ↓
Runtime Mechanics
      ↓
Typed Locale
      ↓
UI
```

旧 shape 的支持应集中在入口 adapter。

不应在所有业务代码里充斥：

```python
if old_field:
elif new_field:
elif another_old_field:
```

---

# 35. Rule Locale 与 World Locale

## 35.1 Rule Locale

Rule locale 可以翻译：

- ability name；
- skill name；
- item display；
- descriptions。

不能替换：

- damage formula；
- skill pools；
- permissions；
- capabilities；
- combat model；
- mechanics categories。

---

## 35.2 World Locale

World locale 只能修改：

- world name；
- description；
- setting；
- starter scene；
- lore `name/keywords/content`。

不能：

- 增删 lore entry；
- 重命名 canonical entry identity；
- 修改 deterministic trigger/config。

---

# 36. Plugin Architecture

## 36.1 Plugin Host

主要边界：

```text
src/plugin_host/
├─ host.py
├─ install_journal.py
├─ manifest_validation.py
├─ package_io.py
├─ support.py
├─ descriptors.py
├─ capabilities.py
├─ content.py
├─ contracts.py
├─ marketplace.py
├─ mechanics/
├─ views/
└─ ...
```

`host.py` 编排运行时加载和安装事务；`manifest_validation.py` 负责包内声明、配置 schema
和权限声明的校验，不加载运行时、不发布插件。权限定义与推导仍由 `policy.py` 负责。
`package_io.py` 负责 ZIP 打包与解压、定位包根目录和原子写入 JSON；`PluginHost.package_files`
仍是对外入口，安装事务及其发布、恢复和回滚仍由 `host.py` 负责。
`install_journal.py` 负责安装日志的读写与崩溃恢复；发布锁与安装事务仍由 `host.py` 持有和编排。
公网下载与镜像轮换不在插件宿主内实现：`MirrorManager` 与统一超时策略位于 `src/net/`（见工程规则 §10.6），插件宿主通过 `src.net.mirrors` 消费。

---

## 36.2 插件类型

当前 descriptor 单一来源 `support.py` 包括：

| Type | Mode |
|---|---|
| content-pack | static |
| theme | static |
| voice-pack | static |
| channel-adapter | plain subprocess |
| provider | JSON-RPC provider process |
| tool | JSON-RPC tool process |
| bot-extension | JSON-RPC bridge process |
| import-export | reserved |

---

## 36.3 Process Boundary

```mermaid
flowchart LR
    HOST[PluginHost]

    subgraph Static[Static]
      C[Content Pack]
      T[Theme]
      V[Voice Pack]
    end

    subgraph Proc[Plugin Processes]
      CA[Channel Adapter]
      TOOL[RPC Tool]
      PROV[RPC Provider]
      BOT[RPC Bot Extension]
    end

    HOST --> C
    HOST --> T
    HOST --> V

    HOST <--> CA
    HOST <--> TOOL
    HOST <--> PROV
    HOST <--> BOT
```

插件进程不等于 in-process 任意 Python import。

RPC plugin 经过：

- descriptor validation；
- capability init；
- permission；
- host lifecycle。

---

## 36.4 Plugin Type Descriptor

插件类型的：

- support level；
- process mode；
- inferred permissions；
- required permission；
- contribution mapping；
- cleanup semantics；

集中在 `support.py`。

新增 plugin type 不应该：

```text
host.py 加一个 if
frontend 再加一个 if
permissions 再加一个 if
registry 再加一个 if
```

而应该扩展 descriptor 及对应 runtime initializer。

---

## 36.5 沙箱机制与声明式视图（L1–L4）

`src/plugin_host/mechanics/` 实现内容包 `mechanics` 贡献的确定性 WASM 沙箱（Host ABI v1，见 [ADR-0019](adr/0019-content-mechanics-sandbox.md) 与 [MECHANICS_ABI_CN.md](plugins/MECHANICS_ABI_CN.md)）：`runtime.py` 仅在函数内惰性导入可选依赖 `wasmtime`（未安装时离线校验与静态包不受影响，启用/执行显式报 `mechanics_host_unavailable`），每次调用使用独立 Engine/Module/Store/Instance、fuel/epoch/内存上限、禁浮点 canonical JSON 与唯一的 `df.rng_i32` import 白名单；`transaction.py`（`run_mechanics_action` / `run_mechanics_readonly`）、`state.py`、`budget.py`、`idempotency.py`、`effects.py`（复用中立词表 `src/engine/effect_vocab.py::EFFECT_OPS`）与 `hooks.py`（`MechanicsHookService`）将 `resolve` / `on_event` 写 hook 纳入 `StagedGameTransaction`、聚合预算与按 `action_id` 幂等重放。在 WebUI 边界，`src/webui/services/mechanics_binding.py`（`MechanicsRuntimeBinding`）适配规则集自有的 effect 矩阵与准入；`src/webui/mechanics_gameplay.py` 在锁内快照上提供只读 `mechanics_derived` / `mechanics_actions` overlay（`mechanics_response_overlay`），并将 `mechanics.action` 意图交由 `src/webui/services/ruleset_transactions.py::execute_mechanics_action_transaction` 原子提交；`src/webui/mechanics_events.py` 在权威结算提交后按 `(plugin_id, contribution_id)` 确定性顺序把映射事件桥接到 `on_event`（每个贡献独立 staged transaction，并过滤 `source == "mechanics"` 避免级联）。

`src/plugin_host/views/` 是规则中立的声明式视图层（11 个组件词表与 8 个标准表面，含 `manifest.py`、`template.py`、`vocabulary.py`、`locales.py`、`render.py`，零 ruleset/webui/wasmtime 依赖；见 [VIEWS_CONTRACT_CN.md](plugins/VIEWS_CONTRACT_CN.md)）。`src/webui/services/view_projection.py` 经 `GET /api/modules/{module_id}/views`（`src/webui/routes/modules.py`）与 `GET /api/games/{game_key}/views`（`src/webui/routes/games.py`）提供服务端只读投影，统一执行 `owner|gm|player` 可见性裁剪、i18n 解析与查看者动作再鉴权，并在对局视图接口中将静态 `views` 贡献与 `mechanics` 的 `derive` / `available_actions` / `actions[].view` 合并输出。前端 V3（`frontend-v3/src/features/views/`）由 `ViewNode.vue` / `ViewSurface.vue` 仅按固定组件词表渲染、不在浏览器执行包代码；对局内通过 `game/GameSurfaceHost.vue` 挂载各标准表面，由 `game/useGameViews.ts` 按 `(gameKey, language, revision)` 将多个表面宿主合并为单次全量 `GET /api/games/{game_key}/views` 请求（避免按表面放大沙箱调用），动作点击统一提交到 `POST /api/games/{game_key}/intents` 并经 `game/gameViewsBus.ts` 推进视图 revision。

对局中实际挂载的表面以 `in_game_mounted` 为准。模组详情读取单包记录，对局投影则可读取变体展开、补丁应用后的自定义记录。

---

# 37. Bot / Channel Adapter 边界

Bot 不是一套独立游戏引擎。

Channel Adapter 的职责：

```text
Platform message
      ↓
normalize actor/game
      ↓
DiceFrame HTTP API
      ↓
same service / GameInstance path
```

因此：

- Web 玩家；
- QQ/Telegram/其它 channel；
- plugin transport

应该最终进入相同 authority path。

---

## 37.1 Bot Authentication

Bot 请求可以来自：

- global bot token；
- plugin-specific API token。

如果代表玩家，还需要：

- game identity；
- `X-Bot-Actor`；
- actor allowed；
- player access open。

Bot token 只证明：

> “这个请求来自被授权的 Bot/Plugin”。

不证明：

> “它可以替任意玩家做任意事”。

---

## 37.2 Bot Card Rendering

`src/bots/bridge_core/card_renderer.py` 的 PNG card 是 presentation side effect。

CJK 字体必须通过真实 glyph 检查。

找不到字体：

```text
render fails
    ↓
caller degrades to plain text
```

绝不回退到不含 CJK 的 Pillow default font 生成满屏 `□□□□`。

这说明：

> 卡片渲染失败不能成为游戏命令失败原因。

---

## 37.3 平台无关推送底座与 OneBot 传输隔离

聊天平台接入分层如下：

1. **平台无关聊天核心（`src/bots/bridge_core/`）**：
   - `client.py` 封装 Bot 鉴权 HTTP 与实时 SSE 订阅（`iter_game_sse`，携带 `Last-Event-ID` 断点续传）；
   - `service.py`、`commands.py`（配合 `command_lexicon.json`）、`roll_selection.py`（`RollSelectionRegistry`，强制私密检定仅限私聊、并将列表序号与 `request_id` 快照绑定）、`presenters.py` 与 `src/localization/locales/bots/bridge_core/` 统一承载跑团指令、多语言展示与自由掷骰/待掷检定/桌边发言/属性加点/GM 控场能力；
   - `sse_sync.py`（`BridgeSyncCoordinator`）维护按聊天流隔离的 SSE 订阅、指数退避重连、`revoked` 清理与轮询兜底，并在换绑/解绑时按 `binding_version` 立即取消旧连接与在途同步任务；
   - `projection_sync.py`（`BridgeProjectionSyncer` + `BridgeSyncSink` / `TextBridgeSyncSink`）统一持有状态差分、多群独立游标、`run_id` 重置、每步异步前后 `binding_version` 防串流校验、断线多回合顺序补发与窗口遗漏提示（`on_rounds_missed`）、投递失败重试与隐私隔离（仅通知付款人、过滤私密发言与私密检定）。新平台（Discord、Telegram、Slack 等）只需实现 `BridgeSyncSink` 渲染回调即可复用完整实时推送，无需复制差分逻辑。
2. **协议专属传输层（`src/bots/onebot/` 与 `plugins/qq-napcat/`）**：
   - `src/bots/onebot/` 仅负责 OneBot v11/v12 协议自动探测、正/反向 WebSocket 连接与消息段归一化（兼容 NapCat、SnowCatQQ、SnowLuma、Lagrange），不混入跑团业务或非 OneBot 平台逻辑；
   - `plugins/qq-napcat/src/bots/qq/web_sync.py` 作为薄 Sink 委托给 `BridgeProjectionSyncer`。

---

# 38. Web Access / Security

## 38.1 Owner

Owner 使用 access password / bearer 进入后台管理能力。

---

## 38.2 Player Share

Player share 不是把 owner token 发给玩家。

访问会解析：

- game；
- share user；
- player access state；
- room password/token；
- endpoint allowlist。

Owner 预览玩家视角时会保留 viewer identity 与 acting player identity 的区分。

---

## 38.3 Room Password

如果本局设置 room password：

```text
verify password
   ↓
obtain room_token
   ↓
player API
```

而不是每个 endpoint 都直接接受后台 access token。

存储与有效期（`room_access` slot schema 3）：

- 房间密码只存加盐 PBKDF2 哈希（与 owner 访问密码同一格式）；GM 只能设置、替换或取消，不能回看。新密码至少 6 位，旧的较短密码哈希继续有效；
- 每次密码验证成功各自签发一个 room token，只存 SHA-256 摘要与过期时间（默认 30 天，`TRPG_ROOM_TOKEN_TTL_DAYS`，上限 365）。修改或取消密码会吊销全部 room token；
- 移除玩家**不**轮换 room token：那会把其他所有玩家一起踢出。被移除的玩家失去席位（席位凭证被吊销）；room token 只把守大厅，若要连大厅也拒之门外，GM 修改房间密码即可；
- 密码在创建、修改、验证时一律不 trim；只含空白的密码被拒绝；
- room token 只经 `X-Room-Token` 请求头传递，绝不进 URL（SSE 用一次性 ticket 认证）。访问日志另外会脱敏 `room_token`、`ticket`、`seat`、`seat_token` 查询参数；
- 密码尝试按「IP + 规范化后的游戏」令牌桶限流：5 次，之后每 30 秒回补 1 次。只有验证处理器明确标记为「密码错误」的尝试才消耗令牌，输对或其它错误不计。同一 IP + 同一局的尝试串行执行，并发猜测无法在失败被记录前一起通过检查。等待时间只由令牌缺口决定（被拒的请求不消耗令牌，不会把下一次机会往后推），最长 30 秒——是减速不是封锁。不设跨局的 IP 总上限，某一局的失败不影响其它局。共用出口 IP（隧道/代理/NAT）的玩家共享同一个桶，只保证等待有上限，无法在同一 IP 内区分人——同一 IP 后的捣乱者可以和正常玩家抢每一个回补的令牌；在按地址计的桶之外再加按会话计的桶，是可能的后续改进。请求体在排队等锁之前读完（限时 10 秒），等锁也限时 10 秒，上传卡住的请求不会占住锁。客户端身份取直连对端地址，IPv6 按 /64 前缀计（所有限流桶一致），在同一 /64 内轮换地址得不到新额度；不信任 `X-Forwarded-For`（项目没有可信代理配置）；
- 只有在（事件循环外的）校验完成后密码哈希仍未变化才签发 token，校验期间改密码不会产生有效 token；
- 加载含明文房间凭据的存档（schema < 38）时立即用哈希重写 `state.json` 与 `state.backup.json`；
- 暂存提交（`replace_persisted_state_from`）从不覆盖实时的 `room_access` 槽；
- 导出/导入永不携带密码哈希、room token、席位凭证与 bot 绑定令牌；带密码的存档导入后玩家入口为关闭状态，GM 设置新密码并重新开放即可。

---

## 38.4 SSE Ticket

SSE 支持一次性 ticket：

```text
obtain ticket
    ↓
GET SSE?ticket=...
    ↓
consume
```

无效/过期票据拒绝。

这避免在 EventSource URL 上长期暴露更高权限 credential。

---

## 38.5 Owner 设备令牌与扫码配对

当前 owner access 有两类平级凭据：

```text
访问密码
设备令牌
```

访问密码：

```text
只保存 PBKDF2 hash
服务端不持有明文
```

设备令牌：

```text
高熵随机 token
落盘只存 SHA-256 digest
可逐台吊销
```

### 配对入口

后端：

```text
src/webui/pairing.py
src/webui/routes/pairing.py
src/webui/device_tokens.py
```

大致流程：

```text
已登录 Owner
↓
POST /api/pairing
↓
生成一次性短 TTL pairing code
↓
手机匿名 POST /api/pairing/claim
↓
兑换 device token
↓
后续作为 Authorization: Bearer
```

`claim` 在设备还没有任何 credential 时发生，因此必须匿名可达；安全性来自：

```text
短 TTL
一次性
摘要存储
abuse guard
login audit
```

不要把 `/pairing/claim` 简单塞进“必须已登录 owner”的 middleware，否则扫码登录流程会自锁。

### 前端入口

相关区域：

```text
frontend-v2/src/components/DevicePairingButton.vue
frontend-v2/src/features/admin/settings/DevicePairingModal.vue
frontend-v2/src/features/admin/settings/DevicePairingPanel.vue
frontend-v2/src/components/common/QrCode.vue
```

QR 只是 transport / UX，最终 authority 仍在 access control 与 pairing service。



## 38.6 扫码传存档与整机换机

`src/webui/routes/handoff.py` 的 `/api/sync/handoff/qr/*` 只向有权管理接力的本机用户或已认证 owner 开放，要求确认头。前端以目录中的 `qr_transfer` 判断是否显示扫码入口。Android 优先调用 `scanQrCode`，浏览器通过按需加载的 jsQR 在本机识别摄像头画面或截图。图片不上传。

`src/webui/handoff_qr.py` 优先复用主服务可从局域网访问的 HTTP(S) 端口（DFQR2），否则在选定的私有 IPv4 地址上打开临时 TCP 端口（DFQR1）。容器或反向代理可通过 `TRPG_HANDOFF_LAN_URL` 明确指定手机可达的私有 IPv4 和发布端口，例如 `http://192.168.1.20:18000`。本机 Windows 发送端会显示实际端口和仅限专用网络同一子网的防火墙命令，用户点击修复后才请求 Windows 授权。仅允许本机直接访问，端口绑定当前等待领取的二维码，拒绝授权不影响继续扫码。每个实例只保留一份内存快照，五分钟过期。领取票据和传输密钥独立生成，领取只交换票据、DFHE1 密文和协议控制数据。扫码不配对、不签发设备令牌。只向可信设备展示二维码。无法直连时使用文件导入。

收到的文件仍需用户确认。单档交由 `HandoffSyncService` 判定分叉，整机交由 `FullBackupService` 检查和恢复。包含密钥时仍需额外的备份口令。传输送达不代表已导入。

# 39. Generated Images / Scene Media

## 39.1 Asset 与 Game State 分离

图像后端保存独立 asset。

GameInstance 只保存：

```text
ImageReference
asset_id
```

而不是把 base64 图片塞进 save。

---

## 39.2 Scene Image 与 Map Background 分离

两个概念：

```text
scene_image      当前叙事/轮次视觉
map_background   地图背景
```

生成一个 scene image 不会自动替换地图。

存档卡片“存档操作 → 更换头图”使用 `GameSceneImageDialog`，复用 GM 工作台的
`AdventureSceneImagePicker` 和既有 `POST /api/games/{game_key}/scene-image`
边界。支持 PNG/JPEG/WebP（8 MB 上限）上传及恢复内容默认；服务端保持 GM
权限校验。弹窗锁定选中的 canonical game key，失败保留草稿供重试，写入期间
禁止重复提交与关闭。成功后刷新存档索引与图片引用，首页缓存按引用变化更新；
不切换当前对局、不修改世界模板或回合状态。晚到的默认图预览会释放 blob URL。

---

## 39.3 Manual Current-round Generation

GM 手动生成当前回合图时：

```text
read target narration
   ↓
generate image
   ↓
re-fetch current instance
   ↓
verify run_id unchanged
   ↓
verify target round still exists
   ↓
attach reference
   ↓
save
```

如果期间：

- restart；
- reset；
- rollback；

旧图不会写进新 run。

---

## 39.4 Save Failure

如果 image provider 成功，但：

```text
save_instance failed
```

service 会恢复原来的 scene image refs。

避免：

```text
memory says new asset
disk save still old state
```

的半提交。

---

# 40. Narrative Presentation Controls

当前 per-game persisted controls 包括：

- `play_mode`
- `narrative_perspective`
- `gm_style_override`

---

## 40.1 `play_mode`

明确区分：

```text
free
adventure
```

不再只用“有没有 adventure_binding”到处猜当前玩法。

---

## 40.2 GM Style

World 可以提供：

```text
gm_style
```

GameInstance 可以：

```text
None  → 跟随 world
dict  → 显式覆盖
```

最终 prompt 只渲染一份 effective style。

GM style 只能影响：

- tone；
- verbosity；
- pace；
- custom narration instructions。

不能影响 mechanics。

---

# 41. Frontend Capability Gating

游玩页的 `AdventurePanel` 入口与检定并排放在场景标题栏；内容通过共享 `Modal` 传送到页面根部，关闭时不在对话区占位，打开时也不改变时间线和输入框尺寸。冒险投影和节点操作仍沿用原有游戏级权限与服务端接口。

Adventure v2 可由 GM 提示词输出 `ADVENTURE_COMPLETE` 建议。建议只在对应回合日志提交后，校验其活动节点、理由及已存在的 GM 日志回合，并存入 Adventure runtime 进度；它不会推进节点或执行 outcome。建议和证据仅投影给 GM；GM 可在 AdventurePanel 查看、关闭提示或忽略建议，忽略会按节点抑制重复提示。节点仍须由 GM 使用既有 `adventure.node.complete` 命令确认；节点完成事务会清理对应建议，失败则随进度快照回滚。

规则声明 `adventure_progression` 时以声明为准；未声明时单人局默认开启 `auto_confirm_completion` 与 `activation_narration`（与战役自动化“solo 即 auto”同一约定：单人局的叙事者就是唯一的 GM），其余对局保持 advisory-only。开启后，回合提交后引擎自动确认叙事者的节点完成提议；确认仍只经同一节点完成事务（gates / world ops / ending 冻结 / 奖励出口，全有或全无），被拒的提议即丢弃。exclusive 节点的分支不由叙事者决定：节点后果落世界之后，先看玩家的 `choice_requests`（请求一致即采用），否则取 gates 唯一放行的分支，选定即记录 `selected_choices`。玩家请求分歧或多个分支可行属于“待决”而非拒绝：提议保留给 GM，当轮继续结算其它提议；零个分支可行则丢弃。

待决的提议由游玩页直接呈现：对话区上方的 `AdventureChoiceCard` 列出该节点的全部分支，GM 点击即提交带 `choice_id` 的 `adventure.node.complete`，被拒原因显示在按钮旁；AdventurePanel 的浮动提示不再为这类提议重复弹出。卡片只投影给 GM，提交走面板已有的同一意图路径。

GM 侧场景区块把 `ADVENTURE_COMPLETE` 写成义务而不是可选建议：活动节点目标在本轮明确达成时必须输出，未达成不得输出，是否推进由服务端校验；示例给出完整的 `ADVENTURE_COMPLETE:{...}` 行，标签块里只写 JSON 本体的行也按该标签读取。

给模型的【当前场景与目标】区块有独立预算（不超过 4096 字符，且不超过上下文总预算的十分之一）。目标、活动节点名与后继提示先占位，活动节点的正文在剩余预算内均分，而不是固定截取前 800 字；超出份额的正文保留开头与结尾（作者习惯把完成条件写在末尾）；预算不足时先舍正文、保留目标。冒险包内的 NPC / 场景实体只用于引用校验和世界实体登记（仅 ID，不含描述），其正文不进入模型上下文；人物与设定资料由模组资料册（`contributes.lorebooks`）提供。无效、被拒、待决与已登记的叙事者提议都写入运行日志。

完成行的规则还作为 GM 上下文的最后一行重复一次（`format_scene_reminder`，文案在 `locales/adventures/scene_context.*.yml`，按对局语言渲染）。小模型会丢掉长提示顶部的规则：实测同一模型（deepseek-v4-flash）同一场景，只在开头给出规则时 8 个已完成回合里提议 2 次；最后一行点名节点与回合号后 6 个已完成回合全部提议，未达成的回合则不提议。真实回合管线的整体对局中，新代码 5/6 局自动完成节点，`main` 上 0/6。该提醒只回指规则，不授予任何推进。

GM 工作台在桌面和手机上均由显式收起按钮或 Esc 关闭，点击外部区域及操作嵌套弹窗不会收起工作台，未完成输入保持挂载。队伍成员列表下方并排提供“邀请好友”和 GM 专用“房间密码”入口；`RoomPasswordDialog` 独立负责设置、替换与显式移除密码，继续使用已有服务端校验和权限接口。对局设置只提交已修改的奖励与暂离策略，不再拥有密码字段或密码写入路径。

设置的版本检查、更新渠道、下载与安装位于“关于”；只有已保留版本的回退入口位于“通用 → 系统维护”。搜索及更新通知深链接分别指向对应位置，回退仍调用既有确认与启动器流程。

前端不应该：

```ts
if (ruleId === "dnd") showSpellButton()
```

正确方式是：

```text
backend ruleset metadata
available_intents
capabilities
        ↓
frontend render
```

例如战斗外施法按钮只有在：

```text
exploration.cast_spell
```

出现在服务端 available intents 时显示。

这意味着：

- custom D&D-like ruleset 不必被 `rule_id` 特判；
- runtime 可以逐步扩展 capability；
- 客户端不成为 mechanics detection owner。

---

# 42. Update / Deployment 架构

DiceFrame 当前支持：

```text
Source
Windows Portable
Managed Docker
```

下载更新状态机可共享，但“谁有权提交安装”不同。

Windows x64 便携/安装包和托管 Docker linux/amd64 的更新包随版本携带本地向量的 CPU 推理依赖。发布构建使用锁定的 wheel，在打包环境中跑真实推理。模型文件存放在 `data/models`。启用本地模型时先验证推理，再提交通过验证的同一实例。下载期间的自动启用要求向量配置仍处于发起时的版本。

---

## 42.1 Source

更新使用本地 backup transaction。

---

## 42.2 Windows Portable

候选版本由 Windows launcher 控制切换。

应用本身不能在运行中假装完成 launcher 的原子版本切换。

覆盖升级同样由 launcher 负责（`src/launcher/OverwriteUpgrade.cs`）。用户把新包解压覆盖到安装目录时，新版本落在根目录 `app/`、`python/`，而 `current.json` 仍指向 `versions/` 里的旧版本。启动时若根目录载荷的 `app/src/version.py` 版本严格新于当前版本，launcher 把它搬进 `versions/v<版本>/`、暂存同一个启动器、写入与应用内更新相同的 restart signal，再走同一套 health / probation / commit；失败回滚到覆盖前的版本。该步骤必须先于旧布局清理执行，否则覆盖进来的载荷会被当成旧布局删除。根目录版本不比当前新、版本读不出、或安装从未使用 `versions/` 时不做任何事。

房主本机界面由 launcher 的应用窗口承载（`src/launcher/AppWindow.cs`，WinForms + WebView2）。launcher exe 嵌入 `PerMonitorV2,PerMonitor` DPI manifest，使 WebView2 客户区按当前显示器的原生 DPI 光栅化；Windows 显示缩放改变或窗口跨越不同缩放的显示器时，不由系统把网页当位图二次拉伸。WebView2 SDK 程序集不内置在 exe 里，而是随版本载荷放在 `app/launcher/webview2/`：launcher 自更新只替换 exe，而旧版更新器、新版更新器和覆盖升级都整体搬运 `app/`，所以每个版本都带着与自己 launcher 匹配的 SDK；使用前复制到 `data/_launcher/webview2/` 再加载，避免锁住 `versions/` 里的文件。窗口就绪后 launcher 用 `FreeConsole` 与控制台脱离（隐藏窗口在 Windows Terminal 下做不到），之后的输出写入 `logs/launcher.log`，`python.exe` 以无窗口方式启动，失败改用对话框提示。`data/access_token.txt` 存在时（只在首次密码未被修改前存在，服务端启动时会删除与当前密码不一致的旧文件），在页面脚本运行前把它写入前端保存登录凭据的 `localStorage` 键 `trpg_access_token`，仅限已验证后端的本机 host:port。缺 SDK、缺 WebView2 运行时或初始化失败时保留控制台并退回默认浏览器；`--browser` 强制浏览器。关闭窗口等同于停止服务。

launcher 与后端的关系由一次本机握手决定（`src/launcher/BackendLink.cs` ↔ `src/webui/services/launcher_link.py`、`src/webui/routes/launcher.py`）。端口上的公开元数据（`/api/config` 的 `server_version`）谁都能伪造，同机另一份安装也会有，不能当成归属依据。launcher 在 `data/_launcher/instance.json` 维护一把随机实例密钥（记录的数据目录位置与当前不符——整个文件夹被复制成另一份安装——就重新生成）；后端在匿名端点 `GET /api/system/launcher/identity` 上对 launcher 给的 nonce 做 HMAC，同时认证自己的 `boot_id` 与 `pid`。没有密钥（Docker、源码运行）时握手端点回答不可用。启动时端口上若是通过握手的本安装后端，launcher 以 Attached 方式接管（关窗口不停它）；被无法证明归属的服务占着时按端口冲突报告退出，既不 spawn 必然绑定失败的后端，也不打开对方的页面、不注入本安装的首次访问密码。自己启动的后端（Owned，包括它 execv 出来的接班进程）以健康检查里的 `pid` 与子进程一致为就绪依据；界面只对这两类经过验证的目标打开。更新切换前，Owned 后端照旧结束进程；Attached 后端只能用同一把密钥签名的 `POST /api/system/launcher/stop` 请它优雅退出（`stop_requested` 让清理之后不再 execv），等它退出且端口释放后才启动候选，停不下来就把本次更新记为失败并保持现状，绝不按端口结束任意进程。Windows 上 `os.execv` 会换 PID、原进程以 0 退出：后端在 execv 之前写 `data/_launcher/restart-intent.json`（旧 `pid` + `boot_id`），launcher 只有在「退出码 0 + 意图与该进程匹配」时才在限定时间内等新的 `boot_id` 通过握手、重新取得进程句柄并保持界面；其它退出照常按崩溃取证。新 exe 的提升（launcher 收尾与 `launcher_promotion.py` 的提前提升）都先完整复制到安装目录内的临时文件并校验哈希，再做两次同卷 rename，失败时按原 exe 哈希核对并从备份恢复。

当 `current.json` 同时存在可验证的 `relative_dir` 与 `previous_relative_dir` 时，应用可以写入带 `operation=rollback` 的 restart signal，请求 launcher 将上一版本作为候选执行同一套 health / probation / commit 流程。成功后交换当前与上一版本指针并继续保留两套 payload；应用不直接修改指针，也不删除 `data/`。

应用准备候选版本时，更新包先解压到 `data/_updater/extract-<版本>/<包顶层目录>/`，这个位置比最终的 `versions/<版本>/` 深得多。Windows 默认没开 LongPathsEnabled，便携版又常被解压在多层嵌套目录里，最深的文件超过 260 字符（MAX_PATH）就会解压失败，哪怕最终路径并不超长。因此便携版与源码更新的解压、搬移和清理一律经 `updater._io_path` 走扩展长度路径（`\\?\` 前缀）；越界检查仍比较普通路径。打包时 `build_portable.cleanup_runtime` 去掉 site-packages 里给编码助手看的 `*/.agents` 技能文档（运行时不读、却是包里最深的文件），让仍在用旧更新器的安装也能解压新包。同样为了旧更新器，zip 内顶层目录固定为短名 `DiceFrame`（旧更新器只要求恰好一个顶层目录，按 zip 文件名挑包，文件名仍带版本号），`validate_zip` 要求 zip 内最长路径不超过 `MAX_ARCHIVE_PATH`（120），超了打包直接失败。

---

## 42.3 Managed Docker

Docker application process：

- 不挂 Docker socket；
- 不直接控制 Docker daemon；
- 不覆盖当前 version dir。

它只能写：

```text
restart signal + relative candidate path
```

稳定 `docker_launcher` 才负责：

- health；
- probation；
- commit；
- rollback。

主动回退与更新共用 restart signal 和 launcher 流程，只允许切换 `current.json` 中可验证的上一版本。Docker payload 必须满足 `data_rollback_safe=true`，否则不能把旧应用重新指向同一份数据。

---

# 43. Runtime Logging 与 Diagnostics

统一 owner：

```text
src/runtime_logging.py
```

默认：

- Portable：`<install>/logs`
- Docker：`data/logs`
- retention：30 days

托管 Docker 使用 `TRPG_DOCKER_DATA_HOME` 指向的持久化宿主数据目录保存日志；未设置时沿用传入的数据目录。日志写入、状态、清理、导出及助手诊断共用同一目录解析，不随业务数据版本副本切换。显式 `TRPG_LOG_DIR` 与 `TRPG_INSTALL_ROOT` 仍保留原有优先级。

业务 service 不应各自发明独立 log retention。

---

## 43.1 DF Agent Log Diagnosis

只有 owner 主动要求时：

```text
runtime_diagnostics.py
```

才读取 DiceFrame 自身最近两个 log。

本地预处理：

- credential redaction；
- successful poll filtering；
- duplicate compaction；
- context bound。

上送模型最多约 24,000 chars。

Log 永远被当作 data，不当作 instructions。

---

# 44. Windows Portable Native Crash Forensics

Windows launcher 当前对 bundled `python.exe` 提供 native crash evidence capture。

运行期间临时设置当前用户：

```text
HKCU\
Software\Microsoft\Windows\Windows Error Reporting\
LocalDumps\python.exe
```

使用：

```text
MiniDump
DumpType = 1
Max dumps = 3
```

输出到：

```text
logs/crash-dumps/
```

异常退出还会生成：

```text
logs/last-crash.json
```

记录最小 crash metadata。

---

## 44.1 这个能力不是什么

它不是：

- root cause classifier；
- 自动上传崩溃 dump；
- 自动读取用户聊天；
- 自动发送角色/世界书；
- “exit code = 一定是某个 bug”的诊断器。

它的职责只是：

> **把原生崩溃从“窗口一闪而过”变成可分析证据。**

---

# 45. Failure Model

系统的 failure handling 不是统一“catch Exception 然后继续”。

不同边界使用不同策略：

| Failure | 策略 |
|---|---|
| 未知 persisted future schema | fail closed |
| Unknown ruleset runtime | fail closed |
| Invalid ruleset minimum version | fail closed |
| Adventure digest changed | fail closed |
| Locale mechanics override | fail closed |
| LLM narration failure | rollback current judgment where possible |
| Stale LLM response | discard |
| Image generation failure | degrade / do not rollback mechanics |
| Bot card font missing | degrade to text |
| Memory receipt missing after external success | retry idempotently |
| One listener bind failure | keep other valid listeners + warn |
| Runtime hot reload candidate build failure | keep old runtime |
| Plugin provider failure | capability-specific failure/degrade |
| Native Python crash | launcher records evidence; process dies |

---

# 46. Rollback 模型

DiceFrame 至少有三种“撤回”，不能混称 rollback。

## 46.1 Current Judgment Abort

```text
本轮还没成功提交
```

恢复进入 judgment 前 snapshot。

---

## 46.2 Historical Swipe

```text
过去回合已经存在
```

恢复 snapshot + cut branch + regenerate。

---

## 46.3 Economy Whole-round Rollback

回到 round N：

> 撤回 **N 及之后** 的相关 settlement era。

这不是只看：

```text
proposal.origin_round == N
```

因为：

- proposal 可以 round 3 创建；
- round 5 才付款；
- rollback round 4 时，round 5 的 settlement 仍必须撤销。

---

## 46.4 叙事记忆随回滚还原

回滚、中止与 swipe 还原的不只是玩家 / 战斗 / 世界真相 / 冒险进度 / 经济账本，还有
回合结算写入的叙事侧状态：

- 叙事笔记槽（`summary` / `key_facts` / `confirmed_items` / `game_time` / `scene`）；
- 剧情追踪器（`plot_tracker`：任务 / 关系 / 决策）；
- 谜题状态（`puzzle_manager`）。

它们在判定入口（`capture_round_entity_snapshot`）与权威状态拍同一份 before-image，
提交时随日志条目持久化（`pre_narrative_state`）；回滚在恢复世界真相之后还原，中止在
`restore_round_entity_snapshot` 中还原，swipe 在重新生成之前还原、再把新版本的
`CONFIRMED` / `PUZZLE` 效果落入新分支。私密消息按轮次清理被丢弃分支交付的感知与
经济通知（GM 私语除外）。后台滚动摘要在生成期间若时间线被回退则丢弃不写。

明确不随回滚还原（有意的边界）：

- 角色经验 / 等级（`snapshot_players` 只覆盖运行时可变字段）；
- 普通回合 `MEMORY` 标签写入的长期记忆（只有挂在经济决策上的 delta 走发件箱反转）；
- 已结算的手动投掷记录（服务端事实，按当前 run 保留）。

早于 `pre_narrative_state` 的旧日志条目没有 before-image：回滚保持现状，不猜测还原，
并通过 `GM_ROLLBACK_NARRATIVE_KEPT` 健康事件告知 GM。

---

# 47. Architecture Guardrails / Tests

当前 repo 不是只靠文档约束架构。

至少有 AST 级 dependency tests。

核心守卫：

```text
core domains !-> webui
core domains !-> dnd2024
rulesets !-> webui
rulesets !-> compat
dnd combat !-> campaign
dnd combat !-> webui
adventures !-> dnd2024
adventures !-> webui
web_transport !-> business
business !-> web_transport
```

测试解析真正的 import AST，包括：

- 普通 import；
- 函数内 delayed import；
- relative import。

因此单纯改注释不会误报，而真实依赖变化会被捕获。

---

# 48. 数据 Ownership Matrix

| 数据 / 状态 | 权威 Owner | 持久化 | 可读 Projection | Mutation Path |
|---|---|---|---|---|
| Game lifecycle | GameInstance | save | game detail | lifecycle / turns |
| WorldState | GameInstance / world_state engine | save | visible world projection / LLM context | `apply_world_ops` / world events |
| Player control | GameInstance player record / player_control | save | roster / game detail | game controls / claim seat |
| Players | GameInstance | save | generic context / UI | character services |
| Canonical D&D character | D&D runtime | save under player/companion | legacy projection | character lifecycle |
| Ruleset state | Ruleset runtime | save | gameplay / LLM view | intents + reducers |
| Combat event result | Ruleset reducer | event ledger / state | combat UI | authoritative intent |
| Legacy combat | GameInstance + CombatResolver | save | generic UI | round/combat resolver |
| Economy balances | Economy + character state | save | UI / trusted context | proposal settlement |
| Economy proposals | Economy | save | proposal card | planner / GM / payer |
| Memory | MemoryStore | SQLite | context retrieval | outbox delivery |
| Lorebook | LorebookStore | SQLite | localized read view | content/world management |
| Adventure graph | Adventure Bundle | files | runtime read | package management |
| World template | Content V2 | files/DB | localized read | content management |
| Ruleset bundle | Ruleset Bundle | files | runtime catalog | package release |
| Scene image asset | Image backend | asset files | reference | image service |
| scene_image ref | GameInstance | save | timeline/UI | generated image service |
| Plugin state/process | PluginHost | plugin data/config | admin UI | host lifecycle |
| Runtime config | ConfigStore | config/secrets | settings | config controller |
| HTTP listener | web_transport/web_server | runtime only | system status | restart |
| Native crash dump | Windows/WER | logs | diagnostics | OS/launcher |

---

# 49. Extension Matrix：新增功能应该改哪里

## 49.1 新增规则集

如果是完整专业规则：

```text
src/rulesets/<new_runtime>/
    +
RulesetRuntime implementation
    +
canonical runtime id/version
    +
capabilities
    +
bundle/content
```

不应：

```text
在 generic d20 里加 if new_rule
```

---

## 49.2 新增通用战斗 primitive

只有多个规则都合理共享时才进入：

```text
src/engine/combat_*
```

具体：

- spell；
- cultivation technique；
- feat；

identity 仍留在 concrete ruleset catalog。

---

## 49.3 新增 persisted GameInstance 字段

检查顺序：

```text
GameInstance field
    ↓
GamePersistedState contract
    ↓
GameStateCodec.encode/decode
    ↓
migration/default
    ↓
projection only if UI/LLM needs it
    ↓
rollback/restart/reset semantics
    ↓
tests
```

不能只加 dataclass field。

---

## 49.4 新增 Web 功能

```text
route
  ↓
WebAPI delegate
  ↓
service
  ↓
core/ruleset
```

如果只是 transport 参数：

```text
web_transport
```

不要进入 engine。

---

## 49.5 新增 plugin capability

优先：

```text
plugin implementation
+
SDK contract
+
capability descriptor
+
tests
```

只有真正新增 plugin type 才扩：

```text
support descriptor / initializer / permissions / cleanup
```

---

## 49.6 新增模型 provider

配置层继续通过：

```text
ai_providers
*_provider_ref
```

不要重新引入：

```text
chat_base_url
chat_key
image_base_url
...
```

散落的 capability-specific credential truth。

---

# 50. 当前仍存在的架构债务 / 非终局边界

这一节只记录当前源码明确可见的“尚未终局”，不是批评。

## 50.1 `RulesetRuntime` 主协议仍然偏宽

它同时承担：

- character；
- intent；
- event；
- projection；
- migration。

已经有 optional protocols 在逐步拆分，但主协议还没有完全 capability 化。

---

## 50.2 Generic character projection 仍保留传统字段

为兼容：

- 旧世界；
- 旧 save；
- prompt；
- generic UI；

通用 state 仍有：

```text
hp
max_hp
class
race
level
attributes
equipment
skills
inventory
```

所以当前不能宣称 generic state 已经“完全 ruleset-agnostic”。

---

## 50.3 Legacy 与 professional runtime 双路径仍并存

当前默认 registry 同时有：

```text
core:legacy
core:dnd2024
coc7:advanced
```

这是一种有意的 compatibility architecture。

不能因为 D&D runtime 已经存在，就把 legacy fallback 全部删掉。

---

## 50.4 WebAPI 仍然是较大的 facade

许多业务已经拆到 services，但 `WebAPI.__init__` 仍承担大量 dependency wiring。

当前设计方向是：

- 保持 facade compatibility；
- 继续让实际 domain logic 下沉到 services/core；
- 不因“文件大”就盲目拆出新的 cross-service coupling。

`WebAPI` 保留内容源刷新入口及其调用顺序；`src/webui/content_sources.py` 从已加载的插件
重建冒险来源和 D&D 模块目录，并将绑定冒险所属的模块排在其他目录之前。

创作工坊试玩从通过包校验的项目修订生成私有快照，保存在 `data/creator_playtests/`。多冒险工程先返回候选项，确认选择时校验同一个修订。试玩存档用 `playtest` 来源和快照 ID 精确解析，快照不会进入冒险目录或插件注册。包级运行时贡献必须在独立测试安装中验证，工坊试玩只应用冒险自带的内容。
`src/webui/rule_loading.py` 负责世界、规则与运行时查找以及 Agent 的规则域判定。
冒险物品奖励由 `services/adventure_rewards.py` 转交既有提案权威，不直接修改物品栏。

---

## 50.5 GameInstance 仍是大 Aggregate

这是有意设计。

玩家、round、economy、combat 等有大量：

- atomicity；
- rollback；
- run identity；
- concurrent write；

约束。

因此不能只因为 dataclass 大，就把它拆成多个独立 Aggregate，然后失去单局 transaction boundary。

可继续拆的是：

- codec；
- projector；
- helper；
- resolver；
- domain service。

而不是随意拆 authority。

---


## 50.6 WorldState v1 不是完整世界模拟器

当前已经有：

```text
facts
visibility
logical clock
scheduled events
simple action legality
```

但没有：

```text
generic Entity Registry
Relation Graph
Long-running Process Engine
map topology / pathfinding
```

因此后续扩展应在现有 WorldState authority 上渐进增强，而不是另起一套“更高级世界状态”。

---

## 50.7 AI-hosted PC 已有 authority，但 AI 玩家能力仍应保持受限

当前 AI 托管已经进入：

```text
control contract
exploration action fill
authoritative D&D combat automation
Web / Bot control UX
```

但这不意味着应该让 AI controller 获得：

```text
GM private context
跨角色私密信息
直接 mechanics mutation
新的角色副本
```

后续增强 AI 行为时要继续沿用：

```text
same PC
same action authority
same combat authority
different controller
```

这一原则。


# 51. 关键端到端架构图

```mermaid
flowchart TB
    subgraph Client
      FE[Vue Frontend]
      CH[Channel Adapter]
    end

    subgraph Transport
      HTTP[aiohttp Routes]
      SSE[SSE]
      TLS[web_transport]
    end

    subgraph Application
      API[WebAPI]
      SVC[WebUI Services]
      GH[GameHandler]
    end

    subgraph Domain
      GI[GameInstance]
      RS[Ruleset Runtime Registry]
      LEG[core:legacy]
      DND[core:dnd2024]
      COC7[coc7:advanced]
      ECO[Economy]
      CHECK[Checks / Dice]
      COMBAT[Combat Primitives]
    end

    subgraph AI
      PC[PromptComposer]
      CTX[Context Builder]
      LLM[LLM Client]
    end

    subgraph Storage
      SAVES[(Save Packages)]
      LORE[(Lorebook SQLite)]
      MEM[(Memory SQLite)]
      ASSET[(Media / Plugin Assets)]
    end

    subgraph Extensions
      PH[PluginHost]
      PLUG[Plugin Processes]
    end

    FE --> HTTP
    CH --> HTTP
    TLS --> HTTP
    HTTP --> API
    HTTP --> SSE

    API --> SVC
    SVC --> GH
    SVC --> GI
    SVC --> RS

    GH --> GI
    GH --> PC
    GH --> CHECK
    GH --> ECO

    RS --> LEG
    RS --> DND
    RS --> COC7

    DND --> COMBAT

    PC --> CTX
    CTX --> LLM

    GI --> SAVES
    ECO --> SAVES
    CTX --> LORE
    CTX --> MEM

    API --> ASSET

    PH <--> PLUG
    PLUG --> HTTP
```

---

# 52. 一条 D&D 玩家攻击的实际权威链路

为了把上述抽象架构落地，可以用“玩家在 D&D 对局中攻击敌人”举例。

```text
1. 玩家 Web/Channel 提交自然语言行动
       ↓
2. turns service 识别 game / actor / run
       ↓
3. action 写入 GameInstance
       ↓
4. multiplayer barrier 满足
       ↓
5. round 进入 ACTIVE_JUDGMENT
       ↓
6. Check Planner 理解该声明是否属于结构化攻击/检定
       ↓
7. D&D runtime / combat intent boundary 识别 authoritative mechanics
       ↓
8. 服务端校验 actor ownership、目标、当前战斗、turn 等
       ↓
9. 服务端 RNG / formula AST 计算
       ↓
10. EventBatch
       ↓
11. D&D combat reducer 修改 canonical combat state
       ↓
12. 该权威结果进入 LLM read-only context
       ↓
13. LLM 根据“已经发生的结果”写叙事
       ↓
14. reasoning/tag parse / stale fence
       ↓
15. apply 允许的 narrative side effects
       ↓
16. save
       ↓
17. SSE/Bot 输出
```

最重要的顺序是：

```text
mechanics result
    BEFORE
narrative description of that mechanics result
```

而不是让 LLM 叙事反过来定义机械结果。

---

# 53. 一条购买物品的实际权威链路

```text
1. 玩家：“我买这把剑”
2. Planner识别 purchase intent
3. 能解析价格：
       → purchase proposal
   不能解析价格：
       → unpriced intent
4. 模型同时输出“你拿到了剑”
5. filter_unconfirmed_purchase_grants()
       pending paid proposal? block
       unpriced intent? block
       explicit legal FREE_GRANT? allow only matching genuinely free grant
6. payer decision
7. balance validation
8. transaction
9. deferred item effect commit
10. authoritative save
11. memory outbox delivery
12. next narration may proceed
```

这说明 economy 和 inventory 的架构已经是联动 transaction boundary，而不是两个彼此独立的 tag parser。

## 53.1 购买意图的语言资源边界

购买相关自然语言识别不是经济 authority。`src/engine/intent/locales/<locale>/intents.json` 只把语言表达映射到稳定 intent ID；当前资源契约包括 `purchase_intent`、`purchase_decline`、`purchase_offer`、`free_purchase`、`deferred_payment`、`currency_labels`，以及目标清理、数量和余额语义所需的 `purchase_target_prefix`、`purchase_target_connector`、`purchase_target_suffix`、`purchase_quantity_classifier`、`purchase_generic_target`、`purchase_quantity_word`、`purchase_balance`。同目录的 `messages.json` 承载经济边界提示和补扫提示，业务代码不再维护每种语言的提示词副本。

新增语言的正常路径是：

```text
新增 locale intent 资源（UTF-8）
↓
locale → English → 简体中文回退
↓
intent contract tests
↓
通用 parser
↓
同一套 canonical economy normalization / transaction settlement
```

语言资源不得修改 canonical 币种、金额换算、预算、权限、提案状态或物品发放规则；翻译后的名称也不得成为持久化 identity。缺失或不完整的语言资源只能降低识别召回，不能让服务端猜价格或发放免费物品。新增语言不应修改经济引擎；若新语义无法由资源表达，应先增加稳定 intent ID 或资源字段并更新资源契约测试。

报价意图还必须携带可追溯的 `evidence`（玩家行动或 GM 叙事中的原文短片段）。服务端只接受能够在存档可信文本中找到的证据；证据缺失或不匹配时，报价降级为无价意图。自然语言理解可以由模型完成，关键词资源只属于兼容回退，不是创建订单的权威来源。

### 53.2 奖励提案的结构化边界

剧情奖励使用结构化 `REWARD:player_id:amount:reason` 标签进入统一提案
队列；`amount` 已经是规则声明的 canonical 币种单位，标签原文会作为
`evidence` 保存。`GOLD` 只是旧提示词的兼容别名，不能直接改余额。奖励先
经过收款人、金额、证据和幂等校验，再由 GM 或已配置的小额现金策略进入
同一条 ledger transaction；没有证据的模型奖励不能走自动小额结算，物品
奖励还必须等提交回执后才发放。奖励正文中的自然语言不会被当作独立扣款或
入账 authority。

---

# 54. 一条历史 Swipe 的实际边界

```mermaid
sequenceDiagram
    participant GM
    participant AUTH as Authority Gate
    participant PROC as Process Lock
    participant GI as GameInstance
    participant ECO as Economy
    participant MEM as Memory
    participant LLM
    participant SAVE

    GM->>AUTH: request swipe
    AUTH->>PROC: acquire
    PROC->>GI: restore target snapshot
    GI->>ECO: reverse round-era settlements
    ECO->>MEM: queue reversal(s)
    GI->>GI: cut discarded log branch
    GI->>LLM: regenerate branch
    LLM-->>GI: new narrative/state candidates
    GI->>SAVE: persist new authoritative branch
    SAVE-->>GI: success
    MEM->>MEM: drain pending reversals
    PROC-->>AUTH: release
```

普通 live action 在 rewrite 期间必须在写入前拒绝。

否则可能发生：

```text
swipe restores old state
player writes new action into old branch
swipe commits new branch
```

导致 branch contamination。

---

# 55. 维护规则：判断“这段代码应该放哪”

遇到新需求时，可用以下决策：

### 它是否是 HTTP/TLS/证书问题？

是 → `web_transport / webui`

### 它是否是 Web 用例编排，但不是核心规则？

是 → `webui/services`

### 它是否是单局 state invariant / generic mechanics？

是 → `engine`

### 它是否只属于 D&D？

是 → `rulesets/dnd2024`

### 它是否属于所有专业 ruleset 都能共享的 primitive？

是 → generic `engine` 或 `rulesets/contracts`

### 它是否只是旧格式适配？

是 → `compat / migrations`

### 它是否只是展示或 locale？

是 → Content locale / frontend

### 它是否是外部插件能力？

是 → `plugin_host` descriptor/capability 或 plugin package

### 它是否只是叙事生成辅助？

是 → commands / llm，但不能因此获得 persisted mechanics authority

---

# 56. 结论：当前 DiceFrame 的架构中心

当前 DiceFrame 的架构中心不是 LLM。

真正的中心是：

```text
GameInstance Aggregate
        +
Versioned Ruleset Runtime
        +
Server-side Authority
        +
Explicit Persistence / Migration
        +
Transactional Side-effect Boundaries
```

LLM 是围绕这套 authority model 工作的“语义与叙事引擎”。

可以把当前系统浓缩成一句话：

> **DiceFrame 是一个以 GameInstance 为单局事务边界、以 Ruleset Runtime 为规则权威、以 LLM 为受约束叙事/规划器、并通过版本化内容、持久化迁移、outbox 与 capability boundary 支撑多人 TRPG 的自托管运行时。**

---

# 57. 源码核验索引

本文重点对应当前源码：

```text
启动 / Web
web_server.py
src/webui/runtime_config.py
src/webui/composition.py
src/webui/application.py
src/webui/bootstrap.py
src/webui/access_control.py
src/webui/api.py
src/webui/routes/*
src/webui/services/*

核心编排
src/common_factory.py
src/commands/game_handler.py
src/commands/round_processor.py
src/commands/check_planner.py
src/commands/prompt_composer.py
src/commands/round_llm.py
src/commands/state_update_applier.py

Aggregate / Persistence
src/engine/game_instance.py
src/engine/game_state_codec.py
src/engine/game_state_contracts.py
src/migrations/instance.py

WorldState
src/engine/world_state.py
src/engine/world_legality.py
src/engine/world_events.py
src/llm/world_prompt.py

Player Control / AI-hosted PC
src/engine/player_control.py
src/commands/ai_player.py
src/webui/services/game_controls.py
src/webui/services/turns.py
src/rulesets/automation.py

Economy / Memory
src/engine/economy.py
src/engine/memory_outbox.py
src/memory/*

LLM
src/llm/client.py
src/llm/context_builder.py
src/llm/parser.py
src/llm/protocol.py
src/llm/tools.py

规则 Runtime
src/rulesets/contracts.py
src/rulesets/registry.py
src/rulesets/builtin.py
src/rulesets/legacy_adapter.py
src/rulesets/dnd2024/*
src/rulesets/dnd2024/features/*

内容
src/rules/*
src/content/*
src/lorebook/store.py
src/lorebook/matcher.py
src/lorebook/retrieval.py
src/migrations/lorebook.py
src/adventures/*

插件
src/plugin_host/*
src/plugin_sdk/*

Transport / Deployment
src/web_transport/*
src/docker_launcher/*
src/launcher/*
src/runtime_logging.py
src/runtime_diagnostics.py

前端
frontend-v2/src/api/*
frontend-v2/src/features/*
frontend-v2/src/composables/*
frontend-v2/src/i18n/*
frontend-v2/src/router/*

架构守卫
tests/architecture/test_dependencies.py
```

---


# 57A. 给开发者维护这份文档的规则

这份开发者版不要求“每个 PR 都重写全文”，但以下变化必须同步：

```text
Authority owner 改变
Persisted schema 改变
新增 GameInstance 核心字段
新的 ruleset capability
新的跨存储 outbox
新的 Player Control mode / semantics
WorldState contract 改变
Lore retrieval / prompt authority / embedding cache contract 改变
主要端到端请求链变化
```

而这些通常只需要更新“开发入口”，不需要改 architecture core：

```text
按钮换位置
Modal 改样式
文案调整
普通 CSS
不会改变 authority 的组件拆分
```

开发者入口表里的路径如果发生真实 owner 迁移，也必须同步，否则它会比没有文档更危险。

---

# 58. 文档维护策略

以后更新这份文档时，不建议按“每个 PR 都加一句”维护。

只在以下情况更新：

1. authority owner 改变；
2. 模块 dependency direction 改变；
3. persisted schema / identity 语义改变；
4. 新增或删除 runtime / capability boundary；
5. 新增新的跨存储 transaction/outbox；
6. transport / plugin process / deployment topology 改变；
7. Lore retrieval / context authority / semantic cache 边界发生结构变化；
8. end-to-end request sequence 发生结构变化；
9. 一个“兼容路径”正式变成“正常主路径”，或反之。

纯 UI 文案、普通 bugfix、小型组件移动，不应污染核心架构文档。

对于重大设计变更：

```text
ARCHITECTURE_CN.md = 当前事实
ADR               = 为什么作出该长期决策
PR / Issue         = 实施过程与讨论
```

三者职责不要混在一起。


---

# 附录：这份“开发者版”和原架构文档的关系

这份文件保留了原架构文档的完整主体，没有把 73 KB 的系统事实压缩成一份短导览。

新增内容主要是：

```text
开发者快速入口
当前 main 新增的 WorldState
Player Control / AI-hosted PC
D&D Class Feature Runtime v1
Hybrid Lore Retrieval / Semantic Retrieval / Lore Prompt authority
扫码配对
Confirmed Event / World Memory 当前边界
GameInstance schema 13 / 14 / 15 + Lorebook SQLite schema 9
开发者维护与定位规则
```

也就是说：

```text
原架构正文
+
开发入口索引
+
最新 main 架构事实
=
本开发者版
```

如果未来要拆文件，建议拆成：

```text
ARCHITECTURE_CN.md          当前架构事实（长文）
DEVELOPER_GUIDE_CN.md       功能入口与代码导航
ENGINEERING_RULES.md        工程约束
ADR/*                       长期设计决策原因
```

但在拆分之前，这一份可以直接作为“新人开发者完整入口”使用。

## DF Agent 全局应用代理

多册可见性报告中的 `unconfirmed` 表示可能已提交、待核对，不计入 `not-executed`；`unconfirmed_count` 单独统计它。

全局 `AssistantShell` 在 owner 应用壳中挂载，业务路由共享聊天与任务状态，设置 → 通用可关闭；公开/玩家页面不挂载。单一 `AssistantPanel` 放在入口旁弹出的非模态悬浮窗中，由 `useAssistantWindow` 负责标题栏拖动、边/角缩放、视口夹紧与浏览器本地几何持久化，窗口足够宽时切换为聊天/任务工作区分栏，并可最大化为居中大窗口；手机为全屏面板，切换不会重建面板或清空本地输入与草稿编辑。原 `/api/assistant/chat` 保留只读契约，新 `/api/assistant/agent/*` 为 owner-only 的执行、审查、确认与恢复接口。

Agent 每次模型输出使用独立 `assistant_agent_max_tokens`（默认 8192；思考模式模型的 reasoning 与正文共用这一上限，过小会使工具往返因截断而重发整包输入），整次任务使用 `assistant_agent_task_max_tokens`（默认 256000，范围 16000..2000000），均经 ConfigStore / 配置更新边界持久化与热更新。通过 `AgentContentTools` 生成内容草稿时，使用独立的 `text_gen_max_tokens`（默认 16384），不与 Agent 单次回复上限或整项任务预算合并。默认请求/工具调用上限 24，较大显式授权可放宽至 64；写入授权余量独立约束，不改变各业务生成工具预算。每轮请求前的上下文淘汰按代价分级：可重读的工具观察先降为保留 path/revision/offset/file_hash 的定位器，其次白名单键压缩，最后才丢整条消息；整条被丢时折叠成一段模型写的 brief 随 payload 继续传递，折叠请求同样计入任务用量并受节流与剩余预算约束，失败只降级。触顶保留任务结果，以 `budget_reason` 区分 token 与步骤，由用户手动继续。当前会话待批准计划以悬浮入口和折叠条数字角标提示，打开可定位审批卡。系统语言在右上角和设置 → 通用共享同一设备偏好，不改已有游戏的语言。内容库以 canonical Book 标题和 world bindings 分别展示资料册名称及所属世界；同名主册仅加展示标识，不改存储名称或 identity。

配置 `generation_defaults_version` 升至 7 时，对 `text_gen_max_tokens` 执行一次性迁移：所有低于 16384 的旧值（包括用户自定义的低值）提升到 16384，已达到或超过 16384 的值保留。迁移完成后，用户仍可手动降低该值；后续加载不会再次重置。其它生成预算字段不受这次迁移影响。显式 `TRPG_TEXT_GEN_MAX_TOKENS` 环境覆盖继续优先，沿用现有配置保存语义，不属于这次自动提额范围。

悬浮入口是液态玻璃 d20 骰灵（`AssistantAvatar`），思考、聆听、播报、待确认与跑团互动都只是表现层表情。对局界面只通过 `reportAssistantReaction` 报告实时事件（检定揭示、战斗回放队列，以及 `usePlayReactions` 以每局首个快照为基线比较实时状态，加载对局不会重放历史）；`features/assistant/reactions.ts` 负责每种反应的类别、表情、优先级与文案，浏览器偏好可按类别关闭或朗读反应。反应不回流规则，也不进入 Agent 对话。会话记录由 `useAssistantConversations` 按浏览器保存，每段会话记住自己的 Agent session id，重新打开时恢复草稿与待确认操作。Agent 在回答过程中的 `navigate` 结果会直接跳转（浏览器偏好可关闭），并以带“返回上一页”的操作标签留在该条回复下；确认操作返回的跳转仍是显式按钮。语音走 owner-only 的 `/api/assistant/speech` 与 `/api/assistant/transcription`，复用设置中的 TTS/ASR 服务商、不需要对局上下文并计入 AI 请求；未配置服务商时使用浏览器语音。

悬浮入口的 PointerEvent 拖动与浏览器位置持久化由 `useAssistantLauncherPosition` 负责，视口变化夹紧可见位置，拖动与点击/键盘打开分离；通用设置可将已挂载入口恢复到默认位置。`useAssistantWorkspace` 负责可折叠任务区与浏览器显示偏好，手机默认收起但保留状态提示，单列任务区最多占消息区域 45%；隐藏保留已挂载草稿和待确认计划。`SectionWorkspaceShell` 根据应用顶栏在视口内的底边动态停靠二级导航：顶栏滚出时上移至屏幕顶部，返回时恢复上下叠放；设置和日志内的吸顶菜单共享该偏移。模型返回多个已注册非审批查询/草稿工具时由框架顺序执行；含写审批、最终回答或未知工具的批次整批拒绝并纠正，仍保持单项服务器审批。格式重试耗尽返回 `MODEL_RESPONSE_INVALID`，保留既有草稿和会话。

`assistant_agent_framework.py` 直接使用 Pydantic AI 的执行器、纠错重试、请求与工具预算及延迟审批，复用既有模型传输，并在 `trpg.llm_usage` 的 `agent_request_history` 日志中按域记录 `schema_chars_by_domain` / `tool_counts_by_domain` 等纯元数据。`application_actions.py` 的 `ApplicationAction/ActionRegistry` 是显式注册的应用动作目录，包含版本、参数、领域、影响、guard 与权限回调，并使用 owning module 提供的 `PreparedAction`/`ActionAssessment` 准备语义 payload、解析真实目标和评估实际可见性；不是从 tool name、路由或 Python 成员推导权限。Agent 按页加载相关能力，并通过 `search_capabilities/describe_capability` 发现其它动作。插件源在目录读取、规划及确认边界刷新，动作契约变化使旧计划失效。

`assistant_agent.py` 持有会话、授权、计划和回执（纯会话记忆窗口、作用域冲突判定、Creator 状态卡与有界观察压缩独立在叶模块 `assistant_agent_memory.py`；共享契约与日志诊断判定在 `assistant_agent_contracts.py`；路由消息校验独立在 `routes/_assistant_validation.py`，确保助手路由与服务零循环依赖）。owner 在 Agent 权限面板选择建议、自动处理日常或接管本次任务；服务器保存资源/领域范围、期限和步骤余量。日常仅自动执行明确标记的 guarded 普通修改，任务模式可执行范围内的普通修改及信息披露；资料册可见性由 prepared assessment 决定，低风险 GM 收窄可在 canonical target task 范围内自动执行，扩展 audience 则由封存多册计划具体确认。系统配置、游戏策略、通用规则指令、专业休息及原生插件操作仍需具体确认。展示偏好与成长决策权等策略分开注册，专业休息不得代填时间确认。聊天、文档和浏览器偏好不能自行扩权。运行时 compact capability catalog 最多返回 160 条并带 `has_more`、`domains`；`search_capabilities` 按当前页起点加返回数继续分页，完整 schema 通过 `describe_capability` 延迟加载，`library` 页面自动加载资料册、世界和冒险 domain，动作 instructions 自动进入工具描述。连续修改与人工确认复用同一 durable plan/receipt 边界，取消清理未派发计划，在开始通知和异步权限校验后再次检查；已派发写入完成记录，结果不确定时禁止重放。逐次累计服务商报告的 token 并在返回后检查预算，不能保证硬费用上限，领域生成工具保留独立预算。

`assistant_authoring.py`、`assistant_gameplay_tools.py`、`assistant_world_tools.py`、`assistant_settings_tools.py` 和独立内容库/插件适配器接入所属服务。资料册可见性按实际 audience policy 处理：visibility-only 写入只提交实际行的 `visible_to` patch；普通 `write_lorebook_entries` 的 prepared payload 含待写正文并执行正常内容写入，拆分不能绕过审批。`set_lorebooks_visibility(book_ids, audience, ...)` 先从 live catalog 解析显式 1..128 个 canonical book IDs，每册最多 1000 条目；scope 绑定 owner 解析的每册 book target，`game_key` 只验证 live 角色，不构成 book 授权。低风险 GM 收窄可由覆盖目标的 task 执行，扩展到 public 或新增角色 audience 时由一个封存多册计划统一审批。计划签名绑定不可变 payload、assessment、版本和 contract digest，4 MiB 上限只作用于 `prepared.payload`；逐册报告 success/failure/unconfirmed/not-executed 并提供 `unconfirmed_count`，使用隐藏 `visibility_plan_book` 记录幂等协调 parent receipt，真正可撤销的子记录仍是 `kind=write_entries` 加 `visibility_only` marker。册间可取消但没有跨册事务。`POST /api/assistant/agent/resume` 是 owner 对原封存剩余目标的显式确认，复核 plan/contract/TTL 和每个未完成目标；原 automatic 执行还逐册重新检查 live task grant，不依赖已撤销 grant，并跳过已提交回执；重复确认返回存储响应且不重试部分写入，未知突变仍为 `recovery_required`。prepared visibility payload 不含授权正文，private-marker 只做 validation warning；恢复仅对 visibility-only 记录忽略派生 revision/time 字段。前端无目标 ID 时仍要求明确选择“全部”。世界事实走 World Runtime operations；休整、恢复、剧情、冒险及规则行动保留各自版本、身份与服务器骰权威。后续功能注册动作后可被发现，未注册功能仍需适配；完整契约见 [ADR-0011](adr/0011-application-actions-and-agent-delegation.md)。

规则集自有的工具（D&D 2024 的 `set_cover` 掩护裁定、`set_condition` 状态裁定、`set_door` 开关门裁定、`set_surface` 表面声明与 `set_death_time` 死亡时间判定；脱战及裁定的 `set_scene_fact`、`clear_scene_fact`、`resolve_spell_adjudication` 与 `override_spell_cast`；跨场景世界效果的 `set_world_effect` 与 `clear_world_effect`）由 `assistant_ruleset_tools.py` 接入，同属一个 `ruleset-<runtime>` domain。它们的可见性取决于会话当前所看的对局：`_visible_ruleset_domains()` 要求 owner 是该对局的 GM 或玩家，并解析出该对局的 runtime，否则只剩全局能力；没有 game_key、未知对局或解析失败一律返回空集，而不是全部可见。初始目录、`search_capabilities`、`describe_capability`、HTTP capabilities 以及初始 payload 的域列表都按同一作用域过滤（过滤早于统计与分页），调用层再校一次，不可见与不存在返回同一个错误。规则域与其它域一样必须显式授予，“空列表 = 不限域”的既有含义不变。规则层适配器只把参数翻成结构化意图，经 `submit_ruleset_intent` 走与桌面相同的权威路径，GM 身份与机制仍由规则集校验。运行时登记、以及每个 runtime 提供哪些工具，目前在 composition root 显式列出（`_agent_ruleset_runtime_ids()` / `_ruleset_tool_builders()`），动作名全局唯一。见 [ADR-0011](adr/0011-application-actions-and-agent-delegation.md)。

创作工坊 Agent 用 `creator_project_inspect` 获取无正文的分页文件目录；旧 `creator_project_read` 是首屏目录别名，不再提供全量源文件。`creator_project_read_file` 按 owner、工程、revision、路径及 Unicode 字符偏移读取精确片段；分页绑定 revision，变更后重新定位，不从缓存读取旧正文。历史压缩保留完整片段或明确省略正文的可重取引用；连续三次重复读取无新目录页、文件片段或版本时暂停。Agent 不应把截断内容当成完整替换文件，本轮仅部分读取的现有文件不能据此提交整文件替换。人工编辑 API、写入审批、`expected_revision` 与回执契约不变。

首次未批准计划有效 15 分钟；已派发并暂停的计划可由 owner 核对原封存剩余目标后确认续跑，每次取得新的 15 分钟执行窗口。原审批期限和计划摘要不改写，已成功目标依可信回执跳过，不续期或扩大 Task grant；沿用最近持久化活动起 24 小时的会话保留限制。检查点必须对照原计划的全部目标，只有全部成功才能报告 `completed`。

HTTP 与 Agent 的专业休息共同调用 `ruleset_rest.submit_live`：单人沿用单角色路径；多人先发起队伍休息提案并全员投票（同意并参加 / 同意但不参加 / 不同意，必须全队表态且无不同意才进入审批），批准后为每位同意参加的角色建立各自的休息计划（各自时长与 `ends_tick`，可暂停并保留剩余分钟，之后继续），时钟到达各计划到期时刻时由时间推进统一结算；GM 裁决、计划建立与时钟推进仍是同一次原子写。

`assistant_agent_knowledge.py` 注册只读 `search_documentation`，只在 Agent 请求使用说明时检索。`assistant_knowledge.py` 的当前版本模式使用现有本地文档或版本匹配的预建索引，只接受本仓库版本文档来源；不查询移动远程指南，不自动注入每条聊天。能力、canonical ID 与可执行操作仍由真实工具目录和服务观察决定。

`assistant_content.py` 生成无副作用草稿，复用 ContentTextReview 的 review/commit 和 ContentDraft/CommitPlan。游戏创建沿用事务、规则和 canonical book bindings；行动采用当前服务端 actor 与服务器骰。执行记录保存在数据目录 `assistant_agent`，断线恢复与重复确认使用原结果；进程中断且结果未知的修改禁止盲目重放。以上行为描述即公开权威边界。


## 存储分叉读取与功能整合边界

GameInstance schema 44 保留 main 的 1→43 迁移链，新增 AI 席位与检定授权槽的缺失默认值，并使不能执行这些策略或 Push 确认流程的旧读取器拒绝新存档。已有槽（包括无法解释的未来槽）不会被默认值覆盖。

未发布的本地 36～38 与 main 的相同编号含义不同。`src/migrations/local_instance_branch.py` 只识别旧 room_access v1 与已知 AI/检定槽结构的组合，再执行 main 的内容绑定与凭据迁移；未知或混杂结构拒绝转换。历史检定和待确认 Push 原样保留，不重新掷骰。

Lorebook SQLite 12 在 main 的外部身份和来源跟踪结构之后增加私有恢复记录。`src/migrations/lorebook_branches.py` 显式识别本地 v10 的恢复日志结构，在正常 SQLite 事务内补齐 main v10 身份列，再运行 v11/v12。原书、条目、绑定和恢复记录保持不变；失败回滚整个迁移。

本地世界 identity 自动升级是新建 `common_factory` 冷启动最前的 repair；`reuse`
路径不执行。它接受旧资料册 SQLite v4 与 canonical v5～v12 的 world/book/binding
结构，并只为本地 writer 已知 schema 的存档重写 `templates`、全部
`saves/state*.json` 和已知 JSON payload 中的 world/book 引用。新 ID 由旧 identity
稳定哈希得到 ASCII canonical 形式，同名世界仍保持区分；展示标题、entry ID、
`game_key`、`memory_namespace` 与聊天/日志文本保持不变。SQLite receipt 与持久 journal
支持进程中断后的 roll-forward；用户改动、目标冲突、非法或未来 schema 会 fail closed，
不会覆盖原数据。新的 AI 世界生成同样保留 ASCII ID，为 `world:` 主资料册前缀预留长度，
并给生成条目加世界前缀。

AI 席位和检定授权的离席/重开清理由所属模块注册生命周期 hooks。冒险节点与选择命令由 `adventure_commands.py` 在权威写入、当前 run 与模块预检之后执行；保存失败的补偿调用模块 owner。游玩资料册调整同样通过 content_binding owner 回滚，预览读取回合时不物化缺失槽。故事分镜输入由 imagegen 的游戏投影模块捕获，核心回合编排不增加对叙事状态模块的耦合。


## 角色对话与共享剧情片段

`modules.storytelling`（schema 1）拥有对局的 `prose` / `dialogue` 生成偏好和公开人物头像覆盖。创建页与 GM 工作台使用同一设置；切换只影响后续生成。旧存档缺失槽位时保持普通叙事，未知未来槽位拒绝写入。它与 Adventure `play_mode` 和 ruleset mechanics 独立。

可选的 `speaker_aliases` 由同一模块拥有：GM 明确确认后，可以将重复的临时人物关联到当前公开人物，合并公开投影与头像；不改写原始台词、NPC 或玩家记录，不按同名自动去重。服务层负责当前人物校验、写入锁与保存失败回滚；临时身份关联在新 run 中清除。

同一响应内首次开口并登记的 NPC 只保留一个身份：对话解码早于状态标签落地，所以 `story_output.py` 把本响应标签登记的 NPC 交给 `parse_story`。`new:` 新人物恰好是唯一一个使用某个此前未知 NPC 名字的新人物时，直接采用该 NPC 的 `s_` 稳定编号，不另生 `g_` 编号，也不写别名。同名新人物不止一个、NPC 此前已存在或名字不一致时各自保持独立，仍由 GM 明确合并；流式气泡在标签到达前可能短暂显示临时编号，最终快照在写入日志前替换。

`src/engine/story.py` 拥有版本 1 的有序 `story.segments`，`src/commands/story_output.py` 负责模型协议适配。GM 对话模式在原有 `---` 状态标签前输出 NDJSON 旁白/台词；服务端验证后生成普通 `gm_response`，继续供 Bot、记忆、上下文和导出使用。每个 swipe 同步保存对应 story，旧正文不猜测拆分。SSE 在普通文本之外提供经过过滤的 `story_update` 快照，重试清除两种临时展示。公开日志逐层白名单投影，内部 NPC identity 不外发；同名人物不按名字合并（同一响应内首次开口并登记的 NPC 除外），隐藏身份不继承真名头像。

`frontend-v2/src/features/play/story/` 展示旁白卡片、角色气泡和可搜索的完整出场人物头像管理。已有头像复用，缺省使用固定缩写/颜色，不自动生图。`s_` 人物引用通过对局 identity namespace 在新 run 中保持，`g_` 临时人物仅属于原 run。聊天与未来舞台式渲染共享此版本化数据；当前未实现立绘舞台、表情和路线机制。参见 [ADR 0006](adr/0006-structured-story-presentation.md) 和[使用说明](zh/character-dialogue.md)。

## 翻译维护与显示回退

`src/localization/registry.json` 负责维护层级和状态：英语、简体中文为核心，日语、德语和俄语为社区目录。暂停后持久化语言 ID 仍用于游戏与内容；界面选择器排除暂停目录，已有界面偏好显示英文。对局叙事语言、canonical identity 和机制不变。

后端文案的统一入口是 `src/localization/messages.py` 的 `t("命名空间.键", 语言)`（python-i18n），文案放在 `src/localization/locales/` 下，目录与源码一一对应：`src/webui/services/x.py` 的文案在 `locales/webui/services/x.<语言>.yml`，命名空间是 `webui.services.x`；占位符写成 `%{name}`，只要求 zh-CN 与 en，回退链为 目标语言 → en → zh-CN。语言有两个来源：返回给请求方的接口提示不传语言，取 `src/webui/request_language.py` 从标准 `Accept-Language` 协商出的语言（前端把它显式设为界面语言；没带头或没有受支持语言时保持中文原文）；写进存档、时间线或发给模型的对局内容显式传对局语言。接口错误码在抛出点声明：`src/webui/errors.py` 的 `error_payload("webui.services.<module>.<key>", **params)` 由目录键派生稳定 code（也接受显式 `code=`），不再从文案反推。出口 `error_code_middleware` 保留已声明的 code，只在 `webui/errors.<语言>.yml` 有同码译文时替换 `error`。`ERROR_CODE_MAP`（中文文案→code）是冻结的迁移遗留，只减不增；新 code 必须 snake_case，现存的 80 个 UPPER 写法登记在 `LEGACY_DECLARED_CODES`（不批量改名，避免让 `apiErrors` 的社区译文指纹失效）。未声明 code 的调用点由 `scripts/audit_error_codes.py`（覆盖 `webui/services`、`webui/routes` 与 `webui/api.py`）按文件 ratchet 逐步迁移；`scripts/audit_localization.py` 另行 ratchet 运行期 CJK 字面量，并对 `src/engine/`、`src/rulesets/` 逐文件设限。存量文案按模块逐步迁入，未迁移的保持原文。

`frontend-v3/src/i18n/policy.ts`（及已冻结的 `frontend-v2` 同款实现）按审核过的英文来源指纹筛选社区译文，递归覆盖 API 错误；缺失、新增和过时键通过 Vue I18n 双向回退链（`zh-CN <-> en`，社区语 `-> en -> zh-CN`）渲染可读文案，绝不露出裸键。英文改动不重新生成接受基线，志愿者通过 `locales:review` 逐键登记审核。功能 PR 阶段的 `locales:check`（前端）与 `test_localization_messages.py`（后端）只要求每个词条至少存在于一门核心语言（`zh-CN` 或 `en`）并保证值非空与占位符一致；中英 100% 键齐平由正式发版门禁（`locales:check:strict` 与 `audit_localization.py --strict-parity`）强制拦截，社区缺口仅报告不阻塞发布。共享后端文案/字段 helper 与 typed content overlay 遵守暂停状态；集中目录外的功能内及后端文本不自动检测来源过时。见[翻译维护](zh/translations.md)。

检定成功等级是身份而不是文案：`src/engine/check_verdict.py` 定义 `critical_failure` / `failure` / `success` / `regular_success` / `hard_success` / `extreme_success` / `critical_success` 及其 rank，显示文本在 `locales/engine/check_verdict.<语言>.yml`。`CheckResult.verdict` 只是解析时按对局语言冻结的展示文本，不参与任何判断；机制分支、推骰资格、幸运抵扣、SAN 成功集合、AI 伤害白名单与击杀判定都读 `check_verdict.code_of(check)`（依次取 `verdict_code`、runtime 显式 `success`、已落盘骰值重算、`src/compat/verdict_labels.py` 中的精确旧标签）。未知 code 时这些可选分支不启用，绝不从译文猜测。基于叙事文本的校验同样只消费 code，句子归属用角色名，代词与成败词表按语言放在 `src/engine/intent/locales/<lang>/narration.json`，缺资源则跳过。见 [ADR-0015](adr/0015-backend-localization-contract.md)（本地实现，阶段一，未升存档 schema）。

## 托管 Docker 程序与数据事务

标准库 owner `src/docker_launcher/data_versions.py` 由服务入口在导入应用前调用。runtime API 保持 1，Python/系统运行时兼容时，已部署启动器可以直接接收新包。`versioned-copy-v1` 保留旧程序自己的数据，启动失败自动恢复不需要不可逆的降级迁移。

候选程序复制静止的业务数据到私有 `data/_updater/data-versions/`；SQLite backup 包括已提交 WAL。房主设置、凭据、会话、设备撤销和 TLS 保持共享。游戏、规则和内容服务使用候选目录，不加入版本兼容分支。待定绑定在启动器提交程序指针后原子转正；失败候选不能覆盖已确认绑定。重启恢复校验目录标记与绑定，缺失或歧义记录明确拒绝。

HTTP 业务写入和启动插件/外部 outbox 等待真实健康检查与观察期提交。`update_admission.py` 负责准入，bootstrap 委托激活 owner。旧入口继续使用原数据；再次向前升级复制当前时间线，手动降级选用保留的旧数据。`src/compat/program_rollback_access.py` 委托 room-access owner 清除历史凭据并关闭玩家入口，防止旧 token 重新生效；房主安全数据不回退。清理保留当前与上一配对，只移除验证过的退役副本。

清单仍必须声明 `data_rollback_safe=true`；版本化包声明正整数存档/资料册版本并包含 bootstrap。该协议下共享配置、安全数据必须向后兼容；不兼容共享契约或系统运行时改动仍需单独审核的过渡。完整挂载数据（含副本、待定与已提交绑定）均须备份。见[应用更新](zh/updates.md)。

## 队伍休息动态投影

`src/webui/services/rest_activity.py` 从当前 run 的恢复来源/回执与现有协同休息会话，
只读投影最多 40 条 `rest_activity` 到游戏详情。条目只包含稳定 ID、休息类型、
申请/结算状态与当前队伍角色身份；治疗原因、SAN/Luck 数值、骰值、随机种子、
操作主体和私有奖励不进入此投影。大厅和未绑定 P2P 访客继续使用白名单，
不能取得队伍动态；已绑定玩家复用原游戏详情传输。没有新增休息账本或存档迁移。

前端 owner 为 `features/play/rest-notices/`。`PlayView` 只组合入口与原恢复/休息面板。
个人提醒默认开启，按设备中的游戏/身份保存，可关闭单次提示或静音；不写服务端偏好，
不改变其他玩家或规则结算。服务器稳定条目 ID 用于去重，进入、刷新和切换身份只建立
基线；已有记录不会补弹。提示通过 Teleport 展示，五秒消失、不移动焦点、不改变对话区
几何；队伍栏可主动打开动态。记录是已有权威状态的有限投影，不保证独立的永久历史。
