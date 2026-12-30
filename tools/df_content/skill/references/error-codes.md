# df_content 工具错误码 / 警告 / 索引差异码对照表

本表第一列的 code 集合由 `tests/test_dnd2024_dfc_extract_skill.py` 通过 AST 扫描 `tools/df_content/*.py` 与 `scripts/df_content.py` 构造（`_err`/`_issue`/`_error` 首参、`_nonempty_str` 第 4 参、字典键 `"code"`/`"error_code"` 常量值），外加 3 个在局部变量中拼装后间接传入的已知码（`guest_toolchain_missing`、`mechanics_smoke_failed`、`mechanics_smoke_intent_failed`）做显式允许集比对：**表里的每个码都在源码或允许集出现，源码每个字面量码也都在表里**（多一个少一个都会红）。

注意：宿主产品校验器（`validate_module_package` 等）返回的产品 blocker token 以及沙箱运行时 `MechanicsRuntimeError.code` 透传值由宿主源码与 `docs/plugins/MECHANICS_ABI_CN.md` §12 定义；其中 `foundry_compendium_malformed` / `foundry_compendium_format_unsupported` 来自宿主 `parse_compendium_source` 原样上抛（`extract` 解析失败报告里直接给出）。

级别说明：未标注「警告」或「index-info」且非 doctor CLI 输入/打包闸流程码的条目，默认会作为阻断错误使 `ok=False`；索引差异码（`index_*`）永远不并入 `doctor.errors`，绝不阻断本地构建或打包。

