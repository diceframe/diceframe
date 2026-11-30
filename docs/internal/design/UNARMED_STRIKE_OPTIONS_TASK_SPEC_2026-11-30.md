# 徒手打击的三个选项（Grapple / Shove）任务书

- 日期：2026-11-30
- 状态：**待实现**
- 前置：无（不依赖任何在途 PR）
- 关联：Grappler 专长（S0-G5）建立在本片之上；`grappled` 条件已存在

---

## 1. 规则文本（SRD 5.2.1 p90，Unarmed Strike）

> **Unarmed Strike.** Instead of using a weapon to make a melee attack, you can use your **Unarmed Strike**: a punch, kick, head-butt, or similar forceful blow. ... **Choose one of the following options**:
>
> - **Damage.** You deal bludgeoning damage equal to 1 + your Strength modifier.
> - **Grapple.** The target must succeed on a Strength or Dexterity saving throw (its choice) or have the **Grappled** condition. The DC equals 8 + your Proficiency Bonus + your Strength modifier.
> - **Shove.** The target must succeed on a Strength or Dexterity saving throw or be pushed 5 feet away from you or have the **Prone** condition (your choice).

三个选项共用一次"攻击动作中的近战攻击"：先按普通攻击检定判定命中（对抗 AC），命中后再看选项。Grapple / Shove **不是**命中后必成——目标是**豁免**，不是对抗检定。这一点容易记错，任务书按原文实现。

## 2. 现状（2026-11-30 实测）

| 事实 | 位置 | 结论 |
|---|---|---|
| `grappled` 条件存在，`speed_zero: true` | `srd_combat_core.json` | 速度归零已生效 |
| `grappled` 的 escape 声明存在（动作 + 力量运动/敏捷体操） | 同上 | 挣脱入口已投影 |
| 怪物 rider 能施 `grappled` | `primitives.RIDER_KINDS`、`hit_resolution.py` | 施加路径存在 |
| `prone` 能由 rider 施加 | 同上 | 击倒路径存在 |
| `unarmed_strike` 只是 catalog 里的一个攻击 profile（`damage: "1"`，无属性加值） | `srd_combat_core.json` | 只有"伤害"这一种语义 |
| **没有** Unarmed Strike 的选项 | — | 本片补 |
| **没有** 对抗检定原语 | 只有单方 `check.resolved` | 本片不需要对抗——Grapple/Shove 是豁免 |
| **没有** "谁擒抱了谁"的账本 | `grappled` 只是一个条件 id | 本片补（挣脱与移动都需要知道对手） |

一个容易忽略的细节：`grappled` 的 escape 声明里没有 DC，只有"花动作 + 两项检定二选一"。挣脱的实际难度取决于**谁抓的**，所以账本是本片的必需项，不是附加项。

## 3. 设计

### 3.1 意图：扩展现有的攻击意图，而不是新开一种

`attack` 意图增加一个可选字段 `unarmed_option`：

```json
{"type": "attack", "weapon_ref": "unarmed_strike", "unarmed_option": "grapple", ...}
```

缺省 `"damage"`，旧客户端不变。**不是**新的 `type`，因为三个选项共用同一套"攻击检定 → 命中 → 结算"的流水线，新开一个意图会把命中判定复制一遍。

### 3.2 命中后的分叉

```
攻击检定（对抗 AC，现有路径）
  ├─ 未命中 → 现有未命中路径，选项不生效
  └─ 命中
      ├─ damage  → 现有伤害结算（1 + 力量调整值）
      ├─ grapple → 目标豁免（力量或敏捷，由目标选）→ 失败：施 grappled + 写账本
      └─ shove   → 目标豁免 → 失败：推 5 尺（远离攻击者）或 prone（攻击者选）
```

目标"选择用力量还是敏捷豁免"：`intent` 带 `save_ability`（`"str"` / `"dex"`），缺省取两者中较高的一项并在事件里记下用了哪一个——这是玩家（目标方）的选择，不该由引擎替它挑。

### 3.3 账本：`combat.grapples`

```json
{"grapples": {"enemy:goblin": {"by": "player:gm", "round": 3, "turn_index": 1}}}
```

- 键是**被抓者**，值是抓它的人与发生的时间；
- 挣脱成功、抓人者死亡/失能、被抓者被移出战斗 → 清条目；
- 施 `grappled` 的条件事件本身不变（条件 id 仍是 `grappled`），账本是 combat 的附加事实。

