# S1：遭遇引用怪物目录（E1）

> 任务书 + 执行记录。2026-12-04。基线：`main` + S2 `acd588b9` + S6 `98c309d3` + S4 `ed7e2b4a`。
> 前序：`S2_ENCOUNTER_BUDGET_TASK_SPEC_2026-12-03.md`、`S4_ENCOUNTER_GATE_TASK_SPEC_2026-12-03.md`、
> `S6_WILDERNESS_ENCOUNTER_TABLES_TASK_SPEC_2026-12-03.md`。

## 1. 原计划这一步要做什么

> S1 (E1)：`creature_ref` + overrides + 拒绝未知 id

起因是一条结构发现：**目录与战斗是两套数据**。怪物目录只被 Wild Shape 消费，
真实战斗里的敌人来自预设里手抄的 stat block。

## 2. 现状：一半已经有了，缺的是规则集自己那一半

查下来，引用解析在另一条路径上**已经实现**：

```
模块 encounter_profile.enemies[].ref
  → expand_encounter_enemies()
  → DndContentCatalog（source-aware 链）
  → combat enemy 实例（FIX-03 §5.3，未知引用 fail closed）
```

缺的是 core 这一侧。`runtime._core_content_sources()` 当时就写着：

```python
"""... 目前 bundle 只带 encounter_catalog（内联 statblock）与 combat/spell
catalog，没有 ``monster`` 记录；因此核心来源在 ContentRef 链上是空集 ..."""
return []
```

所以规则集自带的预设只能内联，而内联副本会分叉。分叉已经发生了，而且很具体：

| 预设里的怪 | 目录里的同一只怪 | 结果 |
|---|---|---|
| wolf：`traits` 缺失、bite 无 `riders` | `traits: [pack_tactics]`、bite 带 `prone` rider | 同一只狼在野外遭遇里会绊倒人，在教学遭遇里不会 |
| goblin-warrior：无 `actions` | `actions: [Nimble Escape]` | 预设哥布林少一个附赠动作 |
| skeleton：无 `condition_immunities` | `[exhaustion, poisoned]` | 预设骷髅会被毒 |

这三条都不是"当时写错了"，是副本写完之后目录继续长，副本没跟上。

## 3. 做法

### 3.1 数据形态

```jsonc
{"id": "wolf-1", "creature": "wolf", "position": 20}
```

- `creature` 指向**规则集怪物目录**的条目 id（不是模块内容目录）；
- `id` 是战场实例 id，`position` / `initiative_modifier` 是遭遇才知道的事实；
- `overrides` 可改**这只生物已有**的事实（`{"hp": 6}` 表示弱化的哥布林），
  不能凭空造字段——目录里没有的字段说明作者在描述另一只怪，那该新建目录条目；
- `overrides` 不能设 `id`。

**字段名为什么是 `creature` 而不是计划里的 `creature_ref`**：ruleset bundle 的装载器
把所有 `*_ref` 字段当成内部实体引用，要求 `kind:id` 形式。写成 `creature_ref: "wolf"`
会被判成"格式非法的引用"（`invalid internal reference 'wolf'`）。这是装载器的既有约定，
不该为单个字段开口子，所以改用不带后缀的名字。

### 3.2 解析位置：引擎读预设时，不是装载时

`combat/engine.py::_preset_enemies` 增加第三条分支（前两条是模块 `ref` 与内联）：

```
enemies[].ref          → 模块内容目录（既有）
enemies[].creature     → 规则集怪物目录（本片新增）
否则                    → 内联 statblock 原样返回（既有）
```

装载期做不到：`adventures/bundle.py` 与 ruleset loader 都看不到怪物目录（前者是通用
loader，后者尚未装载完）。把引用解析放在"读预设"这一刻，等价于 `combat.start` 前一步，
未知引用在这里 fail closed。

**为什么不走 `DndContentCatalog`**：模块 `monster` 契约比规则集目录窄得多——只有单个
骰式字符串、没有 `traits`、`riders`、`damage` 分段与 `cr`。把 SRD 怪灌进去要先丢掉
这些字段，而它们正是本片要保住的东西。等模块契约长到能承载全部机制时，两条来源可以
合并；现在合并等于主动降级。

一次 `encounter_presets()` 只构建一次 id→记录的映射（176 条），避免每个预设各扫一遍。

### 3.3 混用拒绝

一个预设里同时出现 `ref` 与 `creature` 直接报错，不按优先级解析：需要"一部分来自模块、
一部分来自 core"的预设有建模问题，不是解析问题。

## 4. 行为变化（这是本片的目的，不是副作用）

- 预设 wolf 获得 `pack_tactics`（相邻友军时优势）与 bite 的 `prone` rider；
- 预设 goblin-warrior 获得 `Nimble Escape`（附赠动作撤离/躲藏）与 darkvision；
- 预设 skeleton 获得 `condition_immunities: [exhaustion, poisoned]` 与 darkvision；
- 三只怪都带上 `xp` / `skills` / `passive_perception` / `hit_dice` / `proficiency_bonus`；
- 攻击 id 改为目录 id（`scimitar` → `scimitar-0`）。顺带修掉一处文案退化：
  `encounter_presets` 回填攻击名时原来只认 labels，没有 label 就退化成裸 id，
  现在优先用目录带来的 `name`。

实例 id（`goblin-warrior-1` / `skeleton-1` / `wolf-1`）**保持不变**——它们在事件与
前端测试里是契约。

## 5. 代码

