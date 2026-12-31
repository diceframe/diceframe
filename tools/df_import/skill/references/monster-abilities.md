# 怪物能力规则（`ability_rules`）与变体 / 覆写作者参考

`catalogs.monsters[]`、`catalogs.npcs[]` 的 stat block 可携带 `ability_rules[]`，用闭合的声明式规则表达内容包自定义怪物特性；`catalogs.monsters[]` / `catalogs.npcs[]` 还可写 `base` + `overrides` 的差量变体，`catalogs.encounters[].enemies[]` 可写条目级 `overrides`。规则由引擎统一解释执行，**不需要也无法在包里写代码**。

支持范围以本页矩阵为准（与代码常量逐项对照）；矩阵之外的能力不能声明，必须写进 `description` 并登记 `degradations`（写清缺哪个 trigger / 效果 / GAP 编号）。

## 1. `ability_rules[]` 行字段

每行只允许以下键：`id`、`trait_id`、`name`、`text`、`trigger`、`when`、`targets`、`effects`、`uses`。

| 字段 | 规则 |
|---|---|
| `id` | 必填，snake_case（`^[a-z][a-z0-9_]{0,63}$`），同一 statblock 内唯一；事件来源码为 `trait:<id>` |
| `name` / `text` | 自定义特性（无 `trait_id`）必填，`text` 非空且 ≤2000 字符；带 `trait_id` 时禁止写 `name`/`text`（展示走 `traits[]`） |
| `trait_id` | 只能写迁移闭集 `pack_tactics` / `magic_resistance` / `flyby`，且 statblock 的 `traits[]` 必须列出该 id；完整记录可直接声明 `traits[]` 并在同卡 `ability_rules` 写 `trait_id`（离线即按本卡 `traits[]` 闭合校验），变体/遭遇 `overrides` 内未展开 `traits[]` 时离线只校验属于迁移闭集、由 `doctor` 按合并后的 `traits[]` 闭合（见 §4）。能用无 `trait_id` 的自定义规则表达时优先自定义规则 |
| `trigger` | 必填，只能取本页启用触发器 |
| `when` | 可选，按 trigger 的闭合对象；未知键或非法值加载期拒绝 |
| `targets` | 可选，按 trigger 允许值；缺省取 trigger 默认目标（`passive` 禁止写 `targets`） |
| `effects` | 必填，1..8 项；每项先过通用 effect item 校验，再受本页启用矩阵限制 |
| `uses` | 可选，两种闭合形态二选一：`{"per_turn": true}`（键 `per_turn`）或 `{"recharge": {"from": 2..6, "to": 2..6, "from" <= "to"}}`（键 `recharge`）；`passive` 禁止 `uses`；不写 = 每次满足即触发 |

上限：同一 statblock 最多 `20` 行 `ability_rules`。`srd_monsters.json` 不写 `ability_rules`；旧数据仅靠 `traits[]` 仍由引擎默认声明承接。

## 2. 触发器、`when` 与 `targets`

<!-- trigger-matrix:start -->
| trigger | when 字段 | targets |
|---|---|---|
| `passive` | `against`, `attack_kind`, `requires`, `roll` | 禁止 |
| `on_hit` | `attack_kind` | `self`, `target` |
| `on_damaged` | `damage_type_in`, `melee_only`, `source_within_ft` | `self`, `source` |
| `on_reduced_to_0` | `damage_type_not`, `not_from_critical` | `self` |
| `on_death` | （无） | `self`, `within_ft` |
| `on_turn_start` | （无） | `self` |
<!-- trigger-matrix:end -->

- `passive`：常驻事实与条件掷骰来源；`when` 可选 `{"roll": "attack", "requires": ["ally_within_5ft"]}`（攻击掷骰可附带 `attack_kind`：`melee` / `ranged` / `any`）或 `{"roll": "save", "against": "spell"}`；无 `when` 时才贡献静态事实（抗性、感官、速度、AC、条件免疫、借机免疫）。
- `on_hit`：怪物武器命中并完成该次伤害结算后触发；`when.attack_kind` 取 `melee` / `ranged` / `any`；缺省目标 `target`。
- `on_damaged`：受伤后仍存活且实际失去 HP > 0 时触发；`when.damage_type_in`（伤害类型列表）、`melee_only`（bool）、`source_within_ft`（5..120）；缺省目标 `source`。
- `on_reduced_to_0`：HP 将被降到 0 前拦截；只允许单条 effect item，必须含 `revive: {}`，可带 `gate.save`（静态 DC 1..30 或动态 `{"base": 0..30, "plus_damage_taken": true}`）；豁免**成功**则 HP 置 1（反向保住）；`when.damage_type_not` / `when.not_from_critical`。
- `on_death`：死亡最终确定后触发；`targets` 可写 `"self"` 或 `{"within_ft": 5..30}`（以自身为圆心按格距筛其他生物，排除自己，按 `actor_id` 升序）；无 `when`。
- `on_turn_start`：自身回合开始时触发；只接受自维持载荷；无 `when` / `gate` / `lifetime`。

