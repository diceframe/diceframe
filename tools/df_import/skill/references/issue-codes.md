# Issue 码表与修复路线

`plan-check`、`doctor` 输出的每条 issue 形如 `{code, severity, path, message, expected, actual, fix}`。`severity` 只有 `blocker`（阻止交付）与 `warning`（记录不阻断）。先看 `path` 定位 Plan 字段，再按 `fix` 修改 `plan.json`，重跑 `plan-check → build → doctor`；**不要手改生成物**。

> 修复循环：`plan-check` 的 blocker 全部清零 → `build` → `doctor` 的 blocker 清零（warning 可留，但要看懂原因）→ `package` → `report`。

## 1. `plan-check`（离线结构校验，含 `plan_*` 与 `open_question_blocking`）

| code | 级别 | 查什么 / 修法 |
|---|---|---|
| `plan_invalid` | blocker | 根不是 JSON 对象（或文件不可解析为对象）。把 `plan.json` 写成单个 `{...}`。 |
| `plan_version_unsupported` | blocker | `plan_version` 不是 `1`。设为 `1`。 |
| `plan_leaf_node_forbidden` | blocker | 非 `ending`/`reference` 节点没有声明任何出边 `transitions`。补一条指向已声明节点的 transition，或把节点类型改为 `reference`/`ending`。 |
| `plan_ending_unreachable` | blocker | Plan 未声明任何 `ending` 节点，或没有 ending 节点可从 `adventure.start_node_ids` 到达。补可达的 ending 节点与路径。 |
| `plan_graph_v2_invalid` | blocker | 静态检查通过后投影的 adventure graph 未通过 `validate_graph_v2` 预演（例如 `choice_mode: "exclusive"` 的 choice_id/choice_label、ending 约束、public/gm 章节交叉）。按 `message` 修正图字段。 |
| `plan_unknown_field` | blocker | 某对象出现未声明键。删掉该键或改用 `references/plan-fields.md` 列出的字段；常见是拼错（如 `encounter_ref` 写成 `encounter_id`）或多写了 `source_ref`。 |
| `plan_field_invalid` | blocker（个别 warning） | 字段类型、范围、必填、枚举、上限不符合契约。按 `path`/`expected` 改；常见：`description` >4096、`hp`/`armor_class`/`speed`/`abilities`/`attacks` 越界、`damage` 不匹配 `NdM[+K]`、`difficulty` 不在枚举、`enemies[].ref` 不是 `monster:<id>`、`where` 不在枚举、节点 `type` 非法、`chapter_id` 未声明、`smoke_encounters`/`expected_terminal_nodes` 引用不存在；`ability_rules` 触发器/效果/字段未启用或行形状非法（消息给出精确到 `ability_rules[i].<field>` 的原因）；变体 `base` 缺失/类型错/跨 kind/非白名单来源；`overrides` 出现未知键、身份/名称/描述/来源/运行时字段、`null` 或非对象（路径精确到 `.overrides.<field>`）。`type != encounter` 的节点写了 `encounter_ref` 只报 warning，删掉即可。 |
| `plan_id_rule_invalid` | blocker | ID 含非法字符（必须 ASCII slug，见字段表正则）。把 `plugin_id`/节点/条目/记录 id 改成小写 ASCII。 |
| `plan_duplicate_id` | blocker | 同一命名空间 ID 重复（节点、章节、Book 条目、目标/里程碑、seed fact key、怪物/NPC/遭遇、媒体 asset、degradation/decision/open_question）。重命名其一。 |
| `plan_reference_unresolved` | blocker | 引用了不存在的对象：`transitions[].to`、`start_node_ids`、`node.chapter_id`、`objectives/milestones.node_ids`、`progress_event` 的目标、`encounter_ref`、遭遇 `enemies[].ref`、`smoke_encounters`、`expected_terminal_nodes`；也包括 Plan v1 不支持的 `scene_ref`、`npc_refs` 与 `item_reward`/`ref`（分别缺场景记录、通用 NPC 记录和物品目录）。补齐声明、删掉不支持的字段或修正拼写。 |
| `plan_source_pages_missing` | warning | 节点没写 `source_pages`。补上来源页码（便于溯源与人工抽检）；无页的纯原创（authored-only）内容可保留此 warning。 |
| `plan_guidance_channel_missing` | warning | 新 tactical Plan 既无 `source_library` 正文也无 legacy `world.book`。按需补源文库，或确认这是仅含结构化资源的极简输入。 |
| `plan_actor_view_outside_source_refs` | blocker | NPC `actor_view.knowledge_refs` / `actor_view.dialogue_refs` 引用了未列入该 NPC 自身 `source_refs` 的源引用。只保留该 NPC `source_refs` 已声明的引用；若确需对白或扮演引用该块，先把它显式加入该 NPC 的 `source_refs`（GM-only 真相块不要放进可说白名单）。 |
| `open_question_blocking` | blocker | `open_questions[]` 中有 `blocking: true`。解决该问题后改为 `false` 并写 `handling`，或删除该条。 |

