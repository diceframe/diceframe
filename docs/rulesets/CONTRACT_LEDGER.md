# Ruleset runtime contract ledger

> **Status: working draft (v0), not a stable contract.** Current behaviour is
> defined by the source tree, `docs/ARCHITECTURE_CN.md` and the proposals in
> ADR-0014. This document records which interfaces are contract candidates, how
> they are classified, and where the host still reaches into `dnd2024`
> directly. It does not freeze an API; the v1 core set is frozen only after
> the conformance suite and a second implementation prove it.

简体中文说明：本文件是规则运行时契约的**工作台账**，用于在冻结合约之前把
「哪些接口算契约、归谁、缺什么、怎么验证」写清楚。文中 `core-v1` 是**候选**
而不是已发布 SDK；现行行为仍以源码、`docs/ARCHITECTURE_CN.md` 与 ADR-0014
为准。台账的清单部分由 `scripts/ruleset_contract_ledger.py` 从源码生成，
`tests/architecture/test_contract_ledger.py` 会在清单与源码不一致时失败。

## 1. 目的与用法

要回答的问题只有三个：

1. 一个接口满足什么条件才算**契约**，而不是实现细节或内部 Protocol？
2. 现有接口里哪些进 v1 必选核心，哪些是 capability 门控的扩展，哪些要合并或退役？
3. 宿主直接 import `dnd2024` 的地方，各自缺的是哪一项契约？

维护规则：

- 新增、合并、退役一个 `Protocol`，或新增一条能力位，必须同步更新本文件与
  `scripts/ruleset_contract_ledger.py` 中的分类表，否则架构测试失败。
- 任何一条契约从「草案」升为「稳定」，必须同时具备：DTO schema、conformance
  用例、版本号、至少第二个独立实现跑通。四条缺一不可。
- 本文件不承诺交付时间；切片顺序见 §9。

## 2. 契约由三样东西组成

`Protocol` 只是内部形状，不等于可交付契约。一条契约必须同时定义：

| 组成 | 内容 | 现在的事实来源 |
| --- | --- | --- |
| 边界形状 | operation 名称 + 输入/输出 JSON DTO；不含 `GameInstance`、`rule`、`rng` 等活对象 | `src/rulesets/remote_adapter.py` 已用 JSON 走通的 23 个 operation；`runtime_probe.py` 的 `PROBE_PROTOCOL_VERSION = 1` |
| 行为不变式 | 事务提交/回滚、幂等与重复请求、RNG 回执与动作 identity 绑定、超时/崩溃/迟到响应、重启恢复、投影可见性 | 现有探针测试与 `docs/RULESET_REMOTE_EVENT_BRIDGE.md`，尚未抽成可交付套件 |
| 版本 | 契约版本整数 + manifest 兼容区间 + 存档绑定记录 | `src/ruleset_contract_version.py` 定义 `RULESET_CONTRACT_VERSION = 1`；manifest 可选 `contract_version`，存档绑定记录绑定时的版本，高于宿主支持即 fail closed（§7）。兼容区间目前只有单版本 `1` |

### 2.1 四条准入标准

一个接口要进入契约候选，必须满足：

1. **有真实宿主调用点**：至少一个核心模块已经在调用或将要调用它，不是「以后可能用到」。
2. **有第二个实现或参考实现**：只有一个实现时它仍然只是该实现的细节；参考最小运行时可以承担「第二视角」，但它必须与 `dnd2024` 无共享代码。
3. **可 DTO 化**：入参和返回值是 JSON 兼容数据；不传活对象、不传回调、不在子进程侧持有跨请求状态。
4. **有可断言的不变式**：能在 conformance 套件里写成失败即红的行为断言，而不是只检查类型。

只满足第 1 条的接口归入**扩展**（capability 位或按实现存在），不进入 v1 必选核心；
四条都不满足的留在规则包内部，不进 `contracts.py`。

### 2.2 状态机

```text
draft ──(schema + conformance + 第二实现)──▶ stable ──(替代品通过 vN)──▶ deprecated
```

- `draft`：形状还会变；只能在台账和 `contracts.py` 的扩展组中出现。
- `stable`：进入某个 `ruleset_contract_version`，只增不改。
- 破坏性变更必须升主版本，核心至少并存一个版本周期，并在存档绑定里记录
  契约版本以便在加载时拒绝不兼容组合。

