# df_content 作者速查补充笔记

本文件只做经验与边界速查，**不替代契约散文**。字段形状与枚举以 `python scripts/df_content.py describe-schema` 和产品校验器为准；指南背景见 `main` 上 `docs/plugins/EXTENDING_CN.md` 对应章节。

## 1. Plan 顶层字段速查

- `schema_version`：固定整数 `1`。
- `plugin`：`id`（小写 kebab，如 `clockwork-samples`）、`name`、`version`（三段式 `1.0.0`）、`license`（必填显式值，零默认）、`description?`、`license_url?`、`source_note?`、`default_locale?`、`supported_locales?`、`min_app_version?`。
- `ruleset`：`runtime_id`（默认 `core:dnd2024`）、`minimum_runtime_version`（默认 `1`）、可选 `maximum_version`（注意索引差异，见下）。
- `requires_plugins`：显式依赖 `{id, minimum_version?}`（默认 `minimum_version` 补为字符串 `"1.0"`）。跨模块 Patch 指向其它包时会自动补 `requires.plugins`（**不覆盖作者显式写的版本**）并发 `requires_plugins_auto_added` 警告。
- `entries`：原生 catalog 条目 `{kind, record}`。`record` 里**不要手写 `kind` 或 `source_ref`**（形状层拒绝 `record_kind_reserved` / `record_source_ref_reserved`）；`build` 会注入 `"kind"` 和 `source_ref = "module:<plugin_id>"` 写入 `packs/<safe_rt>/<kind>.json`。
- `custom_kinds`：自定义 `content` kind（`kind: "content"` 声明项）。每条记录是 `directory` 下单个 `.json` 对象（不能是数组），键必须在 `keys` 白名单内、必填 `required_keys`，记录 ID 走 canonical id 规则。生成器显式写 `schema_version: 1` 避免旧隐式 schema 警告。自定义 `content` 默认只是结构化数据，本身不执行机制（除非同时配 `views` 展示或 `mechanics` 消费）。
- `patches`：`definition_patch` 修改原记录。`target_ref.source_kind` 只能是 `"core"` 或 `"module"`；`operations` 字段白名单由宿主 `CompositionPolicy` 校验。源码事实：`core:srd` 的 L5b 基础底本（`core_l5b_base_sources()`）目前只含 **`monster` 与 `spell`**，不含 `item`——对 `core:srd` 的 `item` 打 Patch 会被组合器报 `definition_patch_target_missing`，模组自有 `item` 请用 `source_kind: "module"`（并可配 `ruleset_item_ref` 关联规则集物品）。
- `lorebooks`：**包内参考资料的正确路径**。注意源码事实：`lore-entry` 是产品 `_content_to_lore_entry` 把旧资源「导入世界书」时的转换函数，**不是包内目录格式**。原生可玩条目（法术/物品/怪物）必须走 `entries`（catalog），纯参考文本走顶层 `lorebooks`（工具生成 `contributes.lorebooks` 与 `content/lorebooks/<id>.json`）。在 `entries` 上写 `mode: "lore"` 会被明确拒绝并提示改用 `lorebooks`。
- `views` 与 `view_locales`：`views` 每项 `{contribution_id?, templates, views}`；`view_locales` 是 `{locale_tag: {key: text}}`，locale tag 必须是安全 BCP-47 形式（防路径穿越），写入包内 `locales/views/<tag>.json`。跨所有 `declared_contributions` 的 `contribution_id` 必须全局唯一。游戏内真正挂载的表面闭集为 `character_sheet_block`、`action_bar`、`ledger_card`、`choice_dialog`；其它表面只在详情预览可见，doctor 给 `view_surface_not_mounted_in_game` 警告（不阻断）。
- `mechanics`：见 §2。
- `provenance`：见 §3。

## 2. 声明式 `mechanics`（Rust WASM）边界

- `mechanics` 是对象（每包当前一个 guest 贡献）：
  `{contribution_id?, entry?, hooks?, capabilities?, state_schema_version?, limits?, actions?, derive_defaults?, unautomated_notes?}`。