| 文件 | 变化 |
|---|---|
| `encounters/refs.py` | **新**。`resolve_creature_refs`、`uses_creature_refs`、`EncounterRefError` |
| `encounters/__init__.py` | 导出上述三者 |
| `combat/engine.py` | `_preset_enemies` 加 `creature` 分支；`encounter_presets` 只构建一次目录映射；攻击名回填改用目录 `name` |
| `presets/encounters/srd_training_encounters.json` | 两个预设的 3 个敌人改为引用（3397 → 约 1200 字节） |
| `scripts/audit_encounters.py` | 支持 `creature`；未解析引用计入 `UNRESOLVED`，`--strict` 时非零退出 |
| `pyproject.toml` | 新模块登记进 mypy `files` |

## 6. 交付范围

**做**：引用形态、解析、拒绝未知引用、overrides 边界、数据转换、审计、用例。

**不做**：

- **冒险包（v1）的内联预设不动**：`adventures/bundle.py` 的校验要求 `hp`/`armor_class`/
  `attacks` 存在，且装载期没有目录上下文。要让冒险包也能引用，需要一次跨层设计
  （装载校验接受引用、运行时解析、以及"引用不存在的怪"在哪个阶段报错），不是本片能顺手做的；
- 不给 `overrides` 造语法糖（如 `hp_multiplier`）——目前只有明确写出的覆盖；
- 不把两条引用来源（模块目录 / 规则集目录）合并成一条链（见 §3.2 的契约宽度问题）；
- 不做 5–10 档素材（目录只到 CR 5，同 S6 §6）。

## 7. 已知粗糙处

1. **引用只能指向规则集目录的 id**，不能写模块来源的前缀。当前只有一条来源，等第二条
   真的出现时再谈 `source:id`。
2. **`overrides` 没有随仓库数据使用**。它存在的理由是"不要为了改一个数字就复制整块"，
   但现有三个敌人都不需要改，所以没有任何一条发布数据用上它——只有用例证明它工作。
3. **未知引用在"读预设"时报错**，也就是说一个坏预省会连带 `encounter_presets()` 整体失败
   （既有的内联坏数据行为相同）。审计脚本是提前发现它的地方，运行时只是兜底。
4. **速度表只表达"走"，所以飞行按另一种步行计入**（见 §9）。这会低估在水里/土里的
   生物，也会高估一个飞得比走得快的生物在"横向地面"上的地形代价。等地图能表达每格
   介质再谈真正的多模式消耗。

## 9. 速度口径（审核后补）

第一版把目录当真相之后，狼在战斗里从 40 尺掉到 30 尺、三只怪先攻从 +2/+3/+2 掉到 +0：
目录只给 `speeds.walk`（没有旧标量 `speed`），而结算层读的是 `raw.get("speed", 30)`；
`initiative_modifier` 目录里根本没有，缺省 0。**去重去掉的不只是冗余，还有唯一的一份
数据**——所以接口层必须补上"目录事实 → 结算字段"的推导，而不是让结算层自己猜。

规则依据（SRD 5.2 Speed）：多种速度**不叠加**，切换时用新速度减去已移动距离；速度修正
平等作用于每个模式；攀爬/游泳各多花一倍移动力，除非生物有对应速度并且正在用它。

本片的取舍：

| 模式 | 是否计入移动预算 | 理由 |
|---|---|---|
| walk | 是 | 唯一被地图表达的地形 |
| fly | **是**，按"另一种步行" | 地图没有竖轴，飞行不产生第三种移动；但飞得快的单位确实更快，所以取 `max(walk, fly)` |
| climb / swim / burrow | 否 | 它们说的是"这类地形对我便宜"，而地图不知道哪一格是墙、水、土。计入等于凭空造出一个速度 |

先攻修正改为按敏捷派生（骷髅 +3、狼 +2，与旧内联副本逐字相同），显式值仍然优先。
本地化文案另修两处：解析后的记录保留 `profile_id`（文案按目录 id 索引，不是战场 id
`wolf-1`）；攻击文案按基名匹配（目录给的是 `scimitar-0`，文案键是 `scimitar`）。

推导集中在 `combat/statblock.py`，因为 `resolution.py` 是体积热点（基线 1862 + 100 缓冲，
搬出后 1933）。新增 8 条用例钉这些口径，其中一条遍历全部 176 只怪：预算必须等于
`max(walk, fly)`，且目录里确实存在"攀爬/游泳比步行快"的样本（否则规则没被数据考到）。

## 8. 验证

新增 14 条用例（`tests/rulesets/test_dnd2024_encounter_refs.py`）：

- 解析出的敌人**等于**目录条目（hp / traits / attacks 逐项）；
- 自带 wolf 带 `pack_tactics` 与 prone rider；自带 goblin 带 Nimble Escape——分叉的活证据；
- 自带预设的实例 id 不变；
- 自带预设里的每个 `creature` 都能在目录里查到（读原始 JSON，不看解析结果）；
- 未知引用被拒且不换一个顶上；内联预设仍然可用；混用 `ref`/`creature` 被拒；
- `overrides` 能改已有事实、不能造新字段、不能设 `id`；解析结果能过权威校验；
- `position` / `initiative_modifier` 归属遭遇；省略 `id` 时回落到 `creature`。

全量：`pytest tests/architecture tests/rulesets` + 受影响的顶层测试（冒险 v2 运行时、
AI 战斗、探索、临时遭遇、模块目录、金色链路、universal adventures、agent scope）
+ `ruff` + `mypy` + `audit_architecture` + `audit_encounters --strict` + `audit_localization`。
