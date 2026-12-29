# ADR-0019: 内容机制沙箱与作者扩展 ABI

- Status: Accepted (L1–L4 implemented; L5 pending)
- Date: 2026-12-23

> 本 ADR 记录设计决策并同步当前落实现状。对应的执行切片为内容包契约线 v0.3 的 L0–L5：L0 已交付设计定稿与执行器可行性实证；L1 贡献模型（`declared_contributions` 的 `mechanics` 结构校验与信任档/权限推断）、L2 作者自定义内容 kind（`src/content_modules/custom_kinds.py`）、L3 服务端 WASM 确定性沙箱与 Host ABI v1（`src/plugin_host/mechanics/`、`src/engine/modules/mechanics_state.py`、`src/engine/effect_vocab.py`、`src/webui/mechanics_gameplay.py`、`src/webui/mechanics_events.py`、`src/webui/services/mechanics_binding.py`，对外契约见 [MECHANICS_ABI_CN.md](../plugins/MECHANICS_ABI_CN.md) / [MECHANICS_ABI_EN.md](../plugins/MECHANICS_ABI_EN.md)）与 L4 声明式视图契约及 V3 只读投影（`src/plugin_host/views/`、`src/webui/services/view_projection.py`、`frontend-v3/src/features/views/`，对外契约见 [VIEWS_CONTRACT_CN.md](../plugins/VIEWS_CONTRACT_CN.md) / [VIEWS_CONTRACT_EN.md](../plugins/VIEWS_CONTRACT_EN.md)）均已落地；L5（生态化分发：包签名、人工审核、可撤回下架、状态 `migrate` 钩子与存档升级/缺包治理）尚未落地，相关条目仍为目标态。

## Context

内容包契约线 v0.2 把“引擎为每类内容建模字段与机制、作者填闭合词表”当作外部内容的主路径，结果是：

- 外部内容能落地的范围被引擎建模进度限制（5 类目录记录之外的法术/职业/物品机制只能当资料）；
- 引擎逐类建模具体商业规则内容，会让 DiceFrame 承担规则表达层的版权/合规风险；
- 统一 mod 贡献模型只在 [ADR-0014](0014-ruleset-mod-layers.md) 里以 `Proposed` 提出，没有落地位置让作者自定义 kind、携带机制或声明呈现。

v0.3 方向矫正（2026-12-23）：**内容如何建模、机制如何实现归包作者；引擎只规定机制以什么形式呈现、如何接入框架**（状态 / 事件 / RNG / 预算 / 版本 / 信任 / 校验）。

现有仓库事实（2026-12-23 基线，随 L1–L4 落地同步更新）：

