# S0-EFFECT1：全量载荷形状（All-Effects Shape）

| 项 | 值 |
|---|---|
| 切片 | S0-EFFECT1（重写：形状一次定完，接线分批） |
| 性质 | 契约设计 + 全量归属表。本文件**不含实现** |
| 基线 | `dfea4855`（#905 已关闭，代码保留在该分支） |
| 取代 | `S0EFFECT1_EFFECT_ITEM_TASK_SPEC_2026-11-28.md` 的 §2 闭集与 §6 分期 |
| 状态 | 待评审 |

## 0. 结论

「所有效应」在仓库里是**八套形状**，不是三套。#905 只把其中三套折进第四套的
9 字段子集，且折损 30 个键 / 16 条法术。本文件给出唯一形状与全量归属，使
「每个键都有归宿」成为可验证的事实，而不是一句声明。

三条硬结论：

1. **形状必须一次定完**。分批定形状的结果是每批都在原形状外再长一个分支，
   最终仍是多套。分批只能发生在「接线」。
2. **载荷与结算是两个范畴**。`dash` / `action_surge` / `restore_feature_use` /
   `end_long_effect` 改的是预算、经济、计数、登记，不是「对谁造成什么」。
   判据见 §2，一次可划清。
3. **事件形状不是障碍**。`source` 由生产方声明、出口按来源渲染，是 #905 已经
   验证过的办法；把它从 rider 扩展到全部载荷即可。

## 1. 八套形状（代码事实）

| # | 来源 | 位置 | 载荷字段 | 驱动方式 |
|---|---|---|---|---|
| 1 | `spell_effects` | `templates/.../srd_combat_core.json`（48 条） | **41 键** | 数据 |
| 2 | 怪物动作 + rider | `srd_monsters.json`（157 只 / 43 动作 / 19 rider） | action 12 键、rider 5 键 | 数据 |
| 3 | `save_action` 结果行 | `validation.py::_validate_save_action` | 9 键 + damage part 3 键 | 数据 |
| 4 | 武器精通 | `weapon_masteries.py::WEAPON_MASTERY_EFFECTS`（8 种） | 10 键 | 数据 |
| 5 | 职业特性 | `srd_class_features.json` 的 `parameters`（153 个对象）+ `KIND_HANDLERS`（30 个） | **323 键**；`CapabilityAction` 本身只有 `kind/count/effect_id` | 数据+代码 |
| 6 | 长时效果 | `dnd2024.long_effect.applied` | `effect_id` + 开放 `detail` 字典 | 数据+代码 |
| 7 | 条件事件 | `condition.applied`（16 个文件各自拼装） | **45 键**（3 必填 + 42 可选） | 代码 |
| 8 | 受击面 | `combat/reaction_spells.py::REACTION_FEATURE_EFFECTS`（4 个特性） | 3 个 `effect_kind` + `redirect_*` 8 键 | 注册表 |

第 5 是根因，而且规模比法术大一个量级：**职业特性的载荷既在数据里，又在代码里**。
153 个特性对象带 `parameters`，共 **323 个互不相同的键名**；handler 读这些键，再在
Python 里拼事件。

**但「323 个键名 = 323 种形状」是错的**（本文件初稿如此写，实测推翻）。读取侧
只有五种机制，并非 323 份实现：

| 机制 | 覆盖 | 位置 |
|---|---|---|
| 字面键 `feature_value(..., "key")` | 大多数 | 各 handler |
| 家族前缀 `f"{effect_id}_{suffix}"` | Cunning / Devious Strike 的 6 个选项族、28 键 | `attack_declarations.py::_cunning_strike_effect` |
| 后缀扫描 `<name>_track` + `<name>_format` | 8 键（骰型间接） | `resolver.py::_value` |
| 注册表 `effect_kind` | 受击面 4 特性 | `reaction_spells.py` |
| `KIND_HANDLERS` | 30 个 kind | `features/kinds.py` |

所以碎片化发生在**命名层**，不在读取层。这直接决定迁移成本：要改的是产事件的
站点（特性侧约 24 处 / 7 个文件），不是 323 条映射。

全量键数：41（法术）+ 17（怪物）+ 12（save_action）+ 10（精通）+ 323（特性）+
45（条件事件）+ 3（长时效果）≈ **451 个键**要逐个归属。这是本次重构的真实规模。

## 2. 判据：载荷 vs 结算

一条效应**进**载荷，当且仅当它回答「对某个作用域造成什么」：

- 伤害、治疗、临时生命、附加伤害
- 条件（含豁免、体型、生物类型门）、条件移除
- 推挤、传送
- 静态修正（AC 加值、抗性、速度、掷骰优势）
- 标记（可转移的持续目标 + 附带伤害/技能）
- 授予资源（给目标一个可用的骰/点，如 `bardic_grant`）——**授予动作许可不算**（`cleave`/`nick`/`unarmed_strike` 的第二击是独立意图）

一条效应**不进**载荷，当它改的是结算本身：

| kind | 归属 | 理由 |
|---|---|---|
| `dash` / `disengage` / `dodge` | 回合经济 | 改移动预算与反应许可，无作用域 |
| `action_surge` / `inspiration_slot_exchange` / `font_slot_to_points` / `font_create_slot` | 资源经济 | 改池子，不产生可结算效果 |
| `restore_feature_use` | 使用计数 | 改计数器 |
| `end_long_effect` | 效果登记 | 删登记，不发载荷 |
| `hide` | 掷骰面 | 潜行的检定属于窗口层，不产生对应目标的载荷 |
| `unarmed_strike` / `cleave` / `nick` 的授予部分 | 动作授予 | 第二击是独立意图 |
| 受击面的 15 个键（§4.7） | 结算修正 | 改的是正在落地的那一次伤害，不产生新状态 |

30 个 kind 的完整归类（逐个核对过 `_xxx_events` 实际产出的事件类型）：

| 归类 | 数 | kind（括号内为实际事件） |
|---|---|---|
| 瞬时载荷 | 14 | `temp_hp`(resource.changed) `invisible`(condition.applied) `resistance_all`(condition.applied) `intimidating_presence`(condition.applied) `innate_sorcery`(condition.applied) `rage`(condition.applied) `heal`(resource.changed) `steady_aim`(condition.applied) `divine_spark`(check+resource.changed) `turn_undead`(check+condition.applied) `abjure_foes`(check+condition.applied) `preserve_life`(resource.changed) `lay_on_hands`(resource.changed+condition.removed) `divine_sense`(condition.applied) |
| 长时效果载荷 | 2 | `holy_nimbus`(long_effect.applied / `bright_light_radius`) `dragon_wings`(long_effect.applied / `fly_speed`) |
| 授予 | 2 | `unarmed_strike`(grants_attack，伤害走攻击结算) `bardic_grant`(`bardic.granted`) |
| 维持 | 1 | `rage_sustain`(`condition.sustained`) |
| 结算 | 9 | `hide` `end_long_effect` `quivering_palm_end`(long_effect.ended) `dash` `dodge` `disengage` `action_surge` `restore_feature_use` `inspiration_slot_exchange` |
| 资源经济 | 2 | `font_slot_to_points` `font_create_slot` |

