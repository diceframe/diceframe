# DiceFrame 业务流程全景：从建世界到跑团

> 维护者内部文档（`docs/internal/`），不是对外契约。
> 事实来源仍是 `docs/ARCHITECTURE_CN.md`、ADR 与代码本身；本文是把它们串成一条可读流程的中间层，
> 代码变动后若与本文冲突，以代码 + 架构文档为准。
>
> 生成日期：2026-11-27（仓库 HEAD 约 `47fc66ef`，`CURRENT_INSTANCE_SCHEMA_VERSION = 48`）。

---

## 0. 一句话结论

DiceFrame 一局游戏 = **一个 `GameInstance` 聚合**，由四类**互相独立**的输入驱动：

```text
Ruleset Runtime  → 决定 mechanics（怎么掷骰、怎么算伤害、怎么成长）
Worldbook        → 决定 setting + lore（世界是什么样，有哪些资料）
Adventure Bundle → 决定 story graph（剧情节点、门槛、遭遇、结局）
Play Mode        → 决定推进方式（free / adventure / gal 等玩法包）
```

四者不互相派生，也不存在「世界包把机制、剧情、规则全都打包」这回事。
一局开始时把它们的 identity 快照进 `GameInstance`，之后运行时只认快照，不认「同名的另一个版本」。

---

## 1. 先分清五个对象

| 对象 | 回答什么问题 | 权威 owner | 存在哪 |
|---|---|---|---|
| **World（世界）** | 这是哪个世界？背景、开场、默认规则是什么？ | World core | `templates/worlds/*.json` / `data/templates/worlds/` + `lorebook.db: worlds` |
| **Lorebook（世界书/资料册）** | 遇到某情境要注入哪些文本知识？ | `LorebookStore` | `lorebook.db: lorebooks / lorebook_entries / lorebook_bindings` |
| **Rule（规则模板）** | 掷什么骰、成功率怎么算、成长怎么做？ | `rules/` + `Ruleset Runtime` | `templates/rules/*.json` + `src/rulesets/` |
| **Adventure（模组）** | 剧情走到哪一步、什么条件开放下一节点？ | Adventure Bundle | `templates/adventures/<dir>/` + `GameInstance.adventure_binding` |
| **GameInstance（单局）** | 现在这个世界/这群人/这一轮的真实状态 | `GameInstance` | `data/saves/<game_key>/state.json` |

最容易混的两组概念：

- **世界 ≠ 世界书**。世界是 identity + 背景 + 开场 + 默认规则；世界书是**可检索的知识条目**。
  一个世界自动拥有一个 primary book（`world:<id>`），但世界书还可以被 `global / world / game / character`
  四个 scope 的 binding 叠加进来（见 §6）。
- **世界书 ≠ 当前世界真相**。当前事实（谁在哪、桥通不通、仪式进行到哪）由 `WorldState` 持有；
  世界书只提供「知识」，记忆提供「历史」。三者不能互相顶替（架构文档 §33.1、§32A）。

另外要分清「三种世界来源」：

```text
内置模板世界（built-in）  → 只读，要改必须先 clone 成 user: 世界
内容包 / 插件世界         → 只读，同样需要 clone 或按声明物化
用户自建世界（user:）     → 可编辑，编辑简介不会覆盖完整背景
```

---

## 2. 存储域与权威分层

```text
data/
├─ saves/<game_key>/state.json        # 单局权威快照
│                    state.backup.json # 上一次成功写入
│                    chatlog.jsonl     # 完整历史（逐行追加）
├─ saves/../avatars, scene-images, standing-portraits  # 资源文件（存档只存引用）
├─ lorebook.db                        # 世界书（共享，跨局）
├─ memory.db                          # 长期记忆（按 game_key / namespace 隔离）
├─ config.json / secrets.json         # 配置与凭据（不是 DB）
├─ sessions.json / login_audit.json   # 会话与审计（不是 DB）
├─ plugins/ templates/ migrations/
```

权威方向（架构文档 §2.3 的压缩版）：

```text
浏览器 / Bot / 插件 / LLM   →  只能提交 intent / 行动文本 / 候选计划
规则 runtime + 服务端 reducer →  唯一的 mechanics authority
GameInstance               →  唯一的单局持久状态 authority
Economy / Memory / Lorebook →  各自域 authority，靠 outbox 与 barrier 协作
```

**没有任何一条路径允许 LLM 文本直接改余额、HP、世界事实或权限。**

---

## 3. 阶段 A：建世界（World core）

### 3.1 世界的数据形状

以内置 `templates/worlds/coc_horror.json` 为例（`world_schema_version = 2`）：

```text
world_id             canonical identity（ASCII，不许用翻译后的 display name）
world_name           展示名（locale 可改）
description          简介（画廊卡片）
world_setting        完整背景（喂 prompt）
starter_scene        默认开场白
suggested_difficulty 推荐难度
default_rule         默认规则 id（如 freeform_coc）
starter_lorebook[]   世界自带条目（id/name/type/keywords/content/visible_to…）
locale_schema_version / default_locale
```