## 3. 现状快照

以下是自动生成清单的关键数字（完整表见附录）：

- `src/rulesets/contracts.py`：37 个类 = **34 个 Protocol**（方法合计 66 个）+ 3 个 dataclass（`RulesetCapabilities`、`RulesetBinding`、`RulesetRuntimeMetadata`）。
- `RulesetCapabilities` 有 **20 个字段**，但只有少数几个与扩展协议显式对应
  （`versioned_state`、`authoritative_intents`、`sequential_checks` /
  `composite_action`、`narrative_checks`、`character_workbench`），其余多为
  UI/前端行为开关或按实现存在调用。
- `RemoteRulesetRuntimeAdapter` 已有 **23 个 JSON RPC operation**，覆盖
  `RulesetRuntime` 的 14 个方法与若干扩展；这 23 个 operation 是 v1 的现成底稿。
- 核心源码直接 import `dnd2024` 的文件有 **8 个**（其中 2 个是 `compat/dnd5e`
  旧版导入兼容层）；另有按 `core:dnd2024` 字面量做分支的调用点（见 §6）。
- 尚无面向包作者的已验证发布 SDK；契约版本字段（`contract_version`）与独立
  conformance 套件已按 §7/§8 落地，但套件仍是 v1 草案、尚未在 CI 里对固定包
  工件跑兼容矩阵。

## 4. v1 核心候选（3 个协议）

v1 必选面刻意做小：一个能跑完建卡、对局、存档与迁移的最小集合。其余全部
走扩展，按能力位或实现存在调用。

| 协议 | 方法数 | 作用 | 关键不变式 | 跨进程现状 |
| --- | ---: | --- | --- | --- |
| `RulesetRuntime` | 14 | 身份/版本/capabilities；建卡 6 方法；意图 3 方法；事件批；两类投影；旧卡投影；状态迁移 | 只交换 JSON DTO；骰子由宿主注入并回执；`apply_event_batch` 整批校验后提交，重复请求返回 `applied: false, replayed: true`；无绑定或 runtime 不匹配拒绝写入 | Remote 覆盖 14/14 |
| `VersionedStateRuntime` | 1 | `game_binding` 返回 `rule_id / runtime_id / runtime_version / content_version / state_schema_version` | 新游戏在任何规则状态写入前完成绑定；返回不合法即回滚创建 | Remote 覆盖 1/1 |
| `AdventureBindingMigrationRuntime` | 1 | 持久化冒险绑定的兼容迁移 | 只返回布尔或 `None`，不静默改写规则身份；不通过即放弃迁移 | Remote **未覆盖**（见 §7 未决问题） |

为什么只放这三个：

- 建卡、意图、事件批、投影、迁移是每个「职业级」运行时的公共面，且已被
  `RemoteRulesetRuntimeAdapter` 的 23 个 operation 证明可以 JSON 化。
- 战斗规则、叙事规划、成长策略虽然在 `dnd2024` 里已经成熟，但只有它一个
  实现；现在抬进 v1 只会把 DND 的形状写成对外承诺。
- 迁移钩子有真实宿主调用点（`src/migrations/instance.py`），且直接决定存档
  安全，必须留在 v1 面内；它当前的问题不是协议缺失，而是调用方绕过了协议（§6）。

## 5. 扩展组（31 个协议，全部不在 v1 必选面）

扩展按家族归并，逐个由 capability 位或「实现了才调用」门控。它们在 v1 中
**可以不存在**：宿主在扩展缺席时使用中立缺省值，不得按 runtime id 猜测。

| 家族 | 协议数 | 内容 | 显式 gate |
| --- | ---: | --- | --- |
| `extension/session` | 8 | 权威意图钩子、顺序/组合检定、自动意图、托管席位选项、游戏详情投影、意图结果可见性投影、公共时间线、战斗叙事投影 | `authoritative_intents`、`sequential_checks` / `composite_action`、`automatic_intents` |
| `extension/narrative` | 11 | 叙事 HP、叙事状态过滤、叙事战斗信号、叙事检定策略/结算、叙事成长、导演提案/自动化/规划、叙事侧写、临时遭遇规划 | `narrative_checks` |
| `extension/character` | 8 | 角色状态对账、装备规范化、角色工作台（plan/evaluate/sheet/roll/commit）、复活/死亡状态、实时成长策略与事务、玩家加入 | `character_workbench` |
| `extension/turn` | 4 | 终局结算、当前场景目标、检定模式策略、新局初始化 | 按实现存在 |