| Code | 含义与处理建议 |
| --- | --- |
| `archive_smoke_failed` | 打包 zip 冒烟或 validate_package_archive 安装边界检查失败；坏 zip 不会保留。 |
| `archive_validation_failed` | package 后产品 validate_package_archive 返回有效错误，坏 zip 已删除；重跑 doctor 排查包内文件。 |
| `catalog_kind_unknown` | entries[].kind 未注册为该 runtime 的 KindContract；先运行 describe-schema 或查看宿主注册契约。 |
| `catalog_record_duplicate` | 同 kind 下出现重复的记录 ID；重命名或去重。 |
| `catalog_record_id_missing` | 记录缺少非空字符串 ID 字段（如 item_id / profile_id / id）。 |
| `catalog_record_unknown_field` | 记录字段超出 KindContract.keys 白名单；对照契约字段裁剪或修正。 |
| `content_kind_duplicate` | content_kind 重复声明。 |
| `content_kind_name_invalid` | content_kind 名称不合法或与原生 KindContract kind 冲突。 |
| `contribution_id_duplicate` | 多个贡献项（跨 custom_kinds/views/mechanics/patches）的 contribution_id 重复；必须全局唯一。 |
| `contribution_id_invalid` | contribution_id 不符合 ^[a-z][a-z0-9_-]{1,63}$ 或带 legacy- 前缀。 |
| `custom_kind_directory_invalid` | directory 路径不安全（越界/绝对路径等）。 |
| `custom_kind_enums_invalid` | enums 必须是 {字段名: [候选值...]} 对象格式（不是列表）。 |
| `custom_kind_id_not_in_keys` | record_id_field 没有包含在 keys 白名单中。 |
| `custom_kind_keys_invalid` | keys 不是合法非空字符串数组。 |
| `custom_kind_not_object` | custom_kinds[] 项不是对象。 |
| `custom_kind_required_keys_invalid` | required_keys 不是 keys 的子集或形状不合法。 |
| `custom_kinds_not_list` | custom_kinds 不是数组。 |
| `custom_record_duplicate_id` | 同一 custom kind 内记录 ID 重复。 |
| `custom_record_id_invalid` | 自定义记录 ID 不是 canonical id。 |
| `custom_record_missing_field` | 自定义记录缺少 required_keys 中的必填字段。 |
| `custom_record_not_object` | custom_kinds[].records 里存在非对象项。 |
| `custom_record_unknown_field` | 自定义记录包含 keys 白名单之外的字段。 |
| `custom_records_required` | custom_kinds 项缺少 records 数组（或为空）。 |
| `default_locale_invalid` | plugin.default_locale 不是合法 BCP-47 形式。 |
| `derive_defaults_invalid` | mechanics.derive_defaults 不是对象或键不符合 snake_case 规则。 |
| `doctor_not_found` | package 前找不到 doctor.json（或 doctor.json 为符号链接）；先运行 doctor。 |
| `doctor_not_passed` | package 读取到 doctor.json 的 ok 不是 true（如未审草稿、冒烟失败或编译失败）；先修完重跑 doctor。 |
| `doctor_report_invalid` | doctor.json schema_version 不是 1 或内容结构非法；重跑 doctor 生成。 |
| `doctor_stale_build` | doctor 通过后 build/<pid> 目录文件被改动或缺失（package_dir_sha256 不符或 tree_digest 异常）；重跑 doctor。 |
| `doctor_stale_plan` | doctor 通过后 Plan 内容又变了（plan_sha256 不符）；必须重跑 doctor 再 package。 |
| `entries_not_list` | entries 不是数组。 |
| `entry_kind_required` | entries[].kind 缺失或为空。 |
| `entry_not_object` | entries[] 项不是对象。 |
| `entry_record_not_object` | entries[].record 不是对象。 |
| `expected_defaulted_schema_version` | （警告）patch 省略了 expected，已补默认 {'schema_version': 1}；如目标版本不符请显式声明。 |
| `extract_input_invalid` | extract 输入不存在、不是普通文件或是符号链接（LevelDB 目录绝不打开）。 |
| `extract_input_too_large` | extract 输入文件大小为 0 或超过 16 MiB 上限。 |
| `extract_output_invalid` | extract 的 --out/--report 与源文件重叠、互相同路径、是符号链接，或未加 --overwrite 而要覆盖已有输出。 |
| `extract_plan_not_reviewed` | Plan 来自 extract 草稿且 provenance.reviewed 不是 true；核对 extract_report.json 的 unmapped_fields/skipped 并手动改 true 后再跑 doctor（--fix 不代审）。 |
| `fix_not_written_shape_invalid` | --fix 规范化后的副本仍有结构错误（如缺 license），未写回 Plan 文件。 |
| `guest_compile_failed` | cargo build --release --locked --target wasm32-unknown-unknown 编译失败或超时（离线模式下缺缓存 crate 也会失败）；看 message 中 stderr 尾部修源码，或确认 Cargo.lock / 离线缓存。 |
| `guest_forbidden_std_api` | （警告）lib.rs 源码扫描发现 std::fs / std::net / println! 等宏或 API 字样；最终以宿主沙箱 import 白名单与真跑为硬闸。 |
| `guest_module_too_large` | 编译出的 .wasm 超过 4 MiB ABI 上限；关闭多余特性、精简静态字符串表。 |
| `guest_toolchain_missing` | 本机缺 Rust cargo 或 wasm32-unknown-unknown target（工具不自动安装）；按提示运行 rustup target add wasm32-unknown-unknown 或设置 DF_CONTENT_CARGO。 |
| `index_definition_patch_not_accepted` | （index-info，不阻断本地）官方索引当前 pin 快照暂不收独立 definition_patch 贡献。 |
| `index_enabled_default_true_forbidden` | （index-info，不阻断本地）索引沙箱规则禁止 config.schema.json 中 enabled.default 为 true（工具默认始终为 false）。 |
| `index_license_file_required` | （index-info，不阻断本地）官方插件仓库要求根目录真实 LICENSE 文件；本工具不伪造。 |
| `index_maximum_version_not_accepted` | （index-info，不阻断本地）官方索引当前快照暂不收 requires.rulesets[].maximum_version。 |
| `index_variant_or_composition_not_accepted` | （index-info，不阻断本地）官方索引当前快照暂不收自定义 content 的 variant/composition 扩展块。 |
| `index_views_min_app_version_required` | （index-info，不阻断本地）官方索引要求带 views 的包显式声明 min_app_version >= 5.1.0（先设 plugin.min_app_version 再看本地兼容性）。 |
| `kind_declared_only` | 该 kind 为 declared_only（如 class_extension/feature），宿主尚不作为 catalog 消费；不要伪装成可玩条目。 |
| `license_file_invalid` | --license-file 是符号链接、不存在、不可读或字节数为 0/超过 256 KiB； doctor 落盘 ok=false。 |
| `license_file_missing` | （警告）未提供 LICENSE 文件；工具绝不伪造许可证正文，只写 manifest 的 license 字段。 |
| `license_required` | plugin.license 缺失、空串或为 TODO/TBD 等占位串；作者必须显式写许可证标识（工具不填默认许可证）。 |
| `lore_entry_duplicate_id` | 同一 lorebook 内 entry id 重复。 |
| `lore_entry_id_invalid` | lore entry id 不是 canonical id（注意与 lorebook.id 和文件名一致要求）。 |
| `lore_entry_keywords_invalid` | lore entry keywords 不是字符串数组。 |
| `lore_entry_match_mode_invalid` | lore entry match_mode 不在允许枚举内。 |
| `lore_entry_not_object` | lorebook.entries[] 项不是对象。 |
| `lore_entry_order_invalid` | lore entry order 不是合法整数。 |
| `lore_entry_tier_invalid` | lore entry tier 不在 core/background/archived 枚举内。 |
| `lorebook_entries_required` | lorebook.entries 缺失或不是非空数组。 |
| `lorebook_id_duplicate` | lorebook.id 重复。 |
| `lorebook_id_invalid` | lorebook.id 不是 canonical id。 |
| `lorebook_name_required` | lorebook.name 缺失或为空。 |
| `lorebook_not_object` | lorebooks[] 项不是对象。 |
| `lorebooks_not_list` | lorebooks 不是数组。 |
| `mechanics_action_bar_failed` | game_views(surface='action_bar') 查询失败；查看宿主返回错误码。 |
| `mechanics_action_bar_missing` | offered 机制动作未投影到 action_bar 表面行；检查 available_actions 返回与 DND 绑定。 |
| `mechanics_action_duplicate` | mechanics.actions 里 action id 重复。 |
| `mechanics_action_id_invalid` | mechanics action id 不符合 ^[a-z][a-z0-9_]{1,63}$。 |
| `mechanics_action_not_offered` | Plan 声明的静态 action 未出现在 guest available_actions 返回列表里；同步 lib.rs 与 Plan。 |
| `mechanics_action_template_invalid` | action 的 effects / smoke_params 容器类型不合法。 |
| `mechanics_actions_invalid` | mechanics.actions 不是数组、条目非对象或超过 32 项。 |
| `mechanics_actions_require_hooks` | 声明了非空静态 actions 但 hooks 未同时包含 available_actions 与 resolve（可改为动态 action 并省略 actions）。 |
| `mechanics_compile_skipped` | （警告）plan-check 传了 --skip-guest-compile，跳过 cargo 编译与 .wasm sha256 核验，只跑静态形状与 EffectMatrix 预检。 |
| `mechanics_confirmation_gate_failed` | 沙箱包在没有 confirm_sandbox=true 时被启用（安全确认门失效）；属宿主行为异常，报告需排查。 |
| `mechanics_effect_rejected` | effect 字段、amount/condition 参数或目标引用未通过宿主校验；核对 MECHANICS_ABI_CN.md §8。 |
| `mechanics_effect_unsupported` | 声明式 effects 或沙箱返回了当前规则集 EffectMatrix 未启用的 op（DND v1 仅 7 个 op，force_save/grant_item 等未启用）。 |
| `mechanics_enable_failed` | 带 confirm_sandbox:true 后宿主仍未启用沙箱包；检查插件配置与 wasmtime 运行时。 |
| `mechanics_entry_invalid` | mechanics.entry 必须是 mechanics/ 下的安全相对 .wasm 路径（不能含 ..、绝对路径或反斜杠）。 |
| `mechanics_entry_missing` | 构建清单里找不到 mechanics 贡献或包内 .wasm 文件缺失。 |
| `mechanics_hooks_invalid` | mechanics.hooks 必须是非空且不重复的字符串数组。 |
| `mechanics_host_unavailable` | 宿主沙箱冒烟需要可选依赖 wasmtime，但本机未安装；pip install wasmtime==51.0.0 后重试。 |
| `mechanics_import_failed` | WebAPI import_module 安装失败；检查包权限或宿主拒绝原因。 |
| `mechanics_intent_schema_invalid` | mechanics action 的 intent_schema 缺失或不是对象。 |
| `mechanics_limit_invalid` | mechanics.limits 必须是对象。 |
| `mechanics_limit_out_of_range` | limits 越界：fuel_per_call ∈ [10000,10000000]、timeout_ms ∈ [10,250]（只能调低宿主默认上限）。 |
| `mechanics_plan_empty` | mechanics 不能是空对象 `{}`；请声明至少 hooks/actions/derive_defaults 等有效配置，或移除 mechanics 字段。 |
| `mechanics_plan_float_forbidden` | mechanics 静态配置（effects/smoke_params/derive_defaults）含浮点或非法嵌套；ABI 只允许整数与 JSON 标量。 |
| `mechanics_plan_invalid` | mechanics 字段必须是对象。 |
| `mechanics_preview_blocked` | WebAPI preview_module_import 对产品包预览返回了 blockers；先解决产品级安装拦截。 |
| `mechanics_readonly_mutated_state` | 只读 hook（derive/available_actions）调用前后 instance.modules 发生变化；违反只读契约。 |
| `mechanics_smoke_combat_failed` | 冒烟内部合成 DND 战斗启动失败；检查临时环境与核心规则数据完整性。 |
| `mechanics_smoke_failed` | 机制沙箱冒烟过程中抛出未分类异常（超时或宿主非预期异常）；查看 message 详情。 |
| `mechanics_smoke_intent_failed` | ruleset_submit_intent 拒绝动作且未返回具体 code（宿主返回了非标准拒绝信封）。 |
| `mechanics_smoke_replay_unsafe` | 同 action_id 幂等重放失败或改变了敌人 HP；说明写副作用未被正确幂等缓存。 |
| `mechanics_smoke_unoffered_accepted` | 宿主接受了 contribution 未提供的 action；沙箱准入闸异常，须排查。 |
| `mechanics_source_invalid` | 显式 source_dir / lib.rs 不存在、是符号链接或超过 1 MiB。 |
| `mechanics_state_schema_version_invalid` | mechanics.state_schema_version 必须是 >=1 的整数。 |
| `mechanics_unknown_capability` | mechanics.capabilities 超出 rng / state 闭集或有重复。 |
| `mechanics_unknown_hook` | mechanics.hooks 超出 derive / available_actions / resolve / on_event 闭集。 |
| `min_app_version_invalid` | plugin.min_app_version 格式不对（应如 5.1.0 的点分数字）。 |
| `output_symlink_refused` | package 输出路径是符号链接；拒绝写入符号链接目标。 |
| `package_make_failed` | make_zip / smoke_test_zip 抛非覆盖类异常或超时写入失败；查看 message 详情。 |
| `package_overwrite_refused` | 目标 .dfplugin 已存在且未传 --overwrite（或 make_zip 拒绝覆盖）；默认不覆盖用户文件。 |
| `package_tree_unsafe` | 构建产物目录 tree_digest 失败（缺失或包含符号链接文件）。 |
| `patch_expected_invalid` | patch.expected 不是对象。 |
| `patch_id_duplicate` | 同一 contribution_id 分组内 patch_id 重复。 |
| `patch_id_invalid` | patch_id 为空或不合法。 |
| `patch_not_object` | patches[] 项不是对象。 |
| `patch_operation_invalid` | operation 项不是对象或形状不符合 Patch 操作要求。 |
| `patch_operations_required` | operations 缺失或不是非空数组。 |
| `patch_optional_invalid` | patch.optional 不是布尔值。 |
| `patch_source_kind_invalid` | target_ref.source_kind 只能是 core 或 module。 |
| `patch_target_invalid` | patch.target 不是可 JSON 序列化的对象。 |
| `patch_target_ref_field_missing` | target_ref 缺少必需的 source_kind/source_id/kind/id 字段。 |
| `patch_target_ref_invalid` | target_ref 必须是对象且只含 source_kind/source_id/kind/id 键。 |
| `patches_not_list` | patches 不是数组。 |
| `plan_file_invalid` | Plan 文件是符号链接、为空/超过大小上限、非 UTF-8 或 JSON 解析失败；CLI 输入校验（doctor 下也会覆盖写失败 doctor.json）。 |
| `plan_root_not_object` | Plan JSON 根节点不是对象。 |
| `plan_schema_version_invalid` | schema_version 缺失或不是整数 1。 |
| `plan_unknown_field` | 出现该结构白名单外的字段（含拼错字段名、手填 sha256 以外的未声明键等）；删去或用 --fix 检查明确字段。 |
| `plugin_dir_invalid` | --plugin-dir 目录无效或 manifest 无法读取为合法外部源包（用于跨包 Patch 组合上下文）。 |
| `plugin_id_invalid` | plugin.id 为空或不符合 ^[a-z0-9]+(?:-[a-z0-9]+)*$。 |
| `plugin_metadata_required` | 缺少 plugin 对象。 |
| `plugin_name_required` | plugin.name 缺失或为空。 |
| `plugin_name_too_long` | plugin.name 超过 200 字符。 |
| `plugin_text_field_invalid` | description / license_url / source_note 不是字符串或超过长度上限。 |
| `plugin_version_invalid` | plugin.version 不是三段式 semver（如 1.0.0）。 |
| `product_warning` | （警告）产品 validate_package_archive 返回的非阻断 warning 原样透传。 |
| `provenance_field_invalid` | provenance 可选字段格式不对（如 source_file_sha256 必须匹配 sha256:<64hex>）。 |
| `provenance_invalid` | provenance 必须是对象。 |
| `provenance_kind_unsupported` | provenance.kind 当前只支持 'foundry-extract'。 |
| `provenance_reviewed_invalid` | provenance.reviewed 必须是布尔值（true/false）。 |
| `record_id_field_invalid` | 自定义 kind 的 record_id_field 不合法。 |
| `record_kind_reserved` | 在 entries[].record 里手写了 kind；删掉，由工具统一写入。 |
| `record_source_ref_reserved` | 在 entries[].record 里手写了 source_ref；删掉，由工具统一写为 module:<plugin_id>。 |
| `requires_plugin_duplicate` | requires_plugins 里出现重复的依赖 id。 |
| `requires_plugin_id_invalid` | requires_plugins[].id 不是合法插件 id。 |
| `requires_plugin_version_invalid` | requires_plugins[].minimum_version 不是 '1.0' / '1.2.0' 形式的版本字符串。 |
| `requires_plugins_auto_added` | （警告）因跨包 Patch 自动补了 requires.plugins 依赖（默认 minimum_version 1.0）；不覆盖显式声明。 |
| `requires_plugins_invalid` | requires_plugins 不是数组或条目不是对象。 |
| `ruleset_binding_invalid` | Plan ruleset 绑定形状不合法。 |
| `ruleset_runtime_id_invalid` | ruleset.runtime_id 不是合法 runtime id 字符串。 |
| `ruleset_version_bound_invalid` | ruleset.minimum_runtime_version / maximum_version 不是 >=1 的整数。 |
| `ruleset_version_range_invalid` | ruleset minimum_version 大于 maximum_version 区间矛盾。 |
| `source_note_missing` | （警告）未写 plugin.source_note；作者原创或本地草稿可后补来源与权利自述。 |
| `supported_locales_invalid` | plugin.supported_locales 不是非空字符串数组。 |
| `t1_feature_not_supported` | 预留的未来切片字段拒绝码（当前 FUTURE_SLICE_TOP_KEYS 为空，T1–T4 均已开放）。 |
| `unautomated_notes_invalid` | unautomated_notes 不是数组、缺 summary/gm_guidance 或超长。 |
| `view_locale_strings_invalid` | locale 字符串表为空、键或值非字符串/为空串。 |
| `view_locale_tag_invalid` | view_locales 的 locale 键不是安全 BCP-47 tag（防路径穿越）。 |
| `view_locales_invalid` | view_locales 必须是 {locale: {key: text}} 对象。 |
| `view_surface_not_mounted_in_game` | （警告）views 使用了不在局内挂载的表面（仅详情预览可见），局内挂载表面为 character_sheet_block/action_bar/ledger_card/choice_dialog。 |
| `views_bindings_invalid` | views[].views 必须是数组。 |
| `views_item_not_object` | views[] 项不是对象。 |
| `views_not_list` | views 不是数组。 |
| `views_templates_invalid` | views[].templates 必须是对象。 |
| `views_templates_required` | views 绑定非空时 templates 不能为空/非对象。 |
| `work_dir_invalid` | --work-dir 或 doctor.json 是符号链接；换真实目录运行。 |
| `workspace_exists` | scaffold 目标 content.plan.json 已存在；默认拒绝覆盖，确认后加 --overwrite。 |
| `workspace_invalid` | scaffold 的 --work-dir 是符号链接或不可创建。 |