`starter_lorebook` 的条目会在**第一次落地这个世界时**写进 `lorebook.db` 的 primary book，成为 canonical 条目。
重复初始化会保留用户已有条目，不会覆盖。

### 3.2 建世界的动作链

```text
POST /api/worlds                      → 创建 user: canonical 世界
PUT  /api/worlds/{world_id}           → 分别更新 world_setting / starter_scene（省略=保留，""=清空）
GET  /api/worlds/{world_id}/definition → owner-only 有界投影（名称/简介/背景/开场/语言/来源）
```

写世界时同时发生的三件事：

1. **world identity** 落地（`world_id` 一旦生成不再随标题变化）；
2. **primary book** 建立：`world:<id>`，并建 `scope_kind=world` 的 binding；
3. **starter lore** 写进该 book，`world_id` 投影到条目上（独立 Book 的条目 `world_id` 为 NULL）。

规则要点：

- display name / locale **不是** identity，换语言不新增/删除/重命名条目；
- 内置/插件世界只能 clone，不能原地改（`POST .../clone` 走已有 clone 边界）；
- 浏览世界目录**不会**自动导入内容包，也不改当前存档的世界；
- 世界删除/改名不会自动改写已存在对局的运行时内容（旧局继续用已加载的内容）。

---

## 4. 阶段 B：准备「跑团三件套」

### 4.1 规则（Rule → Runtime）

规则模板是 JSON，最关键的字段是 `ruleset_level` 与 `runtime`：

| 规则 | ruleset_level | runtime | 说明 |
|---|---|---|---|
| `tavern_free` | narrative | legacy | `dice_system=none`，叙事自由玩法 |
| `freeform_fantasy` / `freeform_wuxia` / `freeform_cyberpunk` | assisted | legacy | d20 自由跑团（`extends: base_d20`） |
| `dnd5e` | assisted | legacy | 传统 d20 生命值战斗 |
| `freeform_coc` | assisted | legacy | d100 调查恐怖（见 §10） |
| `dnd2024_srd` | **authoritative** | `core:dnd2024` | 完整 D&D 2024，服务端权威战斗 |

Registry 的决策规则（`src/rulesets/registry.py`）：

```text
template.runtime 存在 → 用声明的 runtime
template.runtime 缺失 → core:legacy（LegacyRulesetAdapter）
绝不通过 rule 名 / 显示语言 / dice_system 猜 runtime
```

`core:dnd2024` 用一套可选 capability Protocol 扩展能力（`VersionedStateRuntime`、
`AuthoritativeIntentHooks`、`AutomaticIntentRuntime`、`RunLifecycleRuntime`、
`NarrativeDirectorRuntime`……），而不是往 generic engine 里加 `if is_dnd`。

### 4.2 世界书（Lorebook）

**条目是 canonical 数据 + locale 视图**：mechanics 字段（`type/tier/sticky/cooldown/delay/order/probability/group/…`）
属于 canonical 条目，`name/keywords/content` 等文本按 `instance.language` 在每局物化成只读视图。

导入外来数据是一条固定产品链：

```text
External Lore → Adapter → Draft/Preview → 用户确认 → Canonical Store
  → Binding Resolver → Activation（关键词/正则/语义）→ Visibility → Budget → Prompt Projection
```

binding 的 canonical scope 只有四种：`global / world / game / character`。
运行时 resolver 按 `order` 合并多本书；book 的 `enabled=false` 直接不进入候选。

模组/插件自带的书（module book）在开局被显式勾选时才**按需物化**，不会「启用即灌注」全库。

### 4.3 模组（Adventure Bundle）

```text
templates/adventures/<directory_id>/
├─ manifest.json      schema_version=1, adventure_id, version, format, required_runtime, world_policy
├─ adventure.json     剧情图（nodes / transitions / scenes / npcs / encounters）
├─ content/**/*.json
└─ locales/<locale>/**/*.json
```

三个硬边界：

1. **只含数据**。包内出现 `python/javascript/script/code/eval/module/callable` 任何键 → 整包拒绝。
2. **locale 只能改展示**，不能改引用、门槛、遭遇或任何 mechanics。
3. **不可变绑定**。开局把 `adventure_id / version / format / content_digest / world_id` 写进
   `GameInstance.adventure_binding`；重启/重开都重新校验，digest 变了、版本不符、
   `world_policy=fixed` 但世界不匹配 → **fail closed**，绝不静默载入「同名但已经不一样」的冒险。

一旦某个存档引用了某 `adventure_id`，该包进入只读状态；继续创作必须复制成新 identity 或发新版本。

`world_policy`：`fixed`（必须指定世界）/ `portable`（可换世界）/ `agnostic`（无关世界）。

---

## 5. 阶段 C：开局（创建事务）

入口：`src/webui/services/game_lifecycle.py:160 create_game()`。
它是一个**带回滚的创建事务**，任何一步失败都会把世界、资料册 binding、注册表实例一起补偿掉，
不留半成品存档。

### 5.1 请求里到底有什么