- **禁止在 Plan 里手填 `sha256`**（`mechanics_sha256_plan_forbidden`）：`sha256` 由 `build` 对真实编译出的 `.wasm` 字节计算。`entry` 必须是 `mechanics/` 下的安全相对 `.wasm` 路径（拒绝 `..`、绝对路径、反斜杠）。
- `hooks` ⊆ `{derive, available_actions, resolve, on_event}`；`capabilities` ⊆ `{rng, state}`。`limits` 只能调低宿主预算：`fuel_per_call ∈ [10000, 10000000]`、`timeout_ms ∈ [10, 250]`。
- `actions` 每项 `{id: ^[a-z][a-z0-9_]{1,63}$, intent_schema: {...}, effects?: [...], smoke_params?: {...}}`，最多 32 个且 `id` 不重复。若声明了静态 `actions`（非空），`hooks` 必须同时包含 `available_actions` 和 `resolve`（`mechanics_actions_require_hooks`）；若由作者在 `lib.rs` 里动态决定动作，可留空 `actions`。
  - 声明了静态 `actions` 时，冒烟会检查 guest 的 `available_actions` 确实把它们返回（否则报 `mechanics_action_not_offered`，防止 Plan 与代码漂移）。只读 hook 冒烟前后还会断言 `instance.modules` 未变。
  - `smoke_params` 支持占位符字符串 `"$enemy"`（战斗首个敌人 ref）、`"$subject"`（动作主体 ref）、`"$player"`（玩家 ref）。静态 `effects` 模板里的 `"$target"` 在生成代码中替换为 `params.target`（或主体 ref）。`effects` 模板 op 必须被 `core:dnd2024` 的 `DND2024_EFFECT_MATRIX` 支持（7 个：`apply_condition`、`remove_condition`、`deal_damage`、`heal`、`add_resource`、`consume_resource`、`restore_resource`），未启用 op 在编译前即报 `mechanics_effect_unsupported`。
- `unautomated_notes`：`[{summary, gm_guidance}]`，只写进 README 的 GM 手动裁决说明，**绝不生成假按钮**。
- Rust 源码工作区分工（都在 `--work-dir` 下，不进包）：
  - `mechanics-src/src/lib.rs`：**作者源码**。首次生成后 `scaffold`/`build` 绝不覆盖。作者在这里实现 `on_derive`/`on_available_actions`/`on_resolve`/`on_event`（接收 `serde_json::Value` 引用、返回 `Value`；可用 `abi::host_rng(stream, sides)` 调用宿主 RNG，返回回执由宿主记账，参数 `stream ∈ 1..16`、`sides ∈ 2..1000`）。
  - `mechanics-src/src/abi.rs`：生成器胶水层，每次 `build` 在隔离的 `guest_build_crate/` 目录重新生成（不在 `mechanics-src` 里直接编译覆盖作者工作区）。负责 `df_alloc`/`df_dispatch`、打包 `(ptr<<32)|len`、canonical JSON 整数检查、**仅当 `capabilities` 含 `rng` 时**声明 `df.rng_i32` extern。
- 环境依赖：需要本机有 Rust `cargo` 和 `rustup target add wasm32-unknown-unknown`（缺则报 `guest_toolchain_missing`，工具绝不自己下载安装编译器），沙箱冒烟还需要 Python `wasmtime`（宿主可选依赖 `requirements-dev.txt` 已钉版本，缺则报 `mechanics_host_unavailable`）。编译产物 `.wasm` 上限 4 MiB（超出报 `guest_module_too_large`）。

## 3. `extract` 草稿映射规则与审核闸

`extract` 复用主仓 `src.compat.foundry.compendium.parse_compendium_source`（JSON 数组、JSONL/NDJSON、YAML；单文件 ≤16 MiB、记录数 ≤2000、拒绝重复 `_id`）和 `src.compat.dnd5e.item_converter.convert_item`（复用其 SRD 参考匹配与报告）。**只按通用文档类型分派，不按书名/产品名分支**。

