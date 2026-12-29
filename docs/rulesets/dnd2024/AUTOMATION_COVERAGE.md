# 5E 2024 SRD 自动化覆盖清单

`automation_level` 表示 DiceFrame 当前对实体的实际处理能力，而不是长期路线图：

- `deterministic`：当前运行时可从 canonical 选择确定性验证或派生。
- `guided`：结构化保存并要求玩家完成选择；尚未自动执行其全部游戏内效果。
- `reference`：只提供合法引用或展示，游戏内效果需要人工裁量。

## M6 角色、成长、战斗与新手战役快照

| 实体目录 | 总数 | deterministic | guided | reference |
| --- | ---: | ---: | ---: | ---: |
| abilities | 6 | 6 | 0 | 0 |
| backgrounds | 4 | 4 | 0 | 0 |
| classes | 12 | 0 | 12 | 0 |
| equipment_packages | 33 | 33 | 0 | 0 |
| feats | 6 | 1 | 5 | 0 |
| items | 50 | 33 | 0 | 17 |
| languages | 10 | 10 | 0 | 0 |
| skills | 18 | 18 | 0 | 0 |
| species | 9 | 9 | 0 | 0 |
| species traits | 33 | 33 | 0 | 0 |
| tools | 32 | 32 | 0 | 0 |
| quick character presets | 6 | 6 | 0 | 0 |
| class progression rows | 240 | 240 | 0 | 0 |
| subclass catalog entries | 12 | 0 | 12 | 0 |
| spell metadata rows | 339 | 339 | 0 | 0 |
| advancement feats | 13 | 2 | 11 | 0 |
| rest policies | 2 | 2 | 0 | 0 |
| class feature catalog (Monk, Paladin) | 2 | 2 | 0 | 0 |
| combat weapon profiles | 15 | 15 | 0 | 0 |
| deterministic spell effects | 31 | 31 | 0 | 0 |
| original encounter presets | 3 | 3 | 0 | 0 |
| original starter adventures | 1 | 1 | 0 | 0 |

## 当前确定性边界

已确定性完成：