- 插件框架是 mod 框架，但按宿主扩展点切成 8 类 supported `plugin_type`（`content-pack`、`theme`、`voice-pack`、`tool`、`provider`、`bot-extension`、`channel-adapter`、`ruleset-runtime`；另有 `import-export` 为 `reserved`）。`tool` / `provider` / `bot-extension` / `channel-adapter` 走插件 JSON-RPC over stdio（`PLUGIN_PROTOCOL_VERSION = 1`，单消息上限 256 KiB，默认超时 30 s）；`ruleset-runtime` 走 RuntimeProbe JSON-lines（`PROBE_PROTOCOL_VERSION = 1`，超时由 manifest `timeout_seconds` 声明、默认 5 s、上限 30 s，不是插件 JSON-RPC 协议）。两者都是受管进程，**不是 OS 沙箱**。
- `content-pack` 在 **catalog 模式**（`content_delivery_mode: catalog` / `content_profile: adventure-module`）保持静态：无 entrypoint、无脚本；缺省 delivery 的旧内容包仍可带 entrypoint 并按进程风险处理。L3 已将中立的 17 个 effect op 词表抽至 `src/engine/effect_vocab.py::EFFECT_OPS`（按 `neutral` / `ruleset` 划分作用域），`src/rulesets/bundle.py` 保留 `_FORBIDDEN_EXECUTION_KEYS` 并以 `ALLOWED_EFFECT_OPS` 别名引用同一真值。
- `src/content_modules/` 是规则中立层；`KindContractRegistry` 以 `(owner_runtime, kind)` 为键；已有导出物、诊断码与 conformance 机制（C0–C2/C1），并在 L2 新增 `src/content_modules/custom_kinds.py` 支持作者自定义内容 kind。
- WASM 运行时可选依赖（L3 落实现状）：`requirements.txt` 仍不包含 `wasmtime`；当前在 `requirements-dev.txt` 锁定 `wasmtime==51.0.0` 供测试与 CI 使用（运行期仍为可选依赖；尚未拆出独立 `requirements-mechanics.txt`，沿用 `requirements-embedding.txt` 可选依赖思路作为后续打包选项）。仅 `src/plugin_host/mechanics/runtime.py` 在函数内惰性导入 `wasmtime`，未安装时离线校验与静态内容包零影响，启用/启动/重启/执行 `mechanics` 贡献以 `mechanics_host_unavailable` 显式拒绝。
- L3（`src/plugin_host/mechanics/`、`src/engine/modules/mechanics_state.py`、`src/webui/mechanics_gameplay.py`、`src/webui/mechanics_events.py`、`src/webui/services/mechanics_binding.py` 与示例包 `plugins/examples/mechanics-demo/`）与 L4（`src/plugin_host/views/`、`src/webui/services/view_projection.py`、`frontend-v3/src/features/views/`）均已落地。
- L0 用 `wasmtime-py 51.0.0` 在 Windows 对合成 guest 做了 8 项实测（报告由维护者留档，不随仓库分发）：单次 `df_dispatch` p95 0.17 ms、冷实例化+调用 p95 0.27 ms；平凡调用 715 fuel；10M fuel 的无限循环 7.5 ms 内 trap；epoch 中断 0.23 ms 生效；100 次进程内 + 2 个新进程重放输出与 RNG 回执逐字节一致；未定义的 WASI import 在链接期被拒；store 内存上限对 `memory.grow` 生效（16 MiB 上限返回 -1，17 MiB 上限允许 257 页）；win_amd64 轮子 8.0 MB、manylinux1_x86_64 轮子 9.5 MB。同机受管子进程 JSON-RPC 常驻往返 p50 0.03 ms，但冷启动 p50 212 ms，且没有指令预算与内存隔离。

## Decision

### 1. 统一 mod 贡献模型下的 `mechanics` 贡献

沿用 [ADR-0014](0014-ruleset-mod-layers.md) §1：一个 `.dfplugin` 交付单位、多个能力贡献，按贡献分派 owner 校验器与信任级别。`mechanics` 是其中一种贡献，与静态 `content`、声明式 `views`、`adventures`、`ruleset-runtime` 并列；旧 `plugin_type` / `contributes` / `content_profile` 保持兼容解释，**不为作者机制新增 plugin_type**。纯内容不因复合包装获得执行权限。

信任三档（每档权限、审核、启用方式显式登记，不混称）。**现状与目标分开**：L1–L4 已落地贡献声明与自定义 kind、`mechanics` 确定性沙箱执行与启用确认、声明式 `views` 只读投影与 conformance；签名、人工审核、可撤回/下架与 `migrate` 钩子仍待 L5 落地，下表标注现状与目标切片：

| 档 | 典型 | 执行 | 权限/能力 | 安装/启用 | 审核 |
|---|---|---|---|---|---|
| static data | content-pack、自定义 kind 数据（L2）、声明式 `views`（L4） | 无代码（已实现） | 无 | 安装即校验（已实现） | 自动校验 + `views` conformance（已实现：C0–C2/C1、L2/L4） |
| sandbox | `mechanics` 贡献（WASM） | 服务端确定性沙箱 + 单次/聚合预算（**已实现：L3**，`src/plugin_host/mechanics/`） | 仅 ABI 白名单（v1：`rng`、`state`）；需 `mechanics.execute` 权限与 `sandbox` 风险档（**已实现：L1/L3**） | 安装可存；**启用需显式确认 `confirm_sandbox: true`**，缺 `wasmtime` 以 `mechanics_host_unavailable` 拒绝（**已实现：L3**） | 自动校验 + ABI/views conformance + 预算/超时（**已实现：L1/L3/L4**）；签名/人工审核/可撤回下架（**目标：L5**） |
| trusted process | `ruleset-runtime`、签名发行商包 | stdio 受管进程（现状已有 `ruleset-runtime`） | 显式声明 capabilities + OS 权限 | 现状只有 `ruleset-runtime` 的 `ruleset.execute` 权限；**签名（目标 L5）** | **人工审核 + 可撤回/下架（目标 L5，现状未实现）** |

