# 阅读指南：把分页文本读成 `plan.json`

这份指南只讲「怎么判断与落笔」，字段取值与上限见 `plan-fields.md`，出错码见 `issue-codes.md`。

## 1. 先看 `extract` 给了什么

`extract <src.pdf> --out <run_dir>` 产出：

- `pages/page_NNN.txt`：每页文本层纯文本（`NNN` 从 `001` 起）。
- `source_index.json`：源文件 sha256、总页数、每页文本长度与候选标题（`headings`）、`text_pages` 计数、媒体文件统计。
- `media/` 与 `media_manifest.json`：内嵌图片（只留本地，绝不进包）。

先读 `source_index.json` 与每页前几行，确定：

1. 哪些页属于本次导入的章节（`source.sections[].pages` 用 `[start, end]`，页号以 PDF 物理页序从 1 开始，对应 `page_NNN.txt`）。
2. `module.language`（原文语言，如 `zh-CN` / `en`）、`module.name`（章节/冒险标题）、世界名与简介（`world.template`）。
3. 本区是「线性小章节」还是「枢纽 + 多个支线/可选遭遇」。这决定节点拆法。
4. 没有文本页（`text_pages == 0`）或 `no_text_layer`：**停止**，不要臆造。

> 版权与隐私：不要把 `pages/`、`plan.json`、媒体路径贴进聊天汇报；不要上传源文。

## 2. 读原文时建的结构清单

边读边在本子上列（或直接写成 Plan 草稿）：

- **地点/场景**：每一处会被叙事推进或作为枢纽的地点 → 一个或多个 `scene` 节点。
- **遭遇**：原文列出的战斗/危险 → `encounter` 节点 + `catalogs.encounters` + 每个敌人 `catalogs.monsters`。
- **可选支线**：原文说「可去/可探索」的支线 → `optional: true` 的节点，或只挂在枢纽的并行分支，不作为必经路径。
- **目标/里程碑**：章节主要目标（`objectives`）与阶段性节点（`milestones`）；只为**原文确实定义了进度**的项建，不要自己发明 gamification。
- **数据卡**：怪物、NPC 属性块 → 逐项抄录进 `catalogs`；特性先按 `references/monster-abilities.md` 的启用矩阵声明为 `ability_rules`（模组只改少量字段时可用 `base`+`overrides` 变体），矩阵外 / 抄不到的字段或特殊能力 → 降级进 `description` 并登记 `degradations`。
- **GM 秘密**：真相、隐藏动机、幕后剧情、房间秘密 → `gm` 节点或 `world.book` 的 `gm` 条目；绝不放 `public` 节点描述。
- **资料文本**：房间描述、背景、历史、遭遇战术 → `world.book` 条目（`gm` 默认）；长资料一律进 Book。
- **地图/图片**：`media.assets` 记清单；能转写的信息写进节点描述/Book，登记 `decisions` 或 `degradations`。
- **数值冲突/原文矛盾**：以原文为准并写 `decisions`（`kind: value_conflict`）。
- **不可建模规则**：复杂环境危害、特殊条件、需要自定义脚本的能力等 → `text_only`：写进对应怪物/节点 description 并在 `degradations` 指明 `where: description`（矩阵内可声明却只写文字不算达标）。

## 3. 节点拆法与图结构

节点 `type`：

- `scene`：地点/叙事场景，常见中间跳板。
- `encounter`：必经或可选的战斗节点，必须有 `encounter_ref`。
- `decision`：原文有明确分支选择的节点（可配 `transitions` 多个）。
- `objective` / `milestone`：把章节目标当作节点显式推进时使用（也可只作 progress 对象）。
- `reference`：常驻参考资料（通常 `visibility: gm` 且 `optional: true`，列为 `start_node_ids` 之一），玩家不可见、不占图推进。
- `ending`：仅原文确有结局时使用；`invent_endings: false` 时不建。

**构造顺序（推荐）：**