判断依据（附录表中有逐项实现覆盖）：

- 31 个扩展协议里，除 `CheckModePolicyRuntime` 与 `NarrativeProfileRuntime`
  另有 Legacy 适配器覆盖外，进程内实现者只有 `Dnd2024Runtime`；`Remote`
  只是同一契约的跨进程适配器，不算第二个规则实现。
- 其中若干方法在进程内 `dnd2024` 上并无实现而只有 Remote 覆盖，例如
  `SequentialActionRuntime.validate_sequential_plan` / `resolve_sequential_step`：
  这正说明「扩展协议的存在」与「某个实现支持它」是两件事，能力位和
  conformance 必须分别表达。

**晋升规则**：任何扩展要进 v1，必须补出第二个独立实现、把对应行为写进
conformance 套件、并在台账里记录晋升的契约版本。没有第二条之前一律留在扩展组。

## 6. 反向依赖与缺口契约

宿主直接 import `dnd2024` 的地方就是契约缺口清单。按「缺的是新契约、还是
已有协议没走」分类：

| # | 调用点 | 现状 | 缺口 | 建议归属 |
| --- | --- | --- | --- | --- |
| 1 | `src/webui/content_sources.py` | 直接 import `DndContentCatalog`、`load_catalog_dir`、`catalog_from_runtime_sources`、`core_catalog_sources` | **新契约**：内容目录加载与投影（候选名 `ContentCatalogRuntime`） | 规则包拥有目录语义，宿主只传目录、来源标签与插件声明 |
| 2 | `src/webui/assembly/game_domain.py` | 直接 import `settle_character_time`、`plan_leg_camps`、`wilderness_geometry`；两处 `runtime_id != "core:dnd2024"` 硬编码分支；还隐式调用未入 Protocol 的 `runtime.load_bundle(locale)` | **新契约**：时间推进/休整结算、营地规划、世界几何（可合并为 travel/time 家族） | 规则包；宿主按能力位或方法存在决定是否调用 |
| 3 | `src/webui/api.py`、`src/webui/rule_loading.py`、`src/webui/services/assistant_ruleset_tools*` | `{"core:dnd2024": dnd2024_tools}` 映射与 `AGENT_RULESET_RUNTIME_IDS = ("core:dnd2024",)` 字面量 | **新契约**：规则包声明自己的 agent 工具（候选 `AgentToolContribution`） | 规则包声明，宿主只做注册与鉴权 |
| 4 | `src/migrations/instance.py` → `src/compat/dnd2024_adventure_bindings.py` | 经 compat 模块间接 import 迁移函数 | **已有协议未走**：`AdventureBindingMigrationRuntime.migrate_adventure_binding` | 调用方改经协议；compat 模块退为适配器或删除 |
| 5 | `src/rulesets/builtin.py` | 直接 import `Dnd2024Runtime` 并注册 | **非契约缺口**：组合根的默认预装清单 | 改为从官方规则包清单装配；内置 = 预装，不是特例 |
| 6 | `src/compat/dnd5e/*`、`src/webui/services/dnd5e_import.py` | 旧 5e 导入兼容层引用 `dnd2024` 绑定判断 | 独立兼容债，不阻塞分离 | 兼容层自限，不进入 v1；随 5e 导入退役 |

另有按 `core:dnd2024` 字符串判断的耦合点（`game_domain.py` 两处、
`rule_loading.py`、`api.py` 的工具表）：这些不是 import，但同样让通用路径
知道具体规则集。原则是**能写成能力位或协议存在的，就不允许写 runtime id
字符串**；迁移完成后护栏应从「禁止 import」扩展到「禁止字面量分支」。

## 7. 版本与存档绑定（已实施）

现状：`src/ruleset_contract_version.py` 定义 `RULESET_CONTRACT_VERSION = 1` 与
基线版本 `BASELINE_RULESET_CONTRACT_VERSION = 1`；`contract_version` 与
`runtime_version`、`state_schema_version`、`content_version` 相互独立。

