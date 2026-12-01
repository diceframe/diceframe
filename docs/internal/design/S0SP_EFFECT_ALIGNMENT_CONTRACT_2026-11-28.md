# 法术效应与 S0-EFFECT1 的对接契约

| 项 | 值 |
|---|---|
| 适用 | 法术线（S0-SP*）后续所有效应语义；也适用于任何往 `spell_effects` 加东西的切片 |
| 框架 | `S0EFFECT1_ALL_EFFECTS_SHAPE_2026-11-28.md` + `combat/effect_items.py`（v2：14 载荷 + 5 维度，#905） |
| 性质 | 内部约定。同一套代码的不同线，**扩充直接在本框架内做**，不走提案流程 |
| 状态 | 生效 |

## 1. 一句话

**effect item 只描述"对某一个目标造成什么"。** 目标集、时机、施法者的选择，都不是它的语义。

框架文件第一句就是这句话，并且给了收纳口径：

> 只收「主动选择目标并造成效应」的效应那一半。改结算的（`dash` / `action_surge` / 受击面的伤害倍率与减伤）不进 item——它们不产生新状态，只改一次正在结算的数值。

本文件把这条对法术线展开成可执行的三层，并记录两处框架**尚未覆盖**、法术线需要扩充的语义（§3 的共享骰、§6 的条件二选一）。

## 0. 与 #905 的关系

`#905`（`feat/dnd2024-s0effect1`）已把八套写法收成 v2 形状：

| 层 | 内容 |
|---|---|
| **原子载荷**（14） | `damage` `heal` `temp_hp` `extra_damage` `condition` `remove_condition` `push` `teleport` `modifier` `mark` `grant` `zone` `dispel` `revive` |
| **维度**（5） | `scope`（target/self/area/multi）`gate`（save/size_at_most/creature_types）`lifetime`（tier/duration/ends_on/rounds/open_ended）`upkeep`（concentration/repeat_save/retarget_ft）`face`（hit/miss） |

**内容还没迁**：`#905` 未改 `srd_combat_core.json`，53 条 `spell_effects` 仍是旧拼写。所以：

- **存量不动**——为"整齐"迁 53 条，收益是形状统一，成本是 53 条逐条验证 + 事件形状风险；
- **增量用 v2**——新法术直接写载荷 + 维度，别再产生要被淘汰的拼写；
- **读路径靠 `normalize_effect_item`** 同时认两种，这是渐进收敛的前提。

## 2. 三层归属

| 层 | 回答什么 | 归属 | 现有字段 |
|---|---|---|---|
| **payload** | 对目标造成什么 | EFFECT1 闭集（`effect_items.EFFECT_ITEM_FIELDS`） | `damage` / `condition` / `duration` / `escape_dc` / `push` / `max_target_size` / `save` / `half_on_success` / `save_repeat` |
| **条件含义** | 某条件在规则上意味着什么 | `conditions` 条目（EFFECT1 §6 明确不管） | `attack_modes` / `check_modes` / `damage_roll_modifier` |
| **施法形态** | 谁的专注、几环、几个目标、施法时选了什么 | 来源侧 | `concentration` / `upcast_*` / `target_count` / 施法时的选择参数 |

判断一个语义该放哪层，只问一句：**它描述"对目标造成什么"吗？** 不是，就往上两层找。

## 3. 伤害骰：两种掷法都要建模

同一句"造成 8d6"，在规则里是两种事实：

| 语义 | 例子 | 掷几次 |
|---|---|---|
| **独立** | `magic_missile` 的每一发、`spiritual weapon` 的每次 | 每个目标各掷一组 |
| **共享** | `fireball`（"each creature … takes 8d6"） | 全场只掷一组，所有目标共用 |

**两种都存在，所以 payload 要能区分**。落点是 v2 的 `DAMAGE_FIELDS`
（`{"dice", "type", "type_choice", "half_on_success", "parts"}`）加一个键：

```python
DAMAGE_FIELDS = frozenset({
    "dice", "type", "type_choice", "half_on_success", "parts", "shared_roll",
})
```

```json
// 独立（缺省）
{"damage": {"dice": "1d4+1", "type": "force"}}

// 共享（fireball）
{"damage": {"dice": "8d6", "type": "fire", "half_on_success": true,
            "shared_roll": true},
 "gate": {"save": {"ability": "dex"}}}
```

规则：