- `Item`：
  - `type == "spell"` → 映射为 `kind: "spell"` 草稿（提取 `level`、`school` 别名、`activation/time`、`range`、`duration`、`components`、`ritual`、`concentration`、`materials`、`class`/`classIdentifier`）。若 Foundry 数据缺 `class_refs`（宿主契约强制非空）或标签缺失，工具**不编造值**，而是留缺字段并在 `unmapped_fields` 写明原因（如 `spell_class_refs_requires_author_review`）——`doctor` 在作者补全前不会通过。`damage`/`activities` 不自动转成战斗 `effect` 模板（如实进 `unmapped_fields`），不伪造效果；`effect` 缺省时法术记录仍可作为元数据法术通过契约。
  - 常见装备/消耗品类型（`weapon`/`equipment`/`armor`/`consumable`/`tool`/`loot`/`treasure`/`key`）→ 映射为原生 `item`（`category` 映射到契约枚举）。原生 `item` v1 契约只承载 `item_id`/`name`/`category`/`description`/`ruleset_item_ref`/`source_ref`：伤害、价格、重量、护甲参数等**不在 item v1 契约内的字段全部逐条写进 `unmapped_fields`**，绝不静默丢弃后声称完整迁移。若 `convert_item` 匹配到合法 `item:<id>` 参考，写入可选 `ruleset_item_ref`；匹配不到只作记录提示，不强行绑定。
  - 其它 Item 类型（如 `feat`、`class` 等）：写入 `skipped`（原因码 `item_type_not_native_catalog_kind`），不硬塞进物品目录。
- `Actor`：只有 `type == "npc"` 映射为 `monster` 草稿（六维属性、HP/AC/速度、SRD 合法 `cr` 字符串、`creature_type` 枚举、`size` 映射）。`attacks` 默认给合法空列表 `[]`；NPC 内嵌 `items`（武器/特性）**不假装自动转成攻击公式**，逐条写进 `unmapped_fields`（`embedded_actor_item_not_auto_mapped`）由作者审后补。非 `npc` Actor（PC 等）写入 `skipped`（`non_npc_actor_use_character_import`），指引走游戏内角色导入路径。
- `JournalEntry`：提取 `pages[].text.content`（或旧式 `content`），去掉 `<script>` 块与 HTML 标签后生成顶层 `lorebooks` 参考资料条目；空文本页如实进 `skipped`。
- `Macro`：写入 `skipped`，原因码 `macro_scripts_not_converted_to_wasm`。
- `Scene` / `RollTable` / `Playlist`：写入 `skipped`（`document_type_out_of_scope`）。记录带脚本标记时额外汇总进 `script_flags`（只标记、绝不执行）。

### 草稿审核与未映射报告

1. 草稿 Plan 固定带 `provenance: {"kind": "foundry-extract", "reviewed": false, "source_file_sha256": "sha256:...", ...}`。`provenance.reviewed` 必须是布尔值。
2. `doctor` 在 `provenance.kind == "foundry-extract"` 且 `provenance.reviewed != true` 时报 blocker **`extract_plan_not_reviewed`**（即使同时 `--fix` 也依然报，且 `--fix` 不会改 `reviewed`），并覆盖写出 `ok: false` 的 `doctor.json`；`package` 因 `doctor_not_passed` 拒绝打包。
3. `build` 允许在本地 `--work-dir` 构建预览目录便于作者调试，但 `build` 成功的目录**不等于**通过交付闸；发布前必须审完 `extract_report.json` 的 `unmapped_fields`（每个无法无损映射的原字段路径 + 原因）与 `skipped`（未转换项 + 原因码）、补全缺失必填字段和显式 `plugin.license`，由**作者本人**把 `provenance.reviewed` 改成 `true` 后重跑 `doctor`。
4. `extract_report.json`、`content.plan.json` 绝不会打进 `.dfplugin` 包目录（生成器只写显式列出的包内文件）。

## 4. 索引差异报告（`index_compatibility`）

`doctor.json` 里的 `index_compatibility` 是离线快照（对照 `diceframe-plugins` 核验日期与 `validator-pin.json` pin 提交，存在报告 `snapshot` 字段里），**只报告不阻断本地 `doctor.ok` 与 `package`**。常见差异：

- 索引 pin 的校验器可能落后于主仓 `main`，暂不收独立 `definition_patch`、`variant`/`composition` 扩展块、`maximum_version`。
- 带 `views` 的贡献在索引规则里要求显式 `min_app_version >= 5.1.0`（本地宿主有校验器即可用，但投商店前请按索引要求填写 `min_app_version`）。
- 官方插件仓库要求真实 `LICENSE` 文件；沙箱包 `config.schema.json` 的 `enabled.default` 不得为 `true`（本工具生成的 `enabled.default` 始终为 `false`）。

本地能装 ≠ 官方商店索引一定收；报告如实把两者分开给作者看。
