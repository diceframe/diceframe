# ADR-0014: 扩展包统一贡献模型、定义组合与运行时权威边界

- Status: Proposed
- Date: 2026-11-08
- Last revised: 2026-12-29（精简总纲版）

> 本次为提案修订稿（`Proposed`），替代 2026-11-08 初稿与 2026-12-23 本地草稿；2026-11-08 初稿与公开 Issue #710 中“先将外部规则 fork 并入 main”的路径不再采用。
>
> 本 ADR 仅锁定**顶层架构原则与近期可落地契约**（统一贡献三轴、定义组合边界、宿主权威边界）。机制沙箱与 Host ABI v1 已由 [ADR-0019](0019-content-mechanics-sandbox.md)（Accepted）细化；更远期的通用规则程序阶段机（P0–P7）、完整外部规则集二次扩展协议（E1–E7）、通用自动化与席位控制重构，均在有真实消费需求时另立专题 ADR，不在本文提前冻结。

## Context

DiceFrame 不分发受版权保护的商业规则正文，但需要让社区作者通过扩展包为内置规则（如 D&D 2024）或未来外部规则交付内容、定义变体/补丁、沙箱机制、声明式视图与工具能力。

截至 2026-12-29（`main` 基线）的仓库事实：

1. **统一贡献起点（L1/L2）**：`src/plugin_host/contributions.py` 已实现 `declared_contributions` 归一化与信任档推导；`src/content_modules/custom_kinds.py` 与 `kind_contracts.py` 已实现自定义 kind 契约与 `VariantSchema`（V1 单继承 `base`/`overrides`），但尚未支持跨包定义组合与显式 Patch。
2. **沙箱与视图（L3、L4 已合入）**：基于 [ADR-0019](0019-content-mechanics-sandbox.md) 的 WASM 四 hook 沙箱已合入 `main`；声明式视图（L4，[#1503](https://github.com/diceframe/diceframe/pull/1503)）也已合入 `main`。
3. **规则与宿主接缝**：`src/rulesets/` 已有内置 runtime 注册表与远程探针基础，但内部 Protocol 仍传递活对象（如 `instance`、`rule`、`rng`），不能直接作为跨进程 ABI；`src/engine/staged_transaction.py` 已提供单聚合隔离与版本栅栏。
4. **既有边界 ADR**：[ADR-0005](0005-composable-game-platform.md)（组合平台）、[ADR-0007](0007-runtime-state-ownership.md)（运行时状态归属）、[ADR-0011](0011-application-actions-and-agent-delegation.md)（应用动作与 Agent 委托）、[ADR-0013](0013-gameplay-packages.md)（玩法包独立轴）均保持有效。

当前缺口是：缺少一份**清晰、精炼、可作为近期切片（L5b / C4 / L5d1 最小版）共同准绳**的顶层扩展边界决策。

## Decision

### 1. 统一交付单位与三轴正交模型

继续使用 `.dfplugin` 与 `PluginHost` 生命周期管理所有扩展，**不再为每种新能力新增 `plugin_type`**。所有贡献沿三个正交维度描述：

| 维度 | 含义 | 硬约束 |
|---|---|---|
| **贡献能力 `kind`** | 表达交付何种能力（`content`、`definition_patch`、`mechanics`、`views` 等） | 由注册 descriptor 决定唯一 owner、校验器、支持状态（`supported` / `declared_only`）与默认权限 |
| **适用对象 `target`** | 表达作用于宿主还是具体规则集 runtime | 由 `(scope, runtime_id)` 划分组合空间；`minimum_runtime_version` 与布尔 capability 位作为当前 runtime 准入谓词。`compatible_rulesets` 仅作展示/筛选标签，不作依赖证明 |
| **信任级别 `trust`** | 表达隔离与权限等级（`static` / `sandbox` / `trusted-process`） | 由执行形式与权限自动推导最低档，包不可自我降级；声明损坏时 fail-safe 抬档或拒绝启用 |

旧 `plugin_type`、`contributes`、`ruleset_catalogs`、`adventure_packages` 留在归一化兼容边界，不散回正常业务逻辑。纯数据贡献不因同包携带代码贡献而获得执行权。

### 2. 确定性定义组合与显式 Patch 边界（L5b）

跨包内容扩展必须遵守可解释、可复现与 fail-closed 原则：

- **身份与命名空间**：定义身份为 `(source, kind, record_id)`；显示名、翻译文本和文件路径不是身份，locale 不得改变 canonical identity 或快照摘要。
- **复用现有原型模型**：自定义 kind 变体复用 V1 `base`/`overrides` 与 `VariantSchema`（单继承、最大链深 8、整字段覆盖、不 deep merge）。先完成原型物化，再应用 Patch；Patch 不会反向重算既有变体。
- **白名单显式 Patch**：只有声明了 `CompositionPolicy` 的 `supported` kind 允许被 `definition_patch` 修改；`declared_only` kind 一律拒绝，避免“Patch 成功但引擎不消费”的假支持。Patch 只允许修改白名单顶层字段，禁止任意文件覆盖、源码补丁、JSON Pointer 深层写入或按显示名定位。
- **确定性顺序与依赖证明**：组合顺序由 `requires.plugins` 硬依赖拓扑、显式优先级（宿主/对局覆盖优先于包建议值）与稳定身份 tie-break 共同决定，不依赖目录枚举顺序或哈希随机化。非 `optional` 跨包引用/Patch 必须通过 `requires.plugins` 声明硬依赖；`optional: true` 仅允许因“目标缺失”或“`expected` 版本/摘要不符”跳过，字段越权或校验失败不可跳过。
- **可复现快照**：纯组合器位于中立 `src/content_modules/`（零 `plugin_host`/`webui`/`rulesets` import，不写全局 `DEFAULT_REGISTRY`），产出确定性 `ResolvedContentSnapshot` 与 `snapshot_digest`，供后续 C4（原生法术等）与存档锁定复用。

### 3. 宿主权威、执行隔离与事务边界

无论扩展属于沙箱机制还是高信任进程，以下权威归属不可让渡：

- **宿主拥有**：用户/实体/包身份、席位角色与服务端权限鉴权、RNG 回执与派生流、并发版本栅栏、单聚合 staged transaction 提交、持久化、服务端按 viewer 裁剪后的投影传输。
- **扩展/规则 runtime 拥有**：自身声明的规则域计算、内容定义、合法动作提议与命名空间私有状态。
- **禁止活对象穿透与隐式提权**：跨边界只传版本化 DTO 与裁剪后的只读快照，不传活 `GameInstance`、私有 service 或 Python `rule/rng` 对象；扩展或 AI 均不能绕过 owning runtime 的正式命令/reducer 直接改写 canonical 数值。
- **事务诚实边界**：宿主仅承诺单聚合 staged atomic 与 owning store 内部事务；不承诺跨存储/外部服务的万能分布式事务。受管进程（`trusted-process`）明确不是 OS 沙箱，高信任能力必须显式授权确认。

### 4. 渐进演进与非破坏原则

- **闭集先行，按真实消费扩展**：近期代码线以 [ADR-0019](0019-content-mechanics-sandbox.md) 的 ABI v1 闭集（四 hook + 声明式 views）与 L5b 静态组合为稳定工作面，优先支持原生内容接入（如 C4 原生 `spell`）与最小存档锁定保护（基于 `snapshot_digest` 的缺包/变更只读拦截）。
- **防假支持**：任何未接入真实运行时消费链的贡献 kind 或字段，在宿主校验层必须显式拒绝，不得在公开作者文档中提前暴露。
- **独立专题后置**：以下议题待有真实外部规则集或复杂机制消费方后再另立专题 ADR 评审：
  1. 超过 ABI v1 四 hook 的多阶段规则程序引擎与有界事件级联；
  2. 完整外部规则集必须导出的二次扩展接点协议；
  3. 通用自动化、导入导出贡献族及席位角色 × 控制者的持久化重构；
  4. 隔离第三方 HTML/JS/CSS 视图桥、在线商店签名与下架治理。

## Alternatives Considered

| 方案 | 取舍原因 |
|---|---|
| 先把特定社区规则 fork 并入 main 再拆离 | 会将特例与合规风险带入核心底座，放弃 |
| 为新扩展能力不断新增 `plugin_type` | 混淆交付包装、适用对象与信任边界，破坏既有分类语义 |
| 允许任意文件覆盖或 JSON deep merge | 冲突不可解释、升级与回滚不可控，放弃 |
| 在当前阶段一次性冻结 P0–P7 与 E1–E7 全套协议 | 缺乏真实消费方验证，且大幅抬高实现与维护门槛，改为按需另立专题 ADR |
| 让 `declared_only` kind 直接支持 Patch | 会导致“安装和 Patch 成功但游戏运行不生效”的假支持，拒绝 |

## Consequences

### Benefits

- 顶层边界精炼清晰，便于尽快形成上游共识并指导 L5b、C4 与存档锁定的落地。
- 复用既有 `.dfplugin`、`KindContract`、`VariantSchema`、`requires.plugins` 与 `staged_transaction`，避免重复造轮子。
- 近期执行面保持闭集可控，降低跨模块回归与维护成本。

### Costs / Risks

- 外部规则集深度二次扩展、复杂多程序事件级联等高级场景需等后续专题 ADR 与切片补齐，短期内不能全部满足。
- 快照与依赖契约一旦进入存档锁定即产生长期兼容义务，因此具体持久化字段必须在对应切片中单独过迁移评审。

## Migration / Compatibility

- 本 ADR 仅记录架构决策，不直接改变线上 manifest、API 或存档格式。
- 所有新增 manifest 字段采用 additive 方式并在真实消费接线后开放；未声明新字段的旧包、旧对局保持原有行为不变。
- 涉及存档 schema、锁字段或迁移器的改动，在对应切片中按工程规则单独评审与验证。

## Validation

各实现切片须通过以下共性检查：

- **依赖与边界守卫**：`src/content_modules/` 不 import `plugin_host`、`webui`、`rulesets`；不污染全局 `DEFAULT_REGISTRY`；通过 `audit_architecture.py` 与 `architecture_fitness.py --check`。
- **确定性**：同一逻辑输入在不同目录枚举顺序与不同 `PYTHONHASHSEED` 子进程下产出逐字节一致的 `ResolvedContentSnapshot` 与 `snapshot_digest`。
- **防假支持**：未接线的贡献 kind/字段在 `validate_manifest_contributions` 与 `validate_module_package` 中被稳定诊断码拒绝。
- **权限与隔离**：包无法通过声明降低自身 `trust_tier`；客户端与扩展无法绕过服务端投影裁剪与命令鉴权。

## Supersedes / Superseded By

本提案修订 2026-11-08 / 2026-12-23 本地草稿，不推翻任何已 Accepted ADR。与 [ADR-0005](0005-composable-game-platform.md)、[ADR-0007](0007-runtime-state-ownership.md)、[ADR-0011](0011-application-actions-and-agent-delegation.md)、[ADR-0013](0013-gameplay-packages.md)、[ADR-0019](0019-content-mechanics-sandbox.md) 协同生效。
