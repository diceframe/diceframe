# Plan 字段契约（plan_version: 1；Plan v2 见 §13）

`plan.json` 是导入的唯一输入。**每个对象只接受本文列出的键**，多写或拼错是 blocker `plan_unknown_field`；字段类型/取值错误是 `plan_field_invalid`。缺省值由 `normalize_plan` 自动补全；`plan-check --out normalized.json` 可导出补全后的形态。

完整可运行样例：Plan v1 见 `references/example-plan.json`（即 `normalize_plan(synthetic sample)` 的输出）；Plan v2 见 `references/example-plan-tactical.json` 与 `tools/df_import/examples/` 下的原创叙事样例（`tavern_short/plan.json`、`lost_lighthouse/plan.json`）。

## 1. 顶层

| 键 | 类型 | 说明 |
|---|---|---|
| `plan_version` | int | 必须为 `1`；否则 `plan_version_unsupported` |
| `module` | object | 必填，见 §2 |
| `source` | object | 可选，源文件与章节页范围，见 §3 |
| `world` | object | `world_policy: fixed` 时必填，见 §4 |
| `adventure` | object | 必填，见 §5 |
| `catalogs` | object | 可选，见 §6 |
| `media` | object | 可选，媒体清单（不进包），见 §7 |
| `degradations` | array | 降级记录，见 §8 |
| `decisions` | array | 判断/政策记录，见 §9 |
| `open_questions` | array | 未决问题，见 §10 |
| `verification` | object | 交付验收期望，见 §11 |

## 2. `module`