## 2. `doctor`：包与目录契约

| code | 级别 | 查什么 / 典型修法 |
|---|---|---|
| `package_invalid` | blocker | 构建目录缺 `plugin.json`；`validate_content_module.py` 拒绝（manifest/权限/路径/大小/非 JSON 等）；`AdventureBundleLoader.load` 或 `validate_graph_v2` 拒绝。用 `plan-check` 修完 Plan 后**重新 `build`**（不要手改生成的 JSON）；确认 `path` 指向的字段。 |
| `plan_source_library_conflicts_with_book` | blocker | `source_library` 与 `world.book.entries` 同时非空（两个 GM 正文通道互斥）。删除 `world.book.entries` 或改用其中之一。 |
| `source_target_dropped` | blocker | 节点 `source_refs`、块 `see_also_refs`、`parent_ref` 或 `section_ref` 指向 `resolution: "dropped"` 的章节/块。移除该引用或把目标改为 compile/index_only。 |
| `source_role_not_allowed` | blocker | 非 `reference` 角色引用了 `index_only` 的源章节/块。改用 `role: "reference"` + `usage_hint`，或把目标改为 compile。 |
| `source_entities_missing` | blocker | doctor：构建物缺少 Plan 声明的源实体（章节/块）。按 Plan 重新 `build`；不要手改生成物。 |
| `source_entities_unexpected` | blocker | doctor：构建物出现 Plan 未声明的源实体（含已被 `dropped` 的块或多余文件）。移除多余实体或按 Plan 重新 `build`。 |
| `source_entities_mismatch` | blocker | doctor：包内源章节/块与 Plan 重算结果不一致（正文、`text_sha256`、`provenance`、`evidence` 或字段被改动）。按 Plan 重新 `build`。 |
| `source_compile_failed` | blocker | doctor：`source_library` 无法通过确定性编译（结构/引用/来源证明在编译期被拒绝）。修 Plan 后重新 `build`。 |
| `source_block_budget_exceeded` | blocker | doctor：某节点以 `narration`/`gm_guidance` 引用的块正文超过 1200 字符，运行期投影会 fail closed。拆块或改引用较短块。 |
| `source_resolution_budget_exceeded` | blocker | doctor：某节点引用了超过 1 个 `resolution` 源块。每节点仅保留一个 resolution 块。 |
| `source_evidence_unresolved` | blocker | doctor：在传入导入工作区（含 `private/workspace.db`）时，extracted/adapted 证据无法按偏移/摘要重验（如 `evidence_stale`、`workspace_db_corrupt`）。重新 `extract` 或修正证据后重建。 |
| `source_lorebook_conflict` | blocker | doctor：source-backed 包仍存在 `content/lorebooks` 文件、manifest `lorebooks` 贡献或 `primary_lorebook_ref`。按不带 `world.book` 的 Plan 重新 `build`。 |
| `source_resolution_degraded` | warning | Plan 以 `index_only`/`dropped` 降级编译了部分源记录（数量见 message）。确认降级是刻意决策即可；doctor 不因此阻断。 |
| `runtime_requirement_wrong` | blocker | 生成物使用了遭遇、`rules.*` gate 或 `item_reward`，但 adventure manifest 的 `required_runtime.id` 不是 `core:dnd2024`。从 Plan 重新 `build`（build 强制写 `core:dnd2024`），不要手改生成物。 |
| `scene_ref_unresolved` | blocker | 构建物中某节点的 `scene_ref` 没有指向包内场景记录。Plan v1 不打包场景；从 Plan 删除 `scene_ref` 后重新 `build`。 |
| `npc_refs_unresolved` | blocker | 构建物中某节点的 `npc_refs` 有条目没有指向包内通用 `npc` 记录。Plan v1 不打包通用 NPC 记录；从 Plan 删除 `npc_refs` 后重新 `build`。 |
| `item_reward_unresolved` | blocker | 构建物中 `item_reward.ref` 无法由真实 D&D 奖励解析器解析到物品。Plan v1 无物品目录；从 Plan 删除 `item_reward` 后重新 `build`。 |
| `reference_policy_present` | blocker | 生成物任意 JSON 里出现 `reference_policy` 键。删掉 Plan 里的相关内容并重新 `build`；导入器不产出此键。 |
| `media_in_package` | blocker | 插件目录里出现非 `.json` 文件，且不是 `media.assets[]` 中 `handling: "packaged"` 声明的包内图片。把未声明的媒体/源文移出 build（只留 `run_dir/media/`），重新 `build`。 |
| `packaged_asset_invalid` | blocker | `handling: "packaged"` 的媒体条目无法落地为合法包内图片：`media.assets[].path` 指向的源文件缺失/是符号链接/越出 `media/`、图片不可解码或格式与后缀不符、超体积/尺寸上限、`role` 非法或 `scene_image` 没有 `world` 段；构建物里缺失该图片、与源图字节不一致、`plugin.json` 未声明对应 `contributes`，或世界模板 `scene_image` 未引用它。按 `message`/`path` 修 Plan 的 `media.assets[]` 后重新 `build`；不要手改生成物。 |
| `catalog_contract_invalid` | blocker | 目录记录未通过 `load_catalog_dir` / `DndContentCatalog` 契约校验（含 `ability_rules` 加载期校验、变体 `base` 解析/环/链深与合并后整卡校验、遭遇 `enemies[].overrides` 合并校验）；或插件 manifest id、目录名与 Plan 的 `plugin_id` 不一致；或记录 `source_ref` 不是 `module:<plugin_id>`；或构建后记录与 Plan catalogs 不一致。按 `message` 中的 `monster <id> overrides.<field>` / `encounter <id> enemies[i].overrides.<field>` 定位，修 Plan 的 `catalogs.*` 后重新 `build`。 |
| `encounter_ref_unresolved` | blocker | `type: encounter` 节点的 `encounter_ref: encounter_profile:<id>` 在 `plan.catalogs.encounters` 中找不到对应 `encounter_id`。补声明或改引用。 |
| `enemy_ref_unresolved` | blocker | 遭遇的 `enemies[].ref` 指向的 `monster:<id>` 不在 `plan.catalogs.monsters` 中。声明怪物或改 ref。 |
| `preset_resolution_failed` | blocker | 真实调用运行时 preset 解析失败：`resolve_preset_enemies` 拒绝某遭遇（怪物/数量/难度等），或装配 smoke 的 `presets` 步骤缺遭遇。修 `catalogs.monsters`/`catalogs.encounters` 并重新 `build`；确保每个遭遇的怪物都在同包 monsters 中。 |