1. `shared_roll` **缺省 false**，即"每个目标各掷"；
2. `true` 时，**同一次来源结算**对多个目标应用这条 item，伤害骰只掷一次；
3. **豁免永远逐目标**——共享的是伤害骰，不是豁免。`fireball` 里每个生物各掷一次敏捷豁免；
4. `half_on_success` 的"半"从**共享的那组骰**算，所以同一豁免结果的目标掉一样多；
5. `shared_roll: true` 但只有一个目标时，与缺省等价；
6. **只管"同一次应用对多个目标"**。同一法术对同一目标多次应用（`eldritch_blast` 的多道光束、`magic_missile` 的多发）是多次应用，每次各掷——那不是 `shared_roll` 要处理的情况，也不要指望它把多发的伤害合并。

**为什么放在 payload 而不是应用点**：这是规则事实，不是实现选择。放应用点会让同一份内容在不同调用方行为不同（一个 AOE 结算共享、另一个不共享），而内容作者无从表达。

"为什么放在 `damage` 里而不是 item 顶层**：它修饰的是**这一组伤害骰**，与 `half_on_success` 同级；放顶层会让"一个 item 里 damage 与 heal 并存"时语义不明（`heal` 没有"共享"这回事）。

**为什么可以扩**：框架的"未知字段一律拒绝"是为了防止"有数据静默失效"。`shared_roll` 有明确消费者（AOE 结算），不属静默失效。

## 4. 应用点的接口要求

EFFECT1 的 `apply_effect_items` 保持**单 target** 签名不变：

```python
apply_effect_items(instance, combat, source, target, items, rng, *, dc) -> list[Event]
```

`shared_roll` 的复用由**调用方**负责——这是"目标集属于来源"的直接推论：

- AOE 结算遍历受影响目标；
- 若 item 声明 `shared_roll`，调用方在**第一次**应用时掷骰并把结果缓存，后续目标传入同一份；
- 若否，每个目标各调一次、各掷一次。

因此应用点需要一个可选参数承载"已掷好的骰"，形状建议 `pre_rolled: dict[int, list[int]] | None`（键是 item 下标，值是骰面）。这条**必须在上游 P2 定接口时一起定**，否则 P4 收敛 AOE 时会发现签名装不下。

## 5. 阶段：什么时候对接到哪一步

| 阶段 | 状态 | 法术线做什么 |
|---|---|---|
| **形状已定**（#905，CI 绿，待合） | 14 载荷 + 5 维度 + `render_effect` 单一出口 + 26 张键序表 | 新法术**只用 v2 形状**；存量不迁 |
| **合入 main 后** | `effect_items.py` 对法术线可见 | 做 §6 的三处自纠（形状等价，行为不变） |
| **需要新语义时** | 在框架的闭集里扩，同时改 `PAYLOAD_FIELDS` / `DAMAGE_FIELDS` 与文档 | 一条语义一次扩，附"为什么现有维度装不下" |
| **存量迁移（P4）** | **不排期** | 53 条行为不变的重构，收益是整洁；等有第二条理由（比如真做 AoE、需要 `scope: "area"`）再一起做 |

判据：**这次改动会不会让将来的迁移面变大？** 会，就用 v2 形状；不会（比如只改语义判据），怎么便宜怎么来。

## 6. 法术线的三处自纠（按 v2 形状）

### 6.1 `condition_on_success` → `on_success` 列表

v2 把 `on_fail` / `on_success` 定在**来源层**（框架文档 §4.2/§4.3），每个分支装一个**效果项列表**。所以：

```json
// 现在（SP3，长在 spell_effects 顶层）
"condition_on_success": {"condition": "next_attack_disadvantage",
                         "duration": "caster_next_turn_end"}

// v2
"on_success": [{"condition": {"code": "next_attack_disadvantage"},
                "lifetime": {"duration": "caster_next_turn_end"}}]
```

行为等价，只是位置从"法术自己的字段"变成"来源的分支"——这样 `save_action`、怪物动作、法术三处的成功分支共用同一套渲染。

### 6.2 条件二选一 → `condition.code_choice`（框架要扩）

v2 的 `CONDITION_FIELDS = {code, escape_dc, meta}`，`code` 是单值。但框架里已有两个同构先例：