- 一级角色草稿合法性。
- 标准数组、27 点购点和受约束的 4d6 取高三点数录入。
- 背景 +2/+1 或 +1/+1/+1。
- 职业、物种、背景、技能、工具、语言、起始装备和体型选择。
- 9 个物种实体与 33 条物种特性行：`species[].trait_rules[]` 声明与 `SpeciesTraitResolver` 解析；9 个全确定性物种（龙裔、精灵、人类、兽人、提夫林、半身人、矮人、歌利亚、侏儒）与 33 条 deterministic 特性覆盖静态被动（伤害抗性、条件目的豁免优势、结束受擒检定优势、载重体型步进、速度/感官覆盖）、长休授予、主动与触发能力（临时 HP、不屈回 1 HP、飞行、大型形态、巨人先祖六选项、龙裔吐息、矮人石中精妙震颤感知）、物种法术授予与高等精灵长休换戏法、半身人幸运转自然 1 重掷；精灵出神（`trance`）按角色 4 小时长休，休息期间保持意识，主持人依据角色是否察觉开战决定突袭，并免疫带 `meta.magic_sleep: true` 标记的魔法睡眠效果（2024 睡眠术两段条件均带标记，后续睡眠类法术沿用同一标记）；矮人石中精妙（`stonecunning`）由主持人通过表面裁定（`combat.set_surface` / AI 工具 `set_surface`）现场确认角色位于或触碰石质表面（`stone`）后，以附赠动作激活 60 尺震颤感知 10 分钟（`long_effects` 计时），次数等于熟练加值、长休恢复；震颤感知只作非视觉感官声明，不参与遮蔽视觉梯、不解除 Invisible 的攻击修正，`tremorsense_targets` 仅通过隐私视图（`private_senses`）向持有者本人与 GM 投影提示同处石面的 60 尺内其他存活生物（含隐形，非空中），未确认/空中/其他表面/未放置位置一律不列入；半身人灵巧（`halfling_nimbleness`）通过 `creature_space_passage` 允许穿越任意更大生物空间（仍不能停留）；天生善匿（`naturally_stealthy`）通过 `creature_obscurement` 允许躲藏时仅以至少大一级的生物遮蔽视为隐蔽（仅作用于躲藏前置，不改变通用视线/掩护）；两者与 2024 通用穿越生物空间规则（盟友、失能、Tiny、相差两级体型可穿过；非 Tiny/盟友的对方空间为困难地形且不叠加；不能停在他人空间）同源；侏儒血系（`gnomish_lineage`，deterministic）：森林侏儒次级幻象/动物交谈；岩侏儒修复术、魔法伎俩（`spell_adjudication` 的 `gm_text` 叙事裁定）与发条装置——`trigger: "activity"` 的 10 分钟脱战活动（时钟推进 10 分钟）造出 Tiny、AC 5、HP 1 装置，最多 3 个、8 小时后按世界时钟解体，`clockwork_devices` 存于角色 canonical；造物时选定一项魔法伎俩效果（有选项者同时选定选项）；创造者或 5 尺内触碰的其他生物可以附赠动作激活（仅记录 `dnd2024.clockwork_device.activated` 叙事事件，不改状态），创造者可以操作动作触碰拆除；`resources.species` 与 `spellcasting.species_cantrips` 可缺省，旧档按默认读取。歌利亚身强力壮（`powerful_build`）通过 `carrying_capacity` 效果声明 `size_steps: 1`，结束受擒检定优势保持原样。
- 2024 载重派生（无新持久字段）：物品定义可选 `weight_lb` 表示单个单位重量（附魔层不得自报，合并时继承 `base_item_ref` 的重量）；SRD 5.2.1 装备表抄录 112 个普通物品 + 1 个带明确重量的魔法物品（Potion of Healing 0.5 磅），`artisans_tools`、`musical_instrument`、`holy_symbol` 三个 SRD 标注 Varies 的泛型占位物品保持未知而非编造数值；50 个起始装备引用中 47 个有重量、3 个泛型占位各在其起始包角色上进入 `unknown_weight_item_refs`。金币按 50 枚 = 1 磅计入，装备包按整包总重（不展开内容物）。`character/carrying.py` 计算 `carried_weight_lb`（单位重 × 数量 + 金币/50，`Decimal` half-up 到 2 位）、`carrying_capacity_lb`（STR × 15 × 体型倍率，Tiny 0.5 / Small·Medium 1 / Large 2 / Huge 4 / Gargantuan 8，`size_steps` 只放大此值并封顶 Gargantuan）、`push_drag_lift_lb`（STR × 30 × 实际体型倍率，不受 `size_steps` 影响）与 `derived.carrying`。建卡、两条 reconcile 路径（含 `large_form` 体型覆盖）与 GM 属性/金币调整都会刷新；战斗、探索、速度与条件不消费超载，也不新增 `encumbered` 状态或自动惩罚。角色工作台装备区末尾显示 `equipment:carrying`（已携带 / 上限，未知项存在时提示合计仅含已知重量）。
- 龙裔吐息与法术共用 AoE 几何与预览：玩家选择锥/线形状与朝向（网格上自施法者 footprint 的边中点/角张开并受 `require_turned_apex` 约束），受影响者由服务端 `zone_members` + `within_line_of_effect` 推导（排除施法者、包含区域内其他存活生物），不再接受客户端点名目标；无棋盘战斗回退到 1D 位置与形状长度。
- 英雄激励与半身人幸运的 D20 后掷骰窗口：仅玩家角色的权威 D20 检定——武器/徒手攻击、法术攻击、属性检定、技能检定、豁免检定（含专注、重复豁免、死亡豁免与通用 `_saving_throw_check` 路径）、先攻；默认只在失败（先攻每场一次）或自然 1 时提示，同一检定只重掷一次且必须采用新值；自然 1 同时满足时只开免费幸运窗口、不消耗英雄激励；非 D20 骰面、敌方与 GM 骰不弹窗。
- Magic Initiate 的法术列表、施法属性、两个戏法和一个 1 环法术选择；所选法术进入角色卡与战斗，按专长所选施法属性计算法术攻击与 DC，1 环法术每长休可免费施放一次（也可用已有法术位施放），无职业施法的角色也能维持专注。
- Skilled 的三项无重复技能/工具熟练选择。
- HP、AC、先攻、速度、熟练加值、豁免、技能修正和被动察觉。
- canonical 角色与旧 UI/Bot 投影；保存边界会重新派生并拒绝篡改值。
- 全部 12 职业的 1–20 级成长表、熟练加值、HP、生命骰、资源上限和法术位。
- SRD 子职、通用专长和史诗恩惠的等级/前置条件选择；单职业可合法成长到 20 级。
- 339 条 SRD 法术机械索引、职业/环位/数量校验、法师法术书与准备法术包含关系。
- 短休/长休的 HP、生命骰、职业资源、法术位、专注、力竭与能力值降低恢复。
- 服务端升级预览/应用与前端升级前后差异界面；高等级提交从一级选择和升级历史重放。
- Intent/EventBatch 的版本校验、原子应用、幂等重放和同 ID 改包拒绝。
- 先攻、轮次、动作/附赠动作/反应/移动、距离、近战/远程攻击、优势/劣势和暴击。
- 15 种武器档案、徒手打击（无装备武器的 player-like actor 也可以攻击）与 31 种法术效果、法术位、戏法成长、升环、专注和常见条件；护盾术在被攻击命中时作为防守方反应决策弹出（敌人回合也会出现），施放后以同一攻击总值对抗提高后的 AC 重新判定。
- Monk 1–2 级的职业特性：武艺（仅在该角色未穿甲、未持盾、且只持 Monk Weapon 时生效；力量/敏捷取高者 + 由成长表派生的 Martial Arts Die，Monk Weapon 同样适用，且只在更优时替换武器伤害骰）、附赠徒手打击（随武艺 eligibility 出现/消失）、专注点、疾风连击、坚守防御与疾风步（含专注增强版本，均不受武艺 eligibility 影响）；两次攻击与资源/附赠动作扣减在同一个 EventBatch 内原子结算，AI 托管与 Companion 沿用同一条权威链。
- Paladin 2 级的 Paladin’s Smite：授予常备 Divine Smite、每长休一次免费施放；近战命中触发的至圣斩使用附赠动作和法术位/免费次数，升环、暴击及邪魔/不死额外骰由同一权威结算链处理。
- 治疗、0 HP、死亡豁免、稳定、死亡、机会攻击待决策和胜负结束。
- canonical HP/资源写入、存档恢复和 LegacyProjection；高级战斗不经过自由文本状态写入。
- 服务端可用动作 API、预设遭遇和按 capability 动态加载的高级战斗界面。
- Session 0 修订、逐成员确认和锁定；改约会清空旧确认，不能沿用过期同意。
- 任务、线索、事实、重要物品和关系的“待确认提案 → GM 确认/拒绝 → 权威记录”，包含 GM 可见性过滤。
- 原创三章新手冒险《灰沼失灯记》：结构化选择、战斗门槛、可关闭教学提示、结局记录、章节摘要与长期记忆投影。
- Session 0、战役、教学与战斗共享同一 state version 和 EventBatch ledger；P2P 只放行玩家侧必要字段。