```text
world_id / world_ref          世界（world_ref 是 ContentRef，可带 digest）
rule_id                       规则
players[]                     初始角色（含 control 选择）
gm_uid                        房主
solo / group_name / room_password   房间形态（密码三态：缺失=多人随机生成并回显，""=明确开放）
difficulty / language
adventure_id / source_kind / source_id   模组
play_mode                     free | adventure | gal（缺省：有 adventure_id 就是 adventure）
book_bindings[]               显式选书（kind=lorebook）
narrative_perspective / story_mode / gm_style_override
advancement_mode / advancement_authority   仅当 runtime 支持 LiveAdvancement
unclaimed_control_default     空席位默认控制模式
scene_image / map_background
```

### 5.2 预检顺序（错了就不落任何状态）

```text
1. 应用默认值（config.json.game_defaults 校验）
2. world_ref / world_id 合法性（不安全 id 直接拒）
3. book_bindings 校验：必须 kind=lorebook；module 书按需物化；找不到 → BOOK_NOT_FOUND
4. players 非空（没有队伍就没有局）
5. play_mode 合法性 + 玩法包 validate_create（如 gal 有自己的绑定要求）
6. 房主密码合法性（在创建 registry 条目之前拒，避免幽灵局）
7. 专业角色**整批**规范化（D&D 高级建卡）：任一张不合法 → 整次创建拒绝
8. adventure 兼容性（runtime 是否支持该 format/最低版本、world_policy 是否满足）
```

### 5.3 创建事务相位

```text
materialize_world            → 世界落地（custom / clone / 只读来源）
advance(WORLD_MATERIALIZED)
handler.create_game          → 注册 GameInstance、写入 world/rule/语言/货币快照
advance(INSTANCE_REGISTERED)
bind_ruleset_runtime         → 校验 runtime/versioned 绑定 identity
set_difficulty / bind_adventure / bind_content_refs
story_mode / play_mode / progression_mode
initialize_adventure_run     → v2 模组：同一事务内建进度并物化世界种子（失败整体回滚）
scene_image / map_background / session(solo, 密码, 视角) / 偏好 / 升级策略
advance(INSTANCE_CONFIGURED)
copy_lorebook_entries        → 资料册条目 + game-scope binding + content_binding.book_refs
create_players               → 建角色、定 control、建 GM 席位
advance(PLAYERS_CREATED)
_start_created_game          → 生成开场叙事（第一轮 log）
advance(OPENING_STARTED)
configure_session(gm_uid=第一个角色)   → GM 严格绑定第一个角色
transaction.commit(instance) → 权威保存
resume_created_ai_table()    → 纯 AI 桌在**提交之后**才唤醒
```

关键语义：

- **GM 席位 = 成功创建的第一个角色**；它绑定房主会话、从不签发分享凭证，
  所以创建阶段若第一个角色解析为 `unclaimed` → `GM_SEAT_UNCLAIMED` 整次拒绝
  （GM 只允许 `human` / `ai`）。
- 开场叙事发生在 commit **之前**，所以开场失败 = 整局不存在；commit 之后的 AI 自动推进失败
  不会破坏已成功保存的创建结果。
- 货币上下文在开局时**快照**进 `game_config`，之后改世界模板不会重解释旧余额。

---

## 6. 阶段 D：回合循环（核心链路）

### 6.1 状态机

`src/engine/game_state.py`：

```mermaid
stateDiagram-v2
    [*] --> CREATED
    CREATED --> WAITING
    WAITING --> ACTIVE_ACTION
    ACTIVE_ACTION --> ACTIVE_JUDGMENT: 行动齐备 / GM 推进
    ACTIVE_JUDGMENT --> ACTIVE_ACTION: 叙事提交成功
    ACTIVE_JUDGMENT --> ACTIVE_ACTION: 处理失败 → 恢复本轮前置快照
    ACTIVE_ACTION --> PAUSED
    ACTIVE_JUDGMENT --> PAUSED
    PAUSED --> ACTIVE_ACTION
    ACTIVE_ACTION --> ENDED
    ACTIVE_JUDGMENT --> ENDED
```

`PUZZLE` 仍保留在枚举里以兼容旧存档，但**当前没有运行时入口**。

两级别「轮」的身份：

```text
run_id   一局「这次重开的生命周期」，reset/restart 会轮换
round    当前回合序号（progression_state 拥有）
```

### 6.2 提交行动的三个入口与共用闸门

`src/engine/action_gate.py` 是策略元组（顺序即契约，返回第一个拒绝码）：

| 检查项 | 真人自由文本 | AI 席位行动 | 结构化 intent |
|---|---|---|---|
| 席位存在 | `PLAYER_NOT_IN_GAME` 403 | `seat_removed` | 非 GM 同左；GM 绕过 |
| 控制权 | `PLAYER_AI_CONTROLLED` / `PLAYER_UNCLAIMED` 409 | 必须仍为 ai 且 revision 一致 | gate 不查（runtime 查） |
| 结构化意图门 | 权威规则且（不支持叙事回合 **或** 战斗 active）→ `STRUCTURED_INTENT_REQUIRED` 409 | 同左 | 本身就是 intent |
| 死亡 | `ACTOR_DECEASED` 403 | 生成端跳过存活外席位 | runtime 按战斗 actor 校验 |