## 3. `doctor`：世界与 Book

| code | 级别 | 查什么 / 典型修法 |
|---|---|---|
| `world_template_missing` | blocker | 插件未声明 `contributes.world_templates`，或 `content/worlds/<world_id>.json` 缺失，或模板的 `id`/`world_id`/`language` 与 Plan 不一致；或 `world.book` 非空时模板不是 `world_schema_version: 3`（仍带 `starter_lorebook`）。检查 `world.world_id`、`world.template`，重新 `build`，不要手工改模板。 |
| `world_id_mismatch` | blocker | `world_policy: fixed` 但 adventure manifest 的 `recommended_world_id`、`adventure.json` 的 `recommended_world_id` 或世界绑定与 Plan `world.world_id` 不一致；或 `create_game`/`binding` 步骤传 `world_id` 失败。统一到同一个 slug 并重新 `build`。 |
| `lorebook_not_bound` | blocker | `world.book.entries` 非空但插件未声明 `contributes.lorebooks`；Book 文件缺失/条目数与 Plan 不符/没有至少 1 条 `visibility: "gm"`；世界模板的 `primary_lorebook_ref` 不是 `module:<plugin_id>:lorebook:<book_id>`；或装配 smoke 的 `book_binding` 步骤失败（物化/世界绑定/本局绑定失败）。补 GM 条目、检查 `world.book` 的 `id/name`，重新 `build`。 |