合计 14 + 2 + 2 + 1 + 9 + 2 = 30。

注意两处此前被我算错的地方：`holy_nimbus` / `dragon_wings` 的载荷住在
`long_effect.applied` 的 `detail` 里，不是普通条件；`bardic_grant` 与
`unarmed_strike` 授予的是资源与攻击，不是「对目标造成什么」。按事件类型分类，
而不是按 kind 名字想象。

「瞬时载荷 14」不等于「一次搬完」：它们的载荷目前写在 `_xxx_events` 里，要抽成
数据（§7 第 3 步），这是本重构最贵的一块，也是之前一直绕开的那块。

## 3. 统一形状 v2

两层：**14 个原子载荷** + **5 个维度子对象**（`scope` / `gate` / `lifetime` / `upkeep` / `face`）。每个子对象自带闭集，未知键一律拒绝。

```python
EFFECT_FIELDS_V2 = frozenset({
    # 数值
    "damage", "heal", "temp_hp", "extra_damage",
    # 状态
    "condition", "remove_condition",
    # 位置
    "push", "teleport",
    # 静态修正
    "modifier",
    # 标记
    "mark",
    # 授予资源
    "grant",
    # 区域 / 驱散 / 复活
    "zone", "dispel", "revive",
    # 维度
    "scope", "gate", "lifetime", "upkeep", "face",
})
```

### 3.1 原子载荷

| 字段 | 形状 | 说明 |
|---|---|---|
| `damage` | `{dice, type\|type_choice, half_on_success?, parts?}` | `type` 与 `type_choice` 二选一：前者已知，后者由施放时选（`chromatic_orb`）。写空的 `type` 等于把"未定"说成"无类型" |
| `heal` | `{dice, add_ability?}` | `add_ability` 对应旧 `add_spell_ability` |
| `temp_hp` | `{dice}` 或 `{flat}` | 二选一，同时给拒绝 |
| `extra_damage` | `{dice, type, vs_creature_types?}` | `divine_smite` 的「对邪魔/亡灵额外 1d8」 |
| `condition` | `{code, escape_dc?, meta?}` | `meta` 装 `resist_damage_types` / `implies_incapacitated` 等条件自身属性 |
| `remove_condition` | `[code]` | `protection_from_poison` |
| `push` | `{feet, size_at_most?}` | 旧 `{"kind":"push","distance":10}` 归一到这里 |
| `teleport` | `{feet}` | `misty_step`；作用域恒为 `self` |
| `modifier` | `{armor_class?, resistance?, resistance_choice?, obscurement?, speed?, roll?}` | 静态修正。`resistance_choice` 是"从列表里选一个"，不能退化成 `resistance: [全部]`——那会把二选一升级成全抗 |
| `mark` | `{damage, type, duration_hours, hours_by_slot?, retarget_ft?, grants_skills?}` | `hunter_s_mark` 的 7 个键收敛成一个子对象 |
| `grant` | `{resource, amount?}` | 授予一个可用资源（灵感骰等）；授予「再打一次」不在此列 |
| `zone` | `{obscurement?, radius_ft?, magical?}` | `fog_cloud` / `darkness`。半径与 `magical` 都是**这个区域事实**的属性：多大、能不能被解除 |
| `dispel` | `{max_level?, check_ability?}`（可为 `{}`） | `dispel_magic`：环阶上限来自施放时的 slot，目录里没有，所以合法形态就是空对象 |
| `revive` | `{hp?, stabilized_only?}`（可为 `{}`） | `revivify`。注意 `spare_the_dying` 归 `condition: stable`，不是 `revive`——它不让死者复生 |

### 3.2 维度

| 字段 | 形状 | 取值 |
|---|---|---|
| `scope` | 枚举 | `target` / `self` / `area` / `multi`（`repeat_targets`） |
| `gate` | `{save?, size_at_most?, creature_types?}` | 落地前的判定；`save` 为 `{ability, dc}`，DC 由来源提供（法术 339 条没有 DC 字段） |
| `lifetime` | `{tier, duration?, ends_on?, rounds?}` | `tier` = `instant` / `expiring` / `maintained`。`rounds` 是"几轮"的原值，换算成 duration 词由 `_duration_for` 在施放时做 |
| `upkeep` | `{concentration?, repeat_save?, retarget_ft?}` | **维护者协议**：谁在什么时机回来问它 |
| `face` | 枚举 | `hit` / `miss`：这次结算属于攻击的哪一面（`graze`）。**不叫 `trigger`**，那个名字已被法术的反应窗口占用 |

`upkeep` 是本版新增的核心维度。三档寿命只是分类，回答不了「谁回来问」：
`save_repeat` 是每回合重掷、`concentration` 是专注级联、`mark` 是可转移。
把维护者写进形状，到期逻辑才只有一份。

### 3.3 不进 item 的两件事

- **施放程序**（casting，分三个具名分区）：`procedure`（`mode` / `trigger`）、
  `targeting`（`range` / `target_count` / `repeat_targets`）、`upcast`
  （`upcast_*` / `mark_duration_hours_by_slot`）。回答「什么时候能用、对谁、升环变什么」。
  它不是效应，但**不是垃圾桶**：每个分区有自己的闭集，未知键拒绝（§4.1.1）。
- **来源上下文**（施法者、法术引用、环阶、施放当刻 DC 快照）：应用点的参数，
  不是 item 的字段。

`saves` / `target_creature_types` 不在上述任何一处：它们是 `gate` 维度，只进 item。
早先它们同时在 casting 和 item 里，一个字段两个家。

## 4. 全量归属表

规则：每个键必须落在 casting / v2 字段 / 明确排除 三者之一，不允许「消失了」。

### 4.1 `spell_effects`：41 键（48 条）

| 归属 | 键数 | 键 |
|---|---|---|
| 施放程序（casting，分区） | 10 | `procedure`：`mode` `trigger`；`targeting`：`range` `target_count` `repeat_targets`；`upcast`：`upcast_damage` `upcast_target_count` `upcast_healing` `upcast_flat` `mark_duration_hours_by_slot` |
| gate 维度 | 2 | `save` → `gate.save.ability`；`target_creature_types` → `gate.creature_types` |
| lifetime / upkeep | 3 | `condition_duration` → `lifetime.duration`；`duration_rounds` → `lifetime.rounds`；`concentration` → `upkeep.concentration`；`save_repeat` → `upkeep.repeat_save` |
| payload | 26 | 见下 |

payload 26 键的落点：