再叠 run fence：`expected_run_id` 不匹配 → `RUN_CHANGED`；重写中 → `REWRITE_IN_PROGRESS`。

### 6.3 一条完整回合

```mermaid
sequenceDiagram
    participant P as 玩家
    participant T as turns.submit_action
    participant GI as GameInstance
    participant AI as ai_player
    participant CP as Check Planner
    participant LR as LoreRetriever
    participant L as LLM GM
    participant AP as StateApplier
    participant E as Economy
    participant S as Save
    participant M as Memory Outbox

    P->>T: POST 行动文本
    T->>GI: gate 校验 + add_action
    T->>S: **先持久化行动**
    alt 还有真人在等
        T-->>P: 行动已公开，等待 X
    else 闸门满足
        T->>AI: 补 ai 席位行动（human gate 之后）
        T->>GI: ACTIVE_ACTION → ACTIVE_JUDGMENT
        T->>CP: 规划候选检定
        CP-->>GI: normalize + actor resolution + 服务端 RNG
        alt 有待决幸运/孤注一掷
            T-->>P: RoundNotProcessed(luck_pending)，定时器兜底
        else 检定齐全
            T->>LR: actions + scene + location + NPC
            LR-->>T: 命中条目（词法+可选语义→可见性→timer→budget）
            T->>L: prompt + 权威上下文（流式）
            L-->>T: 叙事 + 协议标签
            T->>E: 提案 / 延迟效果组
            T->>AP: 允许的 state 更新
            T->>GI: 提交本轮
            T->>S: 权威保存
            T->>M: drain 已提交的记忆效果
            T-->>P: SSE 广播
        end
    end
```

代码落点：`src/webui/services/turns.py:948 submit_action` → `_advance_progression` →
`src/commands/round_processor.py:679 process_round` → `:930 process_round_impl`。

### 6.4 为什么「行动先落盘」

多人局里 A 提交后要等 B。若行动只存在 handler 局部变量，进程崩溃就丢了。
所以行动在等待 barrier **之前**就写进 GameInstance 并保存。

### 6.5 多人 barrier 与 AI 席位

```text
当前存活且在场的参与者 → 收集行动 → 所有必需真人就绪 → 一次判定 → 一次 GM 叙事
```

- `unclaimed` 席位**不阻塞**真人 barrier，也不会自动产生探索行动；
- AI 席位补行动发生在**真人闸门满足之后**（`human_actions_ready()`），不是「看到自己没行动就抢跑」；
- AI 行动请求发出前捕获 `run_id / round / uid / control.revision / phase`，LLM 返回后全部复核；
  期间玩家认领角色（`ai → human`）→ revision 变化 → 旧输出直接丢弃；
- 控制权变更后由 `turns.resume_after_control_change` 复用同一推进链，不允许前端用「空行动」叫醒回合。

### 6.6 检定：planner 只给候选

```text
Check Planner LLM  提出「需要什么检定、谁是 actor、target 是谁」
        ↓
normalize_check_specs
        ↓
server actor resolution（player:<uid> / companion:<id>，同名多义直接拒绝）
        ↓
规则/骰制校验 → 服务端 RNG → CheckResult
```

Planner 能看到压缩后的背包、NPC、关系、最近购买等上下文，但那只是**语义理解**，
不是 mutation authority（架构文档 §13.3）。技能 `effect` 是描述性 metadata，不改 mechanics。

### 6.7 待决决策（幸运 / 孤注一掷 / 手动骰）

三种「本轮还没完成」的合法原因（`RoundNotProcessed`）：

| 原因 | 含义 | 兜底 |
|---|---|---|
| `luck_pending` | 有 `check_decisions` 待决（幸运/推骰） | `luck_timeout_seconds` 超时后按默认处理 |
| `economy_pending` | 有阻塞性经济提案 | 等待付款人 / GM 决策 |
| `busy` | 已有处理在飞 | 直接拒绝重复处理（不返回空叙事） |

`check_decisions.prepare()` 只为**普通失败**提供孤注一掷（规则声明 `pushed_roll_excludes_fumble` 时大失败不可推），
且要求：真人控制、非对抗、非战斗中、`d100 + coc_bonus_penalty` 骰制、未被幸运处理过。

手动骰是独立子系统：请求持久化在 `manual_roll_requests`，带 `operation_id` 幂等 identity、
`run_id` / round / targets / formula / purpose(`free|check|contest`) / visibility / results。
它不是前端随机数。

### 6.8 世界书检索与 prompt 组装

同一套 `LoreRetriever` 服务三类消费方：正常回合、历史 swipe、桌外 GM/KP 问答，
只在 `viewer scope` 与 `timer mutation policy` 上不同。

检索输入（第一版不看多轮历史，避免旧关键词反复激活 sticky/cooldown/delay）：

```text
本轮 actions_text + instance.scene + WorldState 里的 canonical location + 当前场景 NPC
```

故意拆成两份 query：

```text
lexical_query  = 纯值（action/scene/location/npcs 的实际文本）→ KeywordMatcher
semantic_query = 带 [action]/[scene]/[location]/[present_npcs] 标签 → EmbeddingClient
```