已实施的语义：

1. `ruleset_runtime` manifest 可选字段 `contract_version`（正整数）。缺省视为
   基线版本 `1`，兼容已安装包；非正整数、布尔或字符串一律拒绝；声明高于
   `RULESET_CONTRACT_VERSION` 在**安装校验**与**注册期声明解析**两处 fail
   closed（`parse_ruleset_runtime_declaration`）。
2. `RemoteRulesetRuntimeAdapter` 暴露 `contract_version`（来自 manifest 声明，
   默认基线）；`game_binding` 结果缺失该字段时由 adapter 补上声明值，返回与
   声明不一致则拒绝。`RulesetRuntimeRegistry.register` 拒绝声明不支持的契约
   版本的运行时；未声明的进程内运行时按基线版本处理。
3. 新建游戏的绑定在宿主侧（`game_creation_phases.bind_ruleset_runtime`）注入
   解析到的运行时契约版本并写入存档绑定；若运行时回报的版本与声明不一致或
   超出宿主支持，按建局失败回滚。绑定比较（`ruleset_binding_matches` /
   `bind_ruleset_runtime`）把缺失字段视为基线版本，因此旧卡与旧档继续匹配且
   不重写既有绑定。
4. 存档加载（`migrate_game_state_payload` 的读前校验）在
   `modules.ruleset_runtime` 槽 `schema_version == 1` 且绑定携带
   `contract_version` 时校验其形状与上限，高于宿主支持显式拒绝（`ValueError`），
   不猜测迁移；缺字段按基线版本处理，不自动升级绑定；未知槽 schema 保持不透明。
5. 玩法消费边界（`ruleset_gameplay` 的绑定检查）额外要求存档绑定的契约版本
   不高于当前运行时声明（`ruleset_runtime.binding_contract_compatible`），
   避免旧运行时承接新契约写入的存档；失败沿既有 `RULESET_BINDING_MISMATCH`
   返回。

仍未决定（不阻塞本切片）：

- 是否要求迁移协议跨进程支持？`AdventureBindingMigrationRuntime` 目前不在
  Remote operation 列表中，需要决定是补 RPC 还是明确为宿主侧迁移。
- Legacy 适配器是否显式声明契约版本；当前未声明，按基线版本参与校验。
- 兼容区间目前是单版本 `1`；将来升主版本时如何声明区间与并存周期，随第一次
  破坏性变更再落。

## 8. Conformance 首批范围

conformance 套件只断言契约行为，不出现规则名与具体数值。首批覆盖：

1. 身份与能力一致性：声明的 capability 必有对应实现；未声明的扩展不被调用。
2. DTO 边界：只接受 JSON 兼容输入，不接受活对象；拒绝越界/超长载荷。
3. 事务与回滚：跨 owner 失败不产生部分提交；无绑定或绑定不匹配拒绝写入。
4. 幂等与重放：同一 `batch_id` 重复提交返回重放结果且不二次写入；不同载荷
   复用 id 被拒绝。
5. 确定性与 RNG：宿主提供 RNG 回执，恢复时不盲目重骰。
6. 重启与迁移：进程重启后从持久化状态恢复；`migrate_state` 版本递增或显式拒绝。

套件形态（已实施）：独立可执行的 runner + 参考最小运行时包。

- `tools/ruleset_conformance/runner.py`：仅依赖标准库，不导入 `src`；通过
  RuntimeProbe JSON-lines stdio 协议启动并驱动运行时进程。可用
  `--manifest plugin.json` 读取声明与默认入口/规则模板，或用 `--command`
  显式指定命令；`--json` 输出机器可读报告；退出码 `0` 通过、`1` 有检查失败、
  `2` 启动/输入错误。
- `tools/ruleset_conformance/reference_pack/`：可安装的参考 `ruleset-runtime`
  插件包（`reference:minimal`），不共享 `dnd2024` 代码，用于证明契约形状可被
  包外实现；同时是套件默认验收对象。
- 首批检查覆盖：握手与未知操作拒绝；能力声明对应操作可用
  （顺序动作/叙事检定/自动意图）；无状态确定性（同进程与进程重启后结果不变）；
  `game_binding` 身份与版本字段；`gameplay_view`/`build_llm_view` 投影形状；
  意图 → `event_batch` → `apply_event_batch`（首次 `applied: true`、重放
  `applied: false, replayed: true`）生命周期；`migrate_state` 形状。