- **机密性假设**：沙箱约束的是**能力**（无 I/O、无时钟、有预算），不是**机密性**。canonical 快照作为只读输入传给 guest 时，L3 默认按调用主体（actor / viewer）裁剪后再传入；启用确认必须写明：**启用 sandbox 贡献即信任作者代码可见传入快照中的 canonical 状态**。输出可见性仍由服务端按 `owner|gm|player` 裁剪。

### 2. 执行器选型：WASM（wasmtime-py）作主候选，受管进程作降级备选

- 作者机制以 **WASM core module** 交付，经 `wasmtime-py` 宿主执行；无 WASI，无文件/网络/环境变量/子进程/线程/时钟 import；实例只暴露白名单宿主函数。
- `wasmtime-py` 是**可选依赖**（设计目标为独立 `requirements-mechanics.txt` 锁定版本范围与平台轮子；当前 L3 落地将其以 `wasmtime==51.0.0` 锁在 `requirements-dev.txt` 供测试与 CI，未进入 `requirements.txt` 基础依赖）；未安装时含 `mechanics` 贡献的包仍可做结构校验，但**启用/启动/重启/执行**该贡献被显式拒绝（`mechanics_host_unavailable`），静态内容包零影响，也不默认启用任何执行能力。
- 作者语言不设限，优先 TypeScript/AssemblyScript（→WASM），Rust 次之；引擎只规定二进制与 ABI。
- 若后续平台/供应链评审否决该二进制依赖，则降级为受管进程执行器，并在本 ADR 修订中如实下调承诺（无指令级预算、无内存隔离、超时靠杀进程；确定性仅靠无时钟 + RNG 回执 + 禁止外部状态约束）。

### 3. Host ABI v1（规范口径）

