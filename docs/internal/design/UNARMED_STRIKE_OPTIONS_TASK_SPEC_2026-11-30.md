# 徒手打击的三个选项（Grapple / Shove）任务书

- 日期：2026-11-30（初版）；2026-11-30 修订：补全 Grappled 条件的完整语义
- 状态：提交 1 进行中
- 前置：无
- 关联：Grappler 专长（S0-G5）的三条增益都建立在本片之上

---

## 1. 规则文本

### 1.1 Unarmed Strike（SRD 5.2.1 p90）

> **Choose one of the following options**:
>
> - **Damage.** You deal bludgeoning damage equal to 1 + your Strength modifier.
> - **Grapple.** The target must succeed on a Strength or Dexterity saving throw (its choice) or have the **Grappled** condition. The DC equals 8 + your Proficiency Bonus + your Strength modifier. **The target must be no more than one size larger than you.**
> - **Shove.** The target must succeed on a Strength or Dexterity saving throw or be pushed 5 feet away from you or have the **Prone** condition (your choice).

### 1.2 Grappled 条件（三条效果，缺一不可）

> - **Speed 0.** Its Speed is 0 and can't increase.
> - **Attacks Affected.** It has **Disadvantage on attack rolls against any target other than the grappler**.
> - **Movable.** The grappler can **drag or carry it** when the grappler moves, but every foot of movement costs the grappler **1 extra foot** unless the creature is Tiny or the grappler's size is larger.

## 2. 现状

### 2.1 初版实现（已推，语义不完整）

| 规则 | 状态 |
|---|---|
| 选项共用一次攻击检定，Grapple / Shove 不造成伤害 | ✅ |
| 目标豁免（8 + PB + 力量，自选力量或敏捷） | ✅ |
| `grappled` 施加 + `escape_dc` 落在条件实例上 | ✅ |
| `combat.grapples` 账本（谁抓谁、DC、回合） | ✅ |
| Shove：prone / 推 5 尺 | ✅ |
| **Grapple 的尺寸限制** | ❌ 现在能擒抱巨龙 |
| **Grappled 第二条：对非抓人者的攻击劣势** | ❌ 声明与消费都没有 |
| **Grappled 第三条：Movable（拖拽）** | ❌ 移动只处理自己 |
| **抓人者失能 / 死亡 / 超距 → 自动释放** | ❌ |

### 2.2 可复用的零件（调研结论）

| 零件 | 位置 | 说明 |
|---|---|---|
| `size_at_most(size, limit)` | `primitives.py` | 闭集比较，未知尺寸一律 False（fail closed） |
| `SIZE_CODES` | `primitives.py` | 有序表，缺"大一档"换算 |
| `attack_sources()` | `check_modes.py` | 已支持条件上的 `attack_modes` 声明（`side` / `negated_by` / 距离条件） |
| 条件实例的 `source_actor_id` | `condition.applied` 透传 | "谁抓的我"已在条件上，读劣势时不必读账本 |
| 位置事件 | `position.changed` | 拖拽会让它从一条变两条 |
| 账本 | `combat.grapples` | 释放与超距判定读它 |

## 3. 设计

### 3.1 意图字段（已实现）

`attack` 意图：`unarmed_option`（`damage` / `grapple` / `shove`）、`shove_effect`（`push` / `prone`）、`save_ability`（`str` / `dex`，可缺省）。

词汇与读取在 `features/attack_declarations.py`，combat 只调函数（耦合棘轮要求）。

### 3.2 命中后的分叉（已实现）

```
攻击检定 → 命中
  ├─ damage  → 伤害结算
  ├─ grapple → 豁免 → 失败：施 grappled（带 escape_dc、source_actor_id）+ 写账本
  └─ shove   → 豁免 → 失败：prone 或推 5 尺
```

### 3.3 尺寸校验（待补，提交 1）

新增 `primitives.size_at_most_step(size, base)`：`index(size) <= index(base) + 1`。

校验位置：`_validate_attack`（意图合法性），不是 resolve。目标尺寸未知 → 拒绝（fail closed，与 `size_at_most` 一致）。

### 3.4 攻击劣势（待补，提交 1）

内容声明：

```json
"grappled": {
  "speed_zero": true,
  "attack_modes": [{"side": "actor", "mode": "disadvantage", "unless_target_grappler": true}],
  "escape": {"cost": "action", "checks": [...]}
}
```

`attack_sources` 加一个判断：声明带 `unless_target_grappler` 且 `holder.conditions["grappled"]["source_actor_id"] == target["actor_id"]` 时跳过该条。

**不读账本**：条件实例上的 `source_actor_id` 就是答案，账本是给"拖拽"与"释放"用的。

### 3.5 Movable（待补，提交 2）