| 键 | 必填 | 规则 / 默认 | 说明 |
|---|---|---|---|
| `plugin_id` | 是 | `^[a-z0-9]+(?:-[a-z0-9]+)*$` | 小写 kebab-case；同时是插件目录名与 `module:<plugin_id>` 来源前缀 |
| `adventure_id` | 否 | 默认 `plugin:<plugin_id>` | 不建议手写；若写必须是 `plugin:<plugin_id>` 或合法 ID |
| `name` | 是 | 非空文本 | 模块标题（会出现在零剧透报告，不能含剧情秘密） |
| `version` | 是 | 非空文本 | 建议 `x.y.z`（semver）；修订时由 `revise` 自动 patch+1 |
| `language` | 是 | BCP-47 标签，如 `zh-CN` / `en` | 模块语言 |
| `runtime` | 否 | 默认 `core:dnd2024`，只接受 `core:dnd2024` | 永远保持 `core:dnd2024` |
| `world_policy` | 否 | 默认 `fixed`；可选 `fixed` / `portable` / `agnostic` | 导入模组用 `fixed`（build 会同步写 `recommended_world_id`） |
| `source_policy` | 否 | 对象，默认见 §2.1 | 内容裁剪政策 |
| `description` | 否 | 默认 `""` | 模块说明；不要写剧透，不进必需报告字段 |
| `chapter_dir` | 否 | 默认取 `adventure.chapters[0].id`，再退回 `chapter` | 冒险目录名/章节标识；必须是单个 ASCII 路径段 `^[a-z0-9][a-z0-9_.-]*$`（禁止 `/`、`\`、`..`） |

### 2.1 `module.source_policy`

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `forced_opening` | bool | `true` | 开场是否强制经过唯一的入口 encounter（doctor 校验无绕过路径） |
| `invent_endings` | bool | `false` | 是否允许原文之外的 `ending` 节点；导入模组保持 `false` |
| `value_conflict` | string | `"source_wins"` | 原文与参考值冲突时的取舍政策（记录进 decisions） |
| `unmodeled` | string | `"text_only"` | 未建模规则的处理方式（正文转描述 + 登记 degradation） |

## 3. `source`

| 键 | 类型 | 说明 |
|---|---|---|
| `files` | array | `{path, sha256, pages_total}`；`path` 为源文件名/相对路径（仅记录，不进包）；`sha256` 若给出必须是 64 位小写十六进制（取自 `source_index.json`）；`pages_total` 为页数 |
| `sections` | array | `{section_id, pages, deferred}`；`section_id` 必填；`pages` 为闭区间 `[start, end]` 且 `1 <= start <= end`；`deferred: bool` 表示该节本次未导入（留待后续） |

## 4. `world`

| 键 | 类型 | 说明 |
|---|---|---|
| `world_id` | string | `fixed` 必填；`^[a-z0-9][a-z0-9_.-]*$`；稳定 ASCII slug；默认 `plugin_id` 的 `-` 换 `_` |
| `template` | object | `fixed` 必填；世界模板 |
| `book` | object | GM/玩家资料书；可选，但若提供必须有 ≥1 条目 |

### 4.1 `world.template`

| 键 | 必填 | 默认 / 约束 | 说明 |
|---|---|---|---|
| `world_name` | 是 | 非空 | 世界显示名（会出现在零剧透报告） |
| `language` | 否 | 默认 `module.language` | 字符串 |
| `description` | 是 | 非空 | 世界简介（不要剧透；会进报告/模板） |
| `world_setting` | 否 | `""` | 世界背景文字 |
| `starter_scene` | 否 | `""` | 开局场景文字（玩家看到的开场，不得含隐藏真相） |
| `default_rule` | 否 | `dnd2024_srd` | 默认规则 id |

### 4.2 `world.book` 与条目

`book`: `{id, name, entries}`。`id` 非空且必须匹配 `^[a-z0-9][a-z0-9_.-]*$`（默认 `module-notes`，常用 `gm-notes`；禁止路径分隔符与 `..`）；`name` 非空；`entries` 至少 1 条。条目键：

| 键 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 唯一 ASCII ID（`^[a-z0-9][a-z0-9_.-]*$`），全书唯一 |
| `name` | 是 | 条目标题 |
| `type` | 否 | 自由短标签，如 `location` / `npc` / `background` |
| `tier` | 否 | 自由短标签，如 `background` / `detail` |
| `keywords` | 否 | 字符串数组，用于检索（建议 2–5 个） |
| `content` | 是 | 条目正文；建议 150–500 字符，长资料拆成多条 |
| `visibility` | 否 | 默认 `gm`；可选 `gm` / `public`。只有原文明确可给玩家看时才用 `public` |
| `source_pages` | 否 | 来源页码数组，如 `[5, 6]`（缺省会报 `provenance_missing` warning） |
| `portrait` | 否 | 立绘资产引用：写 `media.assets[]` 中某一项 `handling: "packaged"` 且 `role: "portrait"` 的 `asset_id`（字符串）。用于 `type: "npc"` 条目；引用不存在的 packaged portrait 会报 `plan_reference_unresolved`。build 写成 `{"kind":"asset","path":"assets/portraits/..."}`，导入/绑定时物化为本地头像 |

至少 1 条 `visibility: "gm"` 条目，否则 `doctor` 报 `lorebook_not_bound`。

构建时，带 `world.book` 的世界模板写成 `world_schema_version: 3` + `primary_lorebook_ref: "module:<plugin_id>:lorebook:<book_id>"`（不再含 `starter_lorebook`）；正常建团（不传任何私有 `book_bindings`）会据此物化 Book 并把它绑定到本局，smoke 的 `book_binding` 步骤同时验证世界绑定与本局绑定。`doctor` 会校验这两项：模板不是 v3 / 残留 `starter_lorebook` 报 `world_template_missing`，`primary_lorebook_ref` 不是上述模块引用报 `lorebook_not_bound`。

## 5. `adventure`

| 键 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `name` | 是 | — | 冒险标题 |
| `summary` | 否 | `""` | 冒险简介（避免剧透） |
| `automation_level` | 否 | `guided` | 可选 `deterministic` / `guided` / `reference` |
| `estimated_minutes` | 否 | — | 预留的预计时长字段（数值，直接写入图数据） |
| `recommended_level` | 否 | — | 预留的推荐等级字段（直接写入图数据） |
| `chapters` | 否 | `[]` | `{id, name}`；`id` 唯一 ASCII，`name` 可选 |
| `start_node_ids` | 否 | `[]` | 至少 1 个存在的节点 id；含 `gm` 常驻参考节点时也放这里 |
| `nodes` | 是 | — | 至少 1 个节点；见 §5.1 |
| `objectives` | 否 | `[]` | `{id, name, visibility, node_ids}`；`id` 与 milestones 共用唯一空间 |
| `milestones` | 否 | `[]` | 同上；`visibility` 默认 `public`，可选 `gm` |
| `world_seed` | 否 | `{entities: [], relations: [], facts: [], processes: []}` | 初始世界状态；见 §5.4 |

### 5.1 节点 `adventure.nodes[]`

| 键 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `id` | 是 | — | 唯一 ASCII ID（`^[a-z0-9][a-z0-9_.-]*$`） |
| `type` | 是 | — | `scene` / `objective` / `decision` / `encounter` / `milestone` / `reference` / `ending` |
| `visibility` | 否 | `public` | `public` / `gm` |
| `name` | 是 | — | 节点名（玩家可见视图会用到，按可见性写） |
| `description` | 是 | — | 非空；硬上限 4096 字符（超过在 `plan-check` 即 blocker）；建议 ≤700；整场 `scene_context` 合计 ≤4096 |
| `source_pages` | 否 | — | 来源页码；建议每条都写（缺失 warning） |
| `chapter_id` | 否 | 首个章节 | 若给出必须存在于 `adventure.chapters` |
| `optional` | 否 | `false` | 可选旁支/额外遭遇；不能是必经路径的替代 |
| `transitions` | 否 | `[]` | 见 §5.2；`ending` 节点必须为空 |
| `on_complete` | 否 | `[]` | 见 §5.3 |
| `encounter_ref` | 否 | — | `type: encounter` 时必填 `encounter_profile:<id>`；其他类型不要写（写了是 warning） |
| `scene_ref` | 否 | — | **Plan v1 不支持非空值**：导入器不产场景记录；写了会被 `plan_reference_unresolved` 拒绝。Plan v2 支持（见 §13.5） |
| `npc_refs` | 否 | — | **Plan v1 不支持非空值**：导入器不产通用 `npc` 记录；写了会被 `plan_reference_unresolved` 拒绝。Plan v2 支持（见 §13.5） |
| `choice_mode` | 否 | `parallel` | `parallel` / `exclusive`；`exclusive` 节点离开时必须用 `choice_id` 选一条分支 |

**图结构约束（doctor）：**

- 所有节点必须从 `start_node_ids` 可达。
- 非 `ending` 且无出边的节点会被视为 terminal：非 `optional`、非 `gm` `reference` 且有出边缺失的 → `dead_end`；合法的 terminal 必须列在 `verification.expected_terminal_nodes` 里，否则同样 `dead_end` / `terminal_missing`。
- `ending` 节点仅当原文真有结局且 `invent_endings: false` 才能存在；否则 `ending_unexpected`。
- `forced_opening: true`：公共起始节点的唯一出边必须是无条件指向 encounter 节点，且不能有绕过它的公共路径（`forced_entry_bypassable`）。
- 产品图上限（doctor 经 `validate_graph_v2` 校验）：chapters ≤32、nodes ≤256、objectives ≤64、milestones ≤64、每节点 transitions ≤16、outcomes ≤16、refs ≤16、start ≤16、seed entities/relations/facts ≤128、processes ≤32。
- `scene_ref` / `npc_refs` / `item_reward` 在 Plan v1 中都没有可解析的打包目标：分别缺场景记录、通用 NPC 记录、物品目录。不要靠“写了之后等 doctor 检查”；`plan-check` 会直接按 `plan_reference_unresolved` 阻断。

### 5.2 `transitions[]`

| 键 | 必填 | 说明 |
|---|---|---|
| `to` | 是 | 目标节点 id，必须存在 |
| `conditions` | 否 | gate 数组，最多 8 条；空=无条件 |
| `choice_id` | 否 | `exclusive` 节点分支标识（唯一） |
| `choice_label` | 否 | 分支显示文字（非剧透） |

**gate 形状**（所有 gate 必须有 `type` 与 `value`；`world.fact_equals` 用 `key`，其余用 `id`；多出字段报错）：

- `type` ∈ `world.fact_equals`（`world_state` 中 fact 值等于 `value`）、`world.entity_status`、`world.relation_status`、`world.process_status`、`adventure.milestone`（对应 milestone 已完成）、`adventure.objective_status`（`value` 为 `completed` / `active`）、`affection.score`（`value` 为 -100..100 整数阈值）、`rules.outcome`、`rules.party_level`、`rules.item_possession`。
- `rules.*` 依赖运行时的 `rules_evaluator`；doctor 只能做结构性判别力检查（`--` 正向通过、反向阻断），不能证明真实模组流程一定满足。尽量只把 `world.fact_equals` 用于主线 gate。
- **同节点 gate 求值顺序**：进入节点后才执行本节点 `on_complete`。所以 gate 不要指向本节点即将完成的 objective/milestone；用 `on_complete` 的 `world_op: set_fact` + `world.fact_equals`。

### 5.3 `on_complete[]`

三种 outcome 对象：

1. `{"type": "world_op", "op": {...}}`：世界 op，常见 `{"op": "set_fact", "key": "...", "value": ..., "visibility": "public"|"gm"}`；也支持 `register_entity` / `add_relation` / `start_process`（需与 world_state 契约一致）。`value` 用 JSON 标量（字符串/数字/布尔）；`key` 必须是字符串。op 被世界状态拒绝时 doctor 报 `chapter_progress_sim_failed`。
2. `{"type": "progress_event", "kind": "objective_completed"|"milestone_reached"|"node_completed", "id": "..."}`：`objective_completed`/`milestone_reached` 的 `id` 必须在 `adventure.objectives` / `milestones` 里声明。
3. `{"type": "item_reward", "ref": "..."}`：**Plan v1 不支持**。导入器不产物品目录，包内没有可解析的物品；不要写 `item_ref` 别名。物品和奖励接入前只能把非机械性的战利品写进节点描述或 Book。

### 5.4 `adventure.world_seed`

`{entities: [], relations: [], facts: [], processes: []}`。`facts` 每项 `{key, value, visibility}`（`key` 唯一非空字符串，`value` 必填且为 JSON 值，`visibility` 默认 `gm`）。`entities`/`relations`/`processes` 直接按世界状态 op 参数透传，保持字段简单并优先用 `facts`。种子在初始世界状态物化；非法 op 会让 doctor 报 `chapter_progress_sim_failed` 并提示 `world_seed`。

## 6. `catalogs`

`{"monsters": [], "encounters": [], "npcs": [], "items": []}`（`items` 可省略，normalize 补 `[]`）。每条记录会被 build 自动加上 `source_ref: module:<plugin_id>`；Plan 中不要写 `source_ref`。物品目录（`catalogs.items`）与世界书 lore 条目（`world.book.entries`）是两套不同产物：前者落 `packs/dnd2024/items.json` 供规则物品目录消费，后者落 lorebook 供叙事检索，不要混写。

怪物 / NPC 记录有两种形态：**完整记录**（自带 `name`/`hp`/`abilities`/`attacks` 等）与**目录变体**（`base` + 可选 `overrides`，只写差量）。记录一旦出现 `base` 或 `overrides` 就按变体形状校验，不能再混写 `hp`/`attacks` 等完整字段（混写按 `plan_unknown_field` 拒绝）。

### 6.1 怪物 `catalogs.monsters[]`（`kind: monster`）

完整记录的机制字段闭集直接由引擎 `statblock_schema.STATBLOCK_PROFILE_KEYS` 派生（与 `packs/dnd2024` 目录契约 `validate_monster_profile` 是同一份字段表，不另维护窄白名单），另加 Plan 专用溯源字段 `source_pages`；`source_ref` 由 build 强制写 `module:<plugin_id>`，Plan 中写 `source_ref` 按 `plan_unknown_field` 拒绝。

| 键 | 必填 | 规则 |
|---|---|---|
| `profile_id` | 是 | `^[a-z0-9][a-z0-9_.-]{0,63}$`（引擎 `valid_profile_id`），同包唯一 |
| `name` | 是 | 非空字符串（≤200 字符） |
| `hp` / `armor_class` | 是 | 由引擎 `validate_enemy_profiles` 校验的正整数生命与 AC（不再另设一套窄区间） |
| `speed` / `speeds` | 否 | `speed` 整数移动尺；多模式速度用 `speeds`（如 `{"walk": 40, "fly": 80}`）；两者都不写时内容契约默认 `speed: 30` |
| `abilities` | 是 | 恰好包含 `str` `dex` `con` `int` `wis` `cha` 六个整数 |
| `attacks` | 是（可 `[]`） | 0..20 条攻击对象（纯动作/特质怪可写 `[]`）；每条形状由 `validate_enemy_profiles` 权威校验，`name`/`attack_bonus`/`range` 缺省由内容契约补 `id`/`0`/`5`，支持 `damage_type` 等引擎已声明的攻击字段，不再裁剪成固定 5 键 |
| `description` | 否 | 字符串；引擎表达不了的能力文本写这里，并按下文“显式降级”登记 `degradations` |
| `creature_type` / `size` / `subtype` | 否 | `creature_type` 取规范词：`aberration` `beast` `celestial` `construct` `dragon` `elemental` `fey` `fiend` `giant` `humanoid` `monstrosity` `ooze` `plant` `undead`；`size`/`subtype` 形状由引擎校验 |
| `saving_throws` / `skills` / `proficiency_bonus` | 否 | 豁免加值映射、技能加值映射与熟练加值（整数键值由引擎校验） |
| `senses` / `passive_perception` / `languages` | 否 | 感官映射（如 `{"darkvision": 60}`，不要把 `passive_perception` 塞进 `senses`）、被动察觉整数、语言条目列表（条目形状按引擎校验） |
| `resist_damage_types` / `immune_damage_types` / `vulnerable_damage_types` / `condition_immunities` | 否 | 抗性/免疫/易伤伤害类型与状态免疫列表（伤害类型与状态码闭集由引擎校验） |
| `traits` | 否 | 特质列表（如 `{"id": "pack_tactics", "name": "Pack Tactics", "text": "..."}`，id 闭集与形状由引擎校验）；完整记录写 `traits` 后可在 `ability_rules` 引用对应 `trait_id` |
| `actions` | 否 | 动作容器（`multiattack` 用 `repeat` 对象 / `combo` 列表 / `choice` / `pool` 之一，`save_action` 等引擎动作按各自闭集校验；同一怪动作 id 不可重复） |
| `reactions` | 否 | 反应容器（当前支持 `kind: "ac_bonus"` 等引擎声明的反应形状） |
| `legendary_action_uses` / `legendary_actions` | 否 | 传奇动作次数与选项数组；每项 `{id, name, cost, description, effect}`，`effect.kind` 取 `attack`（`attack_ids` 引用本卡 `attacks` 的 id）/ `save_action` / `spellcasting` / `not_automated`；不支持自动结算的传奇效果用 `not_automated` 并配描述与 `degradations` 显式降级 |
| `cr` / `xp` / `hit_dice` | 否 | 挑战等级、经验值与生命骰（按引擎校验） |
| `ability_rules` | 否 | 声明式怪物能力规则数组（0..20 行），行字段、启用触发器/效果矩阵见 `references/monster-abilities.md`；未启用 trigger/effect/字段一律 blocker |
| `source_pages` | 否 | 来源页码（仅 Plan 记录，不进目录） |

**禁止写入的实例运行键**：`id`、`max_hp`、`position`、`initiative_modifier`、`counterspell_dc` 属于战斗实例字段，不在 `STATBLOCK_PROFILE_KEYS` 中，完整记录写了按 `plan_unknown_field` 拒绝。

**显式降级（未支持能力）**：作者不得发明新 statblock 键或塞未启用的 `ability_rules`（都会 fail closed）。引擎表达不了的特殊能力分两处落地：① 写进该怪非空 `description`（或 GM-only 节点 / 世界书条目）；② 在顶层 `degradations[]` 登记 `target: "catalog:monster:<profile_id>"`、`where: "description"`（或 `book` / `gm_node` / `dropped`，`dropped` 必填 `why`），doctor 会校验目标存在且文本落点真实非空，否则报 `degradation_orphan` blocker。`not_automated` 传奇动作同理配 `description` + `degradations`。

### 6.1.1 目录变体（`base` + `overrides`）

变体只写「我是谁 + 基于谁 + 改什么」，其余字段在目录装载时从 base 解析继承（build 原样写出 `base`/`overrides`，由内容目录解析并整卡校验）。变体键集合：

| 键 | 必填 | 规则 |
|---|---|---|
| `profile_id` | 是 | 变体自己的目录 id（NPC 用 `statblock_id`），不继承 base 的 id |
| `base` | 是 | ContentRef：裸字符串 `monster:<id>`（只归本模块来源，可指向本包完整自建怪，不回溯 core）、显式对象 `{"source": "module:<plugin_id>", "kind": "monster", "id": "<id>"}` 或 `{"source": "core:srd", "kind": "monster", "id": "<id>"}`（`source_kind`/`source_id` 拼法等价）。kind 必须与记录同型；禁止跨模组、跨 kind、缺 source、自引用、环、链深 >8；NPC 的 base 只能是本模块 `npc_statblock`（`core:srd` 仅 monster） |
| `overrides` | 否 | 平铺覆写对象；键集合只能是 canonical stat block 机制键（由引擎 `STATBLOCK_OVERRIDE_KEYS` 派生：含 `hp`、`armor_class`、`attacks`、`ability_rules`、`traits`、`actions`、`reactions`、`legendary_actions`、`immune_damage_types`、`condition_immunities`、`senses`、`saving_throws`、`skills`、`speeds`、`cr`、`xp` 等）；禁止未知键、`null`、`name`/`description`/`source_ref`/id、运行时字段、嵌套 `base`/`overrides`；每个键整值替换（数组/对象整块替换，不做深合并；清空写 `[]` / `{}`）；除顶层键/`null`/`ability_rules` 外的嵌套形状由 `doctor` 整卡校验 |
| `name` / `description` | 否 | 变体顶层可写：缺省继承已解析 base 的对应字段，提供则整值替换；**不允许放进 `overrides`** |
| `source_pages` | 否 | 来源页码（仅 Plan 记录，不进目录） |

变体解析后仍必须是完整合法 statblock（合并结果由 `validate_monster_profile` / `validate_npc_statblock` 整卡重验）；`overrides` 里的 `ability_rules` 是整块替换而不是与 base 合并。完整拒绝规则见 `plan-check` 的 `plan_field_invalid` 与 `doctor` 的 `catalog_contract_invalid`。

### 6.2 NPC `catalogs.npcs[]`（`kind: npc_statblock`）

字段规则同怪物完整记录与变体（含全部 `STATBLOCK_PROFILE_KEYS` 机制字段、`ability_rules` 与 `base`/`overrides`），仅主键名用 `statblock_id`（不接受 `profile_id`，也不写 `source_ref`）。`base` 只能指向本模块 NPC（`statblock_id`），`overrides` 同样禁写身份/名称/运行时字段。

### 6.3 遭遇 `catalogs.encounters[]`（`kind: encounter_profile`）

| 键 | 必填 | 规则 |
|---|---|---|
| `encounter_id` | 是 | 唯一 ASCII ID |
| `name` | 是 | 非空 |
| `difficulty` | 是 | `story` / `standard` / `challenging` / `lethal` |
| `enemies` | 是 | 1..20 条 `{ref, count, overrides?}`：`ref` 必须 `monster:<id>` 且 `<id>` 在本包 `catalogs.monsters` 中；`count` 整数 1..20；可选 `overrides` 为条目级平铺覆写（键集合与变体 `overrides` 相同，纯机制键，禁 `null`/身份/名称/base/overrides） |
| `description` | 否 | 建议写简短战术说明（非剧透） |
| `source_pages` | 否 | 来源页码 |

条目 `overrides` 只影响该条目的 `count` 份实例（同 `ref` 多条条目各自保存解析结果，不互相覆盖），不写回目录、不影响其它条目/遭遇；合并结果失败时 doctor 报 `catalog_contract_invalid` 并指向 `encounter <id> enemies[i].overrides.<field>`。

`type: encounter` 的节点用 `encounter_ref: encounter_profile:<encounter_id>` 指向它。`verification.smoke_encounters` 只列本表里的 `encounter_id`。

### 6.4 物品目录 `catalogs.items[]`（`kind: item`）

轻量规则物品目录：落盘为 `packs/dnd2024/items.json`（记录 `kind: "item"`），只在 `items` 非空时生成该文件；`catalogs` 仍通过 `manifest.ruleset_catalogs` 声明同一 `packs/dnd2024` 目录，目录加载器自动按 `kind` 分发到 `validate_item_record` 校验。它**不是** lorebook 条目，不写 `type`/`tier`/`keywords`/`visibility`（那些属于 `world.book.entries`）。

| 键 | 必填 | 规则 |
|---|---|---|
| `item_id` | 是 | `^[a-z0-9][a-z0-9_.-]{0,63}$`，本目录 `item` 内唯一（跨 kind 不冲突） |
| `name` | 是 | 非空字符串（≤200 字符） |
| `category` | 是 | `equipment` / `consumable` / `treasure` / `tool` / `key_item` |
| `description` | 否 | 字符串（默认 `""`） |
| `ruleset_item_ref` | 否 | 可选规则集物品映射，格式 `item:<id>`（如 `item:longsword`）；省略或空时不落键；存在性由消费侧规则目录把关（映射到不存在的规则物品不会被伪造出来） |
| `value_gp` | 否（可空） | 单位 gp 的标称价值元数据：非负有限整数或小数（上限 1,000,000,000）；省略或 `null` 时不落键；负数、布尔值（`true`/`false`）、NaN/Infinity、字符串、超过上限一律拒绝。本字段只是标称价值，不在 catalog 校验层自动结算货币或折算价格 |
| `source_pages` | 否 | 来源页码（仅 Plan 记录，不进目录） |

模组的 `item_reward` 通过 `ref` 引用物品（`item:<item_id>`）；`value_gp` 进入背包价值位由后续奖励结算（T07 PR-3）透传。

## 7. `media`

`{"assets": [...]}`。每项：

| 键 | 说明 |
|---|---|
| `asset_id` | 唯一 ID（通常来自 `extract`，如 `p03_1`）；`handling: "packaged"` 时须匹配 `^[a-z0-9][a-z0-9_-]{0,63}$` |
| `source_page` | 来源页码 int |
| `kind` | `map` / `illustration` / `decoration` / `unknown` |
| `handling` | `transcribed_to_text` / `skipped` / `reference_only` / `unknown` / `packaged`（进包，必须配 `role`） |
| `path` | 相对 `run_dir` 且必须在 `media/` 下（如 `media/p03_1.png`）；不得用 `..` 或绝对路径；`packaged` 时必须是 `.png` / `.jpg` / `.jpeg` / `.webp` |
| `confidence` | 可选，识别置信度（0..1 数字） |
| `role` | 可选，仅 `handling: "packaged"` 时必填：`scene_image`（世界头图/场景底图，需有 `world` 段）或 `portrait`（NPC/怪物立绘）；Plan v2 另有 `handout_image`（手牌图片，见 §13.4） |

媒体默认只留 `run_dir/media/`，**不进包**。只有 `handling: "packaged"` 的图片会被 `build` 从 `run_dir/media/` 复制进包：`scene_image` → `assets/scenes/<asset_id>.<后缀>`，`portrait` → `assets/portraits/<asset_id>.<后缀>`；同时在 `plugin.json` 声明 `contributes.scene_images` / `contributes.portraits` 与 `capability: content.scene-image`，并把 `scene_image` 引用（多张时另写 `scene_images` 池）写进世界模板。`build` 默认以 `plan.json` 所在目录作为 `run_dir`（可用 `--source-root` 覆盖）。图片限制：`scene_image` ≤8MB、≥320×180、边长 ≤8192、像素 ≤4000 万；`portrait` ≤3MB、边长 ≤4096、像素 ≤1600 万；内容格式须与后缀一致；源文件不得是符号链接且必须位于 `media/` 下。其余媒体仍只留 `run_dir/media/`；地图若要影响玩法，把可玩信息转写进节点描述/Book 条目，并登记 decision/degradation。不要把媒体路径写进节点 JSON 或插件。

## 8. `degradations[]`

| 键 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 唯一 ID（如 `d01`） |
| `kind` | 否 | 自由分类，建议 `unmodeled_ability` / `unmodeled_condition` / `encounter_scaling` / `media_transcription` / `value_conflict` 等 |
| `target` | 是 | 去处的目标：`node:<node_id>` / `book:<entry_id>` / `catalog:monster:<profile_id>` / `catalog:npc:<statblock_id>` / `catalog:encounter:<encounter_id>`；必须存在于构建物 |
| `source_pages` | 否 | 来源页 |
| `what` | 是 | 被降级/裁剪的内容是什么 |
| `where` | 是 | `description` / `book` / `gm_node` / `dropped`；**必须与 `target` 类型匹配**：`description` 要求 target 是非 book 的 `node:` 且该节点 description 非空；`book` 要求 `book:<entry_id>`；`gm_node` 要求 `node:` 且该节点是 `visibility: gm` 的 `reference` 节点；`dropped` 必须写 `why` |
| `why` | 视情况 | `where: dropped` 时必填；其他情况可选 |

## 9. `decisions[]`

`{id, kind, source_pages, what, why}`：`id` 唯一必填；`what` 必填；`kind` 建议 `policy` / `value_conflict` / `id_policy` / `media_policy` / `world_policy_fixed` / `unmodeled_text_only` 等自由短标签；`source_pages`/`why` 可选。用于记录所有「为什么这么选」的判断，方便复核。

## 10. `open_questions[]`

`{id, blocking, what, handling}`：`id` 唯一必填；`blocking` 默认 `false` 必须是 bool；`what` 必填；`handling` 可选。**任何 `blocking: true` 都会直接阻断**（`open_question_blocking`），必须解决后改成 `false` 或删除；建议尽量都给 `handling`。

## 11. `verification`

| 键 | 类型 | 默认 | 说明 |
|---|---|---|---|
| `smoke_encounters` | array | `[]` | 要真实无头开战结算的 `encounter_id` 列表；必须含强制入口遭遇；若模块声明 ≥2 个遭遇，至少列 2 场（`combat_smoke_failed`）。无任何遭遇（`catalogs.encounters` 为空、无 `encounter` 节点、`forced_opening: false`）的纯叙事模组可留 `[]` |
| `expected_ending` | bool | `false` | 是否预期有 `ending` 节点；与 `invent_endings: false` 一致时保持 `false` |
| `expected_terminal_nodes` | array | `[]` | 预期收束节点 id 列表；必须存在且不能有 transitions；至少包含每个合法终点的节点；当无 ending 时必须能走到其中之一 |

## 12. 其它由校验器/产品代码强制的硬上限

- 节点 `description` >4096 字符：`plan-check` blocker；>700 字符：`doctor` warning；整场玩家/GM 场景上下文 >4096 字符：`doctor` blocker（≥90% 预算 warning）。
- 每个 transition 的 `conditions` ≤8 条。
- `source.files[].sha256` 若写必须 64 位小写十六进制。
- 所有 ID / ref 必须 ASCII；显示名可用原文语言。
- `world.template` 的 `world_name` / `description` 与 `module.name` 会进零剧透报告，绝不能含剧情秘密（`report_contains_spoiler` 会用 Plan 中的节点名/描述、目标/里程碑、怪物/NPC/遭遇、Book 条目等生成 token 扫描）。

## 13. Plan v2（`profile: "tactical"`）补充字段契约

仅当顶层声明 `runtime: "core:dnd2024"`、`profile: "tactical"`、`plan_version: 2`（且 `module.runtime` 若写必须同为 `core:dnd2024`）时适用。Plan v1 仍用 `plan_version: 1` 与上述 v1 字段，**不会自动升级**。v2 顶层键闭集在 v1 11 键基础上增加 `runtime`、`profile`、`source_library`；所有闭集外键一律 `plan_unknown_field` blocker。

完整可跑的合成 Plan v2 样例见 `references/example-plan-tactical.json`（通过 `plan-check` 零 issue，可由 `core:dnd2024` 的 `tactical` profile 直接编译）。

v2 在 `adventure` 下增加 4 个**编译专用 Plan 键**（`plan-check` 校验，编译后从 `adventure.json` 图实体摘除，绝不写进图 JSON）：

### 13.1 `adventure.milestone_advancement[]`

| 键 | 必填 | 说明 |
|---|---|---|
| `milestone_id` | 是 | 必须存在于 `adventure.milestones[].id`；同一列表内唯一 |
| `target_level` | 是 | 非 bool 整数 `1..20`；列表长度上限 256 |

编译为 bundle 的 `advancement_table` 实体（键名同为 `milestone_id`、`target_level`），由 D&D 里程碑升级 hook 消费。

### 13.2 `adventure.scenes[]`

| 键 | 必填 | 说明 |
|---|---|---|
| `scene_id` | 是 | 小写 ASCII slug（`ID_RE` 且 ≤120 字符），列表内唯一；节点用 `scene_ref: "scene:<scene_id>"` 引用 |
| `name` | 是 | 非空显示名 |
| `asset_id` | 是 | 必须指向 `media.assets` 中 `handling: "packaged"` 且 `role: "scene_image"` 的地图资产 |
| `tokens` | 否（默认 `[]`） | token 数组，上限 512；元素闭集见下 |
| `walls` | 否（默认 `[]`） | 墙数组，上限 2048；元素闭集见下 |
| `source_refs` | 否（默认 `[]`） | 资源级源引用，四字段闭集与节点相同（§13.6）；供基础层场景投影消费 |

`tokens[]` 元素键闭集（不含 `name`）：

| 键 | 必填 | 说明 |
|---|---|---|
| `token_id` | 是 | 同一 `scene` 内唯一的 slug（≤120 字符） |
| `x` / `y` | 是 | 有限数值（非 bool）坐标 |
| `npc_ref` | 否 | 形如 `"npc:<npc_id>"`，必须解析到 `adventure.npc_entities` |
| `disposition` | 否 | 非 bool 整数（FVTT 倾向值） |
| `hidden` | 否 | bool |

`build` 会从 `tokens[].npc_ref` 去重保序推导场景实体的 `npc_refs`（如 `["npc:clerk_avery"]`），供自由场景投影把驻场 NPC 作为在场资源；不要在 Plan 的 `scenes[]` 手写 `npc_refs`（闭集外键会报 `plan_unknown_field`）。

`walls[]` 元素键闭集：

| 键 | 必填 | 说明 |
|---|---|---|
| `wall_id` | 是 | 同一 `scene` 内唯一的 slug（≤120 字符） |
| `x0` / `y0` / `x1` / `y1` | 是 | 有限数值端点坐标 |
| `door` / `door_state` | 否 | 整数 `0..2`（`door` 默认 `0`） |

### 13.3 `adventure.npc_entities[]`

| 键 | 必填 | 说明 |
|---|---|---|
| `npc_id` | 是 | 小写 slug（≤120 字符），列表内唯一；节点用 `npc_refs: ["npc:<npc_id>"]` 引用 |
| `name` | 是 | 非空名称 |
| `description` | 否 | 字符串描述；NPC 扮演与知识边界长文放源块并经 `source_refs` 引用（推荐，§13.6），或 legacy `world.book.entries` |
| `source_refs` | 否（默认 `[]`） | 资源级源引用，四字段闭集与节点相同（§13.6）；`build` 原样写入 `npc` 实体，经 R1 场景投影消费（如条件 `narration`、`resolution` 规则与 `reference` 真相） |
| `actor_view` | 否 | NPC 显式角色视图：`{"knowledge_refs": [...], "dialogue_refs": [...]}`，值为裸 `source_block:<id>` / `source_section:<id>` 目标 ref（各 ≤16），必须已在源文库中且属于该 NPC 自身 `source_refs`；`build` 原样写入 `npc` 实体，供角色规划与对白写手白名单消费（R3b-5），不复制正文、不改变 `source_refs` 闭集 |

只允许上述 5 键（`role`、`statblock_id` 等无 bundle 实体消费者的键一律拒绝）。`scenes` 与 `npc_entities` 各不超过 256 条。

### 13.4 `adventure.handouts[]`

| 键 | 必填 | 说明 |
|---|---|---|
| `handout_id` | 是 | 小写 slug（≤120 字符），列表内唯一；reveal 用 `ref: "handout:<handout_id>"` 引用 |
| `name` | 是 | 非空名称 |
| `description` | 否 | 字符串描述 |
| `asset_id` | 否 | 若写必须解析到 `media.assets` 中 `handling: "packaged"` 且 `role: "handout_image"` 的资产（`handout_image` 是 v2 专属媒体角色，v1 仍只接受 `scene_image`/`portrait`） |

`handouts` 不超过 256 条。`media.assets` 中 `handout_image` 同样要求 `kind` 合法、路径在 `media/` 下且后缀为 PNG/JPEG/WebP。

### 13.5 节点 `gm_notes`、`on_complete` 与图严格度

- 节点闭集 = v1 `_NODE_KEYS` + `gm_notes` + `on_close`；`gm_notes` 为可选字符串（≤4096 字符），进入 bundle 图节点。
- `nodes[].on_close`（R3b-4）：GM 裁定节点进入 `failed`/`closed` 终态时执行的专属后果，走 `validate_close_outcome`（仅 `world_op`/`progress_event`/`reveal`，禁止 `item_reward`/`currency_reward` 与完成转移），每节点 ≤16 条，不执行 `on_complete`。
- 节点 `scene_ref` 必须形如 `"scene:<scene_id>"` 且解析到 `adventure.scenes`；`npc_refs` 为 `"npc:<npc_id>"` 数组（≤16 项）且全部解析到 `adventure.npc_entities`。
- `nodes[].on_complete` 走 `src.adventures.outcomes.validate_outcome` 全 5 类校验并归一化，每节点 ≤16 条：
  - `world_op`（必须有非空 `op.op` 名称）；
  - `item_reward`：**只认 `ref`**（写 `item_ref` 别名是未知字段 blocker）；`ref` 写 `"item:<item_id>"`（或 `source` 为 `module:<plugin_id>` 的 ContentRef dict），`<item_id>` 必须在 `catalogs.items` 中；`quantity` 可选整数 `1..999`；
  - `currency_reward`：`amount` 整数 `1..10000000`；
  - `progress_event`：`kind` 为 `node_completed` / `objective_completed` / `milestone_reached`，`id` 非空且分别存在于图 `nodes` / `objectives` / `milestones`；
  - `reveal`：`kind` 为 `handout`（`ref: "handout:<id>"` 须声明于 `handouts`）或 `fact`（`ref` 须来自 `world_seed.facts` 或某节点 `world_op` 的 `set_fact`）。`audience` 默认 `"party"`。仅 `handout` 可指定 1..16 个去重 uid 字符串，`fact` 只允许全队公开。
- `world` 与 `world.template` 在 tactical profile 下必填；`world.book` 是可省略的 legacy 兼容输入，不是新模组的前置。`world.world_id` 非空；`source.files` 与 `source.sections` 非空；`adventure.milestones` 至少 1 条。
- 非 `ending` 且非 `reference` 节点不得是无出边叶子（否则报 `plan_leaf_node_forbidden`；`reference` 叶子允许）；`start_node_ids` 必须至少可达一个 `ending`（否则报 `plan_ending_unreachable`）。
- 静态检查零 blocker 时会投影 `graph_v2_from_plan` 并跑真实 `validate_graph_v2` 预演（失败报 `plan_graph_v2_invalid`）：例如 `choice_mode: "exclusive"` 的每条 transition 必须有唯一 `choice_id` 与 1..256 字符 `choice_label`，非 `exclusive` 不得带 `choice_id`/`choice_label`，`ending` 不能有 transitions 或 `node_completed` outcome，`public` 节点不能挂 `gm` 章节、`public` objective/milestone 不能引用 `gm` 节点。`source_pages` 保留在归一化 Plan 供 provenance 使用，但不进入 bundle 图实体。

### 13.6 `source_library` 与节点 `source_refs`（R2-1/R2-2 输入与编译契约）

正式嵌套形式为 `source_library: {sections: [...], blocks: [...]}`，不是顶层 `source_sections` / `source_blocks`：

- `sections[]`：`section_id`、`title`、`order` 必填，`parent_ref` 可选；父节必须存在、章节树无环，同父 `order` 唯一。
- `blocks[]`：`block_id`、`name`、`section_ref`、`order`、`text`、`provenance` 必填，`see_also_refs` 可选；`section_ref` 与交叉引用必须指向本库中对应类型的实体，同一 ID 可分别用于一个章节和一个正文块。
- 每个条目可声明 `resolution: "compile" | "index_only" | "dropped"`，缺省为 `compile`。`compile` 写入包内实体；`index_only` 写入实体但只允许被 `reference` 角色引用（其它角色触发 `source_role_not_allowed`）；`dropped` 不写实体，任何节点 `ref`、`see_also_refs`、`parent_ref`、`section_ref` 指向它都会触发 `source_target_dropped`。源文库非空时必须至少编译一个章节/块，且至少有一个块不是 `dropped`。
- `provenance` 为闭集 `{kind, revision?, relation?}`：`kind` 必填，取值 `authored` / `extracted` / `adapted`；`revision` 为正整数，`authored` 与 `adapted` 必填，`extracted` 可省略；`relation` 仅 `adapted` 允许且必填，取值 `translation` / `adaptation`。缺 `provenance` 一律 `plan_field_invalid`（不会按证据自动推断成 `extracted` 或 `authored`）。
- `evidence[]` 条件化：`authored` 必须省略或为 `[]`，不得携带物理证据；`extracted` / `adapted` 至少一项且按 `(page, char_start)` 有序，每项严格包含 `source_sha256`、`page`、`block_id`、`char_start`、`char_end`、`quote_sha256` 六键，上限 16 条。哈希为小写 64 位十六进制，且 `0 <= char_start < char_end`。`text_sha256` 只由编译器按精确 `text` 计算，Plan 不得写入。
- `source` 条件化：仅当所有块为 `authored`（原创计划）时可省略 `source`；存在任一 `extracted` / `adapted` 块时仍需非空 `source.files` 与 `source.sections`。
- `source_library` 与 `world.book.entries` 互斥：两者同时非空触发 `plan_source_library_conflicts_with_book`，避免重复 GM 正文通道。
- `source_refs[]` 每项严格为 `{ref, role, conditions?, usage_hint?}`；`ref` 形如 `source_block:<id>` 或 `source_section:<id>`，`role` 为 `narration` / `gm_guidance` / `resolution` / `reference`。`reference` 必填 GM-only `usage_hint`；`conditions` 复用既有 gate 词表。同一闭集同时适用于 `adventure.nodes[]`、`adventure.scenes[]` 与 `adventure.npc_entities[]`（bundle 层资源白名单 kind 即 scene/npc/encounter_catalog）；`index_only` 目标只允许 `reference`，`dropped` 目标不可引用，节点与资源同等报 `source_role_not_allowed` / `source_target_dropped`。
- 运行期投影（R1）：`narration` / `gm_guidance` 内联正文（单块 ≤1200 字符，超窗 fail closed）；`resolution` 进裁定层（每 active 节点 ≤1 个 resolution 块）；`reference` 与 `source_section` 只进带 `usage_hint` 的索引。`conditions` 按本局 world/progress 求值：不满足记 `excluded_by_run_state`，无法求值则保留为索引并记 `unresolved_conditions`。节点已确认呈现（presented）的 activation 不再重复内联该节点 `narration`；块的 `see_also_refs` 只展开一跳。

**编译产物**：`build` 把源文库编译进 `adventures/<chapter_dir>/content/source_sections/<id>.json` 与 `content/source_blocks/<id>.json`（`automation_level: "reference"`、`source_ref: "module:<plugin_id>"`），块实体原样复制 `provenance` 并现场写入 `text_sha256`；节点 `source_refs` 透传到 `adventure.json`，`scenes[]` / `npc_entities[]` 的 `source_refs` 透传到对应 `scene` / `npc` 实体。source-backed 包不写 `content/lorebooks/*`、`primary_lorebook_ref` 或 manifest `lorebooks` 贡献（写 `starter_lorebook: []`），legacy Book-only 包输出不变。`build` 结果含只带计数的 `source_report`。既无源文库又无 Book 时 `plan-check` 给 `plan_guidance_channel_missing` warning。

### 13.7 原创/叙事样例与确定性回合剧本

仓库自带两份不涉版权的规范样例，均为 Plan v2（`profile: "tactical"`）：

- `tools/df_import/examples/tavern_short/plan.json`：纯原创最小叙事（无 `source`、无页/evidence/媒体/场景/遭遇，`source_library` 全 `authored`），可直接 `build → doctor → package` 并安装开局。
- `tools/df_import/examples/lost_lighthouse/`：20–30 分钟叙事贯通样例，含 `plan.json`、合成 `source/`（`source_index.json` + `pages/` + `media/`）与 `turn_script.json`。`plan.json` 混合 `authored` 委托/场景/对白、跨页 `extracted`《灯塔维护记录》与 `adapted` 通告；三个 `scenes` 与四个 `npc_entities` 声明资源级 `source_refs`（含守塔人条件对白与揭穿 `resolution`），节点引用委托条款与维护记录，恢复灯塔有揭穿/物证/保密三种收束，另有并行走私收束。`forced_opening: false` 且 `verification.smoke_encounters: []`，不产出任何 Lorebook。
- `turn_script.json`（`schema_version: 1`）是确定性的连续回合剧本，`scenarios[].steps[]` 每步 `{id, action, expect}`：`action.type` ∈ `set_scene_anchor`（`scene_ref`）、`complete_node`（`node_id`、可选 `choice_id`、可选 `expect_error`）、`mark_presented`（`node_id`）、`expect_only`（仅校验）。`expect` 可断言 `active_nodes`、`completed_nodes`、`ending_node_id`、`facts`、`fact_visibility`、`reveals_handouts`、`reveals_facts`、`completed_objectives`、`completed_milestones`、`pending_reward_total` 与 `projection`（`scene_status`、`current_scene_ref`、`focused_node_ids`、`present_resource_refs`、`inline_refs`、`inline_refs_include`/`exclude`、`resolution_refs`、`excluded_refs_include`、`presented_narration_refs_include`、`reference_refs_include`/`exclude`、`reference_via_include`、`reference_via_forbid`）。R3/R4/R5 复用同一份样例与剧本，不得另造“网页专用/AI 专用/人类 GM 专用”的同故事假数据。