| 旧键 | 新位置 |
|---|---|
| `damage` + `damage_type` + `half_on_success` | `damage.{dice,type,half_on_success}` |
| `damage_type_choice` | `damage.type_choice`（**不写空的 `type`**） |
| `healing` + `add_spell_ability` | `heal.{dice,add_ability}` |
| `temp_hp` | `temp_hp.dice` |
| `condition` + `condition_duration` | `condition.code` + `lifetime.duration` |
| `ends_on` | `lifetime.ends_on` |
| `removes_conditions` | `remove_condition` |
| `push` | `push.feet` |
| `armor_class_bonus` | `modifier.armor_class` |
| `resist_choice` | `modifier.resistance_choice`（**不是 `resistance`**） |
| `extra_damage` + `extra_damage_creature_types` | `extra_damage.{dice,vs_creature_types}` |
| `marks_target` + 5 个 `mark_*` | `mark.{damage,type,duration_hours,retarget_ft,grants_skills}` |
| `target_scope` | `scope` |
| `level` + `radius_ft` + `magical` | `zone.{obscurement,radius_ft,magical}` |

`level` 的同名异义是既有事实，不是本设计引入的：两处取值是 `"heavily"`，与环级无关。
归属时必须按 `mode: obscuring_zone` 解释。


**为什么法术归一、而特性直写 `effect_items`**（这一条容易被读成遗漏）：

| | 内容现状 | 本片做法 | 理由 |
|---|---|---|---|
| 特性 | 效应散在代码里，内容没有 | **内容直写 v2** | 没有旧数据要兼容，新建的字段直接就是目标形状 |
| 法术（48 条） | 旧方言已在内容里 | **归一**（`normalize_spell_effect`） | 改写成 v2 是纯 breaking change，收益只是省一层转换 |

更关键的是 `mode` 不是效应：它回答"这次怎么结算"（`spell_attack` 12 条、
`saving_throw` 11 条、`buff` 11 条 …），进的是 `casting.procedure`，而结算分支
仍在 `spell_resolution`。所以法术即便直写 v2，也只能覆盖"落什么"，
程序那一半照旧留代码——直写带来的收益被这一步抵掉。

「每个键都有归宿」由 `test_every_shipped_spell_effect_accounts_for_every_key`
逐条逐键保证（48 条，少一个键就红），不是靠"看起来都归一了"。
### 4.1.1 判据：什么不是 y，以及它不是 y 之后住哪

原先这 16 个键全塞在 `casting` 里，而 `casting` 的定义是"不在 payload、不在 lifetime
的那些"——那就是垃圾桶。垃圾桶不会报错，只会静默装错东西。四个键装错了：

| 键 | 原先 | 现在 | 为什么原先错了 |
|---|---|---|---|
| `duration_rounds` | casting | `lifetime.rounds` | "几轮"就是寿命。它原来待在 casting，只因为换算代码 `_duration_for` 在那儿——那是换算的位置，不是语义的位置 |
| `radius_ft` | casting | `zone.radius_ft` | 本表里只有 `fog_cloud` / `darkness` 用它，指的是**留下的那个球有多大**，是效应 |
| `magical` | casting | `zone.magical` | 这个区域能不能被解除魔法 / 被真实视觉看穿，是区域事实的属性 |
| `save` / `target_creature_types` | casting（同时又在 item 的 `gate` 里） | 只进 `gate` | 一个字段两个家，读的人永远不知道哪个是权威 |

剩下真正不是 y 的只有 **10 个**，按三个分区各有闭集：`procedure`（什么时候能用）、
`targeting`（对谁、几个）、`upcast`（升环变什么）。它们**不以"效应"的形态存在，
而以"同一张表的另一半"存在**——和效应项一起构成一条法术的完整描述，同样受闭集
与未知键拒绝约束。

### 4.1.2 没有参数的效应，和平凡的空

`dispel_magic` / `revivify` 的效应就是"它发生了"：环阶上限由施放时的 slot 决定，
复活的 1 点生命由法术自身规定，目录数据里都没有这两个数。硬塞默认值是编数据。
所以 `{"dispel": {}}` 与 `{"revive": {}}` 必须是合法 item——而 `{"condition": {}}`
仍然必须拒绝，因为条件码是载荷自己的必填字段。

校验器因此要能区分两种"空"：**载荷本身没有必填字段**（`PARAMETERLESS_PAYLOADS`），
与**写了载荷却什么也没说**。原规则一刀切拒绝所有空对象，等于逼着人给无参数效应
编一个假参数。

### 4.1.3 三条"没有效应"的法术

| 法术 | `mode` | 效应 | 原实现 |
|---|---|---|---|
| `spare_the_dying` | `stabilize` | `condition: stable`，`lifetime.duration: until_healed` | 直接发 `condition.applied` |
| `dispel_magic` | `dispel` | `dispel {}`（逐 condition 判定） | 直接发 `condition.removed` / `concentration.ended` |
| `revivify` | `revive` | `revive {}` | 直接发 `character.revived` |

三条的共同点：效应**全部写在 `mode` 上**，数据里没有第二个字段。归一器原先只认
有字段的路径，于是它们的 items 是空列表——而"空列表"在当时被当成了"这条法术没有
效应"，实际上是我漏了分支。

### 4.2 怪物 stat block：action 12 键 + rider 5 键

| 归属 | 键 |
|---|---|
| action 元数据 | `id` `name` `kind` |
| casting | `repeat`（多攻）`ability` + `dc`（豁免）`usage_limits` `combo` `pool` `choice` |
| payload 分支 | `on_fail` / `on_success` → 效果项列表 |
| rider → v2 | `kind` → `source`（生产方声明）· `condition` → `condition.code` · `duration` → `lifetime.duration` · `escape_dc` → `condition.escape_dc` · `max_target_size` → `gate.size_at_most` |

19 条 rider 的 `kind` 只有 3 种（`prone` 7 / `grapple` 8 / `condition` 4），
`push` 尚未出现在怪物数据里——即 #905 里「rider 的 push 分支」目前没有数据支撑。

### 4.3 `save_action`：9 个动作键 + 3 个 damage part 键

| 归属 | 键 |
|---|---|
| 动作 | `id` `name` `kind` `description` |
| casting | `ability` `dc` `usage_limits` |
| payload | `on_fail` / `on_success` → 效果项列表（`EFFECT_FIELDS_V2` 的子集） |
| 旧 damage part | `dice` `type` `half` → `damage.parts[]` |

### 4.4 武器精通：10 键（8 种）

| 归属 | 键 |
|---|---|
| 触发面 | `on`（`hit` / `miss`）`requires_damage` `once_per_turn` |
| payload | `condition` `duration` `feet`(push) `size_at_most` `ability`(豁免属性) |
| casting | `target_within_ft`（cleave 的独立攻击距离） |
| 非载荷 | `nick`（`light_extra_as_action`）、`cleave` 的授予部分、`graze` 的 `miss_damage` 需要「失败面也结算」这一新维度（`on: miss`） |

`graze` 是唯一「命中失败仍造成伤害」的载荷。触发面（`hit` / `miss`）不是 `gate`
的一部分——`gate` 决定载荷落不落地，触发面决定这次结算属于哪个面。v2 需要一个
`face` 维度，否则 `graze` 只能继续走自己的实现。

### 4.5 职业特性：323 个参数键，其中 99 个是效应本体