## 4. `doctor`：图结构、gate 与模拟

| code | 级别 | 查什么 / 典型修法 |
|---|---|---|
| `node_unreachable` | blocker | 存在从 `adventure.start_node_ids` 不可达的节点。添加从可达节点出发的 transition，或从 Plan 删除无用节点。常驻 GM 参考节点要把 id 放进 `start_node_ids`。 |
| `dead_end` | blocker | 公共非 optional 节点既不是 terminal 也没有出边；或 terminal 不在 `expected_terminal_nodes` 里；或“预期终点”仍声明了 transitions。给必经节点补出边、把合法终点列入 `verification.expected_terminal_nodes`，或删除多余出边。 |
| `forced_entry_bypassable` | blocker | `source_policy.forced_opening=true`，但公共起始节点不是「唯一无条件出边指向 encounter」，或存在不经过该强制遭遇就能到达其他公共节点的路径。让起点唯一出边指向强制遭遇并移除绕行边/旁支，或把 `forced_opening` 设为 `false` 并在 `decisions` 说明。 |
| `gate_not_discriminating` | blocker | 某条 transition 的 gate 定义非法（未知类型/字段、超过 8 条、缺 `id`/`key`），或条件在“满足/不满足”两种模拟状态下结果相同（永远真或永远假）；`rules.*` gate 无法被真实求值也算。常见根因：用同节点 `on_complete` 的 `objective_status`/`milestone` 做本节点 gate，或把 `value` 写成不可能是真实值的常量。改成 `on_complete.world_op: set_fact` + `world.fact_equals`。 |
| `terminal_missing` | blocker | 图中没有可达的收束节点，或 `expected_terminal_nodes` 列出的节点不存在/不可达。补终点或修正 `verification.expected_terminal_nodes`。 |
| `ending_unexpected` | blocker | `verification.expected_ending=false` / `source_policy.invent_endings=false` 时出现 `ending` 类型节点。把节点改为 `scene` 等普通终点，或仅在原文确有结局时才允许 ending 并同步 `expected_ending`。 |
| `chapter_progress_sim_failed` | blocker | 纯逻辑模拟失败：`world_seed` 被世界状态拒绝、`on_complete` 的 `world_op` 非法、`progress_event` 目标非法、`complete_node` 抛错、模拟被状态上限截断，或走不到预期终点。按 `path` 修正种子/outcome，常见是 `world_seed.facts[].key` 非字符串或 `value` 结构非法、op 类型不支持。 |
| `terminal_residual_active` | warning | 到达收束节点时仍有并行 optional/常驻参考节点处于 active（已知引擎语义）。确认这些节点确实是可选/常驻的；不需要消除，可留作已知 warning。 |

## 5. `doctor`：可见性、预算与溯源

