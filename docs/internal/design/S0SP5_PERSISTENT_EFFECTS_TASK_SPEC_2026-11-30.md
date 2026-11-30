# S0-SP5 任务书：持续效应落地（法术侧统一走类状态效应）

| 项 | 值 |
|---|---|
| 切片编号 | S0-SP5（接 S0-SP4） |
| 目标 | 让 4 条 1–2 环法术端到端可玩：`mage_armor`、`barkskin`、`acid_arrow`、`hellish_rebuke` |
| 框架 | 持续效应一律走 `condition_effects`（`kind: "effect"`）；瞬时效应留在 `spell_effects` |
| 状态 | 执行中（2026-11-30） |

## 1. 归属判据（本片最重要的规则）

法术给出来的东西，先问**它是不是规则书里的状态**，再决定落在哪：

| 法术给的是 | 落点 | 例子 |
|---|---|---|
| 规则书里的**状态**（Blinded / Restrained / Charmed / Frightened / Poisoned / Prone…） | `conditions` 里既有条目，**不得新建同类 effect** | `ensnaring_strike` 给 Restrained，必须复用 `conditions.restrained` |
| 法术**自己造的状态**（书上没有这个状态名） | `condition_effects`（`kind: "effect"`，`source_ref` 绑来源） | `bless → blessed`、`blur → blurred`、本片的 `mage_armored` / `barkskinned` / `acid_arrow_acid` |
| **瞬时**效应（伤害、治疗、位移、复活） | 留在 `spell_effects`，不建状态 | `hellish_rebuke`、`fire_bolt` |

理由：`catalog.py` 把两节分开装载，**只有 `condition` 是公共状态、可由 GM 手工施加**；`effect` 是来源自己制造的产物。把法术自造的状态塞进 `conditions`，会让它变成"人人都能被 GM 施加的规则状态"；反过来把真实状态塞进 `effect`，会让免疫判定、逃脱检定、攻击模式全部绕过。

## 2. 逐条：到底缺什么（开工前实测，不按印象估）

| 法术 | 原文要点 | 缺的东西 |
|---|---|---|
| `mage_armor` | 未着甲目标的基础 AC 变为 13+敏捷，8 小时 | **AC "设为基础值"**（现有只有加值）＋ 8 小时的世界时钟到期 |
| `barkskin` | 目标 AC 若低于 17 则视为 17，1 小时 | 同上，取**下限**语义 |
| `acid_arrow` | 命中 4d4 酸，且目标下回合结束再受 2d4；**未命中只受初始伤害的一半** | ① 未命中半伤；② 延迟结算（状态 + 到期 tick）；③ 升环同时加两段 |
| `hellish_rebuke` | **受到伤害时**用反应，Dex 豁免 2d10 火、成功减半 | 引擎没有"受到伤害"这个触发：`triggered_damage` 只认 `melee_hit`，`reaction_defense` 只认 `hit_by_attack` |

`hellish_rebuke` 因此**不在本片实现**，登记为独立片（它的价值不在伤害，而在"伤害结算之后开反应窗"这条通道，会同时解开一批反应法术）。本片交付前三条。

## 3. 新增语义（一次一条，都带 fail-closed 校验）

### 3.1 `condition_effects.armor_class_min`

```json
"mage_armored": {
  "kind": "effect", "source_ref": "spell:mage_armor",
  "armor_class_min": {"base": 13, "plus_dex": true}
}
"barkskinned": {
  "kind": "effect", "source_ref": "spell:barkskin",
  "armor_class_min": {"base": 17}
}
```

语义是**下限**，不是加值：`AC = max(当前 AC, 下限) + 加值`。`plus_dex` 时下限按**目标自己**的敏捷算，所以必须在施加时按目标解析、写进条件实例（`armor_class_min: 17` 这种数字），读取方 `effective_armor_class` 只读实例、不读目录。

已知边界：`mage_armor` 对同时持盾的目标会少算盾牌加值（下限模型取 `13+敏捷`，正确值是 `13+敏捷+2`）。写进 §6 的已知限制，不假装没这回事。

### 3.2 `condition_effects.tick`

```json
"acid_arrow_acid": {
  "kind": "effect", "source_ref": "spell:acid_arrow",
  "tick": {"at": "holder_turn_end", "damage": "2d4",
           "damage_type": "acid", "upcast_damage": "1d4"}
}
```

- `at` 只允许 `holder_turn_end`；`caster_turn_start`（`phantasmal_force`，GAP-56）留位但本片不实现。
- 结算在 **resolution**，不在 `reducer` 的到期扫描：那一层没有 rng，而且是静默 `pop`（GAP-60）。处理器与 `_superior_defense_expiry_events` 同骨架。

### 3.3 `spell_effects.half_on_miss`

攻击法术未命中时受初始伤害的一半（`acid_arrow` 原文 "On a miss … half as much of the initial damage only"）。只对 `spell_attack` 有效，且**不触发** `tick`。

### 3.4 删除死字段 `spell_effects.ongoing`

`catalog.py` 校验它、`ONGOING_TRIGGERS` 定义它，但 `src` 里**零消费**、内容里**零使用**。它看起来像"持续伤害已支持"，实际什么也不做——这正是契约 §6.3 判它死刑的理由。本片删除，避免下一个人以为有路可走。

### 3.5 世界时钟到期

`mage_armor` 8 小时、`barkskin` 1 小时，都无专注。施加时写 `expires_at_minute`，由既有的"每次意图顺带扫一遍"路径移除（`superior_defense` 已是这个形状）。顺带修掉 GAP-62 里"小时级状态既不到期也不清场"的一半。

## 4. 验收