**为什么不给条件加 `source_actor_id`**：条件表是内容层，同一个 `grappled` 由怪物 rider、法术、本片三条路径施加，把来源写进条件会让内容层承载运行时身份。账本在 combat 层，符合"内容声明形态、引擎记状态"的既有分工。

### 3.4 挣脱

`availability.py` 已经在投影 escape 入口。本片要补的是：挣脱的 DC = 抓人者的被动值？不——原文是**被抓者自己做检定 vs 抓人者的 DC**，而 `grappled` 的 escape 声明只写了"花动作 + 两项检定"。

按 SRD："A Grappled creature can use its action to make a **Strength (Athletics) or Dexterity (Acrobatics) check against your Grapple DC**"——DC 就是 8 + PB + 力量调整值，与施加时相同。所以挣脱不需要额外读抓人者的数值，只需要账本里记下**施加时算出的 DC**。账本因此要存 `dc`。

## 4. 数据与 schema

- `attack` 意图新增 `unarmed_option`（闭集 `damage` / `grapple` / `shove`）、`save_ability`（闭集 `str` / `dex`）、`shove_effect`（闭集 `push` / `prone`）；
- `combat.grapples` 新增（reducer 维护，回合/战斗结束清理）；
- `check.resolved` 新增一个 kind：`unarmed_save`（复用现有字段：`ability` / `total` / `target` / `success`）；
- 无存档 schema 版本变更（`combat.grapples` 是战斗期状态，不进存档）。

## 5. 边界

- **不做** Grappler 专长的三条增益（属 S0-G5）；
- **不做** "移动被抓者"的额外速度计算（需要先有账本 + DC，属 S0-G5）；
- **不做** 擒抱的"互相擒抱""多人擒抱同一目标"——账本一条记录只记一个 `by`，第二个抓人者覆盖前一个，这是 2024 规则里"一个生物只能被一个来源擒抱"的简化；
- **不改** 怪物 rider 的 `grapple` 路径（它直接施条件，不写账本——怪物没有"挣脱 DC"的声明，保持现状）。

## 6. 验收矩阵

1. `unarmed_option: "damage"` → 与现在完全一致（事件形状逐字不变，用 `list(event)` 断言键序）；
2. `unarmed_option: "grapple"` + 命中 + 目标豁免失败 → `check.resolved(unarmed_save)` + `condition.applied(grappled)` + 账本条目；
3. 同上但豁免成功 → 只有 `check.resolved`，无 `condition.applied`，无账本；
4. `unarmed_option: "shove"` + `shove_effect: "prone"` → `condition.applied(prone)`，无账本；
5. `shove_effect: "push"` → `combat.moved`（或既有的位移事件）且位置远离攻击者 5 尺；
6. 未命中的 grapple / shove → 无豁免、无条件、无账本；
7. 挣脱：账本存在时 escape 入口出现，成功一次移除 `grappled` 并清账本；DC 与施加时一致；
8. 非 Unarmed Strike 的武器带 `unarmed_option` → 拒绝（该字段只对 `unarmed_strike` 成立）；
9. `unarmed_option` 在非法值 → 拒绝；
10. 旧意图（不带该字段）在全部既有用例上的事件流逐字不变。

## 7. 施工顺序

1. **账本 + 条件施加**（先让 grapple 能施加、能挣脱，不接意图）；
2. **意图字段与校验**（`unarmed_option` / `save_ability` / `shove_effect`）；
3. **两条分叉的结算**（grapple / shove）；
4. **测试**（上述 10 条）；
5. **删临时开关**（若为分步而加）。

## 8. 已知风险

- **命中判定的复用**：`_hit_settlement_events` 是所有攻击共用入口（player / companion / enemy 都走），加选项分叉时要先确认"敌人不会走到这里"——`unarmed_option` 只对 `weapon_ref == "unarmed_strike"` 且 actor 是 player/companion 成立，else 分支要保持原样；
- **`check.resolved` 的 kind 闭集**：新增 `unarmed_save` 有消费方（前端战斗日志按 kind 渲染），要同步检查前端是否有 unknown kind 的兜底；
- **推 5 尺的方向**：1D theater 下"远离"= `origin` 符号，要确认既有位移事件（`combat.moved`？）的字段形状，不能自创。