规模：`srd_class_features.json` 里 153 个对象带 `parameters`，去重后 **323 个键名**。
执行形状 `CapabilityAction` 只有 `kind/count/effect_id`——参数说明「造成什么」，
kind 说明「用哪种方式结算」，两者分离。

逐键实测（判据：该键是否回答「对某作用域造成什么」）：

| 类别 | 数 | 处置 |
|---|---|---|
| **效应本体**（产 item） | **99** | 归一进 v2 原子载荷 |
| 来源 / 施放形状（怎么掷、对谁、花什么） | 68 | 不进 item，进 casting 半边 |
| 特性配置（构建期：选法术、选武器、资源池、熟练、跨特性关系） | 156 | 不是效应，不在本重构范围 |

99 个效应本体键里 **96 个有执行方**读取；3 个没有：

| 键 | 特性 | 实况 |
|---|---|---|
| `blindsight_range_ft` | `feral_senses` | 整条特性无代码 |
| `half_hp_cap` | `preserve_life` | 上限未实现 |
| `hamstring_speed_reduction_ft` | `brutal_strike` | 减速未实现 |

所以「职业特性的效应落不进 v2」对 **84 个键不成立**（81 个有执行方，3 个待实现但
字段有位）；落不进的只有 **15 个键**，见 §4.7——它们改的是一次正在结算的伤害，
不是世界状态。

### 4.6 条件事件：45 键（最大的一套）

`condition.applied` 是所有非伤害效应的公共出口。45 个不同键散在 16 个文件里各自
拼装，没有任何闭集——这比法术表更分散，也是「每条各做各的形状」最明显的证据。
按用途归四类：

| 用途 | 键 | 落点 |
|---|---|---|
| 核心（3） | `target_id` `condition` `duration` | `condition.code` + `lifetime.duration` |
| 来源声明（10） | `source_actor_id` `source_feature` `source_rider` `source` `feature_id` `concentration_owner` `source_spell_ref` `source_spell_level` `weapon_ref` `paid_with` | 来源上下文（应用点参数），不进 item |
| 到期机制（11） | `ends_on` `ends_on_incapacitated` `ends_on_damage` `ends_on_source_incapacitated` `expires_at_minute` `expires_at_round` `turns_remaining` `duration_minutes` `duration_rounds` `sustained_this_turn` `established` | `lifetime.ends_on` + `upkeep` |
| 修正与条件行为（21） | `attack_bonus` `bonus` `ability` `armor_class_bonus` `cover_armor_class_bonus` `cover_dex_save_bonus` `cover_source_feature_id` `resist_damage_types` `resist_all_except` `damage_type_choices` `bright_light_radius` `dim_light_beyond` `light_automation` `range_ft` `creature_types` `flees_from` `banishment` `channel_effect` `turn_choice_limit` `save_repeat` `dc` | `condition.meta` |

三点事实：

- 到期机制有 11 个键，说明「什么时候到期」目前由每个生产方自己约定，没有统一时钟；
- 其中属性修正 13 个键，说明「条件携带属性修正」是既有做法，v2 的 `modifier` 只是把
  它从事件字段搬到 item 字段；
- AC 修正有两种写法（`armor_class_bonus` 挂条件、`cover_armor_class_bonus` 挂掩体），
  归属时按「修正的来源」分，不按名字分。

`long_effect.applied` 的 `detail`（`bright_light_radius` / `fly_speed` / `target_id`）
是同一问题的另一处：开放字典，无闭集。处置相同——纳入闭集校验，未知键拒绝。

### 4.7 受击面：15 键，唯一落不进 v2 的一类

`REACTION_FEATURE_EFFECTS`（`reaction_spells.py`）是第 8 套形状：一张注册表，
`effect_kind` ∈ `damage_multiplier` / `damage_reduction` / `counterattack`，
覆盖 5 个特性、15 个参数键。

| kind | 键 | 特性 |
|---|---|---|
| `damage_multiplier` | `damage_multiplier` `sustained_condition` | `uncanny_dodge` `superior_hunters_defense` |
| `damage_reduction` | `reduction_dice` `reduction_ability` `reduction_level_scale` `deflect_damage_types` `deflect_all_damage_types` `extends_feature` | `deflect_attacks` `deflect_energy` |
| 重定向 | `redirect_focus_cost` `redirect_dice_count` `redirect_ability` `redirect_range_melee_ft` `redirect_range_ranged_ft` `redirect_requires_total_cover` | `deflect_attacks` |
| `counterattack` | `counterattack_range` | `retaliation` |

**为什么落不进**：v2 的 14 个原子载荷都回答「对某个作用域造成什么」——产出的是
世界状态的新事实。这 15 个键改的是**一次正在结算的伤害实例**：它把即将落地的
数字从 30 改成 15，或者把它改投给另一个生物。既不新增状态，也不延长已有状态，
出口事件仍是那一条 `dnd2024.damage`，只是 `amount` 不同。用一个 item 表达它，
会造出「一个不产生任何事件的效果项」。

按 §2 已有的判据，这属于**改结算**，不属于载荷——和 `dash` / `action_surge`
同一类，不需要新原子载荷，只需在归属表里登记为「明确排除 + 理由」。

例外一个：`counterattack_range` 不在此列。反击产出的是**新的一次伤害**，作用域
是攻击者，`retaliation` 因此可以用 `damage` + `scope` 表达，属载荷。

处置：受击面保留注册表自身形状（它已经是闭集：`effect_kind` 三值 + 参数名），
不并入 v2；§8 的「零丢失」验收对它的要求是**登记**，不是迁移。

## 5. 事件渲染映射

内部一份形状，出口按来源渲染成既有事件——`source` 由生产方声明，不从条件名反推。

| item | 事件 | 备注 |
|---|---|---|
| `damage` | `resource.changed`（`resource: hp`, `delta: -n`） | `damage_type` / `rolls` / `critical` / `resisted` 照旧 |
| `heal` | `resource.changed`（`delta: +n`） | |
| `temp_hp` | `resource.changed`（`resource: temp_hp`） | |
| `condition` | `condition.applied` | `source_rider` 保留生产方声明的 kind |
| `remove_condition` | `condition.removed` | |
| `push` | `dnd2024.position.changed` | **双写** `feet` + `away_from` + `distance`（已落地） |
| `teleport` | `dnd2024.position.changed`（`distance` + `forced`，无 `feet`/`away_from`） | 已有实现（`spell_resolution.py:1215`）；自选方向，不是「远离某人」 |
| `zone` | `dnd2024.zone.created` / `zone.removed` / `zone.moved` | 已有三种事件 |
| `dispel` | 逐目标 `condition.removed` + `dnd2024.concentration.ended` | 已有实现（按环阶或检定） |
| `revive` | `dnd2024.character.revived` / `condition.applied: stable` | 已有实现 |
| `modifier` | `condition.applied` + meta | 现状如此（`shield` / `blessed` 都是 condition 携带修正） |
| `extra_damage` | 第二段 `resource.changed` | 独立抗性边界 |
| `mark` | `dnd2024.attack_mark.set` | |
| `gate.save` | `check.resolved`（`kind: save`） | DC 快照在来源侧算 |

