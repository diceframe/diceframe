# Plugin 扩展路径

本文用于快速判断“一个新能力应该接在哪里”。完整的发布、商店和审核规则仍以 [DiceFrame Content 插件开发指南](https://github.com/diceframe/diceframe-content/blob/main/docs/zh/plugin-development.md) 为准。

所有插件都从 `plugin.json` 开始。`schema_version`、`id`、`name`、`version` 和 `plugin_type` 是核心身份；由宿主先校验 manifest、权限和运行时 descriptor，再将数据交给应用。不要把 TypedDict 当作运行时校验。

## A. Content Pack

1. 使用 `plugin_type: "content-pack"`，新包优先使用 `content_schema_version: 2` 和 typed locale。
2. 在 `contributes` 中声明 rules、world templates、characters、NPC、items、spells、classes 或 maps 的相对路径。
3. canonical ID 与显示名分离；Locale 只翻译展示字段，不改 identity 和 mechanics。
4. 规则货币结构用 `currency_system`（`schema_version: 2`）声明：`base_unit` 是 canonical 整数的计数单位（rate 必须为 1），`display_unit` 是默认展示单位，units 的 rate 为正整数。加载/安装时经 `RuleBundleLoader` → `validate_currency_system` 校验，非法声明直接失败；只有 `currency` 名称的旧规则按 legacy rate=1 兼容，不按名称猜单位。示例见 `plugins/examples/starter-content-v2/content/rules/moonlight.json`。
5. 参考 `plugins/examples/starter-content-v2/`，并为内容校验、locale fallback 和重复 ID 行为添加测试。
6. 封面（可选）：manifest 写 `cover: "assets/cover.webp"`，只接受包内 `assets/` 下的 webp/png/jpg，不超过 512 KB、短边 ≥ 360；校验器会用 Pillow 检查可解码性与尺寸。封面随包分发，安装后由本机接口读取，不涉及任何第三方地址。
7. 仓库格式（flat）导出会自动附带 `LICENSE` 与 manifest 的 `license` 字段（默认 CC BY-NC 4.0）：索引的自动检查要求仓库根目录存在许可证，作者替换该文件即可换成别的许可。
8. 内容语言（可选但建议）：manifest 写 `supported_locales: ["zh-CN", "en"]`，用 BCP-47 标签声明这个包里的世界/资料册/模组能用哪些语言阅读。商店按它展示语言徽章并支持按语言筛选；不写时商店只能显示「未标注」，也不会去猜。它和 `default_locale` 不同：`default_locale` 是包内主文本语言，`supported_locales` 是这个包**能被读懂**的语言集合。引擎自身只在 zh-CN/en/ja/de/ru 上做语义解析，但内容可以用任何语言编写。
9. 可直接使用 WebUI **内容 → 创作工坊** 的图形化工作台完成搭建、校验、试玩与 `.dfplugin` 导出；手工在仓库中开发时，打包前运行：

```bash
python scripts/validate_content_module.py path/to/plugin --json
python scripts/package_plugin.py path/to/plugin
python scripts/validate_content_module.py dist/plugins/plugin-id-1.0.0.dfplugin --json
```

最后一条按安装时同一套规则解压并校验打好的包（大小、路径、顶层目录名与插件 ID 一致），报告的 `package` 字段给出 sha256、版本，以及包里有没有 LICENSE 和 README。加 `--extract-to 目录` 会在校验通过后把模组目录复制出来。

10. 机器可读的**顶层形状**索引位于 `docs/rulesets/dnd2024/content_pack/schema/`（`index.json` 与 6 份 `<kind>.schema.json`），可用 `python scripts/content_contract.py describe-schema [kind]` 离线查看，改描述符后用 `describe-schema --write` 重新生成；`python scripts/content_contract.py conformance` 运行契约用例。它只约束顶层键、必填与枚举（`properties` 里的 `{}` 表示嵌套值不受该文件约束），不等同于完整记录校验——嵌套机制由运行时校验器与 conformance fixtures 判定；monster 与 npc_statblock 的 `base`/`overrides` 变体走单独的最小形状分支。当前 `supported` 为 monster、npc_statblock、item、encounter_profile、event_table、spell 共 6 类；`declared_only` 的 class 等仍只是词表占位、尚未被引擎消费。与 `item` 一样，`spell` 保留现有 lore-entry 导入路由（仍写入 lorebook），原生 `spell` catalog 记录与 lore-entry 是两套并行 authority。
11. 统一 `declared_contributions`（additive）：`content-pack` 可在 manifest 用 `declared_contributions` 数组显式声明能力贡献（键名刻意区别于旧的 `contributes` 内容路径映射；顶层误写成 `contributions` / `contribution` / `mechanics` 等近似键会给 `manifest_key_typo_suspected:<key>` 警告，不阻断安装），每项带 `kind` 与 `contribution_id`（`^[a-z][a-z0-9_-]{1,63}$`、同包唯一、不得以保留前缀 `legacy-` 开头）。当前只开放 `kind: "mechanics"`（作者机制声明：`entry`、`sha256`、`api_version: 1`、`hooks`（`derive`/`available_actions`/`resolve`/`on_event`）、`capabilities`（`rng`/`state`）、`state_schema_version`、可选 `limits`），并且需要有效权限包含 `mechanics.execute`。带显式 `mechanics` 的包按 `sandbox` 信任档处理、更新策略为 `notify`（不自动更新）：声明通过后由服务端 WASM 沙箱执行（见第 13 条），启用需要显式确认，且宿主需要可选的 `wasmtime` 运行时。`kind: "views"` 已支持（声明式呈现契约，见 `VIEWS_CONTRACT_CN.md`）：`templates` 与 `views` 绑定到固定组件词表与标准表面，`static` 信任档、无执行权限，包代码不进浏览器。注意 8 个 `VIEW_SURFACES` 词表中只有 `character_sheet_block`、`action_bar`、`ledger_card`、`choice_dialog` 在对局前端有宿主挂载；`game_views` 的每条表面结果用 `in_game_mounted` 如实标注是否对局内挂载（其余 4 个为 `false`，仅在模组详情预览可用）。贡献 `owner` 统一为单数领域名（`content_module`、`adventure`、`theme`、`voice`、`tool`、`provider`、`bot`、`channel`、`ruleset_runtime`、`mechanics`、`view`）。旧 `plugin_type` / `contributes` / `content_profile` 等字段保持兼容，并以隐式贡献列出（`source: "implicit"`；显式条目为 `source: "explicit"`）；校验报告与插件详情新增 `contributions` 与 `trust_tier` 字段，插件详情的显式贡献列在 `declared_contributions`。
12. 自定义内容 kind（L2，additive）：`content-pack` 可在 `declared_contributions` 中声明 `kind: "content"`，由作者自定义 kind 名与记录顶层形状（`content_kind`、`record_id_field`、`keys`、`required_keys`、`enums`、`ref_fields`、`directory`；`schema_version` 默认为 1，保留键 `base`/`overrides`/`kind` 不可作字段名）。每个 `content` 贡献对应一个包内数据目录，目录里每个 `*.json` 文件是一条 JSON 对象记录（id 取 `record_id_field`），记录只保留声明的 `keys`；`ref_fields` 声明的字段按 ContentRef 校验，可引用内置 `CONTENT_KINDS` 或**本包**声明的自定义 kind，不能引用其它包的未知 kind。当前只做声明/记录的结构校验与只读读取（`/api/modules/{id}/resources`），**不执行任何机制、不支持变体/覆写或跨包合并、前端不渲染自定义 kind**；`python scripts/content_contract.py describe-schema --module <目录> [kind]` 可输出该包自定义 kind 的顶层形状。限制：单记录 ≤ 256 KiB、单 kind ≤ 1000 条、`keys` ≤ 64、每个枚举 ≤ 32 个值（每值 ≤ 64 字符）、`ref_fields` ≤ 8。上述“不支持变体”仅指未声明扩展字段的纯 L2 条目；自定义变体与 Patch 见第 14–15 条。
13. 沙箱机制贡献（`kind: "mechanics"`，additive）：`content-pack` 可在 `declared_contributions` 中声明 `mechanics` 贡献，由服务端 WASM 沙箱在 `derive`、`available_actions`、`resolve`、`on_event` 四个 hook 中执行作者机制；需要 `mechanics.execute` 权限与带有效 `sha256` 的 `.wasm` 入口，风险档为 `sandbox`、更新策略为 `notify`（不自动更新），启用需显式 `confirm_sandbox: true`（缺确认返回 `mechanics_enable_confirmation_required`），缺少可选依赖 `wasmtime` 时拒绝启用与执行（`mechanics_host_unavailable`）。guest 只能看到按 hook 与视角裁剪的快照与自身 pack state，没有网络、文件与时钟，随机数只经 `df.rng_i32` 且记账可重放；effect 按所属规则集的启用子集整批原子应用（v1 在 dnd2024 启用 7 个中性 op）；只读 hook 只提供 additive 的 `mechanics_derived`/`mechanics_actions` 投影，不写存档。**v1 运行时绑定范围**：沙箱 `mechanics` 目前仅为 `core:dnd2024` 绑定机制运行时（`mechanics_binding` 只对 `core:dnd2024` 返回绑定对象）；其它规则集声明 `mechanics` 可通过结构校验，但在对局内不会执行沙箱 hook、也不会产出机制动作或效果，请勿据此假定已支持 CoC 或外部规则集。对局 `action_bar` 直出：当 `available_actions` 有 offered 动作、动作未自带 `view` 模板且该视图未渲染过对应 `view_id` 时，`game_views` 的 `action_bar` 表面会自动合成标准声明式面板——仅 `intent_schema.required` 为空的动作生成一键 `button`（`action` 为 `{"type": "mechanics.action", "action": <offered id>, "params": {}}`，幂等 `action_id` 由前端宿主生成），有必填参数的动作只显示名称文本、绝不伪造 `target` 等参数值；所有合成按钮同样经过服务端 `authorize_action`（须在 `offered` 中且 `admit_ok=True`）过滤。完整契约见 `docs/plugins/MECHANICS_ABI_CN.md`，全合成示例见 `plugins/examples/mechanics-demo/`（WAT 源与 `mechanics/build.py` 可重建并核对摘要），一致性测试见 `tests/test_plugin_mechanics_conformance.py`。
14. 定义变体与 `definition_patch`（L5b2，additive，仅 `content-pack`）：自定义 `content` 条目可额外声明 `variant`（如 `allowed_keys`、`override_keys`）与 `composition`（`patch_fields`、`patch_operations`，可选 `target`）扩展块，记录以 `base` + `overrides` 派生新记录；变体先展开成完整记录，再应用 Patch。包内或跨包修改已有定义用 `kind: "definition_patch"` 条目（`target`、`patches`），每条 Patch 含 `patch_id`、`target_ref`（`source_kind`/`source_id`/`kind`/`id`）、`operations` 和必填 `expected`（`schema_version` 或 `digest`）。只支持 `set`、`unset`、`append_unique`、`remove_value` 四种顶层操作，不做嵌套 deep merge；宿主按依赖拓扑与优先级顺序应用 Patch，各 kind 实际可用的字段与操作还受其 `CompositionPolicy`（内置 6 类 `supported` kind 或自定义 kind 的 `composition`）限制。可 Patch 的内置 kind 为 `monster`、`npc_statblock`、`item`、`encounter_profile`、`event_table`、`spell` 6 类 `supported` kind，以及声明了 `composition` 的自定义 kind。原生 `spell` 记录有 17 个字段（14 个 SRD 行字段，其中 `material_text` 可选，加 `name`、`description`、`effect`；14 个必填键含 `name` 与布尔 `ritual`/`concentration`，`class_refs` 元素须为 `class:<id>` 形式），其中 `effect` 可选且为完整战斗自动化效果对象：Patch 对 `effect` 只做 `set`/`unset` 整块替换或移除（不支持 `effect` 内部局部 Patch），`unset effect` 会把该法术退回未自动化，而 `unset` 必填字段会被拒绝；`spell` 首版 `base_allowed=False`（无 `variant` 变体），新增原生法术须通过 `ruleset_catalogs` 目录提供 `"kind": "spell"` 记录（自定义 `content` 不允许声明 `content_kind: "spell"`，第三方 `source_ref` 用包内标识而非 `srd-5.2.1:p...`）。
15. Patch 安装硬闸门、运行时消费与容错：跨包非 `optional` Patch 必须在 `requires.plugins` 声明目标包及 `minimum_version`；未声明、版本不符或目标包未启用会在 preview 与安装事务中以相同 blockers 拒绝。缺 `expected`、目标记录缺失或字段越权同样拒绝安装；`optional: true` 的跨包 Patch 在目标缺失时可跳过并列入 `definition_composition.excluded_optional_patches`（显式声明了 `requires.plugins` 时版本仍须匹配）。preview 的 `definition_composition` 字段与离线脚本 `validate_content_module.py --json` 报告共用同一字段（纯 L2 包为 `{}`）。启用后，DND 前 5 类内置 `supported` kind 的 Patch 结果进入 `Dnd2024Runtime.content_catalog` 与 `WebAPI.module_catalog`：对 `core:srd` 的 Patch 替换默认内置源并保持在查找链末尾（`adventure-local → owning module → other modules → core:srd`），自定义 kind 不混入 DND 内置 catalog。`spell` 的新增与 Patch 通过派生只读 bundle 视图进入法术选择、建卡选项与战斗/探索引擎的 `spell_catalog`、`spell_descriptions` 与 `spell_effects`，不修改磁盘上的 SRD 文件，也不放宽纯 `load_bundle` 的 339 条、`srd-5.2.1:p` 前缀与 `labels`/`descriptions` 精确覆盖自检；无 `instance` 的建卡、升级、角色卡规范化入口读取全局已启用包视图（`other modules` 按 `module:<id>` 字典序 → `core:srd`）；带 `instance` 的对局内战斗、探索、休息与法术准备入口将绑定冒险所属模组（`owning module`）排在最前（adventure-local 法术不在首版范围）。当多个启用包提供相同裸 `spell:<id>` 时，角色在建卡、升级、补齐或休息新选第三方（非 `core:srd`）法术时会在规范角色数据 `spell_sources` 中记录其来源标签（如 `module:aa-custom`；纯 SRD 角色不写入该键以保持存档兼容）：后续在任意对局（含绑定另一同名包的对局）、战斗施法/扣槽、休息准备与重载读档中，该角色的该法术始终按其绑定的来源与对应 `spell_effects` 解析，不会被另一同名包静默覆盖或错扣法术位；若所绑定的来源包被停用或卸载，该法术按 fail-closed 拒绝施放与重建（标记 `spell_source_unavailable`），不会回退套用其它同名包的定义，重新启用原包后恢复可用。组合后的 `monster`（新增与 Patch）同样经该派生只读 bundle 同步到 `monster_catalog` 实体条目：同一对局上 `DndContentCatalog`、`monster_records(bundle)`、`EncounterPricing`、场景视图与战斗引擎 `bundle` 读到一致 HP/数值，`ref` 引用预设与 SRD `creature` 引用预设均按该快照展开。`item` 在派生 bundle 中的映射仅限名称与描述元数据：仅当组合记录**显式声明 `ruleset_item_ref`**（去掉 `item:` 前缀）且该 id 已存在于底本 `entities["item"]` 时，才按优先级将首个命中来源的非空且显式修改的 `name`/`description` 覆写到派生行；未声明 `ruleset_item_ref` 的纯奖励包装记录即使 `item_id` 与内置装备重名也不会改写内置装备，也不会在 `entities["item"]` 生成假装备行（只留在 `DndContentCatalog` 奖励引用链），`item` 契约没有 AC/伤害字段，因此不支持用 `item` Patch 改护甲或武器伤害数值。若磁盘文件被改动导致运行时严格组合或交叉校验失败，宿主记录 warning 并整批回退到原无 Patch catalog 加默认内置源（法术、怪物与物品 bundle 视图一起回退纯 SRD bundle）；停用或卸载 Patch 包立即恢复原始值，源包磁盘 JSON 不被改写。对局内 `game_views` 渲染自定义 `content` kind 的 `pack:<id>:<kind>` 目标视图时，读取 L5b 组合后的自定义 kind 记录（含 variant 展开与跨包 Patch 结果，按声明的 `record_id_field` 对齐键）；若该对局组合走快路径或失败回退则读原始单包记录。注意 `ModuleResources`（`/api/modules/{id}/resources`）与模组详情页 `module_views` 仍只读单个包原始内容，不返回跨包合并结果。
16. 版本区间与按 kind schema 版本（C3，additive）：manifest 可选 `kind_schema_versions` 对象声明本包记录所针对的 per-kind 契约版本（如 `{"monster": 1}`；最多 32 个键，键须匹配 `^[a-z][a-z0-9_]{0,63}$`，值为正整数）。未声明的 kind 按宿主当前契约版本处理，不需要全包捆绑升版。声明的内置 kind 必须是目标规则运行时（`requires.rulesets[0].id` 或默认 runtime）已 `supported` 且宿主契约 `schema_version` 等于该声明值的 kind；`declared_only` kind（如 `class`）、未知 kind 或不匹配的版本分别给 `kind_schema_version_kind_unsupported:<kind>`、`kind_schema_version_kind_unknown:<kind>`、`kind_schema_version_unsupported:<kind>:<ver>` blocker。若引用本包 `kind: "content"` 自定义 kind，值必须等于该贡献的 `schema_version`，否则报 `kind_schema_version_conflict:<kind>`。`requires.rulesets` 条目支持可选 `maximum_version`（正整数、闭区间上界、必须 ≥ `minimum_version`）：`{"id": "core:dnd2024", "minimum_version": 1, "maximum_version": 1}` 只接受 runtime 版本 1。未写 `maximum_version` 的旧条目读法与规范化结果完全不变（`minimum_version` 仍在），`minimum_version` 省略时默认 1；runtime 缺失或低于下界仍给 `ruleset_runtime_missing:<id>>=<min>`，满足下界但高于上界给 `ruleset_runtime_version_above_maximum:<id><=<max>`。`compatible_rulesets` 仍只是规则归属标签（市场筛选/展示），不参与 runtime 依赖判定。省略 `minimum_version` 或自定义 `content` 贡献省略 `schema_version` 的旧写法给非阻断警告 `deprecated_implicit_ruleset_minimum_version:<id>` / `deprecated_implicit_content_schema_version:<kind>`，不阻断安装。预览、安装事务（含市场安装复用的 zip 链）与市场目录读取同步：`preview()`/`ModulePackageValidation` 与 `scripts/validate_content_module.py` 报告（含归档报告）返回 `kind_schema_versions`，`requires`/`ruleset_requires` 带 `maximum_version`；市场条目返回宽容读取的 `ruleset_requirements` 与 `kind_schema_versions`（远端脏数据只丢非法子项，不拖垮整个目录）。边界：区间目前只管插件 manifest 的 `requires.rulesets`，不改 `requires.plugins` 的字符串 `minimum_version`、Adventure `required_runtime` 或存档 `RulesetBinding`；存档版本锁定归 C7/L5d1。
17. 存档侧内容包只读锁（L5d1 最小版）：存档首次写入时把本局规则域相关的已启用 `content-pack` 以 `{version, digest}` 记入懒槽 `modules["content_pack_lock"]`（域内为空时不写槽）。digest 只含规则语义数据（目录/`content` JSON、`definition_patch`/`mechanics` 声明与包版本），改 README、`views` 或展示 locales 不锁档，也不含宿主版本。章内包停用/卸载或版本/digest 变化会拒绝游戏性写入（HTTP 409 `RUN_READ_ONLY` 并附 `content_pack_lock.diffs`），新启用无关包或其它规则集的包不触发；恢复原版本后自动解锁，或 GM 先 `GET /api/games/{game_key}/content-pack-lock` 查差异，再 `POST /api/games/{game_key}/content-pack-lock/restamp` 带 `{"expected_fingerprint": "..."}` 显式重盖基准章（过期 409 `STALE_GUARD`，非 GM 403）。

冒险仍使用 `content-pack` 分发，声明 `content_profile: "adventure-module"`、`content_delivery_mode: "catalog"` 和 `adventure_packages`。Catalog 模式拒绝 `entrypoint`，只登记供主动使用的数据，不启动程序或灌入所有游戏。缺省 delivery 字段的旧包保留既有行为；旧执行包仍按进程风险处理。深度验证器检查声明的冒险/目录与 runtime 要求，打包成功本身不代表游玩兼容。

这条路径不需要修改 `PluginHost`。

## B. Tool Plugin

1. 使用 `plugin_type: "tool"` 和安全的 `entrypoint` 数组；宿主要求 `tool.execute` 权限。
2. 使用 `src.plugin_sdk.ToolRuntime`，通过 `runtime.tool(...)` 注册 name、title、description 和 object `input_schema`。
3. handler 接收 `arguments` 和 `context` JSON object，并返回 JSON object。不自建另一套 stdio 协议。
4. 参考 `plugins/examples/echo-tool/`，测试 initialize descriptor、`tool.call` 和无效输入拒绝。

## C. Provider Capability

1. 使用 `plugin_type: "provider"`；需网络访问时由 manifest/配置声明并接受宿主权限处理。
2. 使用 `src.plugin_sdk.ProviderRuntime`，通过 `runtime.capability(kind=..., version=...)` 注册能力。当前 SDK 对外方法别名为 `generate`。
3. `kind` 是稳定能力命名空间，handler 接收 `arguments` / `context` 并返回 JSON object。
4. 新增一个合法 capability kind 不修改 `PluginHost`；增加 SDK/插件实现和行为测试即可。

## D. Bot Extension

1. 使用 `plugin_type: "bot-extension"` 和 `src.plugin_sdk.BridgeExtensionRuntime`。
2. `runtime.extension(...)` 可声明 `before_message`、`after_result`、`render` 阶段，以及 priority、timeout、platforms 和 kinds。
3. handler 返回 JSON object；可以返回 `handled`、替换后 `payload` 或 `outputs`。输出只使用宿主校验的 text/card/image 结构，不绕过路径、数量和长度限制。
4. 参考 `plugins/examples/bridge-customizer/`，测试阶段筛选、优先级、平台/类型过滤和 output validation。

## E. Ruleset Runtime（外部规则运行时）

1. 使用 `plugin_type: "ruleset-runtime"`；宿主要求 `ruleset.execute` 权限，进程通过 RuntimeProbe JSON-lines stdio 协议（`protocol_version: 1`）通信——不是插件 JSON-RPC 协议。
2. manifest 必须声明 `ruleset_runtime` 块：`runtime_id`（全局唯一，不得与内置 runtime 重名）、`runtime_version`（正整数）、`contract_version`（可选正整数，缺省按基线版本 `1`；高于宿主支持的契约版本在安装与注册时 fail closed，当前宿主支持到 `1`）、`capabilities`（`RulesetCapabilities` 的合法字段，未知键在构建 adapter 时 fail closed）、`timeout_seconds`（0–30）。
3. `entrypoint` 是 stdio 进程命令；宿主常规启停不拉起该进程——进程由组合根注册表（`PluginRulesetRuntimeSource`）持有：启用即注册并探活，探活失败不注册；停用/卸载即撤销注册并终止子进程。
4. 包内规则模板用 `contributes.rules` 提供，模板 `runtime` 块绑定 `ruleset_runtime.runtime_id`；版本不足时 resolve 抛 `IncompatibleRulesetRuntimeError`。
5. runtime 进程必须无状态：所有结算以宿主提供的 instance 状态为准，`apply_event_batch` 只追加 ledger、按 batch_id 判重。重启恢复依赖「宿主持久化状态 + 收据幂等」。
6. `gameplay_view` 可以返回 `panels`：一组声明式节点，宿主在游戏主界面直接渲染。插件**不能携带前端组件**（`ruleset-runtime` 的 `contributes` 只有 `rules`），命刻、机会、冲突步骤这类专属信息只能通过它表达。节点只有 6 种控件：`group`（可带 `label` 与 `children`）、`text`、`value`、`progress`（`value`/`min`/`max`）、`list`（`value` 为数组）、`button`（`label` + `action` + `arguments`）。按钮的 `action` 会被提交为一次普通 intent（`type: action`，`arguments` 并入请求体），因此只需要 intent 词汇里已有的动作。宿主不解释节点语义，非法节点会被丢弃而不是报错。
7. 测试参考 `tests/test_plugin_ruleset_runtimes.py`（真实 zip 安装 + 真实 stdio 子进程 + 重启恢复闭环）。打包完成后可先用独立一致性套件自证契约行为：`python tools/ruleset_conformance/runner.py --manifest <你的 plugin.json>`（套件仅依赖标准库，不导入宿主代码；参考最小运行时见 `tools/ruleset_conformance/reference_pack/`，契约草案见 `docs/rulesets/CONTRACT_LEDGER.md`）。

## F. 真正新增 Plugin Type

先确认它不只是现有 content-pack、tool、provider、bot-extension 或 ruleset-runtime 的新 capability。只有当 process mode、lifecycle 或安全语义真的不同时，才新增 plugin type。

需要逐项检查：

- `src/plugin_host/support.py` 的 support/process/permission/contribution/cleanup descriptor；
- 如果是 RPC type，`src/plugin_host/capabilities.py` 的 initializer；
- permission policy、package/lifecycle cleanup 和对外 support metadata；
- manifest、security、lifecycle、SDK/descriptor 行为测试；
- 如果用户会看到该类型，再更新前端 metadata 和文档。

## G. Theme（主题）

1. `plugin_type: "theme"`，静态插件，不需要 entrypoint。`contributes.theme` 指向一个或多个主题 JSON；`contributes.themes` 是等价别名。
2. `schema_version: 2` 只允许 `tokens`（base / dark / light 三组 `--df-*` 变量），值走颜色、圆角、长度白名单校验；旧主题保持兼容。
3. `schema_version: 3` 是完整主题契约：manifest 必须声明 `theme.style` 权限，主题 JSON 可额外声明 `styles`（插件包内相对 `.css` 路径，最多 8 个、每个不超过 1 MB）。样式表只在用户选中该主题时注入，可覆盖应用内任意界面。
4. 样式表引用的纹理、字体等资源必须用 `contributes.theme_assets` 的 glob 声明（如 `theme/*.svg`），且只能以相对路径引用同包已声明资源；`@import`、外链、`data:`、绝对路径、父目录跳出与反斜杠转义在安装时拒绝。允许 `.css`、`.svg`、常见位图与字体格式，单文件不超过 2 MB、单插件资源总量不超过 16 MB；只有声明过的资源才能通过 `/api/plugins/assets/<plugin_id>/...` 同源访问，SVG 需通过被动图形校验（禁脚本、事件属性、外部引用与活动嵌入）并以 CSP sandbox 返回。
5. v3 还支持声明式扩展，不执行主题脚本：`copy` 只能覆盖宿主显式开放的总览装饰文案（当前为 `overviewTitle`、`overviewSubtitle`、`archiveStats`），必须是最多 300 字符的纯字符串，不接受插值、链接、复数或 HTML 语法；授权、隐私、安全、确认、删除、安装与费用等键始终由宿主保留。`layout` 只能对宿主白名单区块声明 `hide` 与 `order`：hero 与 library 承载新建、加入、重试与存档管理，只允许排序、不允许隐藏；guide / featured / stats 可隐藏可排序。非法声明在安装时失败关闭。
6. 完整样式表与主应用同源，属于高信任能力：可能遮挡或伪装控件。宿主不会转发凭据或允许主题发起未声明资源请求；V3 更新采用 notify 策略而非自动更新。可用 `#/overview?df_theme=safe` 以免加载插件主题的方式启动并恢复。主题能力不包含 JavaScript；发布到市场仍需按 artifact 哈希审核。
7. 样板见 `plugins/examples/tactical-hud-theme/`（战术 HUD）、`plugins/examples/pixel-quest-theme/`（像素风）、`plugins/examples/comic-ink-theme/`（漫画分镜）、`plugins/examples/synthwave-theme/`（合成波落日），均为 v3 完整样式表 + copy/layout；`plugins/examples/paper-theme/` 为 v2 变量主题。

## 提交前

至少运行所改插件域的 pytest、`python -m ruff check src/`、`python -m mypy` 和 `python scripts/package_plugin.py ...`。测试保护 descriptor、RPC、权限、路径安全和兼容行为，不锁死 helper 名称或文件形状。