1. **编码**：canonical JSON（UTF-8、排序键、紧凑分隔符、`ensure_ascii=False`、无尾换行）；只允许整数（±(2^53−1)）、字符串、布尔、null、数组、对象；禁止浮点与 `NaN`/`Infinity`；键按码点排序；字符串合法 UTF-8、无孤立代理项。
2. **导出与上限**：guest 导出 `memory`、`df_alloc`、`df_free`、`df_dispatch`；宿主写入请求字节、调用 `df_dispatch`、读取响应。默认上限：输入 256 KiB、输出 1 MiB、线性内存 16 MiB、单次 fuel 10,000,000、单次墙钟 250 ms；manifest 只能调低，宿主钳制。
3. **hooks（闭集）**：`derive`（纯函数，只进投影，不改 canonical 状态）、`available_actions`（返回动作 + `intent_schema` + view-model）、`resolve`（staged transaction，按 `action_id` 幂等，重复请求返回已记录结果）、`on_event`（引擎事件闭集；v1 不级联，机制 effects 触发的引擎事件不再回调机制）。未知 hook 名拒绝。
4. **状态两层**：canonical state 由引擎拥有，作为只读快照传入 guest，只能经 effect envelope 提议变更；pack 私有 state 为不透明 JSON，按 scope 分片（v1：`game`、`actor:<entity_id>`），**整值替换**（无 patch/delete 语法），每 scope ≤ 64 KiB、每包每局 ≤ 256 KiB，带 `state_schema_version` 与 sha256 摘要，进存档与快照摘要。存档复用既有 `modules` 模块槽（[ADR-0007](0007-runtime-state-ownership.md)），不新增顶层存档字段；L3 落地前须过迁移评审。
5. **宿主 import 白名单（v1）**：唯一命名空间 `df`，只暴露 `df.rng_i32(stream, sides)`；宿主按 `(action_id, stream)` 记账 RNG 回执，重放按回执核对参数与次数，不一致或超额即 `mechanics_rng_mismatch` fail closed。逻辑时间（`round`/`turn_index`/`action_id`/`actor`）由请求上下文传入，不提供时钟 import。任何其它 import（含 `wasi_snapshot_preview1.*`）在链接期失败。
6. **Effect envelope（闭集）**：`op` 直接引用 `src/rulesets/bundle.py::ALLOWED_EFFECT_OPS` 为唯一真值；L3 只启用其中子集并导出支持矩阵，未启用 op 返回 `mechanics_effect_unsupported`。宿主校验 op、参数、target 归属与可见性、数值范围与资源不变量；任一 effect 非法则整批拒绝、零部分生效；单次调用最多 64 条 effect。作者不能自定义 op 名。**词表归属**：当前 `ALLOWED_EFFECT_OPS` 位于规则集层且含 `set_concentration`、`grant_action`、`grant_reaction`、`force_save` 等 dnd2024 形状概念，与 §3.11 规则中立有张力；L3 前把中立 op 词表移到中立 owner（`bundle.py` 反向引用同一词表），op 由绑定的 owning runtime 解释并按 runtime 导出启用矩阵，宿主只按该矩阵校验。
7. **错误与诊断码**：guest 错误 `{"ok": false, "error": {"code": "^[a-z][a-z0-9_]{2,63}$", "message_key"?: ...}}`，文本由包 locale 提供且只按纯文本渲染；宿主侧预留 18 个 **L3 运行时** snake_case 诊断码（`mechanics_unsupported_api_version`、`mechanics_unknown_hook`、`mechanics_unknown_capability`、`mechanics_entry_missing`、`mechanics_digest_mismatch`、`mechanics_host_unavailable`、`mechanics_import_forbidden`、`mechanics_payload_invalid`、`mechanics_payload_too_large`、`mechanics_payload_float_forbidden`、`mechanics_fuel_exhausted`、`mechanics_timeout`、`mechanics_guest_error`、`mechanics_rng_mismatch`、`mechanics_effect_unsupported`、`mechanics_effect_rejected`、`mechanics_state_too_large`、`mechanics_state_version_mismatch`），L3 登记进既有诊断码表并沿用 AST 守卫。**L1（#1383）的模块校验 blocker 属于 `module_validation` 命名空间，是另一族**：`mechanics_entry_missing`、`mechanics_entry_invalid`、`mechanics_entry_unreadable`、`mechanics_digest_invalid`、`mechanics_digest_mismatch`、`mechanics_unsupported_api_version`、`mechanics_hooks_invalid`、`mechanics_unknown_hook`、`mechanics_unknown_capability`、`mechanics_state_schema_version_invalid`、`mechanics_limit_invalid`、`mechanics_limit_out_of_range:<field>`、`mechanics_permission_required`、`contributions_invalid`、`contributions_empty`、`contributions_plugin_type_unsupported:<plugin_type>`、`contribution_kind_unknown`、`contribution_kind_unsupported`、`contribution_kind_incompatible`、`contribution_id_invalid`、`contribution_id_reserved`、`contribution_id_duplicate`、`contribution_field_unknown:<kind>.<field>`、`manifest_key_typo_suspected:<key>`；两族共享的码名保持同义，不合并词表。调用失败 = 该 intent 失败，staged transaction 回滚，无部分状态；超时/fuel 耗尽按可重试错误返回，不静默重试、不盲目重骰。
8. **清单与版本协商**：manifest 顶层 `declared_contributions` 数组中 `kind: "mechanics"` 的条目为闭集 `{kind, contribution_id, entry, sha256, api_version: 1, hooks, capabilities, state_schema_version, limits?}`（顶层 `mechanics` 键不生效，只触发 `manifest_key_typo_suspected:mechanics` 警告）；`capabilities` v1 闭集 `{rng, state}`；未知字段/hook/capability、`api_version != 1`、`sha256` 不匹配、`entry` 缺失/越界/大小写不符/不可读一律拒绝。只加可选字段/新 hook/新 capability 不升主版本；破坏性变更升 `api_version: 2`。`state_schema_version` 不匹配在 v1 显式拒绝（`mechanics_state_version_mismatch`）；`migrate` hook 名保留但 v1 不启用（L5 再开）。
9. **呈现契约边界**：作者只输出声明式 view-model 到固定组件词表（v1 草案：`text`、`rich_text`、`number`、`meter`、`list`、`table`、`card`、`badge`、`button`、`select`、`dice_roll`）与标准表面（`character_sheet_block`、`item_card`、`spell_card`、`monster_card`、`action_bar`、`ledger_card`、`choice_dialog`、`compendium_entry`）；无 HTML/JS/CSS；i18n 走包 locale key；可见性 `owner|gm|player` 由服务端投影裁剪；按钮只能绑定已声明动作/intent，服务端再鉴权；未知组件在校验期拒绝。包代码永不在浏览器运行；[ADR-0014](0014-ruleset-mod-layers.md) §5 的高级隔离 UI 仍后置（L4 实现声明式部分）。
10. **执行位置与投影**：机制只在服务端执行；客户端与 AI GM 只拿服务端投影与合法动作，走同一 intent，不设旁路。
11. **版权与示例红线**：官方示例、fixtures、模板、文档只用 SRD、合成或原创内容；不提供第一方侵权内容、不写针对具体商业书的建模/导入配方；保留投诉下架与审核机制。ABI 保持通用、规则中立，不内置具体规则集语义。