- `damage.type_choice`（`chromatic_orb` 施放时选伤害类型）
- `modifier.resistance_choice`（"从列表里选一个"，文档明确写了不能退化成 `resistance: [全部]`，否则二选一升级成全抗）

按同一模式扩：

```python
CONDITION_FIELDS = frozenset({"code", "code_choice", "escape_dc", "meta"})
```

```json
// blindness_deafness
{"condition": {"code_choice": ["blinded", "deafened"]},
 "lifetime": {"duration": "1_minute"}, "upkeep": {"repeat_save": {...}}}
```

`code` 与 `code_choice` 二选一，与 `damage.type` / `type_choice` 同一条纪律：写空的 `code` 等于把"未定"说成"无此项"。

**这取代了现在的 `condition: {choices, picked}`**——后者让 `condition` 变成多态（有时字符串、有时对象），而 v2 的统一做法是"字段上允许 `_choice`"。

### 6.3 `ongoing` 删除

无内容使用（`phantasmal_force` 已退回），v2 里"每回合再来一次"属于 `upkeep.repeat_save` 或来源的 capability，不是一个新的顶层键。

## 7. 不做

- 不解释对外 Effect DSL（`docs/rulesets/dnd2024/CONTENT_BUNDLE_CN.md` 的白名单），那是独立提案；
- 不把区域几何（cone / radius / line）引入 payload；
- 不为了"形状统一"去迁存量 53 条 `spell_effects`——行为不变的重构，收益是整洁不是能力；**增量用 v2、存量靠 `normalize_effect_item` 兼容**是既定策略；
- 不在 `spell_resolution` 的 `mode` 分支里塞 payload——`mode`（`spell_attack` / `saving_throw` / `heal` / `teleport` …）是 casting-shape，框架明确不收。

## 8. 上游状态快照（2026-11-29 23:15 重核，供下次核对着用）

上一版快照（`a8ca8f01` 写入）有四项是错的，已按实测更正：

| 项 | 值 |
|---|---|
| 分支 | `fork/feat/dnd2024-s0effect1`，**PR #905 是 OPEN**（不是 CLOSED），tip `9295c252` |
| `main` | **没有** `effect_items.py`——这个分支的内容未进主干 |
| 形状 | 14 载荷 + 5 维度 + 单一 `render_effect` + 26 张键序表，与本文 §0 一致 |
| `DAMAGE_FIELDS` | 5 个键（`dice` / `type` / `type_choice` / `half_on_success` / `parts`）——**没有** `shared_roll`，§3 仍是待扩 |
| `CONDITION_FIELDS` | 3 个键（`code` / `escape_dc` / `meta`）——**没有** `code_choice`，§6.2 仍是待扩 |
| `SPELL_CASTING_FIELDS` | 20 个键，分 `procedure` / `targeting` / `upcast` 三节 |
| `SPELL_EFFECT_KEYS` | **41 个键，未知键直接报错**（`CombatIntentError`）——不是"静默丢弃" |
| 数据侧 | 旧形状（`damage` + `damage_type` / `condition` + `condition_duration`） |
| 与法术线的关系 | 该分支不含 S0-SP1/SP2/SP3/SP4 加的字段 |

### 8.1 合流前必须处理的两个断点（实测，不是推测）

1. **`condition_on_success`（SP3）不在那 41 个键里** → 分支一旦读到我们的目录，
   `normalize_spell_effect` 直接抛 `CombatIntentError`，**整个内容包加载失败**。
2. **`condition: {choices, picked}`（SP2）会被解成 `str(dict)`** →
   它只做 `{"code": str(effect["condition"])}`，条件码变成 `"{'choices': ...}"`。
   我们这条线在应用点把对象解析成码（SP2），但那是**我们的**分支；合流后要保证
   走的仍是解析后的码，否则会静默出错。

所以 §6 的形状自纠不是"以后有空做的等价重构"，而是合流前置。SP2 的 `{choices, picked}`
在**我们这条线**上已经能正确解析（`f7f2f5d1` 解的对象形态，SP4 只是补断言钉住），
但**声明形状**仍是对象——迁移到 `code_choice` 仍待做。

**下次动手前先跑**：

```bash
git fetch fork feat/dnd2024-s0effect1
git show fork/feat/dnd2024-s0effect1:src/rulesets/dnd2024/combat/effect_items.py | grep -A6 "SPELL_CASTING_FIELDS"
```

两个清单任一变了，本文件 §5/§6 的结论都要重看。