1. 先画主线：起点 → （强制开场遭遇）→ 枢纽/场景 → 后续场景 → 收束点。
2. 给每个 `scene` 写 `transitions: [{"to": "<下一节点>"}]`；枢纽节点可指向多个并行分支（默认 `choice_mode: parallel`），也可在原文明确「只能选一条」时用 `exclusive` + 每个 transition 的 `choice_id`/`choice_label`。
3. 可选支线节点设 `optional: true`。可选节点通常作为叶子（无出边）；不要让它挡在必经路径上。
4. 收束节点：
   - 无出边的节点会自动成为 terminal 候选。最少写一个 `verification.expected_terminal_nodes`，且列出的节点必须有出边为空。
   - 可选叶子、GM 常驻 `reference` 不算必经终点，不要放进 `expected_terminal_nodes`。
   - 如果章节原文没有「结束」节点（只是章节截断），用最后一个场景节点作为 terminal 并放入 `expected_terminal_nodes`；不要为了收尾发明 `ending`。
5. 起点：至少一个 `start_node_ids`。若 `source_policy.forced_opening: true`（默认），**公共起点必须只有一条无条件出边**，且直接指向强制开场 `encounter` 节点。所有其他公共节点都必须从该遭遇之后可达，不能有第二条绕过路径（否则 `forced_entry_bypassable`）。若有 GM 常驻参考资料节点（`visibility: gm`、`type: reference`、`optional: true`、无出边），也把它放进 `start_node_ids`；它不是公共节点，不影响强制入口判定，也不会被当成不可达。

**示例骨架**（对应 `example-plan.json`）：

```
arrival(scene)
  └─(唯一无条件边)→ cellar_rats(encounter)
                         ├─ on_complete: set_fact cellar.rats_defeated=true
                         │                objective_completed o_clear_cellar
                         │                milestone_reached m_clear_cellar
                         └─→ quiet_shore(scene, terminal)
gm_notes(reference, gm, optional)   # start_node_ids 之一，常驻 GM 参考
```

## 4. Gate 与 `on_complete`

- **优先用 `world.fact_equals`**。在会改变状态的节点 `on_complete` 里写：
  ```json
  {"type": "world_op", "op": {"op": "set_fact", "key": "mod.quest_heard", "value": true, "visibility": "gm"}}
  ```
  后续 transition 用：
  ```json
  {"to": "lost_wyrmling", "conditions": [{"type": "world.fact_equals", "key": "mod.quest_heard", "value": true}]}
  ```
- fact key 建议带模块前缀（`module.xxx`），并在 `adventure.world_seed.facts` 里声明初始值（通常 `false`）。`world_seed` facts 的 `key` 必须字符串、`value` 不要用嵌套对象/数组。
- **不要**让同一节点上的 gate 依赖本节点 `on_complete` 才完成的 objective/milestone（求值顺序：gate 先于 progress_events）。如果原文流程是「完成任务 → 开启下一个」，用 `set_fact` + `world.fact_equals`。
- 没有 `conditions` 的 transition 永远可走。不要给必走路径加多余门；有门就要有解锁它的 `set_fact`。
- 每个 gate 要有判别力：在满足与不满足两种状态下结果不同。不要写永真/永假条件（例如 `world.fact_equals` 的 `value` 与所有可能状态都不等）。
- `rules.*`（`rules.outcome`/`rules.party_level`/`rules.item_possession`）需要运行时求值；尽量不用。真要用时确认 `core:dnd2024`，并且仅在原文机制确实无法用 fact 表达时。

## 5. 数据卡转录（怪物 / NPC / 遭遇）