否则英文条目里恰好叫 `scene` 的关键词会每轮误命中。

`KeywordMatcher` 保留全部经典 semantics：`keyword/regex`、`any/all/not_any/not_all`、
`constant`、递归触发、`sticky`、`cooldown`、`delay`、`probability`、`group/group_weight`、
`tier/order`。三个不互相派生的概念必须分开存：

```text
match_mode       primary 关键词如何匹配
selective        secondary_keys 是否参与 gate（false → 只保留数据不过滤）
selective_logic  secondary_keys 如何组合（and_any / and_all / not_any / not_all）
```

语义检索只是可选增强：`off` 不产生语义候选，`hybrid` 与关键词并行，`vector_only` 仅语义候选。
**所有**候选仍要过 visibility → timer → group → budget。每轮的 dry-run `ActivationTrace`
存在运行时实例里，可经 `POST /api/lorebooks/activation-preview` 查询；玩家视角对隐藏条目 fail-closed
（不暴露 id / 名称 / 原因）。

非 D&D 的叙事回合里，prompt 还会被塞进这些**服务端组装的可信块**（玩家文本无法注入）：
世界真相（GM 视角含 gm 私有事实并标注玩家不可见）、行动合法性、世界事件、待结算战斗事件、
GM 私密指令（独立通道）、越权标注、检定结果约束。

### 6.9 LLM 之后的四道闸

```text
1. Stale fence        run_id / economy 指纹 / instance identity 变了 → 丢弃整段响应
2. Economy proposal   同一条回复里的共享效果先落「延迟效果组」，不直接生效
3. State apply        只允许白名单字段，走 state applier / ruleset runtime
4. Save → outbox      先存权威状态，再幂等投递记忆
```

Narrative Commit Barrier（架构文档 §18）：只要当前 run 还有
`pending proposal / pending effect group / memory delivery / memory reversal`，
下一条权威叙事就会被阻断。这样避免出现「剑已到账但付款被拒」的半提交状态。

### 6.10 官方标签（protocol tags）与 NPC/玩家状态

LLM 输出被解析成结构化标签后由 `src/commands/` 下的 applier 分区处理：

```text
player_tag_handlers / npc_state_applier / state_update_applier
world_tag_handlers / tag_handlers / adventure_tag_handlers
economy_effects / round_effects / resource_triggers / progression_resolver
```

原则：**叙事文本不是 authority**。标签只是「候选意图」，扣钱走经济提案、HP 走规则 runtime、
世界事实走 `apply_world_ops`、位置改变要过合法性校验。

---

## 7. 阶段 E：模组运行时（冒险图）

### 7.1 v2 进度是集合，不是单指针

```text
progress
├─ active_nodes           当前开放的节点
├─ completed_nodes        已完成（可回流重访）
├─ completed_objectives   并行目标
├─ completed_milestones   里程碑
├─ ending_node_id         已达成的结局（仅结束后存在）
└─ history                最近 100 条事件
```

语义：推进只经 transition；目标已 active/completed 时 no-op（回流安全）；重复完成同一节点只产生一次效果（幂等）；
完成 ending 节点后关闭其余开放节点与选择请求，此后任何节点都不能再完成。

### 7.2 gate 是有限枚举，不是 DSL

```json
{"type": "world.fact_equals", "key": "location:bridge.passable", "value": false}
```

词表：`world.fact_equals / world.entity_status / world.relation_status / world.process_status /
adventure.milestone / adventure.objective_status / affection.score / rules.outcome /
rules.party_level / rules.item_possession`（`MAX_GATES_PER_TRANSITION = 8`）。

求值：一个 transition 的 conditions 列表是 **AND**；**证据不足 = 不满足**（fail closed）。
这和 §8 的 world legality 分工不同：legality 阻断的是「玩家行动与世界矛盾」，
gate 决定「剧情分支往哪走」——走向错得更危险时选保守。

### 7.3 冒险与自由玩法的关系

```text
有 Adventure Bundle  → play_mode = adventure，剧情门槛生效
冒险完成 / 未选择     → 同一世界的标准自由对局（不是「教程结束，游戏结束」）
```

叙事永远同时使用「玩家实际选择的世界 + 命中的 lore + 当前冒险步骤」。
Coach 提示只存在于本地展示层，不提交 intent，也不写公共时间线。

---

## 8. WorldState：当前世界真相

```text
world_state
├─ schema_version
├─ revision
├─ clock {day, minute}                       # 逻辑世界时间
├─ facts {canonical_key: {value, visibility, source_round, updated_revision}}
├─ scheduled_events                          # 定时事件（到点触发）
├─ entities / relations / processes          # 结构化世界对象
```

canonical key 长这样：`actor:p1.location`、`location:old_bridge.passable`、`npc:mayor.alive`。
`visibility` 只有 `public` / `gm`。

唯一写入口是 `apply_world_ops(instance, ops)`：整批先校验，全部合法才原子提交；
未知 op / 未知字段 / 非法 key / 非法 scalar / 坏 schema / 未来 schema → fail closed。