| code | 级别 | 查什么 / 典型修法 |
|---|---|---|
| `player_projection_leak` | blocker | 玩家投影（`project_graph_v2(viewer_is_gm=False)` / `project_scene_objectives(..., viewer_is_gm=False)`）里出现 gm 节点、`id`/`transitions`/`refs`/`on_complete` 等内部字段，或某可达状态下玩家视图文本包含 Plan 标记为 gm 的 token。检查：`public` 节点描述别抄 GM 秘密；该标 `gm` 的节点/目标/里程碑标 `gm`；`world_seed` facts 默认 `gm`。 |
| `gm_reference_not_visible` | blocker | Plan 声明了 `visibility: gm` 的 `reference` 节点且放进 `start_node_ids`，但 GM 投影在开局状态看不到它。确认它是 `type: reference`、`visibility: gm`、列入 `start_node_ids` 且未被误删。 |
| `description_over_budget` | blocker / warning | 单节点 `description` >4096 字符为 blocker（建议 `plan-check` 前先改）；>700 字符为 warning。把长资料移入 `world.book` 条目，节点描述只留场景正文。 |
| `scene_context_over_budget` | blocker / warning | 对可达状态实测 `format_scene_context(..., max_chars=65536)`：整块 >4096 字符为 blocker，≥90% 预算（≥3686）为 warning。缩短节点描述/减少常驻 active 文本，把资料移到 Book（Book 不占场景上下文预算）。 |
| `degradation_orphan` | blocker | `degradations[]` 的 `target` 在构建物中不存在/解析失败；`where` 与 target 类型不匹配（`book` 必须指向 `book:<条目id>`；`description` 必须指向非 Book 且 description 非空的 `node:`；`gm_node` 必须指向 `gm` 的 `reference` 节点）；`where: dropped` 没写 `why`；`description` 落点但节点描述没写对应内容。修正 target/where 或补 why。 |
| `provenance_missing` | warning | 节点、目录记录或 Book 条目缺 `source_pages`。补来源页码（A5 数值幻觉风险靠它抽查）。 |

## 6. `doctor`：装配、战斗 smoke 与报告

| code | 级别 | 查什么 / 典型修法 |
|---|---|---|
| `assembly_failed` | blocker | 真实产品路径装配失败：安装 → 启用 → `create_game`（固定世界模板 id）→ 绑定冒险 → `load_adventure` → 列目录 → 解析 presets → 物化 Book；详见 `doctor_report.json` 的 `smoke.assembly.steps` 的 `step`/`message`。常见：插件配置 schema 缺 `enabled`、目录记录缺失、`world_id` 不一致、Book 未物化。按失败步骤修 Plan 后重新 `build`。 |
| `combat_smoke_failed` | blocker | `verification.smoke_encounters` 为空、未包含强制开场遭遇、模块声明 ≥2 个遭遇但只列 1 场，或某场无头战斗未正常 `started`/结算（`outcome` 不是 `ended`/`victory`/`defeat`，或 `errors` 非空）。补齐 `smoke_encounters`（至少强制开场 + 另一场）并修遭遇/怪物契约；详情看 `smoke.combat[]`。无任何遭遇（`catalogs.encounters` 为空、无 `encounter` 节点且无强制开场）的纯叙事模组允许 `smoke_encounters: []`，不报此码。 |
| `report_contains_spoiler` | blocker | 已存在的 `report.json` 扫出 Plan 标记的剧透 token（节点名/描述、目标/里程碑、怪物/NPC/遭遇、Book 条目、模板长文本、媒体 id）。ASCII token 按词/标识符边界匹配（短 id 不会命中长词内部），CJK 文本仍按子串匹配。删掉旧 `report.json`，检查 `module.name`/`world.template` 是否误含秘密，再 `python scripts/df_import.py report <run_dir>` 重新生成。 |

### 6.1 Plan v2 产物一致性与场景 smoke