- 每个出现于遭遇的怪物都要有 `catalogs.monsters` 记录；遭遇的 `enemies[].ref` 写 `monster:<profile_id>`，`count` 为原文数量（1..20）。
- `hp`、`armor_class`、`speed`、六项 `abilities`、`attacks[]` 全部按原文数字抄；`attacks[].damage` 写成 `1d6+3` / `2d8` 形式（不要写 `1d6 + 3`、不要带空格；固定伤害改成 `NdM+K` 的合理表达要谨慎，抄不了就降级并在 description 写出原文）。
- 攻击加值 `attack_bonus`（-20..30）、射程/触及 `range`（5..600，单位尺，近战通常 5/10，远程按原文尺数）。
- 多攻击动作：每条攻击一条记录；原文的「多重攻击」次数在 description 里说明即可（运行时按 attacks 结算），或按需要重复条目——以不编造为原则。
- 原文有、契约未建模或支持矩阵未启用的能力（充能/动作型吐息、多重攻击、传奇动作、传奇抗性、施法、环境光照、区域几何、战前缩放等）→ 写进 `description`（文字），并在 `degradations` 登记：`target: "catalog:monster:<id>"`、`where: "description"`、`what` 说明降级了什么、`why` 写清缺哪个 trigger/效果/GAP。
- NPC 属性块放 `catalogs.npcs`，主键 `statblock_id`；非战斗 NPC 若无完整数据卡，不要凭空补数值——可只放 Book 条目或节点描述，或按原文最低限度建立（需登记 decision）。Plan v1 不产通用 NPC 记录，不要写 `npc_refs`；也不产场景记录，不要用 `scene_ref` 指向文字地点。
- 遭遇难度 `difficulty` 只能按原文/挑战等级合理选 `story` / `standard` / `challenging` / `lethal`；原文未给时按威胁程度判断并在 `decisions` 记一条。
- 引用 SRD 怪物只能作为抄写参考（`catalog-lookup --kind monster --name ...`），**不能**在遭遇里直接引用；必须在本包 `catalogs.monsters` 建对应记录。原文数值与 SRD 不一致时以原文为准并记 `value_conflict` decision。

## 6. 目标、里程碑与 `world_seed`

- `objectives` / `milestones`：每项 `{id, name, visibility, node_ids}`；`id` 在两个列表间也唯一；`node_ids` 引用存在的节点。它们主要出现在玩家场景目标投影中（`visibility: public` 才会给玩家看），名称不得含剧透。
- 在 `on_complete` 用 `progress_event`（`objective_completed` / `milestone_reached`）标记完成；不要漏掉已声明目标的完成路径，否则玩家看到永远未完成的目标。
- `world_seed.facts`：给 gate 用的事实起点。初始为 `false`/`0`/`""`；`visibility` 默认 `gm`，玩家可见的事实才用 `public`（且名字/value 不能剧透）。
- 不需要的 `entities`/`relations`/`processes` 留空数组；它们容易被世界状态拒绝（`chapter_progress_sim_failed`）。

## 7. Book、媒体与来源页

- **Book**（`world.book.entries`）是 GM/玩家资料库。每处关键地点、NPC、组织、历史、隐藏真相拆成一条；`name` 简短、`keywords` 放玩家/GM 会搜的词、`content` 150–500 字符、`visibility` 默认 `gm`；仅原文明确可公开的内容设 `public`。
- 条目的 `type` / `tier` 是自由分类标签（如 `location` / `npc` / `background`）；不是枚举，不会阻断，但保持语义一致。
- `source_pages` 全量尽量补齐：节点、目录记录、Book 条目、degradations、decisions 都写 `source_pages`（`[页号]`），便于回查与抽检。
- **媒体**：`extract` 的 `media_manifest.json` 列出每个资源的 `asset_id` / `source_page` / `file` / 尺寸。把 Plan `media.assets` 逐项映射：`asset_id` 保持 `extract` 的 id，`path` 写 `media/<file>`，`kind` 选 `map`/`illustration`/`decoration`/`unknown`，`handling` 选 `transcribed_to_text`（内容已转写到节点/Book）/`skipped`/`reference_only`/`unknown`，`confidence` 可填 0..1。**不要**把媒体放进节点 JSON 或插件。
- 地图若包含玩法信息（房间号、路线、比例尺），把信息转写进节点描述或 Book 条目，并在 `decisions`/`degradations` 记 `media_policy` / `media_transcription`。