**未知 ≠ false**（§32C）：如果世界明确记录「桥不可通行」，玩家的声明路线可以阻断；
但如果 WorldState 是空的、地点不存在、角色位置未知，**不能**凭常识补一个结论去阻断。

---

## 9. 玩家控制与多人身份

```text
players[uid].control = human | ai | unclaimed   (+ revision / temporary / resume_mode)
```

这是「谁在玩这个角色」，不是「这个角色是什么」。角色本体只有一份
（`character_sheet` + `ruleset_character` + `player:<uid>` 战斗 actor），
切换控制器**不复制** HP/装备/资源/位置/战斗 actor。

| 控制模式 | 行为 |
|---|---|
| `human` | 真人负责，身份仍由 session / 分享凭证 / Bot 映射识别（不建第二套账号） |
| `ai` | 服务器生成行动（探索走 `ai_player.py`，权威战斗走 `AutomaticIntentRuntime`），角色仍是 `player:<uid>` |
| `unclaimed` | 席位存在但没人也不由 AI 玩：不阻塞真人 barrier、不自动产生行动 |

离开策略 `away_control_policy` 默认 `pause`（旧存档迁移也默认 `pause`），不静默交给 AI。

变更控制权的安全窗口：`ACTIVE_ACTION` 且没有在飞处理；否则 `CONTROL_CHANGE_BUSY`。

---

## 10. CoC 与 D&D 的差异（同一条流水线，不同的规则 runtime）

### 10.1 配置级对比

| 维度 | `freeform_coc`（CoC 7e 风格） | `dnd2024_srd`（D&D 2024） | `dnd5e`（legacy d20） |
|---|---|---|---|
| ruleset_level | assisted | **authoritative** | assisted |
| 骰制 | `d100`，`roll_lte_target`（≤ 技能值） | `d20` + 调整值 ≥ DC | 同左（extends base_d20） |
| 成功等级 | regular / hard / extreme + `coc7e` 大成功判定 | 二值（含攻击 20/1 房规暴击） | 同左 |
| 优势机制 | **奖励骰/惩罚骰**（多个十位骰取低/取高） | 优势/劣势（keep high/low） | 同左 |
| 对抗 | 成功等级比较 → 同等级比技能值 → 再同则平 | 由 DC 与 AC 决定 | 同左 |
| 战斗模型 | `lethal_narrative` | `authoritative_event_batch` | `hp_based` |
| 成长 | `skill_improvement`（成功且 > 技能或 96+ → +d10，上限 99） | milestone / xp + 等级推进目录 | xp_level |
| 特殊资源 | `sanity`（理智）、`luck`（幸运） | 无 `special_stats`，靠职业资源/法术位 | 无 |
| 资源恢复 | `resource_recovery: coc_light`（SAN：overnight / therapy；Luck：`check` 才可恢复） | rest catalog（short/long rest，`resize_policy=preserve_spent`） | 无声明 |
| 货币 | `base_unit=cent`，`display_unit=dollar`（$12.34 = 1234） | 由规则/世界声明 | 同左 |
| 死亡处理 | 无 death save（`death_mechanic` 未声明） | 规则自身战斗引擎处理（模板未声明 `death_mechanic`） | `hp_zero=downed_death_saves`（昏迷后掷死亡豁免） |
| 叙事回合 | 支持自由文本行动 | 支持叙事回合，但**战斗 active 时强制结构化 intent** | 支持 |

### 10.2 检定与「推骰 / 幸运」链路（CoC）

```text
planner 提议检定（可能带 difficulty=hard/extreme、奖励/惩罚骰）
        ↓
服务端掷 d100（奖励/惩罚骰先互相抵消）
        ↓
coc_success_level → apply_required_level（成功但没到 hard/extreme 档 → 判失败）
        ↓
若普通失败且规则允许 → 提供「孤注一掷」二次掷骰（大失败不可推）
        ↓
若玩家可花 Luck → luck_decision（spent / declined；超时按配置兜底）
        ↓
全部决策完成才继续生成叙事
```

推骰的第二掷用的是**存档里保存的阈值与骰制**，不是客户端传的骰值，也不是翻译后的技能名。

理智相关：`apply_sanity_loss`（`src/rulesets/sanity.py`）在损失超阈值时施加
`madness {type, remaining_rounds, symptom}`，`tick_madness` 每轮递减。

### 10.3 权威战斗链路（D&D 2024）

```text
combat.start（权威 intent，校验 encounter access / 参与者 / 地形）
        ↓
deterministic initiative（服务端，不掷客户端骰）
        ↓
当前 actor 的 structured intent：
   attack / multiattack / move / dash / dodge / disengage / hide / end_turn
   + 施法 / 反应 / 条件 / cover / obscurement / readiness / weapon mastery …
        ↓
validate_intent → resolve_intent → EventBatch → reducer → ruleset_state
        ↓
apply_event_batch（同一批次重放命中收据 → {applied:false, replayed:true}）
        ↓
combat view 投影给前端 + 战斗叙事信号给 GM 继续写叙事
```

关键点：