- 仍未覆盖：依赖具体规则数据的端到端场景（需要包提供夹具）、宿主侧事务回滚/
  收据账本/超时与绑定校验（仍在宿主测试）、按包版本工件的 CI 兼容矩阵。

## 9. 非目标与下一步切片

**不在本文范围**：UI 扩展协议（插槽、组件、消息桥）、商店分发协议、跨进程
权限/沙箱模型——均等外部包最小样例证明需求后再定义。

切片顺序（每片独立可审、不改 `dnd2024` 行为）：

1. **本台账**（已完成）：文档 + 清单生成器 + 架构测试防漂移。
2. **契约版本**（已完成）：manifest 可选字段、adapter/registry 校验、存档绑定
   字段、加载与玩法消费侧 fail-closed 校验（§7）。
3. **Conformance runner + 参考最小运行时**（已完成）：`tools/ruleset_conformance/`
   独立套件与可安装参考包（§8）。
4. **清反向依赖**：按 §6 逐个调用点换契约，每类一个 PR；同步扩大架构护栏扫描范围。
5. **拆分 `contracts.py`**：core / extensions 物理分组，或至少在模块内分组并在台账中镜像。

## 附录 A：自动生成清单

本块由 `scripts/ruleset_contract_ledger.py` 生成。不要手工编辑；改源码或
`scripts/ruleset_contract_ledger.py` 中的分类表后运行：

```bash
python scripts/ruleset_contract_ledger.py --write
```

<!-- BEGIN GENERATED INVENTORY -->
### 数量快照（自动生成）

- `contracts.py` 类：48 个，其中 Protocol 45 个（方法合计 82 个），dataclass 3 个（RulesetCapabilities、RulesetBinding、RulesetRuntimeMetadata）
- `RulesetCapabilities` 字段：21 个
- `RemoteRulesetRuntimeAdapter` JSON RPC operation：24 个
- 核心源码直接 import dnd2024 的文件：9 个

### Protocol 清单（自动生成）

分类为人工判定（见正文），方法、实现覆盖与 gate 来自源码扫描；`实现覆盖` 表示该文件内定义了该协议多少个方法，`—` 表示 0。