仍为 guided/reference：

- 职业特性与专长在战斗/探索中的完整执行（当前已支持下文列出的 Monk、Paladin 与决策窗口/主动声明；其余未实现的职业、子职特性与专长仍为 guided）。
- 未列入 31 种确定性效果目录的法术（如真知灼见、橡棍术、抗性术等需要额外机制的戏法），以及职业、专长的完整游戏内效果。
- 完整怪物图鉴、网格 VTT、擒抱/推撞等尚未建模的战斗动作。
- 复活效果；普通治疗明确不能令死亡角色复活。
- 任意自由文本冒险的自动规则解释，以及《灰沼失灯记》之外的完整长篇战役内容。
- 脱战没有战场位置模型：物种主动能力中的传送（歌利亚「云之远迹」）与矮人「石中精妙」（`tremorsense` 需要 GM 的战斗表面裁定）在探索/领域路径显式 fail closed（`field_action_unsupported`），不会在战斗外静默放行或消耗资源；覆盖见 `test_dnd2024_goliath_regressions.py::test_cloud_jaunt_fails_closed_out_of_combat` 与 `test_dnd2024_field_scope.py`。

## 怪物声明式能力（`ability_rules`）

怪物 stat block 可用 `ability_rules[]` 声明自定义特性（同一 stat block 最多 20 条，每条 1–8 个效果项；来源码为 `trait_id` 或 `trait:<id>`），由引擎统一校验与结算，不写包内代码：

- **已启用触发器**：`passive`（静态事实、`modifier.roll` 优劣势来源、`modifier.opportunity_attacks: "none"`）、`on_hit`、`on_damaged`、`on_reduced_to_0`（写回前保住：`revive: {}` + 可选 `gate.save`，支持静态 DC 1..30 或 `{"base": 0..30, "plus_damage_taken": true}`）、`on_death`（自身或 `{"within_ft": 5..30}` 目标）、`on_turn_start`。
- **已启用载荷**：`modifier`（抗性/条件免疫/速度/感官/AC/掷骰模式/机会攻击）、`damage`（`dice`/`type`/`half_on_success`）、`heal`、`temp_hp`、`condition`、`remove_condition`、`push`、`revive`；维度 `gate`、`lifetime`、`uses`（`per_turn`／`recharge`）；规则伤害级联深度上限 8。
- **迁移默认声明**：`pack_tactics`、`magic_resistance`、`flyby` 不由 `srd_monsters.json` 写 `ability_rules`；stat block 的 `traits[]` 列出且没有显式 `trait_id` 规则时，由 `abilities/defaults.py` 按固定顺序追加内置默认声明（显式行替代默认，不双算）。`legendary_resistance`、`swarm`、`spider_climb` 等仍为闭集硬编码事实。
- **未支持（校验期拒绝或保持降级）**：`extra_damage`、`grant`、`mark`、`teleport`、`zone`、`dispel`、`area`、`form`、`summon`、`end_concentration` 等载荷，反应型伤害改写（GAP-99）、怪物每日资源、包内可执行脚本（L2 / GAP-97）与 `on_damaged_reaction` 均不在本能力层内。