1. `mage_armor`：未着甲目标 AC 从 10+敏捷 变 13+敏捷；着甲目标**不被降低**（`max` 语义）；8 小时后移除。
2. `barkskin`：AC 12 的目标变 17；AC 18 的目标仍是 18。
3. `acid_arrow` 命中：立刻 4d4 + 目标回合结束 2d4，两段各自独立掷；升 2 环后两段各 +1d4。
4. `acid_arrow` 未命中：只有初始伤害的一半，**没有**延迟段。
5. 两条 `acid_arrow` 打同一目标：两条延迟伤害都结算（实例标识不互相覆盖）。
6. 装载期拒绝：`tick.at` 非法、`armor_class_min` 缺 `base`、`half_on_miss` 出现在非攻击法术上。

## 5. 不做

- `hellish_rebuke`（缺"受到伤害"触发，独立片）；
- `tick.at: caster_turn_start` 与目标集合（GAP-56）；
- 重写 `effective_armor_class` 为完整的"基础 AC + 护甲 + 盾牌"模型——本片只加下限，不加新账本；
- 把 `shield_of_faith` 的硬编码 +2 改成目录驱动（另一件事，别混进来）。

## 6. 已知限制（写进执行报告，不隐藏）

- `mage_armor` + 盾牌：下限模型少算盾牌加值（见 §3.1）。
- 两个 AC 下限同时存在（`mage_armor` + `barkskin`）时取较高者，符合"AC 若更低则视为 N"的读法；但若将来出现"设为"而非"下限"的法术，需要另立语义，不能复用本字段。
- `tick` 的伤害在目标回合结束掷；若目标在该回合中途死亡，延迟伤害随之消失（与"先死就没有下回合"一致）。

## 7. 执行记录（2026-11-30）

### 7.1 实际交付

| 条目 | 结果 |
|---|---|
| `mage_armor` | ✅ 端到端：`buff` + `mage_armored`（`armor_class_min: {13, plus_dex}`）+ 8 小时世界时钟 |
| `barkskin` | ⚠️ 数据与读取路径 ✅；**端到端未测**——它不在法师法术表里，而测试脚手架只有法师，所以用注入状态验证读取，写入路径由 `mage_armor` 覆盖（两者只差一个基数） |
| `acid_arrow` | ✅ 命中 4d4 + 下回合结束 2d4；未命中半伤且不留状态；升环两段各 +1d4 |
| `hellish_rebuke` | ❌ 未做，见 GAP-65 |

### 7.2 途中发现并删掉的死脚手架

`spell_effects.ongoing` 有校验、有触发词表，但 `src` 里**零消费**、内容里**零使用**。它长得像"持续伤害已支持"，实际什么也不做。已删，理由留在 `catalog.py` 原位。

### 7.3 世界时钟顺手关掉了 GAP-62 的大半

`charm_person`（1 小时、无专注、无重复豁免、无 `ends_on`）原本没有任何结束通道。现在施加时写 `expires_at_minute`，由 `_world_clock_expiry_events` 在每次意图与回合推进时扫描移除。

**踩到的坑**：通用扫描第一版把 `sacred_weapon` 也扫了，同一次到期出现两条 `condition.removed`（`duration expired` 与它自己的 `ten minutes passed`）。`test_the_bond_lasts_ten_minutes` 当场抓到。现在扫描跳过 `WORLD_CLOCK_DURATIONS` 与 `SUPERIOR_DEFENSE_CONDITION`——有专属处理器的状态不归通用扫描管。

### 7.4 棘轮

`spell_resolution.py` 一度到 1514 行。处理方式仍是抽走而不是加基线：到期档位判断并入 `primitives` / `ongoing_effects`，调用点只留一次；两处类型声明收成两行。最终 **1500 行**，正好在界内。

### 7.5 没做到的验收项

- 验收 5「两条 `acid_arrow` 都结算」只测到**合并逻辑**（`_stamp_persistent_effect` 追加 `ticks`），没有真的施放两次：同一施法者一回合只有一次动作，而跨回合时第一条已在目标回合结束结算完。真正的双施法者场景需要两个施法者，脚手架不支持。
- 验收 6 的装载期拒绝**未写用例**，只做了人工构造验证。

## 8. 落到 2026-12-06 的 main 时的三处偏差

本片写在 11-30 的分支上，与 main 岔开了六天。三处不是文本冲突，而是判定变了：

1. **`condition.applied` 的产地换了。** S0-EFFECT1 之后它由 `effect_items.render_effect` 产出，施放侧的键序、`save_repeat` 快照、`ends_on`、`removes_conditions` 都由渲染器负责——本片手拼的那份 dict 已删。三个新事实（`armor_class_min` / `ticks` / `expires_at_minute`）改为**贴在渲染结果上**，与 `stamp_expiry_tier` 同处同序。收益是 `ORDER_SPELL` 不必为它们扩表：它们与 `turns_remaining` 一样属于"实例自己的记账"，不是发射点的形状。
2. **AC 下限的分钟数从时长码算，不从 `SpellDuration` 对象取。** `duration_turns(code) // ONE_MINUTE_ROUNDS` 与 `duration.minutes` 同值，但前者只用事件里真正写下的那个码（升环与延展法术都已在码里），调用点也不必为一个整数穿一个对象。
3. **`_persistent_tick_events` 收 `prior_events` 而不是预算好的 `skip` 集合。** "同一次回合结束里重复豁免已经把它移除了"是这条 tick 自己的规则，不该由调用方翻译。

`resolution.py` 因此只长了 6 行而不是 14 行：它离 100 行体积棘轮只剩一行余量（记录 1862，上限 1962，现在 1956），不该继续朝上限爬。