| 协议 | 分组 | 成员 | capability gate | Dnd2024 | Legacy | Remote |
| --- | --- | --- | --- | --- | --- | --- |
| `RunFinaleRuntime` | extension/turn | `finale_preflight`, `settle_finale` | — | 2/2 | — | — |
| `CurrentSceneRuntime` | extension/turn | `scene_objective_context` | — | 1/1 | — | — |
| `CheckModePolicyRuntime` | extension/turn | `check_mode_policy` | — | 1/1 | 1/1 | — |
| `RulesetRuntime` | core-v1 | `属性:runtime_id`, `属性:runtime_version`, `属性:capabilities`, `describe_experience`, `builder_choices`, `validate_character`, `derive_character`, `finalize_character`, `normalize_character_submission`, `available_intents`, `validate_intent`, `resolve_intent`, `apply_event_batch`, `gameplay_view`, `build_llm_view`, `project_legacy_character`, `migrate_state` | — | 14/14 | 14/14 | 14/14 |
| `VersionedStateRuntime` | core-v1 | `game_binding` | versioned_state | 1/1 | — | 1/1 |
| `AuthoritativeIntentHooks` | extension/session | `prepare_intent_submission`, `memory_deltas_from_event_batch` | authoritative_intents | 2/2 | — | 2/2 |
| `SequentialActionRuntime` | extension/session | `validate_sequential_plan`, `resolve_sequential_step`, `apply_event_batch` | sequential_checks / composite_action | 1/3 | 1/3 | 3/3 |
| `NarrativeHealthRuntime` | extension/narrative | `preflight_narrative_health`, `apply_narrative_hp_delta` | — | 2/2 | — | — |
| `NarrativeStatePolicyRuntime` | extension/narrative | `filter_narrative_state_update` | — | 1/1 | — | — |
| `NarrativeCombatSignalRuntime` | extension/narrative | `apply_narrative_combat_signal` | — | 1/1 | — | — |
| `NarrativeCheckPolicyRuntime` | extension/narrative | `deferred_narrative_check_action_ids` | — | 1/1 | — | — |
| `NarrativeCheckResolverRuntime` | extension/narrative | `resolve_narrative_checks` | narrative_checks | — | — | 1/1 |
| `NarrativeAdvancementRuntime` | extension/narrative | `narrative_advancement_prompt`, `apply_narrative_advancement_rewards` | — | 2/2 | — | — |
| `NarrativeDirectorRuntime` | extension/narrative | `director_proposal` | — | 1/1 | — | — |
| `GameDetailProjectionRuntime` | extension/session | `game_detail_projection` | — | 1/1 | — | — |
| `NarrativeProfileRuntime` | extension/narrative | `character_narrative_profile` | — | 1/1 | 1/1 | — |
| `IntentResultProjectionRuntime` | extension/session | `project_intent_result` | — | 1/1 | — | 1/1 |
| `PlayerJoinRuntime` | extension/character | `on_player_join` | — | 1/1 | — | — |
| `CharacterRevivalRuntime` | extension/character | `on_character_revived` | — | 1/1 | — | — |
| `CharacterDeathStateRuntime` | extension/character | `character_needs_revival` | — | 1/1 | — | — |
| `LiveAdvancementPolicyRuntime` | extension/character | `configure_live_advancement`, `live_advancement_policy` | — | 2/2 | — | — |
| `LiveAdvancementTransactionRuntime` | extension/character | `live_advancement_status`, `validate_live_advancement`, `snapshot_live_advancement`, `consume_live_advancement`, `reconcile_live_advancement`, `restore_live_advancement`, `apply_live_advancement_control` | — | 7/7 | — | — |
| `NarrativeDirectorAutomationRuntime` | extension/narrative | `director_automatic_intent` | — | 1/1 | — | — |
| `NarrativeDirectorPlanningRuntime` | extension/narrative | `plan_director_turn` | — | 1/1 | — | — |
| `TemporaryEncounterPlannerRuntime` | extension/narrative | `plan_temporary_encounter` | — | 1/1 | — | — |
| `AutomaticIntentRuntime` | extension/session | `next_automatic_intent` | automatic_intents | 1/1 | — | 1/1 |
| `HostedIntentChoiceRuntime` | extension/session | `hosted_intent_choices`, `hosted_intent_context` | — | 2/2 | — | — |
| `AdventureBindingMigrationRuntime` | core-v1 | `migrate_adventure_binding` | — | 1/1 | — | — |
| `RunLifecycleRuntime` | extension/turn | `initialize_new_run` | — | 1/1 | — | — |
| `PublicTimelineProjectionRuntime` | extension/session | `is_public_story_milestone`, `public_timeline_projection` | — | 2/2 | — | — |
| `CombatNarrativeRuntime` | extension/session | `combat_narrative_projection` | — | 1/1 | — | — |
| `CharacterStateReconciliationRuntime` | extension/character | `reconcile_character_state` | — | 1/1 | — | — |
| `CharacterAdjustmentRefreshRuntime` | extension/character | `refresh_adjusted_character` | — | 1/1 | — | — |
| `CharacterItemReferenceRuntime` | extension/character | `resolve_item_reference` | — | 1/1 | — | — |
| `CharacterItemConditionRuntime` | extension/character | `mark_item_broken`, `repair_item` | — | 2/2 | — | — |
| `CharacterWorkbenchRuntime` | extension/character | `workbench_plan`, `workbench_evaluate`, `workbench_sheet`, `workbench_roll`, `workbench_commit` | character_workbench | 5/5 | — | — |
| `CharacterItemPreparationRuntime` | extension/character | `prepare_owned_items` | — | 1/1 | — | — |
| `DecisionPointRuntime` | extension/decision | `decision_point` | — | — | — | — |
| `DecisionChoiceRuntime` | extension/decision | `decision_choices`, `decision_choice_intent` | — | — | — | — |
| `DecisionContextRuntime` | extension/decision | `decision_context` | — | — | — | — |
| `DecisionOutcomeRuntime` | extension/decision | `decision_outcome` | — | 1/1 | — | — |
| `DecisionTurnControlRuntime` | extension/decision | `turn_control_context`, `apply_turn_control_action`, `should_route_turn_intent`, `turn_decision_preparer` | — | 4/4 | — | — |
| `DecisionRoutingRuntime` | extension/decision | `decision_demand` | — | — | — | — |
| `EncounterObjectiveRuntime` | extension/decision | `encounter_objective` | — | — | — | — |
| `DecisionFallbackPolicy` | extension/decision | `fallback_choice` | — | — | — | — |

