# 5E 2024 SRD 内容来源映射

本文件记录 `templates/rulesets/dnd2024_srd` 中角色创建与成长内容的来源边界。可执行内容只取自官方发布的 System Reference Document 5.2.1；快速角色预设及推荐文案、人设建议与中文摘要为 DiceFrame 原创（详见 `legal/ATTRIBUTION.md`）。

官方入口：https://www.dndbeyond.com/srd

## 版本与许可

- 内容快照：`srd-5.2.1+r5`
- 许可：Creative Commons Attribution 4.0 International（CC BY 4.0）
- 精确归属文本：`templates/rulesets/dnd2024_srd/legal/ATTRIBUTION.md`
- 页码含义：`source_ref` 中的 `pNN` 是 SRD 5.2.1 文档印刷页码。

## 角色创建来源

| 内容 | 数量 | SRD 5.2.1 页码 | 备注 |
| --- | ---: | --- | --- |
| 属性 | 6 | p21 | 属性、标准数组、27 点购点与随机生成 |
| 技能 | 18 | p9 | canonical 技能与对应属性 |
| 标准语言 | 19 个语言实体 | p20 | 包含通用语与怪物/异界语言条目 |
| 职业 | 12 | p28、31、36、41、47、49、53、57、61、64、70、77 | 一级核心特质、熟练、生命骰、装备和建议属性 |
| 物种 | 9 | p84–86 | Dragonborn、Dwarf、Elf、Gnome、Goliath、Halfling、Human、Orc、Tiefling；合计 33 条特性行（29 个唯一 id），`locales/{zh-CN,en}/species/<id>.json` 的 `labels`/`descriptions` 覆盖全部特性名称与原创简介；`species[].trait_rules[]` 声明 32 条 deterministic / 1 条 guided（见下文“物种特性自动化边界”） |
| 背景 | 4 | p83 | Acolyte、Criminal、Sage、Soldier |
| 专长 | 21 | p87–88 | 起源 7、战斗风格 4、通用 3、史诗恩惠 7；每项在 `locales/{zh-CN,en}/feats/<id>.json` 有一句原创摘要（21/21） |
| Magic Initiate 牧师选项 | 7 戏法、15 个 1 环法术 | p38 | 作为专长的受约束选择表保存 |
| Magic Initiate 德鲁伊选项 | 11 戏法、18 个 1 环法术 | p44 | 作为专长的受约束选择表保存 |
| Magic Initiate 法师选项 | 15 戏法、30 个 1 环法术 | p79 | 作为专长的受约束选择表保存 |
| 武器 | 39 | p90–92 | 角色创建与战斗共用的武器档案 |
| 护甲 | 角色创建子集 | p92 | AC 派生所需条目 |
| 工具 | 32 | p93–94 | 细分工匠工具、乐器、套装与职业工具选择；工具表另存于装备文本目录（36 条） |
| 冒险装备 | 86 条装备文本目录条目（含 7 条无描述项） | p95 起 | 起始装备闭环所需条目；装备包 33 个 |
| 物品 | 183 | 见各条目 `source_ref` | 115 件凡俗物品 + 68 件魔法物品（含 16 个通用附魔层条目与 6 件永久属性手册/宝典）；`locales/{zh-CN,en}/items/<id>.json` 覆盖 183/183 的名称与原创描述（33 个工具物品名沿用或对齐 2024 术语表） |

## 成长、法术与休息来源