## 3. 启用效果矩阵

`effects[]` 每项的载荷 / 维度及允许子字段如下（未列出的字段一律校验期拒绝）：

<!-- effect-matrix:start -->
| trigger | 载荷 / 维度 | 允许字段 |
|---|---|---|
| `passive` | `modifier` | `armor_class`, `immune_conditions`, `opportunity_attacks`, `resistance`, `resistance_except`, `roll`, `sense`, `speed` |
| `on_hit` | `condition` | `code`, `escape_checks`, `escape_dc` |
| `on_hit` | `damage` | `dice`, `half_on_success`, `type` |
| `on_hit` | `gate` | `creature_types`, `save`, `size_at_most` |
| `on_hit` | `heal` | `dice` |
| `on_hit` | `lifetime` | `duration`, `ends_on`, `rounds` |
| `on_hit` | `push` | `feet`, `size_at_most` |
| `on_hit` | `remove_condition` | 列表（非空字符串） |
| `on_hit` | `temp_hp` | `dice`, `flat` |
| `on_damaged` | `condition` | `code`, `escape_checks`, `escape_dc` |
| `on_damaged` | `damage` | `dice`, `half_on_success`, `type` |
| `on_damaged` | `gate` | `creature_types`, `save`, `size_at_most` |
| `on_damaged` | `heal` | `dice` |
| `on_damaged` | `lifetime` | `duration`, `ends_on`, `rounds` |
| `on_damaged` | `push` | `feet`, `size_at_most` |
| `on_damaged` | `remove_condition` | 列表（非空字符串） |
| `on_damaged` | `temp_hp` | `dice`, `flat` |
| `on_death` | `condition` | `code`, `escape_checks`, `escape_dc` |
| `on_death` | `damage` | `dice`, `half_on_success`, `type` |
| `on_death` | `gate` | `creature_types`, `save`, `size_at_most` |
| `on_death` | `heal` | `dice` |
| `on_death` | `lifetime` | `duration`, `ends_on`, `rounds` |
| `on_death` | `push` | `feet`, `size_at_most` |
| `on_death` | `remove_condition` | 列表（非空字符串） |
| `on_death` | `temp_hp` | `dice`, `flat` |
| `on_turn_start` | `condition` | `code`, `escape_checks`, `escape_dc` |
| `on_turn_start` | `heal` | `dice` |
| `on_turn_start` | `remove_condition` | 列表（非空字符串） |
| `on_turn_start` | `temp_hp` | `dice`, `flat` |
| `on_reduced_to_0` | `gate` | `save` |
| `on_reduced_to_0` | `revive` | （无） |
<!-- effect-matrix:end -->

取值补充：

- `modifier.speed` 形状是 `{ "<mode>": feet }`（如 `{"fly": 30}`；mode ∈ `walk` / `climb` / `fly` / `swim` / `burrow`，feet 5..120，取 `max`）；`modifier.sense` 形状是 `{"<kind>": feet}`（`darkvision` / `blindsight` / `tremorsense` / `truesight`）。
- `modifier.resistance` / `resistance_except` 是伤害类型列表；`modifier.immune_conditions` 是条件码列表；`modifier.armor_class` 是非零 -5..10 整数；`modifier.roll` 是 `{"mode": "advantage" | "disadvantage"}`（仅 `passive` 且必须配 `when.roll`）；`modifier.opportunity_attacks` 只能是 `"none"`（仅 `passive` 且无 `when`）。
- `gate.save` 在一般触发中是目标豁免**失败**则生效（`damage.half_on_success: true` 时成功减半）；`on_reduced_to_0` 中是反向保住豁免。

### 明确不启用（校验期拒绝）

- 触发：`on_damaged_reaction`（反应型伤害改写不在 v1）。
- 载荷：`extra_damage`、`grant`、`mark`、`teleport`、`zone`、`dispel`、`area`、`form`、`summon`、`end_concentration`。
- 维度：`scope`、`face`、`upkeep`。
- 字段：`heal.add_ability`；`damage.type_choice` / `type_by_alignment` / `parts` / `shared_roll`；`condition.meta` / `while_in_zone`。
- `uses.per_day`（无怪物每日资源模型）；`revive` 非空对象；`gate.save.dc` 动态对象只允许出现在 `on_reduced_to_0`。

## 4. 默认声明与迁移 trait

`pack_tactics`、`magic_resistance`、`flyby` 是 SRD 32 条怪物用到的闭集 trait，由引擎 `abilities/defaults.py` 内置声明承接：statblock 的 `traits[]` 列出该 id 且没有显式 `trait_id` 规则行时，解析期追加默认声明（不写入数据、不占 20 行上限）。显式 `trait_id` 行存在则替代默认声明。修改默认声明等同于修改 SRD 行为。