### RulesetCapabilities 字段（自动生成）

| 字段 | 默认值 |
| --- | --- |
| `experience_profile` | `'generic'` |
| `character_builder` | `'legacy'` |
| `character_lifecycle` | `'legacy'` |
| `authoritative_intents` | `False` |
| `intent_result_projection` | `False` |
| `deterministic_combat` | `False` |
| `versioned_state` | `False` |
| `session_zero` | `False` |
| `tutorial_coach` | `False` |
| `narrative_turns` | `False` |
| `narrative_checks` | `False` |
| `adventure_formats` | `()` |
| `adventure_projection` | `False` |
| `combat_action_effects` | `False` |
| `combat_resource_pools` | `False` |
| `combat_scheduler` | `''` |
| `sequential_checks` | `False` |
| `composite_action` | `False` |
| `automatic_intents` | `False` |
| `world_clock_expiry` | `False` |
| `character_workbench` | `False` |

### Remote JSON RPC operation（自动生成）

`game_binding`, `describe_experience`, `builder_choices`, `validate_character`, `derive_character`, `finalize_character`, `normalize_character_submission`, `available_intents`, `next_automatic_intent`, `expire_world_clock`, `prepare_intent_submission`, `validate_intent`, `validate_sequential_plan`, `resolve_sequential_step`, `resolve_intent`, `preview_intent`, `project_intent_result`, `resolve_narrative_checks`, `apply_event_batch`, `memory_deltas_from_event_batch`, `gameplay_view`, `build_llm_view`, `project_legacy_character`, `migrate_state`

### 核心源码对 dnd2024 的直接 import（自动生成）

| 文件 | 导入目标 |
| --- | --- |
| `src/compat/dnd2024_adventure_bindings.py` | `src.rulesets.dnd2024.adventure_migrations.apply_unreleased_adventure_binding_migration`, `src.rulesets.dnd2024.adventure_migrations.migrate_unreleased_adventure_binding` |
| `src/compat/dnd5e/__init__.py` | `creation.is_dnd2024_binding` |
| `src/migrations/instance.py` | `src.compat.dnd2024_adventure_bindings.apply_unreleased_adventure_binding_migration` |
| `src/rulesets/builtin.py` | `src.rulesets.dnd2024.Dnd2024Runtime` |
| `src/webui/api.py` | `src.webui.services.assistant_ruleset_tools.dnd2024_tools` |
| `src/webui/assembly/content_creator_domain.py` | `src.rulesets.dnd2024.content.catalog.core_catalog_sources`, `src.rulesets.dnd2024.content.catalog.core_spell_catalog_source`, `src.rulesets.dnd2024.content.catalog.validate_composed_catalog_records`, `src.rulesets.dnd2024.content.composed_bundle.make_dnd_bundle_provider` |
| `src/webui/assembly/game_domain.py` | `src.rulesets.dnd2024.maps.tactical_map.wilderness_geometry`, `src.rulesets.dnd2024.mechanics_binding.Dnd2024MechanicsBinding`, `src.rulesets.dnd2024.resting.character_time.settle_character_time`, `src.rulesets.dnd2024.resting.journey_camps.plan_leg_camps` |
| `src/webui/content_sources.py` | `src.rulesets.dnd2024.content.catalog.CATALOG_KINDS`, `src.rulesets.dnd2024.content.catalog.DndContentCatalog`, `src.rulesets.dnd2024.content.catalog.catalog_from_runtime_sources`, `src.rulesets.dnd2024.content.catalog.core_catalog_sources`, `src.rulesets.dnd2024.content.catalog.core_spell_catalog_source`, `src.rulesets.dnd2024.content.catalog.load_catalog_dir`, `src.rulesets.dnd2024.content.catalog.validate_composed_catalog_records` |
| `src/webui/services/dnd5e_import.py` | `src.compat.dnd5e.is_dnd2024_binding` |
<!-- END GENERATED INVENTORY -->