| 内容 | 数量 | SRD 5.2.1 页码 | 自动化边界 |
| --- | ---: | --- | --- |
| 职业成长表 | 12 × 20 级 | p28–79 | 特性获得等级、熟练加值、职业轨道和法术位确定性派生 |
| SRD 子职 | 12 | 各职业章节 | 每职业唯一开放子职，选择与获得等级确定性验证，具体能力多为 guided；`locales/{zh-CN,en}/subclass_catalogs/srd_subclasses.json` 的 `summaries` 提供 12 条原创简介 |
| 职业特性目录 | 237 行 / 207 个唯一 id / 24 个 owner（12 职业 + 12 子职） | p28–79 | 每行记录最小 canonical 参数：最低等级、职业资源引用、标量参数、装备前提与 combat capability 声明；每行带英文 `summary`，`locales/{zh-CN,en}` 的 `summaries` 映射以 `owner:feature_id` 为键（237 个）提供本地化展示摘要；行内另有 18 个特性名称的本地化 `labels` 补全 |
| 法术索引 | 339 | p99–319 | `content/spell_catalogs/srd_spells.json` 只含机械字段：名称键、环位、学派、职业列表、施法时间、距离、成分、仪式、专注、持续时间和来源页；展示名与描述不在索引行内 |
| 法术描述正文 | 339（其中 103 条带升环段） | p99–319 | `content/spell_catalogs/srd_spell_descriptions.json` 从 dnd5eapi 的 2024 法术端点转录 SRD 5.2.1 法术描述全文（CC-BY-4.0，见 ATTRIBUTION）；`locales/zh-CN` 的 `descriptions` 是 DiceFrame 自译改编（339 键全覆盖），`locales/en` 是英文镜像 |
| 短休与长休 | 2 | p185、p188 | HP、生命骰、法术位、专注、力竭和职业资源恢复 |
| 装备文本目录 | 2 套（`srd_adventuring_gear` 86 条、`srd_tools` 36 条） | p93 起、p95 起 | 只读参考目录；`locales` overlay 目前未含该目录的正文翻译 |

## 物种特性自动化边界

- 规则来源：SRD 5.2.1 p84–86 的 33 条特性行（29 个唯一 id）。`species[].trait_rules[]` 是本快照新增的 canonical 可选声明字段（可为空数组或缺省）；每个规则行以 `source_ref = species:<species_id>:<rule_id>` 稳定寻址，等级门槛按角色总等级比较，选项条件读取既有 `species_choice_answers`，不新增玩家选择字段。
- 总计 33 条 deterministic，覆盖全部 9 个物种。该计数与 `docs/rulesets/dnd2024/AUTOMATION_COVERAGE.md` 和 `content/species/*.json` 一致。
- deterministic 分布（按物种）：Dragonborn 5/5、Dwarf 4/4、Elf 5/5、Gnome 3/3、Goliath 3/3、Halfling 4/4、Human 3/3、Orc 3/3、Tiefling 3/3。