## 8. 政策、降级、决策、未决问题

- 先应用默认政策（`forced_opening: true`、`invent_endings: false`、`value_conflict: source_wins`、`unmodeled: text_only`），在每个实际用到政策的地方记 `decisions`（如 `policy_forced_opening`、`unmodeled_text_only`、`world_policy_fixed`、`id_policy`、`media_policy`）。
- 每个 `degradations` 都要落到真实目标（见 `plan-fields.md` §8），并确保描述的落点确实写了对应文字。
- 原文有歧义但不阻断的写 `open_questions`，`blocking: false`（要写 `what` 和 `handling`）；只有无法用政策决定、继续会造出错误内容的，才临时标 `blocking: true` 并先向用户确认（确认内容不能泄露剧透）。

## 9. 自检清单（`plan-check` 前过一遍）

1. **数值复核（最重要）**：对每条怪物/NPC/遭遇，回读 `source_pages` 对应的 `pages/page_NNN.txt`，逐项核对 `hp`、`armor_class`、`speed`、六项属性、每条攻击的 `damage`/`attack_bonus`/`range`、遭遇的 `count`。`doctor` 查不出抄错（A5 风险）——这一步只能靠你自己。
2. `plan_version: 1`；`plugin_id` 小写 kebab；`world_id` ASCII slug；所有 id 唯一；无未知字段。
3. `node.type: encounter` 都有 `encounter_ref` 且对应遭遇；每个敌人 `monster:<id>` 都有怪物。
4. 从 `start_node_ids` 出发所有节点可达；每个非终点、非 optional、非 gm reference 节点都有出边；至少一个合法终点并在 `expected_terminal_nodes`；无 `ending`（除非原文确有结局）。
5. `forced_opening: true` 时不存在绕过强制遭遇的路径。
6. 所有 gate 都是 `world.fact_equals` 优先，且其 fact 在 seed 或更早节点 `on_complete` 中被设置；没有同节点自指。
7. 节点 `description` 都 ≤700 字符（绝不超过 4096）；没有把秘密写进 public 节点/字段。
8. `verification.smoke_encounters`：至少包含强制开场遭遇；若遭遇 ≥2，至少列 2 场。
9. `degradations` / `decisions` / `open_questions` 的 `id` 唯一，target 存在且 `where` 匹配。
10. `Book` 至少 1 条 `gm` 条目；`module.name` / 世界标题/简介不含剧情秘密。

## 10. 从 `plan.json` 到交付

```bash
python scripts/df_import.py plan-check "$RUN/plan.json"
python scripts/df_import.py build "$RUN/plan.json" --out "$RUN/build/<plugin_id>"
python scripts/df_import.py doctor "$RUN"
# 若有 blocker：读 issues[].code/path/fix → 改 plan.json → 重新 plan-check/build/doctor
python scripts/df_import.py package "$RUN/build/<plugin_id>" --out "$RUN/dist"
python scripts/df_import.py report "$RUN"
```

- 迭代时只改 Plan；每改必重跑 `build` 再 `doctor`。
- `doctor` 慢（真实装配 + 两场无头战斗约十几秒）是正常的。
- `doctor` 输出写在 `$RUN/doctor_report.json` 与 `$RUN/issues.json`；`package` 产物在 `$RUN/dist/<plugin_id>-<version>.dfplugin`（附 `.sha256`）；`report` 写 `$RUN/report.json` 与 `$RUN/private/import_record.json`。
- 交付给玩家：只读 `report.json` 报标题/版本/计数/doctor 汇总/sha256/安装与开局步骤/已知限制。不要展示 Plan、Book、页面文本、怪物或剧情。
- 已交付包需要修订：`revise` → 写回新 Plan → 全套重跑 → 产出**新** `.dfplugin`（新 plugin id/world id/version），旧包与旧存档不动。