- **单一叙事时间线**：战斗、剧情、AI 队友都在同一个 Play 页、同一回合循环里，不拆聊天室；
- AI 托管 PC 在战斗里用**确定性规则阶梯**（治疗濒危 → 攻击最近敌对 → 合法移动 → Dodge → End Turn），
  不用 LLM 战术；轮到真人就交还；
- 临时遭遇 `plan_temporary_encounter` 只是**只读提案**，最终仍要过 `combat.start`；
  已绑定的 Adventure encounter 优先，临时提案不能伪造剧情 encounter identity；
- 事件账本 `ruleset_runtime.event_ledger` 是权威历史；远端 runtime 的宿主回执存在
  `_host_remote_apply_v1` 命名空间，同 ID 不同 payload → 拒绝。

### 10.4 D&D 的 Campaign / Session 0

```text
campaign state 与 combat state 都在 GameInstance.ruleset_state，用 versioned event batch 演进
Session 0 status: not_started → pending → locked
   每次修订都会 invalidate 旧 consent，必须所有当前成员重新接受，GM 才能 lock
```

campaign 里的 tasks / clues / facts / important items / relationships **不是** LLM 一句话就变权威：

```text
AI / 玩家叙事 → pending proposal → GM 权威 intent → confirmed / rejected
```

升级策略在开局确定：`advancement_mode ∈ {milestone, xp}`，`advancement_authority ∈ {ai_gm, gm}`；
`consume/reconcile/restore` 都走 ruleset 的可选 capability，不经 generic 路径。

### 10.5 D&D 的角色权威

```text
Draft → Validate → Derive Canonical → Finalize → ruleset_character
                                                      ↓
                                              legacy 投影（UI 兼容）
```

`ruleset_character` 是机械权威，legacy 顶层字段（hp/class/level/attributes…）只是投影。
角色卡写入口区分权威：GM / owner 可改全部可编辑字段；席位玩家只能改资料字段
（名字、种族、背景、identity、头像）和在 `level_up_points` 内**只增不减**地分配属性；
HP/等级/XP/货币/资源/progression/技能/装备等被玩家侧改动时整体拒绝（`403 FIELD_REQUIRES_GM`）。

---

## 11. 三种「撤回」不要混称 rollback

| 名称 | 场景 | 语义 |
|---|---|---|
| **Judgment Abort** | 本轮还没成功提交 | 恢复进入判定前快照 → 回 `ACTIVE_ACTION` |
| **Historical Swipe** | 已提交的历史回合 | 恢复目标快照 + 切断被丢弃分支 + 重新生成 + 落盘 |
| **Economy Whole-round Rollback** | 回到 round N | 撤回 N **及之后**的 settlement era（proposal 可能第 3 轮建、第 5 轮才付，仍要撤） |

Swipe 与正常回合共享同一个进程屏障：屏障覆盖「恢复快照 → 等 LLM → 应用候选分支 → 保存」，
期间玩家行动在 mutation 之前就被拒（`REWRITE_IN_PROGRESS`）。
锁获取顺序固定：authority gate → process lock → aggregate state lock。

---

## 12. 结束、重开、导入、切世界

```text
ENDED             终局；仍可 reset/restart
reset             新 run：轮换 run_id、新 memory_namespace、清空 proposal/effort group/revision
restart           重开世界：保留角色卡，重置剧情/场景
import            导入存档 ≠ 续用身份：rebind 新 game_key / run_id / memory_namespace / economy run_id
switch_world      换世界：不能绕过 fixed-world 的 adventure 绑定
delete            删存档 + 释放无人引用的 game-scope 模板与 binding
```

run/restart 的安全性来自候选聚合：**先构造并校验候选实例，再替换活动实例**；
替换期间持有旧聚合的写锁，旧请求恢复后会被 registry identity fence 拒绝。

记忆跨存储靠 durable outbox（`economy.external_effects_outbox`）：

```text
存档写入 pending memory_delta → 权威保存成功 → 幂等投递 → 回执落盘
崩溃/未回执 → 按 delivery identity 重试（不重复写入）
历史回滚 → delivered 变 reversal_pending → 反向删除仍匹配的行 → reversed（本身也幂等）
```

---

## 13. 全局流程图（把上面串起来）

```mermaid
flowchart TD
    W["建世界 World core<br/>identity + 背景 + 开场 + primary book"] --> L["世界书条目<br/>canonical + locale 视图"]
    W --> R["选规则 rule_id"]
    A["建/选模组 Adventure Bundle<br/>manifest + graph + digest"] --> C{"开局创建事务"}
    L --> C
    R --> C
    P["准备角色 players 列表<br/>含 control 选择"] --> C
    C -->|"materialize world"| S1["INSTANCE 注册 + runtime 绑定"]
    S1 --> S2["content / binding / 资料册 / 偏好 / 升级策略"]
    S2 --> S3["建角色 + GM 席位"]
    S3 --> S4["开场叙事"]
    S4 --> S5["commit 权威保存"]
    S5 --> T{"回合循环"}
    T -->|"行动"| T1["gate + 先落盘"]
    T1 --> T2{"真人 barrier 满足?"}
    T2 -->|"否"| T1
    T2 -->|"是"| T3["AI 补行动 + 检定规划 + 服务端骰"]
    T3 --> T4{"待决幸运 / 推骰 / 经济?"}
    T4 -->|"是"| T5["等待决策 / 超时兜底"]
    T5 --> T4
    T4 -->|"否"| T6["世界书检索 + prompt"]
    T6 --> T7["LLM 叙事 + 标签解析"]
    T7 --> T8["stale fence + 经济提案 / 延迟效果"]
    T8 --> T9["state apply + 规则 event batch"]
    T9 --> T10["权威保存 + outbox + SSE"]
    T10 --> T
    T -->|"ending"| E["ENDED"]
```