- 歌利亚身强力壮（`powerful_build`，deterministic）：`trait_rules` 同时声明 `check_advantage`（结束受擒状态 STR/DEX 检定优势，行为未改）与 `carrying_capacity`（`size_steps: 1`）。`SpeciesTraitResolver.carrying_capacity_size_steps` 只汇总激活规则的 `size_steps`，不按物种/特性名分支；`size_steps` 只放大 `carrying_capacity_lb`（实际体型上移一档并封顶 Gargantuan：中等 STR 16 → 480，`large_form` 生效为大型后 → 960），`push_drag_lift_lb` 仍按实际体型（中等 STR 16 → 480，大型 → 960）。
- 载重系统（SRD 5.2.1 Carrying Capacity，p188）：`content/items/*.json` 可选 `weight_lb` 是单个单位重量（非整组/整包显式总重），形状校验拒绝布尔、字符串、负数、NaN/Inf、超过 6 位小数与数组/对象，缺失或 `null` 表示未知；附魔层不得声明 `weight_lb`（`BASE_OWNED_FIELDS`），`resolve_item` 合并时继承基础物品重量。SRD 5.2.1 装备表抄录：115 个普通物品中 112 个有重量（`arrows` 1 磅/20 支 = 0.05、`bolts` 1.5 磅/20 支 = 0.075、`dart` 0.25、`spellbook` 按 SRD 独立条目记 3 磅、其余三个 book 条目按 Book 5 磅、`entertainer_pack` 58.5、`parchment`/`sling`/`gaming_set` 等 `—` 记 0），`artisans_tools`、`musical_instrument`、`holy_symbol` 因 SRD 标 Varies 且未限定形态保持未知，执行报告单列；50 个起始装备引用中 47 个有重量，3 个泛型引用出现在对应起始包角色的 `unknown_weight_item_refs`；魔法物品仅 `potion_of_healing` 有 SRD 装备表明确重量（0.5 磅），其余魔法物品/附魔层由 base 继承或在 SRD 无重量时保持未知。`character/carrying.py` 为纯函数：`carried_weight_lb`（`Decimal(str)` 累加，单位重 × qty + `coins_gp / 50`，qty ≤ 0 跳过，非法/缺失重量记入排序去重的 `unknown_weight_item_refs` 且不计入重量）、`carrying_capacity_lb(strength, size, size_steps)` 与 `push_drag_lift_lb(strength, size)`（未知体型/非法力量返回 0 fail closed）。`carrying_state` 输出 `derived.carrying = {carried_weight_lb, carrying_capacity_lb, push_drag_lift_lb, remaining_lb, over_capacity, unknown_weight_item_refs}`（数值 half-up 至 2 位小数、整数不带 `.0`，`remaining_lb` 可为负，`over_capacity` 用未舍入精确值比较）。刷新路径：建卡 `derive`（按 `item_grants` 与两类起始包 `coins_gp`）、live `reconcile` 与 canonical-only `reconcile_canonical`（统一 `owned_item_instances`，实际有效体型取 `effective_character_size`，含 `large_form` 的 `long_effect` 覆盖，并纳入幂等短路比较）、GM 属性/金币调整（`_apply_gm_adjustment`）。工作台角色卡 `sheet._equipment_section` 在物品条目后追加 `equipment:carrying`（`authoring` 双语 `entry.carrying`/`entry.carrying_value`/`entry.carrying_unknown`，旧卡缺 `derived.carrying` 时即时计算、不回写 canonical（首次 reconcile 前若已有 `equipment.items`，数字只含已装备物品与金币，背包 `item_grants` 不并入，是展示下界））。不新增 canonical 顶层字段、不升 `schema_version`；超载只是派生展示，不修改速度、不施加条件/资源惩罚，拖拽/抬起/推动超过载重上限时 Speed 至多 5 尺的规则仍留 GM 现场裁定；容器/车辆/存放地点与 2014 式负重分级不在本模型内。
- 精灵出神（`trance`，deterministic）：`rest_duration` 声明 4 小时长休；`rest_awareness` 声明出神角色在长休中保持意识；主持人依据角色是否察觉开战决定突袭；`magic_sleep_immunity` 阻断任何条件项带 `meta.magic_sleep: true` 的 `condition.applied`（落 `condition.blocked`，`reason: immune`、`blocked_by: species:elf:trance`）。2024 `Sleep` 法术的失能与二次昏迷条件均带该标记；后续睡眠类法术/特性在自身条件项写同一标记即可被同一规则覆盖，普通昏迷不受影响。
- 矮人石中精妙（`stonecunning`，deterministic）：`trait_rules` 声明 `tremorsense` 效果（60 尺 / 10 分钟，附赠动作，次数=熟练加值、长休恢复）；激活前由 GM 通过 `combat.set_surface`（或 AI 工具 `set_surface`）现场确认目标表面接触为 `stone`（位于或触碰石质地面/墙/天花板），未确认或 `air`/`other` 一律拒绝。激活后写入 `long_effects["species:dwarf:stonecunning"]`（世界时钟 +10 分钟），角色视图 `senses` 多出 `{"code": "tremorsense", "range_ft": 60, "source": "species:dwarf:stonecunning"}`：它是非视觉感官声明——`obscurement` 视觉梯只用 darkvision/blindsight/truesight/devils_sight，`invisible.attack_modes.negated_by` 也不含 `tremorsense`，所以隐形攻击优劣势与视觉遮蔽一律不变。定位只做隐私投影/提示：内部演员视图 `view["tremorsense_targets"]` 与对外权威视图 `combat["private_senses"]["tremorsense_targets"]`（仅向震颤感知持有者本人及 GM 暴露，不进入公共 `combat["actors"]`）列出 GM 同样确认为 `stone`、位于已放置位置且 60 尺内的其他存活玩家/敌人（含隐形；观察者昏迷或阵亡返回空，目标已阵亡不列入）；两端的表面声明在同一场战斗内有效（`combat["surfaces"]`，仅向 GM 投影、随战斗结束清空、不落角色卡），GM 需在生物离开石面或进入空中时更新声明；任一端没有位置或未声明石面均 fail closed 不列入。定位事实不进入目标选择、隐匿判定或攻击修正。
- 侏儒血系（`gnomish_lineage`，deterministic）：森林侏儒 `minor_illusion` 戏法与常备 `speak_with_animals`（熟练加值池/长休恢复）；岩侏儒 `mending` 与 `prestidigitation` 戏法授予，两条都补了 `spell_adjudication`（`gm_text` 叙事裁定，`prestidigitation` 目标 kind `other` 仅脱战施放，`mending` 1 分钟施法仅脱战施放）。发条装置：`rock_gnome_clockwork_device` 声明 `{"kind":"clockwork_device","minutes":10,"lifetime_minutes":480,"max_devices":3,"size":"tiny","armor_class":5,"hit_points":1}`（`trigger: "activity"`）；脱战呈现为 `class_capability` 造物行（载荷 `device_function`，13 个 effect:option 码，选定的效果与选项写入装置记录），10 分钟活动由 `time_cost_seconds = creation_seconds` 推进世界时钟；装置记录存于角色 canonical `clockwork_devices`（映射 device_id → `{id,effect,option,created_at,expires_at,armor_class,hit_points,size,source_ref}`，新事件 `dnd2024.clockwork_device.created/dismantled` 落账，到期按世界时钟惰性过滤），最多 3 个存活装置否则拒绝。激活：创造者或战斗内 5 尺内（触碰）的其他玩家/伙伴可在动作坞看到 `clockwork_device_activate:<device_id>`（附赠动作），结算发审计事件 `dnd2024.clockwork_device.activated`（`{actor_id,owner_id,device_id,effect,option,function,source_ref}`，不改状态；复现的魔法伎俩效果由桌面/`gm_text` 叙事裁定）；拆除 `clockwork_device_dismantle:<device_id>` 仅创造者可用（操作动作），发 `dnd2024.clockwork_device.dismantled` 移除记录。边界：装置无独立世界位置，按由创造者携带处理（触碰=与创造者 5 尺内；脱战无地图时队伍成员均可触碰、由桌面判邻近）；不能放置/交付/拾取/被攻击破坏（AC 5、HP 1 仅记录）；脱战造物仅在脱战可用，战斗内能力被 `out_of_combat` 前置拒绝；装置不产生光照/场景事实；物品残破与修复、弹药回收分别登记 GAP-116/GAP-117。
- 通用生物空间规则与半身人（deterministic）：`movement_space` 为移动门（`spatial.check_move`）、移动价（`terrain.move_cost_ft`）与可达投影（`terrain.reachable_cells`）提供同一套占格/穿越/困难地形判定。2024 规则：可穿过盟友、带 Incapacitated 的生物、Tiny 生物、或与自身相差至少两级的生物；他人空间为非 Tiny/非盟友的困难地形（与泥地不叠，按 `difficult_terrain_immune` 豁免）；不能停在他人空间（`GRID_MOVE_CELL_OCCUPIED`），不可穿过的途中占格报 `GRID_MOVE_BLOCKED_BY_CREATURE`；可达投影按一次直线移动计算（绕墙/绕生物需分开移动），与门禁及事件价格同源；1×1 以外的移动者按整块底座逐步展开（只计入新进入的格子），阻挡与困难地形计价都覆盖底座扫过的格子；阵亡/击败（`dead`/`defeated` 或敌人 0 HP）不再阻挡，隐形生物不作为天生善匿的遮蔽物。半身人灵巧（`creature_space_passage`）把可穿行范围扩到任意更大生物（仍付困难地形、仍不可停）；天生善匿（`creature_obscurement`）让躲藏前置在仅被至少大一级生物挡住（敌人锚点到角色锚点直线穿过其占格）时可用，且只跳过被该生物遮挡的敌人视线（视线段须正长度穿过占格，仅擦过格角不算），不改 `visible_cells`/掩护/攻击与法术视线。回合结束时与另一生物同格而倒地的条款在现有移动链无落点（自愿移动禁止停入、强制/传送选格避开占格），未单独建模。已知边界：借机攻击窗口沿用起点/终点距离判定（仅起点 ≤5 尺且终点 >5 尺才触发），直线路径途中穿过敌人但不从相邻位置出发的走位不会触发借机攻击。
- 持久化与兼容：新增三处 canonical 可选字段（均可缺省、不升 `schema_version`）——`resources.species.<resource_id>`（`{current, maximum, source_ref}`，首次同步建满，成长/短休/长休按 `uses.recovery` 维护）与 `spellcasting.species_cantrips`（`rule_id -> "spell:<id>"`，仅高等精灵长休替换法师戏法）与 `clockwork_devices`（发条装置记录）；非法引用 fail closed，旧档缺字段按空/默认读取。
- 英雄激励不是物种特性条目（不改变 33/32/1 计数）：状态沿用既有 `heroic_inspiration`，新增 `dnd2024.heroic_inspiration.spent` 核销事件与可选 `heroic_inspiration_transfer` 溢出转赠决策，只服务玩家角色的 D20 检定窗口。
- 受伤后反应与通用触发窗口（GAP-65 关闭）：reducer 在统一伤害落点（豁免/自动/区域/持续伤害与攻击命中伤害）挂起伤害并开 `kind: trigger_window`（`trigger: after_damage`），同一窗口汇总歌利亚 `on_damaged_reaction`（`damage_reduction_reaction` / `retaliate_damage`）与声明 `mode: damage_reaction`、`trigger: after_damage` 的法术 offer（含物种免费次数池与法术位选项），全部 offer 共用一次反应（`max_picks: 1`）；`hellish_rebuke` 由该 mode 落地（60 尺、Dex 豁免、2d10 火焰、成功半伤、升环 1d10），只可在受伤后反应施放、不可经 `cast_spell` 直施。攻击命中路径仍先用既有 `hit_reaction_spell` 窗口；其 `species_reaction_handled` 标记只抑制重复的物种 offer，法术 offer 仍会在伤害落地后开窗。旧 `species_damage_reaction` 待决决策保留解码兼容；`hit_by_attack` 等其余触发器的收编与主动动作框架（GAP-43）保持独立。
- 物种授予的叙事戏法（`dancing_lights` 卓尔、`druidcraft` 木精灵、`thaumaturgy` 提夫林，均为 deterministic 授予）：各补一条 `spell_adjudication`（`guided`、单 `gm_text`、`required: true`；`dancing_lights` 目标 `place`，另两条 `other`），经既有 OPEN-S1/S2 裁定管线脱战施放并等 GM 答复；战斗内由 target kind 门拒绝。`thaumaturgy` 轰鸣之声的威吓检定优势写入 hint 由 GM 裁定体现，`dancing_lights` 的 10 尺微光不落 `scene.light_sources`；`spell_gap.json` 仍保留三条 `narrative` 记录。