`push` 一条是 #905 的实测缺陷：应用点写 `distance` + `source_rider`，法术内联写
`feet` + `away_from` + `distance`。reducer 两者都认（`_position_delta`），但少了
`feet`/`away_from` 就失去 2D 输入，只能退化成符号。第 2 步已按双写统一：
`render_effect` 是唯一发射点，三种来源的事件都带齐三个键。

## 6. 障碍：真、假、多大程度

| # | 障碍 | 性质 | 拦不拦 | 规模 |
|---|---|---|---|---|
| 1 | 职业特性载荷既在数据又在代码 | 真 | 拦第 3 步，不拦形状 | 已归属：99 效应键（81 有执行方待迁移 + 3 未实现 + 15 受击面排除）/ 68 来源键 / 156 配置键；特性侧产事件站点约 24 处 / 7 个文件；`CapabilityAction` 需扩 `effects` |
| 2 | 维护者协议缺失（`save_repeat` / 专注 / 标记转移） | 真 | 不拦形状（`upkeep` 一个子对象表达） | 3 类，涉 2 + 15 + 1 条法术 |
| 3 | `long_effect.detail` 无闭集 | 真 | 不拦形状 | 2 处产出点 |
| 3b | `condition.applied` 的 42 个可选键无闭集 | 真 | 不拦形状（`condition.meta` 表达修正、`lifetime` 表达到期） | 16 个文件、45 键 |
| 4 | 事件形状是存档契约 | **假** | 不拦 | 出口渲染层，`source` 声明已有先例 |
| 5 | 闭集太小（9 字段） | **假** | 不拦 | 扩到 19 顶层 + 子闭集，加字段不破坏任何输入 |
| 6 | 数据量（48 法术 / 43 动作 / 8 精通 / 157 只怪） | 工期 | 不拦 | 机械迁移 |

**结论：没有任何一条要求「形状分批」。** 之前分四片定形状，是流程纪律
（每片独立过 CI、独立审核）反过来塑造了设计，这是 #905 的根因。

## 7. 迁移路径

形状一次定完，之后只有接线，不新增字段。

**第 1 步（形状，零行为变更）**

已在 `effect_items.py` 落地，代码即本节的执行版：

1. ✅ `EFFECT_FIELDS_V2` = 14 原子载荷 + 5 维度，每个子对象自带闭集
   （`PAYLOAD_FIELDS` / `GATE_FIELDS` / `LIFETIME_FIELDS` / `UPKEEP_FIELDS`），
   未知字段、空载荷、只有维度没有载荷一律拒绝；
2. ✅ 归一：旧 rider / `save_action` 结果行 / `spell_effects` 三种输入 → v2。
   法术按 41 键全分派，`SPELL_EFFECT_KEYS` 之外的键直接拒绝；受击面按 §2
   判据排除，不迁移；
3. ✅ `render_effect(item, source, *, target_id, source_actor_id, direction,
   expires_after, spell_source, present_conditions)`：先过 `gate`（体型 / 豁免）
   再渲染，事件逐字不变（含键序）。目前只有 `push` / `condition` /
   `remove_condition` 有渲染体——它们是唯一已有消费者的三种载荷，
   其余 11 种等第 2/3 步接上消费者时再补，**不再造第二套形状**；
4. ✅ 全集比对用例：`test_every_shipped_spell_effect_accounts_for_every_key`
   逐条逐键断言「进了 casting 的某个分区，或被某个 item 接住」，不再只查 6 个字段。
   这条用例第一次跑就抓到 `misty_step` 整条法术在 v2 里没有效应（§4.1）；
   它的加强版 `test_no_spell_ends_up_without_an_effect` 又抓到
   `spare_the_dying` / `dispel_magic` / `revivify` 三条（§4.1.3）；
5. ✅ casting 分区化（§4.1.1），`duration_rounds` / `radius_ft` / `magical` /
   `save` / `target_creature_types` 从垃圾桶搬回语义位置；
6. ✅ `PARAMETERLESS_PAYLOADS`（§4.1.2）：`{"dispel": {}}` 合法，
   `{"condition": {}}` 仍拒绝；
7. ✅ 「选择」不再被抹平：`damage.type_choice` / `modifier.resistance_choice`。

尚未接的：职业特性 84 个载荷键仍由 handler 自己拼事件（第 3 步，不新增字段）。

**第 2 步（接线：数据驱动源）——已完成**

四类数据源都过同一个渲染器，事件形状逐字不变：

| 源 | 应用点 | 备注 |
|---|---|---|
| 怪物 rider（19 条） | `_apply_effect_items` | P2a，`source` 由生产方声明 |
| `save_action` 结果行 | `_apply_effect_items` | P3，豁免在动作侧掷过，逐项不再要 save |
| 法术 48 条（条件 / 移除 / 推挤） | `render_effect` + `SpellSource` | 新增：施放侧五个快照（来源法术 / 环阶 / 时长文本 / 重复豁免 DC / 选定抗性）以 `SpellSource` 传入，不塞进 item |
| 武器精通 8 种 | `_apply_effect_items` | 新增：`normalize_mastery_row`；触发面 `on` / `requires_damage` 不进 item |

法术不走 `_apply_effect_items` 是因为它的豁免在 `spell_resolution` 已经掷过
（还带着掩蔽、Careful Spell、Evasion 这些改写），再掷一次就是两个 DC。
所以做法是「两条入口、一个渲染器」：**"豁免结果是什么"仍归各源**，
**"事件怎么拼"只剩一处**。

`push` 落地时双写 `feet` + `away_from` + `distance`（§5）：迁移前三处各写一半，
reducer 两种都认，所以丢哪一半都不会立刻报错。

**第 3 步（职业特性）——拆成三层，顺序不可颠倒**

职业特性**是内容**：它在 `content/class_feature_catalogs/`，有 `locales/{en,zh-CN}`
overlay，走 bundle 的校验与引用检查。所以"效应怎么表达"要归到内容层，而不是让
每个 handler 自己拼。原先写的"84 个载荷键归一到 v2"方向对，但漏了两个前提。

3a. ✅ **键序契约**（§7.1c）：`EffectSource.order` + `_ordered`。已落地。
3b. ✅ **时长归一**（§7.1b）：item 只有 `lifetime.rounds`，落成 `turns_remaining`
   还是 `duration_rounds` 由 `EffectSource.rounds_key` 声明。
3c. ✅ **效应进内容**（§7.3）：`effect_items`（feature 级）+ 委派子树 + 加载期校验。
   已迁移 4 个声明了 `condition` 的特性：Nature's Veil / Hurl Through Hell /
   Abjure Foes / Intimidating Presence，事件逐字不变（§7.2 基线 8 条）。