Plan 的完整怪物/NPC 记录不开放 `traits[]`（写了会被 `plan_unknown_field` 拒绝）；只有目录变体/遭遇的 `overrides` 可以整块替换 `traits`（canonical 机制键之一，见 5.4），其中列出的 trait id 必须是引擎闭集。要在 Plan 中表达同等行为，优先用无 `trait_id` 的自定义规则：

- 集群战术：`trigger: "passive"`、`when: {"roll": "attack", "requires": ["ally_within_5ft"]}`、`effects: [{"modifier": {"roll": {"mode": "advantage"}}}]`。

## 5. 作者示例

### 5.1 自定义被动（伤害抗性 + 速度）

```json
{
  "id": "ember_hide", "name": "Ember Hide",
  "text": "The creature has resistance to fire and can fly 30 feet.",
  "trigger": "passive",
  "effects": [
    {"modifier": {"resistance": ["fire"]}},
    {"modifier": {"speed": {"fly": 30}}}
  ]
}
```

### 5.2 死亡爆发（`on_death` + 半径目标 + 豁免）

```json
{
  "id": "death_burst", "name": "Death Burst",
  "text": "When the creature dies, each other creature within 5 feet makes a DC 11 Dexterity save or takes 1d6 fire damage.",
  "trigger": "on_death", "targets": {"within_ft": 5},
  "effects": [{
    "gate": {"save": {"ability": "dex", "dc": 11}},
    "damage": {"dice": "1d6", "type": "fire", "half_on_success": true}
  }]
}
```

### 5.3 归零保住（`on_reduced_to_0` + 动态 DC）

```json
{
  "id": "grit_surge", "name": "Grit Surge",
  "text": "When damage would drop the creature to 0 hit points, it makes a Constitution save (DC 5 + damage taken); on a success it drops to 1 hit point instead.",
  "trigger": "on_reduced_to_0",
  "when": {"damage_type_not": ["radiant"], "not_from_critical": true},
  "effects": [{
    "gate": {"save": {"ability": "con", "dc": {"base": 5, "plus_damage_taken": true}}},
    "revive": {}
  }]
}
```

### 5.4 目录变体（`base` + `overrides`）

```json
{
  "profile_id": "goblin_scout",
  "name": "Goblin Scout",
  "base": {"source": "core:srd", "kind": "monster", "id": "goblin-warrior"},
  "overrides": {
    "hp": 9,
    "ability_rules": [{
      "id": "pack_call", "name": "Pack Call",
      "text": "The scout has advantage on an attack roll when an ally is within 5 feet of the target.",
      "trigger": "passive", "when": {"roll": "attack", "requires": ["ally_within_5ft"]},
      "effects": [{"modifier": {"roll": {"mode": "advantage"}}}]
    }]
  }
}
```

`base` 只能是本模块来源（裸 `monster:<id>` 或显式本模块 ref），或 monster 的显式 `{"source": "core:srd", "kind": "monster", "id": "..."}`；`overrides` 只接受 canonical stat block 机制键（身份/名称/描述/来源/运行时字段不可覆写），整值替换、不做深合并、禁止 `null`。键集合由引擎 `STATBLOCK_OVERRIDE_KEYS` 派生：除 `hp`、`armor_class`、`attacks`、`ability_rules`、`immune_damage_types`、`condition_immunities` 外，也接受 `traits`、`actions`、`reactions`、`senses`、`saving_throws`、`skills`、`cr`、`xp`、`size`、`hit_dice`、`speeds` 等 canonical 字段；除顶层键/`null` 与 `ability_rules` 外，这些键的嵌套形状不在 `plan-check` 校验，由 `doctor` 整卡校验（失败报 `catalog_contract_invalid`）。`overrides` 的 `ability_rules` 也是整块替换（不会与 base 的规则数组合并）；`overrides.traits` 整体替换 base 的 `traits[]`。

### 5.5 遭遇条目覆写

```json
{
  "encounter_id": "cellar_rats",
  "name": "Cellar Rats", "difficulty": "standard",
  "enemies": [{"ref": "monster:sewer_rat", "count": 1, "overrides": {"hp": 9, "armor_class": 13}}]
}
```

条目 `overrides` 只影响该条目的 `count` 份实例，不写回目录、不影响其它条目/遭遇。

## 6. 降级政策

1. 能矩阵内表达的特性必须声明为 `ability_rules`（或变体/遭遇覆写），不要只写进 `description`。
2. 表达不了（例如动作型吐息/充能动作、多重攻击、日光敏感、技能检定优势、传奇抗性、伤害免疫、几何锥形区域、战前缩放）才写进 `description` 并登记 `degradations`，在 `what` / `why` 中说明缺哪个 trigger / 效果 / GAP 或属于 L2 域。
3. 未知字段或矩阵外的 rule 会在 `plan-check` 以 blocker 拒绝，不要试图绕过。