## 战斗来源与原创预设

| 内容 | 数量 | SRD 5.2.1 页码 | 自动化边界 |
| --- | ---: | --- | --- |
| 战斗核心 | 1 套状态机 | p24–27 | 先攻、回合、动作经济、移动、距离、攻击、伤害、治疗、条件、专注、反应和濒死的权威结算 |
| 武器档案 | 39 | p90–92 | 从角色实际装备解析攻击、伤害、距离与类别，不信任客户端数值 |
| 常用法术效果 | 107 条 `spell_effects` / 30 条 `condition_effects` | p99–319 | 只对效果目录内法术做确定性命中/豁免、伤害/治疗、升环、条件和专注结算；未落地法术记入 `spell_gap` 账本 |
| 条件 | 16 种 | p24–27、附录 | 状态效果与持续/重复豁免规则 |
| 训练敌人参考 | 3 | p290、p325、p364 | 只取原创战斗参考与独立冒险所需的 Goblin、Skeleton、Wolf 档案 |

所有来自 SRD 的实体都必须携带非空 `source_ref`。Bundle 加载器会拒绝缺少来源、无法解析的内部引用、未知效果原语和可执行代码字段。

## DiceFrame 原创内容

以下六个快速角色预设仅组合 SRD 选项，其名称、推荐理由和角色定位文案为 DiceFrame 原创，不是 SRD 正文：