3d. ⏳ **接线**：其余 `condition.applied` 发射点改读 item（§7.4 的范围）。
   下一步的第一批是"补内容"：`superior_defense` / `rage` / `sacred_weapon` /
   `holy_nimbus` / `dragon_wings` 的条件码还在代码常量里，内容没有 `condition`
   键——先补进去，再迁移，否则 item 写不完整。

已完成的接线（3 个战斗包内特性，事件逐字不变）：`_self_invisible_events` /
`_resistance_all_events` / `_intimidating_presence_events`。**这 3 个只换了拼装
方式，内容层没动**——所以还不能叫"归一"，只是把出口收敛了。

**Steady Aim 不接**：它在 `features/kinds.py`，import `combat.effect_items` 会让
features 依赖 combat（全仓无先例，只能靠函数内 import 绕环）。分层方向是
"features 声明、combat 实现"，所以它留在原处；键序已由基线锁住。

**不使用 `CapabilityAction.effects` 承载 v2 项**：那个名字已被内容包的 `op` 操作
表占用（`bundle.py` 有闭集），`heal` 恰好既是 action kind 又是内容 op 名。改用
`effect_items`（§7.3）。

`grep 'effect.get("condition")'` 的 ratchet 在 `combat/` 仍有 3 处落点，都是
**决定**不是**渲染**（`catalog.py` 判断"这条效果有没有条件"、`hit_resolution`
判断"entry 带不带条件"、`spell_resolution` 判断条件是否落地 + 免疫），
所以棘轮应该盯「`"condition.applied"` 字面量」，不是盯 `effect.get`。

### 7.1 第 3 步的三个决定

**（a）来源上下文只能有一个** —— ✅ 已落地

法术侧第 2 步新增了 `SpellSource`。特性侧要传的是另一组（`feature_id` /
`channel_effect` / `turns_remaining` / `save_repeat.dc`）。若再加一个
`FeatureSource`，`render_effect` 会长出第三个 `*_source` 形参，下一个来源
（怪物、长时效果）还会再加一个——那正是"每套方言一个形状"在函数签名上重演。

做法：合并成 `EffectSource`，空字段不落键。它是"这次落地以谁的名义"，不是载荷。

**（b）到期键的映射是一次性决定，不是逐处改名**

§4.6 的到期机制有 11 个键，分布在 16 个文件。事件里的键名是存档契约，不能
趁重构改名叫 `lifetime`。

实测（`srd_class_features.json`，153 个带 `parameters` 的对象）：**内容里只出现
7 种写法、20 处**——`condition`(4) `condition_duration`(3) `condition_minutes`(2)
`condition_turns`(2) `duration_minutes`(4) `duration_rounds`(1)
`ends_on_incapacitated`(2)。`duration_hours` / `expires_at_minute` /
`expires_at_round` 在内容里**没有**，它们是代码按"现在 + 时长"算的时钟，不进 item。

两种轮数写法要分开记：`turns_remaining`（intimidating_presence）与
`duration_rounds`（superior_defense）都是"还能撑几轮"，但事件键名不同。item 里
统一成 `lifetime.rounds`，**键名由发射点声明**（`EffectSource.rounds_key`），
这与键序同理：同一个语义、两个历史键名。

映射表（写一次，之后逐键对照）：

| item | 事件键 | 谁算 |
|---|---|---|
| `lifetime.duration` | `duration` | item 直接给（`1_minute` / `until_stand`） |
| `lifetime.rounds` | `turns_remaining` | item 给轮数；`*_minutes * 10` 的换算留在来源 |
| `lifetime.ends_on` | `ends_on` / `ends_on_*` | item 给声明，来源决定用哪个键名（各族既有约定） |
| `upkeep.repeat_save` | `save_repeat: {ability, dc}` | 能力在 item，DC 快照在来源 |
| `upkeep.concentration` | `concentration_owner` | 来源给 owner |
| `expires_at_minute` / `expires_at_round` | 同名 | 来源按"现在 + 时长"算，**不进 item**：它是时钟，不是效应 |

顺带把 11 个键归成三档（`duration_hours` / `duration_minutes` / `duration_rounds`
三种写法其实是 `lifetime` 的三种单位），否则第 3 步会在每个 handler 里各判一次。

**（c）键序是逐发射点的事实，不能统一** —— ✅ 已落地

这是本文件初稿没写、实际动手时才撞上的：**不同发射点的事件字段顺序本来就不同。**

| 发射点 | 顺序 |
|---|---|
| rider（`_apply_effect_items`） | `… condition, source_actor_id, source_rider, duration` |
| 武器精通 / `save_action`（同一应用点） | `… condition, duration, source_actor_id` |
| 法术（`spell_resolution`） | `… condition, duration, source_actor_id, concentration_owner, source_spell_ref, …` |
| Nature's Veil | `… condition, duration, turns_remaining, source_actor_id, feature_id` |
| Superior Defense | `… condition, duration, duration_minutes, …, resist_all_except, ends_on_incapacitated, source_actor_id, feature_id` |
| Intimidating Presence | `… condition, duration, turns_remaining, source_actor_id, feature_id, channel_effect, save_repeat` |
| Steady Aim（两条） | `… condition, duration[, source_actor_id]`（两条不一致） |

`source_actor_id` 在 rider 里排在 `duration` **前**，在其余发射点排在**后**；
Steady Aim 的两条一条有这个键、一条没有。这些都不改变语义，但事件流是存档，
顺序变了会让逐字比对与日志 diff 失效。

做法：**顺序由发射点声明**，渲染器只照着排。

- `EffectSource.order` 携带该发射点的键序；`_ordered` 按它重排；
- `order` 之外的键一律 `CombatIntentError`（拼错键名或忘登记都会立刻失败，
  而不是静默丢字段）；缺失的键合法（可选键本来就可能不出现）；
- `meta` 的键是动态的（`turn_choice_limit` 之类），接在 `order` 之后，按书写顺序；
- 六份顺序表集中在 `effect_items.py` 顶部（`ORDER_RIDER` / `ORDER_APPLICATION` /
  `ORDER_SPELL` / `ORDER_NATURES_VEIL` / `ORDER_SUPERIOR_DEFENSE` /
  `ORDER_INTIMIDATING_PRESENCE`），新增来源只加一行，不改渲染器；
- **应用点本身不选顺序**：`_apply_effect_items` 收一个 `order` 参数，由调用方传。
  它统一的是"先过 gate 再渲染"，不是"大家都按同一顺序写事件"。上一版让它自己
  取 rider 的顺序，结果把武器精通的 `duration` / `source_actor_id` 写反了——
  用例是 dict 相等，全绿，靠 §7.2 的基线才看见。

### 7.2 键序怎么验证

`assert events == [{...}]` **抓不到键序**——dict 相等不比顺序。本文件说"事件形状
逐字不变"时，如果验证只用 dict 相等，这句话就没有被执行过。

基线用例分两处，都断言 `list(event)`：