## 战斗决策、主动声明与兼容

- 决策窗口：服务端在攻击检定或伤害结算后产生 pending `check_window` / `damage_window`。战斗面板显示窗口种类、已掷骰面与检定结果或待结算伤害、剩余资源、能力骰面，并按服务端选项提供 **使用能力 / 放弃**。提交只发送 `decision.resolve`，客户端不掷骰、不扣资源；窗口仍只对 `assigned_to` 的拥有者显示。当前接线 Lucky 劣势、Cutting Words 攻击/伤害、Dark One's Own Luck，以及 `heroic_inspiration` / `halfling_luck` 的 D20 重掷窗口（覆盖武器与法术攻击检定、属性与技能检定、豁免检定含专注/重复/死亡豁免/通用豁免、先攻；仅玩家 D20 检定，伤害/治疗/充能/生命骰等非 D20 骰面与敌方骰不弹窗）；Shield、Uncanny Dodge、Counterspell 的既有反应 UI 保持不变。
- 通用触发窗口（`trigger_window`）：`ActionEconomy` 契约适配现有战斗 `economy` / `reactions` 存储与既有扣费事件；首片只注册 `after_damage` 触发器，同一窗口汇总物种 `on_damaged_reaction` 特性与 `damage_reaction` 法术（`hellish_rebuke`，受伤后可免费施放一次或使用法术位/升环）并共享一次反应额度；托管/AI 席位自动放弃，旧 `species_damage_reaction` 决策仍可解码。`hit_by_attack` 等其余窗口尚未迁入；V3 使用通用 `TriggerWindowDecision` 面板渲染 offer、法术位/免费池选择与放弃。
- 主动声明：攻击、法术攻击与死亡豁免可声明 Lucky 优势；`cast_spell` 可声明 Overchannel 伤害最大化；普通 Hide 走 `action` 的躲藏路径，Cunning Action 的附赠动作躲藏仍是独立 capability。声明入口只在服务端投影显示当前 actor 可用时出现，伪造或过期意图仍由服务端拒绝。
- 资源投影：actor 的 `class_resources` 同时包含职业资源与已拥有的起源专长资源池（例如幸运点、诗人激励、黑暗强运）。界面只消费该公开投影，不读取隐藏角色数据。

## 旧数据与内容版本兼容

- 旧角色 Armor Training：没有 `derived.armor_training` 的存档会在第一次 `combat.start` 前按唯一派生公式重算 AC、护甲训练、速度与施法/攻击/豁免门控；该修复幂等，重复加载或开战不会追加 revision 或操作日志，也不改写无关用户数据。
- 历史战斗事件：旧事件中的 `bless_bonus` 只在公开投影边界归一化为 `check_bonus`，不改写持久化 ledger；旧事件本身不含骰迹，兼容层不会虚构 `check_bonus_rolls`，新事件继续使用 `check_bonus` 契约。
- 内容版本保持 `srd-5.2.1+r5`：本次修复不新增持久化字段，也不改变 progression/rest/equipment 的一致性要求，因此不做 manifest 版本 bump。若后续内容版本改变角色派生契约，必须同时提供旧角色的升级或重算路径。

## M7 体验与性能验证

- 高级战役、教学和权威战斗共用按 capability 动态加载的三页签工作区；任一时刻只挂载当前页，避免重复轮询和固定高度页面被多块内容挤压。
- 320、640（等价 200% 回流）、768 和 1440 CSS 像素宽度均通过真实浏览器布局检查；关键交互目标不小于 44px，Join 高级快速构筑在 320px 无横向溢出且底部操作可达。
- 页签支持方向键、Home/End 和语义化 `tablist`/`tabpanel`；确认卡可获得焦点并在取消后归还；HP 使用 `progressbar` 语义，当前先攻和状态提示可被辅助技术识别。
- 亮色模式关键正文对比度不低于 4.5:1；`prefers-reduced-motion` 下过渡和动画归零；页面隐藏时战役与战斗轮询暂停。
- `scripts/rulesets/check_frontend_chunks.py` 对高级可选模块设置原始体积门禁：角色构筑器 40 KiB、战役 24 KiB、战斗 24 KiB。M7 构建结果分别约 30.33、15.56、13.77 KiB，均保持为延迟加载分块。

M5/M6/M7 黄金场景、HTTP 重放、重启恢复和浏览器体验验收已经通过；`core:dnd2024` 现已如实声明 `authoritative_intents=true`、`deterministic_combat=true`、`session_zero=true` 与 `tutorial_coach=true`。未列出的内容仍保持 guided/reference，不交给 LLM 猜测。