---

## 14. 状态字段落点速查（改东西前先看这张表）

| 想知道 / 想改 | 权威位置 |
|---|---|
| 对局阶段 | `GameInstance.state`（`src/engine/game_state.py`） |
| 回合号 / 会话统计 | `modules.progression_state` / `modules.session_stats` |
| run identity / 记忆命名空间 | `run_id` / `memory_namespace`（codec 顶层） |
| 世界真相 | `world_state`（`src/engine/world_state.py`） |
| 规则机械状态 | `ruleset_state` + `ruleset_runtime.event_ledger` |
| 玩家/角色 | `players[uid]`（`character_sheet` / `ruleset_character` / `control`） |
| 检定与骰 | `modules.checks`（`last_checks` / `manual_roll_requests`） |
| 经济 | `modules.economy`（proposal / transaction / outbox / revision） |
| 故事形态与呈现 | `modules.storytelling` / `narration_preferences` / `check_presentation` |
| 冒险进度 | `modules.adventure_runtime`（progress / play_mode） |
| 资料册运行时 | `modules.lorebook_runtime`（timers / 选中来源） |
| 媒体引用 | `modules.media`（scene_image / map_background） |
| 存档 schema | `src/migrations/instance.py`（当前 48） |

---

## 15. 十个最容易踩的边界

1. **别把 display name 当 identity**：世界、规则、条目的 id 都是 ASCII canonical。
2. **别让 locale 改 mechanics**：规则 bundle 的 locale 覆盖白名单字段，改伤害 → 整包拒绝。
3. **别绕过 `apply_world_ops`** 写 `world_state`。
4. **别把「未知」当「不存在/为假」**：legality 只在有明确矛盾时阻断。
5. **别为了 AI 托管复制角色**：会得到两份 HP/装备，正确的是改 `control`。
6. **别用空行动/假行动叫醒回合**：控制权变更走 `resume_after_control_change`。
7. **别把记忆当作可事务的第二个库**：存档与 `memory.db` 靠 outbox + 回执，不靠跨库事务。
8. **别在 pending 经济/效果组时继续叙事**：commit barrier 会（也应该）挡住你。
9. **别在 migration 里猜语义**：不支持的未来版本直接拒绝，金额语义不确定不猜。
10. **别在 generic path 加具体规则分支**：新能力加 optional capability / adapter / registry。

---

## 16. 代码索引（按流程顺序读）

```text
建世界        src/webui/services/worlds.py, src/engine/world_template.py
世界书        src/lorebook/{bootstrap,resolver,retrieval,activation,matcher,budget,import_plan,operations}.py
模组          src/adventures/{bundle,catalog,gates,progress,graph_v2,resolver,scene_context}.py
开局          src/webui/services/game_lifecycle.py:160, game_creation_phases.py
规则注册      src/rulesets/{registry,legacy_adapter,contracts}.py
D&D runtime   src/rulesets/dnd2024/{runtime.py,combat/engine.py,campaign/engine.py,resting/engine.py}
CoC 相关      src/engine/{dice_rules_coc,check_verdict,check_decisions,luck_resolver}.py,
              src/rulesets/{resource_recovery,sanity}.py, src/commands/madness_tracker.py
回合          src/webui/services/turns.py:948, src/commands/round_processor.py:679/930
闸门          src/engine/action_gate.py, src/engine/player_control.py
状态应用      src/commands/{state_update_applier,player_tag_handlers,npc_state_applier,world_tag_handlers}.py
经济/屏障     src/engine/economy.py, src/engine/staged_transaction.py
记忆 outbox   src/engine/memory_outbox.py
持久化        src/engine/{persistence,game_state_codec}.py, src/migrations/instance.py
```

---

## 17. 已知文档漂移（阅读时注意）

- `docs/ARCHITECTURE_CN.md` §11.3 仍写 `CURRENT_INSTANCE_SCHEMA_VERSION = 15` 与 `v1 → … → v15`，
  代码已是 **48**（`src/migrations/instance.py:31`）。
- 同文档 §57 索引里的「GameInstance schema 13/14/15 + Lorebook SQLite schema 9」过期：
  Lorebook 实际 `user_version = 12`，Memory `user_version = 5`（文档未提 memory schema）。
- 本文只描述当前 HEAD 的行为；涉及未发布计划（如 `docs/internal/*_TRACK_PLAN.md`）请以对应文档为准。