| 文件 | 覆盖 |
|---|---|
| `tests/rulesets/test_dnd2024_effect_event_key_order.py` | Nature's Veil / Superior Defense / Intimidating Presence / Steady Aim / 武器精通两条（真实 handler，真引擎，6 条） |
| `tests/rulesets/test_dnd2024_effect_items.py` | rider 带 `source_rider`、rider 无种类、法术五个快照（纯渲染层） |

顺序规则：

1. **先录基线，再改代码**。基线录的是接线**之前**的真实输出；改完必须原样通过，
   不通过就是事件流被改写了，不是"测试过时了"。
2. 新增发射点：先跑一次、把 `list(event)` 写进基线，再接渲染器。
3. 顺序表与基线是两份独立记录（一份在 `effect_items.py`，一份在测试里），
   两边都要改才算有意的形状变更。

反例（本切片真实发生过）：把四类特性事件接到统一渲染器时，先放公共键再追加可选
键，四处顺序全变了（`source_actor_id` 从第 6 位挪到第 4 位、`resist_all_except`
从第 9 位挪到末尾），而全部用例仍绿——因为断言是 dict 相等。

### 7.3 效应写进内容：`effect_items`

字段位置：**feature 级，与 `parameters` 同级**。

```json
{
  "id": "natures_veil",
  "parameters": {"condition": "invisible", "condition_duration": "caster_next_turn_end", "condition_turns": 2},
  "effect_items": [
    {"condition": {"code": "invisible"},
     "lifetime": {"duration": "caster_next_turn_end", "rounds": 2}}
  ]
}
```

三个理由：

1. **与 `parameters` 同级**，迁移是"同一个对象多一个字段"，不是"挪到另一层"；
2. **覆盖两条路径**：有的特性效应走 `class_capability`（有 `actions[]`），有的挂在
   攻击命中上（`hurl_through_hell` 的 `incapacitated` 在 `hit_resolution` 里发，
   它唯一的 action 是 `restore_feature_use`）。放 `actions[]` 会漏掉后者；
3. **"哪个动作触发"本来就是 kind 的职责**——§4.5 已确认 `parameters` 说"造成
   什么"、kind 说"用哪种方式结算"，`effect_items` 与 `parameters` 同一分工。

名字不能叫 `effects`：那是内容包的 `op` 操作表，`bundle.py` 有闭集校验，且 `heal`
既是 action kind 又是 op 名。`effect_items` 走**独立的** v2 校验分支（加载期调
`validate_effect_item`），`effects` 仍走 op 表——两条规则各管一件事，不是放宽。

迁移验收：

- 等价性测试：每个 feature 的 `effect_items` 必须等于"从旧 `parameters` 推导的
  item 集合"（逐键比对，不是抽样）；
- 迁移完成后，`parameters` 里不再出现效应键，加一条只减不增的棘轮；
- 迁移期不保留"新字段优先、旧字段回落"的兼容分支——内容在本仓库内，
  一次性迁移，避免第二套读法长期存在。

### 7.4 范围：能 item 化的只有"产状态"的那部分

原先写的"84 个载荷键归一到 v2"**夸大了范围**。按读取侧实测（125 个 `feature_value`
键名），大部分不是"落什么"，而是"算多少"：

| 类别 | 例 | 处置 |
|---|---|---|
| 产状态 | `condition` / `condition_duration` / `condition_turns` / `condition_minutes` / `ends_on_incapacitated` / `save_ability`(gate) | 进 `effect_items` |
| 算数值 | `spark_die` / `sear_ability` / `heal_bonus` / `deflect_damage_types` / `reduction_dice` | 留在 `parameters`，handler 算完走 `damage_item()` / `render_effect` |
| 配置 | `free_cast_*` / `invocation_*` / `always_prepared` / `focus_cost` | 不是效应，不动 |

所以 3b/3c 的实际范围是**产状态的那 7 个时长键 + 4 个 `condition` 键 + 若干 gate
键**，不是 84 个。数值类永远由代码算——骰子怎么组成不是数据能表达的效应。

### 7.5 哪些效应本来就该在代码里

"进内容"不是一个可以一刀切的结论。实测 27 个内联 `condition.applied`（现已
全部接入，见 §11）后，按
"这个值是谁的属性"分三类：

| 类别 | 例 | 归属 |
|---|---|---|
| **动作的定义** | `dodging` / `disengaged`（Dodge、Disengage 的机制结果）、`stable`（稳定动作）、`invisible` + `ends_on:[attack_roll, spell_cast]`（Hide 的隐匿规则） | **留代码**。换内容包不会改它，改了就是改规则集的身份 |
| **运行时输入** | GM 裁定的 `condition_id` | 留代码，码由请求给 |
| **特性 / 法术 / 物品的声明** | `rage`、`sacred_weapon`、`divine_sense`、`smite_of_protection`、`innate_sorcery`、`spare_the_dying`、`steady_aim`、`abjure_foes` | **进内容**——同一 ruleset 下不同内容包可以不同，`parameters` 本来就在这么做 |

还有第四类，容易被漏：**条件码已经来自数据行**（`row["condition"]`、
`effect["condition"]`、`choice["sustained_condition"]`），只是事件内联拼装。
它们不需要搬数据，只需要换出口（`attack_riders` 4 处、`martial_actions` 5 处、
`reaction_spells` 2 处、`exploration` 1 处）。

**"该不该进内容"和"该不该走统一渲染器"是两个问题。** 动作定义留在代码里，
但那 5 处事件照样由 `render_effect` 拼——item 由代码构造，不来自内容。
两者都收敛到同一个出口，形状才只有一套。已落地：`stable`、`dodging` /
`disengaged`、Hide 的两处（`check_windows` 与 `stealth_actions`）。

**缺失期限的三种效应，与它们的原文**（这是"缺失"该是什么意思的依据）：

| 效应 | 落在什么上 | 原文 | 期限 |
|---|---|---|---|
| `improved_brutal_strike.staggering_save_condition` | 豁免劣势 | "Disadvantage on the **next saving throw it makes**" | 消费型：掷过一次就消失 |
| `cunning_strike.trip` | Prone | "must succeed on a Dex save or have the Prone condition" | `until_stand`（Prone 的结束是花一半移动力站起来） |
| `open_hand` 的 topple | Prone | 同上 | `until_stand` |

没有一条贴合"永久"，也没有一条贴合"一场战斗"。所以 `duration: "combat"` 这个
兜底不是任何规则的语义，而是占位——它已经遮住两处不一致：open_hand 的 topple
写 `"combat"` 而武器精通的同一个 `prone` 写 `until_stand`；cunning_strike 的 trip
干脆写成空串。

第一版据此移除了兜底，`test_a_rider_condition_does_not_outlive_the_combat` 立刻
红：怪物咬一口留下的 prone / grappled 跟着角色卡走进了下一场战斗。

**兜底不是"某条规则的期限"，是引擎的生命周期标记**：`reducer` 在
`dnd2024.combat.ended` 时靠 `duration == "combat"` 清掉姿态与随战斗结束的状态。
两者必须分开：