- `curious_arcanist`
- `kindly_bulwark`
- `lucky_scout`
- `relentless_vanguard`
- `stalwart_guardian`
- `woodland_guide`

它们使用 `diceframe-original:` 来源命名空间，服务端测试会逐一执行 validate、derive 与 finalize。

四个背景（Acolyte、Criminal、Sage、Soldier）的人设建议 `persona_suggestions` 为 DiceFrame 原创灵感短句（每槽 3–4 条，中英文各自撰写），由 CWB2 读取者投影为 `original:<background_id>:suggested-characteristics`，不是 SRD 正文。

职业特性目录的 237 条 `summaries` 中，英文镜像取自 canonical 行的英文 `summary`，中文摘要为 DiceFrame 自写的简明展示文本；它们只是展示层文本，不进入机制判定。

专长摘要（21）、子职简介（12）、物种特性的名称与简介（33 行 / 29 个唯一 id）以及物品名称补全与描述（183）同样为 DiceFrame 原创简明文案，不逐字复制 SRD 或第三方译文；它们只进入 locale overlay，不改动 `content/` 的机制字段。

Ruleset Bundle 中两个通用战斗参考 `goblin_patrol`、`crypt_pair` 的编排、难度提示和说明为 DiceFrame 原创；其中引用的怪物数值按上表追溯到 SRD。