| code | 级别 | 查什么 / 典型修法 |
|---|---|---|
| `reference_policy_invalid` | blocker | tactical v2 bundle manifest 未声明 `reference_policy: "adventure-local"`。从当前 Plan 重新 build。 |
| `adventure_graph_mismatch` | blocker | `adventure.json` 与 `graph_v2_from_plan(plan)` 的确定性投影不一致；不要手改产物，重新 build。 |
| `plan_keys_leaked` | blocker | 图 JSON 混入 Plan-only 编译键、`source_pages` 或其他非投影字段。重新 build，并检查编译器投影白名单。 |
| `advancement_table_mismatch` | blocker | `content/advancement.json` 与 `adventure.milestone_advancement` 不一致。重新 build。 |
| `scene_entities_mismatch` | blocker | 编译后的 scene 实体集合与 `adventure.scenes` 不一致。重新 build。 |
| `npc_entities_mismatch` | blocker | 编译后的通用 NPC 实体集合与 `adventure.npc_entities` 不一致。重新 build。 |
| `handout_entities_mismatch` | blocker | 编译后的 handout 实体集合与 `adventure.handouts` 不一致。重新 build。 |
| `scene_template_invalid` | blocker | portable scene 在 sanitize/物化探针中失败；按异常修场景 tokens/walls/坐标后重新 build。 |
| `scene_background_missing` | blocker | scene 的 `background_asset` 没有解析到 bundle 内实际存在的图片。检查媒体声明并重新 build。 |
| `handout_image_invalid` | blocker | handout 图片路径越界、文件缺失，或纯文本 handout 错写 image。修正资产声明并重新 build。 |
| `ending_unreachable` | blocker | 从 `start_node_ids` 到不了任何 `ending` 节点。补可达结局或修正入口/出边。 |
| `scene_smoke_failed` | blocker | 产品 smoke 中 portable scene 未全部物化、背景未成功 served；查看 `smoke.v2.scene_details`。 |
| `story_combat_failed` | blocker | story 模式的遭遇战斗未被接受或未正常结算；检查节点 `encounter_ref` 与内嵌 preset enemies。 |

## 7. CLI 错误返回（不是 issue 码）

命令失败时 stdout 是 `{"ok": false, "error": "...", ...}`，退出码非 0：

| error | 出现位置 | 含义 |
|---|---|---|
| `plan_invalid` | 多数命令 | `plan.json` 读不了 / JSON 非法 / 仍有 blocker，`message` 给出原因。先跑 `plan-check`。 |
| `file_not_found` | CLI 入口 | 传入的 Plan 或文件路径不存在。 |
| `source_unreadable` | `extract` | PDF 打不开；换文件或修复 PDF。 |
| `no_text_layer` | `extract` 结果标记 | PDF 没有可用文本层（扫描件/纯图）：停止并告知用户 v1 不支持 OCR。 |
| `package_invalid` | `package` | 插件目录无效或未通过 `validate_content_module`；按 `errors` 回到 Plan/`build` 修。 |
| `package_exists` | `package` | 目标 `.dfplugin` 已存在。重导入请先 `revise` 派生新版本；只有用户明确确认无存档引用时才加 `--overwrite`。 |
| `package_failed` | `package` | 打包过程抛错；检查目录/权限后重试。 |
| `package_archive_invalid` | `package` | 打好的 zip 未通过 `validate_package_archive`；重新 `build` 后再打包。 |
| `doctor_report_missing` | `report` | 还没跑 `doctor` 或报告路径不对；先 `doctor <run_dir>`。 |
| `doctor_not_ok` | `report` | doctor 有 blocker 或 smoke 失败；先修到 `ok: true` 再出报告。 |
| `doctor_smoke_required` | `report` | doctor 报告没有通过的 smoke（例如用了 `--no-smoke`）；重跑完整 `doctor <run_dir>`。 |
| `doctor_report_stale` | `report` | `plan.json` 或 build 目录在 doctor 之后改过（`plan_digest`/`package_digest` 不匹配）；重新 `build` 并跑完整 `doctor`。 |
| `report_contains_spoiler` | `report` | 报告扫描命中剧透词；未写出 `report.json`，按 §6 同名码处理。 |
| `lookup_kind_unsupported` | `catalog-lookup` | 只支持 `--kind monster`。 |
| `lookup_name_required` | `catalog-lookup` | 缺 `--name`。 |
| `lookup_limit_invalid` | `catalog-lookup` | `--limit` 不是 1..50 的整数。 |
| `lookup_catalog_unavailable` | `catalog-lookup` | 仓库内 SRD 怪物目录文件不存在；确认在仓库根运行。 |
| `lookup_catalog_invalid` | `catalog-lookup` | SRD 目录文件无法解析。 |
| `lookup_not_found` | `catalog-lookup` | 没有匹配条目；可换关键词再试，它只是只读参考。 |