- 兜底保留（缺失 → `"combat"`，含义"本场战斗内有效"），否则状态泄漏；
- 规则期限显式写：两处 Prone 统一成 `until_stand`（`trip_duration` 进内容），
  `reducer` 的清理也认它——战斗结束后没有"站起来"，姿势不能带进下一场；
- 消费型（"下一次豁免"）由豁免时消费，不靠 `duration`。

**已解决**：`lifetime.open_ended: true` 是明确的"没有期限"（结束靠被消费）。
它与"缺失 `duration`"是两件事——缺失补 `"combat"`（生命周期标记），
`open_ended` 则不写这个键。`staggering` 的第一条据此接入，事件里仍然没有
`duration`。

`lifetime.ends_on` 也从施放分支挪到了分支外：法术写 `"save_success"`，Hide 写
`"attack_roll / spell_cast"`，都是"什么会让它结束"，与来源类型无关。

**第 4 步（维护者）**
`upkeep` 的三种维护者接进回合推进：`save_repeat` 每回合重掷、专注级联、
标记转移。此前它们各写各的。

**结论（2026-11-29）：形状接线已完成，消费侧不重构。**

- `upkeep.concentration` → `concentration_owner`、`upkeep.repeat_save` → `save_repeat`：
  `hold_person` 同时带两者，一条事件里能同时看到（
  `test_upkeep_fields_land_in_one_event`）；
- `upkeep.retarget_ft` → `mark.retarget_ft`，在 `mark` 子对象里，
  `effect_items` 层已断言。

消费侧仍是三处：`_save_repeat_events`（目标回合结束重掷）、`_concentration_events`
（受伤掷 DC）、`availability.can_retarget`（目标倒地后换目标）。它们**语义不同**——
触发时机、判定条件、结果都不一样。抽象成一个"维护者"会得到一个失去各自前提的
五不像；正确的落点是"三者都从同一份形状取字段"，那是形状层的事，本片做了。

原文的"接进回合推进"容易被读成"合并这三处"，这一句是任务书的措辞问题，不是待办。

## 8. 验收

1. **零丢失**：八套方言的每一个键都有归宿（映射进 v2，或登记为明确排除），
   用例逐条证明（不是抽样）。
2. **行为等价**：第 1 步跑全量回归，事件流快照一致；第 2/3 步逐源对照旧事件。
3. **无第二形状**：指标不是"没人读 `effect["condition"]`"——归一器与发射点本来就要
   读内容才能构造 item，那是正当的。指标是**没有人直接拼 `condition.applied`**：
   `grep '"condition.applied"'` 在 `src/rulesets/dnd2024/` 只剩 10 处，全是读取方
   （`reducer` / `conditions` / `runtime` 的分派），发射点 0。
4. **未知键拒绝**：任何方言出现未登记键即失败，不允许默认丢弃。
   渲染层同样如此：`_ordered` 拒绝不在该发射点 `order` 里的键。
5. **键序**：接线前后 `list(event)` 一致（§7.2）。dict 相等不算证明。
6. **内容迁移等价**：`effect_items` 与旧 `parameters` 推导出的 item 逐键相等（§7.3），
   且迁移后 `parameters` 不再含效应键——用棘轮保证它不会长回来。

## 9. 与 #905 的关系

保留：`source` 由生产方声明、三档寿命、唯一应用点、`damage_node_for`、
`test_effect_ownership.py` 的只减不增名单。

推翻：

| #905 的做法 | 本文件 |
|---|---|
| 9 字段闭集 | 19 顶层 + 子闭集（§3） |
| `SPELL_CASTING_FIELDS` 白名单（未知键默认丢弃） | 全集分派，未知键拒绝（§4.1） |
| 法术条件/推挤仍内联 | 第 2 步接线（§7） |
| 「48 条一条不丢」的断言只查 6 个字段 | 全集比对（§8.1） |
| 形状分四片 | 形状一次定，接线分批（§7） |

## 10. 执行反思

这一片失败的形态不是「漏做某项」，而是**用可独立审核的最小片去切一个必须整体
一致的对象**。形状被切碎后，每片都能自圆其说，合起来仍是四套方言；而「事件形状
不变」被当成拒绝统一的理由，实际上它只是要求出口渲染，不要求内部保留多套。

后续切片的判据应改为：**形状类改动一次性完成，无论多大；行为类改动才分批。**

本文件初稿有两处与代码事实不符，已按实测改正，记在此处以免再次流传：

| 初稿说法 | 实测 |
|---|---|
| 「323 个参数名就是 323 个方言」 | 读取侧只有 5 种机制（字面键 / 家族前缀 / track-format / 注册表 / kind handler）；碎片在命名层，不在读取层 |
| 「七套形状」 | 八套。漏了 `REACTION_FEATURE_EFFECTS`（受击面，§4.7），它是唯一落不进 v2 的一类 |
| 「~199 键需逐条判定」 | 已判完：99 效应 / 68 来源 / 156 配置 |

## 11. 独立审核（2026-11-29）

对本切片整体做了一次审阅。按"通过 / 需修 / 记账"三类，结论如下。

### 通过

| 项 | 证据 |
|---|---|
| 单一出口 | `grep '"condition.applied"'` 在 `src/rulesets/dnd2024/` 下共 10 处，全是读取方（`reducer` / `conditions` / `runtime` 的事件分派）；**发射点 0** |
| 顺序表无死代码 | 26 个 `ORDER_*` 全部被引用 |
| 分层未退化 | features 未新增对 combat 的依赖；Steady Aim 走 `EffectOperations` 协议，不 import 形状 |
| 内容清理 | 6 个已迁移特性里 4 个的 `parameters` 已不含任何效应键 |

### 需修

1. ~~**键序基线覆盖不足。**~~ **已补**：26 个 `ORDER_*` 现在全部有断言——
   21 个由端到端用例锁住（真引擎、真 intent），5 个（`SMITE_OF_PROTECTION` /
   `WARDING` / `EXPLORATION_BUFF` / `INNATE_SORCERY`）由 `render_effect` 层的
   参数化用例锁住，因为它们的端到端场景需要特定的反应窗口或探索环境，构造成本
   高于收益。**这两层的保证强度不同**：端到端能发现"发射点用错了顺序表"，
   单元层只能发现"顺序表本身被改了"。后者是前者的子集，不是等价物。
2. **`lifetime` 没有"世界时钟量"的位置。** `duration_minutes` 仍留在 `parameters`
   （`superior_defense` / `holy_nimbus` / `dragon_wings` / `innate_sorcery`）。
   §7.1(b) 说的"11 个键归三档"只落了 `duration` 与 `rounds` 两档，分钟/小时
   没有归宿，所以 `expires_at_minute` 只能继续从 `parameters` 读。

### 记账（本次不修）

- features 包有 7 处函数内 import combat（`SIZE_CODES` / `DICE_RE` / `SAVE_ABILITIES`
  等只读常量）。是既有债务，本次未新增；但它说明"不把环藏进函数内 import"这条
  在仓库里还没有统一执行。
- 本文档 §7.4 曾写"27 个内联"，现已 0（以本节为准）。