三章短冒险 `core:lanterns_of_greymoor`（《灰沼失灯记》）及其专属遭遇 `first_skirmish` 位于独立 `templates/adventures/lanterns_of_greymoor/`。场景、NPC、任务、线索、物品、关系、提示、选择与结局全部为 DiceFrame 原创，使用 `diceframe-original:dnd2024-adventures/lanterns-of-greymoor`，不复制任何第三方冒险文本。

## 本地化边界

- canonical JSON 不放展示名称或翻译正文；唯一例外是 `content/spell_catalogs/srd_spell_descriptions.json` 保存的英文 SRD 原始散文（纯展示目录，机制从不读取它）。
- `locales/zh-CN` 的中文说明由 DiceFrame 自行编写和翻译，不复制第三方中文站点；法术描述为 SRD 5.2.1 的 CC-BY-4.0 翻译改编，署名与修改说明见 `legal/ATTRIBUTION.md`。
- `locales/en` 显式覆盖中文拥有的全部展示字段，避免英文界面回退为中文（加载顺序为 canonical core → default locale zh-CN → requested locale）。
- locale overlay 允许的顶层字段共 12 个：`name`、`description`、`descriptions`、`summary`、`summaries`、`hint`、`recommendation_reason`、`tutorial`、`labels`、`text`、`guided_choice`、`persona_suggestions`，不得修改 mechanics 或 canonical identity；映射类字段必须整体覆盖。

## 语言覆盖现状

- 支持语言：`zh-CN`、`en`（`manifest.supported_locales`）；`ja`、`de`、`ru` 缺少规则包 locale 文件时回落英文。
- 双语的展示内容：法术名与法术描述（339）、职业特性名与摘要（207 个唯一 id / 237 条）、技能、属性、语言、职业名、物种名与摘要及特性文本（33 行 / 29 个唯一 id）、背景名/摘要/人设建议、专长名与摘要（21）、物品名与描述（183）、子职名与简介（12）、装备包名、工具名、规则模板的 `difficulty_instructions`。
- 尚未双语的内容（另立切片）：装备文本目录正文（冒险装备 86 条 + 工具 36 条）；快速角色预设的重做与扩展另行讨论。

## 尚未纳入此快照

本快照不包含完整怪物图鉴、完整装备图鉴正文翻译、第三方冒险或全部法术/职业/物种/专长效果自动化。只有已由运行时执行并有测试覆盖的条目标记为 deterministic；其余保持 guided/reference。