| 要点 | 落点 |
|---|---|
| `move` 意图新增 `drag_target_id` | 校验：该目标必须被我擒抱（账本 `by` == 我），且体型满足"非 Tiny 或我不比它小"的例外 |
| 每尺多耗 1 尺 | `_validate_move` 按拖拽与否改扣减；例外时不加价 |
| 被抓者位置跟随 | 移动后对被抓者发一条 `position.changed`（方向与距离同抓人者） |
| 超出 5 尺自动松开 | 移动后判距离 → 移除 `grappled` + 清账本（与 §3.6 共用释放函数） |

**影响面**：`position.changed` 从每回合一条变成可能两条，任何按它计数的读方都要复查（`_position` 的缓存、Battlefield 的渲染、机会攻击的距离判定）。

### 3.6 释放条件（待补，提交 2）

一个统一的 `_release_grapple_events(combat, target_id, reason)`，产出 `condition.removed(grappled)`（reducer 会顺带清账本）。触发点：

1. 抓人者获得 `incapacitated`（含死亡——死亡是否必然带 incapacitated 需在实现时确认）；
2. 抓人者死亡；
3. 拖拽后两者距离 > 5 尺；
4. 挣脱成功（已由 `condition.removed` 路径处理）。

### 3.7 Fast Wrestler（不在本片）

它只是 §3.5 里"每尺多耗 1 尺"的减免条件（目标 Tiny 或抓人者更大时免加价）。按 SRD，Movable 的价格是**条件规则本身**，不是专长给的；专长（S0-G5）只是把"能拖"变成"拖着不额外花钱"。

## 4. 数据与 schema

- `attack` 意图：`unarmed_option` / `shove_effect` / `save_ability`（已实现）；
- `move` 意图：`drag_target_id`（提交 2）；
- `combat.grapples`：`{by, dc, round, turn_index}`（已实现）；
- 条件声明：`attack_modes` 的 `unless_target_grappler`（提交 1）；
- 无存档 schema 版本变更（全部是战斗期状态）。

## 5. 边界

- **不做** Grappler 的三条增益（S0-G5）：Punch and Grab（伤害 + 擒抱同时）、对被你擒抱者的攻击优势、Fast Wrestler 的减免授予；
- **不做** "互相擒抱"（一个目标只记一个抓人者）；
- **不改** 怪物 rider 的 `grapple` 路径（它不写账本、没有 DC 声明，保持现状）；
- **不做** 2D 网格下的拖拽路径（1D theater 下跟随即可）。

## 6. 验收矩阵

### 已实现（初版）

1. `unarmed_option` 缺省 `damage`，旧意图事件流逐字不变（`list(event)` 断言键序）；
2. grapple + 豁免失败 → `check.resolved(unarmed_save)` + `condition.applied(grappled)` + 账本 + **无伤害**；
3. grapple + 豁免成功 → 只有 `check.resolved`，无条件、无账本；
4. shove + prone → `condition.applied(prone)`；
5. 武器带 `unarmed_option` → 拒绝。

### 提交 1 新增

6. 对"体型大两档"的目标擒抱 → 拒绝，理由指名体型；
7. 体型未知的目标 → 拒绝（fail closed）；
8. 被擒抱者对**非抓人者**攻击 → 有劣势（`advantage_mode == "disadvantage"`，来源含 `grappled`）；
9. 被擒抱者对**抓人者**攻击 → 无该来源的劣势；
10. 未被擒抱者攻击 → 无该来源。

### 提交 2 新增

11. 拖拽移动：每尺扣 2（无例外）；
12. 目标 Tiny 或抓人者更大 → 每尺扣 1；
13. 拖拽后被抓者位置跟随；
14. 拖拽后距离 > 5 尺 → 自动释放（条件 + 账本都清）；
15. 抓人者失能 → 自动释放；
16. 拖拽一个没有被我擒抱的目标 → 拒绝。

## 7. 施工顺序

1. **提交 1**：尺寸校验 + 攻击劣势（声明 + 一行判断）+ 5 条用例；
2. **提交 2**：Movable（意图 + 扣减 + 跟随 + 超距释放）+ 释放条件 + 6 条用例；
3. 两步都完成后，本片才算"完整语义"，Grappler 才有意义。

## 8. 已知风险

- **位置事件翻倍**：`position.changed` 是多个读方的输入（渲染、机会攻击、`_position` 缓存），拖拽让它可能一回合两条，必须逐处复查；
- **`incapacitated` 与 `dead` 的关系**：抓人者死亡是否必然带 `incapacitated`，实现时要确认；若不是，释放判断要同时看两个；
- **内容校验链**：`attack_modes` 的 `unless_target_grappler` 是新字段，`catalog.py` 的条件加载是闭集校验，必须同步放行并加测试。