### 4. L0 评审确认的默认口径（原开放问题 Q1–Q6）

- 接受 `wasmtime-py` 作为可选二进制依赖（spike go；L3 前在 Linux CI 复核）。
- 作者 SDK 首发语言：AssemblyScript 优先，Rust 次之。
- `derive` 只允许投影，不影响引擎检定；需要影响结算时必须走 effect / 规则选项。
- canonical 快照 v1 采用规则集适配器投影的全量快照；按 hook 最小投影留待 L3 场景基准后再评估。单次输入默认上限 256 KiB 与全量快照可能冲突：L3 前实测真实存档体积，再决定放宽上限或按 hook 裁剪投影（见 Costs / Risks）。
- pack 私有 state 的 scope v1 仅 `game` 与 `actor:<entity_id>`；`item:` / `scene:` 留待后续 minor 扩展。
- 机制在 intent 接受时同步执行（处于 staged transaction 内），按 `action_id` 幂等；回合结算批次执行留待后续评估。

## Alternatives Considered

| 方案 | 取舍 |
|---|---|
| 继续由引擎逐类建模外部规则内容（v0.2 路径） | 覆盖受引擎建模进度限制，且引擎替具体规则书做表达会承担法律风险；v0.3 已放弃为主路径 |
| 直接在宿主进程 import 作者 Python/JS | 可直接接触宿主内存与私有服务，失去故障与权限边界；不采用 |
| 受管子进程作为主执行器 | 常驻往返快（p50 0.03 ms），但冷启动 ~212 ms、无指令预算/内存隔离、崩溃与超时语义弱；保留为 trusted process 档与降级备选 |
| 纯 Python WASM 解释器（如 pywasm） | 性能与覆盖面不足以承载不受信作者代码；不采用 |
| CBOR / MessagePack 作为 ABI 编码 | 新增编码依赖与作者工具链负担；canonical JSON 已可确定重放 |
| ABI 允许浮点 | `-0.0`、NaN、精度与跨 SDK 表示不确定，破坏重放确定性；禁止 |
| 作者自定义 effect op 名 | 引擎无法校验语义与资源不变量；v1 闭集，新 op 走引擎注册表扩展 |
| pack 私有 state 用 JSON Merge Patch | 语义与预算难控；整值替换更易校验与摘要 |
| 作者直接改前端组件/注入 HTML | 破坏可见性与权限边界；呈现走声明式 view-model |

## Consequences

### Benefits

- 作者可以自定义建模（L2）并实现机制（L3），外部内容不再等引擎逐类建模；引擎保持规则中立，降低规则表达层的法律暴露。
- 机制在确定性沙箱内执行，预算、内存、RNG 回执、staged transaction 与幂等键使多人、存档、重放与 AI GM 走同一权威路径。
- 静态内容包、旧插件类型与现有行为零变化；机制能力显式声明、显式启用、按贡献定信任档。

### Costs / Risks

- **二进制依赖**：`wasmtime-py` 携带原生库（win_amd64 轮子 8.0 MB、manylinux1 9.5 MB），需跟进 CVE、平台轮子与哈希锁定；PyPI 同时存在 `py3-none-any` 轮子，安装/锁定应固定平台轮子并校验哈希。未装时机制包显式拒绝。
- **作者门槛**：作者需要 WASM 工具链与 SDK；L3 提供模板与 AssemblyScript SDK，L0 不做 IDE/调试器。
- **确定性陷阱**：浮点、map 顺序、哈希随机化、内存增长；靠 ABI 禁浮点、canonical JSON、fuel、无时钟/无 I/O 与回执重放约束，L3 用 conformance 夹具钉住。
- **存档与迁移**：pack 私有 state 复用 `modules` 槽仍可能触达存档 schema 变化，L3 前须单独过迁移评审；v1 不做迁移钩子。
- **性能与预算**：spike 只测单次调用；L3 需场景级基准（一场战斗/一次建卡）再定默认预算。
- **输入上限与全量快照**：单次输入默认上限 256 KiB 与「全量快照」可能打架（多人长战役、大战斗的 canonical 状态很可能超过 256 KiB，直接落到 `mechanics_payload_too_large`）；L3 前先量实际存档体积，再决定放宽上限或按 hook 裁剪投影。
- **聚合预算缺失**：v1 预算只有单次（fuel / 墙钟），没有每回合或每 intent 的聚合上限；多 hook × 多贡献可在单次都合规时放大总开销，L3 补聚合预算。
- **机密性假设**：沙箱只约束能力、不约束机密性；v1 全量快照下未经人工审核的 sandbox 代码可读取传入的全部 canonical 状态，因此 L3 默认按调用主体裁剪快照，并在启用确认中写明该信任假设（见 §1）。
- **effect 词表归属**：`ALLOWED_EFFECT_OPS` 现位于规则集层，L3 前需移到中立 owner 并由 owning runtime 解释（见 §3.6）。
- **信任档现状与目标**：签名、人工审核、可撤回/下架、启用确认在 L1 都未实现；见 §1 表，L3–L5 逐项落地。
- **版权双刃**：通用机制能力可被用于任意规则内容；以中立 ABI、官方示例仅合成/原创、无针对性配方与下架机制为边界。

### Migration / Compatibility

- L1–L4 已按本决策在对应切片落地；历史设计决策口径保留于上文，当前生效对外契约见 [MECHANICS_ABI_CN.md](../plugins/MECHANICS_ABI_CN.md) 与 [VIEWS_CONTRACT_CN.md](../plugins/VIEWS_CONTRACT_CN.md)。
- L1 对 manifest 是 additive（旧 `plugin_type` / `contributes` / `content_profile` / `ruleset_catalogs` / `adventure_packages` 兼容解释）；L3 复用既有 `modules["mechanics"]` 惰性槽（旧存档缺槽即空状态，不新增顶层存档字段、不升存档主版本），并由 `src/engine/modules/mechanics_state.py` 经 `module_hooks` 保证回合提交/中止/回退/重开一致性；未安装可选依赖或未启用机制的部署保持现状。

## Validation

- **L0 已完成**：合成 guest 的 8 项实测（延迟、内存、fuel、epoch 中断、确定性重放、禁用 import、超限输入输出与内存上限、宿主回调开销）全部达到任务书通过线，结论 go；受管进程往返作为对照记录。spike 代码只留在独立分支，不合并、不加仓库依赖。
- **L1 已完成**：旧包全量回归；同包多贡献（`declared_contributions`）可声明、分别校验与记权限；`plugin_type` 未新增。
- **L2 已完成**：`src/content_modules/custom_kinds.py` 支持合成包定义新 kind + 记录，安装→校验→展示闭环；未知字段/坏引用按稳定码拒绝。
- **L3 已完成**：`src/plugin_host/mechanics/`、`src/engine/modules/mechanics_state.py`、`src/engine/effect_vocab.py` 与 `src/webui/mechanics_*` 落地；合成包 `plugins/examples/mechanics-demo/` 覆盖 `derive` / `available_actions` / `resolve` / `on_event` 四个 hook 并在真实结算中生效；同种子重放与 RNG 回执逐字节一致；越权/超预算/未知 API/缺 `wasmtime` 显式拒绝；旧战斗零回归；场景级性能基准脚本 `scripts/bench_mechanics_scene.py` 已落地并回填聚合预算默认值。
- **L4 已完成**：`src/plugin_host/views/`、`src/webui/services/view_projection.py` 与 `frontend-v3/src/features/views/` 落地 11 组件词表与 8 标准表面、`GET /api/modules/{module_id}/views` 与 `GET /api/games/{game_key}/views` 只读投影、不改前端即可呈现自定义卡/面板/选择，并通过 `scripts/content_contract.py`（`describe-views` / `views-conformance`）及 XSS/可见性/动作越权拒绝用例验证。
- **L5 待落地**：冒险包与规则运行时生态对齐；包签名、人工审核、可撤回下架；`migrate` 钩子与存档升级/缺包路径确定。

## Supersedes / Superseded By

无。本 ADR 细化 [ADR-0014](0014-ruleset-mod-layers.md)（贡献模型与外部运行时事务边界）与 [ADR-0013](0013-gameplay-packages.md)（玩法/内容边界）；遵循 [ADR-0007](0007-runtime-state-ownership.md)（状态归属）、[ADR-0011](0011-application-actions-and-agent-delegation.md)（动作委托与授权）、[ADR-0015](0015-backend-localization-contract.md)（本地化边界）。ADR-0014 保持 `Proposed`，其高级隔离 UI 与商店分发条款仍待后续切片验证。
